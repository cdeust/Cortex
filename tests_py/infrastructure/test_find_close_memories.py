"""``find_close_memories`` of each store: which memories a write may be merged into.

source: ADR-1162
"""

from __future__ import annotations

import numpy as np
import pytest

from mcp_server.infrastructure import (
    memory_exact_sql,
    pg_store_exact,
    sqlite_store_exact,
    sqlite_store_recall_signals,
)
from mcp_server.infrastructure.memory_config import get_memory_settings
from mcp_server.infrastructure.memory_store import get_shared_store
from mcp_server.infrastructure.sqlite_store import SqliteMemoryStore

_WRITE = {"content": "the write", "directory_context": "/p", "domain": "p"}


@pytest.fixture(
    params=[sqlite_store_exact, "scalar", pg_store_exact],
    ids=["sqlite", "sqlite-scalar", "pg"],
)
def store(request, tmp_path, monkeypatch):
    if request.param is not pg_store_exact:
        if request.param == "scalar":
            monkeypatch.setattr(sqlite_store_recall_signals, "VEC0_FILTERS_IDS", False)
        opened = SqliteMemoryStore(db_path=str(tmp_path / "memory.db"))
        yield opened
        opened.close()
        return
    settings = get_memory_settings()
    shared = get_shared_store(settings.DB_PATH, settings.EMBEDDING_DIM)
    if not isinstance(shared, pg_store_exact.PgExactMixin):
        pytest.skip("PostgreSQL backend required")
    yield shared


def _vector(angle: float) -> bytes:
    """A unit vector at ``angle`` radians from the one of the write."""
    vector = np.zeros(get_memory_settings().EMBEDDING_DIM, dtype=np.float32)
    vector[0], vector[1] = np.cos(angle), np.sin(angle)
    return vector.tobytes()


def _put(store, angle: float, **fields) -> int:
    row = {**_WRITE, "content": f"at {angle}", "embedding": _vector(angle), **fields}
    return store.insert_memory(row)


def _close(store, top_k=3, **fields):
    return store.find_close_memories({**_WRITE, **fields}, _vector(0.0), top_k)


def _ids(rows) -> list[int]:
    return [row["id"] for row in rows]


def test_the_nearest_come_first_with_their_vector(store):
    far, near, middle = _put(store, 0.9), _put(store, 0.1), _put(store, 0.5)
    _put(store, 1.2)
    rows = _close(store)
    assert _ids(rows) == [near, middle, far]
    assert np.allclose(
        np.frombuffer(rows[0]["embedding"], np.float32),
        np.frombuffer(_vector(0.1), np.float32),
        atol=1e-4,
    )
    assert rows[0]["content"] == "at 0.1"
    assert _ids(_close(store, top_k=1)) == [near]


@pytest.mark.parametrize(
    "other",
    [
        {"directory_context": "/other"},
        {"domain": "other"},
        {"agent_context": "reviewer"},
        {"source": "hook"},
        {"write_class": "mechanical"},
        {"capture_origin": "tool"},
        {"is_global": True},
        {"is_team_decision": True},
    ],
    ids=lambda fields: next(iter(fields)),
)
def test_a_memory_of_another_place_or_origin_is_not_a_candidate(store, other):
    for angle in (0.0, 0.01, 0.02, 0.03):
        _put(store, angle, **other)
    own = _put(store, 0.4)
    assert _ids(_close(store)) == [own]
    assert own not in _ids(_close(store, **other))
    assert len(_close(store, **other)) == 3


def test_only_a_live_memory_is_a_candidate(store):
    head = _put(store, 0.4)
    stale, old = _put(store, 0.0), _put(store, 0.01)
    store.mark_memory_stale(stale)
    store.supersede_atomic({**_WRITE, "embedding": _vector(1.5)}, old)
    _put(store, 0.02, is_benchmark=True)
    _put(store, 0.03, tags=["memory-replica"])
    assert _ids(_close(store, top_k=1)) == [head]


@pytest.mark.parametrize(
    "fields", [{"is_benchmark": True}, {"tags": ["memory-replica"]}]
)
def test_a_benchmark_row_and_a_replica_look_for_no_candidate(store, fields):
    _put(store, 0.0)
    assert _close(store, **fields) == []


def test_a_memory_without_a_vector_is_not_a_candidate(store):
    _put(store, 0.0, embedding=None)
    assert _close(store) == []


def test_sqlite_without_its_vector_table_has_no_candidate(tmp_path):
    opened = SqliteMemoryStore(db_path=str(tmp_path / "memory.db"))
    try:
        _put(opened, 0.0)
        opened._has_vec = False
        assert _close(opened) == []
    finally:
        opened.close()


def test_the_tags_of_a_memory_are_replaced(store):
    memory, other = _put(store, 0.0, tags=["a"]), _put(store, 0.5, tags=["b"])
    store.update_memory_tags(memory, ["a", "é", "c"])
    assert store.get_memory(memory)["tags"] == ["a", "é", "c"]
    assert store.get_memory(other)["tags"] == ["b"]


@pytest.mark.parametrize("live", [True, False])
@pytest.mark.parametrize(
    ("sqlite", "text"),
    [(True, "content = %s"), (False, "md5(content) = md5(%s) AND content = %s")],
    ids=["sqlite", "pg"],
)
def test_a_close_memory_and_an_exact_duplicate_have_one_identity(sqlite, text, live):
    write = {**_WRITE, "source": "hook"}
    scope = memory_exact_sql.scope_predicate(sqlite, live=live)
    assert memory_exact_sql.predicate(sqlite, live=live) == f"{text} AND {scope}"
    assert ("is_stale" in scope) is live
    values = memory_exact_sql.scope_params(write)
    assert memory_exact_sql.params(write, sqlite)[-len(values) :] == values
    assert scope.count("%s") == len(values)


@pytest.mark.parametrize("sqlite", [True, False], ids=["sqlite", "pg"])
def test_only_live_memories_are_looked_for_unless_said_otherwise(sqlite):
    for clause in (memory_exact_sql.scope_predicate, memory_exact_sql.predicate):
        assert clause(sqlite) == clause(sqlite, live=True) != clause(sqlite, live=False)
