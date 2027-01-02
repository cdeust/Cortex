"""Adding Cortex's entry leaves the user's other MCP servers as they wrote them.

``mcp-connections.json`` is the user's configuration, and its ``env`` block is
where a server's credentials go. Rewritten through the redaction gate, a token
became ``[REDACTED:github-pat]`` and the server lost its login (ADR-1161).
"""

from __future__ import annotations

import json
import os
import stat

import pytest

from mcp_server.infrastructure import pipeline_discovery
from scripts.secret_corpus import samples


def _entry(command: str, **extra) -> dict:
    return {"command": command, "args": [], "env": {}, **extra}


@pytest.mark.parametrize(
    "codebase",
    [
        pytest.param(None, id="entry added"),
        pytest.param(_entry("/gone/binary", callTimeoutMs=0), id="stale entry purged"),
        pytest.param("valid", id="timeout backfilled"),
    ],
)
def test_the_credentials_of_another_server_survive(tmp_path, monkeypatch, codebase):
    binary = tmp_path / "pipeline"
    binary.write_text("")
    binary.chmod(0o755)
    _text, github_token = samples()["github-pat"]
    mine = _entry(
        "node",
        env={
            "GITHUB_TOKEN": github_token,
            "TOKEN": "${MY_TOKEN}",
            "PASSWORD": "Hunter2Hunter2",
        },
    )
    servers = {"mine": mine}
    if codebase is not None:
        servers["codebase"] = _entry(str(binary)) if codebase == "valid" else codebase
    path = tmp_path / "mcp-connections.json"
    path.write_text(json.dumps({"servers": servers}))
    path.chmod(0o600)
    monkeypatch.setattr(pipeline_discovery, "MCP_CONNECTIONS_PATH", path)
    monkeypatch.setattr(
        pipeline_discovery, "discover_pipeline_command", lambda _root: [str(binary)]
    )

    pipeline_discovery.ensure_pipeline_connection(None)

    written = json.loads(path.read_text())["servers"]
    assert written["mine"] == mine
    assert written["codebase"]["command"] == str(binary)
    assert written["codebase"]["callTimeoutMs"] == 0
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
