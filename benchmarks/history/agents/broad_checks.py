"""What else a change must not break: the wider checks of one task.

- The tests a reviewer would run: the folders of ``_ALWAYS``, and every test file
  that imports a changed file, imports a module that imports one, or names one.
- The repository's own gates.

source: ADR-1148"""

from __future__ import annotations

import ast
from collections.abc import Collection, Iterator
from pathlib import Path

TESTS = "tests_py"
_ALWAYS = (
    "tests_py/architecture/", "tests_py/invariants/",
    "tests_py/test_main.py", "tests_py/test_tool_profiles.py",
)  # fmt: skip
# Run in the tree, with the environment of the task and its ruff on the PATH.
GATES = {
    "craftsmanship": ("python", "scripts/check_craftsmanship.py"),
    "ruff check": ("ruff", "check", "--no-cache", "."),
    "ruff format": ("ruff", "format", "--no-cache", "--check", "."),
}


def _names(path: Path, tree: Path) -> Iterator[str]:
    """Dotted names ``path`` imports, anywhere in the file."""
    package = path.relative_to(tree).parent.parts
    try:
        nodes = list(ast.walk(ast.parse(path.read_text(encoding="utf-8"))))
    except (SyntaxError, UnicodeDecodeError):
        return  # a test fixture may be broken on purpose
    for node in nodes:
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            up = package[: len(package) - node.level + 1] if node.level else ()
            start = ".".join((*up, *filter(None, [node.module])))
            yield start
            yield from (f"{start}.{alias.name}" for alias in node.names)


def _module(name: str) -> str:
    return name.removesuffix(".py").removesuffix("/__init__").replace("/", ".")


def test_files(tree: Path, changed: Collection[str]) -> list[str]:
    """The test files of the parent ``tree`` to run when ``changed`` changes."""
    imports = {
        str(path.relative_to(tree)): set(_names(path, tree))
        for path in tree.rglob("*.py")
    }
    first = {_module(name) for name in changed}
    near = first | {
        _module(name)
        for name, found in imports.items()
        if found & first and not name.startswith(TESTS)
    }
    base_names = [Path(name).name for name in changed]

    def concerned(name: str) -> bool:
        if name.startswith(_ALWAYS) or imports[name] & near:
            return True
        text = (tree / name).read_text(encoding="utf-8", errors="replace")
        return any(base in text for base in base_names)

    return sorted(
        name
        for name in imports
        if name.startswith(f"{TESTS}/")
        and Path(name).name.startswith("test_")
        and concerned(name)
    )
