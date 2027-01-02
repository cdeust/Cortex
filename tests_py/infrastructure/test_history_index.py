"""Words find a passage whatever their ending; its extract is verbatim (ADR-1160)."""

from __future__ import annotations

from mcp_server.infrastructure.history_index import PassageIndex

_LONG = " ".join(f"word{n}" for n in range(200))
_INDEX = PassageIndex(
    [
        (0, "Escape it", "The remote path can't be trusted."),
        (1, "Retry", "See retry_upload_twice in the client."),
        (2, "Path", "Nothing else."),
        (3, "Long", f"{_LONG} needle's {_LONG}"),
        (3, "Long", "The needle again."),
    ]
)


def _events(words: str) -> list[int]:
    return [event for event, _ in _INDEX.search(words)]


def test_word_endings_do_not_matter():
    assert _events("escaping") == [0]
    assert _events("trust") == [0]


def test_a_part_of_an_identifier_finds_it():
    assert _events("upload") == [1]


def test_a_title_counts_more_than_a_body():
    assert _events("path") == [2, 0]


def test_any_word_is_enough_and_the_same_question_gives_the_same_order():
    assert set(_events("escape needle")) == {0, 3}
    assert _INDEX.search("escape needle") == _INDEX.search("escape needle")


def test_an_event_is_found_once_by_its_closest_passage():
    assert _INDEX.search("needle") == [(3, "The needle again.")]


def test_an_extract_is_whole_words_of_the_passage():
    (found,) = PassageIndex([(0, "t", f"{_LONG} needle's {_LONG}")]).search("needle")
    assert "needle's" in found[1].split(" ")
    assert f" {found[1]} " in f" {_LONG} needle's {_LONG} "
    assert len(found[1].split(" ")) < 50


def test_a_question_without_a_word_finds_nothing():
    assert _INDEX.search("") == [] and _INDEX.search("?! the") == []
