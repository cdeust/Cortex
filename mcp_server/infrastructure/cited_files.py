"""The files a memory cites: what is on disk, and what was there at write time.

One table and one code path for both stores. The table keeps a path, the
project root it was looked up under and a SHA-256, never the file's text.

source: ADR-1153"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from mcp_server.shared.cited_file_types import CitedFile, Seen

if TYPE_CHECKING:
    from mcp_server.infrastructure.db_types import StoreConnection
    from mcp_server.infrastructure.memory_store import MemoryStore

# Valid on both stores; the foreign key erases the rows with their memory.
CITED_FILES_DDL = """
CREATE TABLE IF NOT EXISTS memory_cited_files (
    memory_id   INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    path        TEXT NOT NULL,
    root        TEXT NOT NULL,
    present     BOOLEAN NOT NULL,
    digest      TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (memory_id, path)
)
"""

# source: ADR-1153 — 2.6 ms to read and hash 4 MiB, measured
_MAX_HASHED_BYTES = 4 * 1024 * 1024


def find_cited_file(path: str, base: Path) -> Path | None:
    """The file a citation names: as is, under ``base``, or under ``base``
    without its first segments (a path written in another sandbox).

    The segments that remain start at the first one that ``base`` holds: once
    docs/adr/README.md is gone, README.md is another file."""
    cited = Path(path)
    if cited.is_absolute():
        if cited.exists():
            return cited
        cited = cited.relative_to(base if cited.is_relative_to(base) else cited.anchor)
    parts = cited.parts
    for start, first in enumerate(parts):
        if (base / first).exists():
            candidate = base / Path(*parts[start:])
            return candidate if candidate.exists() else None
    return None


def _digest(found: Path, base: Path) -> str:
    """SHA-256 of a file of the project; empty for anything else."""
    try:
        real = found.resolve()
        if not real.is_relative_to(base.resolve()) or not real.is_file():
            return ""
        if real.stat().st_size > _MAX_HASHED_BYTES:
            return ""
        return hashlib.sha256(real.read_bytes()).hexdigest()
    except OSError:
        return ""


def look_at(path: str, root: str) -> Seen | None:
    """What a cited path is today; None when this machine cannot tell: its root
    is not here, or the path cannot be read. An empty root is the current folder."""
    base = Path(root).expanduser()
    try:
        found = find_cited_file(path, base)
        if found is not None:
            return Seen(True, _digest(found, base))
        return Seen(False) if base.is_dir() else None
    except OSError:
        return None


def record_cited_files(
    store: MemoryStore, memory_id: int, seen: Mapping[str, CitedFile]
) -> None:
    """Keep what was seen when ``memory_id`` was written."""
    if not seen:
        return
    with store.acquire_interactive() as conn:
        for path, cited in seen.items():
            conn.execute(
                "INSERT INTO memory_cited_files (memory_id, path, root, present, "
                "digest) VALUES (%s, %s, %s, %s, %s)",
                (
                    memory_id,
                    path,
                    cited.root,
                    cited.seen.present,
                    cited.seen.digest,
                ),
            )
        conn.commit()


def cited_files_on(
    conn: StoreConnection, memory_ids: Iterable[int]
) -> dict[int, dict[str, CitedFile]]:
    """Recorded citations by memory id; a memory without any is left out."""
    ids = list(memory_ids)
    if not ids:
        return {}
    rows = conn.execute(
        "SELECT memory_id, path, root, present, digest "
        "FROM memory_cited_files WHERE memory_id = ANY(%s)",
        (ids,),
    ).fetchall()
    out: dict[int, dict[str, CitedFile]] = {}
    for row in rows:
        out.setdefault(int(row["memory_id"]), {})[row["path"]] = CitedFile(
            row["root"], Seen(bool(row["present"]), row["digest"])
        )
    return out


def cited_files_of(
    store: MemoryStore, memory_ids: Iterable[int]
) -> dict[int, dict[str, CitedFile]]:
    """``cited_files_on`` the store's own connection."""
    with store.acquire_interactive() as conn:
        return cited_files_on(conn, memory_ids)
