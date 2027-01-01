"""try_curation on a real store: what a close write becomes.

P0 load-bearing bug from the read-path supersession audit
(docs/program/pr2-read-path-supersession-audit.json): a superseded row could be the
nearest one; the merge then buried the new content in a version the read path
excludes. The store now offers live rows only.

source: ADR-0438 ; ADR-1157
"""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from mcp_server.handlers import remember
from mcp_server.handlers.remember_helpers import try_curation
from mcp_server.infrastructure.memory_config import get_memory_settings
from mcp_server.infrastructure.memory_store import get_shared_store
from mcp_server.infrastructure.sqlite_store import SqliteMemoryStore

_TEXT = "deploy target is server alpha"
_PLACE = {"directory_context": "/p", "domain": "p"}


class _Engine:
    """Cosine of the vectors it is given; a merged text gets a vector of its own."""

    encoded: list[str]

    def __init__(self) -> None:
        self.encoded = []

    def similarity(self, a: bytes, b: bytes) -> float:
        return float(np.frombuffer(a, np.float32) @ np.frombuffer(b, np.float32))

    def encode(self, text: str) -> bytes:
        self.encoded.append(text)
        return _vector(1)


@pytest.fixture(params=["sqlite", "pg"])
def store(request, tmp_path):
    if request.param == "sqlite":
        opened = SqliteMemoryStore(db_path=str(tmp_path / "memory.db"))
        yield opened
        opened.close()
        return
    settings = get_memory_settings()
    shared = get_shared_store(settings.DB_PATH, settings.EMBEDDING_DIM)
    if type(shared).__name__ != "PgMemoryStore":
        pytest.skip("PostgreSQL backend required")
    yield shared


def _vector(axis: int) -> bytes:
    vector = np.zeros(get_memory_settings().EMBEDDING_DIM, dtype=np.float32)
    vector[axis] = 1.0
    return vector.tobytes()


def _put(store, **fields) -> int:
    return store.insert_memory(
        {"content": _TEXT, "embedding": _vector(0), **_PLACE, **fields}
    )


def _write(store, content, engine=None, **fields):
    record = {"content": content, **_PLACE, **fields}
    return try_curation(record, _vector(0), False, store, engine or _Engine(), 0.9)


def test_a_close_write_is_merged_with_its_tags_its_heat_and_a_new_vector(store):
    memory, engine = _put(store, tags=["disk", "deploy"], heat=0.5), _Engine()
    later = "deploy target is server alpha, rack four"
    assert _write(store, later, engine, tags=["deploy", "rack"]) == ("merge", memory)
    row = store.get_memory(memory)
    assert row["content"] == later
    assert row["tags"] == ["disk", "deploy", "rack"]
    assert row["heat"] == pytest.approx(0.9, abs=0.01)
    assert engine.encoded == []  # the later text holds the earlier one: its own vector
    assert _write(store, "target server alpha deploy is ready", engine) == (
        "merge",
        memory,
    )
    joined = f"{later}\ntarget server alpha deploy is ready"
    assert store.get_memory(memory)["content"] == joined
    assert engine.encoded == [joined]
    nearest = store.find_close_memories({"content": "x", **_PLACE}, _vector(1), 1)
    assert engine.similarity(nearest[0]["embedding"], _vector(1)) == pytest.approx(1.0)
    assert [found for found, _ in store.search_fts("ready")] == [memory]
    assert store.get_memory(memory)["tags"] == ["disk", "deploy", "rack"]


def test_a_close_write_of_another_project_stays_a_memory_of_its_own(store):
    memory = _put(store, tags=["disk"])
    other = {"directory_context": "/other", "domain": "other"}
    assert _write(store, _TEXT + " too", tags=["x"], **other) == ("create", None)
    row = store.get_memory(memory)
    assert (row["content"], row["tags"]) == (_TEXT, ["disk"])


def test_a_superseded_memory_is_never_merged_into(store):
    old = _put(store)
    head, _ = store.supersede_atomic(
        {"content": _TEXT + " now", "embedding": _vector(0), **_PLACE}, old
    )
    assert _write(store, _TEXT + " for good") == ("merge", head)
    assert store.get_memory(old)["content"] == _TEXT


def test_a_contradiction_is_linked_and_changes_nothing_else(store):
    memory = _put(store, tags=["disk"])
    later = "deploy target is not server alpha"
    assert _write(store, later, tags=["x"]) == ("link", memory)
    row = store.get_memory(memory)
    assert (row["content"], row["tags"]) == (_TEXT, ["disk"])


@pytest.fixture
def tool(store, monkeypatch):
    """The ``remember`` tool on that store; every text has the same vector."""
    engine = _Engine()
    monkeypatch.setattr(engine, "encode", lambda _text: _vector(0))
    monkeypatch.setattr(remember, "_get_store", lambda: store)
    monkeypatch.setattr(remember, "get_embedding_engine", lambda: engine)

    def write(content, directory, **options):
        call = {"content": content, "directory": directory, **options}
        return asyncio.run(remember.handler(call))

    return write


def test_through_the_tool_a_write_joins_its_own_project_only(store, tool):
    first = tool(_TEXT, "/w/one", tags=["disk"])
    again = tool(_TEXT + " too", "/w/one", tags=["rack"])
    other = tool(_TEXT + " there", "/w/two", tags=["plan"])
    assert [first["action"], again["action"]] == ["stored", "merged"]
    assert again["memory_id"] == first["memory_id"] != other["memory_id"]
    joined, apart = (store.get_memory(w["memory_id"]) for w in (first, other))
    assert joined["directory_context"] == "/w/one"
    assert {"disk", "rack"} <= set(joined["tags"])
    assert "plan" not in joined["tags"]
    assert apart["directory_context"] == "/w/two"
    assert apart["content"] == _TEXT + " there"


def test_through_the_tool_two_notes_that_disagree_both_stay_visible(store, tool):
    first = tool(_TEXT, "/w/one")
    second = tool("deploy target is not server alpha", "/w/one")
    assert second["action"] == "stored"
    assert "superseded_id" not in second
    older, newer = (store.get_memory(w["memory_id"]) for w in (first, second))
    assert older["content"] == _TEXT
    assert older["superseded_by_id"] is newer["supersedes_id"] is None
    assert f"derived-src:{older['id']}" in newer["tags"]
    found = {memory for memory, _ in store.search_fts("alpha")}
    assert found == {older["id"], newer["id"]}


def test_through_the_tool_a_correction_that_is_asked_for_still_replaces(store, tool):
    first = tool(_TEXT, "/w/one")
    later = "deploy target is not server alpha"
    second = tool(later, "/w/one", supersedes_id=first["memory_id"])
    assert second["action"] == "superseded"
    older = store.get_memory(first["memory_id"])
    assert older["superseded_by_id"] == second["memory_id"]


def test_through_the_tool_a_forced_write_is_merged_into_nothing(tool):
    first = tool(_TEXT, "/w/one")
    forced = tool(_TEXT + " too", "/w/one", force=True)
    assert forced["action"] == "stored"
    assert forced["memory_id"] != first["memory_id"]
