"""Which facts apply to a task, best first, and when to say nothing.

A fact applies for one of two reasons only: it is about a file the task names,
or its words and the situation it describes are close enough to the task's. When
no fact passes, the answer is empty: an agent follows a memory it is given, and
one that does not apply costs more than silence (arXiv 2610.27524, "misapplied
transfer").

Closeness is the TF-IDF cosine of the task with the whole fact, plus half the
cosine with its situation. On the commits of this repository from 2026-05-15 to
2026-06-30, with the facts written before, the first fact returned at the
threshold below is about a file the commit changed 27 % of the time, against
2.5 % for a fact drawn at random (``benchmarks/history/calibrate_closeness.py``).

No model takes part: the same task on the same facts gives the same answer.

source: ADR-1148; Salton & Buckley, "Term-weighting approaches in automatic
text retrieval", Information Processing & Management 24(5), 1988"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from mcp_server.core.history_model import HistoryFact
from mcp_server.core.scoring import tokenize
from mcp_server.shared.code_tokenize import split_identifier

_PATH = re.compile(r"[\w.-]+(?:/[\w.-]+)+|\b[\w-]+\.[a-z]{1,5}\b")

# source: benchmarks/history/calibrate_closeness.py on this repository, table in
# ADR-1148 — under this closeness the answer is silence
MIN_CLOSENESS = 0.2
# source: the same table — what the situation adds to the whole text
_SITUATION_WEIGHT = 0.5
# source: Harman 1991, the S-stemmer leaves words of three letters alone
_MIN_PLURAL = 4


@dataclass(frozen=True)
class Match:
    """A fact with the evidence that it applies."""

    fact: HistoryFact
    score: float
    words: tuple[str, ...]
    paths: tuple[str, ...]


def _singular(word: str) -> str:
    """The S-stemmer: plural endings only, so identifiers keep their shape.

    source: Harman, "How Effective Is Suffixing?", JASIS 42(1), 1991, Table 1
    """
    if len(word) >= _MIN_PLURAL and word.endswith("ies") and word[-4] not in "ae":
        return word[:-3] + "y"
    if len(word) >= _MIN_PLURAL and word.endswith("es") and word[-3] not in "aeo":
        return word[:-1]
    if len(word) >= _MIN_PLURAL and word.endswith("s") and word[-2] not in "us":
        return word[:-1]
    return word


def words_of(text: str) -> list[str]:
    """Words and the parts of the identifiers in ``text``, lowercase singular."""
    found = []
    for raw in re.findall(r"\w+", text):
        parts = split_identifier(raw)
        found.append(raw.lower())
        if len(parts) > 1:
            found.extend(parts)
    return [_singular(word) for word in tokenize(" ".join(found))]


def _names(paths: Iterable[str]) -> str:
    return " ".join(path.rsplit("/", 1)[-1] for path in paths)


def _whole(fact: HistoryFact) -> str:
    text = f"{fact.when} {fact.claim} {fact.quote} {fact.why}"
    return f"{text} {_names(fact.paths)}"


def _situation(fact: HistoryFact) -> str:
    return f"{fact.when or fact.claim} {_names(fact.paths[:1])}"


def named_paths(text: str, known: Sequence[str]) -> frozenset[str]:
    """Known paths the text names, in full or by a file name that is unique."""
    names = set(_PATH.findall(text))
    by_name = Counter(path.rsplit("/", 1)[-1] for path in known)
    return frozenset(
        path
        for path in known
        if path in names
        or (path.rsplit("/", 1)[-1] in names and by_name[path.rsplit("/", 1)[-1]] == 1)
    )


def _covers(scope: str, path: str) -> bool:
    return scope == path or path.endswith("/" + scope)


class FactIndex:
    """The facts of one repository, ready to be matched against tasks."""

    def __init__(self, facts: Sequence[HistoryFact]) -> None:
        self.facts = list(facts)
        whole = [frozenset(words_of(_whole(fact))) for fact in self.facts]
        self._held = Counter(word for words in whole for word in words)
        self._square = {word: self._idf(n) ** 2 for word, n in self._held.items()}
        situations = [frozenset(words_of(_situation(fact))) for fact in self.facts]
        self._whole = [(words, self._norm(words)) for words in whole]
        self._situations = [(words, self._norm(words)) for words in situations]
        self._known = sorted({path for fact in self.facts for path in fact.paths})

    def _idf(self, held: int) -> float:
        return math.log((len(self.facts) - held + 0.5) / (held + 0.5) + 1.0)

    def _norm(self, words: Iterable[str]) -> float:
        return math.sqrt(sum(self._square.get(word, 0.0) for word in words)) or 1.0

    def _cosine(
        self, asked: frozenset[str], norm: float, other: tuple[frozenset[str], float]
    ) -> float:
        words, length = other
        shared = sum(self._square.get(word, 0.0) for word in asked & words)
        return shared / (norm * length)

    def match(
        self, task: str, files: Sequence[str] = (), closeness: float = MIN_CLOSENESS
    ) -> list[Match]:
        """Applicable facts, best first; empty when none applies."""
        asked = frozenset(word for word in words_of(task) if word in self._held)
        norm = self._norm(asked)
        targets = named_paths(task, self._known) | set(files)
        found = []
        for at, fact in enumerate(self.facts):
            on = tuple(p for p in fact.paths if any(_covers(p, t) for t in targets))
            near = self._cosine(asked, norm, self._whole[at])
            near += _SITUATION_WEIGHT * self._cosine(asked, norm, self._situations[at])
            if not on and near < closeness:
                continue
            score = near + (len(on) / len(fact.paths) if on else 0.0)
            shared = tuple(sorted(asked & self._whole[at][0]))
            found.append(Match(fact, score, shared, on))
        # Newest first among equals: a later fact has seen more of the code.
        found.sort(key=lambda m: (m.score, m.fact.date, m.fact.source), reverse=True)
        return found
