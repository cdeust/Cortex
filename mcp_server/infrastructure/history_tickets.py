"""Read tickets from a local export: issues, pull requests and their comments.

The export is a folder of JSON files, each a list of records in the shape the
GitHub REST API returns (``/repos/{owner}/{repo}/issues?state=all`` lists pull
requests too, ``/issues/comments`` their discussion). No network is used here:
``scripts/export_history_tickets.py`` writes the folder. Who wrote a record is
not read.

A cut date drops every record created after it, every comment written after
it, and every record edited after it: GitHub returns only the last text of a
ticket, so a text edited after the cut may say what happened after the cut.

source: ADR-1148 ; https://docs.github.com/en/rest/issues/issues"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mcp_server.infrastructure.history_git import utc_instant


@dataclass
class TicketRecord:
    """One issue or pull request with the comments written on it."""

    number: int
    is_pull_request: bool
    created_at: str
    updated_at: str
    closed_at: str
    title: str
    body: str
    labels: tuple[str, ...] = ()
    comments: list[str] = field(default_factory=list)


def _records(folder: Path) -> Iterator[dict[str, Any]]:
    for file in sorted(folder.glob("*.json")):
        loaded = json.loads(file.read_text(encoding="utf-8"))
        if not isinstance(loaded, list):
            raise ValueError(f"{file}: expected a list of records")
        yield from loaded


def _date(raw: dict[str, Any]) -> str:
    """When the record was last written; a record with no date is refused, since
    nothing would say that it is not from after the cut."""
    date = raw.get("updated_at") or raw.get("created_at")
    if not date:
        raise ValueError(f"a record has no date: {raw.get('url') or raw.get('id')}")
    return date


def _ticket(raw: dict[str, Any]) -> TicketRecord:
    return TicketRecord(
        number=int(raw["number"]),
        is_pull_request="pull_request" in raw or "merged_at" in raw,
        created_at=raw.get("created_at") or _date(raw),
        updated_at=_date(raw),
        closed_at=raw.get("closed_at") or "",
        title=raw.get("title") or "",
        body=raw.get("body") or "",
        labels=tuple(label["name"] for label in raw.get("labels") or []),
    )


def _is_person(raw: dict[str, Any]) -> bool:
    return (raw.get("user") or {}).get("type") != "Bot"


def read_tickets(folder: Path, until: str = "") -> list[TicketRecord]:
    """Tickets of the export, by number; ``until`` is an ISO 8601 date.

    GitHub writes its dates as UTC instants, so they compare as text."""
    if not folder.is_dir():
        raise FileNotFoundError(f"no ticket export at {folder}")
    limit = utc_instant(until) if until else ""
    tickets: dict[int, TicketRecord] = {}
    comments: list[tuple[str, int, str]] = []
    for raw in _records(folder):
        if limit and _date(raw) > limit:
            continue
        if "issue_url" in raw:
            if _is_person(raw) and raw.get("body"):
                number = int(raw["issue_url"].rsplit("/", 1)[-1])
                written = raw.get("created_at") or _date(raw)
                comments.append((written, number, raw["body"]))
        elif "number" in raw:
            ticket = _ticket(raw)
            tickets[ticket.number] = ticket
    for _written, number, body in sorted(comments):
        if number in tickets:
            tickets[number].comments.append(body)
    return [tickets[number] for number in sorted(tickets)]
