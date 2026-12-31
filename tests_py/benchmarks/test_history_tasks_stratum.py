"""The stratum counts what the product's hook shows, for the ticket and its files."""

import pytest

from benchmarks.history.tasks.stratum import shown
from mcp_server.core.history_recall import open_ledger
from mcp_server.infrastructure.history_ledger import ledger_dir, read_ledger
from tests_py._history_repo import TASK, HistoryRepo


@pytest.fixture
def read(tmp_path):
    repo = HistoryRepo(tmp_path / "repo")
    repo.with_fix()
    repo.ingest()
    found = read_ledger(ledger_dir(repo.root.resolve()))
    assert found is not None
    return repo.root.resolve(), open_ledger(*found)


def test_a_statement_the_history_knows_is_reached_once(read):
    # opening the file adds nothing: a source is shown once per session
    found = shown(*read, TASK, ["src/client.py"])

    assert found == {"statement": 1, "files": 0, "reached": True}


def test_a_statement_about_something_else_is_not_reached(read):
    found = shown(*read, "Draw the cover of the yearly report in blue", [])

    assert found == {"statement": 0, "files": 0, "reached": False}
