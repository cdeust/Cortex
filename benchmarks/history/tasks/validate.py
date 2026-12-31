"""Play a candidate's tests on the parent tree and on the fixed tree.

source: PROTOCOL.md, "What a task is", points 3 to 5"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from benchmarks.history.tasks import trees
from benchmarks.history.tasks.mine import Candidate, is_test_module
from benchmarks.history.tasks.suite import PASSED, Suite, SuiteTimeoutError, run_tests

RUNS = 3  # source: PROTOCOL.md, "What a task is", point 4


class NotATaskError(Exception):
    """Why a candidate is dropped, in the words the counts use."""


@dataclass(frozen=True)
class Judged:
    """The tests that decide, and the ones that must keep passing."""

    fail_to_pass: tuple[str, ...]
    pass_to_pass: tuple[str, ...]


def judge(before: Sequence[dict[str, str]], after: Sequence[dict[str, str]]) -> Judged:
    """The two lists, from the runs on each side."""
    if not any(outcome == PASSED for outcome in after[0].values()):
        raise NotATaskError("tests do not run in the environment")
    fixed = [test for test, outcome in after[0].items() if outcome == PASSED]
    held = [test for test in fixed if before[0].get(test) == PASSED]
    failing = [test for test in fixed if test not in set(held)]
    if not failing:
        raise NotATaskError("no test goes from failing to passing")
    if any(run != before[0] for run in before) or any(run != after[0] for run in after):
        raise NotATaskError("flaky")
    return Judged(tuple(sorted(failing)), tuple(sorted(held)))


def build_trees(clone: Path, candidate: Candidate, folder: Path) -> tuple[Path, Path]:
    """The parent tree with the fix's tests, without and with the source patch."""
    before, after = folder / "before", folder / "after"
    trees.write_tree(clone, candidate.parent, before)
    trees.commit_all(before)
    trees.write_tree(clone, candidate.sha, before, candidate.tests)
    shutil.copytree(before, after, symlinks=True)
    trees.apply_patch(after, trees.source_patch(clone, candidate.sha, candidate.source))
    return before, after


def validate(clone: Path, candidate: Candidate, suite: Suite, folder: Path) -> Judged:
    """Judge a candidate; the first run of each side may already drop it."""
    before, after = build_trees(clone, candidate, folder)
    targets = [path for path in candidate.tests if is_test_module(path)]
    try:
        fixed = [run_tests(after, suite, targets)]
        parent = [run_tests(before, suite, targets)]
        judge(parent, fixed)
        for _ in range(RUNS - 1):
            fixed.append(run_tests(after, suite, targets))
            parent.append(run_tests(before, suite, targets))
        judged = judge(parent, fixed)
        named = [*judged.fail_to_pass, *judged.pass_to_pass]
        alone = run_tests(after, suite, named)
    except SuiteTimeoutError as late:
        raise NotATaskError("tests too slow") from late
    if any(alone.get(test) != PASSED for test in named):
        raise NotATaskError("tests do not pass when called by name")
    return judged
