#!/usr/bin/env python3
"""Put the repositories that pass every criterion in the protocol's random order.

    python -m benchmarks.history.tasks.draw SCREENED --bench DIR

Prints one line per repository. The tasks are then mined in that order, until eight
repositories have given enough of them.

source: PROTOCOL.md, "Frozen repositories: criteria" """

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

SEED = 1148  # source: PROTOCOL.md, "Frozen repositories: criteria"
PER_ORGANISATION = 2  # source: PROTOCOL.md, "Frozen repositories: criteria"


def draw(names: Iterable[str]) -> list[str]:
    """The names in random order, at most two of one organisation."""
    order = sorted(names)
    random.Random(SEED).shuffle(order)
    kept, held = [], Counter()
    for name in order:
        owner = name.split("/")[0]
        held[owner] += 1
        if held[owner] <= PER_ORGANISATION:
            kept.append(name)
    return kept


def passing(screened: Path, bench: Path) -> list[str]:
    """Repositories with no failed criterion, the trial of their suite included."""
    records = json.loads(screened.read_text("utf-8"))
    names = [r["repository"] for r in records if "failed" not in r]
    found = []
    for name in names:
        config = bench / name.split("/")[1].lower() / "work" / "config.json"
        if config.exists() and "failed" not in json.loads(config.read_text())["trial"]:
            found.append(name)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("screened", type=Path)
    parser.add_argument("--bench", type=Path, required=True)
    args = parser.parse_args()
    print("\n".join(draw(passing(args.screened, args.bench))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
