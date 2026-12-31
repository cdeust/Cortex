"""Judge kept patches a second time, by more than the tests of the real fix.

    python -m benchmarks.history.agents.broad <bench>/<repo> --out DIR --envs ENVS \\
        --ruff STORE [--tasks ID...] [--jobs N]

The tests of a fix say that the change works. This says whether the rest still
does, with the checks of ``broad_checks.py``. A check counts for a task only when
it passes on the parent tree and on the whole real commit. The files that choose
the tests are those the real fix or any of the patches changed, so all the arms of
a task answer the same checks. The tests are the parent's own: a patch that edits
one of them is judged by the original, and ``rewritten`` tells the tests that fail
there and pass in the version the agent left. A test that fails is run once more.

``ENVS/<task>/venv`` is the environment of the parent's lock file, ``STORE`` the one
of ``linter.py``. ``DIR/broad/``
keeps what counts for each task, ``DIR/broad.jsonl`` one line per run; the same
command goes on where it stopped. No agent runs.

source: ../PROTOCOL.md, "What a task is"; ADR-1148"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import threading
from collections.abc import Collection, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from benchmarks.history.agents.broad_checks import GATES, TESTS, test_files
from benchmarks.history.agents.linter import ruff_folder
from benchmarks.history.agents.report import Row, read_rows
from benchmarks.history.agents.tasks import Task, read_repo, read_tasks
from benchmarks.history.tasks import trees
from benchmarks.history.tasks.suite import PASSED, Suite, run_tests, scratch

_SECONDS = 900  # source: ADR-1148 — a choice, well over the longest set
_JOBS = 4  # source: ADR-1148 — one per core of the machine
_CHANGED = re.compile(rb"^diff --git a/(\S+\.py) b/", re.MULTILINE)


@dataclass(frozen=True)
class Counted:
    """What counts for one task: test files to run, tests and gates to pass."""

    files: list[str]
    tests: list[str]
    gates: list[str]


@contextmanager
def _patched(task: Task, patch: bytes) -> Iterator[tuple[Path, str]]:
    """The parent tree with ``patch`` committed on it, and the parent's commit."""
    with scratch() as made:
        tree = Path(made, "repo")
        trees.unpack(task.base_tar, tree)
        trees.commit_all(tree)
        parent = trees.git(tree, "rev-parse", "HEAD").decode().strip()
        # what the older craftsmanship gates compare the tree with
        trees.git(tree, "update-ref", "refs/remotes/origin/main", parent)
        if patch:
            trees.apply_patch(tree, patch)
            trees.commit_all(tree)
        yield tree, parent


def _gates(tree: Path, suite: Suite, ruff: Path, names: Collection[str]) -> list[str]:
    """The gates of ``names`` that pass."""
    passed = []
    for name in names:
        with scratch() as home:
            variables = suite.variables(Path(home))
            variables["PATH"] = f"{ruff}:{variables['PATH']}"
            done = subprocess.run(
                ["unshare", "-n", "--", *GATES[name]], cwd=tree, env=variables,
                capture_output=True, timeout=_SECONDS, check=False,
            )  # fmt: skip
        passed += [name] if done.returncode == 0 else []
    return passed


def _failing(
    tree: Path, suite: Suite, files: Sequence[str], tests: Collection[str]
) -> list[str]:
    """The ``tests`` that do not pass, after a second try of their files."""
    left, again = set(tests), list(files)
    for _ in range(2):
        found = run_tests(tree, suite, again, _SECONDS)
        left = {test for test in left if found.get(test) != PASSED}
        if not left:
            break
        again = sorted({test.split("::")[0] for test in left})
    return sorted(left)


def calibrate(
    task: Task, suite: Suite, ruff: Path, real: bytes, patches: Collection[bytes]
) -> Counted:
    """The checks that pass on the parent and on the ``real`` commit."""
    changed = {
        name.decode()
        for patch in (task.fix_patch.read_bytes(), *patches)
        for name in _CHANGED.findall(patch)
        if not name.startswith(TESTS.encode())
    }
    with _patched(task, b"") as (tree, _):
        files = test_files(tree, changed)
        before = run_tests(tree, suite, files, _SECONDS)
        gates = _gates(tree, suite, ruff, list(GATES))
    with _patched(task, real) as (tree, parent):
        gates = _gates(tree, suite, ruff, gates)
        trees.git(tree, "checkout", "-q", parent, "--", TESTS)
        tests = [test for test, outcome in before.items() if outcome == PASSED]
        lost = set(_failing(tree, suite, files, tests))
    return Counted(files, [test for test in tests if test not in lost], gates)


def judge(
    task: Task, suite: Suite, ruff: Path, counted: Counted, patch: bytes
) -> dict[str, Any]:
    """The checks one patch breaks."""
    with _patched(task, patch) as (tree, parent):
        gates = _gates(tree, suite, ruff, counted.gates)
        trees.git(tree, "checkout", "-q", parent, "--", TESTS)
        broken = _failing(tree, suite, counted.files, counted.tests)
        rewritten: list[str] = []
        if broken:
            trees.git(tree, "checkout", "-q", "HEAD", "--", TESTS)
            files = sorted({test.split("::")[0] for test in broken})
            files = [name for name in files if (tree / name).exists()]
            still = _failing(tree, suite, files, broken) if files else broken
            rewritten = sorted(set(broken) - set(still))
    return {
        "gates_broken": [name for name in counted.gates if name not in gates],
        "tests_broken": broken,
        "rewritten": rewritten,
    }


def judge_task(
    task: Task, suite: Suite, ruff: Path, clone: Path, rows: Sequence[Row], out: Path
) -> Iterator[dict[str, Any]]:
    """Calibrate the task if needed, then one result per run of ``rows``."""
    patches = {
        row["transcript"]: (out / "patches" / f"{row['transcript']}.patch").read_bytes()
        for row in rows
    }
    kept = out / "broad" / f"{task.id}.json"
    if not kept.exists():
        real = trees.source_patch(clone, task.fix, ["."])
        counted = calibrate(task, suite, ruff, real, patches.values())
        kept.write_text(json.dumps(vars(counted), indent=1), encoding="utf-8")
    counted = Counted(**json.loads(kept.read_text(encoding="utf-8")))
    said = f"{len(counted.files)} files, {len(counted.tests)} tests, {counted.gates}"
    print(f"{task.id}: {said}", flush=True)
    for row in rows:
        found = judge(task, suite, ruff, counted, patches[row["transcript"]])
        yield {key: row[key] for key in ("transcript", "task", "arm", "repeat")} | found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("bench", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--envs", type=Path, required=True)
    parser.add_argument("--ruff", type=Path, required=True)
    parser.add_argument("--tasks", nargs="+")
    parser.add_argument("--jobs", type=int, default=_JOBS)
    args = parser.parse_args()
    suite, results = read_repo(args.bench).suite, args.out / "broad.jsonl"
    (args.out / "broad").mkdir(exist_ok=True)
    done = read_rows([results]) if results.exists() else []
    judged, lock = {row["transcript"] for row in done}, threading.Lock()
    rows = [row for row in read_rows([args.out / "results.jsonl"]) if not row["error"]]

    def one(task: Task) -> None:
        env = str((args.envs / task.id / "venv").resolve())
        own = replace(suite, env=env)
        mine = [row for row in rows if row["task"] == task.id]
        mine = [row for row in mine if row["transcript"] not in judged]
        ruff, clone = ruff_folder(args.ruff, task.base_tar), args.bench / "work/clone"
        for found in judge_task(task, own, ruff, clone, mine, args.out):
            with lock, results.open("a", encoding="utf-8") as lines:
                lines.write(json.dumps(found, ensure_ascii=False) + "\n")

    chosen = [t for t in read_tasks(args.bench) if not args.tasks or t.id in args.tasks]
    with ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(one, chosen))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
