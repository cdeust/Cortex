"""Which memories are close enough to a prompt, and when the answer is silence."""

import pytest

from mcp_server.core.prompt_relevance import _idf, closest, words_to_search

_NOTE = "the freight router retries a delivery"


def test_a_memory_that_holds_the_rare_words_is_shown():
    held = {"freight": 1, "delivery": 1, "late": 0}
    assert closest(held, 40, ["tomatoes grow slowly", _NOTE]) == [1]


def test_common_words_alone_do_not_make_a_memory_close():
    held = {"freight": 39, "delivery": 39, "quantum": 1}
    assert closest(held, 40, [_NOTE]) == []


def test_a_rare_word_outweighs_several_common_ones():
    """The weight is the square of the idf: 10.9 for the rare, 2.1 for a common one."""
    common = ["add", "file", "test", "run", "new", "code"]
    held = dict.fromkeys(common, 9)
    assert closest({"orchid": 1, **held}, 40, [" ".join(common)]) == [0]
    fewer = dict.fromkeys(common[:3], 9)
    assert closest({"orchid": 1, **fewer}, 40, [" ".join(common[:3])]) == []


def test_one_shared_word_is_silence_unless_the_prompt_has_only_one():
    note = "the freight desk"
    assert closest({"freight": 1, "delivery": 39}, 40, [note]) == []
    assert closest({"freight": 1}, 40, [note]) == [0]


def test_a_text_much_longer_than_the_others_is_not_close():
    held = {"freight": 10, "delivery": 10}
    long = _NOTE + " and many other things" * 200
    assert closest(held, 400, [long, *[_NOTE] * 9]) == list(range(1, 10))


def test_the_closest_comes_first_and_equals_keep_their_order():
    held = {"freight": 2, "delivery": 2, "router": 1}
    near = "freight router delivery"
    far = "freight delivery notes."
    assert closest(held, 40, [far, near, near]) == [1, 2, 0]


def test_a_store_of_one_memory_can_answer():
    held = {"freight": 1, "delivery": 1, "late": 0}
    assert closest(held, 1, [_NOTE]) == [0]


def test_a_word_no_memory_holds_weighs_as_one_held_once():
    held = {"freight": 1, "delivery": 1, "late": 0, "parcel": 0}
    assert closest(held, 40, [_NOTE]) == [0]
    assert closest({**held, "customer": 0}, 40, [_NOTE]) == []


def test_a_rare_word_weighs_as_bm25_says():
    # ln((40 - 9 + 0.5) / (9 + 0.5) + 1), and a word held by none as one held once
    assert _idf(9, 40) == pytest.approx(1.4622803)
    assert _idf(0, 40) == _idf(1, 40) == pytest.approx(3.3081070)


def test_words_are_compared_as_the_search_of_sqlite_compares_them():
    held = {"freight": 1, "delivery": 1}
    for text in ("FREIGHT: Delivery", "freightDelivery", "freight_delivery.py"):
        assert closest(held, 40, [text]) == [0]
    assert closest(held, 40, ["freighter deliveryman"]) == []


def test_the_rarest_words_are_searched_first_and_absent_ones_never():
    assert words_to_search({"delivery": 9, "freight": 2, "late": 0}) == [
        "freight",
        "delivery",
    ]
    assert words_to_search({"late": 0}) == []


def test_a_common_word_is_not_searched_unless_it_is_alone():
    assert words_to_search({"freight": 400, "delivery": 600, "file": 1}) == [
        "file",
        "freight",
    ]
    assert words_to_search({"freight": 400, "delivery": 600}) == ["freight", "delivery"]
    assert words_to_search({"file": 60_000, "test": 60_000}) == ["file"]


def test_nothing_asked_or_nothing_held_is_silence():
    assert closest({}, 40, [_NOTE]) == []
    assert closest({"freight": 0}, 0, []) == []
