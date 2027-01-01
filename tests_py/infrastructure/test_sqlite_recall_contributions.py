"""What each SQLite recall signal credits, asked of the functions themselves.

Each store below holds few rows, so that every credit can be written by hand: a row at
rank ``r`` gets ``weight / (k + r)``, and the rows of a tie group share the mean.

source: ADR-1109
source: ADR-1149
source: ADR-1151
"""

from __future__ import annotations

import numpy as np
import pytest

from mcp_server.infrastructure.sqlite_scope_clause import (
    eligible_ids,
    recall_conditions,
)
from mcp_server.infrastructure import sqlite_store_recall_signals as signals
from mcp_server.infrastructure.sqlite_store import SqliteMemoryStore
from mcp_server.infrastructure.sqlite_store_recall import SqliteRecallMixin
from mcp_server.infrastructure.sqlite_store_recall_groups import PendingGroup
from mcp_server.infrastructure.sqlite_store_recall_signals import HEAT, RECENCY, VEC
from mcp_server.infrastructure.sqlite_store_search import FTS, SqliteSearchMixin
from tests_py._sqlite_vec import require_sqlite_vec

# source: sqlite_schema.py memories_vec embedding float[384]
_DIM = 384
# source: test fixture -- a k and a pool that no default of the product has.
_K, _POOL = 9, 5
_ALL = (0.0, None, None)


def _vector(angle: float) -> bytes:
    v = np.zeros(_DIM, dtype=np.float32)
    v[0], v[1] = np.cos(angle), np.sin(angle)
    return v.tobytes()


@pytest.fixture
def store():
    require_sqlite_vec()
    s = SqliteMemoryStore()
    yield s
    s.close()


def _insert(store: SqliteMemoryStore, content: str, day: int = 1, **row) -> int:
    mid = store.insert_memory(
        {"source": "lesson", "heat": 0.5, "domain": "mine", "content": content, **row}
    )
    stamp = f"2026-01-{day:02d}T00:00:00+00:00"
    store._conn.execute("UPDATE memories SET created_at = ? WHERE id = ?", (stamp, mid))
    return mid


def _contributions(store, weights, fusion=(_K, _POOL), filters=_ALL):
    return SqliteRecallMixin._contributions(
        store, "ledger", _vector(0.0), weights, fusion, filters
    )


@pytest.mark.parametrize(
    "filters, prefix, conditions, values",
    [
        (_ALL, "", ["heat_base >= ?", "NOT is_stale"], [0.0]),
        (
            (0.2, "d", "/p"),
            "m.",
            [
                "m.heat_base >= ?",
                "NOT m.is_stale",
                "(m.domain = ? OR m.is_global = 1)",
                "(m.directory_context = ? OR m.is_global = 1)",
            ],
            [0.2, "d", "/p"],
        ),
    ],
)
def test_the_conditions_of_a_recall(filters, prefix, conditions, values):
    assert recall_conditions(filters, prefix) == (conditions, values)


def test_the_eligible_ids_are_read_under_every_condition():
    assert eligible_ids((0.2, "d", None)) == (
        "SELECT id FROM current_memories WHERE heat_base >= ? AND NOT is_stale "
        "AND (domain = ? OR is_global = 1)",
        (0.2, "d"),
    )


@pytest.mark.parametrize(
    "weights, expected",
    [
        ({}, [(VEC, 1.0), (FTS, 0.5), (HEAT, 0.3)]),
        (
            {"vector": 2.0, "fts": 3.0, "heat": 4.0, "recency": 5.0},
            [(VEC, 2.0), (FTS, 3.0), (HEAT, 4.0), (RECENCY, 5.0)],
        ),
    ],
)
def test_each_signal_has_its_weight_in_fusion_order(store, weights, expected):
    only = _insert(store, "ledger", embedding=_vector(0.1))
    credits, groups = _contributions(store, weights)
    assert credits == {only: [(s, pytest.approx(w / (_K + 1))) for s, w in expected]}
    assert groups == []


def test_every_signal_keeps_to_the_filters_and_the_pool(store):
    weights = dict.fromkeys(("vector", "fts", "heat", "recency"), 1.0)
    better = {"heat": 0.9, "domain": "other"}
    _insert(store, "ledger", day=9, embedding=_vector(0.0), **better)
    best = _insert(store, "ledger it", day=5, heat=0.8, embedding=_vector(0.1))
    _insert(store, "ledger it is far", day=3, heat=0.6, embedding=_vector(0.5))
    credits, _ = _contributions(store, weights, (_K, 1), (0.0, "mine", None))
    assert credits == {best: [(s, pytest.approx(1 / (_K + 1))) for s in range(4)]}


def test_a_signal_tied_past_the_pool_comes_back_as_a_group(store):
    ids = {_insert(store, "ledger", embedding=_vector(0.1)) for _ in range(3)}
    credits, groups = _contributions(store, {"recency": 1.0}, (_K, 1))
    assert set(credits) == ids
    assert {signal for found in credits.values() for signal, _ in found} == {VEC}
    assert [g.signal for g in groups] == [FTS, HEAT, RECENCY]


@pytest.mark.parametrize(
    "text, weight", [("", 1.0), ("the and of", 1.0), ("ledger", 0.0)]
)
def test_no_word_or_no_weight_is_no_credit(store, text, weight):
    _insert(store, "ledger the and of")
    asked = (text, weight, _K, _POOL, _ALL)
    assert SqliteSearchMixin._signal_fts(store, *asked) == ([], None)


def test_the_word_signal_cuts_at_the_pool_and_shares_the_credit_of_a_tie(store):
    tied = [_insert(store, "ledger harbour quay") for _ in range(3)]
    first = _insert(store, "ledger")
    _insert(store, "ledger harbour quay", domain="other")
    last = _insert(store, "ledger harbour quay stone wall gate")
    mine = (0.0, "mine", None)

    def asked(pool):
        return SqliteSearchMixin._signal_fts(store, "ledger", 2.0, _K, pool, mine)

    credits, group = asked(1)
    assert (credits, group) == ([(first, pytest.approx(2 / (_K + 1)))], None)
    for pool in (2, 3):
        credits, group = asked(pool)
        assert credits == [(first, pytest.approx(2 / (_K + 1)))]
        assert group.signal == FTS
        assert group.credit == pytest.approx(
            sum(2 / (_K + rank) for rank in (2, 3, 4)) / 3
        )
        members = store._conn.execute(
            f"SELECT m.id AS id FROM memories m WHERE {group.where}", group.params
        ).fetchall()
        assert [r["id"] for r in members] == tied
    credits, group = asked(_POOL)
    assert group is None
    assert [mid for mid, _ in credits] == [first, *tied, last]
    assert credits[-1][1] == pytest.approx(2 / (_K + 5))


def test_words_are_counted_among_the_rows_the_hook_may_show(store):
    here, there = {"directory_context": "/here"}, {"directory_context": "/there"}
    _insert(store, "ledger near the quay", **here)
    _insert(store, "ledger of the harbour", **here)
    _insert(store, "ledger of another project", **there)
    _insert(store, "ledger of the benchmark", is_benchmark=True, **here)
    stale = _insert(store, "ledger of last year", **here)
    store._conn.execute("UPDATE memories SET is_stale = 1 WHERE id = ?", (stale,))
    words = ["ledger", "near", "zinc"]
    counted = SqliteSearchMixin.count_fts(store, words, ["/here"])
    assert counted == ({"ledger": 2, "near": 1, "zinc": 0}, 2)
    assert SqliteSearchMixin.count_fts(store, ["ledger"]) == ({"ledger": 3}, 3)


def test_a_group_of_a_column_names_the_rows_by_the_alias_m(store):
    mine = (0.2, "mine", None)
    for _ in range(3):
        _insert(store, "ledger")
    _, group = store._signal_column(
        HEAT, "heat_base", "heat_base DESC, id DESC", (2.0, _K, 1), mine
    )
    assert group == PendingGroup(
        HEAT,
        "m.heat_base = ? AND m.superseded_by_id IS NULL AND m.heat_base >= ? "
        "AND NOT m.is_stale AND (m.domain = ? OR m.is_global = 1)",
        (0.5, 0.2, "mine"),
        "idx_memories_heat_tie",
        "heat_base",
        0,
        2.0,
        _K,
    )


# source: test fixture -- a cap small enough for a store of ten rows to pass it.
_SMALL_CAP = 4


@pytest.fixture
def far_first(store, monkeypatch):
    """The farthest rows have the lowest ids, so that an unsorted read shows."""
    monkeypatch.setattr(signals, "VEC0_K_MAX", _SMALL_CAP)
    store.far = [
        _insert(store, "far", embedding=_vector(a)) for a in (1.3, 1.2, 1.1, 1.0)
    ]
    store.tied = [_insert(store, "tied", embedding=_vector(0.5)) for _ in range(5)]
    _insert(store, "tied", embedding=_vector(0.5), domain="other")
    store.near = _insert(store, "near", embedding=_vector(0.1))
    return store


def _nearest(store, pool: int) -> list[int]:
    query = (_vector(0.0), pool, (0.0, "mine", None))
    return [r["rowid"] for r in store._vec_pool_with_ties(*query)]


@pytest.mark.parametrize("knn_filters_ids", [True, False])
@pytest.mark.parametrize("pool", [1, 2, 3, 5, 6, 7, 20])
def test_the_nearest_rows_whatever_the_cap_of_the_knn(
    far_first, monkeypatch, pool, knn_filters_ids
):
    """Under the cap, at it with the tie group still open, and past it."""
    if not knn_filters_ids or signals.VEC0_FILTERS_IDS:
        monkeypatch.setattr(signals, "VEC0_FILTERS_IDS", knn_filters_ids)
    near, tied, far = far_first.near, far_first.tied, far_first.far[::-1]
    with_ties = {1: [near], **dict.fromkeys((2, 3, 5, 6), [near, *tied])}
    with_ties |= {7: [near, *tied, far[0]], 20: [near, *tied, *far]}
    assert _nearest(far_first, pool) == with_ties[pool]
