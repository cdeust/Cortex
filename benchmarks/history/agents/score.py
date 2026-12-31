"""Hidden tests on what an agent left behind.

The tree is copied without its ``.git``, the test files of the real fix replace
whatever is there, and the named tests run as they ran when the task was
validated (``tasks/suite.py``: no network, new home). Each of them must pass: a
test that is skipped, missing or failing is not a pass.

source: ../PROTOCOL.md, "What a task is" """

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from benchmarks.history.agents.tasks import Repo, Task
from benchmarks.history.tasks import trees
from benchmarks.history.tasks.suite import (
    PASSED,
    SuiteTimeoutError,
    run_tests,
    scratch,
)

# source: PROTOCOL.md allows a task's tests 180 s on a quiet machine; here up to
# six agents share it, so three times that, a choice
_SECONDS = 540


@dataclass(frozen=True)
class Verdict:
    passed: bool
    missed: tuple[str, ...]


def score(repo: Repo, task: Task, tree: Path, *, with_fix: bool = False) -> Verdict:
    """Judge a copy of ``tree``. ``with_fix`` applies the real fix first: the
    proof that the scoring says yes to the right answer."""
    with scratch() as made:
        copy = Path(made, "repo")
        shutil.copytree(
            tree, copy, symlinks=True, ignore=shutil.ignore_patterns(".git")
        )
        trees.commit_all(copy)
        if with_fix:
            trees.apply_patch(copy, task.fix_patch.read_bytes())
        trees.unpack(task.tests_tar, copy)
        try:
            found = run_tests(copy, repo.suite, task.tests, _SECONDS)
        except SuiteTimeoutError:
            found = {}
    missed = tuple(test for test in task.tests if found.get(test) != PASSED)
    return Verdict(not missed, missed)
