"""Which memories a hook marks before it shows them (ADR-1153)."""

from __future__ import annotations

import pytest

from mcp_server.hooks.cited_files_notice import mark_changed_files
from mcp_server.infrastructure.cited_files import look_at, record_cited_files
from mcp_server.infrastructure.sqlite_store import SqliteMemoryStore
from mcp_server.shared.cited_file_types import CitedFile


@pytest.fixture
def store(tmp_path):
    s = SqliteMemoryStore(str(tmp_path / "memory.db"))
    yield s
    s.close()


def _recorded(store, root, path: str) -> dict:
    """A memory about ``path``, written while the file held ``old``."""
    (root / path).write_text("old\n")
    content = f"The limit is set in `{path}`."
    memory = store.insert_memory({"content": content})
    seen = look_at(path, str(root))
    assert seen is not None
    record_cited_files(store, memory, {path: CitedFile(str(root), seen)})
    return {"id": memory, "content": content}


def test_only_the_memories_with_something_to_tell_are_marked(store, tmp_path):
    changed = _recorded(store, tmp_path, "changed.py")
    same = _recorded(store, tmp_path, "same.py")
    gone = _recorded(store, tmp_path, "gone.py")
    silent = store.insert_memory({"content": "The limit is set by hand."})
    (tmp_path / "changed.py").write_text("new\n")
    (tmp_path / "gone.py").unlink()
    shown = [changed, same, gone, {"id": silent, "content": "The limit is set."}]
    with store.acquire_interactive() as conn:
        mark_changed_files(conn, shown)
    assert [memory.get("cited_files") for memory in shown] == [
        {"changed": ["changed.py"]},
        None,
        {"gone": ["gone.py"]},
        None,
    ]
    assert "cited_files" not in same
