"""The three history tools are reachable over MCP (ADR-1148, ADR-1160).

A small repository is read and asked through the registered tools, so what is
held here is what a client gets: names, annotations, arguments that reach the
handler, an answer. The repository's own files in the ledger folder show what
is stored and what `PRIVACY.md` says is not.
"""

from __future__ import annotations

import asyncio
import json
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer

from mcp_server import tool_registry_ingest as registry
from mcp_server.handlers import ingest_history, recall_history, search_history
from mcp_server.handlers.latency_class import classify
from mcp_server.infrastructure.history_ledger import ledger_dir

_TOOLS = {
    "ingest_history": ingest_history.schema,
    "recall_history": recall_history.schema,
    "search_history": search_history.schema,
}
_FIX = """fix: retry the upload when the server closes the connection

The upload was lost because the server closes idle connections after a minute.
Reported to someone@example.com

Co-Authored-By: Some Person <someone@example.com>
"""
# Shaped like a GitHub token (`ghp_` and 36 characters), and made up.
_SECRET = "ghp_" + "a1B2c3D4e5F6" * 3


def _server() -> MCPServer:
    mcp = MCPServer(name="history-tools-test")
    registry.register(mcp, codebase=False, prd=False)
    return mcp


def _call(name: str, arguments: dict) -> dict:
    async def go():
        async with Client(_server()) as client:
            return await client.call_tool(name, arguments)

    result = asyncio.run(go())
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)


def _git(root: Path, *args: str) -> None:
    who = ["-c", "user.name=Some Person", "-c", "user.email=someone@example.com"]
    subprocess.run(["git", "-C", str(root), *who, *args], check=True)


@pytest.fixture()
def clone(tmp_path) -> Path:
    root = tmp_path / "clone"
    root.mkdir()
    _git(root, "init", "-q")
    source = root / "upload_client.py"
    source.write_text("def upload(path):\n    return send(path)\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "feat: upload a file")
    source.write_text("def upload(path):\n    return retry_when_closed(send, path)\n")
    _git(root, "commit", "-q", "-a", "-m", _FIX)
    return root


@pytest.fixture()
def tickets(tmp_path) -> Path:
    """An export where one ticket gives a fact and the other gives none."""
    folder = tmp_path / "tickets"
    folder.mkdir()
    common = {"created_at": "2026-01-01T00:00:00Z", "labels": [], "comments": 0}
    records = [
        {
            **common,
            "number": 7,
            "title": "Bug: the upload stops",
            "body": "It stops because the proxy drops the connection.\n\n"
            f"I called it with {_SECRET}, write to someone@example.com.",
            "user": {"login": "a-login", "type": "User"},
        },
        {
            **common,
            "number": 8,
            "title": "Unquoted ticket",
            "body": "Hello.",
            "user": {"login": "a-login", "type": "User"},
        },
    ]
    (folder / "issues_1.json").write_text(json.dumps(records))
    return folder


def test_the_tools_are_on_the_surface_with_their_annotations():
    tools = {t.name: t for t in asyncio.run(_server().list_tools())}
    assert set(_TOOLS) <= set(tools)
    assert tools["recall_history"].annotations.read_only_hint is True
    assert tools["search_history"].annotations.read_only_hint is True
    assert tools["ingest_history"].annotations.read_only_hint is False
    assert tools["ingest_history"].annotations.idempotent_hint is True


@pytest.mark.parametrize("name", sorted(_TOOLS))
def test_the_default_a_client_reads_is_the_handler_s(name):
    live = {t.name: t.input_schema for t in asyncio.run(_server().list_tools())}[name]
    declared = _TOOLS[name]["inputSchema"]["properties"]
    for parameter, schema in declared.items():
        assert live["properties"][parameter]["default"] == schema.get("default")
    assert "required" not in live


def test_reading_is_a_batch_job_and_asking_is_not():
    assert classify("ingest_history") == "batch"
    assert classify("recall_history") == "interactive"
    assert classify("search_history") == "interactive"


def test_a_repository_is_read_then_asked_through_the_tools(clone):
    asked = {"directory": str(clone), "files": ["upload_client.py"]}
    assert _call("recall_history", asked)["status"] == "no_ledger"

    counted = _call("ingest_history", {"directory": str(clone), "dry_run": True})
    assert counted["ingested"] is False and counted["facts"] > 0
    assert _call("recall_history", asked)["status"] == "no_ledger"

    read = _call("ingest_history", {"directory": str(clone)})
    assert read["ingested"] is True and read["events"] == {"commit": 2}

    answer = _call("recall_history", {**asked, "task": "retry the upload", "limit": 1})
    (fact,) = answer["facts"]
    assert fact["kind"] == "pitfall"
    assert fact["why"].startswith("The upload was lost because the server closes")


def test_the_archive_is_searched_through_the_tool(clone):
    asked = {"directory": str(clone), "query": "idle connections"}
    assert _call("search_history", asked)["status"] == "no_archive"
    _call("ingest_history", {"directory": str(clone)})
    (found,) = _call("search_history", asked)["events"]
    assert found["title"].startswith("fix: retry the upload")
    whole = _call("search_history", {**asked, "source": found["source"]})["events"][0]
    assert "Reported to […]" in whole["text"]
    listed = _call("search_history", {"directory": str(clone), "page": 1})
    assert listed["total"] == 2


def test_the_ledger_holds_no_person_no_address_and_no_secret(clone, tickets):
    _call("ingest_history", {"directory": str(clone), "tickets_path": str(tickets)})
    folder = ledger_dir(clone)
    stored = "".join(p.read_text(encoding="utf-8") for p in folder.iterdir())

    assert "The upload was lost because" in stored
    assert "[REDACTED:" in stored
    for absent in ("Some Person", "someone@example.com", "a-login", _SECRET):
        assert absent not in stored
    kept = "".join(p.read_text(encoding="utf-8") for p in folder.glob("tickets-*"))
    assert "the proxy drops the connection" in kept
    assert "Unquoted ticket" not in kept
    archive = "".join(p.read_text("utf-8") for p in folder.glob("archive-*.txt"))
    assert "Unquoted ticket" in archive


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_the_ledger_is_readable_by_its_owner_only(clone):
    _call("ingest_history", {"directory": str(clone)})
    folder = ledger_dir(clone)
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert {stat.S_IMODE(p.stat().st_mode) for p in folder.iterdir()} == {0o600}
