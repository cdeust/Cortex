"""Commits after the cut that could become tasks, by what they change.

source: PROTOCOL.md, "What a task is", points 1 and 2"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from mcp_server.core.history_scope import is_noise
from mcp_server.infrastructure.history_git import list_files, run_git

MAX_SOURCE_FILES = 5  # source: PROTOCOL.md, "What a task is", point 2
MAX_SOURCE_LINES = 200  # source: PROTOCOL.md, "What a task is", point 2

_RECORD, _UNIT = "\x1e", "\x1f"
_TEST_FILE = re.compile(
    r"(?:^|/)(?:tests?|tests_\w+)/|(?:^|/)(?:test_[^/]*|[^/]*_test|conftest)\.py$"
)
_TEST_MODULE = re.compile(r"(?:^|/)(?:test_[^/]*|[^/]*_test)\.py$")
_NOT_SOURCE = re.compile(
    r"\.(?:md|rst|txt|adoc|1|5|8)$|(?:^|/)(?:docs?|changelogs?|changes|news|"
    r"newsfragments|releasenotes|examples|\.[^/]+)/|(?:^|/)\.[^/]+$|(?:^|/)LICENSE",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Candidate:
    """A commit that changes source and tests, within the size bound."""

    sha: str
    parent: str
    date: str
    message: str
    source: tuple[str, ...]
    tests: tuple[str, ...]
    lines: int


@dataclass(frozen=True)
class _Change:
    path: str
    lines: int
    kept: bool  # the file exists after the commit


def is_test_file(path: str) -> bool:
    return bool(_TEST_FILE.search(path))


def is_test_module(path: str) -> bool:
    """A file pytest collects under its default names."""
    return bool(_TEST_MODULE.search(path))


def is_source(path: str) -> bool:
    return not (is_test_file(path) or is_noise(path) or _NOT_SOURCE.search(path))


def _changes(block: str) -> list[_Change]:
    """The ``--raw --numstat`` lines of one commit."""
    status, changes = {}, []
    for line in block.split("\n"):
        if line.startswith(":"):
            meta, path = line.split("\t", 1)
            status[path] = meta.split()[-1]
        elif line:
            added, removed, path = line.split("\t", 2)
            lines = sum(int(n) for n in (added, removed) if n != "-")
            changes.append(_Change(path, lines, status[path] != "D"))
    return changes


def commits_after(
    root: Path, cut_sha: str, tip: str
) -> Iterator[tuple[str, list[str], str, str, list[_Change]]]:
    out = run_git(
        root,
        [
            "-c", "core.quotePath=false", "log", "--no-merges", "--no-renames",
            "--raw", "--numstat", "--format=%x1e%H%x1f%P%x1f%cI%x1f%B%x1f",
            f"{cut_sha}..{tip}",
        ],
    )  # fmt: skip
    for record in out.split(_RECORD)[1:]:
        sha, parents, date, message, block = record.split(_UNIT, 4)
        yield sha, parents.split(), date, message.strip(), _changes(block)


def _reason(source: list[_Change], tests: list[_Change], old: set[str]) -> str:
    if not any(is_test_module(c.path) and c.kept for c in tests):
        return "no test module"
    if not any(c.path.endswith(".py") and c.path in old for c in source):
        return "no source file of the cut"
    if len(source) > MAX_SOURCE_FILES:
        return "too many source files"
    if sum(c.lines for c in source) > MAX_SOURCE_LINES:
        return "too many source lines"
    return ""


def find_candidates(
    root: Path, cut_sha: str, cut_date: str, tip: str
) -> tuple[list[Candidate], Counter[str]]:
    """Every commit that could be a task, and why the others cannot."""
    old = set(list_files(root, cut_sha))
    cut = datetime.fromisoformat(cut_date)
    kept, dropped = [], Counter()
    for sha, parents, date, message, changes in commits_after(root, cut_sha, tip):
        source = [c for c in changes if is_source(c.path)]
        tests = [c for c in changes if is_test_file(c.path)]
        reason = _reason(source, tests, old)
        if not reason and datetime.fromisoformat(date) <= cut:
            reason = "written before the cut"
        if reason:
            dropped[reason] += 1
            continue
        kept.append(
            Candidate(
                sha, parents[0], date, message,
                tuple(c.path for c in source),
                tuple(c.path for c in tests if c.kept),
                sum(c.lines for c in source),
            )
        )  # fmt: skip
    return kept, dropped
