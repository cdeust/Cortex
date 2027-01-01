"""What becomes of the memories of a real history when their files are checked.

Each non-merge commit message that cites a path is taken as a memory written
at that commit; the files it saw are those of the commit's tree; it is judged
on the tree of HEAD, by the code ``validate_memory`` runs. Reads the clone,
writes nothing in it. Protocol and figures: ADR-1153.

    python -m benchmarks.cited_files.measure <clone>
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass

from mcp_server.core.cited_files import CHANGED, file_statuses, with_status
from mcp_server.core.staleness import assess_staleness, extract_file_references
from mcp_server.shared.cited_file_types import CitedFile, Seen

_MISSING = Seen(False)
# source: ADR-0265 -- the share of missing files at which 4.24.0 hid a memory
_THRESHOLD = 0.5


@dataclass(frozen=True)
class Memory:
    """One commit message and the relative paths it cites."""

    sha: str
    text: str
    paths: tuple[str, ...]


def _git(repo: str, *args: str, given: str | None = None) -> str:
    command = ["git", "-C", repo, *args]
    done = subprocess.run(
        command, input=given, capture_output=True, text=True, errors="replace"
    )
    done.check_returncode()
    return done.stdout


def memories(repo: str) -> Iterator[Memory]:
    """The commit messages that cite at least one relative path."""
    log = _git(repo, "log", "--no-merges", "--format=%H%x1f%B%x1e")
    for record in log.split("\x1e"):
        sha, _, text = record.strip("\n").partition("\x1f")
        refs = extract_file_references(text)
        paths = tuple(path for path in refs if not path.startswith("/"))
        if paths:
            yield Memory(sha, text, paths)


def states(repo: str, names: list[str]) -> dict[str, Seen]:
    """``<revision>:<path>`` -> the file there, its blob id as its digest."""
    asked = "\n".join(names) + "\n"
    lines = _git(repo, "cat-file", "--batch-check", given=asked).splitlines()
    return {
        name: Seen(True, line.split()[0]) if " blob " in line else _MISSING
        for name, line in zip(names, lines, strict=True)
    }


def judge(memory: Memory, seen: dict[str, Seen]) -> Counter[str]:
    """What the rule of 4.24.0 and the one of ADR-1153 do with one memory."""
    now = {path: seen[f"HEAD:{path}"] for path in memory.paths}
    then = {path: seen[f"{memory.sha}:{path}"] for path in memory.paths}
    before = [seen.get(f"{memory.sha}^:{path}", _MISSING) for path in memory.paths]
    recorded = {path: CitedFile("", state) for path, state in then.items()}
    statuses = file_statuses(
        memory.text, list(memory.paths), recorded, lambda path, _root: now[path]
    )
    removal = any(
        was.present and not then[path].present
        for path, was in zip(memory.paths, before, strict=True)
    )
    missing = sum(not state.present for state in now.values())
    old = missing / len(memory.paths) >= _THRESHOLD
    new = assess_staleness(0, memory.text, statuses=statuses).is_stale
    return Counter(
        {
            "memories": 1,
            "hidden_by_4.24.0": old,
            "hidden_now": new,
            "told_changed_at_recall": bool(with_status(statuses, CHANGED)),
            "speak_of_their_own_removal": removal,
            "speak_of_their_own_removal_hidden_by_4.24.0": removal and old,
            "speak_of_their_own_removal_hidden_now": removal and new,
        }
    )


def main(repo: str) -> None:
    """Print the counts for one clone, with the commit they were read at."""
    read = list(memories(repo))
    names = {
        f"{revision}:{path}": None
        for memory in read
        for path in memory.paths
        for revision in (memory.sha, f"{memory.sha}^", "HEAD")
    }
    seen = states(repo, list(names))
    total = sum((judge(memory, seen) for memory in read), Counter[str]())
    head = _git(repo, "rev-parse", "HEAD").strip()
    print(json.dumps({"head": head, **total}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
