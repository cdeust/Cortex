"""Files the history changed together: "you change A, look at B".

An association rule A -> B holds when enough commits changed both, and enough
of the commits that changed A changed B too. The rule is a pitfall whose source
is the latest such commit and whose check is the count itself.

source: Zimmermann, Weissgerber, Diehl, Zeller, "Mining Version Histories to
Guide Software Changes", IEEE TSE 31(6), 2005 (support and confidence of a
co-change rule, large commits left out); ADR-1148"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import permutations

# source: Zimmermann et al. 2005, section 4: transactions with more than 30
# entities are left out, since merges and mass edits tie everything together
MAX_FILES = 30
# source: ADR-1148 — below three joint commits a pair is a coincidence that one
# more commit undoes
MIN_SUPPORT = 3
# source: Zimmermann et al. 2005, section 6: confidence 0.5 for the setting
# that warns only when more of the history agrees than disagrees
MIN_CONFIDENCE = 0.5


@dataclass(frozen=True)
class CoChange:
    """``count`` of the ``total`` commits that changed ``path`` changed ``other``."""

    path: str
    other: str
    count: int
    total: int
    last_source: str

    @property
    def confidence(self) -> float:
        return self.count / self.total


def co_changes(
    commits: Iterable[tuple[str, Sequence[str]]], alive: frozenset[str]
) -> dict[str, list[CoChange]]:
    """Rules per file, strongest first; ``commits``: (source, paths), newest first."""
    seen: Counter[str] = Counter()
    pairs: Counter[tuple[str, str]] = Counter()
    last: dict[tuple[str, str], str] = {}
    for source, paths in commits:
        if len(paths) > MAX_FILES:
            continue
        kept = [path for path in dict.fromkeys(paths) if path in alive]
        seen.update(kept)
        for pair in permutations(kept, 2):
            pairs[pair] += 1
            last.setdefault(pair, source)
    rules: dict[str, list[CoChange]] = {}
    for (path, other), count in pairs.items():
        rule = CoChange(path, other, count, seen[path], last[path, other])
        if count >= MIN_SUPPORT and rule.confidence >= MIN_CONFIDENCE:
            rules.setdefault(path, []).append(rule)
    for found in rules.values():
        found.sort(key=lambda r: (-r.confidence, -r.count, r.other))
    return rules
