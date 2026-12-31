"""The hook of the two memory arms: the product's own hook, and a record of it.

Runs inside the sandbox next to a copy of ``mcp_server``. In the ``history`` arm
the agent gets the text of ``mcp_server.hooks.history_context`` untouched. In the
``irrelevant`` arm the hook decides as usual how many facts to show and when,
then each one is replaced by a fact the memory gives for another task and that
does not apply to this one: same format, same number, wrong subject. The line on
files that change together is replaced by the one of another file.

Every fact shown is written to ``shown.jsonl`` with its source and the verdict
of its check, out of the agent's reach, so that each can be verified later.

source: ADR-1148"""

from __future__ import annotations

import json
import random
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from mcp_server.core.history_check import CheckResult
from mcp_server.core.history_checker import HistoryChecker
from mcp_server.core.history_rank import FactIndex, Match
from mcp_server.core.history_recall import Ledger, select
from mcp_server.hooks import history_context as hook
from mcp_server.hooks.output_streams import use_utf8_output
from mcp_server.hooks.wiring import wire_composition_root
from mcp_server.infrastructure import history_git

Kept = list[tuple[Match, CheckResult]]

FOLDER = Path("/private")
SHOWN, OTHERS = "shown.jsonl", "other_statements.json"
_PER_STATEMENT = 3  # source: recall_history's default limit

_product_answer = hook.answer


def facts_of_others(
    root: Path, ledger: Ledger, task: str, used: Sequence[str], wanted: int,
    statements: Sequence[str],
) -> Kept:  # fmt: skip
    """``wanted`` checked facts the memory gives for ``statements``, none of which
    applies to ``task`` or was shown before."""
    index = FactIndex(ledger.facts)
    barred = {match.fact.source for match in index.match(task)} | set(used)
    checker = HistoryChecker(root, ledger.tickets, history_git)
    found: Kept = []
    for statement in statements:
        if len(found) >= wanted:
            break
        kept, _ = select(index.match(statement), checker, _PER_STATEMENT, barred)
        barred |= {match.fact.source for match, _verdict in kept}
        found += kept
    return found[:wanted]


def _other_file(ledger: Ledger, path: str) -> str:
    near = {path, *(rule[0] for rule in ledger.companions[path])}
    return random.Random(path).choice(sorted(set(ledger.companions) - near))


def _record(kept: Kept, path: str, together: str) -> None:
    rows: list[dict[str, Any]] = [
        {
            "file": path, "source": match.fact.source, "date": match.fact.date,
            "kind": match.fact.kind, "claim": match.fact.claim, "why": match.fact.why,
            "score": round(match.score, 3), "check": verdict.status,
            "detail": verdict.detail,
        }
        for match, verdict in kept
    ]  # fmt: skip
    if together:
        rows.append({"file": path, "together": together})
    with (FOLDER / SHOWN).open("a", encoding="utf-8") as out:
        out.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def answer(root: Path, ledger: Ledger, state: hook.SessionState, path: str = "") -> str:
    """What the product's hook says, or its counterpart about other tasks."""
    kept: Kept = []

    def noting(*args: Any) -> Any:
        found = select(*args)
        kept.extend(found[0])
        return found

    hook.select = noting
    text = _product_answer(root, ledger, state, path)
    if not text:
        return ""
    lines = text.split("\n")
    together = lines[-1] if path in ledger.companions else ""
    others = FOLDER / OTHERS
    if others.is_file():
        statements = json.loads(others.read_text(encoding="utf-8"))
        kept = facts_of_others(
            root, ledger, state.task, state.sources, len(kept), statements
        )
        state.sources += [match.fact.source for match, _verdict in kept]
        if together:
            together = hook._together(ledger, _other_file(ledger, path))
        shown = [hook.render(match, verdict) for match, verdict in kept]
        text = "\n".join([lines[0], *shown, *([together] if together else [])])
    _record(kept, path, together)
    return text


if __name__ == "__main__":
    use_utf8_output()
    wire_composition_root()
    hook.answer = answer
    hook.main()
