"""Put the history memory back at a past date, to see what it would have shown.

The memory is given only what was written before an instant, and its check reads
the tree of one commit instead of the working tree. Nothing after the revision
asked for is read, so a choice made here cannot use what came later.

Each fact is tied to the lines its own commit wrote, on the tree of that commit,
as in a ledger that is read again after every commit.

source: ADR-1148"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path

from mcp_server.core.history_check import CheckResult
from mcp_server.core.history_checker import HistoryChecker
from mcp_server.core.history_events import CommitText
from mcp_server.core.history_extract import is_fix
from mcp_server.core.history_model import (
    COMMIT,
    ISSUE,
    PULL_REQUEST,
    HistoryEvent,
    HistoryFact,
    parse_fact,
)
from mcp_server.core.history_repairs import is_code
from mcp_server.handlers.history_reading import History, anchor_facts
from mcp_server.infrastructure import history_git as git
from mcp_server.infrastructure.history_ledger import read_facts

_Z95 = 1.96  # source: normal quantile of a 95 % interval
# source: ADR-1148 — a repair in more files than this is a campaign: which file
# was opened for it, and why, is not known
_MAX_FILES = 5
# source: ADR-1148 — a ledger read the day before: a commit of the same hour is
# the same work, not a memory
_LAG = timedelta(days=1)


# A commit and a blob never change: hundreds of trees share most of them.
_message, _blob = cache(git.read_message), cache(git.read_blob)
_removed = cache(git.removed_files)


@dataclass(frozen=True)
class TreeAt:
    """The ``Repository`` a check asks, with one commit as its working tree."""

    rev: str
    files: dict[str, str] = field(repr=False)

    def list_commits(self, root: Path, rev: str) -> frozenset[str]:
        return git.list_commits(root, self.rev)

    def read_reverts(self, root: Path, rev: str) -> dict[str, str]:
        return git.read_reverts(root, self.rev)

    def read_message(self, root: Path, sha: str) -> CommitText:
        return _message(root, sha)

    def read_blob(self, root: Path, blob: str) -> str:
        return _blob(root, blob)

    def removed_files(self, root: Path, sha: str) -> frozenset[str]:
        return _removed(root, sha)

    def read_tree_file(self, root: Path, path: str) -> str | None:
        blob = self.files.get(path)
        return None if blob is None else _blob(root, blob)


def tree_at(root: Path, rev: str) -> TreeAt:
    return TreeAt(rev, git.list_files(root, rev))


def checker_at(history: History, rev: str) -> HistoryChecker:
    """The check of a fact as it would have run on the tree of ``rev``."""
    tickets = {
        source: event
        for source, event in history.events.items()
        if event.kind in (ISSUE, PULL_REQUEST)
    }
    return HistoryChecker(history.root, tickets, tree_at(history.root, rev))


def read_fact_file(path: Path) -> list[HistoryFact]:
    texts = [text for found in read_facts(path).values() for text in found]
    return [fact for fact in map(parse_fact, texts) if fact]


def as_written(history: History, facts: Iterable[HistoryFact]) -> list[HistoryFact]:
    """The facts of commits, tied to the files and lines of their own commit."""
    by_commit: dict[str, list[HistoryFact]] = defaultdict(list)
    for fact in facts:
        kind, _, sha = fact.source.partition(":")
        if kind == COMMIT and fact.source in history.events:
            paths = history.events[fact.source].paths
            by_commit[sha].append(replace(fact, paths=paths))
    found = []
    for sha, written in by_commit.items():
        then = History(history.root, sha, files=git.list_files(history.root, sha))
        found += anchor_facts(then, written)
    return found


def statuses(
    checker: HistoryChecker, facts: Sequence[HistoryFact]
) -> list[CheckResult]:
    return [checker.check(fact) for fact in facts]


def interval(found: int, asked: int) -> tuple[float, float, float]:
    """A share with its 95 % interval, percent.

    source: Wilson, "Probable inference, the law of succession, and statistical
    inference", JASA 22(158), 1927
    """
    if not asked:
        return 0.0, 0.0, 100.0
    share, square = found / asked, _Z95**2 / asked
    middle = (share + square / 2) / (1 + square)
    spread = share * (1 - share) + square / 4
    half = _Z95 * math.sqrt(spread / asked) / (1 + square)
    low, high = max(0.0, middle - half), min(1.0, middle + half)
    return round(100 * share, 1), round(100 * low, 1), round(100 * high, 1)


@dataclass(frozen=True)
class Repair:
    """A past repair, and what the memory held the day before it."""

    event: HistoryEvent
    before: str
    files: tuple[str, ...]
    facts: tuple[HistoryFact, ...]
    earlier: tuple[HistoryEvent, ...]


def day_before(date: str) -> str:
    then = datetime.fromisoformat(date.replace("Z", "+00:00")) - _LAG
    return then.strftime("%Y-%m-%dT%H:%M:%SZ")


def past_repairs(
    history: History, facts: Sequence[HistoryFact], since: str
) -> list[Repair]:
    """Repairs of code that existed, oldest first, from ``since`` on.

    ``earlier`` holds the repairs that came before, newest first."""
    root = history.root
    fixes = [e for e in history.events.values() if e.kind == COMMIT and is_fix(e)]
    fixes.sort(key=lambda event: (event.date, event.ref), reverse=True)
    found = []
    for event in reversed(fixes):
        if event.date < git.utc_instant(since):
            continue
        before = git.resolve_commit(root, f"{event.ref}^")
        tree = git.list_files(root, before)
        files = tuple(p for p in event.paths if p in tree and is_code(p))
        known = day_before(event.date)
        if 0 < len(files) <= _MAX_FILES:
            past = tuple(fact for fact in facts if fact.date < known)
            earlier = tuple(e for e in fixes if e.date < known)
            found.append(Repair(event, before, files, past, earlier))
    return found
