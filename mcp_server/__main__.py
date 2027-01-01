"""Bootstrap entry point for the methodology-agent MCP server.

source: ADR-0093

Usage:
    python -m mcp_server
"""

# ruff: noqa: E402 — backend selection must precede settings-dependent imports.
# File-wide: the resolver call requires the same exemption for 14 existing imports.

from __future__ import annotations

import os
import signal
import sys

from mcp_server.infrastructure.backend_marker import BackendMarkerError
from mcp_server.infrastructure.backend_resolution import settle_backend
from mcp_server.infrastructure.managed_pg import ManagedPgError

# source: ADR-0505 — direct console/module launches must resolve the saved
# backend before registry imports instantiate MemorySettings, just as launcher.py.
# source: ADR-1114 — a managed server that cannot run ends the launch in one line.
try:
    settle_backend(os.environ)
except (BackendMarkerError, ManagedPgError, OSError) as _not_runnable:
    print(f"[cortex-mcp] Cortex not ready: {_not_runnable}", file=sys.stderr)
    sys.exit(1)


try:  # pragma: no cover — defensive; sentence-transformers is mandatory
    # source: ADR-0093

    import scipy.linalg  # noqa: F401
    import scipy.special  # noqa: F401
    import sklearn.utils  # noqa: F401
    import sklearn.utils.validation  # noqa: F401
except Exception as _preload_exc:  # noqa: BLE001 — source: ADR-0093
    # source: ADR-0093

    print(
        f"[cortex] scipy/sklearn preload failed (startup continues): {_preload_exc}",
        file=sys.stderr,
    )

import anyio
from mcp.server.mcpserver import MCPServer

from mcp_server import (
    mcp_prompts,
    tool_profiles,
    tool_registry_advanced,
    tool_registry_core,
    tool_registry_ingest,
    tool_registry_manage,
    tool_registry_memory,
    tool_registry_memory_maintenance,
    tool_registry_nav,
    tool_registry_predictions,
    tool_registry_wiki,
    tool_registry_wiki_drafts,
)
from mcp_server.hooks.wiring import wire_composition_root
from mcp_server.core import telemetry
from mcp_server.telemetry_middleware import TelemetryMiddleware
from mcp_server.tool_profile_middleware import ToolProfileMiddleware
from mcp_server.core.wiki_classifier import configure_user_rules_provider
from mcp_server.handlers._tool_meta import (
    apply_input_constraints,
    apply_output_schemas,
    apply_param_docs,
)
from mcp_server.infrastructure.config import WIKI_ROOT
from mcp_server.infrastructure.mcp_client_pool import close_all
from mcp_server.infrastructure.memory_store import reset_shared_store
from mcp_server.infrastructure.otel_exporter import build_otel_exporter
from mcp_server.infrastructure.upstream_availability import (
    codebase_upstream_available,
    prd_upstream_available,
)
from mcp_server.infrastructure.wiki_schema_reader import load_registry
from mcp_server.shared.private_paths import harden_at_startup

# source: ADR-0093


wire_composition_root()
configure_user_rules_provider(lambda: load_registry(WIKI_ROOT).rules)

# source: ADR-0093


telemetry.set_exporter(build_otel_exporter())

# source: ADR-0093


ACTIVE_PROFILE = tool_profiles.resolve()

# source: ADR-0093


mcp = MCPServer(
    name="methodology-agent",
    version="1.0.0",
    # source: ADR-0093
    instructions=tool_profiles.instructions(ACTIVE_PROFILE),
    middleware=[TelemetryMiddleware(), ToolProfileMiddleware(ACTIVE_PROFILE)],
)

# ── Tool Registration ──────────────────────────────────────────────────────


def merged_schemas() -> dict[str, dict]:
    """The tool-name → handler-schema map, merged across every registry.

    source: ADR-0093"""
    return {
        **tool_registry_core.SCHEMAS,
        **tool_registry_memory.SCHEMAS,
        **tool_registry_memory_maintenance.SCHEMAS,
        **tool_registry_manage.SCHEMAS,
        **tool_registry_nav.SCHEMAS,
        **tool_registry_predictions.SCHEMAS,
        **tool_registry_advanced.SCHEMAS,
        **tool_registry_wiki.SCHEMAS,
        **tool_registry_wiki_drafts.SCHEMAS,
        **tool_registry_ingest.SCHEMAS,
    }


def register_all(mcp: MCPServer, *, codebase: bool, prd: bool) -> None:
    """Wire every tool registry onto ``mcp``.

    source: ADR-0093"""
    tool_registry_core.register(mcp)
    tool_registry_memory.register(mcp)
    tool_registry_memory_maintenance.register(mcp)
    tool_registry_manage.register(mcp)
    tool_registry_nav.register(mcp)
    tool_registry_predictions.register(mcp)
    tool_registry_advanced.register(mcp)
    tool_registry_wiki.register(mcp)
    tool_registry_wiki_drafts.register(mcp)
    tool_registry_ingest.register(mcp, codebase=codebase, prd=prd)
    # source: ADR-0093

    apply_param_docs(mcp, merged_schemas())
    apply_input_constraints(mcp, merged_schemas())
    apply_output_schemas(mcp, merged_schemas())


register_all(
    mcp,
    codebase=codebase_upstream_available(),
    prd=prd_upstream_available(),
)

# source: ADR-0093


mcp_prompts.register_prompts(mcp, merged_schemas())

# source: ADR-0093


# ── Lifecycle ──────────────────────────────────────────────────────────────


def _shutdown(sig=None, frame=None) -> None:
    if sig is not None:
        # source: ADR-1158 — Claude Code sends SIGTERM 0.1 s after SIGINT: the second
        # signal must not cut the closing that the first one began
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    close_all()
    sys.exit(0)


def main() -> None:
    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    # source: ADR-1112 — existing installs become owner-only before serving
    harden_at_startup()
    # source: ADR-0093

    signalled = False
    try:
        anyio.run(mcp.run_stdio_async)
    except SystemExit as stop:
        if stop.code:
            raise
        signalled = True
    finally:
        # source: ADR-1158 — a pool left open is collected while Python exits, and
        # then waits up to 5 s for each of its threads
        reset_shared_store()
    if signalled:
        # source: ADR-1158 — the host still holds stdin open. Python would wait for
        # the thread that reads it, and nothing can stop that thread.
        os._exit(0)


if __name__ == "__main__":
    main()
