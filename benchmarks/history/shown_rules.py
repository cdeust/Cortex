"""Rules that say which notes an agent sees, scored on past repairs.

A rule answers two questions: what to show about a file that is opened, and what
to show for the statement of a task. ``run_shown.py`` replays past repairs and
gives every rule the same verdicts.

source: ADR-1148"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache

from benchmarks.history.judge_causes import (
    CAUSE,
    UNRELATED,
    Note,
    fact_note,
    repair_note,
)
from benchmarks.history.replay import Repair, interval
from mcp_server.core.history_check import HOLDS, SOURCE_ONLY, USABLE, CheckResult
from mcp_server.core.history_model import PITFALL, HistoryFact
from mcp_server.core.history_rank import FactIndex, Match, facts_on, words_of
from mcp_server.hooks.history_context import render

ANY = ""  # the statement of the task: no file is opened
_MIN_SHARED = 2  # source: mcp_server/core/history_rank.py, the same bound


@dataclass(frozen=True)
class Case:
    """One past repair, the ticket it answers, and the check of each fact."""

    repair: Repair
    task: str
    check: Callable[[HistoryFact], CheckResult]
    others: tuple[str, ...] = ()

    def __hash__(self) -> int:
        return hash(self.repair.event.source)


Order = Callable[[Case, str, float], list[HistoryFact]]


@lru_cache(maxsize=None)
def _index(case: Case) -> FactIndex:
    return FactIndex(case.repair.facts)


@lru_cache(maxsize=None)
def _near(case: Case, closeness: float) -> tuple[HistoryFact, ...]:
    return tuple(m.fact for m in _index(case).match(case.task, (), closeness))


def ledger_words(case: Case, path: str, closeness: float) -> list[HistoryFact]:
    """Closest first; a word is rare when few facts of the ledger hold it."""
    return [f for f in _near(case, closeness) if path == ANY or path in f.paths]


def file_words(case: Case, path: str, closeness: float) -> list[HistoryFact]:
    """The first rule of the hook: rare among the few facts of that file."""
    index = FactIndex(facts_on(case.repair.facts, path))
    return [match.fact for match in index.match(case.task, (), closeness)]


@lru_cache(maxsize=None)
def _rare(case: Case) -> tuple[tuple[float, HistoryFact], ...]:
    facts = case.repair.facts
    held = Counter(word for fact in facts for word in _words(fact))
    rarity = {n: math.log((len(facts) + 1) / (n + 0.5)) for n in set(held.values())}
    weight = {word: rarity[count] for word, count in held.items()}
    unheld = math.log(2 * len(facts) + 2) if facts else 1.0
    asked = frozenset(words_of(case.task))
    length = math.sqrt(sum(weight.get(word, unheld) for word in asked)) or 1.0
    found = []
    for fact in facts:
        shared = asked & _words(fact)
        if len(shared) >= _MIN_SHARED:
            found.append((sum(weight[word] for word in shared) / length, fact))
    found.sort(key=lambda row: (row[0], row[1].date), reverse=True)
    return tuple(found)


@lru_cache(maxsize=None)
def _words(fact: HistoryFact) -> frozenset[str]:
    names = " ".join(path.rsplit("/", 1)[-1] for path in fact.paths)
    text = f"{fact.when} {fact.claim} {fact.quote} {fact.why} {names}"
    return frozenset(words_of(text))


def shared_rarity(case: Case, path: str, closeness: float) -> list[HistoryFact]:
    """The rarity of the shared words, whatever the length of the fact: BM25
    with neither term frequency nor length normalisation."""
    return [
        fact
        for near, fact in _rare(case)
        if near >= closeness and (path == ANY or path in fact.paths)
    ]


def newest(case: Case, path: str, closeness: float) -> list[HistoryFact]:
    found = facts_on(case.repair.facts, path)
    return sorted(found, key=lambda f: (f.date, f.source), reverse=True)


def pitfalls_first(case: Case, path: str, closeness: float) -> list[HistoryFact]:
    found = newest(case, path, closeness)
    return sorted(found, key=lambda fact: fact.kind != PITFALL)


@dataclass(frozen=True)
class Rule:
    """Which facts appear, how many, and how many titles of past repairs."""

    name: str
    order: Order
    closeness: float = 0.0
    facts: int = 1
    changed: bool = True
    repairs: int = 0


def shown(rule: Rule, case: Case, files: Sequence[str]) -> list[tuple[Note, str]]:
    """The notes a session sees while it opens ``files``, with their text."""
    allowed = USABLE if rule.changed else {HOLDS, SOURCE_ONLY}
    seen: set[str] = set()
    found = []
    for path in files:
        left = rule.facts
        for fact in rule.order(case, path, rule.closeness):
            if not left:
                break
            verdict = case.check(fact)
            if fact.source not in seen and verdict.status in allowed:
                left -= 1
                seen.add(fact.source)
                text = render(Match(fact, 0.0, (), (path,)), verdict)
                found.append((fact_note(fact), text))
        earlier = [event for event in case.repair.earlier if path in event.paths]
        for event in earlier[: rule.repairs]:
            if event.source not in seen:
                seen.add(event.source)
                found.append((repair_note(event), f"- {event.title}"))
    return found


def score(
    rule: Rule,
    cases: Sequence[Case],
    verdicts: Mapping[tuple[str, str], int],
    opened: bool,
) -> dict[str, object]:
    """Repairs whose cause was shown, and what was shown beside the point."""
    counts: Counter[str] = Counter()
    for case in cases:
        files = case.repair.files if opened else (ANY,)
        notes = shown(rule, case, files)
        said = [verdicts[case.repair.event.source, note.key] for note, _text in notes]
        counts["caused"] += CAUSE in said
        counts["notes"] += len(said)
        counts["cause"] += said.count(CAUSE)
        counts["beside"] += said.count(UNRELATED)
        counts["chars"] += sum(len(text) for _note, text in notes)
        counts["files"] += len(files)
        if opened:
            counts["others"] += len(case.others)
            counts["other_notes"] += len(shown(rule, case, case.others))
    return {
        "rule": rule.name,
        "repairs": len(cases),
        "cause_shown": counts["caused"],
        "cause_shown_pct": interval(counts["caused"], len(cases)),
        "notes": counts["notes"],
        "notes_on_cause_pct": interval(counts["cause"], counts["notes"]),
        "notes_unrelated": counts["beside"],
        "chars_per_file": round(counts["chars"] / max(1, counts["files"])),
        "other_files": counts["others"],
        "notes_on_other_files": counts["other_notes"],
    }
