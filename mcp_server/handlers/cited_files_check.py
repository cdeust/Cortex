"""Check the files a memory cites: kept at write time, compared before use.

Three callers, one rule (``core/cited_files.py``): ``remember`` keeps what each
cited file was, ``recall`` tells which of them changed or went since, and
``validate_memory`` grades on the same statuses.

source: ADR-1153"""

from __future__ import annotations

import os
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

from mcp_server.core.cited_files import Look, changed_since, file_statuses
from mcp_server.core.staleness import extract_file_references
from mcp_server.infrastructure.cited_files import (
    cited_files_of,
    look_at,
    record_cited_files,
)
from mcp_server.infrastructure.memory_store import MemoryStore
from mcp_server.shared.cited_file_types import CitedFile


def observe_cited_files(content: str, directory: str) -> dict[str, CitedFile]:
    """What each file ``content`` cites is now, under ``directory``.

    A path this machine cannot tell about is left out: nothing is recorded
    that was not seen."""
    root = os.path.abspath(os.path.expanduser(directory or os.getcwd()))
    seen = {path: look_at(path, root) for path in extract_file_references(content)}
    return {path: CitedFile(root, s) for path, s in seen.items() if s is not None}


def keep_cited_files(
    store: MemoryStore, memory_id: int, content: str, directory: str
) -> None:
    """Record the state of the files that ``content`` adds to the memory.

    A file it already cited keeps the state of its first write: what the older
    text says was written about that one."""
    seen = observe_cited_files(content, directory)
    if seen:
        known = cited_files_of(store, [memory_id]).get(memory_id, {})
        new = {path: cited for path, cited in seen.items() if path not in known}
        record_cited_files(store, memory_id, new)


def statuses_today(
    memory: Mapping[str, Any],
    recorded: Mapping[str, CitedFile],
    *,
    base_dir: str,
    look: Look = look_at,
) -> dict[str, str]:
    """Status of every file the memory cites.

    The root is ``base_dir`` when the caller gives one, else the root of the
    write, else the memory's own directory: never the folder the check
    happens to run from, unless the memory has no directory at all."""
    content = memory["content"]
    return file_statuses(
        content,
        extract_file_references(content),
        recorded,
        look,
        base_dir=base_dir,
        default_root=memory.get("directory_context") or os.getcwd(),
    )


def all_statuses_today(
    memories: list[dict[str, Any]], store: MemoryStore, *, base_dir: str
) -> dict[int, dict[str, str]]:
    """``statuses_today`` of each memory, by id; each file is read once."""
    recorded = cited_files_of(store, [memory["id"] for memory in memories])
    look = lru_cache(maxsize=None)(look_at)
    return {
        memory["id"]: statuses_today(
            memory, recorded.get(memory["id"], {}), base_dir=base_dir, look=look
        )
        for memory in memories
    }


def tell_changed_files(memories: list[dict[str, Any]], store: MemoryStore) -> None:
    """Add ``cited_files`` to each memory whose files changed or went.

    Adds one key, only when there is something to tell; never reorders, drops
    or writes. The store is asked only about the memories that cite a file."""
    by_id = {
        memory["memory_id"] if "memory_id" in memory else memory["id"]: memory
        for memory in memories
        if extract_file_references(memory["content"])
    }
    if not by_id:
        return
    for memory_id, recorded in cited_files_of(store, by_id).items():
        memory = by_id[memory_id]
        found = changed_since(memory["content"], recorded, look_at)
        if found:
            memory["cited_files"] = found
