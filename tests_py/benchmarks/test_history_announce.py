"""The announcement measure hides what it says it hides, and counts what it says."""

from __future__ import annotations

import json
import random

import pytest

from benchmarks.history import announce, announce_files, run_announce
from benchmarks.history.announce import BUG, CHOICE, CONTROL, LIST, OPEN, Case
from mcp_server.core.history_model import COMMIT, PITFALL, HistoryEvent, HistoryFact
from tests_py._history_repo import HistoryRepo

_EARLY, _LATE = "2026-01-05T10:00:00+00:00", "2026-02-03T10:00:00+00:00"


def _event(ref: str, title: str = "fix: the pool", *paths: str) -> HistoryEvent:
    body = "The pool leaked because it is never closed."
    return HistoryEvent(COMMIT, ref, "2026-02-03T10:00:00Z", title, body, paths)


def _fact(ref: str, claim: str = "Close the pool after use.") -> HistoryFact:
    return HistoryFact(PITFALL, claim, "q", f"commit:{ref}", "2026-01-01")


def _case(ref: str, *facts: str, question: str = OPEN, family: str = BUG) -> Case:
    return Case(_event(ref), family, question, tuple(_fact(f) for f in facts))


@pytest.fixture
def repo(tmp_path) -> HistoryRepo:
    """Two repairs of one file on each side of the cut, and one of a later file."""
    repo = HistoryRepo(tmp_path / "repo")
    repo.commit("add", _EARLY, src__a_py="0\n", src__b_py="0\n", src__c_py="0\n")
    for step in (1, 2):
        repo.commit("fix: the pool leaks", _EARLY, src__a_py=f"{step}\n")
    repo.commit("add another", _LATE, src__new_py="0\n")
    repo.commit("fix: the new file", _LATE, src__new_py="1\n")
    repo.commit("fix: the pool again", _LATE, src__a_py="3\n")
    repo.commit("bump version", _LATE, src__b_py="3\n")
    return repo


@pytest.mark.parametrize("before", ["2026-02-01", "2026-02-03T11:59:59+02:00"])
def test_the_hidden_events_are_later_and_in_files_of_the_cut(repo, before):
    cut, hidden = run_announce._hidden(repo.root, before)
    assert repo.git("log", "-1", "--format=%s", cut) == "fix: the pool leaks"
    assert [(event.title, family, files) for event, family, files in hidden] == [
        ("fix: the pool again", BUG, ("src/a.py",))
    ]


def test_an_event_at_the_cut_is_not_hidden(repo):
    _cut, hidden = run_announce._hidden(repo.root, "2026-02-03T12:00:00+02:00")
    assert hidden == []


def test_the_family_of_an_event():
    kept = "We keep one pool rather than two because a second one leaks."
    chosen = HistoryEvent(COMMIT, "1", "", "change the pool", kept)
    assert announce.family_of(_event("1")) == BUG
    assert announce.family_of(_event("1", 'Revert "x"')) == CHOICE
    assert announce.family_of(chosen) == CHOICE
    assert announce.family_of(HistoryEvent(COMMIT, "1", "", "bump version")) == ""


def test_a_control_shows_the_facts_of_another_event_and_none_of_its_own():
    cases = [_case(str(n), f"f{n}", "common") for n in range(6)]
    mixed = announce.with_controls([*cases, _case("empty")], seed=1)
    controls = [case for case in mixed if case.question == CONTROL]
    assert sorted(c.event.ref for c in controls) == [str(n) for n in range(6)]
    for case in controls:
        assert case.facts and f"commit:f{case.event.ref}" not in {
            fact.source for fact in case.facts
        }
    assert mixed == announce.with_controls([*cases, _case("empty")], seed=1)


def test_the_judge_is_not_told_which_case_is_a_control():
    case = _case("1", "a")
    control = Case(case.event, case.family, CONTROL, case.facts)
    assert announce.judge_prompt([case]) == announce.judge_prompt([control])


@pytest.mark.parametrize(
    ("words", "verdict"),
    [
        ({"fact_words": "close the pool", "event_words": "never closed"}, 2),
        ({"fact_words": "close the pool", "event_words": "never opened"}, 1),
        ({"fact_words": "drain the pool", "event_words": "never closed"}, 1),
        ({"fact_words": "", "event_words": ""}, 1),
        ({}, 1),
    ],
)
def test_an_announcement_must_quote_both_texts(words, verdict):
    answer = json.dumps([{"case": 1, "fact": 1, "verdict": 2, **words}])
    assert announce.read_verdicts(f"Here: {answer}", [_case("1", "a")]) == [[verdict]]


def test_a_judge_that_says_nothing_is_an_error():
    with pytest.raises(ValueError):
        announce.read_verdicts("I cannot judge.", [_case("1", "a")])


def test_the_counts_leave_the_controls_out_of_what_was_announced():
    judged = [
        (_case("1", "a", "b"), [2, 0]),
        (_case("1", "a", question=LIST), [2]),
        (_case("2", "a", question=CONTROL), [2]),
        (_case("3", "a", family=CHOICE), [1]),
    ]
    assert announce.announced(judged) == {BUG: 1}
    table = announce.summarize(judged)
    assert table["bug/open"] == {
        "events": 1, "announced": 1, "facts": 2, "announcing": 1, "unrelated": 1,
    }  # fmt: skip
    assert table["bug/control"]["announced"] == 1


def test_the_files_announced_are_those_repaired_before_the_cut(repo, monkeypatch):
    monkeypatch.setattr(announce_files, "SIZES", (1, 2))
    found = announce_files.measure(repo.root, "2026-02-01", "9999")
    assert (found["announced"], found["files"]) == (["src/a.py"], 3)
    assert found["hidden_bugs"] == 1  # the repair of the later file is not one
    assert found["scores"][1]["repaired"] == (1.0, 1.0)
    offset = announce_files.measure(repo.root, "2026-02-01T02:00:00+02:00", "9999")
    assert offset == found


def test_a_list_drawn_at_random_scores_what_chance_gives():
    files = [f"{n}.py" for n in range(10)]
    touched, broke = announce_files.chance(files, 5, [{"0.py"}])
    assert touched == pytest.approx(0.5, abs=0.05)
    assert broke == pytest.approx(0.1, abs=0.01)
    assert announce_files.score({"0.py", "1.py"}, [{"0.py"}, {"9.py"}]) == (0.5, 0.5)


def test_a_repository_smaller_than_the_list_is_drawn_whole():
    assert announce_files.chance(["a", "b"], 20, [{"a"}]) == (1.0, 0.5)


def test_a_measure_without_a_hidden_repair_says_so(repo):
    with pytest.raises(ValueError, match="0 hidden repairs"):
        announce_files.measure(repo.root, "2026-03-01", "9999")


def test_the_events_judged_are_drawn_the_same_way_every_time():
    hidden = [(_event(str(n)), BUG, ()) for n in range(30)]
    shuffled = random.Random(3).sample(hidden, 30)
    first, second = (run_announce._pick(rows, 5) for rows in (hidden, shuffled))
    assert first == second and len(first) == 5
