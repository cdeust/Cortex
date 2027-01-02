"""The table and intervals of PROTOCOL.md, from the rows that bench.py wrote.

python -m benchmarks.two_stores.intervals benchmarks/results/two-stores/FILE.csv
"""

from __future__ import annotations

import csv
import random
import sys
from collections.abc import Callable
from pathlib import Path

Row = dict[str, str]
# source: PROTOCOL.md -- percentile bootstrap over the questions
SEED, DRAWS = 1148, 10_000
_LOW, _HIGH = 0.025, 0.975  # source: a 95 % interval

MEASURES: dict[str, Callable[[Row], float]] = {
    "right memory shown": lambda r: float(r["rank"] != ""),
    "reciprocal rank": lambda r: 1 / int(r["rank"]) if r["rank"] else 0.0,
    "shown in the wrong project": lambda r: float(r["shown_in_wrong_project"] != "0"),
}
Arm = tuple[str, str, str]  # store, version, memories
_SMALL, _LARGE = "7137", "67000"
# source: PROTOCOL.md, the comparisons written before the results
PAIRS: list[tuple[str, Arm, Arm]] = [
    ("hook", ("postgresql", "floor", _SMALL), ("postgresql", "before", _SMALL)),
    ("hook", ("sqlite", "floor", _SMALL), ("sqlite", "before", _SMALL)),
    *(
        ("hook", (store, version, _SMALL), (store, "floor", _SMALL))
        for version in ("store-words", "one-rule")
        for store in ("postgresql", "sqlite")
    ),
    ("recall", ("sqlite", "before", _SMALL), ("postgresql", "before", _SMALL)),
    *(
        ("recall", ("sqlite", version, size), ("postgresql", "before", size))
        for version in ("one-word", "filter-first")
        for size in (_SMALL, _LARGE)
    ),
]


def interval(differences: list[float]) -> tuple[float, float, float]:
    """The mean of paired differences and its 95 % interval."""
    size, draw = len(differences), random.Random(SEED)
    means = sorted(sum(draw.choices(differences, k=size)) / size for _ in range(DRAWS))
    return (
        sum(differences) / size,
        means[int(DRAWS * _LOW)],
        means[int(DRAWS * _HIGH) - 1],
    )


def main(path: Path) -> None:
    arms: dict[tuple[str, ...], dict[str, Row]] = {}
    with path.open(newline="") as lines:
        for row in csv.DictReader(lines):
            name = tuple(row[c] for c in ("measure", "store", "version", "memories"))
            arm = arms.setdefault(name, {})
            arm[row["question_id"]] = row
    for name, rows in arms.items():
        for label, value in MEASURES.items():
            if name[0] == "hook" or "wrong" not in label:
                mean = sum(map(value, rows.values())) / len(rows)
                print(" ".join(name), "|", label, "|", round(mean, 4))
    for measure, one, other in PAIRS:
        left, right = arms[(measure, *one)], arms[(measure, *other)]
        for label, value in MEASURES.items():
            if measure == "hook" or "wrong" not in label:
                found = interval([value(left[q]) - value(right[q]) for q in left])
                text = "{:+.4f} [{:+.4f}, {:+.4f}]".format(*found)
                print(measure, "/".join(one), "-", "/".join(other), "|", label, text)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
