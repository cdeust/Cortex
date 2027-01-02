"""What each answer of `search_history` holds, field by field (ADR-1160)."""

from __future__ import annotations

import asyncio

import pytest

from mcp_server.handlers import search_history
from tests_py._history_repo import DATE, HistoryRepo


@pytest.fixture
def repo(tmp_path, monkeypatch) -> HistoryRepo:
    root = tmp_path / "repo"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    return HistoryRepo(root)


def _ask(repo: HistoryRepo, query: str = "", **fields) -> dict:
    asked = {"directory": str(repo.root), "query": query, **fields}
    return asyncio.run(search_history.handler(asked))


def _holds(sha: str) -> dict:
    return {"status": "source_only", "detail": f"quote found in commit:{sha}"}


def test_an_opened_event(repo):
    sha = repo.commit("Stop the epub build\n\nNobody reads it.\n", a_py="x\n")
    repo.ingest()
    assert _ask(repo, source=f"commit:{sha}") == {
        "status": "ok",
        "events": [
            {
                "source": f"commit:{sha[:12]}",
                "date": DATE[:10],
                "text": "Stop the epub build\n\nNobody reads it.",
                "pages": 1,
                "files": ["a.py"],
                "check": _holds(sha),
            }
        ],
        "near": [],
    }


def test_a_found_event(repo):
    sha = repo.commit("Stop the epub build\n\nNobody reads it.\n", a_py="x\n")
    repo.ingest()
    answer = _ask(repo, "epub")
    nothing = {"events": [], "total": 0, "pages": 0, "withheld": 0}
    assert answer == {
        "status": "ok",
        "events": [
            {
                "source": f"commit:{sha[:12]}",
                "date": DATE[:10],
                "title": "Stop the epub build",
                "quote": "Nobody reads it.",
                "check": _holds(sha),
            }
        ],
        "total": 1,
        "pages": 1,
        "withheld": 0,
        "documents": nothing,
        "meaning": "not searched: the embedding model is not installed",
    }


def test_a_list_of_titles_and_an_empty_one(repo):
    sha = repo.commit("Stop the epub build", a_py="x\n")
    repo.ingest()
    assert _ask(repo) == {
        "status": "ok",
        "total": 1,
        "pages": 1,
        "events": [f"{DATE[:10]} commit:{sha[:12]} Stop the epub build"],
    }
    assert _ask(repo, since="2027-01-01") == {
        "status": "nothing_found",
        "total": 0,
        "pages": 0,
        "events": [],
    }


def test_answers_without_an_event(repo):
    repo.commit("one", a_py="x\n")
    assert _ask(repo, "epub") == {
        "status": "no_archive",
        "events": [],
        "reason": "run ingest_history",
    }
    repo.commit("two", a_py="y\n")
    repo.ingest()
    unknown, short = _ask(repo, source="pr:7"), _ask(repo, source="commit:")
    assert unknown == {"status": "not_found", "events": []}
    assert short == {"status": "ambiguous", "events": []}


def test_a_document_whose_name_holds_an_at_sign_opens_by_its_path(repo):
    repo.commit_files("write", {"docs/v@2/guide.md": "# Guide\n\nNo epub here.\n"})
    repo.ingest()
    (found,) = _ask(repo, "epub")["documents"]["events"]
    assert found["source"] == "doc:docs/v@2/guide.md"
    assert _ask(repo, source=found["source"])["status"] == "ok"


def test_a_long_title_is_cut_and_says_so(repo):
    limit = search_history._TITLE_CHARS
    repo.commit("a" * limit, a_py="x\n")
    repo.commit("b" * (limit + 1), a_py="y\n")
    repo.ingest()
    shown = {line.split(" ", 2)[2] for line in _ask(repo)["events"]}
    assert shown == {"a" * limit, f"{'b' * limit}…"}


def test_the_first_page_of_a_search_is_full(repo):
    for n in range(17):
        repo.commit(f"epub step {n}")
    repo.ingest()
    sizes = [len(_ask(repo, "epub", page=n)["events"]) for n in (1, 2, 3)]
    assert sizes == [15, 2, 0]


def test_only_what_is_withheld_is_counted_as_such(repo):
    kept = repo.commit("Stop the epub build", a_py="x\n")
    repo.commit("Bring the epub back", a_py="y\n")
    repo.ingest()
    repo.git("reset", "-q", "--hard", "HEAD~1")
    answer = _ask(repo, "epub")
    assert [event["source"] for event in answer["events"]] == [f"commit:{kept[:12]}"]
    assert (answer["total"], answer["withheld"]) == (2, 1)
