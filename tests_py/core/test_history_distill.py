"""An agent words the claim; the evidence is the event's, or it is refused."""

from __future__ import annotations

import json

import pytest

from mcp_server.core.history_distill import batches, build_prompt, read_answer
from mcp_server.core.history_model import COMMIT, UNKNOWN_REASON, HistoryEvent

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
    assert fact.date == _EVENTS[0].date


def test_only_files_of_the_event_are_kept():
    assert _read(_GOOD).facts[0].paths == ("src/pool.py",)
    assert _read({**_GOOD, "files": ["x"]}).facts[0].paths == _EVENTS[0].paths
    assert _read({**_GOOD, "files": "src/pool.py"}).facts[0].paths == _EVENTS[0].paths


@pytest.mark.parametrize(
    "change",
    [
        {"quote": "The server closes idle connections"},
        {"quote": "The café's server closes idle connections"},  # other apostrophe
        {"quote": "The café’s server closes idle conn"},
        {"quote": "The café’s server closes … because of a proxy"},
        {"quote": ""},
        {"quote": None},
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


def test_rows_that_are_not_facts_are_refused_one_by_one():
    read = _read("text", 3, None, [], {}, _GOOD)
    assert len(read.facts) == 1 and len(read.refused) == 5


def test_no_reason_in_the_event_is_no_reason_in_the_fact():
    for none in ("", None):
        assert _read({**_GOOD, "why": none}).facts[0].reason == UNKNOWN_REASON


@pytest.mark.parametrize("answer", ["", "I found nothing.", "[not json]", '{"a": 1}'])
def test_an_answer_that_cannot_be_read_is_an_error_not_an_empty_answer(answer):
    with pytest.raises(ValueError):
        read_answer(answer, _EVENTS, "agent-1")


def test_an_empty_array_is_an_answer():
    assert read_answer("[]", _EVENTS, "agent-1").facts == []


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
