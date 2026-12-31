"""Handler: recall_history -- the facts of a repository's history that apply now.

source: ADR-1148"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from mcp_server.core.history_check import CheckResult
from mcp_server.core.history_model import HistoryEvent, HistoryFact, parse_fact
from mcp_server.core.history_rank import FactIndex, Match, named_paths
from mcp_server.handlers import _write_scope as scope
from mcp_server.handlers._telemetry_wrap import instrument
from mcp_server.handlers._tool_meta import READ_ONLY
from mcp_server.handlers.history_observe import HistoryChecker
from mcp_server.infrastructure.history_ledger import (
    ledger_dir,
    ledger_stamp,
    read_ledger,
)

# source: arXiv 2609.23570, Table 19: with one to five injected records no
# budget did better than fewer; three leaves room for one per file touched
_DEFAULT_LIMIT = 3
# source: ADR-1148 — candidates checked for each fact asked, so that a run of
# outdated facts does not hide the one that still holds
_CHECKED_PER_FACT = 5

schema = {
    "title": "Recall history",
    "annotations": READ_ONLY,
    "description": (
        "What this repository's history says about a task or about files: "
        "pitfalls, decisions and reasons, each with its exact source words. "
        "Every fact is checked again before it is returned: its source still "
        "opens and holds the quoted words, its files exist, the code it "
        "describes was not rewritten or reverted. Facts that fail are withheld "
        "and counted. Returns nothing when nothing applies. Also lists the files "
        "(tests included) that changed with the ones named. Deterministic, no "
        "model. Call it before changing code in a repository read by "
        "`ingest_history`. Distinct from `recall` (session memories, similarity)."
    ),
    "inputSchema": {
        "type": "object",
        "required": [],
        "properties": {
            "task": {
                "type": "string",
                "description": "The task or the error, in words.",
            },
            "files": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Files about to be changed, relative to the root.",
            },
            "directory": {
                "type": "string",
                "description": "Root of the clone; defaults to the session's project.",
            },
            "limit": {
                "type": "integer",
                "default": _DEFAULT_LIMIT,
                "minimum": 1,
                "maximum": 20,
                "description": "Most facts to return.",
            },
        },
    },
}


@lru_cache(maxsize=4)  # source: ADR-1148 — a session works in a few projects
def _load(folder: Path, stamp: int) -> tuple[FactIndex, dict[str, Any], dict[str, Any]]:
    """Index, tickets and companions of one ledger, kept until it is rewritten."""
    read = read_ledger(folder)
    if read is None:
        raise FileNotFoundError(folder)
    contents, tickets, manifest = read
    facts = [fact for fact in map(parse_fact, contents) if fact is not None]
    events = {}
    for record in tickets:
        event = HistoryEvent(**{**record, "paths": tuple(record["paths"])})
        events[event.source] = event
    return FactIndex(facts), events, manifest["companions"]


def select(
    matches: Sequence[Match], checker: HistoryChecker, limit: int
) -> tuple[list[tuple[Match, CheckResult]], Counter[str]]:
    """The first ``limit`` matches whose check passes now, and why others failed."""
    kept: list[tuple[Match, CheckResult]] = []
    withheld: Counter[str] = Counter()
    for match in matches[: limit * _CHECKED_PER_FACT]:
        verdict = checker.check(match.fact)
        if verdict.usable:
            kept.append((match, verdict))
        else:
            withheld[verdict.status] += 1
        if len(kept) == limit:
            break
    return kept, withheld


def _shown(match: Match, verdict: CheckResult) -> dict[str, Any]:
    fact: HistoryFact = match.fact
    return {
        "kind": fact.kind,
        "claim": fact.claim,
        "when": fact.when,
        "why": fact.reason,
        "quote": fact.quote,
        "source": fact.source,
        "date": fact.date[:10],
        "files": list(fact.paths),
        "check": {"status": verdict.status, "detail": verdict.detail},
        "matched": {"files": list(match.paths), "words": list(match.words)},
    }


async def _handler_impl(args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Match, check now, and answer with what still holds."""
    args = args or {}
    root = Path(args.get("directory") or scope.session_directory()).expanduser()
    root = root.resolve()
    folder = ledger_dir(root)
    if not (folder / "manifest.json").is_file():
        return {"facts": [], "status": "no_ledger", "reason": "run ingest_history"}
    index, events, together = _load(folder, ledger_stamp(folder))
    task, files = str(args.get("task") or ""), [str(f) for f in args.get("files") or []]
    if not task and not files:
        return {"facts": [], "status": "invalid", "reason": "give a task or files"}
    checker = HistoryChecker(root, events)
    limit = int(args.get("limit") or _DEFAULT_LIMIT)
    kept, withheld = select(index.match(task, files), checker, limit)
    targets = sorted(named_paths(task, list(together)) | set(files))
    return {
        "facts": [_shown(match, verdict) for match, verdict in kept],
        "status": "ok" if kept else "nothing_applies",
        "withheld": dict(withheld),
        "changed_together": {p: together[p] for p in targets if p in together},
    }


handler = instrument("recall_history", _handler_impl, result_count_key="facts")

__all__ = ["handler", "schema", "select"]
