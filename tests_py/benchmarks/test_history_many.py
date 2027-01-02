"""The measure on many repositories pairs them, and counts every fact once."""

from __future__ import annotations

import json
import sys

import pytest

from benchmarks.history import many
from benchmarks.history.agents.report import interval
from tests_py._history_repo import FIX, HistoryRepo

_EARLY, _LATE = "2026-01-05T10:00:00+00:00", "2026-02-03T10:00:00+00:00"
_CUT = "2026-02-01"


@pytest.fixture
def repo(tmp_path) -> HistoryRepo:
    """Two repairs of one file before the cut, and one after it."""
    repo = HistoryRepo(tmp_path / "repo")
    repo.commit("add", _EARLY, src__a_py="0\n", src__b_py="0\n")
    repo.commit(FIX, _EARLY, src__a_py="1\n")
    repo.commit("fix: the upload of an empty file", _EARLY, src__a_py="2\n")
    repo.commit("fix: the upload again", _LATE, src__a_py="3\n")
    return repo


def _row(memory: float, changed: float, chance: float = 0.0) -> dict:
    score = {"repaired": [memory, 1], "changed": [changed, 1], "chance": [chance, 1]}
    scores = {str(size): score for size in (10, 20, 50)}
    return {"files": {"scores": scores}, "quotes": {"exact": 2}, "today": {"gone": 1}}


def test_a_row_says_what_was_announced_and_how_the_facts_stand(
    repo, monkeypatch, capsys
):
    args = ["many", "row", "o/n", str(repo.root), "--before", _CUT]
    monkeypatch.setattr(sys, "argv", args)
    many.main()
    found = json.loads(capsys.readouterr().out)
    assert found["repository"] == "o/n"
    assert found["files"]["scores"]["20"]["repaired"] == [1.0, 1.0]
    assert found["quotes"] == {"wrong": 0, "marked": 0, "exact": 2}
    assert sum(found["today"].values()) == 2


def test_a_repository_with_nothing_to_announce_keeps_its_facts_and_says_why(repo):
    found = many.row("o/n", repo.root, "2026-03-01")
    assert found["files"] == {
        "scores": None,
        "why": "0 hidden repairs, 1 files announced",
    }
    assert found["quotes"]["exact"] == 3


def test_the_summary_pairs_the_repositories_that_have_a_hidden_repair(
    tmp_path, monkeypatch, capsys
):
    rows = [
        _row(0.9, 0.5, 0.1),
        _row(0.3, 0.5),
        _row(0, 0) | {"files": {"scores": None}},
    ]
    paths = [tmp_path / f"{n}.json" for n in range(len(rows))]
    for path, one in zip(paths, rows, strict=True):
        path.write_text(json.dumps(one))
    monkeypatch.setattr(sys, "argv", ["many", "summary", *map(str, paths)])
    many.main()
    told = json.loads(capsys.readouterr().out)
    assert (told["repositories"], told["with_a_hidden_repair"]) == (3, 2)
    assert (told["quotes"], told["today"]) == ({"exact": 6}, {"gone": 3})
    twenty = told["files"]["20"]
    assert twenty["memory"] == pytest.approx(0.6)
    assert twenty["changed"]["gain"][0] == pytest.approx(0.1)
    assert twenty["changed"]["gain"][1] == pytest.approx([-0.2, 0.4])
    assert twenty["chance"]["gain"][0] == pytest.approx(0.55)


def test_the_interval_of_equal_values_is_their_value():
    assert interval([0.25] * 8) == [0.25, [0.25, 0.25]]
