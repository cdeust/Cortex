"""Handler: search_history -- find a decision anywhere in a repository's archive.

source: ADR-1160"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from mcp_server.core.history_archive import (
    Bounds,
    in_time,
    said_title,
    told_once,
)
from mcp_server.core.history_check import BROKEN, CheckResult
from mcp_server.core.history_checker import HistoryChecker
from mcp_server.core.history_model import (
    COMMIT,
    DECISION,
    DOCUMENT,
    HistoryEvent,
    HistoryFact,
)
from mcp_server.handlers import _write_scope as scope
from mcp_server.handlers._telemetry_wrap import instrument
from mcp_server.handlers._tool_meta import READ_ONLY
from mcp_server.handlers.history_search import Archive, load_archive
from mcp_server.infrastructure import history_git
from mcp_server.infrastructure.history_archive_file import archive_stamp
from mcp_server.infrastructure.history_ledger import ledger_dir

# source: ADR-1160 -- choices, so that a page stays under about 2 000 words
_HITS, _DOCUMENTS, _TITLES, _CHARS = 15, 5, 100, 6000
# Events shown beside the one that is opened. Of nine decisions agents had missed, three
# stood first or second beside an event they had named, and the next one eighth.
# source: ADR-1160 -- a choice, above the second and below the eighth
_NEIGHBOURS = 5
# source: ADR-1160 -- a choice: the titles of 99 % of the commits are shorter
_TITLE_CHARS = 160
# source: git hashes are looked up by prefix; GitHub links one from seven digits on
_HASH_CHARS = 12

schema = {
    "title": "Search history",
    "annotations": READ_ONLY,
    "description": (
        "Find a decision in the whole archive of this repository: every commit, merge, "
        "issue, pull request and document that `ingest_history` read. Use it to answer "
        "'why is it so', 'did we decide', 'since when'. `query`: the question, or the "
        "words the author would have used (the function, the option, the tool's own "
        "name). When the first page does not answer, try other words, then the "
        "next `page`, then no query at all: every title of a period or of a `path`, in "
        "order, so nothing is out of reach. `source` opens one event whole, with the "
        "five closest to it in meaning under `near`. A matter is often decided "
        "several times: read those too, and the dates; the last one rules. Each "
        "quote is checked in its source as it is returned; `check` says when that was "
        "reverted or a document no longer says it, and `meaning` whether the local "
        "embedding model was asked too. No language model. Distinct from "
        "`recall_history` (the few facts that apply to a task, or silence) and "
        "`recall` (session memories)."
    ),
    "inputSchema": {
        "type": "object",
        "required": [],
        "properties": {
            "query": {
                "type": "string",
                "description": "The question, or the words to look for.",
            },
            "source": {
                "type": "string",
                "description": "One event to open: commit:<hash>, pr:12, doc:<path>.",
            },
            "since": {"type": "string", "description": "ISO date, included."},
            "until": {"type": "string", "description": "ISO date, left out."},
            "path": {
                "type": "string",
                "description": "Only the events that changed a path holding this text.",
            },
            "page": {
                "type": "integer",
                "default": 1,
                "minimum": 1,
                "description": "Page of the answer.",
            },
            "directory": {
                "type": "string",
                "description": "Root of the clone; defaults to the session's project.",
            },
        },
    },
}


def _name(event: HistoryEvent) -> str:
    """The source as it is shown, and as ``source`` takes it back."""
    if event.kind == COMMIT:
        return f"{COMMIT}:{event.ref[:_HASH_CHARS]}"
    if event.kind == DOCUMENT:
        return f"{DOCUMENT}:{event.ref.rpartition('@')[0]}"
    return event.source


def _title(event: HistoryEvent) -> str:
    title = said_title(event)
    return title if len(title) <= _TITLE_CHARS else f"{title[:_TITLE_CHARS]}…"


def _pages(total: int, size: int) -> int:
    return -(-total // size)


class _Reader:
    """Shows events of one archive, each with its check run now."""

    def __init__(self, root: Path, events: Sequence[HistoryEvent]) -> None:
        tickets = {e.source: e for e in events if e.kind not in (COMMIT, DOCUMENT)}
        self._checker = HistoryChecker(root, tickets, history_git)
        self._events = events

    def _check(self, event: HistoryEvent, quote: str) -> CheckResult:
        said = HistoryFact(DECISION, event.title, quote, event.source, event.date)
        return self._checker.check(said)

    def hit(self, number: int, extract: str, others: Sequence[int]) -> dict[str, Any]:
        event = self._events[number]
        quote = extract or event.title
        verdict = self._check(event, quote)
        shown: dict[str, Any] = {
            "source": _name(event),
            "date": event.date[:10],
            "title": _title(event),
            "quote": quote,
            "check": {"status": verdict.status, "detail": verdict.detail},
        }
        if others:
            shown["also"] = [_name(self._events[other]) for other in others]
        return shown

    def whole(self, event: HistoryEvent, page: int) -> dict[str, Any]:
        verdict = self._check(event, event.title)
        text = event.text
        return {
            "source": _name(event),
            "date": event.date[:10],
            "text": text[(page - 1) * _CHARS : page * _CHARS],
            "pages": _pages(len(text), _CHARS),
            "files": list(event.paths),
            "check": {"status": verdict.status, "detail": verdict.detail},
        }


def _line(event: HistoryEvent) -> str:
    return f"{event.date[:10]} {_name(event)} {_title(event)}"


def _near(archive: Archive, number: int) -> list[str]:
    """The closest events that say something else: an earlier or a later decision on
    the same matter is one of them more often than it is found by another search."""
    order = [number, *archive.neighbours(number)]
    _itself, *others = told_once(order, archive.events)
    return [_line(archive.events[n]) for n, _same in others[:_NEIGHBOURS]]


def _open(archive: Archive, reader: _Reader, source: str, page: int) -> dict[str, Any]:
    """The events ``source`` names; a hash may be given by its first digits."""
    named = [
        number
        for number, event in enumerate(archive.events)
        if source in (event.source, _name(event))
        or (event.kind == COMMIT and event.source.startswith(source))
    ]
    if len(named) != 1:
        return {"status": "not_found" if not named else "ambiguous", "events": []}
    (number,) = named
    whole = reader.whole(archive.events[number], page)
    return {"status": "ok", "events": [whole], "near": _near(archive, number)}


def _list(archive: Archive, bounds: Bounds, page: int) -> dict[str, Any]:
    """Every title within the bounds, oldest first."""
    order = in_time(archive.events, bounds)
    shown = (archive.events[n] for n in order[(page - 1) * _TITLES : page * _TITLES])
    return {
        "status": "ok" if order else "nothing_found",
        "total": len(order),
        "pages": _pages(len(order), _TITLES),
        "events": [_line(event) for event in shown],
    }


def _page_of(
    archive: Archive, reader: _Reader, found: dict[int, str], page: int, size: int
) -> dict[str, Any]:
    """One page of what was found; an event whose words are not in its source any more
    is withheld and counted."""
    told = told_once(found, archive.events)
    hits = [
        reader.hit(number, found[number], others)
        for number, others in told[(page - 1) * size : page * size]
    ]
    kept = [hit for hit in hits if hit["check"]["status"] != BROKEN]
    return {
        "events": kept,
        "total": len(told),
        "pages": _pages(len(told), size),
        "withheld": len(hits) - len(kept),
    }


def _search(
    archive: Archive, reader: _Reader, query: str, bounds: Bounds, page: int
) -> dict[str, Any]:
    """What is closest to ``query``: what happened, and apart from it what the
    documents say, which are long and would fill the page."""
    happened: dict[int, str] = {}
    written: dict[int, str] = {}
    found, meaning = archive.find(query)
    for number, extract in found.items():
        event = archive.events[number]
        if bounds.admits(event):
            (written if event.kind == DOCUMENT else happened)[number] = extract
    events = _page_of(archive, reader, happened, page, _HITS)
    documents = _page_of(archive, reader, written, page, _DOCUMENTS)
    shown = events["events"] or documents["events"]
    status = "ok" if shown else "nothing_found"
    return {"status": status, **events, "documents": documents, "meaning": meaning}


async def _handler_impl(args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Open, list or search, in the archive of one project."""
    args = args or {}
    root = Path(args.get("directory") or scope.session_directory()).expanduser()
    root = root.resolve()
    stamp = archive_stamp(ledger_dir(root))
    if not stamp:
        return {"status": "no_archive", "events": [], "reason": "run ingest_history"}
    archive = load_archive(root, stamp)
    page = max(1, int(args.get("page") or 1))
    bounds = Bounds(*(str(args.get(k) or "") for k in ("since", "until", "path")))
    if source := str(args.get("source") or ""):
        return _open(archive, _Reader(root, archive.events), source, page)
    if query := str(args.get("query") or ""):
        reader = _Reader(root, archive.events)
        return _search(archive, reader, query, bounds, page)
    return _list(archive, bounds, page)


handler = instrument("search_history", _handler_impl, result_count_key="events")

__all__ = ["handler", "schema"]
