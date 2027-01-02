"""``search_fts`` of each store: which memories it returns, and in which order.

source: ADR-0566 ; ADR-0616 ; ADR-1106
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from mcp_server.infrastructure import pg_store_search, sqlite_store_search
from mcp_server.infrastructure.memory_config import get_memory_settings
from mcp_server.infrastructure.memory_store import get_shared_store
from mcp_server.infrastructure.sqlite_store import SqliteMemoryStore

_NEW = datetime(2026, 5, 2, tzinfo=timezone.utc)
_OLD = _NEW - timedelta(days=30)


@pytest.fixture(params=[sqlite_store_search, pg_store_search], ids=["sqlite", "pg"])
def store(request, tmp_path):
    if request.param is sqlite_store_search:
        opened = SqliteMemoryStore(db_path=str(tmp_path / "memory.db"))
        yield opened
        opened.close()
        return
    settings = get_memory_settings()
    shared = get_shared_store(settings.DB_PATH, settings.EMBEDDING_DIM)
    if type(shared).__name__ != "PgMemoryStore":
        pytest.skip("PostgreSQL backend required")
    yield shared


def _write(store, content, written=_NEW):
    return store.insert_memory({"content": content, "created_at": written.isoformat()})


def test_the_closest_text_comes_first_then_the_newer_of_two_equal_ones(store):
    newer = _write(store, "the ledger of the harbour")
    older = _write(store, "the ledger of the harbour", written=_OLD)
    closest = _write(store, "ledger, ledger, ledger", written=_OLD)
    _write(store, "the tide of the harbour")
    found = store.search_fts("ledger", limit=10)
    assert [memory for memory, _ in found] == [closest, newer, older]
    scores = [score for _, score in found]
    assert scores[0] > scores[1] == scores[2] > 0
    assert [memory for memory, _ in store.search_fts("ledger", 2)] == [closest, newer]


def test_a_stale_memory_is_not_returned_and_twenty_are_by_default(store):
    stale = _write(store, "the ledger of last year")
    store.mark_memory_stale(stale)
    kept = {_write(store, f"the ledger of page {n}") for n in range(21)}
    found = [memory for memory, _ in store.search_fts("ledger")]
    assert len(found) == 20
    assert set(found) < kept
