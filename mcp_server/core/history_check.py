"""The check of a history fact, run again each time before the fact is used.

Provenance grading (ADR-0231) says a reference exists. This says more: the
source still opens and still holds the quoted words, the files the fact is
about still exist, a document still says it today, and nothing later reverted the
source. A fact that fails one of these is not handed to an agent. A source that
removed the files itself is the exception: their absence is what it says.

A fact whose lines were rewritten since is handed over with a warning: of 57 read
again on this repository, 37 still held, 9 no longer did and 11 could not be told
(``benchmarks/history/still_true.py``).

Pure: the caller observes the repository, this module decides.

source: ADR-1148"""

from __future__ import annotations

from dataclasses import dataclass, field

from mcp_server.core.history_model import (
    Anchor,
    HistoryEvent,
    HistoryFact,
    fact_is_grounded,
    squash,
)

# Everything the fact rests on is still true in this working tree.
HOLDS = "holds"
# The words are in the source, but no line of code ties the fact to this tree.
SOURCE_ONLY = "source_only"
# The lines the source wrote were rewritten since: the rule may still hold.
CHANGED = "changed"
# The document no longer says it.
DROPPED = "dropped"
# None of the files the fact is about exists any more.
GONE = "gone"
# A later commit reverted the source.
SUPERSEDED = "superseded"
# The source does not open, or no longer holds the quoted words.
BROKEN = "broken"

# source: ADR-1148 — what may reach an agent; the rest is withheld and counted
USABLE = frozenset({HOLDS, SOURCE_ONLY, CHANGED})


@dataclass(frozen=True)
class Observation:
    """What the repository answered when it was asked about one fact.

    ``event`` is the source as it was read, ``today`` the same document as it is
    in the working tree; ``None`` for a commit or a ticket.
    """

    event: HistoryEvent | None
    today: HistoryEvent | None = None
    existing_paths: frozenset[str] = frozenset()
    file_lines: dict[str, frozenset[str]] = field(default_factory=dict)
    removed_paths: frozenset[str] = frozenset()  # by the source itself
    replaced_by: str = ""


@dataclass(frozen=True)
class CheckResult:
    status: str
    detail: str

    @property
    def usable(self) -> bool:
        return self.status in USABLE


def _anchor_stands(anchor: Anchor, observed: Observation) -> bool:
    return squash(anchor.line) in observed.file_lines.get(anchor.path, frozenset())


def _check_paths(fact: HistoryFact, observed: Observation) -> CheckResult | None:
    """What the presence of the fact's files says; None when it settles nothing."""
    removed = observed.removed_paths.intersection(fact.paths)
    back = sorted(removed & observed.existing_paths)
    if back:
        detail = f"may be outdated: its source removed {back[0]}, which is back"
        return CheckResult(CHANGED, detail)
    if not fact.paths or observed.existing_paths.intersection(fact.paths):
        return None
    names = ", ".join(fact.paths)
    if removed.issuperset(fact.paths):
        return CheckResult(HOLDS, f"its source removed {names}, still absent")
    return CheckResult(GONE, f"no longer in the tree: {names}")


def check_fact(fact: HistoryFact, observed: Observation) -> CheckResult:
    """The first condition that fails names the status, worst first."""
    if observed.event is None:
        return CheckResult(BROKEN, f"{fact.source} does not open")
    if not fact_is_grounded(fact, observed.event):
        return CheckResult(BROKEN, f"the quoted words are not in {fact.source}")
    if observed.replaced_by:
        return CheckResult(SUPERSEDED, f"replaced by {observed.replaced_by}")
    told = _check_paths(fact, observed)
    if told is not None:
        return told
    if observed.today is not None:
        path = observed.today.paths[0]
        if fact_is_grounded(fact, observed.today):
            return CheckResult(HOLDS, f"still in {path}")
        return CheckResult(DROPPED, f"no longer said in {path}")
    if not fact.anchors:
        return CheckResult(SOURCE_ONLY, f"quote found in {fact.source}")
    standing = [a for a in fact.anchors if _anchor_stands(a, observed)]
    if not standing:
        path = fact.anchors[0].path
        detail = f"may be outdated: the line it wrote in {path} was rewritten"
        return CheckResult(CHANGED, detail)
    return CheckResult(HOLDS, f"still in {standing[0].path}: {standing[0].line}")
