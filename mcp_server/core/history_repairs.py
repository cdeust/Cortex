"""Which files were repaired most, and by what: where the next bug is likely.

A file repaired often is repaired again, and the count of past repairs is a
sufficient order: measured on this repository by
``benchmarks/history/announce_files.py``, where the count of past changes does
as well.

source: ADR-1148 ; Rahman, Posnett, Hindle, Barr, Devanbu, "BugCache for
Inspections: Hit or Miss?", ESEC/FSE 2011: for inspection, the cache was not much
better than files ordered by their number of closed bugs"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Set
from dataclasses import dataclass

from mcp_server.core.history_extract import is_fix, is_revert
from mcp_server.core.history_model import COMMIT, HistoryEvent
from mcp_server.core.history_scope import is_noise, is_test

# source: ADR-1148 — one repair is an accident; the file is announced at two
_MIN_REPAIRS = 2
# A version bump inside a repair touches these; the bug was elsewhere (ADR-1148).
_NOT_CODE = re.compile(
    r"\.(?:json|toml|ya?ml|lock|cfg|ini|md|rst|txt)$|(?:^|/)\.[^/]+$"
)


@dataclass(frozen=True)
class Repairs:
    """The commits that repaired one file, newest first."""

    path: str
    events: tuple[HistoryEvent, ...]


def is_code(path: str) -> bool:
    """A file a bug can live in: not a test, a manifest or a text."""
    return not (is_test(path) or is_noise(path) or _NOT_CODE.search(path))


def repairs(events: Iterable[HistoryEvent], alive: Set[str]) -> list[Repairs]:
    """Living source files repaired at least twice, most repaired first."""
    found: dict[str, list[HistoryEvent]] = defaultdict(list)
    for event in events:
        if event.kind != COMMIT or not (is_fix(event) or is_revert(event)):
            continue
        for path in event.paths:
            if path in alive and is_code(path):
                found[path].append(event)
    listed = [
        Repairs(path, tuple(sorted(by, key=lambda e: (e.date, e.ref), reverse=True)))
        for path, by in found.items()
        if len(by) >= _MIN_REPAIRS
    ]
    return sorted(listed, key=lambda r: (-len(r.events), r.path))
