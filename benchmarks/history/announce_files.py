"""Do the files announced at a date break in the months that follow.

    python -m benchmarks.history.announce_files CLONE --before DATE [--until DATE]

No judge: a hidden repair either touches an announced file or it does not. The
list is compared with files drawn at random and with the most changed files.

source: ADR-1148"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from collections.abc import Sequence, Set
from pathlib import Path

from mcp_server.core.history_extract import is_fix
from mcp_server.core.history_repairs import is_code, repairs
from mcp_server.handlers.history_reading import commit_event
from mcp_server.infrastructure import history_git as git

SIZES = (10, 20, 50)  # source: ADR-1148 — a list a person can read
DRAWS, SEED = 1000, 20261231  # source: ADR-1148


def score(announced: Set[str], bugs: Sequence[Set[str]]) -> tuple[float, float]:
    """Share of the bugs that touch the list; share of the list that broke."""
    touched = sum(bool(bug & announced) for bug in bugs) / len(bugs)
    broke = sum(any(path in bug for bug in bugs) for path in announced)
    return round(touched, 3), round(broke / len(announced), 3)


def chance(
    files: Sequence[str], size: int, bugs: Sequence[Set[str]]
) -> tuple[float, float]:
    """The same scores for a list drawn at random, on average."""
    rng = random.Random(SEED)
    size = min(size, len(files))
    drawn = [score(set(rng.sample(files, size)), bugs) for _ in range(DRAWS)]
    touched, broke = (sum(column) / DRAWS for column in zip(*drawn, strict=True))
    return round(touched, 3), round(broke, 3)


def measure(root: Path, before: str, until: str) -> dict:
    before = git.utc_instant(before)
    events = [commit_event(c) for c in git.read_commits(root, "HEAD")]
    tree = git.list_files(root, git.last_commit_before(root, before))
    past = [event for event in events if event.date < before]
    listed = [found.path for found in repairs(past, frozenset(tree))]
    kinds = {Path(path).suffix for path in listed}
    source = sorted(p for p in tree if Path(p).suffix in kinds and is_code(p))
    known = frozenset(source)
    later = [e for e in events if before <= e.date < until and is_fix(e)]
    bugs = [touched for e in later if (touched := known.intersection(e.paths))]
    if not bugs or not listed:
        raise ValueError(f"{len(bugs)} hidden repairs, {len(listed)} files announced")
    changes = Counter(p for event in past for p in event.paths if p in known)
    changed = sorted(changes, key=lambda p: (-changes[p], p))
    return {
        "files": len(source), "hidden_bugs": len(bugs), "announced": listed[: SIZES[1]],
        "columns": ["bugs touched", "listed files that broke"],
        "scores": {
            size: {"repaired": score(set(listed[:size]), bugs),
                   "changed": score(set(changed[:size]), bugs),
                   "chance": chance(source, size, bugs)}
            for size in SIZES
        },
    }  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("clone", type=Path)
    parser.add_argument("--before", required=True)
    parser.add_argument("--until", default="9999")
    args = parser.parse_args()
    print(json.dumps(measure(args.clone.resolve(), args.before, args.until), indent=1))


if __name__ == "__main__":
    main()
