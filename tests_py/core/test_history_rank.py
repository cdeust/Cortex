"""Silence unless a fact applies, and the same answer for the same question."""

from __future__ import annotations

import math
import os
import subprocess
import sys

import pytest

from mcp_server.core.history_model import PITFALL, HistoryFact
from mcp_server.core.history_rank import FactIndex, facts_on, named_paths, words_of


def _fact(
    number: int, claim: str, *paths: str, date: str = "2026-01-05", when: str = ""
) -> HistoryFact:
    source = f"commit:{number}"
    return HistoryFact(PITFALL, claim, claim, source, date, when=when, paths=paths)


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
    assert named_paths("see up.py", ["src/net/http/up.py", "a.py"]) == {
        "src/net/http/up.py"
    }


def test_a_match_carries_the_evidence_that_the_fact_applies():
    fact = _fact(1, "retry the upload", "src/client.py", "src/net/pool.py")
    (found,) = FactIndex([fact]).match("the upload of client.py empties the pool")
    assert found.words == ("client", "pool", "py", "upload")
    assert found.paths == ("src/client.py",)


def test_two_files_of_one_kind_are_not_a_word_in_common():
    facts = [_fact(1, "retry the upload", "src/pool.test.ts"), *FACTS[1:]]
    # "ts" and "upload" are shared, and one word is a coincidence.
    assert FactIndex(facts).match("the upload in main.ts", closeness=0) == []


# The threshold was measured with these scores, so it means nothing with others.
# Worked by hand from the two formulas the module cites, for three facts. A word
# that n of them hold weighs ln(1 + (3 - n + 0.5) / (n + 0.5)): 0.4700 for "retry",
# 0.9808 for "upload", 2.0794 for "twice". The task and the fact are at a cosine of
# sqrt(0.4700^2 + 0.9808^2) / sqrt(0.4700^2 + 0.9808^2 + 2.0794^2) = 0.4635, and
# half of it is added for the situation, which is the claim when none is given.
_THREE = [
    _fact(1, "retry upload"),
    _fact(2, "retry download"),
    _fact(3, "rename column"),
]


def test_the_score_is_the_one_the_threshold_was_measured_with():
    (found,) = FactIndex(_THREE).match("retry upload twice")
    assert found.fact is _THREE[0]
    assert found.score == pytest.approx(0.4635 * 1.5, abs=1e-4)


def test_a_fact_as_close_as_asked_is_given_and_one_just_under_is_not():
    index = FactIndex(_THREE)
    (found,) = index.match("retry upload twice")
    assert index.match("retry upload twice", closeness=found.score) == [found]
    above = math.nextafter(found.score, 1)
    assert index.match("retry upload twice", closeness=above) == []


def test_the_situation_counts_for_more_than_the_rest_of_the_fact():
    task = "the upload is slow"
    said = _fact(1, "slow upload", when="writing a report", date="2026-02-01")
    meant = _fact(2, "writing a report", when="slow upload", date="2026-01-01")
    found = FactIndex([said, meant, *FACTS]).match(task)
    assert [m.fact.source for m in found[:2]] == ["commit:2", "commit:1"]


def test_the_first_file_of_a_fact_is_the_one_it_is_most_about():
    files = ("src/upload.py", "src/pool.py")
    first = _fact(1, "retry when it is closed", *files, date="2026-01-01")
    second = _fact(2, "retry when it is closed", *files[::-1], date="2026-02-01")
    found = FactIndex([first, second, *FACTS[1:]]).match("retry the upload")
    assert [m.fact.source for m in found[:2]] == ["commit:1", "commit:2"]


def test_a_fact_about_the_file_alone_comes_before_one_about_many():
    alone = _fact(1, "lock the cache", "a.py", date="2026-01-01")
    among = _fact(2, "round the price", "a.py", "b.py", "c.py", "d.py")
    found = FactIndex([among, alone]).match("", ("a.py",))
    assert [(m.fact.source, m.score) for m in found] == [
        ("commit:1", 1.0),
        ("commit:2", 0.25),
    ]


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
        ("batteries", "battery"),
        ("keys", "key"),
        ("gas", "gas"),  # too short to be taken for a plural
        ("zaies", "zaie"),  # the two endings Harman's rule for "ies" leaves out
        ("zeies", "zeie"),
    ],
)
def test_a_plural_meets_its_singular(word, singular):
    assert words_of(word) == [singular]


def test_an_identifier_is_itself_and_its_parts():
    assert words_of("retryUpload") == ["retryupload", "retry", "upload"]
    assert words_of("Cache") == ["cache"]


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
