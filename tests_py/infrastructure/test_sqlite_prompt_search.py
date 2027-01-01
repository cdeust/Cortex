"""The memories of a project that hold a word of a prompt, and how rare each word is.

The same questions as test_pg_prompt_search.py, asked of SQLite.

source: ADR-1149 ; ADR-1155
"""

from __future__ import annotations

import pytest

from mcp_server.hooks.auto_recall import _CANDIDATES, _recall_memories_sqlite
from mcp_server.infrastructure.sqlite_prompt_search import (
    count_words,
    memories_holding,
)
from mcp_server.infrastructure.sqlite_store import SqliteMemoryStore

_HERE = ["/repo/orchid"]
# source: auto_recall._MIN_HEAT (ADR-0485), written here as the contract
_MIN_HEAT = 0.15


@pytest.fixture()
def store(tmp_path):
    opened = SqliteMemoryStore(db_path=str(tmp_path / "memory.db"))
    yield opened
    opened.close()


def _write(store, content, **other):
    row = {"content": content, "heat": 0.9, "directory_context": _HERE[0], **other}
    return store.insert_memory(row)


def _write_hidden(store):
    """One memory of each kind that the hook never shows."""
    _write(store, "ledger of another project", directory_context="/repo/other")
    _write(store, "ledger of the benchmark", is_benchmark=True)
    stale = _write(store, "ledger of last year")
    store._conn.execute("UPDATE memories SET is_stale = 1 WHERE id = ?", (stale,))


def _read(store, words, limit=50):
    return memories_holding(store._conn, words, _HERE, _MIN_HEAT, limit)


def test_words_are_counted_among_the_memories_the_hook_may_show(store):
    _write(store, "ledger near the quay")
    _write(store, "ledger of the harbour", directory_context="", is_global=True)
    _write_hidden(store)
    words = ["ledger", "near", "zinc"]
    counted = count_words(store._conn, words, _HERE)
    assert counted == ({"ledger": 2, "near": 1, "zinc": 0}, 2)
    assert count_words(store._conn, ["ledger"], []) == ({"ledger": 1}, 1)


def test_the_memories_read_are_those_the_hook_may_show(store):
    near = _write(store, "ledger near the quay")
    at_the_limit = _write(store, "ledger of the harbour", heat=_MIN_HEAT)
    _write(store, "ledger of the cold store", heat=0.1)
    _write(store, "tomatoes grow slowly")
    _write_hidden(store)
    assert {r["id"] for r in _read(store, ["ledger"])} == {near, at_the_limit}
    assert _read(store, ["zinc"]) == []


def test_the_best_match_comes_first_then_the_newest_and_the_limit_cuts_after(store):
    older = _write(store, "ledger near the quay")
    newer = _write(store, "ledger near the quay")
    best = _write(store, "ledger harbour quay")
    words = ["ledger", "harbour"]
    assert [r["id"] for r in _read(store, words)] == [best, newer, older]
    assert [r["id"] for r in _read(store, words, limit=2)] == [best, newer]


def test_a_row_holds_what_the_injection_is_written_from(store):
    written = {"heat": 0.8, "domain": "trade", "agent_context": "reviewer"}
    here = _write(store, "ledger", source_attribution="pr:12", **written)
    store._conn.execute("UPDATE memories SET is_protected = 1 WHERE id = ?", (here,))
    (row,) = map(dict, _read(store, ["ledger"]))
    assert row.pop("created_at")
    assert row == {
        "id": here,
        "content": "ledger",
        "source_attribution": "pr:12",
        "is_protected": 1,
        "is_stale": 0,
        **written,
    }


def _shown(store, prompt):
    return [m["content"] for m in _recall_memories_sqlite(store, prompt, _HERE[0])]


def test_the_hook_shows_a_memory_whose_identifier_holds_the_words(store):
    note = "normalizePaymentAmount rejects negative values"
    _write(store, note)
    _write(store, "tomatoes grow slowly in the shade")
    assert _shown(store, "what does the payment amount accept?") == [note]


@pytest.mark.parametrize("hidden", [{"heat": 0.01}, {"is_benchmark": True}])
def test_memories_the_hook_never_shows_take_no_place_among_the_candidates(
    store, hidden
):
    note = "the ledger of the harbour is closed on the first day of each month"
    _write(store, note)
    for _ in range(_CANDIDATES + 1):
        _write(store, "ledger harbour", **hidden)
    assert _shown(store, "and the ledger of the harbour?") == [note]
