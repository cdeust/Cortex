#!/usr/bin/env python3
"""Replay every task from its archives, then write the sums of the frozen list.

    python -m benchmarks.history.tasks.seal BENCH NAME... --out FILE [--out FILE]

The replay uses what the driver uses, and nothing else: ``base.tar``, ``tests.tar``,
``fix.patch`` and ``repo.json``. It prints counts and line numbers of ``tasks.jsonl``,
never what a task holds.

source: PROTOCOL.md, "Hidden part" """

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from benchmarks.history.tasks import trees
from benchmarks.history.tasks.freeze import seal
from benchmarks.history.tasks.suite import PASSED, Suite, run_tests, scratch


def replay(repo: Path, task: dict, suite: Suite) -> bool:
    """The tests that decide fail on the parent tree; all pass with the true fix."""
    folder = repo / "hidden" / task["id"]
    named = [*task["fail_to_pass"], *task["pass_to_pass"]]
    with scratch(repo / "work") as made:
        tree = Path(made)
        trees.unpack(folder / "base.tar", tree)
        trees.commit_all(tree)
        trees.unpack(folder / "tests.tar", tree)
        # by file: a name that cannot be collected would stop the whole run
        modules = sorted({name.split("::")[0] for name in named})
        parent = run_tests(tree, suite, modules)
        trees.apply_patch(tree, (folder / "fix.patch").read_bytes())
        fixed = run_tests(tree, suite, named)
    broken = all(parent.get(test) != PASSED for test in task["fail_to_pass"])
    held = all(parent.get(test) == PASSED for test in task["pass_to_pass"])
    return broken and held and all(fixed.get(test) == PASSED for test in named)


def check(repo: Path, jobs: int) -> list[str]:
    """The tasks whose archives do not judge as they did when mined."""
    raw = json.loads((repo / "public" / "repo.json").read_text("utf-8"))
    suite = Suite(raw["env"], tuple(raw["test_prefix"]), raw["env_vars"])
    text = (repo / "hidden" / "tasks.jsonl").read_text("utf-8")
    tasks = [json.loads(line) for line in text.splitlines()]
    with ThreadPoolExecutor(jobs) as pool:
        good = list(pool.map(lambda task: replay(repo, task, suite), tasks))
    print(f"{raw['name']}: {sum(good)} of {len(good)} tasks replayed", flush=True)
    return [f"{raw['name']}:{at}" for at, held in enumerate(good, 1) if not held]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("bench", type=Path)
    parser.add_argument("names", nargs="+")
    parser.add_argument("--out", type=Path, action="append", required=True)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    failed = [
        task for name in args.names for task in check(args.bench / name, args.jobs)
    ]
    if failed:
        print("not sealed; these do not replay:", *failed)
        return 1
    sealed = [seal(args.bench / name) for name in args.names]
    text = json.dumps({"repositories": sealed}, indent=1) + "\n"
    for out in args.out:
        out.write_text(text, encoding="utf-8")
    print(f"{len(sealed)} repositories, {sum(s['tasks'] for s in sealed)} tasks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
