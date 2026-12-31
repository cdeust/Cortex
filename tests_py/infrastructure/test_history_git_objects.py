"""What is asked of git by name (a commit, a file, a folder), and git's refusals."""

from __future__ import annotations

import sys
import time

import pytest

from mcp_server.infrastructure import history_git as git
from tests_py._history_repo import HistoryRepo

_POSIX = pytest.mark.skipif(sys.platform == "win32", reason="names and tools of POSIX")


@pytest.fixture
def repo(tmp_path) -> HistoryRepo:
    return HistoryRepo(tmp_path / "repo")


@pytest.mark.parametrize("folder", ["src", " leading space", "XML"])
def test_a_folder_of_a_clone_is_told_from_its_root(repo, folder):
    repo.write(f"{folder}/a.py", "1\n")
    assert git.path_in_clone(repo.root) == ""
    assert git.path_in_clone(repo.root / folder) == f"{folder}/"


def test_every_commit_of_a_revision_is_listed_merges_too_and_no_later_one(repo):
    first = repo.commit("first")
    repo.git("checkout", "-q", "-b", "side")
    side = repo.commit("on a side branch", b_py="1\n")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--no-ff", "-m", "merge side", "side")
    merge = repo.git("rev-parse", "HEAD")
    assert git.list_commits(repo.root, "HEAD") == {first, side, merge}
    assert git.list_commits(repo.root, first) == {first}


def test_a_branch_whose_name_looks_like_an_option_is_a_branch(repo):
    sha = repo.commit("a")
    repo.git("update-ref", "refs/heads/--all", sha)
    assert git.resolve_commit(repo.root, "--all") == sha


def test_a_file_of_an_old_commit_is_read_by_its_hash(repo):
    old = repo.commit("old", a_py="old words\n")
    repo.commit("new", a_py="new words\n")
    blob = git.list_files(repo.root, old)["a.py"]
    assert git.read_blob(repo.root, blob) == "old words\n"


def test_many_files_are_read_at_once_each_whole(repo):
    header = f"{'a' * 40} blob 3\nabc\n"  # as git writes before a file
    texts = {"empty.py": "", "no_end.py": "no line end", "head.py": header}
    texts |= {"accent.py": "é\r\nà\rù\n", "last.py": "\n\n"}
    files = git.list_files(repo.root, repo.commit_files("many", dict(texts)))
    absent = ["0" * 40, "f" * 40]
    found = git.read_blobs(repo.root, [*absent, *files.values(), *files.values()])
    assert found == {files[path]: text for path, text in texts.items()}
    assert git.read_blobs(repo.root, absent) == git.read_blobs(repo.root, []) == {}


def test_a_file_reads_the_same_from_the_tree_and_from_its_commit(repo):
    """A line of one that is not a line of the other would look rewritten."""
    text = "one line\rstill the same\r\nanother é\n"
    sha = repo.commit("a", a_py=text)
    blob = git.list_files(repo.root, sha)["a.py"]
    assert git.read_tree_file(repo.root, "a.py") == text
    assert git.read_blob(repo.root, blob) == text


def test_a_byte_that_is_not_utf8_is_replaced_and_the_rest_is_read(repo):
    (repo.root / "a.py").write_bytes(b"caf\xe9 au lait\n")
    sha = repo.commit("a file in latin-1")
    blob, text = git.list_files(repo.root, sha)["a.py"], "caf\ufffd au lait\n"
    assert git.read_blob(repo.root, blob) == text
    assert git.read_blobs(repo.root, [blob]) == {blob: text}
    assert git.read_tree_file(repo.root, "a.py") == text
    assert git.added_lines(repo.root, [sha]) == {sha: {"a.py": [text.strip()]}}


@pytest.mark.parametrize("read", [git.read_blob, git.read_message])
@pytest.mark.parametrize("name", ["HEAD", "--all", "", "abc"])
def test_only_a_hash_names_an_object(repo, read, name):
    repo.commit("a")
    with pytest.raises(git.HistoryReadError, match=f"not an object name: '{name}'"):
        read(repo.root, name)


def test_the_repository_a_git_hook_works_on_is_not_read_instead(
    repo, tmp_path, monkeypatch
):
    """git sets GIT_DIR for the programs its hooks start."""
    other = HistoryRepo(tmp_path / "other")
    other.commit("of another repository")
    sha = repo.commit("of this one")
    monkeypatch.setenv("GIT_DIR", str(other.root / ".git"))
    assert git.list_commits(repo.root, "HEAD") == {sha}


def test_a_command_that_reads_an_input_gets_the_one_it_was_sent_or_none(tmp_path):
    assert git.run_git(tmp_path, ["stripspace"]) == ""
    assert git.run_git(tmp_path, ["stripspace"], "words  \n") == "words\n"


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="the zone cannot be set")
def test_an_instant_does_not_depend_on_the_zone_of_the_computer(monkeypatch):
    monkeypatch.setenv("TZ", "JST-9")
    time.tzset()
    try:
        assert git.utc_instant("2026-02-01") == "2026-02-01T00:00:00Z"
        assert git.utc_instant("2026-02-01T01:30:00+02:00") == "2026-01-31T23:30:00Z"
    finally:
        monkeypatch.undo()
        time.tzset()


@_POSIX
def test_a_refusal_is_told_in_the_words_of_git(tmp_path):
    with pytest.raises(git.HistoryReadError) as refused:
        git.path_in_clone(tmp_path / "caf\udce9")  # a name that is not UTF-8
    said = str(refused.value)
    assert said.startswith("git rev-parse: fatal: cannot change to ")
    assert "caf\ufffd" in said


@_POSIX
def test_a_long_refusal_is_cut(tmp_path):
    with pytest.raises(git.HistoryReadError) as refused:
        git.path_in_clone(tmp_path / ("x" * 200) / ("y" * 200))
    assert len(str(refused.value)) == len("git rev-parse: ") + 300


@_POSIX
def test_a_git_that_is_absent_or_does_not_answer_is_an_error(tmp_path, monkeypatch):
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    monkeypatch.setenv("PATH", str(fake.parent))
    with pytest.raises(git.HistoryReadError, match="^git rev-parse: .*No such file"):
        git.path_in_clone(tmp_path)
    fake.write_text("#!/bin/sh\nexec /bin/sleep 3\n")
    fake.chmod(0o755)
    monkeypatch.setattr(git, "_TIMEOUT_S", 0.2)
    with pytest.raises(git.HistoryReadError, match="^git rev-parse: .*timed out"):
        git.path_in_clone(tmp_path)
