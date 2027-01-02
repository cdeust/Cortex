"""The whole archive of a repository, cut so that every sentence of it can be found.

A fact is what a rule or an agent kept of an event. An archive keeps everything: a
decision nobody recognised as one is still there, in the words of its author. Of 911
decisions that independent readers took from a year of six repositories, the facts by
rule hold a part and the archive holds them all (ADR-1160).

An event is cut into passages, each a run of its own words, so that what is found can be
quoted and its check can run again. Events that say the same thing (a commit, the merge
that brought it, its pull request) are told once, the others named under the first.

source: ADR-1160"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from itertools import zip_longest
from typing import Any

from mcp_server.core.history_extract import short_title
from mcp_server.core.history_model import COMMIT, DOCUMENT, HistoryEvent, squash

# source: ADR-1160 -- a choice: a paragraph of a commit message is shorter, and two or
# three paragraphs still fit in what an agent reads at a glance
PASSAGE_WORDS = 90
# Digits kept of the name git gives a commit or a file: whole, next to the word
# "sourcegraph", it has the shape of one of their tokens and the gate replaces it. Two
# of a million objects share 16 digits with probability 3e-8.
# source: ADR-1160 -- git opens an object by any leading part that is unique
REF_DIGITS = 16
_PARAGRAPH = re.compile(r"\n\s*\n")
# What git and GitHub write when a branch is merged: the title that says something is
# the first line below. source: git-merge(1); docs.github.com, "About merge methods"
_MERGE_TITLE = re.compile(r"^Merge (?:pull request|(?:remote-tracking )?branch)\b")


@dataclass(frozen=True)
class Bounds:
    """Which events are asked for. Dates are ISO 8601; ``until`` itself is left out."""

    since: str = ""
    until: str = ""
    path: str = ""

    def admits(self, event: HistoryEvent) -> bool:
        if self.since and event.date < self.since:
            return False
        if self.until and event.date >= self.until:
            return False
        return not self.path or any(self.path in path for path in event.paths)


def to_record(event: HistoryEvent) -> dict[str, Any]:
    """The event as it is stored, under a shortened name."""
    ref = event.ref
    if event.kind == COMMIT:
        ref = ref[:REF_DIGITS]
    elif event.kind == DOCUMENT:
        path, _, blob = ref.rpartition("@")
        ref = f"{path}@{blob[:REF_DIGITS]}"
    return {**asdict(event), "ref": ref}


def from_records(
    records: Iterable[Mapping[str, Any]], commits: Iterable[str]
) -> list[HistoryEvent]:
    """The events; a commit has its whole name again when it is one of ``commits``."""
    whole = {sha[:REF_DIGITS]: sha for sha in commits}
    return [
        HistoryEvent(
            **{
                **record,
                "ref": whole.get(record["ref"], record["ref"]),
                "paths": tuple(record["paths"]),
            }
        )
        for record in records
    ]


def _pieces(paragraph: str) -> list[str]:
    """The paragraph, cut only when it is longer than two passages."""
    words = squash(paragraph).split(" ")
    step = 2 * PASSAGE_WORDS
    return [" ".join(words[at : at + step]) for at in range(0, len(words), step)]


def passages(event: HistoryEvent) -> list[str]:
    """The body in order, whole: no word of it is left out.

    An event without a body gives one empty passage: its title is all it says."""
    found: list[str] = []
    size = 0
    for piece in (p for par in _PARAGRAPH.split(event.body) for p in _pieces(par) if p):
        words = piece.count(" ") + 1
        if found and size + words <= PASSAGE_WORDS:
            found[-1] = f"{found[-1]} {piece}"
            size += words
        else:
            found.append(piece)
            size = words
    return found or [""]


def passage_text(event: HistoryEvent, text: str) -> str:
    """What a passage is read with to know what it means."""
    return f"{event.title}\n{text}"


def in_turn(first: Sequence[int], second: Sequence[int]) -> list[int]:
    """One of each in turn, each once: an order that is good for one question and poor
    for another is never more than twice as far down as in its own list."""
    pairs = zip_longest(first, second)
    return list(dict.fromkeys(n for pair in pairs for n in pair if n is not None))


def said_title(event: HistoryEvent) -> str:
    """The title a person wrote: below the line git writes for a merge."""
    if not _MERGE_TITLE.match(event.title):
        return event.title
    return next((line for line in event.body.split("\n") if line.strip()), event.title)


def _matter(event: HistoryEvent) -> str:
    """The title without its prefix, its ticket number and its case."""
    return squash(short_title(said_title(event))).lower()


def _tells(event: HistoryEvent) -> str:
    """What the event says besides its title, on one line."""
    _, _, below = squash(event.body).partition(squash(said_title(event)))
    return squash(below) if event.title != said_title(event) else squash(event.body)


def told_once(
    order: Iterable[int], events: Sequence[HistoryEvent]
) -> list[tuple[int, list[int]]]:
    """Each event of ``order``, with the later ones that say nothing more: the same
    title, and a text that stands whole in the text of the first, or holds it.

    Two updates of the same packages carry one title and say different things: they stay
    apart."""
    groups: dict[str, list[tuple[int, str, list[int]]]] = {}
    found: list[tuple[int, list[int]]] = []
    for number in order:
        told = _tells(events[number])
        known = groups.setdefault(_matter(events[number]), [])
        for _first, text, others in known:
            if told in text or text in told:
                others.append(number)
                break
        else:
            others = []
            known.append((number, told, others))
            found.append((number, others))
    return found


def in_time(events: Sequence[HistoryEvent], bounds: Bounds) -> list[int]:
    """The place of every event within the bounds, oldest first."""
    inside = [n for n, event in enumerate(events) if bounds.admits(event)]
    return sorted(inside, key=lambda n: events[n].date)
