"""One rule for word search, whatever the store: one content word is enough.

A prompt nearly always holds a word that the memory it needs does not, so a query that
requires every word stays silent. Both stores build their query here, so they cannot
drift apart again.

source: ADR-1149"""

from __future__ import annotations

import re

from mcp_server.shared.code_tokenize import split_identifier
from mcp_server.shared.text import STOPWORDS

# source: ADR-0485 -- a one-letter word selects nothing.
_MIN_TERM_CHARS = 2
_NOT_A_WORD = re.compile(r"\W+")


def content_words(text: str) -> list[str]:
    """The words of ``text`` that carry meaning, once each, in order.

    postcondition: every word matches ``\\w+``, so none can carry an operator of
    FTS5 or of ``to_tsquery``.
    """
    found = (w for w in _NOT_A_WORD.split(text) if len(w) >= _MIN_TERM_CHARS)
    return list(dict.fromkeys(w for w in found if w.lower() not in STOPWORDS))


def fts5_any_word(text: str) -> str:
    """The FTS5 expression that matches a row holding one content word; "" when none."""
    return " OR ".join(
        f'"{w}"' for w in dict.fromkeys(w.lower() for w in content_words(text))
    )


def fts5_any_word_or_part(text: str) -> str:
    """``fts5_any_word``, a camelCase or snake_case word also matching by its parts."""
    terms: dict[str, None] = {}
    for word in content_words(text):
        for term in (word.lower(), *split_identifier(word)):
            if len(term) >= _MIN_TERM_CHARS and term not in STOPWORDS:
                terms[term] = None
    return " OR ".join(f'"{term}"' for term in terms)


def tsquery_any_word(text: str) -> str:
    """The same rule as ``fts5_any_word``, as an argument of ``to_tsquery``."""
    return " | ".join(dict.fromkeys(w.lower() for w in content_words(text)))
