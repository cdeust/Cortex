"""Handler: seed_project -- bootstrap memory from an existing codebase.

Performs structural analysis of a project directory and stores key
discoveries as memories.

Stages:
  1. Config extraction   -- package.json, pyproject.toml, Cargo.toml, go.mod, etc.
  2. Docs harvesting     -- README, CLAUDE.md, docs/, ADRs, changelogs
  3. Entry point scan    -- main.py, index.js, cmd/, bin/, __main__.py
  4. CI/CD detection     -- .github/workflows, Makefile, Dockerfile, tox.ini
  5. Structural summary  -- top-level layout, language detection, module map

Each stage stores discoveries via the remember handler (respects write gate).
Returns a summary of what was seeded.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from mcp_server.handlers.remember import _resolve_domain as _remember_domain
from mcp_server.handlers.remember import handler as remember_handler
from mcp_server.handlers.seed_project_stages import (
    collect_all_discoveries,
    keep_first_docs,
    heat_for_tags,
)
from mcp_server.infrastructure.memory_config import get_memory_settings
from mcp_server.infrastructure.memory_store import MemoryStore, get_shared_store
from mcp_server.handlers._tool_meta import NON_IDEMPOTENT_WRITE
from mcp_server.handlers.seed_project_constants import (
    DEFAULT_MAX_DOCS,
    is_transient_seed_root,
)
from mcp_server.handlers._write_scope import (
    require_stable_domain,
    require_writable_canonical,
    require_writable_directory,
)

_store: MemoryStore | None = None


def _get_store() -> MemoryStore:
    global _store
    if _store is None:
        settings = get_memory_settings()
        _store = get_shared_store(settings.DB_PATH, settings.EMBEDDING_DIM)
    return _store


# -- Schema --

schema = {
    "title": "Seed project",
    "annotations": NON_IDEMPOTENT_WRITE,
    "description": (
        "Bootstrap the memory store from an existing codebase via a "
        "five-stage structural sweep — each discovery is stored through "
        "the standard `remember` write gate. Distinct from `codebase_"
        "analyze` (tree-sitter AST per file, much deeper, slower), "
        "`backfill_memories` (Claude Code conversation transcripts, not "
        "the codebase itself), `wiki_seed_codebase` (seeds the wiki tree "
        "from existing markdown, not memories), and `ingest_codebase` "
        "(downstream consumer of analyzer output). Latency varies "
        "(~5-60s depending on tree size). Stages: "
        "(1) config extraction (package.json, "
        "pyproject.toml, Cargo.toml, go.mod...), (2) documentation harvesting "
        "(README, CLAUDE.md, docs/, ADRs, changelogs), (3) entry-point scan "
        "(main.py, index.js, cmd/, __main__.py), (4) CI/CD detection "
        "(.github/workflows, Makefile, Dockerfile, tox.ini), and (5) structural "
        "summary (top-level layout, language detection, module map). Each "
        "discovery is stored via remember (subject to the write gate). Use "
        "this on first onboarding to a project. Returns counts and stored memory IDs."
    ),
    "inputSchema": {
        "type": "object",
        "required": [],
        "properties": {
            "directory": {
                "type": "string",
                "description": (
                    "Root directory of the codebase to seed. Defaults to the "
                    "current working directory."
                ),
                "examples": ["/Users/alice/code/cortex"],
            },
            "domain": {
                "type": "string",
                "description": (
                    "Domain to tag seeded memories with. Auto-detected from "
                    "the directory name if omitted."
                ),
                "examples": ["cortex", "auth-service"],
            },
            "max_file_size_kb": {
                "type": "integer",
                "description": (
                    "Skip files larger than this many kilobytes during docs "
                    "and config harvesting. Prevents binary blobs from being "
                    "summarized."
                ),
                "default": 64,
                "minimum": 1,
                "maximum": 4096,
                "examples": [64, 256],
            },
            "max_docs": {
                "type": "integer",
                "description": (
                    "Documents kept at most, those of the root first, then the "
                    "shallowest of the docs folders. docs_left_out in the "
                    "response counts the others: raise this to keep them."
                ),
                "default": DEFAULT_MAX_DOCS,
                "minimum": 0,
                "examples": [200, 1000],
            },
            "dry_run": {
                "type": "boolean",
                "description": (
                    "Report discoveries without writing to the memory store. "
                    "Always run a dry_run first to inspect what would be seeded."
                ),
                "default": False,
            },
        },
    },
}


def _parse_args(args: dict[str, Any] | None) -> tuple[Path, str, int, bool]:
    """Extract and validate handler arguments."""
    args = args or {}
    directory = args.get("directory", "") or os.getcwd()
    root = Path(directory).expanduser().resolve()
    # source: ADR-0445
    domain = args.get("domain", "") or root.name
    # GHSA-7848-qh48-mx2w: the domain remember will write each file under (the
    # directory wins over the argument) is resolved once here, checked, and is the
    # one the handler purges, writes and reports: never the raw argument.
    domain = _remember_domain(str(root), domain) or domain
    # remember resolves the name it is handed once more when `root` is no known
    # repository, and a family's domain can be another project's alias: a name
    # that does not stay itself is refused here, before anything is purged.
    require_stable_domain(
        domain, _remember_domain(str(root), domain) or domain, "seed_project"
    )
    require_writable_canonical(domain, "seed_project")
    # Checked before the purge: remember would refuse the first file afterwards.
    require_writable_directory(str(root), "seed_project")
    max_kb = int(args.get("max_file_size_kb", 64))
    dry_run = args.get("dry_run", False)
    return root, domain, max_kb * 1024, dry_run


async def _store_discoveries(
    discoveries: list[dict],
    root: Path,
    domain: str,
) -> tuple[int, int, list[int]]:
    """Store discoveries via remember handler. Returns (stored, skipped, ids)."""
    stored = 0
    skipped = 0
    memory_ids: list[int] = []
    store = _get_store()

    for disc in discoveries:
        disc_tags = disc.get("tags", []) + ["seeded"]
        initial_heat = heat_for_tags(disc_tags)
        result = await remember_handler(
            {
                "content": disc["content"],
                "tags": disc_tags,
                "directory": str(root),
                "domain": domain,
                "source": "seed_project",
                # M-D2 (7.4): a one-shot codebase-bootstrap discovery pass.
                "write_class": "mechanical",
                "force": True,
            }
        )
        if result.get("stored"):
            stored += 1
            mid = result.get("memory_id")
            if mid:
                memory_ids.append(mid)
                store.update_memory_heat(mid, initial_heat)
        else:
            skipped += 1

    return stored, skipped, memory_ids


def _build_stage_counts(discoveries: list[dict]) -> dict[str, int]:
    """Count discoveries per stage from tags."""
    return {
        "structural_summary": 1,
        "configs": sum(1 for d in discoveries if "config" in d.get("tags", [])),
        "docs": sum(1 for d in discoveries if "documentation" in d.get("tags", [])),
        "entry_points": sum(
            1 for d in discoveries if "entry-point" in d.get("tags", [])
        ),
        "cicd": sum(1 for d in discoveries if "ci-cd" in d.get("tags", [])),
    }


async def handler(args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Seed memory from an existing codebase."""
    root, domain, max_bytes, dry_run = _parse_args(args)

    if not root.exists() or not root.is_dir():
        return {"seeded": False, "reason": f"directory not found: {root}"}

    # source: ADR-0445

    if is_transient_seed_root(str(root)):
        return {
            "seeded": False,
            "reason": f"transient_root_refused: {root}",
        }

    purged = 0
    if not dry_run:
        # source: ADR-0445
        purged = _get_store().delete_memories_by_tag("seeded", domain=domain)

    all_discoveries, docs_left_out = keep_first_docs(
        collect_all_discoveries(root, max_bytes),
        int((args or {}).get("max_docs", DEFAULT_MAX_DOCS)),
    )

    if dry_run:
        return {
            "seeded": False,
            "dry_run": True,
            "discoveries": len(all_discoveries),
            "docs_left_out": docs_left_out,
            "titles": [d["title"] for d in all_discoveries],
        }

    stored, skipped, memory_ids = await _store_discoveries(
        all_discoveries,
        root,
        domain,
    )

    return {
        "seeded": True,
        "directory": str(root),
        "domain": domain,
        "discoveries": len(all_discoveries),
        "docs_left_out": docs_left_out,
        "stored": stored,
        "skipped": skipped,
        "purged_stale": purged,
        "memory_ids": memory_ids,
        "stages": _build_stage_counts(all_discoveries),
    }
