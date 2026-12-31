"""The statistics of the agent benchmark, on results written by hand."""

from __future__ import annotations

import math
import statistics

import pytest

from benchmarks.history.agents.report import (
    broadly,
    broken,
    compare,
    detectable,
    per_arm,
    summary,
)


def _row(task, arm, solved, repeat=0, repo="r", **more):
    return {
        "repo": repo, "task": task, "arm": arm, "repeat": repeat, "solved": solved,
        "error": "", "ended": "success", "turns": 10, "tokens": 100,
        "cost_usd": 0.1, "seconds": 5.0, "shown": [], **more,
    }  # fmt: skip


def _twelve(history, git):
    """Twelve tasks; the first ``history`` and ``git`` of them are solved."""
    rows = [_row(f"t{n:02}", "history", n < history) for n in range(12)]
    return rows + [_row(f"t{n:02}", "git", n < git) for n in range(12)]


def test_rescue_and_harm_count_runs_the_reference_failed_and_solved():
    rows = [
        _row("a", "history", True), _row("a", "git", False),
        _row("b", "history", False), _row("b", "git", True),
        _row("c", "history", True), _row("c", "git", True),
        _row("d", "history", False), _row("d", "git", False),
    ]  # fmt: skip
    found = compare(rows, "history", "git")
    assert found["rescue"] == [1, 2]
    assert found["harm"] == [1, 2]
    assert found["difference"] == 0
    assert found["ci95"] is None  # fewer tasks than an interval needs


def test_the_interval_resamples_tasks_and_is_reproducible():
    rows = _twelve(history=9, git=3)
    first, second = (compare(rows, "history", "git") for _ in range(2))
    assert first == second
    assert first["difference"] == pytest.approx(0.5)
    low, high = first["ci95"]
    assert 0 < low < 0.5 < high < 1


def test_two_repeats_of_a_task_are_one_value():
    rows = [
        _row("a", arm, arm == "history" and repeat == 0, repeat)
        for arm in ("history", "git")
        for repeat in (0, 1)
    ]
    found = compare(rows, "history", "git")
    assert (found["tasks"], found["repeats"]) == (1, 2)
    assert found["difference"] == pytest.approx(0.5)


def test_a_task_one_arm_did_not_finish_is_left_out_and_counted():
    rows = [*_twelve(9, 3), _row("late", "git", True)]
    found = compare(rows, "history", "git")
    assert (found["tasks"], found["tasks_left_out"]) == (12, 1)


def test_an_error_is_a_run_that_did_not_solve():
    rows = [_row("a", "git", False, error="no result"), _row("b", "git", True)]
    table = per_arm(rows)["git"]
    assert (table["runs"], table["solved"], table["errors"]) == (2, 1, 1)
    assert table["median_turns"] == 10


def test_a_run_cut_by_a_limit_is_counted():
    rows = [_row("a", "git", False, ended="error_max_turns")]
    assert per_arm(rows)["git"]["over_limit"] == 1


def test_detectable_is_the_normal_approximation():
    rows = _twelve(history=9, git=3)
    pairs = list(zip(rows[:12], rows[12:], strict=True))
    values = [a["solved"] - b["solved"] for a, b in pairs]
    expected = (1.95996 + 0.84162) * statistics.stdev(values) / math.sqrt(12)
    assert detectable(pairs) == pytest.approx(expected, rel=1e-4)


def test_arms_that_never_differ_do_not_claim_precision():
    found = compare(_twelve(history=12, git=12), "history", "git")
    assert found["ci95"] == (0, 0)
    assert found["detectable"] is None
    assert (1 - found["could_hide"]) ** 12 == pytest.approx(0.05)
    assert compare(_twelve(9, 3), "history", "git")["could_hide"] is None


def test_solved_runs_are_counted_by_task_and_facts_by_arm():
    rows = [
        _row("a", "history", True, shown=[{"source": "commit:1"}]),
        _row("a", "history", True, repeat=1, shown=[{"together": "x.py"}]),
        _row("a", "git", False),
    ]
    told = summary(rows)
    assert told["tasks"] == {"a": {"history": 2, "git": 0}}
    assert told["arms"]["history"]["shown_a_fact"] == 1


def test_a_wider_check_that_breaks_undoes_a_solved_run():
    rows = [_row(name, "git", True, transcript=name) for name in "abc"]
    clean = {"arm": "git", "gates_broken": [], "tests_broken": [], "rewritten": []}
    judged = [
        {**clean, "transcript": "a"},
        {**clean, "transcript": "b", "tests_broken": ["t"], "rewritten": ["t"]},
        {**clean, "transcript": "c", "gates_broken": ["ruff check"]},
    ]
    assert [row["solved"] for row in broadly(rows, judged)] == [True, False, False]
    lenient = broadly(rows, judged, lenient=True)
    assert [row["solved"] for row in lenient] == [True, True, False]
    unlinted = broadly(rows, judged, ruff=False)
    assert [row["solved"] for row in unlinted] == [True, False, True]
    assert broken(judged) == {"git": {"tests": 1, "ruff check": 1}}


def test_the_cost_difference_has_an_interval_over_tasks():
    rows = [
        _row(f"t{n}", arm, True, cost_usd=0.1 + (arm == "history") * n / 100)
        for n in range(10)
        for arm in ("history", "git")
    ]
    mean, (low, high) = compare(rows, "history", "git")["api_price_estimate_usd"]
    assert mean == pytest.approx(0.045)
    assert 0 < low < mean < high


def test_several_repositories_get_a_second_and_wider_interval():
    rows = [
        _row(f"{repo}{n}", arm, arm == "history" and repo == "x", repo=repo)
        for repo in ("x", "y")
        for n in range(6)
        for arm in ("history", "git")
    ]
    found = compare(rows, "history", "git")
    assert found["ci95_by_repository"] == (0.0, 1.0)
    assert found["ci95"][0] > 0


def test_only_arms_that_were_played_are_compared():
    assert list(summary(_twelve(9, 3))["comparisons"]) == ["history - git"]


def test_what_the_installed_product_says_at_every_start_is_not_counted():
    start = {"event": "SessionStart", "injected": "the memories"}
    refusal = {"event": "PreToolUse", "injected": "BLOCKED"}
    rows = [
        _row("a", "cortex", True, cortex={"hooks": [start, refusal], "calls": []}),
        _row("b", "cortex", True, cortex={"hooks": [start], "calls": [{"tool": "x"}]}),
        _row("b", "git", True, cortex=None),
    ]
    table = per_arm(rows)
    assert table["cortex"]["spoke_after_the_start"] == [1, ["a"]]
    assert table["cortex"]["was_asked"] == [1, ["b"]]
    assert "was_asked" not in table["git"]
