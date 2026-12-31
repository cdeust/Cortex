"""Choose the facts an agent is shown: they apply, and their check passes now.

Shared by the tool (``recall_history``) and by the hook that shows facts while
an agent works (``hooks/history_context.py``).

source: ADR-1148"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from mcp_server.core.history_check import CheckResult
from mcp_server.core.history_checker import HistoryChecker
from mcp_server.core.history_model import (
    HistoryEvent,
    HistoryFact,
    parse_fact,
)
from mcp_server.core.history_rank import Match

# source: ADR-1148 — candidates checked for each fact asked, so that a run of
# outdated facts does not hide the one that still holds
_CHECKED_PER_FACT = 5


@dataclass(frozen=True)
class Ledger:
    """What was read of one repository, ready to be asked."""

    facts: tuple[HistoryFact, ...]
    tickets: Mapping[str, HistoryEvent] = field(default_factory=dict)
    companions: Mapping[str, Any] = field(default_factory=dict)


def open_ledger(
    contents: Iterable[str],
    tickets: Iterable[Mapping[str, Any]],
    manifest: Mapping[str, Any],
) -> Ledger:
    """The ledger from the records ``infrastructure.history_ledger`` read."""
    facts = tuple(fact for fact in map(parse_fact, contents) if fact is not None)
    events = {}
    for record in tickets:
        event = HistoryEvent(**{**record, "paths": tuple(record["paths"])})
        events[event.source] = event
    return Ledger(facts, events, manifest["companions"])


def select(
    matches: Sequence[Match],
    checker: HistoryChecker,
    limit: int,
    shown: Collection[str] = (),
) -> tuple[list[tuple[Match, CheckResult]], Counter[str]]:
    """The first ``limit`` matches whose check passes now, and why others failed.

    One source gives one fact per answer: three facts of the same commit say
    less than one fact of three commits. ``shown`` names the sources an agent
    was given already.
    """
    kept: list[tuple[Match, CheckResult]] = []
    withheld: Counter[str] = Counter()
    seen = set(shown)
    for match in matches[: limit * _CHECKED_PER_FACT]:
        if match.fact.source in seen:
            continue
        verdict = checker.check(match.fact)
        if not verdict.usable:
            withheld[verdict.status] += 1
            continue
        seen.add(match.fact.source)
        kept.append((match, verdict))
        if len(kept) == limit:
            break
    return kept, withheld
