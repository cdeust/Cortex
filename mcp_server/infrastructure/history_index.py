"""Word search over the passages of an archive, in the memory of this process.

SQLite's own full-text index (FTS5) with its Porter stemmer: "escaped" finds "escape".
Nothing is written to disk, whatever store Cortex uses, and no model takes part: the
same words on the same archive give the same order.

source: ADR-1160 ; https://www.sqlite.org/fts5.html (bm25, porter tokenizer, snippet)"""

from __future__ import annotations

from collections.abc import Iterable

from mcp_server.infrastructure.db_connect import sqlite_connect
from mcp_server.shared.code_tokenize import augment_content
from mcp_server.shared.lexical_query import fts5_any_word_or_part

# A word of the title counts three times one of the body.
# source: ADR-1160 -- measured on 648 questions of five repositories, 2027-01-02
_SEARCH = (
    "SELECT event, body, snippet(passage, 1, '', '', '', ?) FROM passage "
    "WHERE passage MATCH ? ORDER BY bm25(passage, 3.0, 1.0, 1.0), rowid"
)
# source: ADR-1160 -- a choice: words of the extract shown for a passage; FTS5 takes 64
# at most
_EXTRACT_WORDS = 40


def _parts(title: str, text: str) -> str:
    """The words inside the identifiers: `retry_upload` is found by "upload"."""
    whole = f"{title} {text}"
    return augment_content(whole)[len(whole) :]


def _whole_words(text: str, extract: str) -> str:
    """The extract, widened to the spaces around it: the index cuts `can't` in two."""
    at = text.find(extract)
    start = text.rfind(" ", 0, at) + 1
    end = text.find(" ", at + len(extract))
    return text[start:] if end < 0 else text[start:end]


class PassageIndex:
    """Passages, each a number that names its event, a title and a text."""

    def __init__(self, passages: Iterable[tuple[int, str, str]]) -> None:
        # The server answers on one thread and may have built this on another.
        self._db = sqlite_connect(":memory:", check_same_thread=False)
        self._db.execute(
            "CREATE VIRTUAL TABLE passage USING fts5("
            "title, body, parts, event UNINDEXED, tokenize='porter unicode61')"
        )
        self._db.executemany(
            "INSERT INTO passage VALUES (?, ?, ?, ?)",
            (
                (title, text, _parts(title, text), event)
                for event, title, text in passages
            ),
        )

    def search(self, words: str) -> list[tuple[int, str]]:
        """Every event that holds one of the words, closest first, each with an extract
        of its closest passage: a run of its words, as they stand."""
        match = fts5_any_word_or_part(words)
        if not match:
            return []
        rows = self._db.execute(_SEARCH, (_EXTRACT_WORDS, match))
        best: dict[int, str] = {}
        for event, body, extract in rows:
            if event not in best:
                best[event] = _whole_words(body, extract)
        return list(best.items())
