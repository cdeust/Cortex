"""The plugin entry for the wiki artifact never provisions or binds a store."""

import sys
from pathlib import Path
from unittest.mock import Mock

from mcp_server.handlers import codebase_wiki
from scripts import codebase_wiki as entry


def _isolate(monkeypatch, tmp_path, ready):
    monkeypatch.setattr(
        entry.launcher, "_resolve_paths", lambda: (str(tmp_path), "dependencies")
    )
    monkeypatch.setattr(entry.launcher, "_use_utf8_output", Mock())
    supported = Mock()
    monkeypatch.setattr(entry.launcher_python, "ensure_supported", supported)
    monkeypatch.setattr(entry.launcher, "_set_import_paths", Mock())
    monkeypatch.setattr(entry.launcher_deps, "set_ready", Mock(return_value=ready))
    forbidden = Mock(
        side_effect=AssertionError("store or package setup for isolated command")
    )
    monkeypatch.setattr(entry.launcher.launcher_backend, "apply", forbidden)
    monkeypatch.setattr(entry.launcher.launcher_base_job, "start", forbidden)
    monkeypatch.setattr(entry.launcher_deps, "ensure_deps", forbidden)
    return supported, forbidden


def test_plugin_routes_codebase_wiki_without_backend_or_model(monkeypatch, tmp_path):
    args = ["/checkout", "--output-dir", "/wiki"]
    monkeypatch.setattr(sys, "argv", ["codebase_wiki.py", *args])
    supported, forbidden = _isolate(monkeypatch, tmp_path, ready=True)
    artifact = Mock(return_value=0)
    monkeypatch.setattr(codebase_wiki, "main", artifact)
    assert entry.main() == 0
    supported.assert_called_once_with(
        "dependencies", str(Path(entry.__file__).resolve()), may_provide=False
    )
    artifact.assert_called_once_with(args)
    forbidden.assert_not_called()


def test_missing_dependencies_refuse_without_install(monkeypatch, tmp_path, capsys):
    _, forbidden = _isolate(monkeypatch, tmp_path, ready=False)
    assert entry.main() == 1
    assert "Run claude --init-only explicitly" in capsys.readouterr().err
    forbidden.assert_not_called()
