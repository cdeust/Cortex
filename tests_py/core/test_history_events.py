"""What an event keeps of a commit, a ticket or a document (ADR-1148)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from mcp_server.core.history_events import commit_event, document_event, ticket_event
from mcp_server.core.history_model import (
    COMMIT,
    DOCUMENT,
    ISSUE,
    PULL_REQUEST,
    HistoryEvent,
)

_DATE = "2026-01-05T10:00:00Z"
_TRAILER = "Reviewed-by: Jane Roe <jane@example.com>"


@dataclass(frozen=True)
class _Commit:
    message: str
    paths: tuple[str, ...] = ()
    sha: str = "a" * 40
    date: str = _DATE


@dataclass(frozen=True)
class _Ticket:
    body: str
    title: str = "Upload lost"
    labels: tuple[str, ...] = ()
    comments: tuple[str, ...] = ()
    is_pull_request: bool = False
    number: int = 12
    created_at: str = _DATE


def test_a_commit_is_its_title_then_its_body_without_the_people():
    message = f"fix: retry \n\n The server\ncloses.\n\nThen it waits.\n\n{_TRAILER}\n"
    paths = ("src/client.py", "mail/jane@example.com.txt")
    assert commit_event(_Commit(message, paths)) == HistoryEvent(
        COMMIT,
        "a" * 40,
        _DATE,
        "fix: retry",
        "The server\ncloses.\n\nThen it waits.",
        ("src/client.py",),
    )


def test_a_ticket_is_its_labels_its_text_and_its_comments_in_that_order():
    ticket = _Ticket(
        f"It stops.\n{_TRAILER}",
        "Upload lost, says jane@example.com",
        ("bug", "ui"),
        ("Seen twice.", "Fixed."),
    )
    body = "Labels: bug, ui\n\nIt stops.\n\n\nSeen twice.\n\nFixed."
    assert ticket_event(ticket) == HistoryEvent(
        ISSUE, "12", _DATE, "Upload lost, says […]", body
    )


def test_a_pull_request_without_labels_is_its_text_alone():
    event = ticket_event(_Ticket("It stops.", is_pull_request=True))
    assert (event.kind, event.body) == (PULL_REQUEST, "It stops.")


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("---\nkind: adr\n---\n# Keep SQLite \n\n# Status\n\nDone.", "Keep SQLite"),
        ("## No main title\n\nText.", "stores.md"),
    ],
)
def test_a_document_has_its_first_title_or_the_name_of_its_file(text, title):
    path = "docs/adr/stores.md"
    raw = f"{text}\n\n{_TRAILER}\n"
    assert document_event(path, "b1", _DATE, raw) == HistoryEvent(
        DOCUMENT, f"{path}@b1", _DATE, title, text, (path,)
    )
