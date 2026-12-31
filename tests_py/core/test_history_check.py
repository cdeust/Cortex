"""Each way a fact stops being true has its status, and only true ones are used."""

from __future__ import annotations

from dataclasses import replace

import pytest

from mcp_server.core.history_check import (
    BROKEN,
    CHANGED,
    GONE,
    HOLDS,
    SOURCE_ONLY,
    SUPERSEDED,
    USABLE,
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


def _status(fact: HistoryFact = _FACT, **observed) -> str:
    return check_fact(fact, replace(_SEEN, **observed)).status


@pytest.mark.parametrize(
    ("observed", "status"),
    [
        ({}, HOLDS),
        ({"event": None}, BROKEN),
        ({"event": replace(_EVENT, body="It works.")}, BROKEN),
        ({"event": replace(_EVENT, body="It failed.")}, BROKEN),  # the reason is gone
        ({"event": replace(_EVENT, ref="abd")}, BROKEN),
        ({"replaced_by": "commit:def"}, SUPERSEDED),
        ({"existing_paths": frozenset()}, GONE),
        ({"file_lines": {"a.py": frozenset({"retry(4)"})}}, CHANGED),
    ],
)
def test_what_changed_names_the_status(observed, status):
    assert _status(**observed) == status


def test_only_what_still_holds_may_be_shown():
    assert USABLE == {HOLDS, SOURCE_ONLY}


def test_no_line_to_look_at_is_said():
    assert _status(replace(_FACT, anchors=())) == SOURCE_ONLY
    assert _status(replace(_FACT, anchors=(), paths=()), file_lines={}) == SOURCE_ONLY


def test_one_standing_line_or_file_of_several_is_enough():
    two = replace(
        _FACT,
        paths=("gone.py", "a.py"),
        anchors=(Anchor("gone.py", "x = old(1)"), Anchor("a.py", "retry(3)")),
    )
    assert _status(two) == HOLDS


def test_a_document_must_still_say_it():
    was = HistoryEvent(DOCUMENT, "adr.md@b1", "", "Keep it", "We keep it.", ("adr.md",))
    fact = HistoryFact(
        DECISION, "keep", "We keep it.", was.source, "", paths=("adr.md",)
    )
    seen = Observation(was, was, frozenset({"adr.md"}))
    assert check_fact(fact, seen).status == HOLDS
    now = replace(seen, today=replace(was, body="We drop it."))
    assert check_fact(fact, now).status == CHANGED
