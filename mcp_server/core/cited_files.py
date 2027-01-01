"""What became of the files a memory cites — pure logic, no I/O.

A cited path that is absent today proves nothing by itself: the memory may
cite it in short form, or may be about its removal. Only a file seen when the
memory was written can be said to have gone or changed since.

source: ADR-1153"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping

from mcp_server.shared.cited_file_types import CitedFile, Seen

# What one cited path has become.
SAME = "same"
CHANGED = "changed"
GONE = "gone"
ABSENT = "absent"  # missing now, and not known to have been there
REMOVAL_TOLD = "removal_told"  # missing now, as the memory itself says
UNCOMPARED = "uncompared"  # there now, with nothing to compare it with
UNREACHABLE = "unreachable"  # its project is not on this machine

# Neither confirmed nor refuted: the reference keeps the middle grade.
UNCONFIRMED = frozenset({CHANGED, UNCOMPARED, UNREACHABLE, REMOVAL_TOLD})


# (path, root) -> what is there; None when the root is not on this machine.
Look = Callable[[str, str], "Seen | None"]

_SENTENCE_END_RE = re.compile(r"(?<=[.;!?])\s+|\n\s*\n|\n\s*[-*]\s")

# source: ADR-1153 -- measured on two real histories, English and French
_REMOVAL_RE = re.compile(
    r"\b(?:remov|delet|drop|retir|renam|replac|supersed|purg"
    r"|supprim|enlev|renomm|remplac|déplac)\w*"
    r"|\bmov(?:e|ed|es|ing)\b|\bno longer\b|\bn'existe plus\b|\bgit rm\b",
    re.IGNORECASE,
)


def tells_removal(content: str, path: str) -> bool:
    """True when a sentence citing ``path`` speaks of a removal or a move.

    ``path`` is written with "/", whatever the content uses."""
    for sentence in _SENTENCE_END_RE.split(content.replace("\\", "/")):
        # a file name such as docs/remove_user.md speaks of no removal
        words = " ".join(word for word in sentence.split() if "/" not in word)
        if path in sentence and _REMOVAL_RE.search(words):
            return True
    return False


def _status(content: str, path: str, past: Seen | None, now: Seen | None) -> str:
    if now is None:
        return UNREACHABLE
    if now.present:
        if past is None or not (past.digest and now.digest):
            return UNCOMPARED
        return SAME if past.digest == now.digest else CHANGED
    if tells_removal(content, path):
        return REMOVAL_TOLD
    return GONE if past is not None and past.present else ABSENT


def file_statuses(
    content: str,
    paths: list[str],
    recorded: Mapping[str, CitedFile],
    look: Look,
    *,
    base_dir: str = "",
    default_root: str = "",
) -> dict[str, str]:
    """Status of each cited path today.

    precondition: ``recorded`` holds what was seen at write time, by path; a
        path it lacks has no recorded state.
    postcondition: each path is looked up under ``base_dir`` when given, else
        under the root it was recorded with, else under ``default_root``.
    """
    out: dict[str, str] = {}
    for path in paths:
        past = recorded.get(path)
        root = base_dir or (past.root if past else "") or default_root
        seen = past.seen if past else None
        out[path] = _status(content, path, seen, look(path, root))
    return out


def with_status(statuses: Mapping[str, str], *wanted: str) -> list[str]:
    """The paths that have one of the ``wanted`` statuses, sorted."""
    return sorted(path for path, status in statuses.items() if status in wanted)


def changed_since(
    content: str, recorded: Mapping[str, CitedFile], look: Look
) -> dict[str, list[str]]:
    """What to tell a reader of the memory: its files that changed or went.

    Empty when there is nothing to tell."""
    statuses = file_statuses(content, sorted(recorded), recorded, look)
    was_there = [path for path, cited in recorded.items() if cited.seen.present]
    # a word such as "moved" in the sentence may speak of something else: it keeps
    # the memory from being marked stale, never the reader from being told
    told = {path: statuses[path] for path in was_there}
    found = {
        "changed": with_status(statuses, CHANGED),
        "gone": with_status(told, GONE, REMOVAL_TOLD),
    }
    return {kind: paths for kind, paths in found.items() if paths}
