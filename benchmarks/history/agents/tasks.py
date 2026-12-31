"""The mined tasks as the driver reads them: public history, hidden answers.

``public/`` is what the arms are built from. ``hidden/`` holds the statement, the
tests and the real fix; of a task, only the statement and the base tree ever
enter a workspace.

source: ../PROTOCOL.md; written by ``benchmarks/history/tasks/freeze.py``"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.history.tasks.suite import Suite


@dataclass(frozen=True)
class Repo:
    """One repository cut at a date, with the way its tests are run."""

    name: str
    history: Path
    cut_date: str
    suite: Suite


@dataclass(frozen=True)
class Task:
    """One real fix made after the cut, judged by the tests it came with."""

    id: str
    fix: str
    statement: str
    tests: tuple[str, ...]  # fail_to_pass, then pass_to_pass
    base_tar: Path
    tests_tar: Path
    fix_patch: Path


def read_repo(folder: Path) -> Repo:
    raw = json.loads((folder / "public" / "repo.json").read_text(encoding="utf-8"))
    return Repo(
        name=raw["name"],
        history=folder / "public" / "history.git",
        cut_date=raw["cut_date"].replace("+00:00", "Z"),
        suite=Suite(raw["env"], tuple(raw["test_prefix"]), raw["env_vars"]),
    )


def _task(raw: dict[str, Any], hidden: Path) -> Task:
    folder = hidden / raw["id"]
    return Task(
        id=raw["id"],
        fix=raw["fix"],
        statement=raw["statement"],
        tests=(*raw["fail_to_pass"], *raw["pass_to_pass"]),
        base_tar=folder / "base.tar",
        tests_tar=folder / "tests.tar",
        fix_patch=folder / "fix.patch",
    )


def read_tasks(folder: Path, file: Path | None = None) -> list[Task]:
    """The tasks of ``file``, which may word the same tasks otherwise."""
    hidden = folder / "hidden"
    text = (file or hidden / "tasks.jsonl").read_text(encoding="utf-8")
    return [_task(json.loads(line), hidden) for line in text.splitlines() if line]
