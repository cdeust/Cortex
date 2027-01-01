"""The table and intervals of PROTOCOL.md, from the rows of the three measures.

python -m benchmarks.trigram_signal.intervals benchmarks/results/trigram-signal/FILE.csv
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import numpy as np

SEED, DRAWS = 1152, 10_000  # source: PROTOCOL.md
_INTERVAL = [2.5, 97.5]  # source: a 95 % interval
Ranks = dict[str, str]


def _score(ranks: Ranks, label: str) -> np.ndarray:
    """One number a question, always in the same order of questions."""
    found = [ranks[name] for name in sorted(ranks)]
    if label == "in the first 10":
        return np.array([float(rank != "") for rank in found])
    return np.array([1 / int(rank) if rank else 0.0 for rank in found])


def main(path: Path) -> None:
    arms: dict[tuple[str, str, str], dict[str, Ranks]] = {}
    with path.open(newline="") as lines:
        for row in csv.DictReader(lines):
            arm = arms.setdefault((row["data"], row["measure"], row["series"]), {})
            arm.setdefault(row["version"], {})[row["question_id"]] = row["rank"]
    for name, versions in arms.items():
        before = versions.pop("before")
        draws = np.random.default_rng(SEED).integers(
            0, len(before), (DRAWS, len(before))
        )
        for version, ranks in versions.items():
            if ranks.keys() != before.keys():
                raise SystemExit(f"{name}: not the same questions")
            for label in ("reciprocal rank", "in the first 10"):
                old, new = _score(before, label), _score(ranks, label)
                low, high = np.percentile((new - old)[draws].mean(axis=1), _INTERVAL)
                text = f"before {old.mean():.4f}, {version} {new.mean():.4f}"
                text += f", {(new - old).mean():+.4f} [{low:+.4f}, {high:+.4f}]"
                print(*name, len(before), "|", label, "|", text)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
