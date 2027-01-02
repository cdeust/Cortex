"""Handler: ingest_history -- read a repository's whole history into facts.

source: ADR-1148"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from mcp_server.core.history_archive import to_record
from mcp_server.core.history_model import (
    COMMIT,
    DOCUMENT,
    HistoryEvent,
    HistoryFact,
    fact_is_grounded,
    parse_fact,
    render_fact,
)
from mcp_server.core.history_text import cleaned, is_clean
from mcp_server.handlers import _write_scope as scope
from mcp_server.handlers._tool_meta import IDEMPOTENT_WRITE
from mcp_server.handlers.history_reading import (
    History,
    companions,
    facts_by_rule,
    read_history,
)
from mcp_server.handlers.history_search import learn_meaning
from mcp_server.infrastructure import history_git as git
from mcp_server.infrastructure.history_archive_file import write_archive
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
        "kind and by origin, and how many facts were refused, or left out by "
        "the redaction gate."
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


def _admitted(content: str, events: Mapping[str, HistoryEvent]) -> HistoryFact | None:
    """The fact an agent wrote, or None when it is not the words of its event.

    What the agent may word is cleaned like an event; what it may not comes
    from the event.
    """
    try:
        fact = parse_fact(content)
        if fact is None:
            return None
        event = events[fact.source]
        if not fact_is_grounded(fact, event):
            return None
        paths = tuple(path for path in fact.paths if path in event.paths)
        return replace(
            fact,
            claim=cleaned(fact.claim),
            when=cleaned(fact.when),
            date=event.date,
            paths=paths,
            anchors=tuple(
                a for a in fact.anchors if a.path in paths and is_clean(a.line)
            ),
        )
    except (KeyError, TypeError, ValueError):
        return None  # not a record of ours, or an event not in this history


def _agent_facts(path: str, history: History) -> tuple[list[HistoryFact], int, set]:
    """Facts of an agent's file whose words are in the event they name, how many
    others were refused, and the events the agent read."""
    by_event = read_facts(Path(path))
    written = [content for found in by_event.values() for content in found]
    kept = [f for f in (_admitted(c, history.events) for c in written) if f]
    return kept, len(written) - len(kept), set(by_event)


def _merge(
    ruled: list[HistoryFact], read: list[HistoryFact], covered: set[str]
) -> list[HistoryFact]:
    """An event an agent read speaks through the agent's facts only, even when
    the agent found nothing in it."""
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
        "archive": len(history.archive),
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
        path = args.get("facts_path")
        read, refused, covered = _agent_facts(path, history) if path else ([], 0, set())
        facts = _merge(facts_by_rule(history), read, covered)
    except (git.HistoryReadError, OSError, ValueError) as exc:
        return {"ingested": False, "reason": str(exc)}
    result = {**_summary(history, facts), "refused": refused}
    if args.get("dry_run"):
        return {"ingested": False, "dry_run": True, **result}
    manifest = {**result, "before": before, "companions": companions(history)}
    ledger = ledger_dir(root)
    contents, tickets = map(render_fact, facts), _tickets_of(history, facts)
    left_out = write_ledger(ledger, contents, tickets, manifest)
    left_out["archive"] = write_archive(ledger, list(map(to_record, history.archive)))
    answer = {"ingested": True, "ledger": str(ledger), **result, "left_out": left_out}
    return {**answer, "meaning": learn_meaning(ledger, history.archive)}


__all__ = ["handler", "schema"]
