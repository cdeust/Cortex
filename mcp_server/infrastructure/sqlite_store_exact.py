"""SQLite atomic exact-replay operations (#707).

source: https://www.sqlite.org/lang_transaction.html
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Any, Iterator

from mcp_server.infrastructure import memory_exact_sql as exact
from mcp_server.infrastructure import sqlite_store_recall_signals as signals


class SqliteExactMixin:
    @contextmanager
    def _exact_transaction(self) -> Iterator[Any]:
        """Refuse nested writes without committing the caller's transaction."""
        if self._connection_registry.connection().in_transaction:
            raise RuntimeError(
                "exact replay persistence requires an idle SQLite connection"
            )
        conn = self._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise

    def find_exact_memory(self, data: dict[str, Any]) -> int | None:
        return exact.find_on(self._conn, data, True)

    def find_close_memories(
        self, data: dict[str, Any], embedding: bytes, top_k: int
    ) -> list[dict[str, Any]]:
        """The ``top_k`` rows nearest to a write among those of its own scope.

        postcondition: live rows with their vector, nearest first. The vector is in
        ``memories_vec``: a row of ``memories`` alone has none, and was never merged.
        source: ADR-1162"""
        if exact.bypass(data) or not self._has_vec:
            return []
        query = self._bytes_to_vector(embedding).tobytes()
        ids = f"SELECT id FROM memories WHERE {exact.scope_predicate(True)}"  # noqa: S608 -- fixed schema predicate; values are bound
        scope = exact.scope_params(data)
        if signals.VEC0_FILTERS_IDS:
            near = (
                "SELECT rowid, embedding, distance FROM memories_vec "  # noqa: S608 -- same
                f"WHERE embedding MATCH %s AND k = %s AND rowid IN ({ids})"
            )
            values = (query, top_k, *scope)
        else:
            near = (
                "SELECT rowid, embedding, vec_distance_l2(embedding, %s) AS distance "  # noqa: S608 -- same
                f"FROM memories_vec WHERE rowid IN ({ids}) ORDER BY distance LIMIT %s"
            )
            values = (query, *scope, top_k)
        rows = self._conn.execute(
            f"SELECT m.*, near.embedding FROM ({near}) AS near "  # noqa: S608 -- same
            "JOIN memories AS m ON m.id = near.rowid ORDER BY near.distance",
            values,
        ).fetchall()
        return [self._normalize_memory_row(row) for row in rows]

    def update_memory_tags(self, memory_id: int, tags: list[str]) -> None:
        self._conn.execute(
            "UPDATE memories SET tags = %s WHERE id = %s", (json.dumps(tags), memory_id)
        )
        self._conn.commit()

    def insert_memory_exact(self, data: dict[str, Any]) -> tuple[int, bool]:
        if exact.bypass(data):
            return self.insert_memory(data), True
        with self._exact_transaction() as conn:
            existing = exact.find_on(conn, data, True)
            if existing is not None:
                return existing, False
            return self._insert_memory_rows(data), True

    def collapse_exact_replays(self) -> dict[str, int]:
        candidates = self._conn.execute(exact.candidates_sql(True)).fetchall()
        if not candidates:
            return {"superseded_total": 0}
        count = 0
        with self._exact_transaction() as conn:
            for candidate in candidates:
                row = conn.execute(
                    "SELECT * FROM memories WHERE id = %s", (candidate["id"],)
                ).fetchone()
                if row:
                    count += exact.collapse_group(conn, dict(row), True)
        return {"superseded_total": count}
