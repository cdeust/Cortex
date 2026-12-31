"""The short ticket: its length, its names, and what it leaves out."""

import json

import pytest

from benchmarks.history.tasks.short import MAX_WORDS, write_short
from benchmarks.history.tasks.statement import Brief, RefusedStatementError

_BRIEF = Brief("fix(cart): a coin", "patch", "tests", ("shop/cart.py",), (), ())
_FINE = "An empty basket shows a total of 1. It must be 0."
_GAP = {"demand": "the total is an int", "literals": ["total"]}


def _asker(*answers):
    left = [json.dumps(answer) for answer in answers]
    return lambda _prompt: left.pop(0)


def _read(reveals: bool, gaps=()):
    return {"reveals": reveals, "reveals_words": "adds one", "gaps": list(gaps)}


def test_the_ticket_comes_with_what_it_leaves_out():
    ask = _asker({"statement": _FINE}, _read(False, [_GAP]))

    assert write_short(_BRIEF, ask) == (_FINE, [_GAP])


def test_a_ticket_too_long_is_written_again():
    ask = _asker(
        {"statement": "word " * (MAX_WORDS + 1)}, {"statement": _FINE}, _read(False)
    )

    assert write_short(_BRIEF, ask) == (_FINE, [])


def test_a_ticket_that_tells_the_cause_twice_is_refused():
    once = ({"statement": _FINE}, _read(True))

    with pytest.raises(RefusedStatementError, match="adds one"):
        write_short(_BRIEF, _asker(*once, *once))
