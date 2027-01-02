"""The archive of one project, loaded once and asked by words and by meaning.

Two orders are asked and taken in turn: the words (SQLite FTS5) and the meaning (the
local embedding model). Words find a name; meaning finds what was asked with other
words. Neither is weighed against the other.

source: ADR-1160"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from mcp_server.core.history_archive import (
    from_records,
    in_turn,
    passage_text,
    passages,
)
from mcp_server.core.history_model import HistoryEvent
from mcp_server.infrastructure import history_git
from mcp_server.infrastructure.embedding_factory import get_embedding_engine
from mcp_server.infrastructure.history_archive_file import read_archive
from mcp_server.infrastructure.history_index import PassageIndex
from mcp_server.infrastructure.history_ledger import ledger_dir
from mcp_server.infrastructure.history_vectors import (
    closest,
    read_vectors,
    write_vectors,
)

# source: ADR-1160 -- a choice: passages taken by their meaning, about three pages
_NEAR = 60
# source: ADR-1160 -- a choice: as many words as the index shows
_EXTRACT_WORDS = 40
_NO_MODEL = "not searched: the embedding model is not installed"
_NO_VECTORS = "not searched: run ingest_history again"


@dataclass(frozen=True)
class Archive:
    """Every event; ``owner`` and ``texts`` are the event and the text of a passage."""

    events: list[HistoryEvent]
    owner: list[int]
    texts: list[str]
    index: PassageIndex
    vectors: np.ndarray | None

    def find(self, query: str) -> tuple[dict[int, str], str]:
        """Events with an extract each, closest first; and whether meaning was asked."""
        by_words = dict(self.index.search(query))
        by_meaning, said = self._near(query)
        order = in_turn(list(by_words), list(by_meaning))
        return {n: by_words.get(n) or by_meaning.get(n, "") for n in order}, said

    def _near(self, query: str) -> tuple[dict[int, str], str]:
        engine = get_embedding_engine()
        if engine.mode != "neural":
            return {}, _NO_MODEL
        asked = engine.encode(query)
        if self.vectors is None or asked is None:
            return {}, _NO_VECTORS
        found: dict[int, str] = {}
        for row in closest(self.vectors, asked, _NEAR):
            extract = " ".join(self.texts[row].split(" ")[:_EXTRACT_WORDS])
            found.setdefault(self.owner[row], extract)
        return found, "searched"

    def neighbours(self, number: int) -> list[int]:
        """Every other event, the nearest in meaning first: by its two passages that
        are closest. Without vectors, none."""
        if self.vectors is None:
            return []
        owner = np.array(self.owner)
        near = (self.vectors[owner == number] @ self.vectors.T).max(axis=0)
        ranked = dict.fromkeys(owner[np.argsort(-near, kind="stable")].tolist())
        return [other for other in ranked if other != number]


def _passages(events: Sequence[HistoryEvent]) -> list[tuple[int, str]]:
    return [(n, text) for n, event in enumerate(events) for text in passages(event)]


def learn_meaning(folder: Path, events: Sequence[HistoryEvent]) -> str:
    """Give every passage of the archive its vector; what was done, in words."""
    engine = get_embedding_engine()
    if engine.mode != "neural":
        return "not learned: the embedding model is not installed"
    texts = [passage_text(events[n], text) for n, text in _passages(events)]
    new = write_vectors(folder, engine.model_name, texts, engine.encode_batch)
    return f"learned: {len(texts)} passages, {new} new"


@lru_cache(maxsize=2)  # source: ADR-1160 -- a session asks one project, or two
def load_archive(root: Path, stamp: int) -> Archive:
    """Kept until the archive is rewritten, which changes ``stamp``."""
    commits = history_git.list_commits(root, "HEAD")
    events = from_records(read_archive(ledger_dir(root)), commits)
    cut = _passages(events)
    whole = [passage_text(events[n], text) for n, text in cut]
    return Archive(
        events,
        [n for n, _ in cut],
        [text for _, text in cut],
        PassageIndex((n, events[n].title, text) for n, text in cut),
        read_vectors(ledger_dir(root), get_embedding_engine().model_name, whole),
    )
