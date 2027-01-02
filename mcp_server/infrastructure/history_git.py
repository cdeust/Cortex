"""Read a repository's history with git, and only with git.

Every call runs on the local clone and never fetches: what the clone does not
hold does not exist for the reader. The user's git configuration is not read,
and the repository's own may not change the shape of an answer (``_PLAIN``).
``rev`` bounds everything that is read, so a history cut at a date is read by
passing the last commit before that date. Dates are UTC, written as GitHub
writes them, so that two of them compare as text.

source: ADR-1148"""

from __future__ import annotations

import io
import os
import re
import subprocess
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

# source: git-log(1), pretty formats and -z. A message or a path can hold any
# byte but NUL, so only NUL can separate records that a message cannot forge:
# three in a row stand between two commits and nowhere else ("=" keeps an empty
# message from making a third).
_BETWEEN = "\0\0\0"
_LOG_FORMAT = ("-z", "--format=%x00%x00%H%x00%cd%x00=%B%x00")
_DATES = "--date=format-local:%Y-%m-%dT%H:%M:%SZ"
_REVERTS = re.compile(r"This reverts commit ([0-9a-f]{7,64})(, reversing)?")
_ADDED_TO = re.compile(r"^\+\+\+ b/(.*)", re.MULTILINE)
_HEX = re.compile(r"[0-9a-f]{7,64}")
# source: ADR-1148 — operational cap; `git log --name-only` on the 18 591 commits
# of sqlalchemy took 46 s, measured 2026-12-31 on 4 cores
_TIMEOUT_S = 600

# What a repository's own configuration could change in the answers read here
# (git-config(1), sections core, diff, i18n and log).
_PLAIN = [
    "-c", "core.quotePath=false", "-c", "diff.mnemonicPrefix=false",
    "-c", "diff.noprefix=false", "-c", "diff.relative=false",
    "-c", "i18n.logOutputEncoding=UTF-8", "-c", "log.showRoot=true",
    "-c", "log.showSignature=false",
]  # fmt: skip
_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_NO_LAZY_FETCH": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "LC_ALL": "C.UTF-8",
    "TZ": "UTC",
}


class HistoryReadError(OSError):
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


def _run(root: Path, args: list[str], stdin: str) -> bytes:
    try:
        done = subprocess.run(
            ["git", "--no-replace-objects", "-C", str(root), *_PLAIN, *args],
            input=stdin.encode(),
            env={**_inherited(), **_ENV},
            capture_output=True,
            timeout=_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HistoryReadError(f"git {args[0]}: {exc}") from exc
    if done.returncode != 0:
        said = done.stderr.decode(errors="replace").strip()
        raise HistoryReadError(f"git {args[0]}: {said[:300]}")
    return done.stdout


def run_git(root: Path, args: list[str], stdin: str = "") -> str:
    """Output of one read-only git command, or ``HistoryReadError``.

    A carriage return stays one: read as a line end, it would let a line of a
    file or of a message pass for a line of git's.
    """
    return _run(root, args, stdin).decode(errors="replace")  # UTF-8, the default


def path_in_clone(root: Path) -> str:
    """Where ``root`` lies in the clone it belongs to; "" when it is its root."""
    return run_git(root, ["rev-parse", "--show-prefix"]).strip("\n")


def resolve_commit(root: Path, rev: str) -> str:
    """The full hash ``rev`` names; ``rev`` may not be read as an option."""
    return run_git(
        root, ["rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}"]
    ).strip()


def utc_instant(date: str) -> str:
    """An ISO 8601 date as one UTC instant; ``ValueError`` when it is not one.

    A day alone is its first instant. git would take it at the time of day the
    command runs, and any other text as now.
    """
    moment = datetime.fromisoformat(date)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def last_commit_before(root: Path, date: str, rev: str = "HEAD") -> str:
    """The commit of the first-parent line of ``rev`` that stood at ``date``."""
    tip, until = resolve_commit(root, rev), f"--before={utc_instant(date)}"
    found = run_git(root, ["rev-list", "-1", "--first-parent", until, tip]).strip()
    if not found:
        raise HistoryReadError(f"no commit before {date}")
    return found


def _log(root: Path, args: list[str]) -> Iterator[CommitRecord]:
    out = run_git(root, ["log", _DATES, *_LOG_FORMAT, *args])
    for record in f"\0{out}".split(_BETWEEN)[1:]:
        head, _, names = record.strip("\0").partition("\0\0\n")
        sha, date, message = head.split("\0")
        paths = tuple(names.split("\0")) if names else ()
        yield CommitRecord(sha, date, message[1:].strip(), paths)


def read_commits(root: Path, rev: str, merges: bool = False) -> Iterator[CommitRecord]:
    """Every commit reachable from ``rev`` but the merges, newest first; or the merges
    alone, which git lists without a path."""
    kind = "--merges" if merges else "--no-merges"
    return _log(root, [kind, "--name-only", resolve_commit(root, rev)])


def list_commits(root: Path, rev: str) -> frozenset[str]:
    """The hash of every commit reachable from ``rev``."""
    return frozenset(run_git(root, ["rev-list", resolve_commit(root, rev)]).split())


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
    asked = "".join(f"{blob}\n" for blob in sorted(set(blobs)))
    found, out = {}, io.BytesIO(_run(root, ["cat-file", "--batch"], asked))
    for header in out:
        name, _kind, *size = header.decode().split()
        if size:
            found[name] = out.read(int(size[0])).decode(errors="replace")
            out.read(1)  # the line end git writes after a file
    return found


def read_message(root: Path, sha: str) -> CommitRecord:
    """One commit by its full hash, the way ``read_commits`` yields it."""
    if not _HEX.fullmatch(sha):
        raise HistoryReadError(f"not an object name: {sha!r}")
    return next(_log(root, ["--no-walk", "--name-only", f"{sha}^{{commit}}"]))


def removed_files(root: Path, sha: str) -> frozenset[str]:
    """The files a commit took out of the tree; one it renamed is not of them."""
    if not _HEX.fullmatch(sha):
        raise HistoryReadError(f"not an object name: {sha!r}")
    asked = ["-r", "-M", "--root", "--no-commit-id", "--diff-filter=D"]
    out = run_git(root, ["diff-tree", *asked, "--name-only", "-z", sha])
    return frozenset(filter(None, out.split("\0")))


def added_lines(root: Path, shas: list[str]) -> dict[str, dict[str, list[str]]]:
    """For each commit, the lines it added to each file."""
    if not shas:
        return {}
    out = run_git(
        root,
        [
            "log", "--no-walk=unsorted", "--stdin", "--unified=0", "--no-color",
            "--no-ext-diff", "--no-textconv", "--no-renames", "--format=commit %H",
        ],
        "\n".join(shas) + "\n",
    )  # fmt: skip
    # No line of a file can start a record: in a patch it follows a sign.
    records = re.split(r"^commit ", out, flags=re.MULTILINE)[1:]
    return {
        sha: _added_by_file(patch)
        for sha, _, patch in (record.partition("\n") for record in records)
    }


def _added_by_file(patch: str) -> dict[str, list[str]]:
    """Lines added per file. The name of a file stands before its first hunk, so
    an added line that looks like a file header stays a line. A file whose name
    git writes in quotes is left out."""
    added: dict[str, list[str]] = {}
    for part in re.split(r"^diff --git ", patch, flags=re.MULTILINE)[1:]:
        head, _, hunks = part.partition("\n@@ ")
        name = _ADDED_TO.search(head)
        lines = [line[1:] for line in hunks.split("\n") if line.startswith("+")]
        if name and lines:
            added[name[1].strip()] = lines
    return added


def _brought_by(root: Path, merge: str) -> list[str]:
    """The commits a merge brought; none when the clone does not hold it."""
    try:
        return run_git(root, ["rev-list", f"{merge}^1..{merge}"]).split()
    except HistoryReadError:
        return []


def read_reverts(root: Path, rev: str) -> dict[str, str]:
    """Each reverted hash, as written, to the commit of ``rev`` reverting it.

    A revert that was reverted in turn no longer counts, and reverting a merge
    reverts every commit it had brought.
    """
    asked = ["--topo-order", "--grep=This reverts commit", resolve_commit(root, rev)]
    found: dict[str, str] = {}
    for commit in _log(root, asked):  # a revert comes before what it reverts
        if any(commit.sha.startswith(prefix) for prefix in found):
            continue
        for reverted, merge in _REVERTS.findall(commit.message):
            for sha in [reverted, *(_brought_by(root, reverted) if merge else [])]:
                found.setdefault(sha, commit.sha)
    return found


def read_tree_file(root: Path, path: str) -> str | None:
    """A file of the working tree; None when it is absent or outside ``root``.

    It is read the way ``read_blob`` reads the same file of a commit."""
    target = root / path_inside(root, path)
    try:
        if not target.is_file():
            return None  # a pipe would never end
        return target.read_bytes().decode(errors="replace")
    except OSError:
        return None  # not readable


def path_inside(root: Path, name: str) -> str:
    """``name``, relative or absolute, as a path from ``root``; "" when it leads
    elsewhere, links followed."""
    try:
        path = (root / name).resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError, RuntimeError):
        return ""  # outside, a name no file can have, or a loop of links
    return "" if path == "." else path
