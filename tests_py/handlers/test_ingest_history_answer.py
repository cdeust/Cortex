"""What `ingest_history` answers about a reading, what it keeps, what it refuses."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from mcp_server.core.history_model import (
    DECISION,
    PITFALL,
    Anchor,
    HistoryFact,
)
from mcp_server.errors import ValidationError
from mcp_server.handlers import ingest_history
from mcp_server.infrastructure.history_ledger import read_ledger
from tests_py._history_repo import (
    LINE,
    HistoryRepo,
    export_tickets,
    ticket,
    use_engine,
    write_agent_facts,
)
from tests_py.handlers import test_ghsa_7848_cross_project_write as _base

projects = _base.projects  # alpha and beta under `dev`; the session runs in beta

_FIXED = "src/client.py"
_QUOTE = "the server closes idle connections after a minute."
_SLOW = "The upload stops because the link is slow for a minute."
_RECORD = "# Store\n\n## Decision\n\nSQLite stays the store of the server.\n"


@pytest.fixture
def repo(tmp_path, monkeypatch) -> HistoryRepo:
    root = tmp_path / "repo"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    return HistoryRepo(root)


def _fact(sha: str, claim: str = "Retry the upload.", **more) -> HistoryFact:
    fact = HistoryFact(
        PITFALL, claim, _QUOTE, f"commit:{sha}", "", paths=(_FIXED,), origin="agent-1"
    )
    return replace(fact, **more)


def _manifest(repo: HistoryRepo) -> dict:
    read = read_ledger(repo.ledger())
    assert read is not None
    return read[2]


def _mixed(repo: HistoryRepo, folder) -> dict:
    """A history with a fact of every kind; one has a reason and a line."""
    repo.with_fix()
    repo.commit("fix: close the pool of the client", src__pool_py="x = 1\n")
    head = repo.commit("add a record", docs__adr__1_md=_RECORD, src__pool_py=None)
    tickets = export_tickets(folder, ticket(4, _SLOW), ticket(5, "Thanks."))
    counted = {
        "rev": head,
        "events": {"commit": 4, "issue": 2, "doc": 1},
        "archive": 7,
        "facts": 4,
        "kinds": {"pitfall": 2, "reason": 1, "decision": 1},
        "origins": {"rule": 4},
        "reason_known": 2,
        "anchored": 1,
        "refused": 0,
    }
    return {"tickets_path": tickets, "counted": counted}


def test_the_answer_counts_what_was_read_and_the_ledger_keeps_the_counts(
    repo, tmp_path
):
    mixed = _mixed(repo, tmp_path / "gh")
    counted = mixed.pop("counted")
    assert repo.ingest(**mixed) == {
        "ingested": True,
        "ledger": str(repo.ledger()),
        **counted,
        "left_out": {"facts": 0, "tickets": 0, "archive": 0},
        "meaning": "not learned: the embedding model is not installed",
    }
    manifest = _manifest(repo)
    assert {key: manifest[key] for key in counted} == counted
    assert (manifest["before"], manifest["companions"]) == ("", {})


def test_a_dry_run_answers_with_the_same_counts(repo, tmp_path):
    mixed = _mixed(repo, tmp_path / "gh")
    counted = mixed.pop("counted")
    assert repo.ingest(dry_run=True, **mixed) == {
        "ingested": False,
        "dry_run": True,
        **counted,
    }


def test_the_ledger_says_at_which_date_it_was_cut_and_what_changed_together(repo):
    for step in range(3):
        repo.commit(f"step {step}", a_py=f"{step}\n", b_py=f"{step}\n")
    last = repo.git("rev-parse", "HEAD")
    assert repo.ingest(before="2026-02-01")["rev"] == last
    manifest = _manifest(repo)
    assert manifest["before"] == "2026-02-01"
    assert manifest["companions"]["a.py"] == [["b.py", 3, 3, f"commit:{last}"]]


def test_only_the_tickets_a_fact_quotes_are_kept(repo, tmp_path):
    mixed = _mixed(repo, tmp_path / "gh")
    repo.ingest(tickets_path=mixed["tickets_path"])
    read = read_ledger(repo.ledger())
    assert read is not None
    (kept,) = read[1]
    assert (kept["kind"], kept["ref"], kept["body"]) == ("issue", "4", _SLOW)


def test_the_agents_facts_are_counted_apart_and_once(repo, tmp_path):
    repo.commit("fix: close the pool of the client", src__pool_py="x = 1\n")
    sha = repo.with_fix()
    facts = [
        _fact(sha),
        _fact(sha),
        _fact(sha, "Close idle connections first."),
        _fact(sha, kind=DECISION),
    ]
    written = write_agent_facts(tmp_path / "facts.jsonl", *facts)
    result = repo.ingest(facts_path=written)
    assert (result["facts"], result["refused"]) == (4, 0)
    assert result["origins"] == {"agent-1": 3, "rule": 1}
    assert result["kinds"] == {"pitfall": 3, "decision": 1}


def test_an_agents_line_is_kept_when_it_is_in_a_file_of_the_commit(repo, tmp_path):
    sha = repo.with_fix()
    kept = Anchor(_FIXED, LINE.strip())
    lines = (kept, Anchor(_FIXED, "ask jane@example.com"), Anchor("b.py", "x = y(1)"))
    written = write_agent_facts(tmp_path / "f.jsonl", _fact(sha, anchors=lines))
    repo.ingest(facts_path=written)
    (fact,) = repo.facts()
    assert fact.anchors == (kept,)


def test_a_folder_is_found_from_the_home_of_the_user(repo, monkeypatch):
    repo.with_fix()
    for home in ("HOME", "USERPROFILE"):  # POSIX, Windows
        monkeypatch.setenv(home, str(repo.root.parent))
    result = asyncio.run(ingest_history.handler({"directory": "~/repo"}))
    assert result["ledger"] == str(repo.ledger())


def test_another_project_s_ledger_cannot_be_replaced(projects):
    with pytest.raises(ValidationError, match=r"^ingest_history: .* 'alpha'"):
        asyncio.run(ingest_history.handler({"directory": str(projects / "alpha")}))


def test_a_reading_learns_the_meaning_of_its_archive(tmp_path, monkeypatch):
    use_engine(monkeypatch, "neural")
    root = tmp_path / "repo"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    repo = HistoryRepo(root)
    repo.commit("Stop the epub build", a_py="x\n")
    assert repo.ingest()["meaning"] == "learned: 1 passages, 1 new"
    assert (repo.ledger() / "archive-vectors.sqlite").is_file()
