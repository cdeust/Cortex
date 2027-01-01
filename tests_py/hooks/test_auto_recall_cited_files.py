"""The prompt hook says which cited files changed, on both stores (ADR-1153)."""

from __future__ import annotations

import pytest

from mcp_server.hooks import auto_recall
from mcp_server.infrastructure.cited_files import look_at, record_cited_files
from mcp_server.infrastructure.sqlite_store import SqliteMemoryStore
from mcp_server.shared.cited_file_types import CitedFile
from tests_py.conftest import _TEST_DB_URL, _USE_PG  # type: ignore  # noqa: E402

_FILE = "config/retention.py"
_TEXT = f"The retention of `{_FILE}` is thirty days because the auditor asked for it."


@pytest.fixture(params=["sqlite", "postgresql"])
def store(request, tmp_path, monkeypatch):
    """A store the hook reaches the way it does when it is installed."""
    monkeypatch.setattr(auto_recall, "_refresh_session_registry", lambda _event: None)
    monkeypatch.setattr(
        auto_recall, "_backend_is_sqlite", lambda: request.param == "sqlite"
    )
    if request.param == "sqlite":
        s = SqliteMemoryStore(str(tmp_path / "memory.db"))
        monkeypatch.setattr(
            "mcp_server.infrastructure.memory_store.get_shared_store", lambda: s
        )
    else:
        if not _USE_PG:
            pytest.skip("PostgreSQL test database not reachable")
        from mcp_server.infrastructure.pg_store import PgMemoryStore

        s = PgMemoryStore()
        monkeypatch.setattr(auto_recall, "_DATABASE_URL", _TEST_DB_URL)
    yield s
    for memory in s.get_all_memories_for_validation(heads_only=False):
        s.delete_memory(memory["id"])
    s.close()


def _said(root, capsys) -> str:
    event = {"prompt": "why is the retention thirty days", "cwd": str(root)}
    with pytest.raises(SystemExit) as end:
        auto_recall.process_event(event)
    assert end.value.code == 0
    return capsys.readouterr().out


def test_a_prompt_is_told_that_the_cited_file_changed(
    store, tmp_path, monkeypatch, capsys
):
    monkeypatch.delenv("CLAUDE_PROJECT_ROOT", raising=False)
    root = tmp_path / "shop"
    (root / "config").mkdir(parents=True)
    (root / _FILE).write_text("DAYS = 30\n")
    memory = store.insert_memory(
        {"content": _TEXT, "heat": 0.9, "directory_context": str(root)}
    )
    seen = look_at(_FILE, str(root))
    assert seen is not None
    record_cited_files(store, memory, {_FILE: CitedFile(str(root), seen)})

    told = _said(root, capsys)
    assert "because the auditor asked for it" in told
    assert "changed since" not in told

    (root / _FILE).write_text("DAYS = 90\n")
    assert f"⚠changed since: {_FILE}" in _said(root, capsys)
