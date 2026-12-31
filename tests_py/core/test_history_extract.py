"""The rules quote the event, and give no reason its author did not write."""

from __future__ import annotations

from dataclasses import replace

import pytest

from mcp_server.core.history_extract import extract_facts, is_fix
from mcp_server.core.history_model import (
    COMMIT,
    DECISION,
    DOCUMENT,
    ISSUE,
    PITFALL,
    REASON,
    UNKNOWN_REASON,
    HistoryEvent,
    fact_is_grounded,
)

_FIX = "fix: retry the upload when the connection closes"


def _event(title: str, body: str = "", kind: str = COMMIT) -> HistoryEvent:
    return HistoryEvent(kind, "a" * 40, "2026-01-05", title, body, ("src/client.py",))


def _why(body: str) -> str:
    return extract_facts(_event(_FIX, body))[0].reason


@pytest.mark.parametrize(
    "body",
    [
        "The upload was lost because the server closes idle connections.",
        "Root cause: the pool hands out a closed connection to the client.",
        "Why: the pool hands out a closed connection to the client.",
        "The pool is not locked, which meant that two writers met.",
        "Since the pool is not locked, two writers can meet in it.",
        "The pool must be locked, otherwise two writers meet in it.",
    ],
)
def test_the_reason_is_the_authors_sentence(body):
    assert _why(body) == body


@pytest.mark.parametrize(
    "body",
    [
        "",
        "The upload is now tried three times before it is given up.",
        "The retry has been missing since the client was written.",
        "Since v3.2 the client opens one connection for each upload.",
        "Since March 2026 the client opens a connection for each upload.",
        "It retries when the connection is closed, and stops otherwise.",
        "This removes the reason codes from the answer of the client.",
    ],
)
def test_no_stated_cause_means_reason_unknown(body):
    assert _why(body) == UNKNOWN_REASON


def test_a_cause_far_from_the_title_is_not_taken_for_the_reason_of_the_fix():
    before = "The client now retries the upload and says so. " * 3
    late = "The test file moved because the folder had grown too large."
    assert _why(before + late) == UNKNOWN_REASON
    named = "Root cause: the pool hands out a closed connection to the client."
    assert _why(before + named) == named


def test_the_labels_of_a_ticket_are_not_its_authors_words():
    body = (
        "Labels: bug, never do not merge because of the freeze\n\n"
        "The upload stops when the link is slow for a minute."
    )
    facts = extract_facts(_event("Upload lost on a slow link", body, ISSUE))
    assert [fact.kind for fact in facts] == [PITFALL]
    assert "Labels" not in facts[0].quote and facts[0].reason == UNKNOWN_REASON


def test_the_labels_do_not_count_as_a_sentence_before_the_cause():
    cause = "It stops because the server closes idle connections."
    body = f"Labels: bug\n\nThe upload stops. The link is slow. {cause}"
    assert extract_facts(_event("Upload lost", body, ISSUE))[0].why == cause


def test_a_line_about_labels_that_the_author_wrote_is_kept():
    wrote = "Labels: the reader must never reuse one that was deleted."
    body = f"Labels: idea\n\nThe reader keeps a list.\n\n{wrote}"
    (fact,) = extract_facts(_event("Keep the labels", body, ISSUE))
    assert (fact.kind, fact.claim) == (DECISION, wrote)


_SQLITE = "SQLite stays the default store of the server."


def _record(context: str, decision: str = _SQLITE) -> HistoryEvent:
    body = (
        f"# ADR-1: Keep SQLite\n\n## Context\n\n{context}\n\n## Decision\n\n"
        f"{decision}\n\n## Consequences\n\nNone."
    )
    return HistoryEvent(
        DOCUMENT, "docs/adr/1.md@b1", "", "ADR-1: Keep SQLite", body, ("docs/adr/1.md",)
    )


def test_the_reason_of_a_record_is_the_cause_its_context_states():
    cause = "PostgreSQL was dropped because most users have one machine."
    fact = extract_facts(_record(f"We compared two stores in May. {cause}"))[0]
    assert (fact.kind, fact.why) == (DECISION, cause)
    assert fact.quote == _SQLITE


def test_a_context_with_no_cause_gives_no_reason():
    facts = extract_facts(_record("We compared two stores in the spring of 2026."))
    assert facts and all(fact.reason == UNKNOWN_REASON for fact in facts)


def test_a_record_gives_three_of_its_decisions_with_the_same_reason():
    cause = "PostgreSQL was dropped because most users have one machine."
    decided = [f"The store number {n} keeps its own lock file." for n in range(4)]
    record = _record(cause, " ".join(decided))
    facts = extract_facts(record)
    assert [fact.claim for fact in facts] == [record.title, *decided[1:3]]
    assert [fact.quote for fact in facts] == decided[:3]
    assert {(fact.kind, fact.why) for fact in facts} == {(DECISION, cause)}
    untitled = extract_facts(replace(record, title=""))
    assert untitled[0].claim == decided[0]


def test_a_document_without_a_decision_section_is_read_by_sentence():
    body = "# How to run\n\nKeep one worker: the store must never have two writers."
    guide = HistoryEvent(DOCUMENT, "docs/run.md@b1", "", "How to run", body)
    (fact,) = extract_facts(guide)
    assert fact.kind == DECISION and fact.claim in body


_CHOICE = "We keep one connection per worker, never a shared pool."
_ROOT = "Root cause: two workers met in the same connection."


@pytest.mark.parametrize(
    ("body", "why"),
    [
        (f"{_CHOICE} {_ROOT}", _ROOT),
        (f"Short. {_CHOICE} {_ROOT}", _ROOT),
        # A cause before the choice, or further on, is about something else.
        (f"{_ROOT} {_CHOICE}", ""),
        (f"{_CHOICE} A test of the client covers the change. {_ROOT}", ""),
    ],
)
def test_the_reason_of_a_choice_is_named_right_after_it(body, why):
    facts = {f.kind: f for f in extract_facts(_event("change the client", body))}
    assert (facts[DECISION].claim, facts[DECISION].why) == (_CHOICE, why)
    assert (facts[REASON].claim, facts[REASON].why) == (_ROOT, _ROOT)


@pytest.mark.parametrize(
    ("length", "kept"), [(29, False), (30, True), (400, True), (401, False)]
)
def test_a_sentence_too_short_or_too_long_is_not_a_claim(length, kept):
    sentence = f"Never {'x' * (length - 7)}."
    assert len(sentence) == length
    assert bool(extract_facts(_event("change the client", sentence))) is kept


def test_a_choice_and_a_cause_outside_a_fix():
    body = (
        "We keep one connection per worker instead of a shared pool. "
        "The import is slow because the model file is read twice."
    )
    kinds = [fact.kind for fact in extract_facts(_event("change the client", body))]
    assert kinds == [DECISION, REASON]


def test_a_routine_commit_says_nothing():
    assert extract_facts(_event("bump version to 3.2", "Changelog updated.")) == []


@pytest.mark.parametrize("title", [_FIX, "Fixes #12: lost upload", "bugfix: lost"])
def test_a_repair_is_recognised(title):
    assert is_fix(_event(title))


def test_only_the_labels_of_an_issue_say_that_it_is_a_bug():
    body = "Labels: ui, bug\n\nThe upload stops."
    assert is_fix(_event("Upload lost", body, ISSUE))
    assert not is_fix(_event("Upload lost", "Labels: ui\n\nIt stops.", ISSUE))
    assert not is_fix(_event("print the labels of a ticket", body, COMMIT))


def test_a_repair_is_told_by_its_title_and_its_first_sentence():
    first = "The upload is now tried again three times."
    event = _event("fix(client): retry the upload (#12)", f"{first} It was given up.")
    (fact,) = extract_facts(event)
    assert (fact.kind, fact.claim) == (PITFALL, "retry the upload")
    assert (fact.quote, fact.why) == (first, "")
    assert (fact.source, fact.date) == (event.source, event.date)
    assert fact.paths == event.paths
    assert extract_facts(_event(_FIX))[0].quote == _FIX


def test_a_repair_brings_two_of_its_choices_and_no_second_reason():
    choices = [f"Never open more than {n} connections at once." for n in range(3)]
    cause = "The upload was lost because the server closes idle connections."
    facts = extract_facts(_event(_FIX, " ".join([*choices, cause])))
    assert [fact.kind for fact in facts] == [PITFALL, DECISION, DECISION]
    assert [fact.claim for fact in facts[1:]] == choices[:2]
    assert [fact.kind for fact in extract_facts(_event(_FIX, cause))] == [PITFALL]


def test_a_reverted_change_is_a_decision():
    title = "Revert the shared pool of the client"
    (fact,) = extract_facts(_event(title))
    assert (fact.kind, fact.claim) == (DECISION, title)
    # A ticket reverts nothing, whatever its title.
    assert extract_facts(_event("Revert button is grey", kind=ISSUE)) == []


def test_every_fact_is_the_words_of_its_event():
    bodies = [
        "Naïve “state”\n  must not leak,\n because the café’s queue\nis shared by all.",
        "- must never retry twice, since the server counts each try\n- do not cache it",
        "We decided to drop the pool rather than lock it.\r\nRoot cause: two\twriters.",
    ]
    for title in (_FIX, "Revert the shared pool of the client", "change the client"):
        for body in bodies:
            event = _event(title, body)
            facts = extract_facts(event)
            assert facts and all(fact_is_grounded(fact, event) for fact in facts)
