"""Read a repository's history with git, and only with git.

Every call runs on the local clone, with no configuration but the
repository's own, and never fetches: what the clone does not hold does not
exist for the reader. ``rev`` bounds everything that is read, so a history cut
at a date is read by passing the last commit before that date.

source: ADR-1148"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

# source: git-log(1), pretty formats — %x1e and %x1f are the ASCII record and
# unit separators, which no commit message holds
_RECORD, _UNIT = "\x1e", "\x1f"
_LOG_FORMAT = "--format=%x1e%H%x1f%cI%x1f%B%x1f"
_REVERTS = re.compile(r"This reverts commit ([0-9a-f]{7,40})")
_HEX = re.compile(r"[0-9a-f]{7,64}")
# source: ADR-1148 — one git call on a ten-year history; the longest measured,
# `git log --name-only` on 2 066 commits, took under two seconds
_TIMEOUT_S = 600

_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_NO_LAZY_FETCH": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "LC_ALL": "C.UTF-8",
}


class HistoryReadError(Exception):
    """git refused to answer; the message is git's own."""


@dataclass(frozen=True)
class CommitRecord:
    """One commit as git reports it: nothing about who wrote it is read."""

    sha: str
    date: str
    message: str
    paths: tuple[str, ...]


def _inherited() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def run_git(root: Path, args: list[str], stdin: str | None = None) -> str:
    """Output of one read-only git command, or ``HistoryReadError``."""
    try:
        done = subprocess.run(
            ["git", "--no-replace-objects", "-C", str(root), *args],
            input=stdin,
            env={**_inherited(), **_ENV},
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HistoryReadError(f"git {args[0]}: {exc}") from exc
    if done.returncode != 0:
        raise HistoryReadError(f"git {args[0]}: {done.stderr.strip()[:300]}")
    return done.stdout


def resolve_commit(root: Path, rev: str) -> str:
    """The full hash ``rev`` names; ``rev`` may not be read as an option."""
    return run_git(
        root, ["rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}"]
    ).strip()


def last_commit_before(root: Path, date: str, rev: str = "HEAD") -> str:
    """The commit of the first-parent line of ``rev`` that stood at ``date``."""
    tip = resolve_commit(root, rev)
    found = run_git(
        root, ["rev-list", "-1", "--first-parent", f"--before={date}", tip]
    ).strip()
    if not found:
        raise HistoryReadError(f"no commit before {date}")
    return found


def read_commits(root: Path, rev: str) -> Iterator[CommitRecord]:
    """Every commit reachable from ``rev`` but the merges, newest first."""
    out = run_git(
        root,
        ["log", "--no-merges", "--name-only", _LOG_FORMAT, resolve_commit(root, rev)],
    )
    for record in out.split(_RECORD)[1:]:
        sha, date, message, names = record.split(_UNIT, 3)
        paths = tuple(line for line in names.split("\n") if line.strip())
        yield CommitRecord(sha, date, message.strip(), paths)


def reverted_commits(commits: Iterable[CommitRecord]) -> dict[str, str]:
    """Prefix of each reverted hash, as written, to the commit reverting it."""
    return {
        prefix: commit.sha
        for commit in commits
        for prefix in _REVERTS.findall(commit.message)
    }


def list_files(root: Path, rev: str) -> dict[str, str]:
    """Path to blob hash of every file of ``rev``."""
    out = run_git(root, ["ls-tree", "-r", "-z", resolve_commit(root, rev)])
    files = {}
    for entry in filter(None, out.split("\0")):
        meta, _, path = entry.partition("\t")
        _mode, kind, blob = meta.split()
        if kind == "blob":
            files[path] = blob
    return files


def read_blob(root: Path, blob: str) -> str:
    if not _HEX.fullmatch(blob):
        raise HistoryReadError(f"not an object name: {blob!r}")
    return run_git(root, ["cat-file", "blob", blob])


def read_blobs(root: Path, blobs: Iterable[str]) -> dict[str, str]:
    """Many blobs in one git process; a name git does not hold is left out."""
    wanted = sorted(set(blobs))
    done = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(root), "cat-file", "--batch"],
        input="".join(f"{blob}\n" for blob in wanted).encode("ascii"),
        env={**_inherited(), **_ENV},
        capture_output=True,
        timeout=_TIMEOUT_S,
        check=False,
    )
    if done.returncode != 0:
        raise HistoryReadError(f"git cat-file: {done.stderr[:300]!r}")
    found, at, out = {}, 0, done.stdout
    while at < len(out):
        end = out.index(b"\n", at)
        name, kind, *size = out[at:end].decode("ascii").split()
        at = end + 1
        if size:
            found[name] = out[at : at + int(size[0])].decode("utf-8", "replace")
            at += int(size[0]) + 1
    return found


def read_message(root: Path, sha: str) -> CommitRecord:
    """One commit by its full hash, the way ``read_commits`` yields it."""
    if not _HEX.fullmatch(sha):
        raise HistoryReadError(f"not an object name: {sha!r}")
    out = run_git(
        root,
        ["log", "--no-walk", "--name-only", _LOG_FORMAT, f"{sha}^{{commit}}"],
    )
    full, date, message, names = out.split(_RECORD, 1)[1].split(_UNIT, 3)
    return CommitRecord(
        full,
        date,
        message.strip(),
        tuple(line for line in names.split("\n") if line.strip()),
    )


def added_lines(root: Path, shas: list[str]) -> dict[str, dict[str, list[str]]]:
    """For each commit, the lines it added to each file."""
    if not shas:
        return {}
    out = run_git(
        root,
        [
            "log",
            "--no-walk=unsorted",
            "--stdin",
            "-p",
            "--unified=0",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            "--format=%x1e%H",
        ],
        "\n".join(shas) + "\n",
    )
    return {
        record.split("\n", 1)[0].strip(): _added_by_file(record)
        for record in out.split(_RECORD)[1:]
    }


def _added_by_file(patch: str) -> dict[str, list[str]]:
    added: dict[str, list[str]] = {}
    path = ""
    for line in patch.split("\n"):
        if line.startswith("+++ "):
            path = line[6:].strip() if line.startswith("+++ b/") else ""
        elif line.startswith("+") and path:
            added.setdefault(path, []).append(line[1:])
    return added


def read_reverts(root: Path, rev: str) -> dict[str, str]:
    """``reverted_commits`` of ``rev``, read without walking every message."""
    out = run_git(
        root,
        ["log", "--grep=This reverts commit", _LOG_FORMAT, resolve_commit(root, rev)],
    )
    records = (record.split(_UNIT) for record in out.split(_RECORD)[1:])
    return reverted_commits(CommitRecord(r[0], r[1], r[2], ()) for r in records)


def read_tree_file(root: Path, path: str) -> str | None:
    """A file of the working tree; None when it is absent or outside ``root``."""
    target = (root / path).resolve()
    if not target.is_relative_to(root.resolve()) or not target.is_file():
        return None
    return target.read_text(encoding="utf-8", errors="replace")
