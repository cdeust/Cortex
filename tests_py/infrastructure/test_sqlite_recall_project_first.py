"""SQLite recall filters before it cuts: other projects never fill its lists.

On main, the vector and FTS5 lists of ``recall_memories`` kept the best
``max_results * 10`` rows of the whole store, and the project filter ran on what was
left. A project whose memories rank after that many rows of other projects got nothing.

source: ADR-1151
"""

from __future__ import annotations

import numpy as np
import pytest

from mcp_server.infrastructure import sqlite_store_recall_signals as signals
from mcp_server.infrastructure.sqlite_store import SqliteMemoryStore
from tests_py._sqlite_vec import require_sqlite_vec

# source: sqlite_schema.py memories_vec embedding float[384]
_DIM = 384
# source: SqliteRecallMixin.recall_memories pool = max_results * 10; one more row than
# the pool of the 1-result recall below.
_MAX_RESULTS, _OTHERS = 1, 11
_WEIGHTS = {"vector": 0.0, "fts": 0.0, "heat": 0.0, "recency": 0.0}


def _vector(angle: float) -> bytes:
    v = np.zeros(_DIM, dtype=np.float32)
    v[0], v[1] = np.cos(angle), np.sin(angle)
    return v.tobytes()


def _insert(store: SqliteMemoryStore, **row) -> int:
    return store.insert_memory(
        {"source": "lesson", "heat": 0.5, "directory_context": "/p", **row}
    )


@pytest.fixture
def store():
    """Eleven rows of ``other``, each a better match than the one of ``mine``."""
    require_sqlite_vec()
    s = SqliteMemoryStore()
    for i in range(_OTHERS):
        near = _vector(0.001 * i)
        _insert(s, content="ledger", domain="other", embedding=near)
    s.mine = _insert(
        s,
        content="ledger among many words that say something else entirely",
        domain="mine",
        embedding=_vector(1.0),
    )
    yield s
    s.close()


def _recall(store: SqliteMemoryStore, signal: str, **filters) -> list[int]:
    rows = store.recall_memories(
        query_text="ledger",
        query_embedding=_vector(0.0),
        weights={**_WEIGHTS, signal: 1.0},
        max_results=_MAX_RESULTS,
        min_heat=0.0,
        **filters,
    )
    return [r["memory_id"] for r in rows]


@pytest.mark.parametrize("signal", ["vector", "fts"])
def test_a_project_is_found_behind_a_full_list_of_others(store, signal):
    assert _recall(store, signal, domain="mine") == [store.mine]


@pytest.mark.parametrize("signal", ["vector", "fts"])
@pytest.mark.parametrize(
    "change",
    ["is_stale = 1", "heat_base = 0.01", f"superseded_by_id = {_OTHERS + 1}"],
)
def test_rows_nobody_may_see_take_no_place(store, signal, change):
    store._conn.execute(f"UPDATE memories SET {change} WHERE domain = 'other'")
    rows = store.recall_memories(
        query_text="ledger",
        query_embedding=_vector(0.0),
        weights={**_WEIGHTS, signal: 1.0},
        max_results=_MAX_RESULTS,
        min_heat=0.05,
    )
    assert [r["memory_id"] for r in rows] == [store.mine]


@pytest.mark.parametrize("signal", ["vector", "fts"])
def test_a_global_memory_competes_in_every_project(store, signal):
    store._conn.execute("UPDATE memories SET is_global = 1 WHERE id = 1")
    assert _recall(store, signal, domain="mine") == [1, store.mine]


def test_a_tie_group_past_the_list_keeps_the_project(store):
    """Twelve equal texts of ``mine`` and the eleven of ``other``: one group by bm25."""
    for _ in range(_OTHERS + 1):
        _insert(store, content="ledger", domain="mine")
    found = _recall(store, "fts", domain="mine")
    assert found and min(found) > store.mine


class _Recording:
    """A connection that keeps the text of every statement."""

    def __init__(self, conn):
        self._inner, self.said = conn, []

    def execute(self, sql, params=()):
        self.said.append(sql)
        return self._inner.execute(sql, params)


def test_an_engine_that_cannot_filter_its_knn_gives_the_same_list(store, monkeypatch):
    """SQLite before 3.38 has no sqlite3_vtab_in: every distance is then read."""
    asked = (_vector(0.0), 1.0, 60, 10, (0.0, "other", None))
    expected = store._signal_vector(*asked)
    monkeypatch.setattr(signals, "VEC0_FILTERS_IDS", False)
    monkeypatch.setattr(store, "_conn", _Recording(store._conn))
    assert store._signal_vector(*asked) == expected
    assert len(expected) == 10
    said = store._conn.said
    assert any("vec_distance_l2" in s for s in said)
    assert not any("embedding MATCH" in s for s in said)
