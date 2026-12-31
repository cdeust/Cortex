"""What a ticket must say, must not say, and when it is refused."""

import json

import pytest

from benchmarks.history.tasks.names import dotted, needed
from benchmarks.history.tasks.statement import (
    Brief,
    RefusedStatementError,
    faults,
    make_statement,
    read_json,
)

_MESSAGE = "fix(cart): the total counted one coin too many when the basket was empty"
_FINE = "An empty basket shows a total of 1. It must be 0."


def _brief(names=(), modules=()):
    return Brief(_MESSAGE, "patch", "tests", ("src/shop/cart.py",), names, modules)


@pytest.mark.parametrize(
    "text", ["Look at src/shop/cart.py", "see cart.py", "in shop.cart, it is wrong"]
)
def test_a_changed_file_may_not_be_named(text):
    assert faults(text, _brief())


@pytest.mark.parametrize("text", [_FINE, "the cart is wrong", "mycart.py", "cart.pyx"])
def test_other_words_are_allowed(text):
    assert faults(text, _brief()) == []


def test_the_new_names_must_be_there():
    brief = _brief(("count_coins",), ("shop.cart",))

    assert len(faults(_FINE, brief)) == 2
    assert faults("Provide `count_coins` in `shop.cart`.", brief) == []


def test_eight_words_of_the_message_are_refused():
    assert faults("The total counted one coin too many when it rains.", _brief())
    assert not faults("The total counted one coin too many today.", _brief())


def _asker(*answers):
    left = list(answers)
    return lambda _prompt: left.pop(0)


_CLEAN = json.dumps({"reveals": False, "reveals_words": "", "missing": []})
_TELLS = json.dumps({"reveals": True, "reveals_words": "adds one", "missing": []})
_WRITTEN = json.dumps({"statement": _FINE})


def test_the_ticket_is_taken_when_it_passes():
    assert make_statement(_brief(), ["A ticket."], _asker(_CLEAN)) == (
        "A ticket.",
        "ticket",
    )


def test_a_ticket_that_reveals_is_replaced_by_a_written_text():
    ask = _asker(_TELLS, _WRITTEN, _CLEAN)

    assert make_statement(_brief(), ["It adds one."], ask) == (_FINE, "written")


def test_two_refusals_drop_the_task():
    with pytest.raises(RefusedStatementError, match="adds one"):
        make_statement(_brief(), [], _asker(_WRITTEN, _TELLS, _WRITTEN, _TELLS))


def test_json_is_read_out_of_its_fence():
    assert read_json('```json\n{"statement": "a\nb"}\n```') == {"statement": "a\nb"}
    with pytest.raises(ValueError, match="no JSON"):
        read_json("I cannot.")


def test_new_names_the_tests_call_are_found():
    old = {"src/shop/cart.py": "class Cart:\n    pass\n\ndef total(a):\n    pass\n"}
    new = {
        "src/shop/cart.py": "class Cart:\n    def empty(self):\n        pass\n\n"
        "def total(a, tax=0, note=''):\n    pass\n\ndef _hidden():\n    pass\n",
        "src/shop/stock.py": "LIMIT = 3\n",
    }
    tests = {
        "tests/test_cart.py": "from shop.cart import Cart, total\n"
        "from shop.stock import LIMIT\n"
        "note = 1\nassert total(1, tax=2) == Cart().empty() == LIMIT\n"
    }

    assert needed(old, new, tests) == (("LIMIT", "empty", "tax"), ("shop.stock",))


def test_dotted_leaves_the_src_folder_out():
    assert dotted("src/shop/__init__.py") == "shop"
    assert dotted("shop/cart.py") == "shop.cart"
