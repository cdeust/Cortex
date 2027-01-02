"""A fact is checked again at each recall, on real repositories that moved on."""

from __future__ import annotations

import asyncio
import json

import pytest

from mcp_server.handlers import recall_history
from mcp_server.infrastructure.history_ledger import read_ledger, write_ledger
from tests_py._history_repo import (
    DATE,
    FIX,
    LINE,
    TASK,
    HistoryRepo,
    export_tickets,
    ticket,
    write_agent_facts,
)

_FIXED = "src/client.py"


@pytest.fixture
def repo(tmp_path, monkeypatch) -> HistoryRepo:
    root = tmp_path / "repo"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    return HistoryRepo(root)


@pytest.fixture
def read(repo) -> HistoryRepo:
    """A repository whose one repair is in the ledger."""
    repo.with_fix()
    repo.ingest()
    return repo


def _craft(repo: HistoryRepo, kind: str, old: str, new: str) -> None:
    """A whole ledger with other words in it, as another hand could write one."""
    facts, tickets, manifest = read_ledger(repo.ledger())
    rows = {"facts": facts, "tickets": tickets}
    text = json.dumps(rows[kind], ensure_ascii=False)
    assert old in text
    rows[kind] = json.loads(text.replace(old, new))
    write_ledger(repo.ledger(), rows["facts"], rows["tickets"], manifest)


def _status(repo: HistoryRepo, task: str = TASK) -> str:
    """The status of the one fact shown, or of the one withheld."""
    answer = repo.recall(task)
    if answer["facts"]:
        assert (answer["status"], answer["withheld"]) == ("ok", {})
        return answer["facts"][0]["check"]["status"]
    assert answer["status"] == "nothing_applies"
    ((status, count),) = answer["withheld"].items()
    assert count == 1
    return status


def test_a_fact_that_applies_comes_with_its_words_and_its_check(read):
    (fact,) = read.recall(TASK)["facts"]
    assert fact["quote"] in FIX and fact["why"] in FIX
    assert fact["check"] == {
        "status": "holds",
        "detail": f"still in {_FIXED}: {LINE.strip()}",
    }
    assert (fact["date"], fact["files"]) == (DATE[:10], [_FIXED])


def test_silence_when_nothing_applies(read):
    answer = read.recall("translate the documentation to French")
    assert (answer["facts"], answer["status"]) == ([], "nothing_applies")
    assert (answer["withheld"], answer["changed_together"]) == ({}, {})


def test_silence_without_a_ledger_or_a_question(repo):
    repo.with_fix()
    assert repo.recall(TASK)["status"] == "no_ledger"
    repo.ingest()
    assert repo.recall()["status"] == "invalid"


def test_the_same_question_gives_the_same_answer(read):
    assert read.recall(TASK, _FIXED) == read.recall(TASK, _FIXED)


def test_a_source_commit_that_left_the_history(read):
    read.git("commit", "-q", "--amend", "-m", "chore: other words")
    assert _status(read) == "broken"


def test_a_history_rewritten_with_its_objects_gone(read):
    read.git("checkout", "-q", "--orphan", "new")
    read.git("commit", "-q", "-m", "start again")
    read.git("branch", "-q", "-D", "main")
    read.git("reflog", "expire", "--expire=now", "--all")
    read.git("gc", "-q", "--prune=now")
    assert _status(read) == "broken"


def test_a_commit_reverted_then_restored(read):
    fix = read.git("rev-parse", "HEAD")
    read.git("revert", "--no-edit", fix)
    assert _status(read) == "superseded"
    read.git("revert", "--no-edit", "HEAD")
    assert _status(read) == "holds"


def test_a_file_deleted_without_a_commit(read):
    (read.root / _FIXED).unlink()
    assert _status(read) == "gone"


def test_a_line_rewritten_without_a_commit(read):
    read.write(_FIXED, "def upload(connection):\n    return queue(connection)\n")
    assert _status(read) == "changed"


def test_a_line_only_indented_otherwise_still_holds(read):
    read.write(_FIXED, f"if True:\n\t{LINE}\n")
    assert _status(read) == "holds"


def _record(decision: str) -> str:
    return f"# Store of the server\n\n## Decision\n\n{decision}\n"


_CHOICE = "SQLite stays the default store of the server."


@pytest.mark.parametrize(
    ("now", "status"),
    [
        (_record(_CHOICE), "holds"),
        (_record(_CHOICE) + "\n## Consequences\n\nNone.\n", "holds"),
        (_record("PostgreSQL is the default store of the server."), "dropped"),
        ("", "dropped"),
        (None, "gone"),
    ],
)
def test_a_document_must_still_say_it_today(repo, now, status):
    path = "docs/adr/1.md"
    repo.commit_files("add a record", {path: _record(_CHOICE)})
    repo.ingest()
    if now is None:
        (repo.root / path).unlink()
    else:
        repo.write(path, now)
    assert _status(repo, "change the default store of the server") == status


def _read_ticket(repo: HistoryRepo, folder, body: str, **more) -> None:
    repo.ingest(tickets_path=export_tickets(folder, ticket(4, body)), **more)


_SAID = "The upload stops because the link is slow for a minute."


def test_a_ticket_opens_from_the_ledger_without_a_network(repo, tmp_path):
    repo.commit("add the client", src__client_py="x = 1\n")
    _read_ticket(repo, tmp_path / "gh", _SAID)
    (tmp_path / "gh" / "issues_1.json").unlink()
    answer = repo.recall("the upload stops on a slow link")
    assert [fact["source"] for fact in answer["facts"]] == ["issue:4"]
    assert _status(repo, "the upload stops on a slow link") == "source_only"


def test_a_ticket_whose_words_changed(repo, tmp_path):
    repo.commit("add the client", src__client_py="x = 1\n")
    _read_ticket(repo, tmp_path / "gh", _SAID)
    _craft(repo, "tickets", "is slow", "is down")
    assert _status(repo, "the upload stops on a slow link") == "broken"


def test_a_fact_an_agent_read_in_the_old_words_of_a_ticket_is_refused(repo, tmp_path):
    repo.commit("add the client", src__client_py="x = 1\n")
    _read_ticket(repo, tmp_path / "gh", _SAID)
    old = tmp_path / "facts.jsonl"
    write_agent_facts(old, *repo.facts())
    _read_ticket(repo, tmp_path / "gh", "The upload works.", facts_path=str(old))
    assert repo.facts() == []


def test_the_files_changed_together_are_named(repo):
    for step in range(3):
        repo.commit(f"step {step}", src__a_py=f"{step}\n", tests__a_py=f"{step}\n")
    repo.ingest()
    together = repo.recall("", "src/a.py")["changed_together"]
    assert [row[:3] for row in together["src/a.py"]] == [["tests/a.py", 3, 3]]


def test_a_file_may_be_named_by_any_path_that_leads_to_it(read):
    for name in (_FIXED, f"./{_FIXED}", str(read.root / _FIXED)):
        assert read.recall("", name)["facts"], name


def test_a_file_outside_the_project_brings_nothing(read, tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / _FIXED).write_text("x")
    outside = ("../src/client.py", str(tmp_path / _FIXED), "/etc/passwd", "a\0b")
    answer = read.recall("", *outside)
    assert (answer["facts"], answer["changed_together"]) == ([], {})


def test_a_ledger_that_points_outside_the_tree_reads_nothing_there(read, tmp_path):
    """A team shares ledgers, so a ledger may be crafted."""
    (tmp_path / "secret.txt").write_text(f"{LINE}\n")
    (read.root / _FIXED).unlink()
    named = _FIXED
    for crafted in ("../secret.txt", str(tmp_path / "secret.txt")):
        _craft(read, "facts", named, crafted)
        named = crafted
        read.git("commit", "-q", "--allow-empty", "-m", "next")
        assert _status(read) == "gone"


def test_the_ledger_may_be_read_again_while_the_server_runs(read):
    assert read.recall(TASK)["facts"]
    read.commit("fix: escape the user name in the title of the report", r_py="1\n")
    read.ingest()
    assert read.recall("escape the user name of the report")["facts"]


def test_the_project_of_the_session_is_asked_when_none_is_named(read):
    answer = asyncio.run(recall_history.handler({"task": TASK}))
    assert answer == read.recall(TASK) and answer["facts"]
    assert asyncio.run(recall_history.handler())["status"] == "invalid"


def test_three_facts_are_shown_unless_another_number_is_asked(repo):
    for number in range(5):
        repo.commit(
            f"fix: close the pool of the client {number}", src__client_py=f"{number}\n"
        )
    repo.ingest()
    asked = {"files": [_FIXED]}
    for more, count in ({}, 3), ({"limit": 1}, 1), ({"limit": 4}, 4):
        shown = asyncio.run(recall_history.handler({**asked, **more}))["facts"]
        assert len(shown) == count


_REMOVED = (
    "chore: remove the tree proof gate\n\n"
    "The gate must never come back because a proof tied to a tree never matches "
    "after a rebase.\n"
)


def test_why_a_file_was_removed_is_told_while_it_is_absent(repo):
    """The case the check used to hide: the file is gone, as its source says."""
    repo.commit_files("start", {"scripts/gate.sh": "exit 0\n", "a.py": "1\n"})
    repo.commit_files(_REMOVED, {"scripts/gate.sh": None})
    repo.ingest()
    why = "why was the tree proof gate in scripts/gate.sh removed"
    (fact,) = repo.recall(why)["facts"]
    assert "never matches after a rebase" in f"{fact['quote']} {fact['why']}"
    assert fact["check"] == {
        "status": "holds",
        "detail": "its source removed scripts/gate.sh, still absent",
    }
    repo.write("scripts/gate.sh", "exit 0\n")
    assert _status(repo, why) == "changed"
