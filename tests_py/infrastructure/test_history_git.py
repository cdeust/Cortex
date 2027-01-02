"""What git answers is read as it is, whatever the message, path or settings."""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

import pytest

from mcp_server.infrastructure import history_git as git
from tests_py._history_repo import HistoryRepo


@pytest.fixture
def repo(tmp_path) -> HistoryRepo:
    return HistoryRepo(tmp_path / "repo")


def _messages(repo: HistoryRepo, rev: str = "HEAD") -> list[str]:
    return [commit.message for commit in git.read_commits(repo.root, rev)]


def test_a_message_cannot_forge_a_commit(repo):
    forged = "f" * 40
    evil = (
        f"evil\n\n\x1e{forged}\x1f2020-01-01\x1fforged title\x1f\nfoo.py\n"
        f"\ncommit {forged}\n\nsrc/a.py\n\n=\n"
    )
    first = repo.commit("first", a_py="1\n")
    second = repo.commit(evil, b_py="2\n")
    read = list(git.read_commits(repo.root, "HEAD"))
    assert [(c.sha, c.paths) for c in read] == [(second, ("b.py",)), (first, ("a.py",))]
    assert read[0].message == evil.strip()
    assert git.read_message(repo.root, second) == read[0]


@pytest.mark.skipif(sys.platform == "win32", reason="names Windows does not allow")
def test_paths_come_back_as_they_are(repo):
    names = ("café.py", 'q"uote.py', "tab\tx.py", "new\nline.py", " space .py", "z/X")
    sha = repo.commit_files("odd names", dict.fromkeys(names, "value = 1\n"))
    (commit,) = git.read_commits(repo.root, "HEAD")
    assert set(commit.paths) == set(names) == set(git.list_files(repo.root, sha))


def test_an_empty_message_and_an_empty_commit_are_read(repo):
    repo.commit("nothing changed")
    repo.git("commit", "-q", "--allow-empty", "--allow-empty-message", "-m", "")
    assert _messages(repo) == ["", "nothing changed"]
    assert [commit.paths for commit in git.read_commits(repo.root, "HEAD")] == [(), ()]


def test_a_carriage_return_does_not_cut_a_line(repo):
    sha = repo.commit("one\rtwo", a_py="x = 1\r+++ b/evil.py\ny = 2\n")
    assert _messages(repo) == ["one\rtwo"]
    added = git.added_lines(repo.root, [sha])[sha]
    assert added == {"a.py": ["x = 1\r+++ b/evil.py", "y = 2"]}


def test_a_line_that_looks_like_a_header_stays_a_line(repo):
    lines = ["++ b/evil.py", "@@ -1 +1 @@", "commit " + "f" * 40, "x = 1"]
    sha = repo.commit("patch in a file", a_txt="\n".join(lines) + "\n")
    assert git.added_lines(repo.root, [sha]) == {sha: {"a.txt": lines}}
    changed = repo.commit("next", a_txt="-- a/evil.py\nx = 2\n")
    assert git.added_lines(repo.root, [changed])[changed] == {
        "a.txt": ["-- a/evil.py", "x = 2"]
    }


def test_each_file_of_a_commit_gets_the_lines_added_to_it(repo):
    repo.commit("start", a_py="1\n2\n3\n4\n", b_py="1\n2\n", c_py="1\n2\n")
    sha = repo.commit("next", a_py="one\n2\n3\nfour\n", b_py="two\nmore", c_py="1\n")
    assert git.added_lines(repo.root, [sha]) == {
        sha: {"a.py": ["one", "four"], "b.py": ["two", "more"]}
    }


@pytest.mark.skipif(sys.platform == "win32", reason="names Windows does not allow")
def test_a_removal_is_not_a_change_nor_a_new_name(repo):
    text = "".join(f"line {n}\n" for n in range(30))
    first = repo.commit_files(
        "start", {"a b\n.sh": "x\n", "old.py": text, "c.py": "1\n"}
    )
    repo.git("mv", "old.py", "new.py")
    sha = repo.commit_files("clean", {"a b\n.sh": None, "c.py": "2\n"})
    assert git.removed_files(repo.root, sha) == {"a b\n.sh"}
    assert git.removed_files(repo.root, first) == frozenset()
    with pytest.raises(git.HistoryReadError, match="not an object name"):
        git.removed_files(repo.root, "--all")


def test_a_file_git_names_in_quotes_is_left_out_and_not_misnamed(repo):
    sha = repo.commit_files("odd", {"b.py": "1\n", 'q"u.py': "2\n", "t\tx.py": "3\n"})
    assert git.added_lines(repo.root, [sha]) == {sha: {"b.py": ["1"]}}


@pytest.mark.parametrize(
    "setting",
    [
        "core.quotePath=true",
        "diff.noprefix=true",
        "diff.mnemonicPrefix=true",
        "diff.renames=copies",
        "log.showSignature=true",
        "log.showRoot=false",
        "log.date=relative",
        "color.ui=always",
        "i18n.logOutputEncoding=latin1",
        "diff.external=false",
    ],
)
def test_the_settings_of_the_repository_change_nothing(repo, setting):
    first = repo.commit("été", **{"café_py": "value = 1\n"})
    last = repo.commit("next", b_py="value = 1\nother = 2\n")
    expected = (
        list(git.read_commits(repo.root, "HEAD")),
        git.added_lines(repo.root, [first, last]),
    )
    repo.git("config", *setting.split("="))
    assert list(git.read_commits(repo.root, "HEAD")) == expected[0]
    assert git.added_lines(repo.root, [first, last]) == expected[1]
    assert expected[1][first] == {"café.py": ["value = 1"]}


def test_a_replaced_object_is_read_as_it_was(repo):
    first = repo.commit("the true words", a_py="1\n")
    other = repo.commit("other words", a_py="2\n")
    repo.git("replace", first, other)
    assert git.read_message(repo.root, first).message == "the true words"


def test_dates_are_utc_and_compare_as_text(repo, monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    repo.commit("a", "2026-01-05T01:00:00+05:00")
    (commit,) = git.read_commits(repo.root, "HEAD")
    assert commit.date == "2026-01-04T20:00:00Z"


def test_the_cut_is_the_first_instant_of_the_day(repo):
    first = repo.commit("before", "2026-01-31T23:59:59+00:00")
    repo.commit("after", "2026-02-01T00:00:01+00:00")
    assert git.last_commit_before(repo.root, "2026-02-01") == first
    assert git.last_commit_before(repo.root, "2026-02-01T01:59:59+02:00") == first


@pytest.mark.parametrize("date", ["yesterday", "", "2026-13-01", "now"])
def test_a_date_that_is_not_one_is_refused(repo, date):
    repo.commit("a")
    with pytest.raises(ValueError):
        git.last_commit_before(repo.root, date)


def test_nothing_before_the_first_commit(repo):
    repo.commit("a")
    with pytest.raises(git.HistoryReadError, match="no commit before"):
        git.last_commit_before(repo.root, "2020-01-01")


def test_the_cut_reads_no_other_branch_and_no_tag(repo):
    repo.commit("kept", a_py="1\n")
    repo.git("checkout", "-q", "-b", "side")
    repo.commit("on a side branch", b_py="1\n")
    repo.git("tag", "-a", "v1", "-m", "a tag with words")
    repo.git("checkout", "-q", "main")
    assert _messages(repo) == ["kept"]
    assert _messages(repo, git.last_commit_before(repo.root, "2026-02-01")) == ["kept"]


def test_a_revision_cannot_be_an_option(repo):
    repo.commit("a")
    for rev in ("--all", "--output=x", "absent"):
        with pytest.raises(git.HistoryReadError):
            git.resolve_commit(repo.root, rev)


def test_a_folder_that_is_not_a_clone_is_an_error(tmp_path):
    with pytest.raises(git.HistoryReadError):
        list(git.read_commits(tmp_path, "HEAD"))


def test_a_revert_is_known_until_it_is_reverted(repo):
    first = repo.commit("add", a_py="1\n")
    repo.git("revert", "--no-edit", first)
    revert = repo.git("rev-parse", "HEAD")
    assert git.read_reverts(repo.root, "HEAD") == {first: revert}
    repo.git("revert", "--no-edit", revert)
    again = repo.git("rev-parse", "HEAD")
    assert git.read_reverts(repo.root, "HEAD") == {revert: again}


def test_a_revert_older_than_one_that_no_longer_counts_still_counts(repo):
    first, second = repo.commit("add a", a_py="1\n"), repo.commit("add b", b_py="1\n")
    hashes = []
    for undone in (first, second, "HEAD"):
        repo.git("revert", "--no-edit", undone)
        hashes.append(repo.git("rev-parse", "HEAD"))
    old, undone, again = hashes
    assert git.read_reverts(repo.root, "HEAD") == {undone: again, first: old}


def test_a_short_hash_is_kept_as_written(repo):
    repo.commit("start")
    short = repo.commit("add", a_py="1\n")[:10]
    revert = repo.commit(f"undo it\n\nThis reverts commit {short}.", a_py=None)
    assert git.read_reverts(repo.root, "HEAD") == {short: revert}


def test_reverting_a_merge_reverts_what_it_brought(repo):
    base = repo.commit("base", a_py="1\n")
    repo.git("checkout", "-q", "-b", "side")
    brought = repo.commit("brought", b_py="1\n")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--no-ff", "-m", "merge side", "side")
    repo.git("revert", "--no-edit", "-m", "1", "HEAD")
    found = git.read_reverts(repo.root, "HEAD")
    assert brought in found and base not in found


def test_a_revert_that_names_a_commit_the_clone_lacks_is_kept_as_written(repo):
    sha = repo.commit(f"This reverts commit {'a' * 40}, reversing\nchanges made to b.")
    assert git.read_reverts(repo.root, "HEAD") == {"a" * 40: sha}


def test_only_files_of_the_tree_are_read(repo, tmp_path):
    (tmp_path / "secret.txt").write_text("outside")
    repo.commit("a", src__a_py="inside\n")
    read = git.read_tree_file
    assert read(repo.root, "src/a.py") == "inside\n"
    assert read(repo.root, str(repo.root / "src" / "a.py")) == "inside\n"
    outside = (
        "../secret.txt", str(tmp_path / "secret.txt"), "src/../../secret.txt",
        "/etc/passwd", "", ".", "src", "absent", "a\0b", "x" * 5000,
    )  # fmt: skip
    assert [read(repo.root, path) for path in outside] == [None] * len(outside)


@pytest.mark.skipif(sys.platform == "win32", reason="links and pipes of POSIX")
def test_a_link_out_of_the_tree_a_loop_and_a_pipe_are_not_read(repo, tmp_path):
    (tmp_path / "secret.txt").write_text("outside")
    repo.commit("a", a_py="inside\n")
    for name, target in {
        "out.txt": "../secret.txt",
        "folder": "..",
        "loop": "loop",
        "in.py": "a.py",
    }.items():
        (repo.root / name).symlink_to(target)
    pipe = repo.root / "pipe"
    os.mkfifo(pipe)
    writer = threading.Thread(target=pipe.write_text, args=("words",), daemon=True)
    writer.start()  # it waits for someone to open the other end
    for path in ("out.txt", "folder/secret.txt", "loop", "pipe"):
        assert git.read_tree_file(repo.root, path) is None
    assert git.read_tree_file(repo.root, "in.py") == "inside\n"
    assert pipe.read_text() == "words"  # nobody had
    writer.join()


def test_a_path_is_named_from_the_root(repo):
    repo.commit("a", src__a_py="1\n")
    inside = git.path_inside
    for name in ("src/a.py", "./src/a.py", "src/x/../a.py", repo.root / "src/a.py"):
        assert inside(repo.root, str(name)) == "src/a.py"
    assert inside(repo.root, "../other") == "" == inside(Path("/a"), "/b")
    assert inside(repo.root, ".") == "" == inside(repo.root, str(repo.root))


def test_merges_are_read_alone_and_name_no_file(repo):
    repo.commit("start", a_py="x\n")
    repo.git("checkout", "-q", "-b", "side")
    repo.commit("side", b_py="y\n")
    repo.git("checkout", "-q", "main")
    repo.commit("main", c_py="z\n")
    repo.git("merge", "-q", "--no-ff", "-m", "bring side", "side")
    read = git.read_commits(repo.root, "HEAD", merges=True)
    assert [(commit.message, commit.paths) for commit in read] == [("bring side", ())]
    assert sorted(_messages(repo)) == ["main", "side", "start"]
