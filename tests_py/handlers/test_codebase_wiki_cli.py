"""Exercise the actual one-command entry point with a local stdio witness."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

FIXTURE = Path(__file__).parents[1] / "fixtures" / "codebase_wiki_stdio.py"
PLUGIN_ENTRY = Path(__file__).parents[2] / "scripts" / "codebase_wiki.py"
_PLUGIN_WITHOUT_STORE = """
import runpy
import sys
from pathlib import Path


class NoStoreDependencies:
    def find_spec(self, fullname, *_args):
        if fullname in {
            "mcp_server.infrastructure.backend_resolution",
            "mcp_server.infrastructure.memory_store",
            "mcp_server.infrastructure.pg_store",
            "mcp_server.infrastructure.sqlite_store",
        }:
            raise AssertionError(f"wiki launcher imported {fullname}")


sys.meta_path.insert(0, NoStoreDependencies())
entry = sys.argv.pop(1)
sys.path.insert(0, str(Path(entry).parent))
import launcher_deps
# This isolated test interpreter already supplies the dependencies.
launcher_deps.set_ready = lambda *_args: True
runpy.run_path(entry, run_name="__main__")
"""
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX fixture shebang")


def _invoke(checkout, output, binary, live, *, plugin=False):
    if plugin:
        command = ["-c", _PLUGIN_WITHOUT_STORE, str(PLUGIN_ENTRY)]
        env = {
            "HOME": str(live),
            "PATH": os.defpath,
            "TMPDIR": str(output.parent),
            "CLAUDE_PLUGIN_DATA": str(live / "plugin-data"),
            "CORTEX_CLAUDE_DIR": str(live),
            "CORTEX_RERANKER_OFFLINE": "1",
        }
    else:
        command = ["-m", "mcp_server.handlers.codebase_wiki"]
        env = {
            **os.environ,
            "CLAUDE_DIR": str(live),
            "DATABASE_URL": "not-a-live-database",
            "CORTEX_TEST_CREDENTIAL_MARKER": "not-a-real-credential",
            "TMPDIR": str(output.parent),
        }
    # source: the local stdio witness has no I/O beyond the scratch tree.
    return subprocess.run(
        [
            sys.executable,
            *command,
            str(checkout),
            "--output-dir",
            str(output),
            "--codebase-bin",
            str(binary),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


def _run_cli(tmp_path, mode, *, old=False, existing=False, plugin=False):
    checkout = tmp_path / mode
    checkout.mkdir()
    if mode != "empty":
        (checkout / "example.py").write_text(
            "def calculate(): return 42\n", encoding="utf-8"
        )
    live = tmp_path / "live-claude"
    live.mkdir()
    sentinel = live / "live-store"
    sentinel.write_text("unchanged", encoding="utf-8")
    bin_dir = tmp_path / ("old-bin" if old else "current-bin")
    bin_dir.mkdir()
    binary = bin_dir / "ai-architect-mcp-codebase"
    binary.write_text(f"#!{sys.executable}\n" + FIXTURE.read_text(), encoding="utf-8")
    binary.chmod(0o700)
    output = tmp_path / "wiki"
    if existing:
        output.mkdir()
        (output / "index.md").write_text("keep this", encoding="utf-8")
    run = _invoke(checkout, output, binary, live, plugin=plugin)
    assert [item.name for item in live.iterdir()] == ["live-store"]
    assert sentinel.read_text(encoding="utf-8") == "unchanged"
    assert not list(tmp_path.glob("cortex-codebase-wiki-*"))
    return run, output


def test_new_checkout_prints_index_and_every_link_resolves(tmp_path):
    run, output = _run_cli(tmp_path, "nominal")
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == [str((output / "index.md").resolve())]
    assert run.stderr == ""
    # source: ADR-1112 (private outputs on POSIX).
    assert stat.S_IMODE(output.stat().st_mode) == 0o700
    assert stat.S_IMODE((output / "index.md").stat().st_mode) == 0o600
    index = (output / "index.md").read_text(encoding="utf-8")
    links = re.findall(r"\[[^]]+\]\(([^)]+)\)", index)
    assert len(links) == 2  # source: fixture exports two communities and one process.
    assert "Communities: 2." in index
    assert {file.name for file in output.iterdir()} == {*links, "index.md"}
    for link in links:
        page = output / link
        assert page.is_file()
        assert "src/example.py" in page.read_text(encoding="utf-8")


def test_plugin_exports_without_importing_store_or_backend(tmp_path):
    run, output = _run_cli(tmp_path, "nominal", plugin=True)
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == [str((output / "index.md").resolve())]
    assert run.stderr == ""
    assert (output / "community-1.md").is_file()


def test_empty_checkout_has_an_index_and_explicit_zero(tmp_path):
    run, output = _run_cli(tmp_path, "empty")
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == [str((output / "index.md").resolve())]
    assert run.stderr == ""
    assert {file.name for file in output.iterdir()} == {"index.md"}
    assert "Communities: 0." in (output / "index.md").read_text(encoding="utf-8")


def test_unparseable_checkout_can_have_an_empty_upstream_community(tmp_path):
    run, output = _run_cli(tmp_path, "unparseable")
    assert run.returncode == 0, run.stderr
    index = (output / "index.md").read_text(encoding="utf-8")
    assert "Communities: 1. Citable members: 0." in index
    assert "No citable symbols" in index
    assert (output / "community-1.md").is_file()


@pytest.mark.parametrize(
    ("mode", "diagnostic"),
    [
        ("missing-graph", "Run index_codebase"),
        ("missing-index", "Missing index result. Run index_codebase"),
        ("missing-resolve", "Missing resolve result. Run resolve_graph"),
        ("missing-cluster", "Missing cluster result. Run cluster_graph"),
        ("wrong-hash", "does not match the export SHA-256"),
        ("wrong-count", "community count differs from cluster_graph"),
    ],
)
def test_missing_or_unproven_input_never_publishes(tmp_path, mode, diagnostic):
    run, output = _run_cli(tmp_path, mode)
    assert run.returncode == 1
    assert diagnostic in run.stderr
    assert run.stdout == ""
    assert not output.exists()


def test_old_binary_refuses_before_index(tmp_path):
    run, output = _run_cli(tmp_path, "nominal", old=True)
    assert run.returncode == 1
    assert "Missing Codebase capability: export_wiki_skeleton" in run.stderr
    assert "Codebase #538" in run.stderr
    assert run.stdout == ""
    assert not output.exists()


def test_existing_output_directory_is_not_touched(tmp_path):
    run, output = _run_cli(tmp_path, "nominal", existing=True)
    assert run.returncode == 1
    assert "Choose a new wiki directory" in run.stderr
    assert run.stdout == ""
    assert (output / "index.md").read_text(encoding="utf-8") == "keep this"
