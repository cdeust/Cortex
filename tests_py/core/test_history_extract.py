"""The rules quote the event, and give no reason its author did not write."""

from __future__ import annotations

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


def _record(context: str) -> HistoryEvent:
    body = (
        f"# ADR-1: Keep SQLite\n\n## Context\n\n{context}\n\n## Decision\n\n"
        "SQLite stays the default store of the server.\n\n## Consequences\n\nNone."
    )
    return HistoryEvent(
        DOCUMENT, "docs/adr/1.md@b1", "", "ADR-1: Keep SQLite", body, ("docs/adr/1.md",)
    )


def test_the_reason_of_a_record_is_the_cause_its_context_states():
    cause = "PostgreSQL was dropped because most users have one machine."
    fact = extract_facts(_record(f"We compared two stores in May. {cause}"))[0]
    assert (fact.kind, fact.why) == (DECISION, cause)
    assert fact.quote == "SQLite stays the default store of the server."


def test_a_context_with_no_cause_gives_no_reason():
    facts = extract_facts(_record("We compared two stores in the spring of 2026."))
    assert facts and all(fact.reason == UNKNOWN_REASON for fact in facts)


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
