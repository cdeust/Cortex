"""Turn a clone and a ticket export into history events and checked facts.

The composition root of the history reader: it hands what ``infrastructure``
reads to the rules of ``core`` and back, and holds no rule of its own.

source: ADR-1148"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

from mcp_server.core.history_cochange import co_changes
from mcp_server.core.history_extract import extract_facts
from mcp_server.core.history_model import (
    COMMIT,
    DOCUMENT,
    ISSUE,
    PULL_REQUEST,
    Anchor,
    HistoryEvent,
    HistoryFact,
    squash,
)
from mcp_server.core.history_scope import pick_anchors, scope_paths
from mcp_server.core.history_text import clean_text
from mcp_server.infrastructure import history_git as git
from mcp_server.infrastructure.history_tickets import TicketRecord
from mcp_server.shared.redaction_gate import redact_text

# Where projects keep the documents that record decisions and incidents.
# source: adr.github.io (`docs/adr`, `docs/decisions`); ADR-1148
_RECORD_PATH = re.compile(
    r"(?:^|/)(?:adrs?|decisions?|rfcs?|peps?|postmortems?|incidents?|design)/"
    r"[^/]+\.(?:md|rst|txt)$",
    re.IGNORECASE,
)


def commit_event(record: git.CommitRecord) -> HistoryEvent:
    message = redact_text(clean_text(record.message))
    title, _, body = message.partition("\n")
    return HistoryEvent(
        COMMIT, record.sha, record.date, title.strip(), body.strip(), record.paths
    )


def ticket_event(ticket: TicketRecord) -> HistoryEvent:
    parts = [ticket.body, *ticket.comments]
    if ticket.labels:
        parts.insert(0, f"Labels: {', '.join(ticket.labels)}")
    return HistoryEvent(
        PULL_REQUEST if ticket.is_pull_request else ISSUE,
        str(ticket.number),
        ticket.created_at,
        redact_text(clean_text(ticket.title)),
        redact_text(clean_text("\n\n".join(parts))),
    )


def document_event(path: str, blob: str, date: str, raw: str) -> HistoryEvent:
    text = redact_text(clean_text(raw))
    heading = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
    title = heading.group(1).strip() if heading else path.rsplit("/", 1)[-1]
    return HistoryEvent(DOCUMENT, f"{path}@{blob}", date, title, text, (path,))


@dataclass
class History:
    """Everything read from one repository up to ``rev``."""

    root: Path
    rev: str
    events: dict[str, HistoryEvent] = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)
    reverted: dict[str, str] = field(default_factory=dict)

    def replaced_by(self, source: str) -> str:
        kind, _, ref = source.partition(":")
        if kind != COMMIT:
            return ""
        return next(
            (
                f"commit:{by}"
                for old, by in self.reverted.items()
                if ref.startswith(old)
            ),
            "",
        )


def read_history(root: Path, rev: str, tickets: Iterable[TicketRecord] = ()) -> History:
    """Commits, tickets and decision records, newest commit first."""
    rev = git.resolve_commit(root, rev)
    commits = list(git.read_commits(root, rev))
    history = History(root, rev, files=git.list_files(root, rev))
    history.reverted = git.reverted_commits(commits)
    events = [commit_event(record) for record in commits]
    events += [ticket_event(ticket) for ticket in tickets]
    tip = git.read_message(root, rev).date
    records = {p: b for p, b in history.files.items() if _RECORD_PATH.search(p)}
    texts = git.read_blobs(root, records.values())
    events += [document_event(p, b, tip, texts[b]) for p, b in records.items()]
    history.events = {event.source: event for event in events if event.title}
    return history


def anchor_facts(history: History, facts: list[HistoryFact]) -> list[HistoryFact]:
    """Narrow each fact to its files and tie it to lines still in the tree."""
    alive = frozenset(history.files)
    facts = [replace(f, paths=scope_paths(f, alive)) for f in facts]
    shas = sorted({f.source.partition(":")[2] for f in facts if _is_commit(f)})
    added = git.added_lines(history.root, shas)
    needed = {
        path: history.files[path] for f in facts for path in f.paths if path in alive
    }
    texts = git.read_blobs(history.root, needed.values())
    current = {
        path: [squash(line) for line in texts[blob].split("\n")]
        for path, blob in needed.items()
    }
    return [replace(f, anchors=_anchors(f, added, current)) for f in facts]


def _is_commit(fact: HistoryFact) -> bool:
    return fact.source.startswith(f"{COMMIT}:")


def _anchors(
    fact: HistoryFact,
    added: dict[str, dict[str, list[str]]],
    current: dict[str, list[str]],
) -> tuple[Anchor, ...]:
    if fact.source.startswith(f"{DOCUMENT}:"):
        path = fact.paths[0] if fact.paths else ""
        lines = [ln for ln in current.get(path, []) if ln and ln in squash(fact.quote)]
        return pick_anchors({path: lines}, current) if path else ()
    wrote = added.get(fact.source.partition(":")[2], {})
    return pick_anchors({p: wrote.get(p, []) for p in fact.paths}, current)


def facts_by_rule(history: History) -> list[HistoryFact]:
    """Every fact the rules find, tied to the tree it was read on."""
    found = [fact for event in history.events.values() for fact in extract_facts(event)]
    return anchor_facts(history, found)


# source: ADR-1148 — files shown next to one file; more is a listing, not advice
_MAX_COMPANIONS = 4


def companions(history: History) -> dict[str, list[list[object]]]:
    """For each living file, the files that changed with it: path, joint
    commits, commits of the file, and the last joint commit."""
    changed = (
        (event.source, event.paths)
        for event in history.events.values()
        if event.kind == COMMIT
    )
    rules = co_changes(changed, frozenset(history.files))
    return {
        path: [
            [r.other, r.count, r.total, r.last_source] for r in found[:_MAX_COMPANIONS]
        ]
        for path, found in sorted(rules.items())
    }
