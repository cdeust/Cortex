"""What each passage of an archive means, as vectors of the local embedding model.

Beside the archive, in ``archive-vectors.sqlite``: a vector is a blob, which the
redaction gate passes unchanged, and it is computed from text the gate has read. A
passage keeps its vector as long as its text stands, so a second reading only encodes
what is new.

source: ADR-1160"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from contextlib import closing
from pathlib import Path

import numpy as np

from mcp_server.infrastructure.db_connect import sqlite_connect
from mcp_server.shared.private_paths import create_private_file

_FILE = "archive-vectors.sqlite"
# source: ADR-1160 -- a choice: texts encoded between two writes, so that a reading
# that is stopped keeps what it has
_BATCH = 256

Encode = Callable[[list[str]], Sequence[bytes | None]]


def _digest(model: str, text: str) -> str:
    return hashlib.sha256(f"{model}\n{text}".encode()).hexdigest()


def write_vectors(
    folder: Path, model: str, texts: Sequence[str], encode: Encode
) -> int:
    """One vector per text, and no other; how many had to be encoded."""
    create_private_file(folder / _FILE)
    wanted = {_digest(model, text): text for text in texts}
    with closing(sqlite_connect(str(folder / _FILE))) as store:
        store.execute("CREATE TABLE IF NOT EXISTS vector(digest PRIMARY KEY, value)")
        held = {row[0] for row in store.execute("SELECT digest FROM vector")}
        stale = [(digest,) for digest in held - wanted.keys()]
        store.executemany("DELETE FROM vector WHERE digest = ?", stale)
        new = [digest for digest in wanted if digest not in held]
        for at in range(0, len(new), _BATCH):
            part = new[at : at + _BATCH]
            values = encode([wanted[digest] for digest in part])
            rows = zip(part, values, strict=True)
            store.executemany("INSERT INTO vector VALUES (?, ?)", rows)
            store.commit()
        store.commit()
    return len(new)


def read_vectors(folder: Path, model: str, texts: Sequence[str]) -> np.ndarray | None:
    """The vector of each text, one per row; None when one of them has none."""
    if not (folder / _FILE).is_file():
        return None
    with closing(sqlite_connect(str(folder / _FILE))) as store:
        held = dict(store.execute("SELECT digest, value FROM vector"))
    values = [held.get(_digest(model, text)) for text in texts]
    if not values or None in values:
        return None
    return np.stack([np.frombuffer(value, np.float32) for value in values])


def closest(vectors: np.ndarray, asked: bytes, count: int) -> list[int]:
    """The rows nearest to ``asked`` by cosine, nearest first; a tie keeps the order."""
    near = vectors @ np.frombuffer(asked, np.float32)
    # source: numpy.lexsort reference, "Perform an indirect stable sort"
    return [int(row) for row in np.lexsort([-near])[:count]]
