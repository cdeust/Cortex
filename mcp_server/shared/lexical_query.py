"""One rule for word search, whatever the store: one content word is enough.

A prompt nearly always holds a word that the memory it needs does not, so a query that
requires every word stays silent. Both stores build their query here, and the words that
a memory holds are counted here, so they cannot drift apart again.

source: ADR-1149 ; ADR-1155"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from mcp_server.shared.code_tokenize import augment_content, split_identifier
from mcp_server.shared.text import STOPWORDS

# source: ADR-0485 -- a one-letter word selects nothing.
_MIN_TERM_CHARS = 2
# The English words that PostgreSQL drops from ``content_tsv`` and that STOPWORDS does
# not hold. Kept, they look like the rarest words of all: no row holds them.
# source: ADR-1149 ; PostgreSQL 16, tsearch_data/english.stop, the Snowball list
_DROPPED_BY_POSTGRESQL = frozenset(
    """above after again against am any are because been before being below between
    both did does doing don down during each few further had has having here hers
    herself himself how is itself more most myself nor off once our ours ourselves own
    same should such theirs themselves these those through too under until very was
    were where while whom why yours yourself yourselves""".split()
)
_EMPTY_WORDS = STOPWORDS | _DROPPED_BY_POSTGRESQL
_NOT_A_WORD = re.compile(r"\W+")
# What the tokenizer of SQLite's word index does: a token is a run of letters and
# digits, so the underscore separates, and these marks are dropped.
# source: https://sqlite.org/fts5.html#unicode61_tokenizer ; ext/fts5/fts5_unicode2.c,
# sqlite3Fts5UnicodeIsdiacritic
_FTS5_TOKEN = re.compile(r"[^\W_]+")
_FTS5_MARKS = re.compile("[\u0300-\u0331]")


def content_words(text: str) -> list[str]:
    """The words of ``text`` that carry meaning, once each, in order.

    postcondition: every word matches ``\\w+``, so none can carry an operator of
    FTS5 or of ``to_tsquery``.
    """
    found = (w for w in _NOT_A_WORD.split(text) if len(w) >= _MIN_TERM_CHARS)
    return list(dict.fromkeys(w for w in found if w.lower() not in _EMPTY_WORDS))


def fts5_any_word(text: str) -> str:
    """The FTS5 expression that matches a row holding one content word; "" when none."""
    return " OR ".join(
        f'"{w}"' for w in dict.fromkeys(w.lower() for w in content_words(text))
    )


def fts5_any_word_or_part(text: str) -> str:
    """``fts5_any_word``, a camelCase or snake_case word also matching by its parts."""
    terms = (
        term
        for word in content_words(text)
        for term in (word.lower(), *split_identifier(word))
        if len(term) >= _MIN_TERM_CHARS and term not in _EMPTY_WORDS
    )
    return " OR ".join(f'"{term}"' for term in dict.fromkeys(terms))


def tsquery_any_word(text: str) -> str:
    """The same rule as ``fts5_any_word``, as an argument of ``to_tsquery``."""
    return " | ".join(dict.fromkeys(w.lower() for w in content_words(text)))


def words_held(words: Iterable[str], text: str) -> set[str]:
    """Those of ``words`` that the word search of SQLite finds in a memory of ``text``.

    Whole words, without case or accents, and the parts of identifiers. PostgreSQL finds
    more, the other forms of a word; counted, they bring more noise than memories
    (ADR-1155).
    """
    written = _as_indexed(augment_content(text))
    asked = ((word, _as_indexed(word)) for word in words)
    return {word for word, tokens in asked if tokens and tokens in written}


def _as_indexed(text: str) -> str:
    """The tokens that FTS5 makes of ``text``, one space around each; "" when none."""
    bare = _FTS5_MARKS.sub("", unicodedata.normalize("NFD", text.lower()))
    return "".join(f" {token} " for token in _FTS5_TOKEN.findall(bare))
