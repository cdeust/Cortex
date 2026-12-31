"""The check of a history fact, run again each time before the fact is used.

Provenance grading (ADR-0231) says a reference exists. This says more: the
source still opens and still holds the quoted words, the files the fact is
about still exist, a line the source wrote is still in the code, a document
still says it today, and nothing later reverted the source. Only a fact that
passes is handed to an agent.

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
# The lines the source wrote, or the words of the document, were rewritten since.
CHANGED = "changed"
# None of the files the fact is about exists any more.
GONE = "gone"
# A later commit reverted the source.
SUPERSEDED = "superseded"
# The source does not open, or no longer holds the quoted words.
BROKEN = "broken"

# source: ADR-1148 — what may reach an agent; the rest is withheld and counted
USABLE = frozenset({HOLDS, SOURCE_ONLY})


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


def check_fact(fact: HistoryFact, observed: Observation) -> CheckResult:
    """The first condition that fails names the status, worst first."""
    if observed.event is None:
        return CheckResult(BROKEN, f"{fact.source} does not open")
    if not fact_is_grounded(fact, observed.event):
        return CheckResult(BROKEN, f"the quoted words are not in {fact.source}")
    if observed.replaced_by:
        return CheckResult(SUPERSEDED, f"replaced by {observed.replaced_by}")
    if fact.paths and not observed.existing_paths.intersection(fact.paths):
        return CheckResult(GONE, f"no longer in the tree: {', '.join(fact.paths)}")
    if observed.today is not None:
        path = observed.today.paths[0]
        if fact_is_grounded(fact, observed.today):
            return CheckResult(HOLDS, f"still in {path}")
        return CheckResult(CHANGED, f"rewritten since: {path}")
    if not fact.anchors:
        return CheckResult(SOURCE_ONLY, f"quote found in {fact.source}")
    standing = [a for a in fact.anchors if _anchor_stands(a, observed)]
    if not standing:
        return CheckResult(CHANGED, f"rewritten since: {fact.anchors[0].path}")
    return CheckResult(HOLDS, f"still in {standing[0].path}: {standing[0].line}")
