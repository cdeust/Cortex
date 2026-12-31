"""A small repository with two commits before a cut and four after it."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

CUT = "2026-06-30T00:00:00+00:00"
BUG = "def total(prices):\n    return sum(prices) + 1\n"
FIXED = "def total(prices):\n    return sum(prices)\n"
OLD_TEST = """from shop.cart import total


def test_total_is_a_number():
    assert isinstance(total([1]), int)
"""
NEW_TEST = (
    OLD_TEST + "\n\ndef test_total_is_the_sum():\n    assert total([1, 2]) == 3\n"
)


def git(root: Path, *args: str, date: str = "") -> str:
    """Run git as nobody, with no configuration, at ``date``."""
    who = {
        f"GIT_{role}_{key}": "bench"
        for role in ("AUTHOR", "COMMITTER")
        for key in ("NAME", "EMAIL")
    }
    when = {f"GIT_{role}_DATE": date for role in ("AUTHOR", "COMMITTER") if date}
    clean = {"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": os.devnull}
    done = subprocess.run(
        ["git", "-C", str(root), *args],
        env={**clean, "GIT_CONFIG_NOSYSTEM": "1", **who, **when},
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def commit(root: Path, message: str, date: str, files: dict[str, str]) -> str:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message, date=date)
    return git(root, "rev-parse", "HEAD")


def make_shop(root: Path) -> dict[str, str]:
    """Build the repository in ``root``; returns the hash of each commit by name."""
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    old = {"shop/__init__.py": "", "shop/cart.py": BUG, "tests/test_cart.py": OLD_TEST}
    done = {"first": commit(root, "feat: a cart", "2026-01-01T00:00:00Z", old)}
    done["cut"] = commit(
        root, "docs: say hello", "2026-06-29T00:00:00Z", {"README.md": "Hello.\n"}
    )
    done["docs"] = commit(
        root, "docs: more", "2026-07-01T00:00:00Z", {"README.md": "Hello you.\n"}
    )
    done["fix"] = commit(
        root,
        "fix(cart): the total counted one coin too many",
        "2026-07-02T00:00:00Z",
        {"shop/cart.py": FIXED, "tests/test_cart.py": NEW_TEST, "README.md": "Hi.\n"},
    )
    done["new"] = commit(
        root,
        "feat: stock",
        "2026-07-03T00:00:00Z",
        {"shop/stock.py": "A = 1\n", "tests/test_stock.py": "from shop import stock\n"},
    )
    done["sweep"] = commit(
        root,
        "refactor: everything",
        "2026-07-04T00:00:00Z",
        {
            **{f"shop/part{n}.py": "B = 1\n" for n in range(5)},
            "shop/cart.py": FIXED + "\n\nC = 1\n",
            "tests/test_cart.py": NEW_TEST + "\n",
        },
    )
    return done
