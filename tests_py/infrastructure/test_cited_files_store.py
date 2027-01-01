"""The state of cited files: looked at on disk, kept with the memory (ADR-1153)."""

from __future__ import annotations

import hashlib
import os

import pytest

from mcp_server.infrastructure import cited_files
from mcp_server.infrastructure.cited_files import (
    cited_files_of,
    look_at,
    record_cited_files,
)
from mcp_server.infrastructure.memory_store import get_shared_store
from mcp_server.shared.cited_file_types import CitedFile, Seen


def test_a_file_of_the_project_is_seen_with_its_digest(tmp_path):
    (tmp_path / "a.py").write_bytes(b"x = 1\n")
    digest = hashlib.sha256(b"x = 1\n").hexdigest()
    assert look_at("a.py", str(tmp_path)) == Seen(True, digest)
    assert look_at(str(tmp_path / "a.py"), str(tmp_path)) == Seen(True, digest)


def test_a_missing_file_is_seen_missing_and_a_missing_root_says_nothing(tmp_path):
    assert look_at("b.py", str(tmp_path)) == Seen(False)
    assert look_at("b.py", str(tmp_path / "no-such-checkout")) is None


def test_a_file_outside_the_project_is_seen_but_never_read(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (tmp_path / "secret").write_text("s")
    os.symlink(tmp_path / "secret", root / "link")
    assert look_at("../secret", str(root)) == Seen(True)
    assert look_at("link", str(root)) == Seen(True)


def test_a_directory_and_a_large_file_have_no_digest(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    (tmp_path / "at").write_bytes(b"1234")
    (tmp_path / "over").write_bytes(b"12345")
    monkeypatch.setattr(cited_files, "_MAX_HASHED_BYTES", 4)
    assert look_at("src", str(tmp_path)) == Seen(True)
    assert look_at("at", str(tmp_path)).digest
    assert look_at("over", str(tmp_path)) == Seen(True)


@pytest.fixture
def store():
    return get_shared_store()


def _memory(store, content: str) -> int:
    return store.insert_memory(
        {"content": content, "domain": "cited-files", "source": "user"}
    )


def test_the_state_is_kept_by_memory_and_goes_with_it(store):
    first, second = _memory(store, "cites a.py"), _memory(store, "cites nothing")
    files = {
        "a.py": CitedFile("/repo", Seen(True, "d1")),
        "b.py": CitedFile("/repo", Seen(False)),
    }
    record_cited_files(store, first, files)
    record_cited_files(store, second, {})
    assert cited_files_of(store, [first, second]) == {first: files}
    assert cited_files_of(store, []) == {}
    store.delete_memory(first)
    assert cited_files_of(store, [first]) == {}


@pytest.mark.parametrize("grade", ["verified", "verifiable", "unverifiable"])
def test_the_provenance_tag_follows_the_grade(store, grade):
    """Defect 4 of the installed 4.24.0: the tag kept the grade of the write."""
    memory = store.insert_memory(
        {
            "content": f"graded {grade}",
            "domain": "cited-files",
            "source": "user",
            "tags": ["a b", "prov:verified", 'say "hi"'],
        }
    )
    store.set_source_attribution(memory, grade)
    row = store.get_memory(memory)
    assert row["source_attribution"] == grade
    assert row["tags"] == ["a b", f"prov:{grade}", 'say "hi"']


def test_a_memory_without_the_tag_gets_none(store):
    memory = _memory(store, "never graded at the write")
    store.set_source_attribution(memory, "verifiable")
    assert store.get_memory(memory)["tags"] == []
