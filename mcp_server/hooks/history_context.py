#!/usr/bin/env python3
"""Claude Code hook: what the repository's history says, when it is needed.

- ``UserPromptSubmit``: the facts that apply to the prompt.
- ``PostToolUse`` of Read, Edit or Write: the fact about that file that is closest
  to the prompt, and the files that usually change with it. Once per file and
  session.

Every fact is checked just before it is shown; one that fails is left out. A
source is shown once per session. No ledger, or nothing that applies: silence.
Nothing here calls a model or the network.

source: ADR-1148"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from mcp_server.core.history_check import CheckResult
from mcp_server.core.history_checker import HistoryChecker
from mcp_server.core.history_model import UNKNOWN_REASON
from mcp_server.core.history_rank import (
    FILE_CLOSENESS,
    MIN_CLOSENESS,
    FactIndex,
    Match,
    facts_on,
)
from mcp_server.core.history_recall import Ledger, open_ledger, select
from mcp_server.hooks.output_streams import use_utf8_output
from mcp_server.hooks.stdin_event import read_event_text
from mcp_server.infrastructure import history_git
from mcp_server.infrastructure.config import METHODOLOGY_DIR
from mcp_server.infrastructure.history_ledger import ledger_dir, read_ledger
from mcp_server.shared import gated_files
from mcp_server.shared.project_scope import resolve_project_root

_HEADER = (
    "From this repository's history (each source was opened and checked just "
    "now; ignore what does not fit the task):"
)
# source: ADR-1148 — a prompt gets the tool's default; on 146 repairs a second
# fact about a file added none or two causes, for a quarter more facts or a third
# (benchmarks/history/run_shown.py, two ledgers)
_PER_PROMPT, _PER_FILE = 3, 1
_FILE_TOOLS = frozenset({"Read", "Edit", "Write"})
_KEPT_SESSIONS = 20  # source: ADR-1148 — the state file stays small
_TASK_CHARS = 4000  # source: ADR-1148 — enough of a long prompt to rank with


def _log(message: str) -> None:
    print(f"[cortex-history] {message}", file=sys.stderr)


class SessionState:
    """What this session was already shown, in one small file for all sessions.

    It holds the start of the prompt: it stays in the user's private folder.
    """

    def __init__(self, session: str) -> None:
        self._path = METHODOLOGY_DIR / "hook-cooldowns" / "history_context.json"
        self._session = session
        self._all = self._read()
        mine = self._all.get(session, {})
        self.task: str = mine.get("task", "")
        self.sources: list[str] = mine.get("sources", [])
        self.files: list[str] = mine.get("files", [])

    def _read(self) -> dict[str, Any]:
        try:
            return json.loads(self._path.read_bytes().decode())
        except (OSError, ValueError):
            return {}  # a lost state only means that a fact may be shown twice

    def save(self) -> None:
        self._all.pop(self._session, None)
        self._all[self._session] = {
            "task": self.task,
            "sources": self.sources,
            "files": self.files,
        }
        recent = list(self._all.items())[-_KEPT_SESSIONS:]
        gated_files.write_json(self._path, dict(recent))


def render(match: Match, verdict: CheckResult) -> str:
    """One fact in one line: what, when, why, where it is written."""
    fact = match.fact
    parts = [f"- {fact.kind}: {fact.claim}"]
    if fact.when:
        parts.append(f"Applies when: {fact.when}")
    parts.append(
        f'Why, in its words: "{fact.why}"' if fact.why else f"Why: {UNKNOWN_REASON}."
    )
    kind, _, ref = fact.source.partition(":")
    short = ref[:12] if kind == "commit" else ref.rpartition("@")[0] or ref
    parts.append(f"[{kind} {short}, {fact.date[:10]}; {verdict.detail}]")
    return " ".join(parts)


def _ranked(ledger: Ledger, state: SessionState, path: str) -> list[Match]:
    """What fits the prompt, kept to the opened file when there is one.

    A word is weighed among all the facts: among the few of one file every word
    is common, and the closeness says nothing."""
    if path and not facts_on(ledger.facts, path):
        return []
    closeness = FILE_CLOSENESS if path else MIN_CLOSENESS
    found = FactIndex(ledger.facts).match(state.task, (), closeness)
    return [match for match in found if not path or path in match.fact.paths]


def _together(ledger: Ledger, path: str) -> str:
    rules: Sequence[Sequence[Any]] = ledger.companions.get(path, ())
    if not rules:
        return ""
    named = ", ".join(f"{other} ({n} of {total})" for other, n, total, _last in rules)
    return f"- Commits that changed {path} usually also changed: {named}."


def answer(root: Path, ledger: Ledger, state: SessionState, path: str = "") -> str:
    """The text for the agent, "" when there is nothing to say."""
    checker = HistoryChecker(root, ledger.tickets, history_git)
    limit = _PER_FILE if path else _PER_PROMPT
    kept, _withheld = select(
        _ranked(ledger, state, path), checker, limit, state.sources
    )
    state.sources += [match.fact.source for match, _verdict in kept]
    lines = [render(match, verdict) for match, verdict in kept]
    lines += [line for line in [_together(ledger, path)] if line]
    return "\n".join([_HEADER, *lines]) if lines else ""


def _opened(event: dict[str, Any], root: Path) -> str:
    """The file a tool call was about, relative to the project; "" if outside."""
    inputs = event.get("tool_input")
    raw = inputs.get("file_path") if isinstance(inputs, dict) else None
    if event.get("tool_name") not in _FILE_TOOLS or not isinstance(raw, str):
        return ""
    path = (root / raw).resolve()
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else ""


def process_event(event: dict[str, Any]) -> str:
    """The context to add for this event."""
    project = resolve_project_root(event, os.environ)
    if not project:
        return ""
    root = Path(project).resolve()
    read = read_ledger(ledger_dir(root))
    if read is None:
        return ""
    state = SessionState(str(event.get("session_id")))
    prompted = event.get("hook_event_name") == "UserPromptSubmit"
    path = "" if prompted else _opened(event, root)
    if prompted:
        state.task = str(event.get("prompt") or "")[:_TASK_CHARS]
    elif not path or path in state.files:
        return ""
    else:
        state.files.append(path)
    text = answer(root, open_ledger(*read), state, path)
    state.save()
    return text


def main() -> None:
    raw = read_event_text(_log).strip()
    if not raw:
        return
    event = json.loads(raw)
    text = process_event(event)
    if text:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": event["hook_event_name"],
                        "additionalContext": text,
                    }
                }
            )
        )


if __name__ == "__main__":
    use_utf8_output()
    from mcp_server.hooks._headless_guard import exit_if_headless_authoring_child

    exit_if_headless_authoring_child()
    from mcp_server.hooks.wiring import wire_composition_root  # noqa: PLC0415 — source: issue #560

    wire_composition_root()
    main()
