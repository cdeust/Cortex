#!/usr/bin/env python3
"""Which tasks the memory has something to say about, before any agent runs.

    python -m benchmarks.history.tasks.stratum REPO --ledger DIR --out FILE \
        [--tasks-file FILE]

For each task the product's own hook answers twice on the tree of the ``history``
arm: on the statement, then on each file the true fix changes. The task is in the
stratum when at least one fact is shown. No result of any run is read. Only counts
are printed.

source: PROTOCOL.md, "Comparison and statistics" """

from __future__ import annotations

import argparse
import json
import tempfile
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

from benchmarks.history.agents.arms import Setup, git
from benchmarks.history.agents.memory import Memory
from benchmarks.history.agents.tasks import Task, read_repo, read_tasks
from mcp_server.core.history_recall import Ledger, open_ledger
from mcp_server.hooks import history_context
from mcp_server.infrastructure.history_ledger import read_ledger


def shown(root: Path, ledger: Ledger, statement: str, files: Sequence[str]) -> dict:
    """Facts shown for the statement, and facts added by opening each file."""
    state = SimpleNamespace(task=statement, sources=[])
    history_context.answer(root, ledger, state)
    on_statement = len(state.sources)
    for path in files:
        history_context.answer(root, ledger, state, path)
    on_files = len(state.sources) - on_statement
    return {
        "statement": on_statement,
        "files": on_files,
        "reached": bool(state.sources),
    }


def measure(folder: Path, ledger_dir: Path, tasks_file: Path) -> dict[str, dict]:
    """The answer for every task, by id."""
    read = read_ledger(ledger_dir)
    if read is None:
        raise FileNotFoundError(ledger_dir)
    ledger = open_ledger(*read)
    lines = tasks_file.read_text("utf-8").splitlines()
    changed = {raw["id"]: raw["files"] for raw in map(json.loads, lines)}
    tasks: Sequence[Task] = read_tasks(folder, tasks_file)
    memory = Memory(ledger_dir, ledger_dir, "", {})
    setup = Setup(read_repo(folder), tasks, memory, None)
    found = {}
    for task in tasks:
        with tempfile.TemporaryDirectory(prefix="hb-", dir=folder / "work") as made:
            root = git(setup, task, Path(made) / "arm").tree
            known = [path for path in changed[task.id] if (root / path).is_file()]
            found[task.id] = shown(root, ledger, task.statement, known)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("repo", type=Path)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tasks-file", type=Path)
    args = parser.parse_args()
    listed = args.tasks_file or args.repo / "hidden" / "tasks.jsonl"
    found = measure(args.repo, args.ledger, listed)
    args.out.write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8")
    reached = sum(answer["reached"] for answer in found.values())
    print(f"{args.repo.name}: {reached} of {len(found)} tasks reached")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
