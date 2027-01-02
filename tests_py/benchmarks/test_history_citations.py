"""The independent look at the quotes refuses what the source does not say."""

from __future__ import annotations

import json
import sys

import pytest

from benchmarks.history import citations
from benchmarks.history.citations import EXACT, MARKED, WRONG, stands
from mcp_server.core.history_model import PITFALL, HistoryFact
from tests_py._history_repo import FIX, HistoryRepo

_SOURCE = citations.flat(
    """Found by prah23
    <a.b@example.com>. Use password: RANDOM here, or xsdk@xsdk-0.2.0 now.
    Adds `<!-- prettier-ignore -->`."""
)

_RECORD = """# ADR-1: Keep SQLite

## Context

PostgreSQL was dropped because most users have one machine.

## Decision

SQLite stays the default store of the server.
"""


@pytest.mark.parametrize(
    ("words", "verdict"),
    [
        ("Found by prah23", EXACT),
        ("", EXACT),
        ("or xsdk@xsdk-0.2.0 now.", EXACT),
        ("Found by prah23 […].", MARKED),
        ("Use password: [REDACTED] here", MARKED),
        ("Adds `[…]`.", MARKED),
        ("Found by prah23 .", WRONG),
        ("Found […] by prah23", WRONG),
        ("Use […] here", WRONG),
        ("Use password=[REDACTED] here", WRONG),
        ("Found [REDACTED] Use", WRONG),
        ("Adds ``.", WRONG),
    ],
)
def test_a_quote_is_the_words_of_the_source_or_says_what_is_missing(words, verdict):
    assert stands(words, _SOURCE) == verdict


@pytest.fixture
def repo(tmp_path) -> HistoryRepo:
    repo = HistoryRepo(tmp_path / "repo")
    repo.with_fix()
    repo.commit("docs: say why SQLite stays", docs__adr__1_md=_RECORD)
    return repo


def _fact(source: str, quote: str, why: str = "") -> HistoryFact:
    return HistoryFact(PITFALL, "claim", quote, source, "2026-01-05", why)


def test_the_worse_of_the_two_quotes_judges_the_fact(repo):
    sha = repo.git("rev-list", "HEAD", "--", "src/client.py").split()[0]
    words = FIX.splitlines()[0]
    good, bad = f"commit:{sha}", "commit:" + "0" * 40
    facts = [_fact(good, words), _fact(good, words, "never said"), _fact(bad, words)]
    found = citations.judge(repo.root, "HEAD", facts)
    assert found == {WRONG: [good, bad], MARKED: [], EXACT: [good]}


def test_every_fact_read_by_rule_stands_in_its_source(repo, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["citations", str(repo.root)])
    citations.main()
    counts = json.loads(capsys.readouterr().out)
    assert counts["exact"] >= 2 and counts["wrong"] == counts["marked"] == 0
    assert counts["wrong_sources"] == []
