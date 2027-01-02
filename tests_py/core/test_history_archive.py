"""The archive keeps every word of an event, and tells one matter once (ADR-1160)."""

from __future__ import annotations

import pytest

from mcp_server.core.history_archive import (
    PASSAGE_WORDS,
    REF_DIGITS,
    Bounds,
    from_records,
    in_time,
    in_turn,
    passages,
    said_title,
    to_record,
    told_once,
)
from mcp_server.core.history_model import HistoryEvent, squash

_SHA = "5d5fa182e15b8e50dacebce5fa523cac111a3c22"


def _event(
    title: str, body: str = "", date: str = "2026-01-05", **more
) -> HistoryEvent:
    return HistoryEvent(
        more.get("kind", "commit"),
        more.get("ref", _SHA),
        date,
        title,
        body,
        more.get("paths", ()),
    )


def _words(count: int, name: str = "w") -> str:
    return " ".join(f"{name}{n}" for n in range(count))


@pytest.mark.parametrize(
    "body",
    [
        "one line",
        "first\n\nsecond\n\n\n  third  ",
        _words(5 * PASSAGE_WORDS),
        f"{_words(PASSAGE_WORDS, 'a')}\n\n{_words(3, 'b')}",
        f"short\n\n{_words(2 * PASSAGE_WORDS + 1)}\n\nlast",
    ],
)
def test_no_word_of_a_body_is_left_out(body):
    assert " ".join(passages(_event("t", body))) == squash(body)


def test_paragraphs_share_a_passage_until_it_is_full():
    full = f"{_words(PASSAGE_WORDS - 2, 'a')}\n\nb c\n\nd"
    first, second = passages(_event("t", full))
    assert (first.split()[-1], second) == ("c", "d")


def test_a_paragraph_is_cut_only_past_two_passages():
    assert len(passages(_event("t", _words(2 * PASSAGE_WORDS)))) == 1
    assert len(passages(_event("t", _words(2 * PASSAGE_WORDS + 1)))) == 2


def test_an_event_without_a_body_still_has_a_passage():
    assert passages(_event("only a title")) == [""]


@pytest.mark.parametrize(
    ("title", "body", "said"),
    [
        ("Merge pull request #7 from a/b", "\nStop epubs\n", "Stop epubs"),
        ("Merge branch 'main' into x", "", "Merge branch 'main' into x"),
        ("Merge remote-tracking branch 'o/m'", "why", "why"),
        ("Merge the two readers", "why", "Merge the two readers"),
    ],
)  # fmt: skip
def test_the_title_of_a_merge_is_the_one_a_person_wrote(title, body, said):
    assert said_title(_event(title, body)) == said


def test_what_says_nothing_more_is_told_under_the_first():
    events = [
        _event("fix: stop the epub build (#7)", "Nobody reads it."),
        _event("Merge pull request #7 from a/b", "Stop the epub build"),
        _event("stop the epub build", "Nobody reads it. It takes a minute."),
        _event("another matter"),
    ]
    assert told_once([0, 1, 2, 3], events) == [(0, [1, 2]), (3, [])]
    assert told_once([3, 2, 0], events) == [(3, []), (2, [0])]


def test_one_title_with_two_texts_is_two_matters():
    events = [_event("bump x", "from 1 to 2"), _event("bump x", "from 2 to 3")]
    assert told_once([0, 1], events) == [(0, []), (1, [])]


def test_bounds_hold_the_first_day_and_leave_the_last():
    event = _event("t", date="2026-03-01T00:00:00Z", paths=("src/client.py",))
    assert Bounds().admits(event)
    assert Bounds(since="2026-03-01").admits(event)
    assert not Bounds(since="2026-03-02").admits(event)
    assert not Bounds(until="2026-03-01").admits(event)
    assert Bounds(until="2026-03-02", path="client").admits(event)
    assert not Bounds(path="server").admits(event)


def test_events_are_listed_oldest_first():
    events = [_event("new", date="2026-02-01"), _event("old", date="2026-01-01")]
    assert in_time(events, Bounds()) == [1, 0]
    assert in_time(events, Bounds(since="2026-01-15")) == [0]


def test_a_commit_finds_its_whole_name_again():
    event = _event("t", "b", paths=("a.py",))
    record = to_record(event)
    assert record["ref"] == _SHA[:REF_DIGITS]
    assert from_records([record], [_SHA]) == [event]
    (gone,) = from_records([record], [])
    assert gone.ref == _SHA[:REF_DIGITS]


def test_a_document_keeps_its_path_and_a_ticket_its_number():
    document = _event("t", kind="doc", ref=f"docs/a@b.md@{_SHA}")
    assert to_record(document)["ref"] == f"docs/a@b.md@{_SHA[:REF_DIGITS]}"
    assert to_record(_event("t", kind="issue", ref="1234567"))["ref"] == "1234567"


def test_two_orders_are_taken_in_turn_each_once():
    assert in_turn([1, 2, 3, 4], [3, 5]) == [1, 3, 2, 5, 4]
    assert in_turn([], [3, 5]) == [3, 5]
    assert in_turn([0, 1], []) == [0, 1]


def test_the_words_below_two_merges_keep_them_apart():
    """The title stands in both bodies: what tells them apart is what follows it."""
    first = _event("Merge pull request #1 from a/b", "Bump x\n\nfrom 1 to 2")
    second = _event("Merge pull request #2 from a/b", "Bump x\n\nfrom 2 to 3")
    assert told_once([0, 1], [first, second]) == [(0, []), (1, [])]


def test_a_merge_that_says_its_title_twice_is_read_from_the_first():
    merge = _event("Merge pull request #1 from a/b", "Bump x\n\nfrom 1, then Bump x on")
    assert told_once([0, 1], [merge, _event("Bump x", "from 1")]) == [(0, [1])]


def test_bounds_are_exact_to_the_second():
    event = _event("t", date="2026-03-01T10:00:00Z")
    assert Bounds(since="2026-03-01T10:00:00Z").admits(event)
    assert not Bounds(until="2026-03-01T10:00:00Z").admits(event)
