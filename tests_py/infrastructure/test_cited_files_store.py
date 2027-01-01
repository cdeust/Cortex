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


def test_a_path_is_looked_up_in_its_project_and_not_where_the_server_runs(
    tmp_path, monkeypatch
):
    here, project = tmp_path / "here", tmp_path / "project"
    here.mkdir()
    project.mkdir()
    (here / "a.py").write_text("another project")
    monkeypatch.chdir(here)
    assert look_at("a.py", str(project)) == Seen(False)
    assert look_at(str(here / "b.py"), str(project)) == Seen(False)
    assert look_at("a.py", "") == look_at("a.py", str(here))
    assert look_at("a.py", "").digest


def test_a_path_of_another_sandbox_is_found_by_the_part_this_project_holds(tmp_path):
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    (tmp_path / "docs" / "adr" / "a.md").write_text("a")
    here = look_at("docs/adr/a.md", str(tmp_path))
    assert here.digest
    for path in ("/work/shop/docs/adr/a.md", "shop/docs/adr/a.md"):
        assert look_at(path, str(tmp_path)) == here


def test_a_file_that_went_is_never_taken_for_another_of_the_same_name(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "README.md").write_text("the root one")
    for path in (
        "docs/adr/README.md",
        str(tmp_path / "docs" / "adr" / "README.md"),
        "/work/shop/docs/README.md",
    ):
        assert look_at(path, str(tmp_path)) == Seen(False), path


def test_a_full_path_is_read_from_the_project_not_from_a_folder_of_its_name(tmp_path):
    project = tmp_path / "shop"
    (project / "shop").mkdir(parents=True)
    (project / "shop" / "setup.py").write_text("the package, not the project")
    assert look_at(str(project / "setup.py"), str(project)) == Seen(False)


def test_a_file_that_cannot_be_read_is_seen_without_a_digest(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x")

    def refused(_path):
        raise PermissionError

    monkeypatch.setattr("pathlib.Path.read_bytes", refused)
    assert look_at("a.py", str(tmp_path)) == Seen(True)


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
