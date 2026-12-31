"""What enters the ledger: words of the past, nobody's address, nothing later."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest

from mcp_server.core.history_model import (
    PITFALL,
    UNKNOWN_REASON,
    Anchor,
    HistoryFact,
)
from mcp_server.handlers import ingest_history
from scripts.secret_corpus import samples
from tests_py._history_repo import (
    FIX,
    HistoryRepo,
    export_tickets,
    ticket,
    write_agent_facts,
)

_QUOTE = "the server closes idle connections after a minute."


@pytest.fixture
def repo(tmp_path, monkeypatch) -> HistoryRepo:
    root = tmp_path / "repo"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    return HistoryRepo(root)


def _stored(repo: HistoryRepo) -> str:
    files = sorted(repo.ledger().iterdir())
    return "\n".join(file.read_text(encoding="utf-8") for file in files)


def _agent_fact(sha: str, **more) -> HistoryFact:
    fact = HistoryFact(
        PITFALL, "Retry the upload.", _QUOTE, f"commit:{sha}", "2030-01-01",
        when="sending a file", paths=("src/client.py",), origin="agent-1",
    )  # fmt: skip
    return replace(fact, **more)


def test_a_repair_becomes_a_pitfall_with_the_authors_reason(repo):
    sha = repo.with_fix()
    assert repo.ingest()["ingested"]
    (fact,) = repo.facts()
    assert (fact.source, fact.kind) == (f"commit:{sha}", PITFALL)
    assert fact.why == f"The upload was lost because {_QUOTE}"
    assert [anchor.path for anchor in fact.anchors] == ["src/client.py"]


def test_a_reason_nobody_wrote_is_unknown(repo):
    repo.commit("fix: close the pool of the client", src__client_py="x = 1\n")
    repo.ingest()
    assert [fact.reason for fact in repo.facts()] == [UNKNOWN_REASON]


def test_an_agents_fact_is_kept_only_in_the_words_of_its_source(repo, tmp_path):
    sha = repo.with_fix()
    written = write_agent_facts(
        tmp_path / "facts.jsonl",
        _agent_fact(sha),
        _agent_fact(sha, claim="a", quote=_QUOTE.replace("minute", "second")),
        _agent_fact(sha, claim="b", quote="the server closes idle connec"),
        _agent_fact(sha, claim="c", why="because nobody pays for it"),
        _agent_fact("0" * 40, claim="d"),
    )
    result = repo.ingest(facts_path=written)
    assert (result["facts"], result["refused"]) == (1, 4)
    # Everything as the agent wrote it, but the date: that one is the commit's.
    assert repo.facts() == [_agent_fact(sha, date="2026-01-05T10:00:00Z")]


def test_a_record_that_is_not_a_fact_is_refused_not_fatal(repo, tmp_path):
    sha = repo.with_fix()
    file = tmp_path / "facts.jsonl"
    good = write_agent_facts(file, _agent_fact(sha)) and json.loads(file.read_text())
    broken = [
        "words",
        "history-fact/1 {}",
        'history-fact/1 {"kind"',
        "history-fact/1 3",
    ]
    row = {"source": f"commit:{sha}", "facts": [*good["facts"], *broken]}
    file.write_text(json.dumps(row) + "\n", encoding="utf-8")
    result = repo.ingest(facts_path=str(file))
    assert (result["ingested"], result["facts"], result["refused"]) == (True, 1, 4)


def test_an_agent_cannot_point_a_fact_at_another_file(repo, tmp_path):
    sha = repo.with_fix()
    elsewhere = _agent_fact(
        sha,
        paths=("../../etc/passwd", "/etc/passwd", "src/other.py", "src/client.py"),
        anchors=(Anchor("/etc/passwd", "root:x:0:0"),),
    )
    repo.ingest(facts_path=write_agent_facts(tmp_path / "f.jsonl", elsewhere))
    (fact,) = repo.facts()
    assert fact.paths == ("src/client.py",) and fact.anchors == ()


def test_the_agents_silence_about_an_event_silences_the_rules(repo, tmp_path):
    sha = repo.with_fix()
    read = write_agent_facts(tmp_path / "f.jsonl", read=(f"commit:{sha}",))
    assert repo.ingest(facts_path=read)["facts"] == 0


def test_no_address_no_name_and_no_secret_reaches_the_ledger(repo, tmp_path):
    corpus = list(samples().values())
    people = "Co-Authored-By: Jane Roe <jane@example.com>\nReviewed-by: Jane Roe"
    author = '__author__ = "jane@example.com"  # maintainer of the client'
    for number, (text, _secret) in enumerate(corpus):
        body = f"It must never leak: {text}\n\nAsk jane@example.com\n\n{people}"
        files = {f"src/m{number}.py": f"{author}\n{text}\n"}
        repo.commit_files(f"fix: hide the key {number} of jane@example.com", files)
    adr = (
        f"# Keep it\n\n## Decision\n\nWe keep {corpus[0][0]} for jane@example.com now."
    )
    repo.commit_files("fix: close the pool", {"src/jane@example.com.py": "x = 1\n"})
    sha = repo.commit_files(FIX + people, {"docs/adr/1.md": adr})
    body = f"The key {corpus[1][0]} of jane@example.com must never be printed."
    tickets = export_tickets(tmp_path / "gh", ticket(1, body))
    asked, leaked = "Ask jane@example.com.", f"Never print {corpus[2][0]}"
    facts = write_agent_facts(
        tmp_path / "f",
        _agent_fact(sha, claim=asked, when=asked),
        _agent_fact(sha, claim=leaked, when=leaked),
    )
    result = repo.ingest(tickets_path=tickets, facts_path=facts)
    assert result["facts"] > len(corpus)
    stored = _stored(repo)
    assert "Jane" not in stored and "example.com" not in stored
    assert not [secret for _text, secret in corpus if secret in stored]


def _later(repo: HistoryRepo, tmp_path: Path) -> str:
    """Everything a cut at 2026-02-01 must not read, each with the word LATER."""
    late = "2026-02-03T00:00:00+00:00"
    repo.git("checkout", "-q", "-b", "side")
    repo.commit("fix: LATER on a side branch\n\nIt must never wait.", side_py="1\n")
    repo.git("tag", "-a", "v1", "-m", "fix: LATER in a tag")
    repo.git("checkout", "-q", "main")
    record = "# LATER\n\n## Decision\n\nWe keep LATER as the store of the server.\n"
    repo.commit_files("fix: LATER in time", {"docs/adr/1.md": record}, late)
    return export_tickets(
        tmp_path / "gh",
        ticket(1, "The upload stops when the link is slow for a minute."),
        ticket(2, "It must never be LATER than the cut.", "2026-02-02T00:00:00Z"),
        ticket(3, "Edited LATER: must never.", updated_at="2026-02-02T00:00:00Z"),
    )


def test_nothing_after_the_cut_is_read(repo, tmp_path):
    record = "# Store\n\n## Decision\n\nSQLite stays the store of the server.\n"
    repo.commit_files("add a record", {"docs/adr/1.md": record})
    repo.with_fix()
    tickets = _later(repo, tmp_path)
    result = repo.ingest(before="2026-02-01", tickets_path=tickets)
    assert result["events"] == {"commit": 3, "issue": 1, "doc": 1}
    assert "LATER" not in _stored(repo)
    assert "SQLite stays the store" in _stored(repo)
    assert "LATER" in repo.ingest(tickets_path=tickets)["ledger"] + _stored(repo)


def test_the_same_history_gives_the_same_bytes(repo, tmp_path):
    repo.with_fix()
    tickets = _later(repo, tmp_path)
    repo.ingest(tickets_path=tickets)
    first = {f.name: f.read_bytes() for f in repo.ledger().iterdir()}
    repo.ingest(before="2026-02-01")
    repo.ingest(tickets_path=tickets)
    assert {f.name: f.read_bytes() for f in repo.ledger().iterdir()} == first


@pytest.mark.parametrize(
    "wrong",
    [
        {"before": "yesterday"},
        {"before": "2001-01-01"},
        {"tickets_path": "/absent"},
        {"facts_path": "/absent"},
    ],
)
def test_a_reading_that_fails_says_why_and_keeps_the_ledger(repo, wrong):
    repo.with_fix()
    repo.ingest()
    before = _stored(repo)
    result = repo.ingest(**wrong)
    assert result["ingested"] is False and result["reason"]
    assert _stored(repo) == before


def test_a_folder_inside_a_clone_is_refused(repo):
    repo.with_fix()
    inside = HistoryRepo.__new__(HistoryRepo)
    inside.root = repo.root / "src"
    result = inside.ingest()
    assert result["ingested"] is False and "src/" in result["reason"]


def test_a_dry_run_writes_nothing(repo):
    repo.with_fix()
    result = repo.ingest(dry_run=True)
    assert (result["ingested"], result["facts"]) == (False, 1)
    assert not repo.ledger().exists()


def test_the_project_of_the_session_is_read_when_none_is_named(repo):
    repo.with_fix()
    result = asyncio.run(ingest_history.handler())
    assert (result["ingested"], result["ledger"]) == (True, str(repo.ledger()))
    assert len(repo.facts()) == 1
