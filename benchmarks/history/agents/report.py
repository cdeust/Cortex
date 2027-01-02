"""What the runs say: solved tasks per arm, differences with their interval.

    python -m benchmarks.history.agents.report DIR [TASK...]

The tasks named, or all. ``DIR`` is what ``run_arms.py`` wrote. When ``broad.py``
judged its patches, the report has four parts: ``narrow`` asks for the
tests of the fix; ``broad`` also asks that no wider check breaks; ``no ruff`` is
``broad`` without the two checks of the linter; ``lenient`` is ``broad`` where a
test the agent rewrote may pass in its own version.

One row is one run. A run that ended in an error counts as not solved, and the
number of them is printed: dropping it would unpair its task. The difference of
two arms is paired by task and repeat; its interval resamples tasks
(``benchmarks/outcome/paired_delta.py``), and repositories first when there are
several, because the tasks of one repository are not independent.

- Rescue: runs the reference arm fails and the treated arm solves.
- Harm: runs the reference arm solves and the treated arm fails.
- ``detectable``: the difference this many tasks finds 8 times in 10, from the
  spread of the differences seen here; none when no task told the arms apart.
- ``could_hide``: when no task told the arms apart, the interval is 0 to 0, which
  says nothing of other tasks. This is the largest share of tasks on which the
  arms may differ and still show no such task here one time in twenty.

source: ../PROTOCOL.md, "Comparison and statistics" """

from __future__ import annotations

import json
import math
import random
import statistics
import sys
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchmarks.outcome.paired_delta import (
    ARM_NO_RECALL,
    ARM_RECALL,
    TrialOutcome,
    summarize,
)

Row = dict[str, Any]

RESAMPLES, SEED = 10_000, 1148  # source: PROTOCOL.md
# source: PROTOCOL.md for the 95 % interval; 80 % power is the usual choice
_ALPHA, _POWER = 0.05, 0.80
_MIN_FOR_SPREAD = 2  # source: definition — one value has no spread
# source: PROTOCOL.md, primary and secondary comparisons; ADR-1148
COMPARISONS = (
    ("history", "git"),
    ("history", "none"),
    ("history", "irrelevant"),
    ("git", "none"),
    ("cortex", "git"),
    ("cortex", "none"),
)


def read_rows(files: Sequence[Path]) -> list[Row]:
    return [
        json.loads(line)
        for file in files
        for line in file.read_text(encoding="utf-8").splitlines()
        if line
    ]


def per_arm(rows: Sequence[Row]) -> dict[str, dict[str, Any]]:
    """Runs, solved runs, errors, and what a run cost, for each arm."""
    table = {}
    for arm in sorted({row["arm"] for row in rows}):
        mine = [row for row in rows if row["arm"] == arm]
        ended = [row for row in mine if not row["error"]]
        solved = sum(row["solved"] for row in mine)
        table[arm] = {
            "runs": len(mine),
            "solved": solved,
            "rate": round(solved / len(mine), 4),
            "errors": len(mine) - len(ended),
            "over_limit": sum(row["ended"] != "success" for row in ended),
            "api_price_estimate_usd": round(sum(row["cost_usd"] for row in mine), 4),
            "median_api_price_estimate_usd": _median(ended, "cost_usd"),
            "median_turns": _median(ended, "turns"),
            "median_seconds": _median(ended, "seconds"),
            "shown_a_fact": sum(
                any("source" in shown for shown in row["shown"]) for row in mine
            ),
            **_product(mine),
        }
    return table


def _product(rows: Sequence[Row]) -> dict[str, Any]:
    """In the arm of the installed product, the tasks it spoke on and was asked on.

    At the start of a session it always speaks: that is not counted."""
    uses = [(row["task"], row["cortex"]) for row in rows if row.get("cortex")]
    if not uses:
        return {}
    spoke = [
        task
        for task, use in uses
        if any(h["injected"] and h["event"] != "SessionStart" for h in use["hooks"])
    ]
    asked = [task for task, use in uses if use["calls"]]
    return {
        "spoke_after_the_start": [len(spoke), sorted(set(spoke))],
        "was_asked": [len(asked), sorted(set(asked))],
    }


def _median(rows: Sequence[Row], key: str) -> float | None:
    return round(statistics.median(row[key] for row in rows), 4) if rows else None


def per_task(rows: Sequence[Row]) -> dict[str, dict[str, int]]:
    """Solved runs of each task, by arm."""
    table: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in sorted(rows, key=lambda row: (row["task"], row["arm"])):
        table[row["task"]][row["arm"]] += row["solved"]
    return table


def _pairs(rows: Sequence[Row], treated: str, reference: str) -> list[tuple[Row, Row]]:
    """Runs of the same task and repeat, for tasks both arms played in full."""
    index = {(row["task"], row["repeat"], row["arm"]): row for row in rows}
    repeats = {row["repeat"] for row in rows}
    full = [
        task
        for task in sorted({row["task"] for row in rows})
        if all(
            (task, repeat, arm) in index
            for repeat in repeats
            for arm in (treated, reference)
        )
    ]
    return [
        (index[task, repeat, treated], index[task, repeat, reference])
        for task in full
        for repeat in sorted(repeats)
    ]


def _trial(row: Row, arm: str) -> TrialOutcome:
    return TrialOutcome(
        row["task"], arm, row["repeat"], row["solved"], row["turns"], row["tokens"]
    )


def _by_repository(pairs: Sequence[tuple[Row, Row]]) -> tuple[float, float] | None:
    """Percentile interval that draws repositories, then tasks inside each."""
    found: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for treated, reference in pairs:
        delta = treated["solved"] - reference["solved"]
        found[treated["repo"]][treated["task"]].append(delta)
    if len(found) < _MIN_FOR_SPREAD:
        return None
    values = [[statistics.fmean(d) for d in tasks.values()] for tasks in found.values()]
    rng, means = random.Random(SEED), []
    for _ in range(RESAMPLES):
        drawn = [rng.choices(v, k=len(v)) for v in rng.choices(values, k=len(values))]
        means.append(statistics.fmean(value for one in drawn for value in one))
    means.sort()
    tail = int(_ALPHA / 2 * RESAMPLES)
    return means[tail], means[-1 - tail]


def _by_task(pairs: Sequence[tuple[Row, Row]]) -> list[float]:
    deltas: dict[str, list[int]] = defaultdict(list)
    for treated, reference in pairs:
        deltas[treated["task"]].append(treated["solved"] - reference["solved"])
    return [statistics.fmean(found) for found in deltas.values()]


def detectable(pairs: Sequence[tuple[Row, Row]]) -> float | None:
    """Smallest true difference found with the power above, normal approximation."""
    values = _by_task(pairs)
    if len(set(values)) < _MIN_FOR_SPREAD:
        return None
    normal = statistics.NormalDist()
    reach = normal.inv_cdf(1 - _ALPHA / 2) + normal.inv_cdf(_POWER)
    return reach * statistics.stdev(values) / math.sqrt(len(values))


def could_hide(pairs: Sequence[tuple[Row, Row]]) -> float | None:
    """The share p with (1 - p) ** tasks = 5 %; none when a task differs."""
    if any(a["solved"] != b["solved"] for a, b in pairs):
        return None
    return 1 - _ALPHA ** (1 / len(_by_task(pairs)))


def interval(values: Sequence[float]) -> list[Any]:
    """The mean, and its 95 % interval when the values are drawn again."""
    rng, tail = random.Random(SEED), int(_ALPHA / 2 * RESAMPLES)
    means = sorted(
        statistics.fmean(rng.choices(values, k=len(values))) for _ in range(RESAMPLES)
    )
    return [statistics.fmean(values), [means[tail], means[-1 - tail]]]


def _cost(pairs: Sequence[tuple[Row, Row]]) -> list[Any]:
    """Mean difference of the API-price estimates; the interval draws tasks."""
    deltas: dict[str, list[float]] = defaultdict(list)
    for treated, reference in pairs:
        deltas[treated["task"]].append(treated["cost_usd"] - reference["cost_usd"])
    return interval([statistics.fmean(found) for found in deltas.values()])


def compare(rows: Sequence[Row], treated: str, reference: str) -> dict[str, Any]:
    """The paired difference ``treated`` minus ``reference``."""
    pairs = _pairs(rows, treated, reference)
    if not pairs:
        return {"tasks": 0}
    trials = [_trial(mine, ARM_RECALL) for mine, _ in pairs]
    trials += [_trial(other, ARM_NO_RECALL) for _, other in pairs]
    report = summarize(trials, n_resamples=RESAMPLES, seed=SEED)
    by_name = {delta.metric: delta for delta in report.deltas}
    lost = [mine for mine, other in pairs if not other["solved"]]
    held = [mine for mine, other in pairs if other["solved"]]
    return {
        "tasks": report.n_tasks,
        "tasks_left_out": len({row["task"] for row in rows}) - report.n_tasks,
        "repeats": report.n_repeats,
        "difference": by_name["correct"].mean_delta,
        "ci95": by_name["correct"].ci95,
        "ci95_by_repository": _by_repository(pairs),
        "detectable": detectable(pairs),
        "could_hide": could_hide(pairs),
        "rescue": [sum(row["solved"] for row in lost), len(lost)],
        "harm": [sum(not row["solved"] for row in held), len(held)],
        "turns": [by_name["turns"].mean_delta, by_name["turns"].ci95],
        "api_price_estimate_usd": _cost(pairs) if by_name["correct"].ci95 else None,
    }


def summary(rows: Sequence[Row]) -> dict[str, Any]:
    arms = {row["arm"] for row in rows}
    return {
        "arms": per_arm(rows),
        "tasks": per_task(rows),
        "comparisons": {
            f"{treated} - {reference}": compare(rows, treated, reference)
            for treated, reference in COMPARISONS
            if {treated, reference} <= arms
        },
    }


def broadly(
    rows: Sequence[Row], judged: Sequence[Row], *, lenient: bool = False,
    ruff: bool = True,
) -> list[Row]:  # fmt: skip
    """The same runs, solved only when the patch broke no wider check."""
    found = {row["transcript"]: row for row in judged}

    def whole(row: Row) -> bool:
        if row["error"]:
            return False
        seen = found[row["transcript"]]
        forgiven = set(seen["rewritten"]) if lenient else set()
        gates = [name for name in seen["gates_broken"] if ruff or "ruff" not in name]
        return not gates and set(seen["tests_broken"]) <= forgiven

    return [{**row, "solved": row["solved"] and whole(row)} for row in rows]


def broken(judged: Sequence[Row]) -> dict[str, dict[str, int]]:
    """By arm, how many runs broke each gate, and how many broke a test."""
    table: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in judged:
        for check in (*row["gates_broken"], *["tests"][: len(row["tests_broken"])]):
            table[row["arm"]][check] += 1
    return table


def report(folder: Path, tasks: Sequence[str] = ()) -> dict[str, Any]:
    def read(name: str) -> list[Row]:
        rows = read_rows([folder / name])
        return [row for row in rows if not tasks or row["task"] in tasks]

    rows = read("results.jsonl")
    if not (folder / "broad.jsonl").exists():
        return {"narrow": summary(rows)}
    judged = read("broad.jsonl")
    return {
        "narrow": summary(rows),
        "broad": summary(broadly(rows, judged)),
        "no ruff": summary(broadly(rows, judged, ruff=False)),
        "lenient": summary(broadly(rows, judged, lenient=True)),
        "broken": broken(judged),
    }


if __name__ == "__main__":
    print(json.dumps(report(Path(sys.argv[1]), sys.argv[2:]), indent=1))
