"""Every script that reaches the memory store reads the backend marker first.

Issue #704 removed the default PostgreSQL URL, so a command that opens the
store without ``settle_for_command`` gets an empty SQLite store, silently,
when the marker selects PostgreSQL. PR #865 review 4 (B2) found three such
scripts that reach ``get_shared_store`` through a handler and were missed by
a list kept by hand. This test scans ``scripts/`` instead.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
_STORE_ACCESS = re.compile(r"get_shared_store|MemoryStore\(")
_HANDLER_IMPORT = re.compile(r"^[ \t]*from mcp_server\.handlers[^\n]*", re.M)
_FILE_ONLY_IMPORT = "from mcp_server.handlers.codebase_wiki import main as artifact"
_SETTLE_EXEMPT = {
    # Refuses to start unless DATABASE_URL names its own nonexistent socket.
    "collect_response_budget_payloads.py",
    # Imports only handlers.wiki_rename, which edits wiki files, not the store.
    "wiki_bulk_migrate.py",
}


def _reaches_store(source: str) -> bool:
    # Cortex #357: exclude only the artifact API import, not its launcher.
    # The fresh plugin CLI test verifies it runs without any backend/store imports.
    return bool(_STORE_ACCESS.search(source)) or any(
        line.partition("#")[0].strip() != _FILE_ONLY_IMPORT
        for line in _HANDLER_IMPORT.findall(source)
    )


def test_every_script_reaching_the_store_settles_the_backend():
    missing = []
    for path in sorted(_SCRIPTS.glob("*.py")):
        if path.name in _SETTLE_EXEMPT:
            continue
        source = path.read_text(encoding="utf-8")
        if _reaches_store(source) and "settle_for_command(" not in source:
            missing.append(path.name)
    assert missing == []


def test_artifact_handler_import_only_excludes_that_import():
    assert not _reaches_store(_FILE_ONLY_IMPORT)
    for additional in (
        "get_shared_store()",
        "MemoryStore()",
        "from mcp_server.handlers.groomer import main",
    ):
        assert _reaches_store(_FILE_ONLY_IMPORT + "\n" + additional)


@pytest.mark.parametrize("name", ["groomer", "cortex_ingest", "dev_run_ingest"])
def test_handler_driven_scripts_settle_before_main(name):
    """These reach get_shared_store through a handler, so the settle call
    guards the entry point, ahead of main()."""
    source = (_SCRIPTS / f"{name}.py").read_text()
    entry = source.index('if __name__ == "__main__":')
    settle = source.index(f'settle_for_command("{name}")', entry)
    assert settle < source.index("main()", settle)
