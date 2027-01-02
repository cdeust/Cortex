"""ADR-1161: the one ungated writer serves the user's own configuration only.

``gated_files.write_user_config`` skips the redaction gate. What keeps that safe
is who calls it: a module that reads a configuration of the user and writes it
back to the same path. Memory content never goes through it.
"""

from __future__ import annotations

import ast

from tests_py.architecture._storage_primitives import MCP_SERVER_ROOT

_ALLOWED = {
    "infrastructure/file_io.py": "the wrapper that creates the folder and syncs it",
    "infrastructure/pipeline_discovery.py": "mcp-connections.json, read and "
    "written back with Cortex's own `codebase` entry",
}


def test_only_the_listed_modules_write_a_user_configuration():
    found = set()
    for path in MCP_SERVER_ROOT.rglob("*.py"):
        names = {
            getattr(node, "attr", None) or getattr(node, "id", None)
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, (ast.Attribute, ast.Name))
        }
        if "write_user_config" in names:
            found.add(path.relative_to(MCP_SERVER_ROOT).as_posix())
    assert found == set(_ALLOWED)
