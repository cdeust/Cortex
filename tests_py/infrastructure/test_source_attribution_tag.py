"""The ``prov:`` tag of a memory follows its grade, on both stores (ADR-1153)."""

from __future__ import annotations

import pytest

from mcp_server.infrastructure.pg_store_memory_meta import PgMemoryMetaMixin
from mcp_server.infrastructure.sqlite_store import SqliteMemoryStore
from tests_py.conftest import _USE_PG  # type: ignore  # noqa: E402


@pytest.fixture(params=["sqlite", "postgresql"])
def store(request, tmp_path):
    if request.param == "sqlite":
        s = SqliteMemoryStore(str(tmp_path / "memory.db"))
    else:
        if not _USE_PG:
            pytest.skip("PostgreSQL test database not reachable")
        from mcp_server.infrastructure.pg_store import PgMemoryStore

        s = PgMemoryStore()
        assert isinstance(s, PgMemoryMetaMixin)
    yield s
    s.close()


def _memory(store, content: str, tags: list[str]) -> int:
    row = {"content": content, "domain": "graded", "source": "user", "tags": tags}
    return store.insert_memory(row)


@pytest.mark.parametrize("grade", ["verified", "verifiable", "unverifiable"])
def test_the_provenance_tag_follows_the_grade(store, grade):
    """Defect 4 of the installed 4.24.0: the tag kept the grade of the write."""
    graded = _memory(store, f"graded {grade}", ["a b", "prov:verified", 'say "hi"'])
    other = _memory(store, f"not graded {grade}", ["prov:verified"])
    before = store.get_memory(other)["source_attribution"]
    store.set_source_attribution(graded, grade)
    row = store.get_memory(graded)
    assert row["source_attribution"] == grade
    assert row["tags"] == ["a b", f"prov:{grade}", 'say "hi"']
    row = store.get_memory(other)
    assert (row["source_attribution"], row["tags"]) == (before, ["prov:verified"])


def test_a_memory_without_the_tag_gets_none(store):
    memory = _memory(store, "never graded at the write", [])
    store.set_source_attribution(memory, "verifiable")
    assert store.get_memory(memory)["tags"] == []
