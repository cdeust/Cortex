"""The whole archive is searched, listed and opened, on real repositories (ADR-1160)."""

from __future__ import annotations

import asyncio

import pytest

from mcp_server.handlers import search_history
from mcp_server.infrastructure.history_ledger import ledger_dir
from tests_py._history_repo import (
    DATE,
    HistoryRepo,
    export_tickets,
    ticket,
    use_engine,
)


@pytest.fixture
def repo(tmp_path, monkeypatch) -> HistoryRepo:
    root = tmp_path / "repo"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    return HistoryRepo(root)


def _ask(repo: HistoryRepo, query: str = "", **fields) -> dict:
    asked = {"directory": str(repo.root), "query": query, **fields}
    return asyncio.run(search_history.handler(asked))


def _sources(answer: dict) -> list[str]:
    return [event["source"] for event in answer["events"]]


def test_a_decision_no_rule_recognises_is_found(repo):
    sha = repo.commit("epubs: gone\n\nProbably no one reads them.\n", a_py="x\n")
    repo.ingest()
    assert repo.facts() == []
    (found,) = _ask(repo, "why is there no epub")["events"]
    assert found["source"] == f"commit:{sha[:12]}"
    assert found["quote"] == "Probably no one reads them."
    assert (found["date"], found["title"]) == (DATE[:10], "epubs: gone")
    assert found["check"]["status"] == "source_only"


def test_a_merge_is_read_and_told_with_the_commit_it_brought(repo):
    repo.commit("start", a_py="x\n")
    repo.git("checkout", "-q", "-b", "side")
    sha = repo.commit("Stop the epub build", b_py="y\n")
    repo.git("checkout", "-q", "main")
    repo.commit("another", c_py="z\n")
    message = "Merge pull request #7 from a/side\n\nStop the epub build"
    repo.git("merge", "-q", "--no-ff", "-m", message, "side")
    merge = repo.git("rev-parse", "HEAD")
    assert repo.ingest()["archive"] == 4
    answer = _ask(repo, "epub")
    (found,) = answer["events"]
    assert {found["source"], *found["also"]} == {
        f"commit:{sha[:12]}",
        f"commit:{merge[:12]}",
    }
    assert answer["total"] == 1


def test_a_ticket_without_a_fact_is_found(repo, tmp_path):
    repo.commit("start", a_py="x\n")
    repo.ingest(tickets_path=export_tickets(tmp_path / "t", ticket(4, "Hello there.")))
    assert _sources(_ask(repo, "hello")) == ["issue:4"]


def test_documents_answer_apart_from_events(repo):
    repo.commit("write the guide to epubs", docs__guide_md="# Guide\n\nNo epub here.\n")
    repo.ingest()
    answer = _ask(repo, "epub")
    assert len(answer["events"]) == 1
    (document,) = answer["documents"]["events"]
    assert (document["source"], document["quote"]) == (
        "doc:docs/guide.md",
        "# Guide No epub here.",
    )
    assert document["date"] == DATE[:10]


def test_a_document_that_no_longer_says_it_is_shown_as_dropped(repo):
    repo.commit("guide", docs__guide_md="# Guide\n\nNo epub here.\n")
    repo.ingest()
    repo.write("docs/guide.md", "# Guide\n\nEbooks are back.\n")
    (document,) = _ask(repo, "epub")["documents"]["events"]
    assert document["check"]["status"] == "dropped"


def test_a_reverted_commit_says_so(repo):
    sha = repo.commit("Stop the epub build", a_py="x\n")
    repo.git("revert", "--no-edit", sha)
    repo.ingest()
    found = {
        e["source"]: e["check"]["status"] for e in _ask(repo, "stop epub")["events"]
    }
    assert found[f"commit:{sha[:12]}"] == "superseded"


def test_a_commit_that_left_the_history_is_withheld(repo):
    repo.commit("start", a_py="x\n")
    repo.commit("Stop the epub build", a_py="y\n")
    repo.ingest()
    repo.git("reset", "-q", "--hard", "HEAD~1")
    answer = _ask(repo, "epub")
    assert (answer["status"], answer["events"]) == ("nothing_found", [])
    assert answer["withheld"] == 1


def test_without_a_question_every_title_is_listed_in_order(repo):
    for n in range(103):
        repo.commit(f"step {n}", date=f"2026-01-05T10:{n // 60:02}:{n % 60:02}+00:00")
    repo.ingest()
    first, second = _ask(repo), _ask(repo, page=2)
    assert (first["total"], first["pages"]) == (103, 2)
    titles = [line.split(" ", 2)[2] for line in [*first["events"], *second["events"]]]
    assert titles == [f"step {n}" for n in range(103)]
    assert _ask(repo, page=3)["events"] == []


def test_a_search_has_pages_too(repo):
    for n in range(17):
        repo.commit(f"epub step {n}")
    repo.ingest()
    first, second = _ask(repo, "epub"), _ask(repo, "epub", page=2)
    assert (first["total"], first["pages"]) == (17, 2)
    assert len({*_sources(first), *_sources(second)}) == 17


def test_dates_and_paths_bound_a_search_and_a_list(repo):
    repo.commit("epub one", date="2026-01-01T00:00:00+00:00", a_py="x\n")
    repo.commit("epub two", date="2026-02-01T00:00:00+00:00", b_py="y\n")
    repo.ingest()
    for query in ("epub", ""):
        assert _ask(repo, query, since="2026-01-15")["total"] == 1
        assert _ask(repo, query, until="2026-01-15")["total"] == 1
        assert _ask(repo, query, path="b.py")["total"] == 1
        assert _ask(repo, query)["total"] == 2


def test_an_event_opens_whole_by_the_name_shown(repo):
    body = " ".join(f"word{n}" for n in range(1500))
    sha = repo.commit(f"long\n\n{body}\n", a_py="x\n")
    repo.ingest()
    (source,) = _sources(_ask(repo, "long"))
    pages = [_ask(repo, source=source, page=n)["events"][0] for n in (1, 2, 3)]
    assert {page["pages"] for page in pages} == {3}
    assert "".join(page["text"] for page in pages) == f"long\n\n{body}"
    assert pages[0]["files"] == ["a.py"]
    assert _ask(repo, source=f"commit:{sha}")["status"] == "ok"
    assert _ask(repo, source="commit:")["status"] == "ok"
    repo.commit("second")
    repo.ingest()
    assert _ask(repo, source="commit:")["status"] == "ambiguous"
    assert _ask(repo, source="commit:0000000")["status"] == "not_found"


def test_a_new_reading_is_what_is_searched_next(repo):
    repo.commit("start", a_py="x\n")
    repo.ingest()
    assert _ask(repo, "epub")["status"] == "nothing_found"
    repo.commit("Stop the epub build", a_py="y\n")
    repo.ingest()
    assert _ask(repo, "epub")["status"] == "ok"


def test_without_an_archive_the_answer_says_what_to_run(repo):
    repo.commit("start", a_py="x\n")
    answer = _ask(repo, "epub")
    assert (answer["status"], answer["events"]) == ("no_archive", [])
    assert "ingest_history" in answer["reason"]


def test_a_file_named_after_a_service_does_not_lose_its_commit(repo):
    """The gate takes forty digits next to the word "sourcegraph" for a token."""
    sha = repo.commit("Read sourcegraph links", a_py="x\n")
    assert repo.ingest()["left_out"]["archive"] == 0
    assert _sources(_ask(repo, "sourcegraph")) == [f"commit:{sha[:12]}"]


def test_other_words_find_it_by_its_meaning(repo, monkeypatch):
    use_engine(monkeypatch, "neural")
    sha = repo.commit("Stop the epub build", a_py="x\n")
    repo.commit("Paint the door", b_py="y\n")
    assert repo.ingest()["meaning"] == "learned: 2 passages, 2 new"
    answer = _ask(repo, "may I have a novel")
    assert answer["meaning"] == "searched"
    assert _sources(answer)[0] == f"commit:{sha[:12]}"
    assert answer["events"][0]["quote"] == "Stop the epub build"


def test_words_and_meaning_are_taken_in_turn(repo, monkeypatch):
    use_engine(monkeypatch, "neural")
    repo.commit("Paint the door", a_py="x\n")
    repo.commit("Stop the epub build", b_py="y\n")
    repo.ingest()
    titles = [e["title"] for e in _ask(repo, "a book on the door")["events"]]
    assert titles == ["Paint the door", "Stop the epub build"]


def test_an_opened_event_comes_with_those_closest_in_meaning(repo, monkeypatch):
    use_engine(monkeypatch, "neural")
    repo.commit("Paint the door", a_py="x\n")
    repo.git("checkout", "-qb", "epub")
    sha = repo.commit("Stop the epub build", date="2026-01-06T00:00:00Z", b_py="y\n")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--no-ff", "-m", 'Merge "Stop the epub build"', "epub")
    later = repo.commit("Build a book again", date="2026-02-01T00:00:00Z", b_py="z\n")
    repo.ingest()
    near = _ask(repo, source=f"commit:{sha[:12]}")["near"]
    assert near[0] == f"2026-02-01 commit:{later[:12]} Build a book again"
    assert near[-1].endswith("Paint the door")


def test_an_opened_event_shows_five_neighbours_and_none_without_a_model(
    repo, monkeypatch
):
    for n in range(8):
        repo.commit(f"epub step {n}")
    sha = repo.git("rev-parse", "HEAD")
    repo.ingest()
    assert _ask(repo, source=f"commit:{sha}")["near"] == []
    use_engine(monkeypatch, "neural")
    repo.ingest()
    near = _ask(repo, source=f"commit:{sha}")["near"]
    assert len(near) == 5
    assert not any(sha[:12] in line for line in near)


def test_a_second_reading_encodes_only_what_is_new(repo, monkeypatch):
    engine = use_engine(monkeypatch, "neural")
    repo.commit("Stop the epub build", a_py="x\n")
    repo.ingest()
    repo.commit("Paint the door", b_py="y\n")
    assert repo.ingest()["meaning"] == "learned: 2 passages, 1 new"
    assert engine.encoded == 2


def test_an_answer_by_words_alone_says_why(repo, monkeypatch):
    repo.commit("Stop the epub build", a_py="x\n")
    assert repo.ingest()["meaning"].startswith("not learned: the embedding model")
    answer = _ask(repo, "epub")
    assert len(answer["events"]) == 1
    assert answer["meaning"] == "not searched: the embedding model is not installed"
    use_engine(monkeypatch, "neural")
    answer = _ask(repo, "epub")
    assert len(answer["events"]) == 1
    assert answer["meaning"] == "not searched: run ingest_history again"
    assert not (ledger_dir(repo.root) / "archive-vectors.sqlite").exists()
