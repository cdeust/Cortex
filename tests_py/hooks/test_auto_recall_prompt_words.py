"""What the prompt hook asks of each store, and the row it makes of the answer.

No database: the stores are stand-ins that record what they are asked.

source: ADR-1149
"""

from __future__ import annotations

from datetime import UTC, datetime

from mcp_server.hooks import auto_recall

_PROMPT = "why does the freight router drop a delivery?"
_WORDS = ["freight", "router", "drop", "delivery"]
_HELD = ({"freight": 1, "router": 1, "drop": 0, "delivery": 2}, 3)
_SEARCHED = ["freight", "router", "delivery"]
# source: auto_recall._MIN_HEAT and _CANDIDATES (ADR-1149), written here as the contract
_MIN_HEAT, _CANDIDATES = 0.15, 50
_TEXT = "the freight router retries a delivery"
_WRITTEN = datetime(2026, 1, 2, tzinfo=UTC)
# One row as PostgreSQL returns it, each column with a value of its own.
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


def test_a_row_of_postgresql_becomes_an_entry_of_the_injection():
    assert auto_recall._pg_result_entry(_ROW) == _ENTRY
    other = {**_ROW, "is_protected": None, "is_stale": True}
    assert auto_recall._pg_result_entry(other) == {
        **_ENTRY,
        "protected": False,
        "is_stale": True,
    }


def test_postgresql_is_asked_in_the_project_for_the_words_it_holds(monkeypatch):
    asked = []

    def count(*args):
        asked.append(("count", *args))
        return _HELD

    def holding(*args):
        asked.append(("holding", *args))
        return [_ROW]

    monkeypatch.setattr(auto_recall, "count_words", count)
    monkeypatch.setattr(auto_recall, "memories_holding", holding)
    conn, project = object(), auto_recall.project_ancestors("/repo/orchid")
    assert auto_recall._recall_memories(conn, _PROMPT, "/repo/orchid") == [_ENTRY]
    (_, *counted), (_, *held) = asked
    assert counted == [conn, _WORDS, project]
    assert held[0] is conn
    assert sorted(held[1]) == sorted(_SEARCHED)
    assert held[2:] == [project, _MIN_HEAT, _CANDIDATES]


class _SqliteStandIn:
    """The three calls that the hook makes of a SQLite store."""

    def __init__(self):
        self.asked = []

    def count_fts(self, words, directory_ancestors=None):
        self.asked.append((words, directory_ancestors))
        return _HELD

    def search_fts(self, query, limit=20, directory_ancestors=None):
        self.asked.append((query, limit, directory_ancestors))
        return [(7, 1.0)]

    def get_memory(self, memory_id):
        return dict(_ROW, id=memory_id)


def test_sqlite_is_asked_in_the_project_for_the_words_it_holds():
    store, project = _SqliteStandIn(), auto_recall.project_ancestors("/repo/orchid")
    found = auto_recall._recall_memories_sqlite(store, _PROMPT, "/repo/orchid")
    assert [m["id"] for m in found] == [7]
    counted, (query, *rest) = store.asked
    assert counted == (_WORDS, project)
    assert sorted(query.split(" OR ")) == sorted(f'"{w}"' for w in _SEARCHED)
    assert rest == [_CANDIDATES, project]
