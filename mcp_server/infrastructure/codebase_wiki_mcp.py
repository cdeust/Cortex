"""Run only the required tools on the upstream Codebase stdio MCP endpoint."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import MCPError
from mcp_types import CallToolResult

from mcp_server.infrastructure.upstream_identity import CANONICAL_BINARY
from mcp_server.shared.redaction_gate import redact_text

ANALYZE = "analyze_codebase"
EXPORT = "export_wiki_skeleton"

# source: mcp_client.MCPClient default connectTimeoutMs, same local handshake.
HANDSHAKE_TIMEOUT = 10


class CodebaseWikiMcpError(RuntimeError):
    """Codebase could not provide the requested analysis or export."""


async def _call(
    session: ClientSession, tool: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    reply = await session.call_tool(tool, arguments)
    if not isinstance(reply, CallToolResult):
        raise CodebaseWikiMcpError(f"{tool} did not return a tool result.")
    payload = reply.structured_content
    if payload is None and reply.content and reply.content[0].type == "text":
        try:
            payload = json.loads(reply.content[0].text)
        except ValueError:
            payload = {"message": reply.content[0].text}
    if (
        not reply.is_error
        and isinstance(payload, dict)
        and payload.get("status") == "ok"
    ):
        return payload
    message = payload.get("message") if isinstance(payload, dict) else None
    raise CodebaseWikiMcpError(
        f"{tool} failed: {redact_text(str(message or 'invalid reply'))}"
    )


def _server(binary: str, scratch: Path) -> StdioServerParameters:
    # The MCP SDK inherits only its safe environment allowlist. Override the
    # state/cache paths so this run never uses the operator's store or Claude home.
    home = str(scratch)
    return StdioServerParameters(
        command=binary,
        args=["--profile", "full"],
        cwd=home,
        env={
            "HOME": home,
            "CLAUDE_DIR": home,
            "CLAUDE_CONFIG_DIR": home,
            "XDG_CACHE_HOME": home,
            "XDG_DATA_HOME": home,
            "APPDATA": home,
            "LOCALAPPDATA": home,
            "USERPROFILE": home,
            "CARGO_NET_OFFLINE": "true",
        },
    )


def _community_count(analysis: dict[str, Any]) -> int:
    """Distinguish a validated empty result from a missing phase."""
    for phase, fix in (
        ("index", "index_codebase"),
        ("resolve", "resolve_graph"),
        ("cluster", "cluster_graph"),
    ):
        if not isinstance(analysis.get(phase), dict):
            raise CodebaseWikiMcpError(
                f"Missing {phase} result. Run {fix} through analyze_codebase."
            )
    count = analysis["cluster"].get("community_count")
    if type(count) is not int or count < 0:
        raise CodebaseWikiMcpError(
            "Missing community count. Run cluster_graph through analyze_codebase."
        )
    return count


async def _preflight(session: ClientSession) -> None:
    try:
        async with asyncio.timeout(HANDSHAKE_TIMEOUT):
            await session.initialize()
            reply = await session.list_tools()
    except TimeoutError as error:
        raise CodebaseWikiMcpError("Codebase MCP handshake timed out.") from error
    available = {tool.name for tool in reply.tools}
    missing = {ANALYZE, EXPORT} - available
    if missing:
        raise CodebaseWikiMcpError(
            f"Missing Codebase capability: {', '.join(sorted(missing))}. "
            f"Use a verified {CANONICAL_BINARY} build with wiki export (Codebase #538)."
        )


async def _exchange(
    session: ClientSession,
    checkout: Path,
    scratch: Path,
) -> tuple[int, dict[str, Any]]:
    await _preflight(session)
    analysis = await _call(
        session,
        ANALYZE,
        {"path": str(checkout), "output_dir": str(scratch), "lsp": False},
    )
    graph = scratch / "graph"
    if analysis.get("graph_path") != str(graph) or not graph.exists():
        raise CodebaseWikiMcpError(
            "Missing indexed graph. Run index_codebase through analyze_codebase."
        )
    count = _community_count(analysis)
    export = await _call(session, EXPORT, {"graph_path": str(graph)})
    return count, export


async def build_skeleton(
    binary: str, checkout: Path, scratch: Path
) -> tuple[int, dict[str, Any]]:
    """Close the server before Cortex reads the artifact from disk."""
    answer = None
    failure = None
    async with stdio_client(_server(binary, scratch)) as (receive, send):
        async with ClientSession(receive, send) as session:
            try:
                answer = await _exchange(session, checkout, scratch)
            except (CodebaseWikiMcpError, MCPError, OSError, ValueError) as error:
                failure = error
    if failure is not None:
        raise CodebaseWikiMcpError(str(failure)) from failure
    if answer is None:
        raise CodebaseWikiMcpError("No reply from the Codebase MCP server.")
    return answer
