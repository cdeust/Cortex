"""The archive of one project, asked by words and by meaning (ADR-1160)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
import pytest

from mcp_server.core.history_model import HistoryEvent
from mcp_server.handlers import history_search
from mcp_server.handlers.history_search import Archive, learn_meaning, load_archive
from mcp_server.infrastructure.history_archive_file import archive_stamp
from mcp_server.infrastructure.history_index import PassageIndex
from tests_py._history_repo import DATE, HistoryRepo, TwoIdeas, use_engine

_BUILD = ("Stop the epub build", "Nobody reads it.")
_RETRY = ("Retry the upload", "The server closes idle connections.")


def _archive(
    told: Sequence[tuple[str, str]], rows: Sequence[Sequence[float]] | None = None
) -> Archive:
    """One passage per event; ``rows`` are the vectors of the passages."""
    return Archive(
        [HistoryEvent("commit", str(n), DATE, *said) for n, said in enumerate(told)],
        list(range(len(told))),
        [body for _, body in told],
        PassageIndex((n, *said) for n, said in enumerate(told)),
        None if rows is None else np.array(rows, np.float32),
    )


def test_words_alone_answer_without_the_model():
    """An event found by its title has nothing to show but it: an empty extract."""
    archive = _archive([_BUILD, ("Drop the epub page", "")], [[1, 0], [0, 1]])
    found, said = archive.find("epub")
    assert found == {1: "", 0: "Nobody reads it."}
    assert said == "not searched: the embedding model is not installed"


def test_words_and_meaning_are_taken_in_turn(monkeypatch):
    use_engine(monkeypatch, "neural")
    told = [_RETRY, _BUILD, ("Print the novel", "On paper."), ("A book", "Bound.")]
    archive = _archive(told, [[0, 1], [1, 0], [0.9, 0], [0.8, 0]])
    found, said = archive.find("upload a book")
    assert list(found) == [3, 1, 0, 2]
    assert found[1] == "Nobody reads it."
    assert said == "searched"


def test_an_extract_by_meaning_is_the_start_of_the_closest_passage(monkeypatch):
    use_engine(monkeypatch, "neural")
    words = [f"word{n}" for n in range(50)]
    owner, texts = [0, 0], [" ".join(words), "farther"]
    vectors = np.array([[1, 0], [0.5, 0]], np.float32)
    archive = Archive([], owner, texts, PassageIndex([]), vectors)
    assert archive.find("novel") == ({0: " ".join(words[:40])}, "searched")


def test_sixty_passages_are_taken_by_their_meaning(monkeypatch):
    use_engine(monkeypatch, "neural")
    told = [(f"step {n}", "done") for n in range(70)]
    found, _ = _archive(told, [[1 - n / 100, 0] for n in range(70)]).find("novel")
    assert list(found) == list(range(60))


class _Mute(TwoIdeas):
    """A model that is there and does not answer."""

    def encode(self, text: str) -> Any:
        return None


@pytest.mark.parametrize(
    ("engine", "rows"), [(TwoIdeas, None), (_Mute, [[1, 0]]), (_Mute, None)]
)
def test_without_vectors_or_without_an_answer_the_words_stand(
    monkeypatch, engine, rows
):
    monkeypatch.setattr(
        history_search, "get_embedding_engine", lambda: engine("neural")
    )
    found, said = _archive([_BUILD], rows).find("epub")
    assert found == {0: "Nobody reads it."}
    assert said == "not searched: run ingest_history again"


def test_neighbours_are_ranked_by_their_closest_passages():
    """The third event has a far passage and the closest one of all."""
    vectors = np.array([[1, 0], [0.5, 0], [0, 1], [0.9, 0], [0.7, 0]], np.float32)
    archive = Archive([], [0, 1, 2, 2, 3], [], PassageIndex([]), vectors)
    assert archive.neighbours(0) == [2, 3, 1]
    assert archive.neighbours(2) == [0, 3, 1]


def test_neighbours_as_close_keep_the_order_of_the_archive():
    rows = [[1, 0], *([n % 3 == 0, 0] for n in range(99))]
    archive = Archive([], list(range(100)), [], PassageIndex([]), np.array(rows))
    near = [n + 1 for n in range(99) if n % 3 == 0]
    assert archive.neighbours(0) == near + [n + 1 for n in range(99) if n % 3]


def test_without_vectors_an_event_has_no_neighbour():
    assert _archive([_BUILD, _RETRY]).neighbours(0) == []


def test_meaning_is_learned_once_and_read_back(tmp_path, monkeypatch):
    engine = use_engine(monkeypatch, "neural")
    repo = HistoryRepo(tmp_path / "repo")
    repo.commit("\n\n".join(_BUILD), a_py="x\n")
    sha = repo.commit("\n\n".join(_RETRY), a_py="y\n")
    repo.ingest()
    archive = load_archive(repo.root, archive_stamp(repo.ledger()))
    assert [event.ref for event in archive.events][0] == sha
    assert archive.owner == [0, 1]
    assert archive.texts == [_RETRY[1], _BUILD[1]]
    assert archive.vectors is not None
    assert archive.vectors.tolist() == [[0, 1], [1, 0]]
    assert archive.find("novel") == ({1: _BUILD[1], 0: _RETRY[1]}, "searched")
    learned = learn_meaning(repo.ledger(), archive.events)
    assert (learned, engine.encoded) == ("learned: 2 passages, 0 new", 2)


def test_without_the_model_nothing_is_learned(tmp_path):
    event = HistoryEvent("commit", "1", DATE, *_BUILD)
    said = "not learned: the embedding model is not installed"
    assert learn_meaning(tmp_path, [event]) == said
    assert list(tmp_path.iterdir()) == []
