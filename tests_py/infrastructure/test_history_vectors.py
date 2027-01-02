"""A passage keeps its vector while its text stands, and no longer (ADR-1160)."""

from __future__ import annotations

import stat
import sys

import numpy as np
import pytest

from mcp_server.infrastructure.history_vectors import (
    closest,
    read_vectors,
    write_vectors,
)


def _encode(texts: list[str]) -> list[bytes]:
    return [np.array([len(t), 1], np.float32).tobytes() for t in texts]


def test_each_text_gets_its_own_vector_in_order(tmp_path):
    texts = [f"{'a' * (n % 7)}{n}" for n in range(600)]
    assert write_vectors(tmp_path, "m", texts, _encode) == 600
    read = read_vectors(tmp_path, "m", texts)
    assert read[:, 0].tolist() == [len(t) for t in texts]


def test_only_what_is_new_is_encoded_and_what_is_gone_is_dropped(tmp_path):
    write_vectors(tmp_path, "m", ["one", "three"], _encode)
    asked: list[str] = []

    def encode(texts: list[str]) -> list[bytes]:
        asked.extend(texts)
        return _encode(texts)

    assert write_vectors(tmp_path, "m", ["three", "fifteen", "fifteen"], encode) == 1
    assert asked == ["fifteen"]
    assert read_vectors(tmp_path, "m", ["one"]) is None
    assert read_vectors(tmp_path, "m", ["fifteen", "three"])[:, 0].tolist() == [7, 5]


def test_another_model_does_not_read_these_vectors(tmp_path):
    write_vectors(tmp_path, "m", ["one"], _encode)
    assert read_vectors(tmp_path, "other", ["one"]) is None


def test_nothing_is_read_where_nothing_was_written(tmp_path):
    assert read_vectors(tmp_path, "m", ["one"]) is None
    assert list(tmp_path.iterdir()) == []
    write_vectors(tmp_path, "m", [], _encode)
    assert read_vectors(tmp_path, "m", []) is None


def test_the_closest_rows_come_first_and_a_tie_keeps_the_order():
    rows = np.array([[0, 1], [1, 0], [0.6, 0.8], [1, 0]], np.float32)
    asked = np.array([1, 0], np.float32).tobytes()
    assert closest(rows, asked, 3) == [1, 3, 2]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_the_file_is_its_owner_s_only(tmp_path):
    write_vectors(tmp_path, "m", ["one"], _encode)
    (file,) = tmp_path.iterdir()
    assert stat.S_IMODE(file.stat().st_mode) == 0o600


def test_many_ties_keep_the_order():
    """A few rows are sorted in place by any method: a hundred are not."""
    rows = np.array([[n % 3 == 0, 0] for n in range(100)], np.float32)
    asked = np.array([1, 0], np.float32).tobytes()
    first = [n for n in range(100) if n % 3 == 0]
    assert closest(rows, asked, 100) == first + [n for n in range(100) if n % 3]


def test_a_model_that_answers_for_fewer_texts_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="zip"):
        write_vectors(tmp_path, "m", ["one", "two"], lambda texts: _encode(texts[:1]))
