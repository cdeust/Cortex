"""The memory put back at a past date knows nothing later, and the judges stay blind."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from benchmarks.history import judge_causes, run_shown, still_true, write_tickets
from benchmarks.history.judge_causes import CAUSE, SAME_AREA, UNRELATED, Asked, Note
from benchmarks.history.replay import (
    Repair,
    as_written,
    checker_at,
    interval,
    past_repairs,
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
from mcp_server.core.history_check import CHANGED, GONE, HOLDS, CheckResult
from mcp_server.core.history_model import (
    COMMIT,
    DECISION,
    PITFALL,
    HistoryEvent,
    HistoryFact,
)
from mcp_server.handlers.history_reading import read_history
from tests_py._history_repo import HistoryRepo

_LINE = "    return close_pool(connection, wait=True)"
_DAYS = [f"2026-01-0{day}T10:00:00+00:00" for day in range(1, 7)]


def _fact(ref: str, claim: str, *paths: str, **more) -> HistoryFact:
    source = f"commit:{ref}"
    told = {"kind": PITFALL, "date": f"2026-01-0{ref[-1]}T10:00:00Z", **more}
    return HistoryFact(claim=claim, quote=claim, source=source, paths=paths, **told)


@pytest.fixture
def repo(tmp_path) -> HistoryRepo:
    """Two repairs of a file, the line of the first rewritten between them."""
    repo = HistoryRepo(tmp_path / "repo")
    repo.commit("add", _DAYS[0], src__a_py="0\n", src__b_py="0\n")
    repo.commit("fix: close the pool", _DAYS[1], src__a_py=f"{_LINE}\n")
    repo.commit("move the pool", _DAYS[2], src__a_py="    return run(connection)\n")
    repo.commit("fix: the pool again", _DAYS[3], src__a_py="1\n", src__new_py="1\n")
    repo.commit("fix: the words", _DAYS[4], README_md="1\n")
    return repo


def _first_repair(repo: HistoryRepo) -> HistoryFact:
    sha = repo.git("rev-parse", "HEAD~3")
    return replace(_fact("2", "fix: close the pool"), source=f"commit:{sha}")


def test_a_repair_sees_only_what_was_written_a_day_before(repo):
    history = read_history(repo.root, "HEAD")
    known = _fact("2", "close it", "src/a.py")
    same_day = replace(known, date="2026-01-03T10:00:01Z")
    first, second = past_repairs(history, [known, same_day], "2026-01-01")
    assert (first.event.title, first.facts, first.earlier) == (
        "fix: close the pool", (), ()
    )  # fmt: skip
    assert second.files == ("src/a.py",)  # neither a new file nor a document
    assert second.before == repo.git("rev-parse", "HEAD~2")
    assert second.facts == (known,)
    assert second.earlier == (first.event,)


def test_a_repair_of_many_files_is_left_out(repo):
    many = {f"src__{name}_py": "1\n" for name in "cdefgh"}
    repo.commit("add more", _DAYS[4], **many)
    repo.commit("fix: all of them", _DAYS[5], **{name: "2\n" for name in many})
    history = read_history(repo.root, "HEAD")
    found = past_repairs(history, (), "2026-01-05")
    assert [repair.event.title for repair in found] == []


def test_a_fact_is_checked_on_the_tree_of_the_revision_not_on_the_disk(repo):
    history = read_history(repo.root, "HEAD")
    (fact,) = as_written(history, [_first_repair(repo)])
    assert fact.paths == ("src/a.py",)
    assert [anchor.line for anchor in fact.anchors] == [_LINE.strip()]
    repo.write("src/a.py", "nothing of it\n")
    assert checker_at(history, "HEAD~3").check(fact).status == HOLDS
    assert checker_at(history, "HEAD~2").check(fact).status == CHANGED
    (repo.root / "src/a.py").unlink()
    assert checker_at(history, "HEAD").check(fact).status == CHANGED


def test_the_interval_of_a_share():
    assert interval(0, 0) == (0.0, 0.0, 100.0)
    assert interval(37, 46) == (80.4, 66.8, 89.3)


# --- is a fact still true -------------------------------------------------------


def test_the_draw_takes_one_fact_per_commit_and_is_always_the_same():
    facts = [_fact(f"c{n % 4}", f"claim {n}") for n in range(12)]
    found = [CHANGED if n % 4 < 3 else HOLDS for n in range(12)]
    picked = still_true.draw(facts, found, {CHANGED: 2, HOLDS: 5})
    assert picked == still_true.draw(facts, found, {CHANGED: 2, HOLDS: 5})
    assert [status for _fact, status in picked] == [CHANGED, CHANGED, HOLDS]
    assert len({fact.source for fact, _status in picked}) == 3


def test_the_judge_is_not_told_what_the_check_said():
    fact = _fact("2", "Close the pool.", "src/a.py")
    texts = {"src/a.py": "x = 1"}
    asked = {
        still_true.judge_prompt([still_true.Note(fact, status, ("src/a.py",))], texts)
        for status in (CHANGED, HOLDS, GONE)
    }
    assert len(asked) == 1
    assert "x = 1" in asked.pop()


@pytest.mark.parametrize(
    ("words", "said", "verdict"),
    [
        ("return close_pool(connection,  wait=True)", "holds", "holds"),
        ("return close_pool(connection, wait=True)", "no_longer", "no_longer"),
        ("return open_pool(connection)", "holds", "cannot_tell"),
        ("return", "holds", "cannot_tell"),
        ("return close_pool(connection, wait=True)", "perhaps", "cannot_tell"),
    ],
)
def test_a_verdict_stands_only_on_words_of_the_files(words, said, verdict):
    note = still_true.Note(_fact("2", "Close the pool."), CHANGED, ("src/a.py",))
    answer = json.dumps([{"note": 1, "verdict": said, "words": words}])
    (row,) = still_true.read_verdicts(f"So: {answer}", [note], {"src/a.py": _LINE})
    assert row["verdict"] == verdict


def test_a_note_without_an_answer_is_not_told():
    note = still_true.Note(_fact("2", "Close the pool."), CHANGED, ())
    (row,) = still_true.read_verdicts("[]", [note], {})
    assert row["verdict"] == "cannot_tell"
    assert still_true.table([{**row, "kind": PITFALL}], "kind") == {
        PITFALL: {"cannot_tell": 1, "holds_when_told": (0.0, 0.0, 100.0)}
    }


# --- is a note the cause of a later repair --------------------------------------

_EVENT = HistoryEvent(
    COMMIT, "9", "2026-01-09T10:00:00Z", "fix: leak", "The pool was never closed."
)


def _answer(digit: int, note_words: str, repair_words: str) -> str:
    two = {"note": 1, "note_words": note_words, "repair_words": repair_words}
    return json.dumps([{"case": 1, "digits": {"1": digit}, "twos": [two]}])


@pytest.mark.parametrize(
    ("answer", "verdict"),
    [
        (_answer(2, "close the pool", "never closed"), CAUSE),
        (_answer(2, "close the pool", "was closed twice"), SAME_AREA),
        (_answer(2, "", ""), SAME_AREA),
        (_answer(0, "", ""), UNRELATED),
    ],
)
def test_a_cause_is_kept_only_with_words_of_both_texts(answer, verdict):
    case = Asked(_EVENT, (Note("k", "Always close the pool."),))
    assert judge_causes.read_digits(answer, [case]) == {("commit:9", "k"): verdict}


def test_a_verdict_is_asked_for_once(tmp_path, monkeypatch):
    asked = []

    def ask(prompt: str, model: str) -> dict:
        asked.append(prompt)
        return {"result": _answer(0, "", ""), "total_cost_usd": 0.5}

    monkeypatch.setattr(judge_causes, "ask_claude", ask)
    wanted = {_EVENT: [Note("k", "Close it."), Note("k", "Close it.")]}
    kept = tmp_path / "verdicts.jsonl"
    first = judge_causes.judge(wanted, kept, "m", 1)
    assert first == ({("commit:9", "k"): UNRELATED}, 0.5)
    assert judge_causes.judge(wanted, kept, "m", 1) == (first[0], 0)
    assert len(asked) == 1


def test_a_missing_verdict_is_an_error(tmp_path, monkeypatch):
    empty = {"result": '[{"case": 1, "digits": {}}]', "total_cost_usd": 0.1}
    monkeypatch.setattr(judge_causes, "ask_claude", lambda *_: empty)
    with pytest.raises(ValueError, match="1 notes without a verdict"):
        judge_causes.judge({_EVENT: [Note("k", "x")]}, tmp_path / "v", "m", 1)


# --- the rules ------------------------------------------------------------------

_CLOSE = _fact("1", "The pool leaks when the server is closed", "src/a.py")
_RETRY = _fact("2", "The upload stops when the server is closed", "src/a.py")
_CHOICE = _fact("3", "Keep one pool per thread", "src/a.py", kind=DECISION)
_ELSE = _fact("4", "The page is blank when the pool leaks", "src/b.py")
_FACTS = (_CLOSE, _RETRY, _CHOICE, _ELSE)


def _case(status: str = HOLDS, **more) -> Case:
    earlier = (replace(_EVENT, ref="8", paths=("src/a.py",)),)
    repair = Repair(_EVENT, "x", ("src/a.py",), _FACTS, earlier)
    return Case(repair, "pool leaks", lambda _fact: CheckResult(status, ""), **more)


def _shown(rule: Rule, case: Case, *files: str) -> list[str]:
    return [note.key for note, _text in shown(rule, case, files or ("src/a.py",))]


@pytest.mark.parametrize(
    ("order", "facts"),
    [
        (ledger_words, [_CLOSE]),
        (shared_rarity, [_CLOSE]),
        (newest, [_CHOICE, _RETRY, _CLOSE]),
        (pitfalls_first, [_RETRY, _CLOSE, _CHOICE]),
    ],
)
def test_the_orders_for_an_opened_file(order, facts):
    assert order(_case(), "src/a.py", 0.0) == facts


def test_the_statement_is_answered_from_every_file():
    for order in (ledger_words, shared_rarity):
        assert set(order(_case(), ANY, 0.0)) == {_CLOSE, _ELSE}
        assert order(_case(), ANY, 9.0) == []


def test_the_first_rule_weighs_a_word_among_the_facts_of_the_file():
    """Alone in its file a fact holds only common words: it is never near."""
    elsewhere = [_fact(f"{n}", f"Another trouble {n}", "src/b.py") for n in range(5, 9)]
    repair = replace(_case().repair, facts=(_CLOSE, *elsewhere))
    case = replace(_case(), repair=repair, task="pool leaks tonight")
    assert ledger_words(case, "src/a.py", 0.3) == [_CLOSE]
    assert file_words(case, "src/a.py", 0.3) == []
    assert file_words(case, "src/a.py", 0.0) == [_CLOSE]


def test_a_rule_bounds_what_is_shown_and_never_twice():
    one, two = Rule("", newest), Rule("", newest, facts=2, repairs=1)
    assert len(_shown(one, _case())) == 1
    assert len(_shown(two, _case())) == 3
    assert len(_shown(one, _case(), "src/a.py", "src/a.py", "src/a.py")) == 3
    assert len(_shown(one, _case(), *["src/a.py"] * 5)) == 3
    assert _shown(replace(two, facts=0), _case()) == ["commit:8"]


def test_a_changed_fact_is_shown_or_withheld_by_the_rule():
    assert _shown(Rule("", newest), _case(CHANGED))
    assert not _shown(Rule("", newest, changed=False), _case(CHANGED))
    assert not _shown(Rule("", newest), _case(GONE))


def test_the_score_counts_repairs_notes_and_other_files():
    rule = Rule("r", newest, facts=3)
    case = _case(others=("src/b.py", "src/c.py"))
    keys = _shown(rule, case)
    digits = dict(zip(keys, (CAUSE, CAUSE, UNRELATED), strict=True))
    verdicts = {("commit:9", key): digit for key, digit in digits.items()}
    row = score(rule, [case], verdicts, opened=True)
    assert (row["repairs"], row["cause_shown"], row["notes"]) == (1, 1, 3)
    assert (row["notes_unrelated"], row["notes_on_cause_pct"][0]) == (1, 66.7)
    assert (row["other_files"], row["notes_on_other_files"]) == (2, 1)


def test_the_control_is_about_other_files():
    (control,) = run_shown.control_of(_case())
    assert control.key == f"commit:4 {_ELSE.claim}"


def test_the_tickets_come_back_with_their_repair():
    row = {"event": 1, "title": "It leaks", "body": "It grows."}
    assert write_tickets.read_tickets(f"Here: {json.dumps([row])}", [_EVENT]) == [
        {"source": "commit:9", "title": "It leaks", "body": "It grows."}
    ]
    assert "never closed" in write_tickets.ticket_prompt([_EVENT])
    with pytest.raises(ValueError, match="no JSON array"):
        write_tickets.read_tickets("no", [_EVENT])
