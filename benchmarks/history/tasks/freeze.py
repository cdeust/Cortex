"""Write what the driver reads, and the sums that prove it did not change.

``public/`` holds what an agent may see: ``repo.json`` and a bare repository that
ends at the cut. ``hidden/`` holds the tasks, their trees, tests and true fixes.

source: PROTOCOL.md, "Hidden part" """

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from benchmarks.history.tasks import trees
from benchmarks.history.tasks.mine import Candidate
from benchmarks.history.tasks.tools import pinned

_BRANCH = "refs/heads/main"


class UncleanHistoryError(Exception):
    """The public history holds more than the cut allows."""


def cut_history(clone: Path, cut_sha: str, target: Path) -> None:
    """A bare repository with what ``cut_sha`` reaches and nothing else."""
    shutil.rmtree(target, ignore_errors=True)
    trees.git(target.parent, "init", "-q", "--bare", "-b", "main", target.name)
    shutil.rmtree(target / "hooks", ignore_errors=True)
    trees.git(clone, "push", "-q", str(target.resolve()), f"{cut_sha}:{_BRANCH}")
    trees.git(target, "repack", "-a", "-d", "-q")


def check_history(target: Path, cut_sha: str, cut_date: str) -> int:
    """Refuse a public history that says anything of the hidden months."""
    refs = trees.git(target, "for-each-ref", "--format=%(refname) %(objectname)")
    if refs.decode().split() != [_BRANCH, cut_sha]:
        raise UncleanHistoryError("another ref than main at the cut commit")
    reached = trees.git(target, "rev-list", "--objects", "--no-object-names", cut_sha)
    held = trees.git(
        target, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)"
    )
    if set(held.split()) != set(reached.split()):
        raise UncleanHistoryError("an object the cut commit does not reach")
    dates = trees.git(target, "log", "--all", "--format=%cI").decode().split()
    if max(map(datetime.fromisoformat, dates)) >= datetime.fromisoformat(cut_date):
        raise UncleanHistoryError("a commit dated after the cut")
    return len(dates)


def _task(repo: Path, config: dict, candidate: Candidate, found: dict) -> dict:
    """One task's archives on disk; returns its line of ``tasks.jsonl``."""
    clone = Path(config["clone"])
    name = f"{config['name']}-{candidate.sha[:8]}"
    folder = repo / "hidden" / name
    folder.mkdir(parents=True)
    mtime = int(datetime.fromisoformat(candidate.date).timestamp())
    sums = {}
    for archive, sha, paths in (
        ("base.tar", candidate.parent, ()),
        ("tests.tar", candidate.sha, candidate.tests),
    ):
        with tempfile.TemporaryDirectory() as tree:
            trees.write_tree(clone, sha, Path(tree), paths)
            sums[archive] = trees.pack(Path(tree), folder / archive, mtime)
    patch = trees.source_patch(clone, candidate.sha, candidate.source)
    (folder / "fix.patch").write_bytes(patch)
    sums["fix.patch"] = hashlib.sha256(patch).hexdigest()
    return {
        "id": name, "base": candidate.parent, "fix": candidate.sha,
        "date": candidate.date, "statement": found["statement"],
        "files": list(candidate.source), "test_files": list(candidate.tests),
        "fail_to_pass": found["fail_to_pass"], "pass_to_pass": found["pass_to_pass"],
        "origin": found["origin"], "names": found["names"], "sha256": sums,
        "tools": pinned(clone, candidate.parent, config.get("tool_pins", {})),
    }  # fmt: skip


def write_repository(
    repo: Path, config: dict, valid: Sequence[tuple[Candidate, dict]]
) -> None:
    """The public and the hidden part of one repository, from nothing."""
    public, hidden = repo / "public", repo / "hidden"
    public.mkdir(exist_ok=True)
    shutil.rmtree(hidden, ignore_errors=True)
    hidden.mkdir(mode=0o700)
    history = public / "history.git"
    cut_history(Path(config["clone"]), config["cut_sha"], history)
    check_history(history, config["cut_sha"], config["cut_date"])
    keys = ("name", "url", "cut_date", "cut_sha", "python", "install")
    record = {key: config[key] for key in (*keys, "test_prefix", "env_vars", "env")}
    record |= {k: config[k] for k in ("tools", "tools_env", "checks") if k in config}
    (public / "repo.json").write_text(json.dumps(record, indent=1) + "\n", "utf-8")
    by_date = sorted(valid, key=lambda pair: datetime.fromisoformat(pair[0].date))
    lines = [
        json.dumps(_task(repo, config, c, f), ensure_ascii=False) for c, f in by_date
    ]
    (hidden / "tasks.jsonl").write_text("".join(f"{x}\n" for x in lines), "utf-8")


def seal(repo: Path) -> dict:
    """The line of ``frozen.json``: counts, dates and sums, no hidden content.

    A task is named by its line in ``tasks.jsonl``: its id holds a hidden commit's hash.
    """
    record = json.loads((repo / "public" / "repo.json").read_text("utf-8"))
    listed = repo / "hidden" / "tasks.jsonl"
    tasks = [json.loads(line) for line in listed.read_text("utf-8").splitlines()]
    archives = {
        f"{at}/{name}": trees.file_sha256(repo / "hidden" / task["id"] / name)
        for at, task in enumerate(tasks, 1)
        for name in ("base.tar", "tests.tar", "fix.patch")
    }
    return {
        "name": record["name"], "url": record["url"],
        "cut_date": record["cut_date"], "cut_sha": record["cut_sha"],
        "commits": check_history(
            repo / "public" / "history.git", record["cut_sha"], record["cut_date"]
        ),
        "tasks": len(tasks),
        "first_task": min((t["date"] for t in tasks), default=""),
        "last_task": max((t["date"] for t in tasks), default=""),
        "tasks_sha256": trees.file_sha256(listed),
        "archives_sha256": archives,
    }  # fmt: skip
