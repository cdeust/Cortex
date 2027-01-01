"""Fill a loaded store up to a size, with copies of its memories put in other projects.

The copies keep the text, age and heat; their vectors are blurred, the same way on both
stores, so that they compete with the originals without being equal to them. The store
must be one that ``bench.py load`` made, ids 1 to n. In place: copy it first.
Rules: benchmarks/two_stores/PROTOCOL.md.

    python -m benchmarks.two_stores.grow --work DIR --store sqlite --size 67000
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
from benchmarks.two_stores.bench import SEED, open_store

# source: PROTOCOL.md, measure D -- the size that the hook was timed on
SIZE = 67_000
# source: a choice. Noise of half the vector's length: cosine near 0.89, 1/sqrt(1.25).
_BLUR = 0.5
# Columns that a copy does not take from its original.
_OWN = {"id", "directory_context", "domain", "embedding"}


def blurred(vector: np.ndarray, draw: np.random.Generator) -> np.ndarray:
    """A unit vector near ``vector``."""
    noise = draw.standard_normal(vector.size)
    moved = vector + _BLUR * noise / np.linalg.norm(noise)
    return (moved / np.linalg.norm(moved)).astype(np.float32)


def _copy_sqlite(conn: Any, columns: str, shift: int, last: int, copy: int) -> None:
    conn.execute(
        f"INSERT INTO memories (id, directory_context, domain, {columns}) "  # noqa: S608 -- the store's own column names
        f"SELECT id + ?, ? || directory_context, domain || ?, {columns} "
        "FROM memories WHERE id <= ?",
        (shift, f"/copy{copy}", f"-copy{copy}", last),
    )
    conn.execute(
        "INSERT INTO memories_fts (rowid, content) "
        "SELECT id + ?, content FROM memories WHERE id <= ?",
        (shift, last),
    )


def _rounds(held: int, size: int) -> Iterator[tuple[int, int, int]]:
    """Each round: its number, what it adds to an id, the last id it copies."""
    for copy in range(1, (size - 1) // held + 1):
        yield copy, held * copy, min(held, size - held * copy)


def grow_sqlite(conn: Any, size: int) -> None:
    names = [r["name"] for r in conn.execute("PRAGMA table_info(memories)").fetchall()]
    columns = ", ".join(n for n in names if n not in _OWN)
    rows = conn.execute("SELECT rowid, embedding FROM memories_vec ORDER BY rowid")
    vectors = [
        (r["rowid"], np.frombuffer(r["embedding"], dtype=np.float32))
        for r in rows.fetchall()
    ]
    held = conn.execute("SELECT MAX(id) AS n FROM memories").fetchone()["n"]
    draw = np.random.default_rng(SEED)
    for copy, shift, last in _rounds(held, size):
        _copy_sqlite(conn, columns, shift, last, copy)
        for at, vector in vectors:
            if at <= last:
                conn.execute(
                    "INSERT INTO memories_vec (rowid, embedding) VALUES (?, ?)",
                    (at + shift, blurred(vector, draw).tobytes()),
                )
    conn.commit()


def _pg_text(vector: np.ndarray | None, draw: np.random.Generator) -> str | None:
    """A blurred vector as pgvector reads it; None for a memory without one."""
    if vector is None:
        return None
    return "[" + ",".join(map(str, blurred(vector, draw))) + "]"


def grow_pg(conn: Any, size: int) -> None:
    found = conn.execute(
        "SELECT column_name AS name FROM information_schema.columns "
        "WHERE table_name = 'memories' AND is_generated = 'NEVER'"
    ).fetchall()
    columns = ", ".join(r["name"] for r in found if r["name"] not in _OWN)
    rows = conn.execute("SELECT id, embedding::text AS v FROM memories ORDER BY id")
    vectors = [
        (r["id"], np.array(json.loads(r["v"])) if r["v"] else None)
        for r in rows.fetchall()
    ]
    draw = np.random.default_rng(SEED)
    for copy, shift, last in _rounds(vectors[-1][0], size):
        for at, vector in vectors[:last]:
            conn.execute(
                "INSERT INTO memories "  # noqa: S608 -- the store's own column names
                f"(id, directory_context, domain, embedding, {columns}) "
                "SELECT id + %s, %s || directory_context, domain || %s, %s::vector, "
                f"{columns} FROM memories WHERE id = %s",
                (shift, f"/copy{copy}", f"-copy{copy}", _pg_text(vector, draw), at),
            )
    conn.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--store", choices=["pg", "sqlite"], required=True)
    parser.add_argument("--size", type=int, default=SIZE)
    args = parser.parse_args()
    store = open_store(args)
    (grow_pg if args.store == "pg" else grow_sqlite)(store._conn, args.size)
    print(store.count_memories()["total"], "memories")


if __name__ == "__main__":
    main()
