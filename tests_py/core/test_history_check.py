"""Each way a fact stops being true has its status, and only true ones are used."""

from __future__ import annotations

from dataclasses import replace

import pytest

from mcp_server.core.history_check import (
    BROKEN,
    CHANGED,
    DROPPED,
    GONE,
    HOLDS,
    SOURCE_ONLY,
    SUPERSEDED,
    USABLE,
    CheckResult,
    Observation,
    check_fact,
)
from mcp_server.core.history_model import (
    COMMIT,
    DECISION,
    DOCUMENT,
    PITFALL,
    Anchor,
    HistoryEvent,
    HistoryFact,
)

_EVENT = HistoryEvent(COMMIT, "abc", "", "fix: retry", "It failed because of a lock.")
_FACT = HistoryFact(
    PITFALL, "retry", "It failed", "commit:abc", "", "because of a lock",
    paths=("a.py",), anchors=(Anchor("a.py", "retry(3)"),),
)  # fmt: skip
_SEEN = Observation(
    _EVENT, None, frozenset({"a.py"}), {"a.py": frozenset({"retry(3)"})}
)


def _check(fact: HistoryFact = _FACT, **observed) -> tuple[str, str]:
    found = check_fact(fact, replace(_SEEN, **observed))
    return found.status, found.detail


def _status(fact: HistoryFact = _FACT, **observed) -> str:
    return _check(fact, **observed)[0]


_MAYBE = "may be outdated: the line it wrote in a.py was rewritten"
_NOT_SAID = "the quoted words are not in commit:abc"


@pytest.mark.parametrize(
    ("observed", "status", "detail"),
    [
        ({}, HOLDS, "still in a.py: retry(3)"),
        ({"event": None}, BROKEN, "commit:abc does not open"),
        ({"event": replace(_EVENT, body="It works.")}, BROKEN, _NOT_SAID),
        # The quote is there, the reason is gone.
        ({"event": replace(_EVENT, body="It failed.")}, BROKEN, _NOT_SAID),
        ({"event": replace(_EVENT, ref="abd")}, BROKEN, _NOT_SAID),
        ({"replaced_by": "commit:def"}, SUPERSEDED, "replaced by commit:def"),
        ({"existing_paths": frozenset()}, GONE, "no longer in the tree: a.py"),
        ({"file_lines": {"a.py": {"retry(4)"}}}, CHANGED, _MAYBE),
        ({"file_lines": {}}, CHANGED, _MAYBE),
    ],
)
def test_what_changed_names_the_status_and_says_where(observed, status, detail):
    assert _check(**observed) == (status, detail)


def test_every_file_that_is_gone_is_named():
    two = replace(_FACT, paths=("a.py", "b.py"))
    assert _check(two, existing_paths=frozenset({"c.py"})) == (
        GONE,
        "no longer in the tree: a.py, b.py",
    )


def test_what_holds_or_may_be_outdated_is_shown_the_rest_is_not():
    assert USABLE == {HOLDS, SOURCE_ONLY, CHANGED}


def test_no_line_to_look_at_is_said():
    said = (SOURCE_ONLY, "quote found in commit:abc")
    assert _check(replace(_FACT, anchors=())) == said
    assert _status(replace(_FACT, anchors=(), paths=()), file_lines={}) == SOURCE_ONLY


def test_one_standing_line_or_file_of_several_is_enough():
    two = replace(
        _FACT,
        paths=("gone.py", "a.py"),
        anchors=(Anchor("gone.py", "x = old(1)"), Anchor("a.py", "retry(3)")),
    )
    assert _check(two) == (HOLDS, "still in a.py: retry(3)")


def test_a_document_must_still_say_it():
    was = HistoryEvent(DOCUMENT, "adr.md@b1", "", "Keep it", "We keep it.", ("adr.md",))
    fact = HistoryFact(
        DECISION, "keep", "We keep it.", was.source, "", paths=("adr.md",)
    )
    seen = Observation(was, was, frozenset({"adr.md"}))
    assert check_fact(fact, seen) == CheckResult(HOLDS, "still in adr.md")
    now = replace(seen, today=replace(was, body="We drop it."))
    said = "no longer said in adr.md"
    assert check_fact(fact, now) == CheckResult(DROPPED, said)
