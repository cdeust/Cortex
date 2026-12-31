"""Turn what a repository or a tracker returned into cleaned, redacted events.

The same function builds the event when the history is read and when a fact's
check opens the source again: a quote is always compared with the same text.

source: ADR-1148"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Protocol

from mcp_server.core.history_model import (
    COMMIT,
    DOCUMENT,
    ISSUE,
    PULL_REQUEST,
    HistoryEvent,
)
from mcp_server.core.history_text import clean_text, cleaned


class CommitText(Protocol):
    """What an event needs of a commit (``infrastructure.history_git``)."""

    @property
    def sha(self) -> str: ...
    @property
    def date(self) -> str: ...
    @property
    def message(self) -> str: ...
    @property
    def paths(self) -> tuple[str, ...]: ...


class TicketText(Protocol):
    """What an event needs of a ticket (``infrastructure.history_tickets``)."""

    @property
    def number(self) -> int: ...
    @property
    def is_pull_request(self) -> bool: ...
    @property
    def created_at(self) -> str: ...
    @property
    def title(self) -> str: ...
    @property
    def body(self) -> str: ...
    @property
    def labels(self) -> Sequence[str]: ...
    @property
    def comments(self) -> Sequence[str]: ...


def commit_event(record: CommitText) -> HistoryEvent:
    title, _, body = cleaned(record.message).partition("\n")
    # A file named after an address is left out: a path is stored as it is.
    paths = tuple(path for path in record.paths if clean_text(path) == path)
    return HistoryEvent(
        COMMIT, record.sha, record.date, title.strip(), body.strip(), paths
    )


def ticket_event(ticket: TicketText) -> HistoryEvent:
    parts = [ticket.body, *ticket.comments]
    if ticket.labels:
        parts.insert(0, f"Labels: {', '.join(ticket.labels)}")
    return HistoryEvent(
        PULL_REQUEST if ticket.is_pull_request else ISSUE,
        str(ticket.number),
        ticket.created_at,
        cleaned(ticket.title),
        cleaned("\n\n".join(parts)),
    )


def document_event(path: str, blob: str, date: str, raw: str) -> HistoryEvent:
    text = cleaned(raw)
    heading = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
    title = heading.group(1).strip() if heading else path.rsplit("/", 1)[-1]
    return HistoryEvent(DOCUMENT, f"{path}@{blob}", date, title, text, (path,))
