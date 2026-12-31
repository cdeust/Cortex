"""Facts read in a repository's history, each with its source and its check.

An event is one thing the history recorded: a commit, a pull request, an issue
or a document. A fact is what one event says that is still useful: a decision,
a pitfall or a reason. A fact carries the exact words it rests on (``quote``)
and the exact words of its reason (``why``). A reason the source does not give
is ``""`` and is rendered as ``UNKNOWN_REASON``, never guessed.

The text form (``render_fact``) is what the memory store keeps. ``parse_fact``
is its inverse, so export, import and hard forget apply to facts unchanged.

source: ADR-1148"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

DECISION = "decision"
PITFALL = "pitfall"
REASON = "reason"
# source: ADR-1148 — the three kinds the owner's brief names
FACT_KINDS = (DECISION, PITFALL, REASON)

COMMIT = "commit"
PULL_REQUEST = "pr"
ISSUE = "issue"
DOCUMENT = "doc"
# source: ADR-1148 — what a repository's history is made of
EVENT_KINDS = (COMMIT, PULL_REQUEST, ISSUE, DOCUMENT)

UNKNOWN_REASON = "reason unknown"

_SPACES = re.compile(r"\s+")
_HEADER = "history-fact/1"


def squash(text: str) -> str:
    """Collapse whitespace: a quote is compared on words, not on line wraps."""
    return _SPACES.sub(" ", text or "").strip()


@dataclass(frozen=True)
class HistoryEvent:
    """One record of the history, already redacted.

    ``ref`` names it inside its kind: a full commit hash, a ticket number, or
    ``<path>@<blob hash>`` for a document version. ``date`` is ISO 8601.
    """

    kind: str
    ref: str
    date: str
    title: str
    body: str = ""
    paths: tuple[str, ...] = ()

    @property
    def source(self) -> str:
        return f"{self.kind}:{self.ref}"

    @property
    def text(self) -> str:
        return f"{self.title}\n\n{self.body}" if self.body else self.title


@dataclass(frozen=True)
class Anchor:
    """A line the source event put in a file, still there when it was read."""

    path: str
    line: str


@dataclass(frozen=True)
class HistoryFact:
    """One decision, pitfall or reason, its source and what its check reads.

    ``when`` says in which situation the fact applies; ``origin`` says who wrote
    the claim, ``rule`` or the name of the agent that read the event. Only the
    claim and ``when`` may be reworded: ``quote`` and ``why`` never are.
    """

    kind: str
    claim: str
    quote: str
    source: str
    date: str
    why: str = ""
    when: str = ""
    paths: tuple[str, ...] = ()
    anchors: tuple[Anchor, ...] = ()
    origin: str = "rule"

    def __post_init__(self) -> None:
        if self.kind not in FACT_KINDS:
            raise ValueError(f"unknown fact kind: {self.kind!r}")
        if not squash(self.claim) or not squash(self.quote):
            raise ValueError("a fact needs a claim and a verbatim quote")
        kind, _, ref = self.source.partition(":")
        if kind not in EVENT_KINDS or not ref:
            raise ValueError(f"unknown source: {self.source!r}")

    @property
    def reason(self) -> str:
        return self.why or UNKNOWN_REASON


def quoted_in(quote: str, text: str) -> bool:
    """True when ``quote`` is in ``text`` word for word, line wraps apart."""
    words = squash(quote)
    return bool(words) and words in squash(text)


def fact_is_grounded(fact: HistoryFact, event: HistoryEvent) -> bool:
    """Both the quote and the reason must be the event's own words."""
    if fact.source != event.source or not quoted_in(fact.quote, event.text):
        return False
    return not fact.why or quoted_in(fact.why, event.text)


def render_fact(fact: HistoryFact) -> str:
    """The stored text: readable first, the exact record on the last line."""
    lines = [
        f"[{fact.kind}] {squash(fact.claim)}",
        *([f"Applies when: {squash(fact.when)}"] if fact.when else []),
        f"Why: {squash(fact.reason)}",
        f"Source: {fact.source} ({fact.date[:10]}): “{squash(fact.quote)}”",
    ]
    if fact.paths:
        lines.append(f"Files: {', '.join(fact.paths)}")
    record = json.dumps(asdict(fact), ensure_ascii=False, sort_keys=True)
    return "\n".join([*lines, f"{_HEADER} {record}"])


def parse_fact(content: str) -> HistoryFact | None:
    """Inverse of ``render_fact``; None for a memory that is not such a fact."""
    last = (content or "").rstrip().rsplit("\n", 1)[-1]
    header, _, record = last.partition(" ")
    if header != _HEADER:
        return None
    raw = json.loads(record)
    raw["paths"] = tuple(raw["paths"])
    raw["anchors"] = tuple(Anchor(**anchor) for anchor in raw["anchors"])
    return HistoryFact(**raw)
