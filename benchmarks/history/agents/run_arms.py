"""Play every task in every arm and write one line per run.

    python -m benchmarks.history.agents.run_arms <bench>/<repo> --out DIR \\
        --model NAME --budget USD [--arms none git history irrelevant] \\
        [--repeats N] [--tasks-file FILE] [--tasks ID...] [--tickets EXPORT] \\
        [--facts FILE] [--ruff STORE] [--installed DIR --release DIR] [--jobs N]
    python -m benchmarks.history.agents.run_arms <bench>/<repo> --out DIR --check

``--out`` keeps the memory, ``results.jsonl``, the transcripts and the patches.
The same command again plays only what is missing. When the account's plan has no
use left, the runs under way are thrown away, no other starts, and the same command
goes on later. Costs are what the client reports: an estimate at API prices, not a
bill. ``--tasks-file`` holds other statements of the same tasks. ``--check`` runs no
agent: it scores each base tree without and with the real fix, which must say no,
then yes.

source: ../PROTOCOL.md; ADR-1148"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
import threading
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from itertools import product
from pathlib import Path
from typing import Any

from benchmarks.history.agents.arms import ARMS, Setup, write_tickets
from benchmarks.history.agents.cortex_arm import Installed, read_use, trouble
from benchmarks.history.agents.memory import Memory, build_memory
from benchmarks.history.agents.report import read_rows, summary
from benchmarks.history.agents.score import score
from benchmarks.history.agents.session import (
    Limits,
    Session,
    command,
    read_events,
    run_agent,
    shown_facts,
)
from benchmarks.history.agents.tasks import Repo, Task, read_repo, read_tasks
from benchmarks.history.tasks import trees

_ATTEMPTS = 2  # source: ../PROTOCOL.md — a run that fails technically is run again
_SHORT = 8  # source: tasks/freeze.py names a task by the first 8 of its fix
_JOBS = 4  # source: ADR-1148 — the runs draw on a plan its owner also uses


class NoQuotaError(Exception):
    """The account's plan refuses more runs for now."""


class Purse:
    """Refuses a run that could take the total over the budget.

    A run holds its highest price until it ends, so one that does not fit waits
    for the runs under way, and is refused only when there is none."""

    def __init__(self, budget: float, spent: float) -> None:
        self._left, self._held = budget - spent, 0
        self._change = threading.Condition()

    def reserve(self, amount: float) -> bool:
        with self._change:
            self._change.wait_for(lambda: amount <= self._left or not self._held)
            if amount > self._left:
                return False
            self._left -= amount
            self._held += 1
            return True

    def give_back(self, amount: float) -> None:
        with self._change:
            self._left += amount
            self._held -= 1
            self._change.notify_all()


def _patch(tree: Path, base: str) -> bytes:
    """What the agent changed, committed or not; git's own words if it cannot say."""
    try:
        trees.git(tree, "add", "-A")
        return trees.git(tree, "diff", "--cached", "--binary", base)
    except RuntimeError as exc:
        return f"no patch: {exc}\n".encode()


def _leaks(repo: Repo, task: Task, transcript: Path, shown: list[dict]) -> list[str]:
    """Signs that the run saw something later than the cut; none is expected."""
    said = transcript.read_text(encoding="utf-8", errors="replace")
    found = ["the fix is named"] if task.fix[:_SHORT] in said else []
    late = [f["source"] for f in shown if f.get("date", "") > repo.cut_date]
    return found + [f"fact written after the cut: {source}" for source in late]


def _attempt(
    setup: Setup, arm: str, task: Task, limits: Limits, out: Path, name: str
) -> tuple[Session, dict[str, Any]]:
    """One agent run on a new workspace, and the judgement of its tree."""
    (out / "work").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="run-", dir=out / "work") as made:
        folder = Path(made)
        (folder / "root").mkdir()
        workspace = ARMS[arm](setup, task, folder / "made")
        base = trees.git(workspace.tree, "rev-parse", "HEAD").decode().strip()
        argv = command(setup, arm, task, workspace, folder / "root", limits)
        started = time.monotonic()
        transcript = out / "transcripts" / f"{name}.jsonl"
        session = run_agent(argv, transcript, product=bool(workspace.start))
        use = workspace.start and read_use(read_events(transcript), workspace.private)
        if use:
            session.failure = session.failure or trouble(use)
        shown = shown_facts(workspace.private)
        found: dict[str, Any] = {
            "seconds": round(time.monotonic() - started, 1),
            "shown": shown,
            "leaks": _leaks(setup.repo, task, transcript, shown),
            "tests_pass": False,
            "missed": [],
            "cortex": use or None,
        }
        (out / "patches" / f"{name}.patch").write_bytes(_patch(workspace.tree, base))
        if not session.failure:
            verdict = score(setup.repo, task, workspace.tree)
            found |= {"tests_pass": verdict.passed, "missed": list(verdict.missed)}
    return session, found


def play(
    setup: Setup, arm: str, task: Task, repeat: int, limits: Limits, out: Path
) -> dict[str, Any]:
    """The row of one run: the last attempt, and the cost of all of them."""
    cost = 0.0
    for attempt in range(1, _ATTEMPTS + 1):
        name = f"{task.id}.{arm}.{repeat}.{attempt}"
        session, found = _attempt(setup, arm, task, limits, out, name)
        # A run killed before its result line says no cost: count its cap.
        cost += limits.max_usd if session.cost_usd is None else session.cost_usd
        if session.failure and session.no_quota:
            raise NoQuotaError(session.failure)
        if not session.failure:
            break
    said = asdict(session)
    for name_of in ("answer", "no_quota"):
        said.pop(name_of)
    return {
        "repo": setup.repo.name, "task": task.id, "arm": arm, "repeat": repeat,
        "error": said.pop("failure"), **said, **found, "cost_usd": cost,
        # PROTOCOL.md: what an agent does not finish within the limits is not solved
        "solved": found["tests_pass"] and session.ended == "success",
        "attempts": attempt, "memory": setup.memory.version, "transcript": name,
    }  # fmt: skip


def _told(row: dict[str, Any]) -> str:
    return (
        f"{row['task']} {row['arm']} {row['repeat']}: solved={row['solved']} "
        f"{row['ended']} {row['error']} {row['turns']} turns {row['cost_usd']:.3f} USD"
    )


def play_all(
    setup: Setup, arms: Sequence[str], tasks: Sequence[Task], repeats: int,
    limits: Limits, budget: float, jobs: int, out: Path,
) -> int:  # fmt: skip
    """Play what is missing; returns how many runs are left to play."""
    results = out / "results.jsonl"
    rows = read_rows([results]) if results.exists() else []
    done = {(row["task"], row["arm"], row["repeat"]) for row in rows}
    purse = Purse(budget, sum(row["cost_usd"] for row in rows))
    lock, no_quota = threading.Lock(), threading.Event()
    cap = limits.max_usd * _ATTEMPTS

    def one(cell: tuple[int, Task, str]) -> bool:
        repeat, task, arm = cell
        if no_quota.is_set() or not purse.reserve(cap):
            return False
        unspent = 0.0  # what a run that was thrown away has cost is not known
        try:
            row = play(setup, arm, task, repeat, limits, out)
            unspent = cap - row["cost_usd"]
        except NoQuotaError as refusal:
            no_quota.set()
            print(f"{task.id} {arm} {repeat}: thrown away, {refusal}", flush=True)
            return False
        finally:
            purse.give_back(unspent)
        with lock, results.open("a", encoding="utf-8") as lines:
            lines.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(_told(row), flush=True)
        return True

    cells = [
        cell
        for cell in product(range(repeats), tasks, arms)
        if (cell[1].id, cell[2], cell[0]) not in done
    ]
    with ThreadPoolExecutor(jobs) as pool:
        return list(pool.map(one, cells)).count(False)


def prepare(
    repo: Repo, tasks: Sequence[Task], out: Path, export: Path | None,
    facts: Path | None,
) -> Setup:  # fmt: skip
    """Build the memory and the ticket files, or take those of the last start."""
    kept = out / "setup.json"
    tickets = out / "tickets" if export else None
    if not kept.exists():
        for name in ("transcripts", "patches", "memory", "tickets"):
            shutil.rmtree(out / name, ignore_errors=True)  # a start that was cut
        for name in ("transcripts", "patches"):
            (out / name).mkdir(parents=True)
        if export and tickets:
            write_tickets(export, repo.cut_date, tickets)
        built = build_memory(repo, export, facts, out / "memory")
        record = {**asdict(built), "ledger": str(built.ledger)}
        record["runtime"] = str(built.runtime)
        kept.write_text(json.dumps(record, indent=1), encoding="utf-8")
    raw = json.loads(kept.read_text(encoding="utf-8"))
    memory = Memory(**raw)
    memory = replace(memory, ledger=Path(raw["ledger"]), runtime=Path(raw["runtime"]))
    return Setup(repo, tasks, memory, tickets)


def check_scoring(repo: Repo, tasks: Sequence[Task], jobs: int) -> int:
    """How many tasks are not judged "no" at their base and "yes" with the fix."""

    def one(task: Task) -> bool:
        with tempfile.TemporaryDirectory(prefix="check-") as made:
            tree = Path(made, "tree")
            trees.unpack(task.base_tar, tree)
            before = score(repo, task, tree)
            after = score(repo, task, tree, with_fix=True)
        good = after.passed and not before.passed
        print(
            f"{task.id}: {'ok' if good else 'WRONG'}; base misses "
            f"{len(before.missed)}, fix misses {len(after.missed)}",
            flush=True,
        )
        return good

    with ThreadPoolExecutor(jobs) as pool:
        return list(pool.map(one, tasks)).count(False)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("bench", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--model", default="")
    parser.add_argument("--budget", type=float, default=0.0)
    parser.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS)[:4])
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--tasks-file", type=Path)
    parser.add_argument("--tasks", nargs="+")
    parser.add_argument("--tickets", type=Path)
    parser.add_argument("--facts", type=Path)
    parser.add_argument("--ruff", type=Path)
    parser.add_argument("--installed", type=Path)  # of cortex_install.sh
    parser.add_argument("--release", type=Path)
    parser.add_argument("--max-turns", type=int, default=60)
    parser.add_argument("--max-usd", type=float, default=1.0)
    parser.add_argument("--jobs", type=int, default=_JOBS)
    return parser.parse_args()


def main() -> int:
    args = _arguments()
    repo, every = read_repo(args.bench), read_tasks(args.bench, args.tasks_file)
    tasks = [task for task in every if not args.tasks or task.id in args.tasks]
    if args.check:
        return 1 if check_scoring(repo, tasks, args.jobs) else 0
    if not args.model:
        raise SystemExit("--model is needed to run agents")
    out = args.out.resolve()
    setup = prepare(repo, every, out, args.tickets, args.facts)
    setup = replace(setup, ruff=args.ruff)
    if args.installed:
        product = Installed((args.installed / "home").resolve(), args.release.resolve())
        setup = replace(setup, installed=product)
    limits = Limits(args.model, args.max_turns, args.max_usd)
    left = play_all(
        setup, args.arms, tasks, args.repeats, limits, args.budget, args.jobs, out
    )
    if left:
        print(f"{left} runs left: no budget or no quota; the same command goes on")
    print(json.dumps(summary(read_rows([out / "results.jsonl"])), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
