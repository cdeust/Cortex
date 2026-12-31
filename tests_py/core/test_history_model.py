"""A quote is whole words of its source, or it is refused (ADR-1148)."""

from __future__ import annotations

import random

import pytest

from mcp_server.core.history_model import (
    COMMIT,
    PITFALL,
    UNKNOWN_REASON,
    Anchor,
    HistoryEvent,
    HistoryFact,
    fact_is_grounded,
    parse_fact,
    quoted_in,
    render_fact,
)

_SOURCE = "a" * 40
_TEXT = (
    "The café's queue can't be blocking: Python 3.11 keeps\n"
    "    the lock, so a non-blocking read of naïve “state” never waits."
)


def _event(body: str = _TEXT) -> HistoryEvent:
    return HistoryEvent(COMMIT, _SOURCE, "2026-01-05", "fix: the queue", body)


def _fact(quote: str, why: str = "", origin: str = "rule", **more) -> HistoryFact:
    source = more.pop("source", f"commit:{_SOURCE}")
    return HistoryFact(
        PITFALL, "the queue waits", quote, source, "2026-01-05", why, origin=origin,
        **more,
    )  # fmt: skip


@pytest.mark.parametrize(
    "quote",
    [
        "queue can't be blocking",
        "Python 3.11 keeps the lock",  # the source wraps the line here
        "keeps\n\tthe   lock",
        "The cafe\u0301's queue",  # the same letters, composed otherwise
        "naïve “state” never waits.",
        "non-blocking read",
    ],
)
def test_the_words_of_the_source_are_a_quote(quote):
    assert quoted_in(quote, _TEXT)


@pytest.mark.parametrize(
    "quote",
    [
        "",
        " \n ",
        "the queue can be blocking",  # reworded
        "queue can",  # cut inside "can't"
        "blocking read of naïve",  # cut inside "non-blocking"
        "Python 3.1",  # cut inside "3.11"
        "keeps the loc",  # truncated
        "queue can't be blocking…",  # truncated and marked
        "queue … Python 3.11",  # two runs joined
        "Queue can't be blocking",  # another case
        'naïve "state" never',  # other quotation marks
        "cafe's queue",  # another letter
        "keeps the lock so a",  # a comma dropped
    ],
)
def test_anything_else_is_not(quote):
    assert not quoted_in(quote, _TEXT)


def test_a_word_cut_once_and_whole_elsewhere_is_a_quote():
    assert quoted_in("can", "it can't, but it can")


def test_every_run_of_words_is_a_quote_and_no_changed_one_is():
    rng = random.Random(1148)
    words = [f"{rng.choice('abcdefgh')}{n}é" for n in range(60)]
    text = "".join(w + rng.choice([" ", "\n", "  \n\t"]) for w in words)
    for _ in range(300):
        start = rng.randrange(len(words) - 5)
        run = words[start : start + rng.randint(1, 5)]
        assert quoted_in(" ".join(run), text)
        run[rng.randrange(len(run))] += "x"
        assert not quoted_in(" ".join(run), text)


@pytest.mark.parametrize("origin", ["rule", "an agent"])
def test_who_wrote_the_fact_does_not_matter(origin):
    good = _fact("Python 3.11 keeps the lock", "the lock, so a", origin)
    assert fact_is_grounded(good, _event())
    assert not fact_is_grounded(_fact("Python 3.12 keeps the lock"), _event())
    invented = _fact("Python 3.11 keeps the lock", "because of the GIL", origin)
    assert not fact_is_grounded(invented, _event())


def test_the_words_of_another_event_do_not_ground_a_fact():
    other = _fact("Python 3.11 keeps the lock", source="commit:" + "b" * 40)
    assert not fact_is_grounded(other, _event())


def test_a_reason_nobody_wrote_is_said_to_be_unknown():
    fact = _fact("Python 3.11 keeps the lock")
    assert fact.reason == UNKNOWN_REASON
    assert "Why: reason unknown" in render_fact(fact)


def test_a_fact_is_read_back_as_it_was_written():
    fact = _fact(
        "a “quote”\u2028 with\x85 odd ends",
        "why {not} \\n \\",
        when="  spread \n over lines ",
        paths=("src/a.py", "dir/new\nline.py"),
        anchors=(Anchor("src/a.py", 'x = "history-fact/1 {}"'),),
    )
    assert parse_fact(render_fact(fact)) == fact


def test_an_ordinary_memory_is_not_a_fact():
    assert parse_fact("") is None
    assert parse_fact("we decided to keep the lock") is None


@pytest.mark.parametrize(
    "wrong",
    [
        {"kind": "rumour"},
        {"claim": " \n"},
        {"quote": ""},
        {"source": "tweet:12"},
        {"source": "commit:"},
        {"claim": "half a character \ud83d"},
    ],
)
def test_a_fact_without_kind_words_or_source_cannot_exist(wrong):
    whole = {
        "kind": PITFALL, "claim": "c", "quote": "q", "source": "pr:1", "date": "",
    }  # fmt: skip
    with pytest.raises(ValueError):
        HistoryFact(**{**whole, **wrong})
