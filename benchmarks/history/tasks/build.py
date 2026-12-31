#!/usr/bin/env python3
"""Turn the hidden months of one repository into judged, stated, frozen tasks.

    python -m benchmarks.history.tasks.build <bench>/<repo> --limit N --model NAME \
        --costs FILE --budget USD [--tickets DIR] [--by-month] [--jobs N]

``<bench>/<repo>/work/config.json`` says where the clone and the environment are.
Every step is kept under ``work/``: a stopped run resumes and pays nothing twice.

source: PROTOCOL.md"""

from __future__ import annotations

import argparse
import json
import random
import re
import tempfile
import threading
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import batched, zip_longest
from pathlib import Path

from benchmarks.history.tasks import freeze, trees
from benchmarks.history.tasks.mine import Candidate, find_candidates, is_test_module
from benchmarks.history.tasks.names import needed
from benchmarks.history.tasks.statement import (
    MAX_TESTS_CHARS,
    Brief,
    RefusedStatementError,
    make_statement,
)
from benchmarks.history.tasks.suite import Suite, scratch
from benchmarks.history.tasks.validate import NotATaskError, validate
from mcp_server.infrastructure.history_tickets import TicketRecord, read_tickets
from scripts.history_distill import ask_claude

SEED = 1148  # source: PROTOCOL.md, "Which tasks are kept"
MAX_NAMES = 3  # source: PROTOCOL.md, "What a task is", point 6
_NUMBER = re.compile(r"#(\d+)")


class Purse:
    """Asks a model, writes what each call cost, and stops at the budget."""

    def __init__(self, model: str, ledger: Path, budget: float, label: str):
        self._model, self._ledger = model, ledger
        self._budget, self._label = budget, label
        self._lock = threading.Lock()

    def spent(self) -> float:
        if not self._ledger.exists():
            return 0.0
        lines = self._ledger.read_text("utf-8").splitlines()
        return sum(json.loads(line)["cost_usd"] for line in lines)

    def ask(self, prompt: str) -> str:
        if self.spent() >= self._budget:
            raise RuntimeError(f"budget of {self._budget} USD reached")
        answer = ask_claude(prompt, self._model)
        line = {"for": self._label, "cost_usd": answer["total_cost_usd"]}
        with self._lock, self._ledger.open("a", encoding="utf-8") as out:
            out.write(json.dumps(line) + "\n")
        return answer["result"]


@dataclass(frozen=True)
class Job:
    """What every candidate of one repository needs."""

    clone: Path
    suite: Suite
    work: Path
    tickets: dict[int, TicketRecord]
    ask: Callable[[str], str]


def ordered(candidates: Sequence[Candidate], by_month: bool) -> list[Candidate]:
    """The random order of the protocol; one commit per ticket number."""
    drawn = sorted(candidates, key=lambda c: c.sha)
    random.Random(SEED).shuffle(drawn)
    if by_month:
        months: dict[str, list[Candidate]] = {}
        for candidate in drawn:
            months.setdefault(candidate.date[:7], []).append(candidate)
        turns = zip_longest(*(months[month] for month in sorted(months)))
        drawn = [c for turn in turns for c in turn if c]
    kept, seen = [], set()
    for candidate in drawn:
        number = _NUMBER.search(candidate.message)
        if not number or number[1] not in seen:
            kept.append(candidate)
        if number:
            seen.add(number[1])
    return kept


def _texts(clone: Path, sha: str, paths: Sequence[str]) -> dict[str, str]:
    with tempfile.TemporaryDirectory() as folder:
        listed = trees.git(clone, "ls-tree", "-r", "-z", "--name-only", sha).decode()
        present = set(listed.split("\0")) & set(paths)
        if present:
            trees.write_tree(clone, sha, Path(folder), sorted(present))
        return {p: (Path(folder) / p).read_text("utf-8", "replace") for p in present}


def brief_of(clone: Path, candidate: Candidate) -> Brief:
    old = _texts(clone, candidate.parent, candidate.source)
    new = _texts(clone, candidate.sha, candidate.source)
    modules = [path for path in candidate.tests if is_test_module(path)]
    names, places = needed(old, new, _texts(clone, candidate.sha, modules))
    patch = trees.source_patch(clone, candidate.sha, candidate.source)
    tests = trees.source_patch(clone, candidate.sha, candidate.tests)
    return Brief(
        candidate.message, patch.decode("utf-8", "replace"),
        tests.decode("utf-8", "replace"), candidate.source, names, places,
    )  # fmt: skip


def _linked(candidate: Candidate, tickets: dict[int, TicketRecord]) -> list[str]:
    numbers = [int(number) for number in _NUMBER.findall(candidate.message)]
    linked = [tickets[n] for n in numbers if n in tickets]
    return [f"{t.title}\n\n{t.body}" for t in linked if not t.is_pull_request][:1]


def _work_out(candidate: Candidate, job: Job) -> dict:
    brief = brief_of(job.clone, candidate)
    try:
        if len(brief.names) > MAX_NAMES:
            raise NotATaskError("tests call too many new names")
        if len(brief.tests) > MAX_TESTS_CHARS:
            raise NotATaskError("tests too long")
        with scratch(job.work) as folder:
            judged = validate(job.clone, candidate, job.suite, Path(folder))
        text, origin = make_statement(brief, _linked(candidate, job.tickets), job.ask)
    except NotATaskError as refusal:
        return {"dropped": str(refusal)}
    except RefusedStatementError as refusal:
        return {"dropped": "statement refused", "detail": str(refusal)}
    return {
        "fail_to_pass": judged.fail_to_pass, "pass_to_pass": judged.pass_to_pass,
        "statement": text, "origin": origin, "names": brief.names,
    }  # fmt: skip


def settle(candidate: Candidate, job: Job) -> dict:
    """What a candidate became; worked out once and kept."""
    kept = job.work / "settled" / f"{candidate.sha}.json"
    if not kept.exists():
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps(_work_out(candidate, job), indent=1), "utf-8")
    return json.loads(kept.read_text("utf-8"))


def collect(
    drawn: Sequence[Candidate], job: Job, limit: int, jobs: int
) -> tuple[list[tuple[Candidate, dict]], Counter[str], int]:
    """The first ``limit`` valid tasks in the drawn order, and what was dropped."""
    valid, dropped, tried = [], Counter(), 0
    with ThreadPoolExecutor(jobs) as pool:
        for group in batched(drawn, jobs):
            for candidate, found in zip(
                group, pool.map(lambda c: settle(c, job), group), strict=True
            ):
                tried += 1
                if "dropped" in found:
                    dropped[found["dropped"]] += 1
                else:
                    valid.append((candidate, found))
            print(f"tried {tried}, valid {len(valid)}", flush=True)
            if len(valid) >= limit:
                break
    return valid[:limit], dropped, tried


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("repo", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--costs", type=Path, required=True)
    parser.add_argument("--budget", type=float, required=True)
    parser.add_argument("--tickets", type=Path)
    parser.add_argument("--by-month", action="store_true")
    parser.add_argument("--jobs", type=int, default=3)
    return parser.parse_args()


def main() -> int:
    args = _arguments()
    config = json.loads((args.repo / "work" / "config.json").read_text("utf-8"))
    clone = Path(config["clone"])
    found, dropped = find_candidates(
        clone, config["cut_sha"], config["cut_date"], config["tip"]
    )
    tickets = read_tickets(args.tickets) if args.tickets else []
    purse = Purse(args.model, args.costs, args.budget, config["name"])
    suite = Suite(
        config["env"], tuple(config["test_prefix"]), config.get("env_vars", {})
    )
    job = Job(
        clone, suite, args.repo / "work", {t.number: t for t in tickets}, purse.ask
    )
    drawn = ordered(found, args.by_month)
    valid, refused, tried = collect(drawn, job, args.limit, args.jobs)
    freeze.write_repository(args.repo, config, valid)
    stats = {
        "candidates": len(found), "not_candidates": dict(dropped), "drawn": len(drawn),
        "tried": tried, "dropped": dict(refused), "valid": len(valid),
    }  # fmt: skip
    (args.repo / "work" / "stats.json").write_text(json.dumps(stats, indent=1), "utf-8")
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
