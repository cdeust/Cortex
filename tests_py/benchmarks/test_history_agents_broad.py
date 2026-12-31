"""The second judgement: which checks count, and which ones a patch breaks."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from benchmarks.history.agents.broad import calibrate, judge
from benchmarks.history.agents.broad_checks import test_files as chosen_files
from benchmarks.history.agents.tasks import Task
from benchmarks.history.tasks import trees
from benchmarks.history.tasks.suite import Suite
from tests_py.benchmarks.test_history_agents_arms import needs_root

_GATE = """import pathlib, sys
sys.exit(any("TODO" in p.read_text() for p in pathlib.Path("shop").glob("*.py")))
"""
_PARENT = {
    "shop/__init__.py": "",
    "shop/price.py": "def price():\n    return 1\n",
    "shop/cart.py": "from shop.price import price\n\n\n"
    "def total():\n    return price()\n",
    "shop/other.py": "",
    "scripts/check_craftsmanship.py": _GATE,
    "tests_py/test_cart.py": "from shop import cart\n\n\n"
    "def test_total():\n    assert cart.total() == 1\n\n\n"
    "def test_type():\n    assert isinstance(cart.total(), int)\n",
    "tests_py/test_other.py": "from shop import other\n\n\n"
    "def test_other():\n    assert other\n",
    "tests_py/invariants/test_names.py": "def test_names():\n    pass\n",
}  # fmt: skip


def _write(tree: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text, encoding="utf-8")
    return tree


@pytest.fixture
def patch_of(tmp_path):
    """Makes the patch that turns the parent tree into one with other files."""
    tree = _write(tmp_path / "parent", _PARENT)
    trees.pack(tree, tmp_path / "base.tar", 0)
    trees.commit_all(tree)

    def make(**files: str) -> bytes:
        named = {name.replace("__", "/") + ".py": text for name, text in files.items()}
        _write(tree, named)
        patch = trees.git(tree, "diff", "--binary", "HEAD")
        trees.git(tree, "checkout", "-q", "HEAD", "--", ".")
        return patch

    return make


def test_the_tests_near_a_change_are_chosen(tmp_path):
    tree = _write(tmp_path, _PARENT)
    always = "tests_py/invariants/test_names.py"
    assert chosen_files(tree, {"shop/price.py"}) == [always, "tests_py/test_cart.py"]
    assert chosen_files(tree, {"shop/other.py"}) == [always, "tests_py/test_other.py"]


@needs_root
def test_a_patch_is_asked_only_what_the_real_commit_keeps(patch_of, tmp_path):
    real = patch_of(shop__price="def price():\n    return 2\n")
    (tmp_path / "fix.patch").write_bytes(real)
    base, unused = tmp_path / "base.tar", tmp_path / "tests.tar"
    task = Task("t", "f", "", (), base, unused, tmp_path / "fix.patch")
    suite = Suite(sys.prefix, ("-p", "no:cacheprovider"))
    counted = calibrate(task, suite, tmp_path, real, [])
    assert [test.split("::")[1] for test in counted.tests] == [
        "test_names",
        "test_type",
    ]
    assert counted.gates == ["craftsmanship"]

    good = {"gates_broken": [], "tests_broken": [], "rewritten": []}
    assert judge(task, suite, tmp_path, counted, real) == good

    text = patch_of(
        shop__price="def price():\n    return '2'  # TODO\n",
        tests_py__test_cart="def test_type():\n    pass\n",
    )
    lost = ["tests_py/test_cart.py::test_type"]
    assert judge(task, suite, tmp_path, counted, text) == {
        "gates_broken": ["craftsmanship"], "tests_broken": lost, "rewritten": lost,
    }  # fmt: skip
