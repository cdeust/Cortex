"""Handler: ingest_history -- read a repository's whole history into facts.

source: ADR-1148"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from mcp_server.core.history_model import (
    COMMIT,
    DOCUMENT,
    HistoryFact,
    fact_is_grounded,
    parse_fact,
    render_fact,
)
from mcp_server.handlers import _write_scope as scope
from mcp_server.handlers._tool_meta import IDEMPOTENT_WRITE
from mcp_server.handlers.history_reading import (
    History,
    companions,
    facts_by_rule,
    read_history,
)
from mcp_server.infrastructure import history_git as git
from mcp_server.infrastructure.history_ledger import (
    ledger_dir,
    read_facts,
    write_ledger,
)
from mcp_server.infrastructure.history_tickets import read_tickets

schema = {
    "title": "Ingest history",
    "annotations": IDEMPOTENT_WRITE,
    "description": (
        "Read a repository's whole history (every commit, decision record and, "
        "from a local export, every issue and pull request) into decisions, "
        "pitfalls and reasons. Each fact keeps the exact words it rests on, its "
        "source, and a check that `recall_history` runs again before the fact is "
        "used. A reason the source does not give is stored as unknown. Reads the "
        "local clone only: no network, no model. `facts_path` adds facts an "
        "agent wrote with scripts/history_distill.py; one whose quote is not in "
        "its source word for word is refused. Running it again replaces the "
        "project's ledger. Distinct from `seed_project` (structure, "
        "configuration and docs of the current tree, no Git history) and "
        "`backfill_memories` (conversation transcripts). Returns the counts by "
        "kind and by origin, and the refused facts."
    ),
    "inputSchema": {
        "type": "object",
        "required": [],
        "properties": {
            "directory": {
                "type": "string",
                "description": (
                    "Root of the Git clone to read. Defaults to the session's "
                    "project. A shallow clone is read as far as it goes."
                ),
            },
            "tickets_path": {
                "type": "string",
                "description": (
                    "Folder of a ticket export made by "
                    "scripts/export_history_tickets.py. Without it, only what "
                    "the clone holds is read."
                ),
            },
            "facts_path": {
                "type": "string",
                "description": "Facts file written by scripts/history_distill.py.",
            },
            "before": {
                "type": "string",
                "description": (
                    "ISO 8601 date: read the history as it stood then, to "
                    "measure the memory on what came after."
                ),
            },
            "dry_run": {
                "type": "boolean",
                "default": False,
                "description": "Count what would be stored and write nothing.",
            },
        },
    },
}


def _agent_facts(path: str, history: History) -> tuple[list[HistoryFact], list[str]]:
    """Facts of an agent's file whose words are in the event they name."""
    kept, refused = [], []
    for content in read_facts(Path(path)):
        fact = parse_fact(content)
        event = history.events.get(fact.source) if fact else None
        if fact and event and fact_is_grounded(fact, event):
            kept.append(fact)
        else:
            refused.append(fact.source if fact else content[:80])
    return kept, refused


def _merge(ruled: list[HistoryFact], read: list[HistoryFact]) -> list[HistoryFact]:
    """An event an agent read speaks through the agent's facts only."""
    covered = {fact.source for fact in read}
    unique = {
        (fact.source, fact.kind, fact.claim): fact
        for fact in [*read, *(f for f in ruled if f.source not in covered)]
    }
    return list(unique.values())


def _tickets_of(history: History, facts: list[HistoryFact]) -> list[dict[str, Any]]:
    """The tickets a fact quotes: git cannot open them later, the ledger can."""
    quoted = {fact.source for fact in facts}
    return [
        asdict(event)
        for event in history.events.values()
        if event.kind not in (COMMIT, DOCUMENT) and event.source in quoted
    ]


def _summary(history: History, facts: list[HistoryFact]) -> dict[str, Any]:
    return {
        "rev": history.rev,
        "events": dict(Counter(event.kind for event in history.events.values())),
        "facts": len(facts),
        "kinds": dict(Counter(fact.kind for fact in facts)),
        "origins": dict(Counter(fact.origin for fact in facts)),
        "reason_known": sum(bool(fact.why) for fact in facts),
        "anchored": sum(bool(fact.anchors) for fact in facts),
    }


async def handler(args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read, tie to the tree, and replace the project's ledger."""
    args = args or {}
    root = Path(args.get("directory") or scope.session_directory()).expanduser()
    root = root.resolve()
    scope.require_writable_directory(str(root), "ingest_history")
    before = str(args.get("before") or "")
    try:
        rev = git.last_commit_before(root, before) if before else "HEAD"
        folder = args.get("tickets_path")
        tickets = read_tickets(Path(folder), before) if folder else []
        history = read_history(root, rev, tickets)
        read, refused = (
            _agent_facts(args["facts_path"], history)
            if args.get("facts_path")
            else ([], [])
        )
        facts = _merge(facts_by_rule(history), read)
    except (git.HistoryReadError, OSError, ValueError) as exc:
        return {"ingested": False, "reason": str(exc)}
    result = {**_summary(history, facts), "refused": refused}
    if args.get("dry_run"):
        return {"ingested": False, "dry_run": True, **result}
    manifest = {**result, "before": before, "companions": companions(history)}
    ledger = ledger_dir(root)
    write_ledger(ledger, map(render_fact, facts), _tickets_of(history, facts), manifest)
    return {"ingested": True, "ledger": str(ledger), **result}


__all__ = ["handler", "schema"]
