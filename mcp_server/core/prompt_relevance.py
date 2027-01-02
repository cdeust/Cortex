"""Which memories are close enough to a prompt to be shown, and when none is.

The closeness of a memory is the share of the prompt's weight that it holds: each
content word weighs its squared ``idf``, so a rare word counts far more than a common
one. A text longer than the others is discounted, as BM25 does, or a changelog would
be close to everything. The words that a memory holds are counted by one rule on both
stores (ADR-1155). Under the floor the answer is empty: a memory that does not
apply costs an agent more than silence (arXiv 2610.27524).

No model takes part: the same prompt on the same store gives the same answer.

source: ADR-1149 ; Robertson & Zaragoza, "The Probabilistic Relevance Framework: BM25
and Beyond", Foundations and Trends in Information Retrieval 3(4), 2009, for the idf
and the discount of length"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from mcp_server.shared.lexical_query import words_held

# source: ADR-1149 -- chosen on 50 questions kept apart from the results: from 0.4 to
# 0.5, the right memory is shown for 36 instead of 40, and another project shows
# something for 9 instead of 14
_FLOOR = 0.5
# source: ADR-1149 -- one shared word is a coincidence, unless the prompt has only one
_MIN_SHARED = 2
# source: Robertson & Zaragoza 2009, section 3.5 -- b between 0.5 and 0.8 is good in
# many cases; 0.75 is the default of Lucene's BM25Similarity
_LENGTH_DISCOUNT = 0.75
# source: ADR-1149 -- the memories read for one prompt; a choice. On 67,000 memories of
# one project, reading every one that holds any word takes up to 5 s on PostgreSQL
_MOST_READ = 1000


def words_to_search(held: Mapping[str, int]) -> list[str]:
    """The rarest words of the prompt, as many as keep the memories read under a bound.

    They decide the closeness; a common word is weighed but not searched. At least one
    word when any is held, and [] when none is: no memory can be close.
    """
    found: list[str] = []
    read = 0
    for word in sorted((w for w, n in held.items() if n), key=lambda w: (held[w], w)):
        read += held[word]
        if found and read > _MOST_READ:
            break
        found.append(word)
    return found


def closest(held: Mapping[str, int], total: int, texts: Sequence[str]) -> list[int]:
    """The places in ``texts`` of the memories to show, closest first; [] for silence.

    ``held``: each content word of the prompt, lowercase, to the number of memories of
    the project that hold it. ``total``: the memories of the project. ``texts``: the
    candidates.
    """
    weight = {word: _idf(count, total) ** 2 for word, count in held.items()}
    whole = math.fsum(weight.values())
    if not whole or not texts:
        return []
    average = sum(map(len, texts)) / len(texts)
    needed = min(_MIN_SHARED, len(weight))
    found = []
    for place, text in enumerate(texts):
        shared = words_held(weight, text)
        if len(shared) < needed:
            continue
        longer = 1 - _LENGTH_DISCOUNT + _LENGTH_DISCOUNT * len(text) / average
        # `fsum` is exact: the order of a set changes from one process to the next.
        near = math.fsum(weight[word] for word in shared) / whole / longer
        if near >= _FLOOR:
            found.append((-near, place))
    return [place for _, place in sorted(found)]


def _idf(held: int, total: int) -> float:
    # A word that no memory holds may still be common: nothing here tells. Weighed as a
    # word held once, it does not silence a small store. source: ADR-1149
    held = max(held, 1)
    return math.log((total - held + 0.5) / (held + 0.5) + 1.0)
