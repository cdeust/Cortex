"""Silence unless a fact applies, and the same answer for the same question."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from mcp_server.core.history_model import PITFALL, HistoryFact
from mcp_server.core.history_rank import FactIndex, facts_on, named_paths, words_of


def _fact(number: int, claim: str, *paths: str, date: str = "2026-01-05"):
    return HistoryFact(PITFALL, claim, claim, f"commit:{number}", date, paths=paths)


FACTS = [
    _fact(1, "retry the upload when the server closes an idle connection", "src/up.py"),
    _fact(2, "lock the cache before two workers write the same key", "src/cache.py"),
    _fact(3, "escape the user name in the report title", "src/report/__init__.py"),
    _fact(4, "round the price at the last step of the invoice", "src/invoice.py"),
    _fact(5, "the package exports its version from the root", "__init__.py"),
]


def _found(task: str, *files: str) -> list[str]:
    return [m.fact.source for m in FactIndex(FACTS).match(task, files)]


def test_the_fact_whose_words_fit_comes_first():
    found = _found("the upload fails: the server closed an idle connection")
    assert found[0] == "commit:1"


@pytest.mark.parametrize(
    "task",
    [
        "",
        "   ",
        "translate the documentation to French",
        "the server",  # one word in common is a coincidence
        "%% \x00 é",
    ],
)
def test_silence_when_nothing_applies(task):
    assert _found(task) == []


def test_no_fact_no_answer():
    assert FactIndex([]).match("the upload fails", ("src/up.py",)) == []


def test_a_named_file_brings_its_facts_whatever_the_words():
    assert _found("translate it", "src/cache.py") == ["commit:2"]
    assert _found("clean up cache.py") == ["commit:2"]
    assert _found("clean up src/cache.py") == ["commit:2"]


def test_a_file_of_the_same_name_elsewhere_is_another_file():
    assert _found("", "src/report/__init__.py") == ["commit:3"]
    assert _found("", "other/cache.py") == []
    assert [f.source for f in facts_on(FACTS, "__init__.py")] == ["commit:5"]
    assert facts_on(FACTS, "src/other/__init__.py") == []


def test_a_file_name_two_files_share_names_neither():
    known = ["src/a/util.py", "src/b/util.py", "src/c.py"]
    assert named_paths("see util.py and c.py", known) == {"src/c.py"}
    assert named_paths("see src/a/util.py", known) == {"src/a/util.py"}


def test_the_newest_of_two_equal_facts_comes_first():
    old = _fact(1, "retry the upload when it is closed", date="2025-01-01")
    new = _fact(2, "retry the upload when it is closed", date="2026-01-01")
    found = FactIndex([old, new, *FACTS[1:]]).match("retry the closed upload")
    assert [m.fact.source for m in found[:2]] == ["commit:2", "commit:1"]


@pytest.mark.parametrize(
    ("word", "singular"),
    [
        ("queries", "query"),
        ("caches", "cache"),
        ("files", "file"),
        ("status", "status"),
        ("class", "class"),
        ("bus", "bus"),
    ],
)
def test_a_plural_meets_its_singular(word, singular):
    assert words_of(word) == [singular]


_SCRIPT = """
from mcp_server.core.history_model import PITFALL, HistoryFact
from mcp_server.core.history_rank import FactIndex
texts = [" ".join(f"word{n * k % 97}" for n in range(k)) for k in range(5, 60)]
facts = [HistoryFact(PITFALL, t, t, f"pr:{at}", "") for at, t in enumerate(texts)]
found = FactIndex(facts).match(" ".join(texts), (), 0)
print([(m.fact.source, m.score.hex()) for m in found])
"""


def test_another_process_gives_the_same_scores_to_the_last_digit():
    answers = {
        subprocess.run(
            [sys.executable, "-c", _SCRIPT],
            env={**os.environ, "PYTHONHASHSEED": str(seed)},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in range(4)
    }
    assert len(answers) == 1 and "pr:54" in answers.pop()
