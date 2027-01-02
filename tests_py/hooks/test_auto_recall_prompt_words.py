"""What the prompt hook asks of a store, and the row it makes of the answer.

No database: the word search is a stand-in that records what it is asked. The two
searches it stands for are tested on their own store (test_pg_prompt_search.py,
test_sqlite_prompt_search.py).

source: ADR-1149 ; ADR-1155
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mcp_server.hooks import auto_recall

_PROMPT = "why does the freight router drop a delivery?"
_WORDS = ["freight", "router", "drop", "delivery"]
_COUNTS = {"freight": 1, "router": 1, "drop": 0, "delivery": 2}
# source: auto_recall._MIN_HEAT and _CANDIDATES (ADR-1149), written here as the contract
_MIN_HEAT, _CANDIDATES = 0.15, 50
_TEXT = "the freight router retries a delivery"
_WRITTEN = datetime(2026, 1, 2, tzinfo=UTC)
# One row as a store returns it, each column with a value of its own.
_ROW = {
    "id": 7,
    "content": _TEXT,
    "heat": 0.9,
    "domain": "freight",
    "agent_context": "reviewer",
    "is_protected": True,
    "created_at": _WRITTEN,
    "source_attribution": "pr:12",
    "is_stale": False,
}
_ENTRY = {
    "id": 7,
    "content": _TEXT,
    "heat": 0.9,
    "domain": "freight",
    "agent": "reviewer",
    "protected": True,
    "created_at": _WRITTEN,
    "source_attribution": "pr:12",
    "is_stale": False,
}


def test_a_row_of_a_store_becomes_an_entry_of_the_injection():
    assert auto_recall._result_entry(_ROW) == _ENTRY
    other = {**_ROW, "is_protected": None, "is_stale": 1}
    assert auto_recall._result_entry(other) == {
        **_ENTRY,
        "protected": False,
        "is_stale": True,
    }


class _Search:
    """The two questions that the hook asks of a store."""

    def __init__(self, rows=(_ROW,), counts=None):
        self.asked, self.rows = [], list(rows)
        self.counts = _COUNTS if counts is None else counts

    def count_words(self, *args):
        self.asked.append(("count", *args))
        return self.counts, 3

    def memories_holding(self, *args):
        self.asked.append(("holding", *args))
        return self.rows


def _shown(search, prompt=_PROMPT, conn=None):
    return auto_recall._close_memories(search, conn, prompt, "/repo/orchid")


def test_a_store_is_asked_in_the_project_for_the_words_it_holds():
    search, conn = _Search(), object()
    assert _shown(search, conn=conn) == [_ENTRY]
    project = auto_recall.project_ancestors("/repo/orchid")
    assert search.asked == [
        ("count", conn, _WORDS, project),
        (
            "holding",
            conn,
            ["freight", "router", "delivery"],
            project,
            _MIN_HEAT,
            _CANDIDATES,
        ),
    ]


def test_decisions_come_first_then_the_closest_and_three_at_most():
    far, near = "a freight router, and some words more", _TEXT
    texts = {1: far, 2: near, 3: near, 4: far, 5: near}
    rows = [
        {**_ROW, "id": i, "content": text, "is_protected": i == 4}
        for i, text in texts.items()
    ]
    counts = {"freight": 1, "router": 1, "delivery": 2}
    assert [m["id"] for m in _shown(_Search(rows, counts))] == [4, 2, 3]


@pytest.mark.parametrize(
    "prompt, counts, questions",
    [("is it the same as this?", _COUNTS, 0), (_PROMPT, {"freight": 0}, 1)],
)
def test_no_word_to_search_is_silence(prompt, counts, questions):
    search = _Search(counts=counts)
    assert _shown(search, prompt) == []
    assert len(search.asked) == questions


def test_a_failure_of_postgresql_is_logged_and_shows_nothing(monkeypatch, capsys):
    def failing(*_args):
        raise RuntimeError("no such column")

    monkeypatch.setattr(auto_recall.pg_prompt_search, "count_words", failing)
    assert auto_recall._recall_memories(object(), _PROMPT, "/repo/orchid") == []
    assert "FTS query failed: no such column" in capsys.readouterr().err
