"""Choose ``MIN_CLOSENESS`` on history alone, with no model and no hidden month.

Facts written before a split date are matched against the message of every later
commit up to the cut. A returned fact is counted right when it is about a file
that commit changed: the message does not name the file, so a right answer
means the words led to the right place.

    python -m benchmarks.history.calibrate_closeness FACTS.jsonl CLONE SPLIT CUT

source: ADR-1148"""

from __future__ import annotations

import sys
from pathlib import Path

from mcp_server.core.history_model import parse_fact
from mcp_server.core.history_rank import FactIndex
from mcp_server.core.history_scope import is_test
from mcp_server.core.history_text import clean_text
from mcp_server.infrastructure import history_git as git
from mcp_server.infrastructure.history_ledger import read_facts

GRID = (0.0, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4)
TOP = 3  # source: recall_history's default limit


def main(facts_path: str, clone: str, split: str, cut: str) -> None:
    root = Path(clone)
    parsed = [
        parse_fact(content)
        for found in read_facts(Path(facts_path)).values()
        for content in found
    ]
    facts = [f for f in parsed if f and f.date < split and f.paths]
    tip = git.last_commit_before(root, cut)
    queries = [
        (clean_text(c.message), {p for p in c.paths if not is_test(p)})
        for c in git.read_commits(root, tip)
        if c.date >= split
    ]
    index = FactIndex(facts)
    print(f"{len(facts)} facts, {len(queries)} later commits")
    print("closeness  answered  right@1  right@3")
    for closeness in GRID:
        first = shown = right = answered = 0
        for text, changed in queries:
            top = [m for m in index.match(text, (), closeness) if not m.paths][:TOP]
            hits = [bool(changed & set(m.fact.paths)) for m in top]
            answered += bool(top)
            first += bool(hits and hits[0])
            shown += len(hits)
            right += sum(hits)
        print(
            f"{closeness:8.2f}  {answered / len(queries):8.2f}  "
            f"{first / max(answered, 1):7.2f}  {right / max(shown, 1):7.2f}"
        )


if __name__ == "__main__":
    main(*sys.argv[1:])
