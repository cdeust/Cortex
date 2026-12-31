"""Read decisions, pitfalls and reasons in one event, by rule, without a model.

Every claim and every reason is a sentence of the event, word for word. When no
sentence gives a reason, the reason stays empty: it is rendered "reason
unknown" and never guessed.

- a commit that reverts another one is a decision: the reverted way was dropped;
- a commit that fixes something is a pitfall: its title is the claim;
- a decision record (``## Decision``) is a decision, its reason the ``Context``;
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

# Explicit causal connectives.
# source: Prasad et al., "The Penn Discourse TreeBank 2.0", LREC 2008, class
# CONTINGENCY.Cause; `root cause`, `otherwise` and `which meant` added by ADR-1148
_CAUSE = re.compile(
    r"\b(?:because|since|caused by|root cause|due to|otherwise|so that|"
    r"as a result|which (?:meant|means|broke|breaks|made|makes)|led to|"
    r"leading to|the reason|why:)\b",
    re.IGNORECASE,
)
# Words with which a commit states a choice or a prohibition. source: ADR-1148
_CHOICE = re.compile(
    r"\b(?:instead of|rather than|decided|decision:|we (?:chose|keep|use)|"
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
_CONVENTIONAL = re.compile(r"^\s*[a-z]+(?:\([^)]*\))?!?:\s*", re.IGNORECASE)
_TICKET_TAIL = re.compile(r"\s*(?:\(#\d+\)\s*)+$")

# A sentence outside these bounds is not kept as a claim.
# source: measured 2026-12-31 on this repository cut at 2026-06-30 (9 545
# sentences of 830 events): 10 % are under 30 characters and 1 % over 400;
# ADR-1148
_MIN_CHARS = 30
_MAX_CHARS = 400
# source: ADR-1148 — facts one event may give before the rest is noise
_MAX_PER_EVENT = 3


def is_fix(event: HistoryEvent) -> bool:
    """True when the event itself says it repairs something."""
    return bool(_FIX_TITLE.match(event.title)) or (
        event.kind == ISSUE and bool(_BUG_LABELS.search(event.body))
    )


def is_revert(event: HistoryEvent) -> bool:
    return event.kind == COMMIT and bool(_REVERT_TITLE.match(event.title))


def _usable(sentence: str) -> bool:
    return _MIN_CHARS <= len(sentence) <= _MAX_CHARS


def _first(pattern: re.Pattern[str], found: list[str]) -> str:
    return next((s for s in found if _usable(s) and pattern.search(s)), "")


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
    found = sentences(event.body)
    why = _first(_CAUSE, found)
    quote = next((s for s in found if _usable(s)), "") or event.title
    return [_fact(event, kind, short_title(event.title), quote=quote, why=why)]


def _from_record(event: HistoryEvent) -> list[HistoryFact]:
    """A decision record: its decision, and its context as the reason."""
    decided = [s for s in sentences(section(event.body, ("decision",))) if _usable(s)]
    if not decided:
        return []
    context = [s for s in sentences(section(event.body, ("context",))) if _usable(s)]
    why = _first(_CAUSE, context) or (context[0] if context else "")
    return [
        _fact(event, DECISION, event.title or decided[0], quote=decided[0], why=why),
        *(_fact(event, DECISION, s, why=why) for s in decided[1:_MAX_PER_EVENT]),
    ]


def _from_sentences(event: HistoryEvent) -> list[HistoryFact]:
    """Choices, each with the cause it or its neighbour states; then causes."""
    found = sentences(event.body)
    facts: list[HistoryFact] = []
    for index, sentence in enumerate(found):
        if not _usable(sentence):
            continue
        if _CHOICE.search(sentence):
            near = [sentence, *found[index + 1 : index + 2]]
            facts.append(_fact(event, DECISION, sentence, why=_first(_CAUSE, near)))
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
