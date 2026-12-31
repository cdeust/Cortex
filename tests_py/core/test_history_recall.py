"""What is chosen among the facts that match: checked, one per source."""

from __future__ import annotations

from dataclasses import asdict

from mcp_server.core.history_check import CheckResult
from mcp_server.core.history_model import ISSUE, PITFALL, HistoryEvent, HistoryFact
from mcp_server.core.history_model import render_fact
from mcp_server.core.history_rank import Match
from mcp_server.core.history_recall import open_ledger, select


class _Checker:
    """Answers the status written in the fact's claim, and counts its checks."""

    def __init__(self) -> None:
        self.asked = 0

    def check(self, fact: HistoryFact) -> CheckResult:
        self.asked += 1
        return CheckResult(fact.claim, "")


def _match(source: str, status: str = "holds") -> Match:
    return Match(HistoryFact(PITFALL, status, "q", f"pr:{source}", ""), 1.0, (), ())


def _select(matches: list[Match], limit: int = 2, shown: tuple = ()):
    checker = _Checker()
    kept, withheld = select(matches, checker, limit, shown)
    return [m.fact.source for m, _v in kept], dict(withheld), checker.asked


def test_a_fact_that_fails_is_counted_and_the_next_takes_its_place():
    matches = [_match("1", "dropped"), _match("2"), _match("3", "broken"), _match("4")]
    assert _select(matches) == (["pr:2", "pr:4"], {"dropped": 1, "broken": 1}, 4)


def test_one_source_gives_one_fact():
    matches = [_match("1"), _match("1"), _match("2")]
    assert _select(matches) == (["pr:1", "pr:2"], {}, 2)


def test_a_source_already_shown_is_not_shown_again_nor_checked():
    assert _select([_match("1"), _match("2")], shown=("pr:1",)) == (["pr:2"], {}, 1)


def test_the_checks_of_one_answer_are_bounded():
    kept, withheld, asked = _select([_match(str(n), "gone") for n in range(50)])
    assert (kept, withheld, asked) == ([], {"gone": 10}, 10)


def test_a_ledger_opens_with_its_facts_and_tickets():
    fact = HistoryFact(PITFALL, "c", "q", "issue:4", "", paths=("a.py",))
    event = HistoryEvent(ISSUE, "4", "", "t", "q", ("a.py",))
    ledger = open_ledger(
        [render_fact(fact), "not a fact"], [asdict(event)], {"companions": {"a": []}}
    )
    assert ledger.facts == (fact,)
    assert ledger.tickets == {"issue:4": event}
    assert ledger.companions == {"a": []}
