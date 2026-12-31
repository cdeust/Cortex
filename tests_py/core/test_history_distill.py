"""An agent words the claim; the evidence is the event's, or it is refused."""

from __future__ import annotations

import json

import pytest

from mcp_server.core.history_distill import (
    PROMPT,
    batches,
    build_prompt,
    read_answer,
)
from mcp_server.core.history_model import (
    COMMIT,
    ISSUE,
    UNKNOWN_REASON,
    HistoryEvent,
)

_EVENTS = [
    HistoryEvent(
        COMMIT,
        name * 40,
        "2026-01-05T10:00:00Z",
        "fix: retry the upload",
        "The café’s server closes\nidle connections because of a proxy.",
        ("src/client.py", "src/pool.py"),
    )
    for name in "ab"
]
_GOOD = {
    "event": 1,
    "kind": "pitfall",
    "when": "sending a file on a slow link",
    "claim": "Retry the upload: the server closes idle connections.",
    "quote": "The café’s server closes idle connections",
    "why": "because of a proxy",
    "files": ["src/pool.py", "/etc/passwd", "../x.py"],
}


def _read(*rows: object):
    return read_answer(f"Here:\n```json\n{json.dumps(rows)}\n```", _EVENTS, "agent-1")


def test_a_grounded_fact_is_kept_with_its_source_and_its_reader():
    (fact,) = _read(_GOOD).facts
    assert (fact.source, fact.origin) == ("commit:" + "a" * 40, "agent-1")
    assert (fact.quote, fact.why) == (_GOOD["quote"], _GOOD["why"])
    assert (fact.date, fact.when) == (_EVENTS[0].date, _GOOD["when"])


def test_the_number_of_a_fact_says_which_event_it_is_from():
    read = _read({**_GOOD, "event": 2}, _GOOD)
    assert [fact.source for fact in read.facts] == [e.source for e in _EVENTS[::-1]]


def test_only_files_of_the_event_are_kept():
    assert _read(_GOOD).facts[0].paths == ("src/pool.py",)
    for unusable in (["x"], "src/pool.py", None, 3):
        (fact,) = _read({**_GOOD, "files": unusable}).facts
        assert fact.paths == _EVENTS[0].paths


@pytest.mark.parametrize(
    "change",
    [
        {"quote": "The server closes idle connections"},
        {"quote": "The café's server closes idle connections"},  # other apostrophe
        {"quote": "The café’s server closes idle conn"},
        {"quote": "The café’s server closes … because of a proxy"},
        {"quote": ""},
        {"quote": None},
        {"quote": 3},
        {"why": "because the proxy has a timeout of a minute"},
        {"claim": ""},
        {"claim": "Retry \ud83d now"},  # half a character
        {"kind": "advice"},
        {"kind": ["pitfall"]},
        {"event": 0},
        {"event": 3},
        {"event": -1},
        {"event": "1"},
        {"event": True},
        {"event": None},
    ],
)
def test_a_fact_that_is_not_the_words_of_its_event_is_refused(change):
    read = _read({**_GOOD, **change}, _GOOD)
    assert len(read.facts) == 1 and len(read.refused) == 1


_LONG = "The café’s server closes " + "every " * 20 + "connection"


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"event": 3}, "no such event: 3"),
        ({"kind": "advice"}, "unknown kind: 'advice'"),
        # The start of the quote is enough to find it: 80 characters.
        ({"quote": _LONG}, f"not the words of {_EVENTS[0].source}: '{_LONG[:80]}'"),
    ],
)
def test_a_refusal_says_what_is_wrong(change, said):
    assert _read({**_GOOD, **change}).refused == [said]


def test_rows_that_are_not_facts_are_refused_one_by_one():
    read = _read("text", 3, None, [], {}, _GOOD)
    assert len(read.facts) == 1 and len(read.refused) == 5


def test_no_reason_in_the_event_is_no_reason_in_the_fact():
    for none in ("", None, 3):
        assert _read({**_GOOD, "why": none}).facts[0].reason == UNKNOWN_REASON


@pytest.mark.parametrize("answer", [None, "", "I found nothing.", '{"a": 1}'])
def test_an_answer_without_facts_is_an_error_not_an_empty_answer(answer):
    with pytest.raises(ValueError) as unread:
        read_answer(answer, _EVENTS, "agent-1")
    assert str(unread.value) == "the answer holds no JSON array"


def test_an_answer_that_is_not_json_is_an_error():
    with pytest.raises(ValueError):
        read_answer("[not json]", _EVENTS, "agent-1")


def test_an_empty_array_is_an_answer():
    assert read_answer("[]", _EVENTS, "agent-1").facts == []


def test_the_agent_is_shown_each_event_with_its_text_its_files_and_its_diff():
    issue = HistoryEvent(ISSUE, "12", "2026-01-06T00:00:00Z", "Upload lost")
    diffs = {_EVENTS[0].source: "src/pool.py: + retry()"}
    assert build_prompt([_EVENTS[0], issue], diffs) == (
        f"{PROMPT}\n"
        """
<event number="1" kind="commit" date="2026-01-05">
TEXT:
fix: retry the upload

The café’s server closes
idle connections because of a proxy.
FILES: src/client.py, src/pool.py
DIFF (excerpt):
src/pool.py: + retry()
</event>

<event number="2" kind="issue" date="2026-01-06">
TEXT:
Upload lost
FILES: (none)
</event>"""
    )


def test_the_prompt_numbers_the_events_and_bounds_what_it_shows():
    long = HistoryEvent(COMMIT, "c" * 40, "2026", "t", "x" * 50_000, ("a.py",) * 40)
    prompt = build_prompt([_EVENTS[0], long], {long.source: "+" * 50_000})
    assert '<event number="1"' in prompt and '<event number="2"' in prompt
    assert len(prompt) < 14_000


def test_batches_keep_every_event_in_order_and_within_the_bound():
    events = [
        HistoryEvent(COMMIT, str(n), "", "t", "x" * (n * 700)) for n in range(1, 30)
    ]
    groups = batches(events, 20_000)
    assert [event for group in groups for event in group] == events
    assert len(groups) > 1 and batches([], 100) == []


@pytest.mark.parametrize(
    ("bound", "sizes"),
    [
        (6000, [2, 2, 1]),
        (5999, [1, 1, 1, 1, 1]),  # one character short: no two fit
        (100, [1, 1, 1, 1, 1]),  # an event too long alone is read all the same
    ],
)
def test_a_batch_is_full_when_the_next_event_does_not_fit(bound, sizes):
    # Each takes 3000 characters: 1200 of text and the 1800 a diff may take.
    events = [HistoryEvent(COMMIT, str(n), "", "x" * 1200) for n in range(5)]
    assert [len(group) for group in batches(events, bound)] == sizes
