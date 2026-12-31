"""A tiny repository with a past, cut in two, in the layout the miner writes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from benchmarks.history.tasks import trees
from benchmarks.history.tasks.freeze import cut_history

_ROLES, _KEYS = ("AUTHOR", "COMMITTER"), ("NAME", "EMAIL")
CUT = "2026-06-30T00:00:00+00:00"
_BUG = "def total(prices):\n    return sum(prices) / 100\n"
_FIXED = "def total(prices):\n    return sum(prices)\n"
_TEST = """from shop import cart, stock


def test_total_is_in_cents():
    assert cart.total([105, 250]) == 355


def test_stock():
    assert stock.left(3, 1) == 2
"""


def _commit(clone: Path, message: str, date: str, files: dict[str, str]) -> str:
    """Write ``files`` and commit them, by nobody, at ``date``."""
    for name, text in files.items():
        path = clone / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    dates = {"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    who = {f"GIT_{role}_{key}": "bench" for role in _ROLES for key in _KEYS}
    trees.git(clone, "add", "-A")
    subprocess.run(
        ["git", "-C", str(clone), "commit", "-q", "-m", message],
        env={"PATH": os.environ["PATH"], "HOME": str(clone), **who, **dates},
        check=True,
    )
    return trees.git(clone, "rev-parse", "HEAD").decode().strip()


def _past(clone: Path) -> str:
    """The commits an agent may read; returns the last."""
    trees.git(clone.parent, "init", "-q", "-b", "main", str(clone))
    _commit(
        clone,
        "feat: a cart\n\nPrices are whole cents because floats lose money in sums.",
        "2025-01-01T00:00:00Z",
        {"shop/__init__.py": "", "shop/cart.py": "CENTS = 100\n\n\n" + _FIXED},
    )
    return _commit(
        clone,
        "fix(stock): never return a negative count\n\nThe page crashed because a "
        "return was counted twice: the stock file must clamp at zero.",
        "2025-02-01T00:00:00Z",
        {
            "shop/stock.py": "def left(had, sold):\n    return max(had - sold, 0)\n",
            # a project with a package of this name must not feed the hook its code
            "mcp_server/__init__.py": "raise RuntimeError('the workspace ran')\n",
        },
    )


def _future(clone: Path, hidden: Path) -> dict:
    """The task: the parent tree, the fix, and the tests that came with it."""
    base = _commit(
        clone, "break it", "2026-07-01T00:00:00Z", {"shop/cart.py": _BUG + "# v2\n"}
    )
    files = {"shop/cart.py": _FIXED + "# v2\n", "tests/test_shop.py": _TEST}
    fix = _commit(clone, "fix it", "2026-07-02T00:00:00Z", files)
    folder = hidden / f"tiny-{fix[:8]}"
    folder.mkdir(parents=True)
    for archive, sha, paths in (
        ("base.tar", base, ()),
        ("tests.tar", fix, ("tests/test_shop.py",)),
    ):
        tree = hidden.parent / "work" / archive
        trees.write_tree(clone, sha, tree, paths)
        trees.pack(tree, folder / archive, 0)
    patch = trees.source_patch(clone, fix, ("shop/cart.py",))
    (folder / "fix.patch").write_bytes(patch)
    return {
        "id": folder.name, "base": base, "fix": fix, "date": "2026-07-02",
        "statement": "The stock page shows a wrong count and the cart total is off.",
        "files": ["shop/cart.py"], "test_files": ["tests/test_shop.py"],
        "fail_to_pass": ["tests/test_shop.py::test_total_is_in_cents"],
        "pass_to_pass": ["tests/test_shop.py::test_stock"],
    }  # fmt: skip


def write_bench(folder: Path) -> Path:
    """``folder`` as ``benchmarks/history/tasks`` would have written it."""
    clone, public, hidden = (
        folder / "work" / "clone",
        folder / "public",
        folder / "hidden",
    )
    clone.parent.mkdir(parents=True)
    public.mkdir()
    cut_history(clone, _past(clone), public / "history.git")
    task = _future(clone, hidden)
    # only its statement is read: what the `irrelevant` arm borrows facts from
    other = {**task, "id": "tiny-other", "statement": "A cart that keeps money."}
    lines = "".join(json.dumps(one) + "\n" for one in (task, other))
    (hidden / "tasks.jsonl").write_text(lines, encoding="utf-8")
    repo = {
        "name": "tiny", "cut_date": CUT, "env": sys.prefix,
        "test_prefix": ["-p", "no:cacheprovider"], "env_vars": {},
    }  # fmt: skip
    (public / "repo.json").write_text(json.dumps(repo), encoding="utf-8")
    return folder


def write_export(folder: Path) -> Path:
    """A ticket export with one ticket before the cut and one after it."""
    folder.mkdir(parents=True)
    tickets = [
        {
            "number": number, "title": title, "body": body,
            "created_at": date, "updated_at": date, "labels": [],
        }
        for number, title, body, date in (
            (7, "Stock below zero", "The page crashes.", "2025-01-20T00:00:00Z"),
            (9, "Totals are wrong", "The answer is here.", "2026-07-01T00:00:00Z"),
        )
    ]  # fmt: skip
    (folder / "issues_1.json").write_text(json.dumps(tickets), encoding="utf-8")
    return folder
