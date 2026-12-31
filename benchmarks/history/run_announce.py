"""Run the announcement measure on one repository (``announce.py`` explains it).

    python -m benchmarks.history.run_announce CLONE --before DATE \
        --facts FACTS.jsonl --out DIR [--events N] [--judge MODEL]

``--facts`` was written by ``scripts/history_distill.py --before DATE``: the
reader of the past never saw what is judged here.

source: ADR-1148"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from benchmarks.history import announce
from benchmarks.history.announce import CHOICE, LIST, OPEN, SHOWN, BUG, Case
from mcp_server.core.history_model import parse_fact
from mcp_server.core.history_rank import FactIndex
from mcp_server.handlers.history_reading import commit_event
from mcp_server.infrastructure import history_git as git
from mcp_server.infrastructure.history_ledger import read_facts
from scripts.history_distill import ask_claude

SEED = 20261231  # source: ADR-1148 — the date the protocol was written
_CASES_PER_CALL = 8  # source: ADR-1148 — short enough for the judge to read all


def _cases(index: FactIndex, picked: list) -> list[Case]:
    cases = []
    for event, family, files in picked:
        opened = [m.fact for m in index.match("", files) if m.paths][:SHOWN]
        listed = [m.fact for m in index.match(event.text, ())][:SHOWN]
        cases.append(Case(event, family, OPEN, tuple(opened)))
        cases.append(Case(event, family, LIST, tuple(listed)))
    return cases


def _judge(cases: list[Case], model: str) -> tuple[list[list[int]], float]:
    answer = ask_claude(announce.judge_prompt(cases), model)
    return announce.read_verdicts(answer["result"], cases), answer["total_cost_usd"]


def _pick(hidden: list, wanted: int) -> list:
    """``wanted`` events of each family, drawn once with the fixed seed."""
    rng = random.Random(SEED)
    picked = []
    for family in (BUG, CHOICE):
        rows = sorted((h for h in hidden if h[1] == family), key=lambda h: h[0].ref)
        picked += rng.sample(rows, min(wanted, len(rows)))
    return picked


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("clone", type=Path)
    parser.add_argument("--before", required=True)
    parser.add_argument("--facts", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--events", type=int, default=60)
    parser.add_argument("--judge", default="sonnet")
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    root, facts = args.clone.resolve(), read_facts(args.facts)
    index = FactIndex([fact for fact in map(parse_fact, facts) if fact])
    cut = git.last_commit_before(root, args.before)
    alive = frozenset(git.list_files(root, cut))
    after = [
        commit_event(c) for c in git.read_commits(root, "HEAD") if c.date > args.before
    ]
    hidden = announce.hidden_events(after, alive)
    totals = Counter(family for _event, family, _files in hidden)
    cases = announce.with_controls(_cases(index, _pick(hidden, args.events)), SEED)
    groups = [
        cases[i : i + _CASES_PER_CALL] for i in range(0, len(cases), _CASES_PER_CALL)
    ]
    with ThreadPoolExecutor(args.jobs) as pool:
        judged = list(pool.map(lambda group: _judge(group, args.judge), groups))
    pairs = [
        pair
        for group, (verdicts, _cost) in zip(groups, judged, strict=True)
        for pair in zip(group, verdicts, strict=True)
    ]
    report = {
        "cut": cut, "facts": len(facts), "hidden": dict(totals),
        "asked": {f: min(args.events, n) for f, n in totals.items()},
        "table": announce.summarize(totals, pairs),
        "judge_cost_usd": round(sum(cost for _v, cost in judged), 3),
    }  # fmt: skip
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_text(
        json.dumps(report, indent=1), encoding="utf-8"
    )
    rows = [
        {"event": c.event.source, "title": c.event.title, "family": c.family,
         "question": c.question, "verdicts": v,
         "facts": [{"source": f.source, "claim": f.claim} for f in c.facts]}
        for c, v in pairs
    ]  # fmt: skip
    text = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    (args.out / "cases.jsonl").write_text(text + "\n", encoding="utf-8")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
