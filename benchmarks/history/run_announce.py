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


def _hidden(root: Path, before: str) -> tuple[str, list]:
    """The commit of the cut and the bugs and decisions that came after it."""
    cut = git.last_commit_before(root, before)
    alive = frozenset(git.list_files(root, cut))
    commits, instant = git.read_commits(root, "HEAD"), git.utc_instant(before)
    after = [commit_event(c) for c in commits if c.date > instant]
    return cut, announce.hidden_events(after, alive)


def _judge_all(
    cases: list[Case], model: str, jobs: int
) -> tuple[list[tuple[Case, list[int]]], float]:
    starts = range(0, len(cases), _CASES_PER_CALL)
    groups = [cases[at : at + _CASES_PER_CALL] for at in starts]
    with ThreadPoolExecutor(jobs) as pool:
        judged = list(pool.map(lambda group: _judge(group, model), groups))
    pairs = [
        pair
        for group, (verdicts, _cost) in zip(groups, judged, strict=True)
        for pair in zip(group, verdicts, strict=True)
    ]
    return pairs, round(sum(cost for _verdicts, cost in judged), 3)


def _row(case: Case, verdicts: list[int]) -> str:
    facts = [{"source": f.source, "claim": f.claim} for f in case.facts]
    row = {"event": case.event.source, "title": case.event.title, "facts": facts}
    row |= {"family": case.family, "question": case.question, "verdicts": verdicts}
    return json.dumps(row, ensure_ascii=False) + "\n"


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("clone", type=Path)
    parser.add_argument("--before", required=True)
    parser.add_argument("--facts", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--events", type=int, default=60)
    parser.add_argument("--judge", default="sonnet")
    parser.add_argument("--jobs", type=int, default=8)
    return parser.parse_args()


def main() -> None:
    args = _arguments()
    texts = [text for found in read_facts(args.facts).values() for text in found]
    index = FactIndex([fact for fact in map(parse_fact, texts) if fact])
    cut, hidden = _hidden(args.clone.resolve(), args.before)
    picked = _pick(hidden, args.events)
    cases = announce.with_controls(_cases(index, picked), SEED)
    pairs, cost = _judge_all(cases, args.judge, args.jobs)
    report = {
        "cut": cut,
        "facts": len(texts),
        "hidden": Counter(family for _event, family, _files in hidden),
        "asked": Counter(family for _event, family, _files in picked),
        "announced": announce.announced(pairs),
        "table": announce.summarize(pairs),
        "judge_cost_usd": cost,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, indent=1)
    (args.out / "report.json").write_text(text, encoding="utf-8")
    rows = "".join(_row(case, verdicts) for case, verdicts in pairs)
    (args.out / "cases.jsonl").write_text(rows, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    from mcp_server.hooks.wiring import wire_composition_root  # noqa: PLC0415 — source: issue #560

    wire_composition_root()
    main()
