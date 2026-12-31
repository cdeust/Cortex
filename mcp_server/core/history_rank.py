"""Which facts apply to a task, best first, and when to say nothing.

A fact applies for one of two reasons only: it is about a file the task names,
or its words and the situation it describes are close enough to the task's. When
no fact passes, the answer is empty: an agent follows a memory it is given, and
one that does not apply costs more than silence (arXiv 2610.27524, "misapplied
transfer").

Closeness is the TF-IDF cosine of the task with the whole fact, plus half the
cosine with its situation. On the commits of this repository from 2026-05-15 to
2026-06-30, with the facts written before, the first fact returned at the
threshold below is about a file the commit changed 26 % of the time, against
2.5 % for a fact drawn at random (``benchmarks/history/calibrate_closeness.py``).

No model takes part: the same task on the same facts gives the same answer.

source: ADR-1148 ; Salton & Buckley, "Term-weighting approaches in automatic
text retrieval", Information Processing & Management 24(5), 1988, for the cosine
of term weights; the weight of a word is the ``idf`` of Lucene's BM25Similarity,
and a word counts once however often a text repeats it"""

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
MIN_CLOSENESS = 0.15
# source: ADR-1148 — the same bound for the facts of a file that is opened, which
# the file already ties to the task. On 79 repairs before 2026-05-10 it shows the
# five causes that no bound at all shows, with 21 facts instead of 52; at 0.10 one
# is lost (benchmarks/history/run_shown.py)
FILE_CLOSENESS = 0.08
# source: ADR-1148 — a choice: one shared word is a coincidence ("team"). Asked
# with the titles of the same commits (2026-12-31), it silences 7 of the 121 first
# facts, all 7 wrong
_MIN_SHARED = 2
# source: ADR-1148 — a choice, what the situation adds to the whole text. Set to
# 0, 0.25, 0.5 and 1, the same script answers 34, 73, 100 and 158 of 193 commits
# and the first fact is right 24, 29, 26 and 23 % of the time (2026-12-31)
_SITUATION_WEIGHT = 0.5
# source: ADR-1148 — a word of three letters in "s" is seldom a plural ("gas")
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

    source: Harman, "How Effective Is Suffixing?", JASIS 42(1), 1991: three
    rules, "ies", "es" and "s"; the last two both drop the "s", so one line does
    """
    if len(word) < _MIN_PLURAL:
        return word
    if word.endswith("ies") and not word.endswith(("aies", "eies")):
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith(("us", "ss")):
        return word[:-1]
    return word


def words_of(text: str) -> list[str]:
    """Words and the parts of the identifiers in ``text``, lowercase singular."""
    found = []
    for raw in re.findall(r"\w+", text):
        parts = split_identifier(raw)
        found.append(raw)
        if len(parts) > 1:
            found.extend(parts)
    return [_singular(word) for word in tokenize(" ".join(found))]


def _file_name(path: str) -> str:
    return path.split("/")[-1]


def _names(paths: Iterable[str]) -> str:
    return " ".join(_file_name(path) for path in paths)


def _whole(fact: HistoryFact) -> str:
    text = f"{fact.when} {fact.claim} {fact.quote} {fact.why}"
    return f"{text} {_names(fact.paths)}"


def _situation(fact: HistoryFact) -> str:
    return f"{fact.when or fact.claim} {_names(fact.paths[:1])}"


def named_paths(text: str, known: Sequence[str]) -> frozenset[str]:
    """Known paths the text names, in full or by a file name that is unique."""
    names = set(_PATH.findall(text))
    by_name = Counter(_file_name(path) for path in known)
    return frozenset(
        path
        for path in known
        if path in names
        or (_file_name(path) in names and by_name[_file_name(path)] == 1)
    )


def facts_on(facts: Iterable[HistoryFact], path: str) -> list[HistoryFact]:
    """The facts about one file, named from the root of the repository."""
    return [fact for fact in facts if path in fact.paths]


class FactIndex:
    """The facts of one repository, ready to be matched against tasks."""

    def __init__(self, facts: Sequence[HistoryFact]) -> None:
        self.facts = list(facts)
        whole = [frozenset(words_of(_whole(fact))) for fact in self.facts]
        self._held = Counter(word for words in whole for word in words)
        self._square = {word: self._idf(n) ** 2 for word, n in self._held.items()}
        # A word no fact holds counts as the rarest: a task about something else
        # is far from every fact even when it shares a common word with one.
        self._unheld = self._idf(0) ** 2
        situations = [frozenset(words_of(_situation(fact))) for fact in self.facts]
        self._whole = [(words, self._norm(words)) for words in whole]
        self._situations = [(words, self._norm(words)) for words in situations]
        self._known = sorted({path for fact in self.facts for path in fact.paths})
        # Two texts that name a `.py` file have no word in common for that.
        self._extensions = {path.split(".")[-1].lower() for path in self._known}

    def _idf(self, held: int) -> float:
        return math.log((len(self.facts) - held + 0.5) / (held + 0.5) + 1.0)

    def _norm(self, words: Iterable[str]) -> float:
        # `fsum` is exact: the order of a set changes from one process to the next,
        # and shows in the last digits of `sum` before Python 3.12.
        squares = (self._square.get(word, self._unheld) for word in words)
        return math.sqrt(math.fsum(squares))

    def _cosine(
        self, asked: frozenset[str], norm: float, other: tuple[frozenset[str], float]
    ) -> float:
        words, length = other
        shared = asked & words
        if not shared:
            return 0.0
        return math.fsum(self._square[word] for word in shared) / (norm * length)

    def match(
        self, task: str, files: Sequence[str] = (), closeness: float = MIN_CLOSENESS
    ) -> list[Match]:
        """Applicable facts, best first; empty when none applies.

        ``files`` are named from the root of the repository."""
        asked = frozenset(words_of(task))
        norm = self._norm(asked)
        targets = named_paths(task, self._known) | set(files)
        found = []
        for at, fact in enumerate(self.facts):
            on = tuple(path for path in fact.paths if path in targets)
            near = self._cosine(asked, norm, self._whole[at])
            near += _SITUATION_WEIGHT * self._cosine(asked, norm, self._situations[at])
            shared = tuple(sorted(asked & self._whole[at][0]))
            telling = sum(word not in self._extensions for word in shared)
            if not on and (near < closeness or telling < _MIN_SHARED):
                continue
            score = near + (len(on) / len(fact.paths) if on else 0.0)
            found.append(Match(fact, score, shared, on))
        # Newest first among equals: a later fact has seen more of the code.
        found.sort(key=lambda m: (m.score, m.fact.date, m.fact.source), reverse=True)
        return found
