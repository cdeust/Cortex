"""Read decisions, pitfalls and reasons in one event, by rule, without a model.

Every claim and every reason is a sentence of the event, word for word. When no
sentence gives a reason, the reason stays empty: it is rendered "reason
unknown" and never guessed. A cause stated far from the claim is usually the
cause of something else, so it is taken only when the author calls it the root
cause.

- a commit that reverts another one is a decision: the reverted way was dropped;
- a commit that fixes something is a pitfall: its title is the claim;
- a decision record (``## Decision``) is a decision, its reason the sentence of
  its ``Context`` that states a cause;
- in any other event, a sentence that states a choice is a decision, and a
  sentence that states a cause is a reason.

source: ADR-1148"""

from __future__ import annotations

import re

from mcp_server.core.history_model import (
    COMMIT,
    DECISION,
    DOCUMENT,
    ISSUE,
    PITFALL,
    REASON,
    HistoryEvent,
    HistoryFact,
)
from mcp_server.core.history_text import section, sentences

# Explicit causal connectives. `since` and `otherwise` have another use ("dead
# since it was written", "exits otherwise"): they count only where a clause
# starts, and `since` not before a date or a version. source: ADR-1148
_CAUSE = re.compile(
    r"\b(?:because|caused by|root cause|due to|so that|as a result|"
    r"which (?:meant|means|broke|breaks|made|makes)|led to|leading to|"
    r"the reason (?:is|was|for|why))\b|\bwhy:|"
    r"(?:^\W*|[,;:(—–]\s*)(?:otherwise\b(?!\s*[.;)])|since\b(?!\s+(?:[v#]?\d|then|"
    r"last|the (?:last|first)|version|release|"
    r"(?:jan|feb|mar|apr|may|june|july|aug|sep|oct|nov|dec)[a-z]*\s+\d)))",
    re.IGNORECASE,
)
# With these words an author says outright that a sentence is the reason.
_NAMED_CAUSE = re.compile(r"\broot cause\b|\bwhy:", re.IGNORECASE)
# Words with which a commit states a choice or a prohibition. source: ADR-1148
_CHOICE = re.compile(
    r"\bdecision:|\b(?:instead of|rather than|decided|we (?:chose|keep|use)|"
    r"must (?:not|never|stay|be)|never|do not|don't|no longer|on purpose|"
    r"deliberate(?:ly)?|by design|intentional(?:ly)?|trade-?off|"
    r"out of scope|not supported)\b",
    re.IGNORECASE,
)
_REVERT_TITLE = re.compile(r"^\s*(?:revert\b|back(?:ed|ing)? out\b)", re.IGNORECASE)
# source: conventionalcommits.org 1.0.0 (`fix`), GitHub docs "Linking a pull
# request to an issue" (`fixes`, `closes`, `resolves` keywords)
_FIX_TITLE = re.compile(
    r"^\s*(?:\[?\w+\]?\s*)?(?:fix(?:e[sd])?|bug(?:fix)?|hotfix|resolve[sd]?|security)\b",
    re.IGNORECASE,
)
_BUG_LABELS = re.compile(r"^labels:.*\b(?:bug|regression|incident)\b", re.I | re.M)
_LABELS = re.compile(r"^labels:.*$", re.I | re.M)
_CONVENTIONAL = re.compile(r"^\s*[a-z]+(?:\([^)]*\))?!?:\s*", re.IGNORECASE)
_TICKET_TAIL = re.compile(r"\s*(?:\(#\d+\)\s*)+$")

# A sentence outside these bounds is not kept as a claim.
# source: measured 2026-12-31 on this repository cut at 2026-06-30: of the 9 544
# sentences of its 830 events, 10 % are shorter; ADR-1148
_MIN_CHARS = 30
# source: the same count — 1 % are longer; ADR-1148
_MAX_CHARS = 400
# source: ADR-1148 — facts one event may give before the rest is noise
_MAX_PER_EVENT = 3
# source: read one by one 2026-12-31 on this repository, 28 fixes drawn at random:
# a cause among the first three sentences was the fix's own 13 times in 14, one
# further on 5 times in 14; ADR-1148
_NEAR = 3


def is_fix(event: HistoryEvent) -> bool:
    """True when the event itself says it repairs something."""
    return bool(_FIX_TITLE.match(event.title)) or (
        event.kind == ISSUE and bool(_BUG_LABELS.search(event.body))
    )


def is_revert(event: HistoryEvent) -> bool:
    return event.kind == COMMIT and bool(_REVERT_TITLE.match(event.title))


def _said(event: HistoryEvent) -> list[str]:
    """The sentences somebody wrote: a ticket's label line is nobody's words."""
    if event.kind in (COMMIT, DOCUMENT):
        return sentences(event.body)
    return sentences(_LABELS.sub("", event.body, count=1))


def _usable(sentence: str) -> bool:
    return _MIN_CHARS <= len(sentence) <= _MAX_CHARS


def _first(pattern: re.Pattern[str], found: list[str]) -> str:
    return next((s for s in found if _usable(s) and pattern.search(s)), "")


def _cause(near: list[str], others: list[str]) -> str:
    """The cause stated in ``near``, else a sentence of ``others`` named as one."""
    return _first(_CAUSE, near) or _first(_NAMED_CAUSE, others)


def short_title(title: str) -> str:
    """The title without its ``fix(scope):`` prefix and ``(#12)`` tail."""
    return _TICKET_TAIL.sub("", _CONVENTIONAL.sub("", title)).strip() or title


def _fact(event: HistoryEvent, kind: str, claim: str, **more: str) -> HistoryFact:
    return HistoryFact(
        kind=kind,
        claim=claim,
        quote=more.get("quote") or claim,
        why=more.get("why", ""),
        source=event.source,
        date=event.date,
        paths=event.paths,
    )


def _from_titled(event: HistoryEvent, kind: str) -> list[HistoryFact]:
    """One fact whose claim is the event's title and whose reason is a cause."""
    found = _said(event)
    why = _cause(found[:_NEAR], found)
    quote = next((s for s in found if _usable(s)), "") or event.title
    return [_fact(event, kind, short_title(event.title), quote=quote, why=why)]


def _from_record(event: HistoryEvent) -> list[HistoryFact]:
    """A decision record: its decision, and the cause its context states."""
    decided = [s for s in sentences(section(event.body, ("decision",))) if _usable(s)]
    if not decided:
        return []
    context = [s for s in sentences(section(event.body, ("context",))) if _usable(s)]
    why = _first(_CAUSE, context)
    return [
        _fact(event, DECISION, event.title or decided[0], quote=decided[0], why=why),
        *(_fact(event, DECISION, s, why=why) for s in decided[1:_MAX_PER_EVENT]),
    ]


def _from_sentences(event: HistoryEvent) -> list[HistoryFact]:
    """Choices, each with the cause it states or its neighbour names; causes."""
    found = _said(event)
    facts: list[HistoryFact] = []
    for index, sentence in enumerate(found):
        if not _usable(sentence):
            continue
        if _CHOICE.search(sentence):
            why = _cause([sentence], found[index + 1 : index + 2])
            facts.append(_fact(event, DECISION, sentence, why=why))
        elif _CAUSE.search(sentence):
            facts.append(_fact(event, REASON, sentence, why=sentence))
    return facts[:_MAX_PER_EVENT]


def extract_facts(event: HistoryEvent) -> list[HistoryFact]:
    """Every fact the rules find in ``event``; an empty list when none."""
    if is_revert(event):
        return _from_titled(event, DECISION)
    if event.kind == DOCUMENT:
        return _from_record(event) or _from_sentences(event)
    if is_fix(event):
        rest = [f for f in _from_sentences(event) if f.kind == DECISION]
        return [*_from_titled(event, PITFALL), *rest[: _MAX_PER_EVENT - 1]]
    return _from_sentences(event)
