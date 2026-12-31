"""Names a fix creates and its tests call: a statement must give them.

Without them a right solution under another name would fail the tests.

source: PROTOCOL.md, "Statement"; docs.python.org, ``ast``"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass
class _Defined:
    module: set[str] = field(default_factory=set)  # importable from the module
    inner: set[str] = field(default_factory=set)  # methods, attributes, parameters


@dataclass
class _Used:
    names: set[str] = field(default_factory=set)
    keywords: set[str] = field(default_factory=set)
    modules: set[str] = field(default_factory=set)
    strings: set[str] = field(default_factory=set)


def _parse(source: str) -> ast.Module:
    try:
        return ast.parse(source)
    except SyntaxError:  # another Python version, or a template: nothing to read
        return ast.Module(body=[], type_ignores=[])


def _targets(node: ast.stmt) -> list[str]:
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return [node.name]
    targets = node.targets if isinstance(node, ast.Assign) else []
    if isinstance(node, ast.AnnAssign):
        targets = [node.target]
    return [target.id for target in targets if isinstance(target, ast.Name)]


def _parameters(node: ast.AST) -> list[str]:
    if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return []
    args = node.args
    return [arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs)]


def defined(source: str) -> _Defined:
    tree, found = _parse(source), _Defined()
    for node in tree.body:
        found.module.update(_targets(node))
    for node in ast.walk(tree):
        found.inner.update(_parameters(node))
        if isinstance(node, ast.ClassDef):
            for inner in node.body:
                found.inner.update(_targets(inner))
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            found.inner.add(node.attr)
    return found


def used(source: str) -> _Used:
    found = _Used()
    for node in ast.walk(_parse(source)):
        if isinstance(node, ast.Attribute):
            found.names.add(node.attr)
        elif isinstance(node, ast.keyword) and node.arg:
            found.keywords.add(node.arg)
        elif isinstance(node, ast.Import):
            found.modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.modules.add(node.module)
            found.modules.update(f"{node.module}.{a.name}" for a in node.names)
            found.names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.strings.add(node.value)
    return found


def dotted(path: str) -> str:
    """The module a source path is imported as, ``src/`` left out."""
    stem = path.removesuffix(".py").removesuffix("/__init__").removeprefix("src/")
    return stem.replace("/", ".")


def needed(
    old: Mapping[str, str], new: Mapping[str, str], tests: Mapping[str, str]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """New names the tests call, and the changed modules they import them from.

    ``old`` and ``new`` hold the changed source files on each side, by path.
    """
    calls = [used(source) for source in tests.values()]
    names = set().union(*(c.names for c in calls))
    keywords = set().union(*(c.keywords for c in calls))
    modules = set().union(*(c.modules for c in calls))
    strings = set().union(*(c.strings for c in calls))
    reached = names | {part for s in strings for part in s.split(".")[-1:]}
    wanted, places = set(), set()
    for path, source in new.items():
        if not path.endswith(".py"):
            continue
        was, now = defined(old.get(path, "")), defined(source)
        top = (now.module - was.module) & reached
        wanted |= top | ((now.inner - was.inner) & (names | keywords))
        module = dotted(path)
        if (top or path not in old) and module in modules:
            places.add(module)
    return tuple(sorted(wanted)), tuple(sorted(places))
