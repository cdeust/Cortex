"""A clone is read as it stood at one commit, and its facts are tied to its lines."""

from __future__ import annotations

import pytest

from mcp_server.core.history_model import Anchor, HistoryFact
from mcp_server.handlers.history_reading import (
    History,
    companions,
    facts_by_rule,
    read_history,
)
from mcp_server.infrastructure.history_git import HistoryReadError
from mcp_server.infrastructure.history_tickets import TicketRecord
from tests_py._history_repo import FIX, LINE, HistoryRepo

_RECORD = "# Store\n\n## Decision\n\nSQLite stays the store of the server.\n"
_DAY = "2026-02-0{}T00:00:00+00:00"


@pytest.fixture
def repo(tmp_path) -> HistoryRepo:
    return HistoryRepo(tmp_path / "repo")


def _facts(history: History) -> dict[str, HistoryFact]:
    return {fact.source: fact for fact in facts_by_rule(history)}


def test_a_history_stops_at_the_commit_asked(repo):
    first = repo.commit("add the client", src__client_py="x = 1\n")
    repo.commit(FIX, src__client_py=f"{LINE}\n", src__other_py="y = 1\n")
    history = read_history(repo.root, "HEAD~1")
    assert (history.root, history.rev) == (repo.root, first)
    assert list(history.events) == [f"commit:{first}"]
    assert list(history.files) == ["src/client.py"]


def test_commits_tickets_and_records_are_events_newest_commit_first(repo):
    old = repo.commit("add the client", _DAY.format(1), src__client_py="x = 1\n")
    new = repo.commit("add a record", _DAY.format(2), docs__adr__1_md=_RECORD)
    day = "2026-01-06T00:00:00Z"
    ticket = TicketRecord(7, False, day, day, "Upload lost", "It stops.")
    history = read_history(repo.root, "HEAD", [ticket])
    record = f"doc:docs/adr/1.md@{history.files['docs/adr/1.md']}"
    assert list(history.events) == [f"commit:{new}", f"commit:{old}", "issue:7", record]
    assert history.events["issue:7"].body == "It stops."
    # A record is as old as the tree it was read in.
    assert history.events[record].date == "2026-02-02T00:00:00Z"
    assert "SQLite stays the store" in history.events[record].body


def test_only_the_decision_folders_hold_records(repo):
    kept = ("docs/adr/1.md", "decisions/keep.rst", "docs/RFCs/2.txt")
    left = ("docs/guide.md", "docs/adr/1.png", "docs/adr/jane@example.com.md")
    repo.commit_files("add documents", dict.fromkeys((*kept, *left), _RECORD))
    events = read_history(repo.root, "HEAD").events.values()
    read = [event.paths[0] for event in events if event.kind == "doc"]
    assert sorted(read) == sorted(kept)


def test_a_commit_that_says_nothing_is_no_event(repo):
    repo.commit("Co-Authored-By: Jane Roe <jane@example.com>", a_py="x = 1\n")
    said = repo.commit("add b", b_py="y = 1\n")
    assert list(read_history(repo.root, "HEAD").events) == [f"commit:{said}"]


def test_a_folder_of_a_clone_is_named_in_the_refusal(repo):
    repo.with_fix()
    with pytest.raises(HistoryReadError, match="is the folder src/ of a clone"):
        read_history(repo.root / "src", "HEAD")


def test_a_fact_is_tied_to_the_line_its_commit_wrote(repo):
    sha = repo.with_fix()
    fact = _facts(read_history(repo.root, "HEAD"))[f"commit:{sha}"]
    assert fact.paths == ("src/client.py",)
    assert fact.anchors == (Anchor("src/client.py", LINE.strip()),)


def test_a_fact_is_about_the_source_its_commit_changed(repo):
    files = ("src/client.py", "tests/test_client.py", "CHANGELOG.md")
    sha = repo.commit_files(FIX, dict.fromkeys(files, f"{LINE}\n"))
    fact = _facts(read_history(repo.root, "HEAD"))[f"commit:{sha}"]
    assert fact.paths == ("src/client.py",)


def test_a_repair_that_only_removes_lines_ties_nothing(repo):
    repo.commit("add the client", src__client_py=f"x = 1\n{LINE}\n")
    sha = repo.commit(FIX, src__client_py="x = 1\n")
    fact = _facts(read_history(repo.root, "HEAD"))[f"commit:{sha}"]
    assert (fact.paths, fact.anchors) == (("src/client.py",), ())


def test_a_record_s_fact_is_about_the_record_and_needs_no_line(repo):
    repo.commit("add a record", docs__adr__1_md=_RECORD)
    history = read_history(repo.root, "HEAD")
    fact = _facts(history)[f"doc:docs/adr/1.md@{history.files['docs/adr/1.md']}"]
    assert (fact.paths, fact.anchors) == (("docs/adr/1.md",), ())


def test_a_line_rewritten_before_the_reading_ties_nothing(repo):
    sha = repo.with_fix()
    repo.commit("queue the upload", src__client_py="def upload():\n    queue()\n")
    fact = _facts(read_history(repo.root, "HEAD"))[f"commit:{sha}"]
    assert (fact.paths, fact.anchors) == (("src/client.py",), ())


def test_a_line_that_two_files_share_ties_nothing(repo):
    own = "    return open_connection(timeout, attempts)"
    sha = repo.commit(FIX, src__a_py=f"{LINE}\n{own}\n", src__b_py=f"{LINE}\n")
    fact = _facts(read_history(repo.root, "HEAD"))[f"commit:{sha}"]
    assert fact.paths == ("src/a.py", "src/b.py")
    assert fact.anchors == (Anchor("src/a.py", own.strip()),)


def test_a_fact_about_a_file_that_is_gone_keeps_its_name(repo):
    sha = repo.with_fix()
    repo.commit("drop the client", src__client_py=None, src__new_py="z = 1\n")
    fact = _facts(read_history(repo.root, "HEAD"))[f"commit:{sha}"]
    assert (fact.paths, fact.anchors) == (("src/client.py",), ())


def test_a_living_file_is_shown_with_the_four_that_changed_most_with_it(repo):
    for step in range(5):
        names = [f"src/m{n}.py" for n in range(5) if n + step > 1] + ["src/a.py"]
        if step < 3:
            names.append("src/gone.py")
        last = repo.commit_files(
            f"step {step}", {name: f"{step}\n" for name in names}, _DAY.format(step + 1)
        )
    (repo.root / "src/gone.py").unlink()
    repo.commit("drop a file")
    found = companions(read_history(repo.root, "HEAD"))
    assert list(found) == sorted(found) and "src/gone.py" not in found
    assert found["src/a.py"] == [
        ["src/m2.py", 5, 5, f"commit:{last}"],
        ["src/m3.py", 5, 5, f"commit:{last}"],
        ["src/m4.py", 5, 5, f"commit:{last}"],
        ["src/m1.py", 4, 5, f"commit:{last}"],
    ]


def test_only_commits_count_as_changes(repo):
    """The record itself is an event about its file, and changes nothing."""
    for step in range(3):
        last = repo.commit(
            f"step {step}", docs__adr__1_md=f"{step}\n", a_py=f"{step}\n"
        )
    found = companions(read_history(repo.root, "HEAD"))
    assert found["docs/adr/1.md"] == [["a.py", 3, 3, f"commit:{last}"]]


def test_the_archive_holds_merges_and_documents_with_their_dates(repo):
    """A document is as old as its last change; one a merge brought, as the tree."""
    first = repo.commit("write", _DAY.format(1), docs__a_md="# A\n", docs__b_md="# B\n")
    repo.git("checkout", "-q", "-b", "side")
    side = repo.commit("side", _DAY.format(2), a_py="x\n")
    repo.git("checkout", "-q", "main")
    main = repo.commit("main", _DAY.format(3), docs__b_md="# B again\n")
    repo.git("merge", "-q", "--no-ff", "--no-commit", "side")
    merge = repo.commit("bring side", _DAY.format(4), docs__c_md="# C\n")
    archive = read_history(repo.root, "HEAD").archive
    assert [(event.source.split("@")[0], event.date[8:10]) for event in archive] == [
        (f"commit:{main}", "03"),
        (f"commit:{side}", "02"),
        (f"commit:{first}", "01"),
        (f"commit:{merge}", "04"),
        ("doc:docs/a.md", "01"),
        ("doc:docs/b.md", "03"),
        ("doc:docs/c.md", "04"),
    ]
