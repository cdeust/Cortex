"""Tool registration: Tier 1 memory management tools (8 tools).

Registers forget, validate, rate, seed, anchor, backfill, codebase
analyze, and check_setup tools.
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from mcp_server.handlers import (
    anchor,
    backfill_memories,
    check_setup,
    codebase_analyze,
    forget,
    rate_memory,
    seed_project,
    validate_memory,
)
from mcp_server.tool_error_handler import safe_handler
from mcp_server.handlers._tool_meta import tool_kwargs


# Tool name → handler schema; __main__ hands the merged map to
# _tool_meta.apply_param_docs after registration.
SCHEMAS: dict[str, dict] = {
    "anchor": anchor.schema,
    "backfill_memories": backfill_memories.schema,
    "check_setup": check_setup.schema,
    "codebase_analyze": codebase_analyze.schema,
    "forget": forget.schema,
    "rate_memory": rate_memory.schema,
    "seed_project": seed_project.schema,
    "validate_memory": validate_memory.schema,
}


def register(mcp: MCPServer) -> None:
    """Register Tier 1 memory management tools on the MCPServer instance."""
    _register_forget(mcp)
    _register_validate_memory(mcp)
    _register_rate_memory(mcp)
    _register_seed_project(mcp)
    _register_anchor(mcp)
    _register_backfill_memories(mcp)
    _register_codebase_analyze(mcp)
    _register_check_setup(mcp)


def _register_forget(mcp: MCPServer) -> None:
    @mcp.tool(
        name="forget",
        **tool_kwargs(forget.schema),
    )
    async def tool_forget(
        memory_id: int,
        soft: bool = False,
        force: bool = False,
    ) -> dict[str, Any]:
        """Delete or soft-delete a memory by ID."""
        return await safe_handler(
            forget.handler,
            {
                "memory_id": memory_id,
                "soft": soft,
                "force": force,
            },
            tool_name="forget",
        )


def _register_validate_memory(mcp: MCPServer) -> None:
    @mcp.tool(
        name="validate_memory",
        **tool_kwargs(validate_memory.schema),
    )
    async def tool_validate_memory(
        memory_id: int | None = None,
        domain: str | None = None,
        directory: str | None = None,
        base_dir: str | None = None,
        staleness_threshold: float = 0.5,
        dry_run: bool = False,
        after_id: int = 0,
        url_check_limit: int = 10,
    ) -> dict[str, Any]:
        """Validate memories against current filesystem state."""
        return await safe_handler(
            validate_memory.handler,
            {
                "memory_id": memory_id,
                "domain": domain,
                "directory": directory,
                "base_dir": base_dir or "",
                "staleness_threshold": staleness_threshold,
                "dry_run": dry_run,
                "after_id": after_id,
                "url_check_limit": url_check_limit,
            },
            tool_name="validate_memory",
        )


def _register_rate_memory(mcp: MCPServer) -> None:
    @mcp.tool(
        name="rate_memory",
        **tool_kwargs(rate_memory.schema),
    )
    async def tool_rate_memory(
        memory_id: int,
        useful: bool,
        query: str | None = None,
    ) -> dict[str, Any]:
        """Rate a memory as useful or not to update metamemory confidence."""
        return await safe_handler(
            rate_memory.handler,
            {
                "memory_id": memory_id,
                "useful": useful,
                "query": query,
            },
            tool_name="rate_memory",
        )


def _register_seed_project(mcp: MCPServer) -> None:
    @mcp.tool(
        name="seed_project",
        **tool_kwargs(seed_project.schema),
    )
    async def tool_seed_project(
        directory: str | None = None,
        domain: str | None = None,
        max_file_size_kb: int = 64,
        max_docs: int = seed_project.DEFAULT_MAX_DOCS,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Bootstrap memory from an existing codebase."""
        return await safe_handler(
            seed_project.handler,
            {
                "directory": directory or "",
                "domain": domain or "",
                "max_file_size_kb": max_file_size_kb,
                "max_docs": max_docs,
                "dry_run": dry_run,
            },
            tool_name="seed_project",
        )


def _register_anchor(mcp: MCPServer) -> None:
    @mcp.tool(
        name="anchor",
        **tool_kwargs(anchor.schema),
    )
    async def tool_anchor(
        memory_id: int,
        reason: str | None = None,
        is_global: bool = False,
    ) -> dict[str, Any]:
        """Mark a memory as compaction-resistant (heat=1.0)."""
        return await safe_handler(
            anchor.handler,
            {
                "memory_id": memory_id,
                "reason": reason or "",
                "is_global": is_global,
            },
            tool_name="anchor",
        )


def _register_backfill_memories(mcp: MCPServer) -> None:
    @mcp.tool(
        name="backfill_memories",
        **tool_kwargs(backfill_memories.schema),
    )
    async def tool_backfill_memories(
        project: str | None = None,
        max_files: int = 20,
        min_importance: float = 0.35,
        dry_run: bool = False,
        force_reprocess: bool = False,
    ) -> dict[str, Any]:
        """Auto-import prior Claude Code conversations into memory."""
        return await safe_handler(
            backfill_memories.handler,
            {
                "project": project or "",
                "max_files": max_files,
                "min_importance": min_importance,
                "dry_run": dry_run,
                "force_reprocess": force_reprocess,
            },
            tool_name="backfill_memories",
        )


def _register_codebase_analyze(mcp: MCPServer) -> None:
    @mcp.tool(
        name="codebase_analyze",
        **tool_kwargs(codebase_analyze.schema),
    )
    async def tool_codebase_analyze(
        directory: str | None = None,
        languages: list[str] | None = None,
        max_files: int = 0,
        max_file_size_kb: int = 100,
        incremental: bool = True,
        dry_run: bool = False,
        domain: str | None = None,
    ) -> dict[str, Any]:
        """Analyze codebase and store structure as memories."""
        return await safe_handler(
            codebase_analyze.handler,
            {
                "directory": directory or "",
                "languages": languages,
                "max_files": max_files,
                "max_file_size_kb": max_file_size_kb,
                "incremental": incremental,
                "dry_run": dry_run,
                "domain": domain or "",
            },
            tool_name="codebase_analyze",
        )


def _register_check_setup(mcp: MCPServer) -> None:
    @mcp.tool(
        name="check_setup",
        **tool_kwargs(check_setup.schema),
    )
    async def tool_check_setup() -> dict[str, Any]:
        """Verify the local install: Python, PG driver, DB, extensions, FS."""
        return await safe_handler(
            check_setup.handler,
            {},
            tool_name="check_setup",
        )
