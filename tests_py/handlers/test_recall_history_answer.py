"""The whole answer of `recall_history`: what a client reads, key by key."""

from __future__ import annotations

import asyncio

import pytest

from mcp_server.handlers import recall_history
from tests_py._history_repo import DATE, LINE, TASK, HistoryRepo

_FIXED = "src/client.py"
_WHY = "The upload was lost because the server closes idle connections after a minute."


@pytest.fixture
def repo(tmp_path, monkeypatch) -> HistoryRepo:
    root = tmp_path / "repo"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    return HistoryRepo(root)


def test_a_fact_is_shown_with_its_source_its_check_and_why_it_matched(repo):
    sha = repo.with_fix()
    repo.ingest()
    answer = repo.recall("the upload was lost", _FIXED)
    fact = {
        "kind": "pitfall",
        "claim": "retry the upload when the server closes the connection",
        "when": "",
        "why": _WHY,
        "quote": _WHY,
        "source": f"commit:{sha}",
        "date": DATE[:10],
        "files": [_FIXED],
        "check": {"status": "holds", "detail": f"still in {_FIXED}: {LINE.strip()}"},
        "matched": {"files": [_FIXED], "words": ["lost", "upload"]},
    }
    assert answer == {
        "facts": [fact],
        "status": "ok",
        "withheld": {},
        "changed_together": {},
    }


def test_an_answer_without_facts_says_what_to_do(repo):
    nothing = {"facts": [], "status": "no_ledger", "reason": "run ingest_history"}
    repo.with_fix()
    assert repo.recall(TASK) == nothing
    # The first reading was interrupted: files are there, no manifest names them.
    repo.ingest()
    (repo.ledger() / "manifest.json").unlink()
    assert repo.recall(TASK) == nothing
    repo.ingest()
    assert repo.recall() == {
        "facts": [],
        "status": "invalid",
        "reason": "give a task or files",
    }


def test_a_fact_that_no_longer_holds_is_counted_not_shown(repo):
    repo.with_fix()
    repo.ingest()
    repo.write(_FIXED, "def upload(connection):\n    queue(connection)\n")
    assert repo.recall(TASK) == {
        "facts": [],
        "status": "nothing_applies",
        "withheld": {"changed": 1},
        "changed_together": {},
    }


def test_the_files_the_task_names_come_with_those_that_changed_with_them(repo):
    for step in range(3):
        repo.commit(f"a {step}", src__a_py=f"{step}\n", tests__a_py=f"{step}\n")
        repo.commit(f"b {step}", src__b_py=f"{step}\n", src__c_py=f"{step}\n")
    last = repo.git("rev-parse", "HEAD")
    repo.ingest()
    joined = [3, 3, f"commit:{last}"]
    found = repo.recall("rename the option of b.py", "src/c.py", "src/new.py")
    assert found["changed_together"] == {
        "src/b.py": [["src/c.py", *joined]],
        "src/c.py": [["src/b.py", *joined]],
    }


def test_a_folder_is_found_from_the_home_of_the_user(repo, monkeypatch):
    repo.with_fix()
    repo.ingest()
    for home in ("HOME", "USERPROFILE"):  # POSIX, Windows
        monkeypatch.setenv(home, str(repo.root.parent))
    asked = {"directory": "~/repo", "task": TASK}
    assert asyncio.run(recall_history.handler(asked)) == repo.recall(TASK)
