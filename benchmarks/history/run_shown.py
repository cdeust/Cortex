"""What should an agent be shown when it opens a file, or is given a task.

Each past repair is replayed with the ledger of the day before and the tree it
started from: its files are opened one by one, and its ticket is the task. The
rules are chosen on the repairs before ``--split``; those after it say what the
choice is worth. Files the repair did not touch are opened too, drawn at random:
whatever is shown there is beside the point.

    python -m benchmarks.history.run_shown CLONE --facts FACTS.jsonl --rev REV \
        --since DATE --split DATE --tickets TICKETS.jsonl \
        --verdicts VERDICTS.jsonl [--only REGEX] [--judge MODEL]

``--tickets`` was written by ``write_tickets.py``. A verdict that is already in
``--verdicts`` is not asked for again.

source: ADR-1148"""

from __future__ import annotations

import argparse
import json
import random
import re
from collections.abc import Iterator, Mapping, Sequence
from functools import cache
from pathlib import Path

from benchmarks.history.judge_causes import CAUSE, Note, fact_note, judge
from benchmarks.history.replay import (
    Repair,
    as_written,
    checker_at,
    past_repairs,
    read_fact_file,
)
from benchmarks.history.shown_rules import (
    ANY,
    Case,
    Rule,
    file_words,
    ledger_words,
    newest,
    pitfalls_first,
    score,
    shared_rarity,
    shown,
)
from mcp_server.core.history_rank import FILE_CLOSENESS, MIN_CLOSENESS
from mcp_server.core.history_repairs import is_code
from mcp_server.handlers.history_reading import History, read_history
from mcp_server.infrastructure import history_git as git

Verdicts = Mapping[tuple[str, str], int]
Places = Mapping[str, Sequence[Rule]]
_FILE, _TASK = "opened file", "statement"
_SEED = 20261231  # source: ADR-1148 — the seed of the other measures
_OTHERS = 5  # source: ADR-1148 — untouched files opened per repair

# source: ADR-1148 — the grid of the opened file: what decides, and how much
OPENED = [
    Rule("before: words rare in the file, 0.15", file_words, 0.15, 2, changed=False),
    Rule("words rare in the file, 0.05", file_words, 0.05, 2, changed=False),
    *(Rule(f"closest, {at}", ledger_words, at) for at in (0.0, 0.06, 0.1, 0.15)),
    Rule("in use: closest", ledger_words, FILE_CLOSENESS),
    Rule("in use, changed facts withheld", ledger_words, FILE_CLOSENESS, changed=False),
    Rule("in use, two facts", ledger_words, FILE_CLOSENESS, 2),
    Rule("newest", newest),
    Rule("newest pitfall", pitfalls_first),
    Rule("title of the last repair", newest, facts=0, repairs=1),
]
# source: ADR-1148 — the grid of the statement
STATEMENT = [
    Rule("in use: closest", ledger_words, MIN_CLOSENESS, 3),
    Rule("in use, changed facts withheld", ledger_words, MIN_CLOSENESS, 3, False),
    *(Rule(f"closest, {at}", ledger_words, at, 3) for at in (0.1, 0.12, 0.18, 0.2)),
    *(Rule(f"shared rarity, {at}", shared_rarity, at, 3) for at in (1.2, 1.4, 1.6)),
]


def _others(root: Path, repair: Repair) -> tuple[str, ...]:
    tree = git.list_files(root, repair.before)
    code = sorted(p for p in tree if is_code(p) and p not in repair.event.paths)
    rng = random.Random(f"{_SEED}{repair.event.ref}")
    return tuple(rng.sample(code, min(_OTHERS, len(code))))


def cases_of(history: History, facts: Path, tickets: Path, since: str) -> list[Case]:
    lines = tickets.read_text(encoding="utf-8").split("\n")
    rows = [json.loads(line) for line in lines if line]
    tasks = {row["source"]: f"{row['title']}\n\n{row['body']}" for row in rows}
    written = as_written(history, read_fact_file(facts))
    return [
        Case(
            repair,
            tasks[repair.event.source],
            cache(checker_at(history, repair.before).check),
            _others(history.root, repair),
        )
        for repair in past_repairs(history, written, since)
    ]


def notes_of(case: Case, places: Places) -> dict[str, Note]:
    """Every note some rule shows for this repair, under its key."""
    found = {}
    for place, rules in places.items():
        files = case.repair.files if place == _FILE else (ANY,)
        for rule in rules:
            found |= {note.key: note for note, _text in shown(rule, case, files)}
    return found


def control_of(case: Case) -> list[Note]:
    """One fact about other files, that no rule chose: the judge must say no."""
    touched = set(case.repair.files)
    beside = [f for f in case.repair.facts if f.paths and not touched & {*f.paths}]
    rng = random.Random(f"{_SEED}{case.repair.event.ref}")
    return [fact_note(rng.choice(beside))] if beside else []


def judged(
    cases: list[Case], places: Places, args: argparse.Namespace
) -> tuple[Verdicts, dict[str, object]]:
    """A verdict on every note shown, and how the judge did on the controls."""
    wanted, controls = {}, []
    for case in cases:
        notes, event = notes_of(case, places), case.repair.event
        drawn = [n for n in control_of(case) if notes and n.key not in notes]
        controls += [(event.source, note.key) for note in drawn]
        asked = [*notes.values(), *drawn]
        random.Random(f"{_SEED}{event.ref}").shuffle(asked)
        wanted[event] = asked
    verdicts, cost = judge(wanted, args.verdicts, args.judge, args.jobs)
    caused = sum(verdicts[key] == CAUSE for key in controls)
    summary = {"controls": len(controls), "controls_judged_cause": caused}
    return verdicts, {"judge_cost_usd": cost, **summary}


def rows(cases: list[Case], places: Places, verdicts: Verdicts) -> Iterator[dict]:
    for place, rules in places.items():
        for rule in rules:
            found = score(rule, cases, verdicts, opened=place == _FILE)
            yield {"place": place, **found}


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("clone", type=Path)
    for name in ("--facts", "--tickets", "--verdicts"):
        parser.add_argument(name, type=Path, required=True)
    for name in ("--rev", "--since", "--split"):
        parser.add_argument(name, required=True)
    parser.add_argument("--only", default="", help="rules whose name holds this regex")
    parser.add_argument("--judge", default="sonnet")
    parser.add_argument("--jobs", type=int, default=2)
    return parser.parse_args()


def main() -> None:
    args = _arguments()
    history = read_history(args.clone.resolve(), args.rev)
    cases = cases_of(history, args.facts, args.tickets, args.since)
    places = {
        place: [rule for rule in rules if re.search(args.only, rule.name)]
        for place, rules in ((_FILE, OPENED), (_TASK, STATEMENT))
    }
    verdicts, summary = judged(cases, places, args)
    print(json.dumps({"rev": history.rev, **summary}))
    split = git.utc_instant(args.split)
    chosen = [case for case in cases if case.repair.event.date < split]
    after = [case for case in cases if case.repair.event.date >= split]
    for part, held in (("chosen on", chosen), ("reported on", after)):
        for row in rows(held, places, verdicts):
            print(json.dumps({"part": part, **row}), flush=True)


if __name__ == "__main__":
    from mcp_server.hooks.wiring import wire_composition_root  # noqa: PLC0415 — source: issue #560

    wire_composition_root()
    main()
