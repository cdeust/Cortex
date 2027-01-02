"""The hidden six months on many public repositories: one row each, then the summary.

    python -m benchmarks.history.many row OWNER/NAME CLONE --before DATE > rows/N.json
    python -m benchmarks.history.many summary rows/*.json

Primary: share of the hidden repairs that touch the 20 files the memory lists, minus the
same share for the 20 most changed files, paired by repository. No model, no judge. The
95 % interval comes from drawing the repositories again.

source: ADR-1148, "Many repositories" -- the rule was written before any was measured"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Sequence
from operator import sub
from pathlib import Path
from statistics import fmean

from benchmarks.history import announce_files, citations
from benchmarks.history.agents.report import interval
from mcp_server.core.history_checker import HistoryChecker
from mcp_server.handlers.history_reading import facts_by_rule, read_history
from mcp_server.infrastructure import history_git as git

LISTS = ("repaired", "changed", "chance")


def row(name: str, root: Path, before: str) -> dict:
    """What the memory of ``before`` announces, and how its facts stand today."""
    try:
        files = announce_files.measure(root, before, "9999")
    except ValueError as nothing_to_announce:
        files = {"scores": None, "why": str(nothing_to_announce)}
    rev = git.last_commit_before(root, before)
    facts = facts_by_rule(read_history(root, rev))
    checker = HistoryChecker(root, {}, git)
    return {
        "repository": name,
        "files": files,
        "quotes": {k: len(v) for k, v in citations.judge(root, rev, facts).items()},
        "today": Counter(checker.check(fact).status for fact in facts),
    }


def summary(rows: Sequence[dict]) -> dict:
    """The paired differences by size of the list, and the sums over all the facts."""
    told = [one["files"]["scores"] for one in rows if one["files"]["scores"]]
    gains = {}
    for size in map(str, announce_files.SIZES):
        memory, *others = ([s[size][name][0] for s in told] for name in LISTS)
        gains[size] = {"memory": fmean(memory)} | {
            name: {
                "mean": fmean(other),
                "gain": interval(list(map(sub, memory, other))),
            }
            for name, other in zip(LISTS[1:], others, strict=True)
        }
    quotes = sum((Counter(one["quotes"]) for one in rows), Counter())
    today = sum((Counter(one["today"]) for one in rows), Counter())
    return {
        "repositories": len(rows), "with_a_hidden_repair": len(told), "files": gains,
        "quotes": dict(quotes), "today": dict(today),
    }  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    what = parser.add_subparsers(dest="what", required=True)
    one = what.add_parser("row")
    one.add_argument("name")
    one.add_argument("clone", type=Path)
    one.add_argument("--before", required=True)
    what.add_parser("summary").add_argument("rows", type=Path, nargs="+")
    args = parser.parse_args()
    if args.what == "row":
        answer = row(args.name, args.clone.resolve(), args.before)
    else:
        answer = summary([json.loads(path.read_text()) for path in args.rows])
    print(json.dumps(answer, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    from mcp_server.hooks.wiring import wire_composition_root  # noqa: PLC0415 — source: issue #560

    wire_composition_root()
    main()
