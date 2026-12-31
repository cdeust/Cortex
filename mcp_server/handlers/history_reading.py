"""Turn a clone and a ticket export into history events and checked facts.

The composition root of the history reader: it hands what ``infrastructure``
reads to the rules of ``core`` and back, and holds no rule of its own.

source: ADR-1148"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

from mcp_server.core.history_cochange import co_changes
from mcp_server.core.history_events import commit_event, document_event, ticket_event
from mcp_server.core.history_extract import extract_facts
from mcp_server.core.history_model import (
    COMMIT,
    Anchor,
    HistoryEvent,
    HistoryFact,
    squash,
)
from mcp_server.core.history_scope import pick_anchors, scope_paths
from mcp_server.core.history_text import is_clean
from mcp_server.infrastructure import history_git as git
from mcp_server.infrastructure.history_tickets import TicketRecord

# Where projects keep the documents that record decisions and incidents.
# source: `docs/decisions` is the folder MADR proposes (its README); ADR-1148
_RECORD_PATH = re.compile(
    r"(?:^|/)(?:adrs?|decisions?|rfcs?|peps?|postmortems?|incidents?|design)/"
    r"[^/]+\.(?:md|rst|txt)$",
    re.IGNORECASE,
)


@dataclass
class History:
    """Everything read from one repository up to ``rev``."""

    root: Path
    rev: str
    events: dict[str, HistoryEvent] = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)


def read_history(root: Path, rev: str, tickets: Iterable[TicketRecord] = ()) -> History:
    """Commits, tickets and decision records, newest commit first."""
    if below := git.path_in_clone(root):
        raise git.HistoryReadError(f"{root} is the folder {below} of a clone")
    rev = git.resolve_commit(root, rev)
    history = History(root, rev, files=git.list_files(root, rev))
    events = [commit_event(record) for record in git.read_commits(root, rev)]
    events += [ticket_event(ticket) for ticket in tickets]
    tip = git.read_message(root, rev).date
    records = {
        path: blob
        for path, blob in history.files.items()
        if _RECORD_PATH.search(path) and is_clean(path)
    }
    texts = git.read_blobs(root, records.values())
    events += [document_event(p, b, tip, texts[b]) for p, b in records.items()]
    history.events = {event.source: event for event in events if event.title}
    return history


def anchor_facts(history: History, facts: list[HistoryFact]) -> list[HistoryFact]:
    """Narrow each fact to its files and tie it to lines still in the tree."""
    alive = frozenset(history.files)
    facts = [replace(f, paths=scope_paths(f, alive)) for f in facts]
    shas = sorted({_sha(f) for f in facts if _is_commit(f)})
    added = git.added_lines(history.root, shas)
    needed = {
        path: history.files[path] for f in facts for path in f.paths if path in alive
    }
    texts = git.read_blobs(history.root, needed.values())
    current = {
        path: [squash(line) for line in texts[blob].split("\n")]
        for path, blob in needed.items()
    }
    held = Counter(line for lines in current.values() for line in set(lines))
    common = frozenset(line for line, files in held.items() if files > 1)
    return [replace(f, anchors=_anchors(f, added, current, common)) for f in facts]


def _is_commit(fact: HistoryFact) -> bool:
    return fact.source.startswith(f"{COMMIT}:")


def _sha(fact: HistoryFact) -> str:
    """The hash of a commit; the whole source of another event, no commit's hash."""
    return fact.source.removeprefix(f"{COMMIT}:")


def _anchors(
    fact: HistoryFact,
    added: dict[str, dict[str, list[str]]],
    current: dict[str, list[str]],
    common: frozenset[str],
) -> tuple[Anchor, ...]:
    wrote = added.get(_sha(fact), {})
    return pick_anchors({p: wrote.get(p, []) for p in fact.paths}, current, common)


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
