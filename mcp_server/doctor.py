"""`cortex doctor` — diagnostic CLI for plugin-marketplace users.

source: ADR-0322"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path
from typing import Callable

from mcp_server.shared.platform import home_dir, is_native_intel_macos
from mcp_server.core.reranker import ensure_reranker_loaded
from mcp_server.hooks.output_streams import use_utf8_output
from mcp_server.hooks.wiring import wire_composition_root
from mcp_server.handlers.admission import DEFAULT_SEMAPHORE
from mcp_server.infrastructure.memory_config import get_memory_settings
from mcp_server.infrastructure.sqlite_store import SqliteMemoryStore
from mcp_server.infrastructure.backend_marker import effective_backend
from mcp_server.doctor_artifact import artifact_identity
from mcp_server.doctor_pairing import plugin_pairing
from mcp_server.doctor_capture import capture_verdict
from mcp_server.doctor_embedding import embedding_identity
from mcp_server.doctor_manifest import effective_manifest
from mcp_server.doctor_reranker import reranker_identity
from mcp_server.doctor_managed import managed_server, selected as managed_selected
from mcp_server.doctor_mcp import run_mcp
from mcp_server.doctor_pgvector import pgvector_iterative_scan
from mcp_server.infrastructure.config import CLAUDE_DIR
from mcp_server.shared.subprocess_safe import run_with_hard_timeout
from mcp_server.shared import gated_files
from mcp_server.shared.redaction_gate import redact_text
from mcp_server.observability import silent_failure

# source: validate_memory.py:29 precedent (_GIT_CHECK_TIMEOUT_S)
_WORKTREE_LIST_TIMEOUT_S = 2.0


def ensure_reranker_ready():
    """Self-wiring FlashRank preload for standalone callers (CI, `python -m
    mcp_server.doctor`) that never import mcp_server/__main__.py.

    Precondition: none.
    Postcondition: core/reranker_model.py's filesystem seam is configured
    (idempotent — safe to call more than once per process) before
    ``ensure_reranker_loaded`` runs. Calling ``core.reranker.
    ensure_reranker_loaded`` directly from a bare script raises
    RuntimeError instead of loading, because nothing configured the seam
    first (issue #560 CI regression, 2026-09-15:
    `.github/actions/test-suite`'s reranker preload step did exactly that
    and failed on every Python version). This is the composition root for
    that preload — mcp_server/doctor.py already imports both core and
    infrastructure freely, unlike core/ or infrastructure/ themselves.

    source: ADR-0244 (issue #560)"""
    wire_composition_root()
    return ensure_reranker_loaded()


class Check:
    __slots__ = ("name", "ok", "detail", "fix", "optional")

    def __init__(
        self,
        name: str,
        ok: bool,
        detail: str,
        fix: str = "",
        optional: bool = False,
    ) -> None:
        self.name = name
        self.ok = ok
        self.detail = detail
        self.fix = fix
        # optional=True means "capability probe" — failure warns but
        # doesn't cause doctor to exit non-zero. Core checks (PG
        # connection, Python version) stay required.
        self.optional = optional


# source: pyproject.toml requires-python, Pillow 13 PyPI metadata
def _python_version() -> Check:
    ver = sys.version_info
    if ver >= (3, 11):
        return Check(
            "Python >= 3.11", True, f"Python {ver.major}.{ver.minor}.{ver.micro}"
        )
    return Check(
        "Python >= 3.11",
        False,
        f"Python {ver.major}.{ver.minor}.{ver.micro}",
        "Upgrade Python: install Python 3.11+ via the official installer "
        "(https://www.python.org/downloads/) or your platform's package manager.",
    )


def _pg_driver() -> Check:
    try:
        import psycopg  # noqa: PLC0415, F401 — source: ADR-0322
    except ImportError:
        return Check(
            "psycopg driver",
            False,
            "not installed",
            "Install the postgresql extra: `pip install hypermnesia-mcp[postgresql]`",
        )
    try:
        import psycopg_pool  # noqa: PLC0415, F401 — source: ADR-0322
    except ImportError:
        return Check(
            "psycopg_pool",
            False,
            "not installed (required for Phase 5 ConnectionPool)",
            "Upgrade to v3.13.0+: `pip install -U hypermnesia-mcp[postgresql]`",
        )
    try:
        import pgvector  # noqa: PLC0415, F401 — source: ADR-0322
    except ImportError:
        return Check(
            "pgvector python binding",
            False,
            "not installed",
            "Install postgresql extra (see above).",
        )
    return Check("PG Python drivers", True, "psycopg, psycopg_pool, pgvector imported")


def _database_url() -> Check:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        return Check(
            "DATABASE_URL",
            False,
            "not set",
            "Set in shell or plugin env: export DATABASE_URL=postgresql://localhost:5432/cortex",
        )
    return Check("DATABASE_URL", True, url)


def _pg_connection() -> Check:
    try:
        import psycopg  # noqa: PLC0415, F401 — source: ADR-0322 (availability probe)

        from mcp_server.infrastructure.db_connect import pg_connect  # noqa: PLC0415 — source: ADR-1110
    except ImportError:
        return Check("PG connection", False, "psycopg not installed", "")
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        return Check("PG connection", False, "DATABASE_URL not set", "")
    try:
        with pg_connect(url, connect_timeout=5) as conn:
            row = conn.execute("SELECT version() AS v").fetchone()
            return Check("PG connection", True, row["v"] if row else "ok")
    except Exception as exc:  # noqa: BLE001 — source: ADR-0322
        return Check(
            "PG connection",
            False,
            f"{type(exc).__name__}: {exc}",
            "Start PostgreSQL and createdb: "
            "`brew services start postgresql@17 && createdb cortex`",
        )


def _pg_extensions() -> Check:
    try:
        import psycopg  # noqa: PLC0415, F401 — source: ADR-0322 (availability probe)

        from mcp_server.infrastructure.db_connect import pg_connect  # noqa: PLC0415 — source: ADR-1110
    except ImportError:
        return Check(
            "pgvector + pg_trgm extensions", False, "psycopg not installed", ""
        )
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        return Check("pgvector + pg_trgm extensions", False, "DATABASE_URL not set", "")
    try:
        with pg_connect(url, connect_timeout=5) as conn:
            rows = conn.execute(
                "SELECT extname FROM pg_extension "
                "WHERE extname IN ('vector', 'pg_trgm')"
            ).fetchall()
            names = {r["extname"] for r in rows}
            missing = {"vector", "pg_trgm"} - names
            if missing:
                return Check(
                    "pgvector + pg_trgm extensions",
                    False,
                    f"missing: {sorted(missing)}",
                    'psql -d cortex -c "CREATE EXTENSION IF NOT EXISTS vector; '
                    'CREATE EXTENSION IF NOT EXISTS pg_trgm;"',
                )
            return Check("pgvector + pg_trgm extensions", True, "both installed")
    except Exception as exc:  # noqa: BLE001 — source: ADR-0322
        return Check(
            "pgvector + pg_trgm extensions",
            False,
            f"{type(exc).__name__}: {exc}",
            "",
        )


def _pgvector_iterative_scan() -> Check:
    """pgvector >= 0.8.0, asked of the loaded library (ADR-1105)."""
    return pgvector_iterative_scan(Check)


def _methodology_dir() -> Check:
    # source: ADR-0322

    path = home_dir() / ".claude" / "methodology"
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe"
        gated_files.write_text(probe, "ok")
        probe.unlink()
        return Check("~/.claude/methodology writable", True, str(path))
    except Exception as exc:  # noqa: BLE001 — source: ADR-0322
        return Check(
            "~/.claude/methodology writable",
            False,
            f"{type(exc).__name__}: {exc}",
            f"Check directory permissions: `ls -la {path.parent}`",
        )


def _codebase_pipeline() -> Check:
    """Optional: detect the ai-architect-mcp-codebase MCP server.

    source: ADR-0322

    Detection strategy (cheapest first):
      1. ``cortex-pipeline`` or ``ai-architect-mcp-codebase`` on PATH
      2. A ``cargo`` install cache under ~/.cargo/bin
      3. A sibling git clone at ../anthropic/ai-architect-mcp-codebase
    """
    candidates = [
        "cortex-pipeline",
        "ai-architect-mcp-codebase",
        "ai-architect-mcp-codebase",
    ]
    for cmd in candidates:
        path = shutil.which(cmd)
        if path:
            return Check(
                "codebase-pipeline (optional)",
                True,
                path,
                optional=True,
            )

    # Sibling git checkout is a common dev layout.
    sibling = Path.cwd().parent / "anthropic" / "ai-architect-mcp-codebase"
    cargo_toml = sibling / "Cargo.toml"
    if cargo_toml.exists():
        return Check(
            "codebase-pipeline (optional)",
            True,
            f"source checkout at {sibling} (run `cargo install --path .` to install)",
            optional=True,
        )

    return Check(
        "codebase-pipeline (optional)",
        False,
        "not installed (ingest_codebase tool will be disabled)",
        "Optional — install only if you want codebase → wiki/memory/KG "
        "ingestion. Clone + build:\n"
        "       git clone https://github.com/cdeust/ai-architect-mcp-codebase\n"
        "       cd ai-architect-mcp-codebase && cargo install --path .\n"
        "     Cortex memory / recall works fine without this component.",
        optional=True,
    )


def _worktree_list() -> list[dict[str, object]] | None:
    """Parse ``git worktree list --porcelain -z``, main worktree first.

    precondition: none — safe to call outside a git checkout.
    postcondition: returns one dict per worktree block, in the order git
    printed them (the main worktree is always first — git-worktree(1)
    section list). Each dict carries ``path`` (str), ``bare`` (bool),
    ``prunable`` (bool). Returns ``None`` when ``git`` is missing, the cwd
    isn't a git checkout, or the command times out — every failure mode
    of ``run_with_hard_timeout`` collapses to the same "inspection unavailable"
    signal, never a raised exception. Empty successful output returns [].

    source: ADR-1079"""
    out = run_with_hard_timeout(
        ["git", "worktree", "list", "--porcelain", "-z"],
        cwd=Path.cwd(),
        timeout=_WORKTREE_LIST_TIMEOUT_S,
    )
    if out is None:
        return None
    entries: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for line in out.split("\0"):
        if line.startswith("worktree "):
            if current is not None:
                entries.append(current)
            current = {
                "path": line[len("worktree ") :],
                "bare": False,
                "prunable": False,
            }
        elif line == "bare" and current is not None:
            current["bare"] = True
        elif line.startswith("prunable") and current is not None:
            current["prunable"] = True
    if current is not None:
        entries.append(current)
    return entries


def _worktree_classification(entries: list[dict[str, object]]) -> tuple[bool, str]:
    """Classify worktree ``entries`` (``_worktree_list()`` output, main
    first) against the allowed-location rule.

    postcondition: ``ok`` is True for "no registered worktrees" (empty
    ``entries``), a bare main repo, and full compliance; False carries
    every offending resolved path in ``detail``. The allowed roots are
    derived from ``entries[0]`` (the main worktree — always first, per
    git-worktree(1) section list), never from ``git rev-parse
    --show-toplevel``, which resolves to a linked worktree's own path
    when run from inside one and would false-positive on every sibling.

    source: ADR-1079 (rule: docs/agent-guidance.md, What NOT to do)"""
    if not entries:
        return True, "no registered worktrees"
    main = entries[0]
    if main.get("bare"):
        return True, "bare repository — rule not applicable"
    allowed_roots = [
        (Path(str(main["path"])) / host / "worktrees").resolve()
        for host in (".claude", ".Codex")
    ]
    outside = [
        str(Path(str(e["path"])).resolve())
        for e in entries[1:]
        if not e.get("prunable")
        and not any(
            _under(Path(str(e["path"])).resolve(), root) for root in allowed_roots
        )
    ]
    allowed = " or ".join(map(str, allowed_roots))
    if not outside:
        return True, f"all worktrees under {allowed}"
    return False, f"outside {allowed}: {', '.join(outside)}"


def _is_git_checkout(start: Path) -> bool:
    """True iff ``start`` or an ancestor holds a ``.git`` entry — the same
    upward walk Git itself performs to discover a repository.

    precondition: none.
    postcondition: returns True on the first ancestor (inclusive) carrying
    a ``.git`` path, file or directory (a linked worktree's ``.git`` is a
    file, not a directory); False once the filesystem root is reached
    without finding one. No subprocess: this only ever needs to tell "no
    repository here" apart from "git couldn't answer", which a failed
    subprocess call can't distinguish on its own.

    source: git-rev-parse(1) "repository discovery" (upward walk from cwd
    for a `.git` entry, halting at a filesystem or ceiling boundary)"""
    current = start.resolve()
    while True:
        if (current / ".git").exists():
            return True
        parent = current.parent
        if parent == current:
            return False
        current = parent


def _worktree_locations() -> Check:
    """Optional: WARN when a registered worktree lives outside
    the host-specific ``.claude/worktrees`` or ``.Codex/worktrees``.
    Reports only — never fixes,
    never moves the worktree, never fails doctor's exit code
    (``optional=True``).

    postcondition: a project that is not a Git checkout is an ordinary
    condition for an MCP server whose cwd is whatever the host opened, not
    a failed inspection — ``ok`` is True with detail "not a git checkout".
    The WARN (``ok`` False) is reserved for the cases Git itself cannot
    answer for: the binary missing from PATH, or the listing timing out.

    source: ADR-1079 (rule reported: docs/agent-guidance.md, What NOT to do)"""
    if not _is_git_checkout(Path.cwd()):
        return Check(
            "worktree locations (optional)", True, "not a git checkout", optional=True
        )
    entries = _worktree_list()
    if entries is None:
        return Check(
            "worktree locations (optional)",
            False,
            "Unable to inspect worktree locations: Git unavailable or command failed.",
            "Install Git and ensure it's on PATH; retry "
            "git worktree list --porcelain -z.",
            optional=True,
        )
    ok, detail = _worktree_classification(entries)
    fix = (
        ""
        if ok
        else "Move or remove these worktrees — the allowed locations "
        "are <repo>/.claude/worktrees/<name>/ or <repo>/.Codex/worktrees/<name>/ "
        "(source: docs/agent-guidance.md, What NOT to do)."
    )
    return Check("worktree locations (optional)", ok, detail, fix, optional=True)


def _under(path: Path, root: Path) -> bool:
    """True iff ``path`` is ``root`` or a descendant of it (both resolved)."""
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _i10_config() -> Check:
    """Verify pool config respects I10 invariant without opening a pool."""
    try:
        s = get_memory_settings()
        ok = (
            s.POOL_INTERACTIVE_MAX >= DEFAULT_SEMAPHORE["interactive"] + 1
            and s.POOL_BATCH_MAX >= DEFAULT_SEMAPHORE["batch"] + 1
        )
        detail = (
            f"interactive={s.POOL_INTERACTIVE_MAX} "
            f"(>= {DEFAULT_SEMAPHORE['interactive'] + 1}), "
            f"batch={s.POOL_BATCH_MAX} (>= {DEFAULT_SEMAPHORE['batch'] + 1})"
        )
        fix = (
            "Increase CORTEX_MEMORY_POOL_INTERACTIVE_MAX or "
            "CORTEX_MEMORY_POOL_BATCH_MAX until I10 is satisfied."
        )
        return Check("I10 pool capacity", ok, detail, fix if not ok else "")
    except Exception as exc:  # noqa: BLE001 — source: ADR-0322
        return Check("I10 pool capacity", False, f"{type(exc).__name__}: {exc}", "")


def _auto_capture() -> Check:
    """Required: auto-capture works, judged from what it recorded (issue #660).

    source: ADR-1095"""
    try:
        verdict = capture_verdict(CLAUDE_DIR, time.time())
    except OSError as exc:
        return Check("auto-capture", False, f"cannot read the evidence: {exc}")
    return Check("auto-capture", verdict.ok, verdict.detail, verdict.fix)


def _sqlite_store() -> Check:
    """SQLite backend: the store opens and its schema initializes.

    source: ADR-0322"""
    try:
        path = get_memory_settings().SQLITE_FALLBACK_PATH
        store = SqliteMemoryStore(db_path=path)
        try:
            total = int(store.count_memories().get("total") or 0)
        finally:
            store.close()
        return Check("SQLite store", True, f"{path} ({total} memories)")
    except Exception as exc:  # noqa: BLE001 — source: ADR-0322
        return Check(
            "SQLite store",
            False,
            f"{type(exc).__name__}: {exc}",
            "Check that ~/.claude/methodology is writable and memory.db is "
            "not corrupt (back it up, then delete it to let the schema "
            "re-initialize).",
        )


def _sqlite_vector_search() -> Check:
    """SQLite backend: is vector search enabled. Required, not optional
    (source: ADR-1089). Distinguishes "not installed" from "installed
    but this interpreter's sqlite3 cannot load extensions" -- opposite
    remedies."""
    try:
        import sqlite_vec  # noqa: PLC0415, F401 — probe only: presence, not use
    except ImportError:
        return Check(
            "SQLite vector search",
            False,
            "sqlite-vec package not installed — semantic recall falls back "
            "to full-text search only",
            "Restart Claude Code to let the launcher install it, or run: "
            "python3 scripts/launcher.py mcp_server --install-deps",
        )
    if not hasattr(sqlite3.Connection, "enable_load_extension"):
        return Check(
            "SQLite vector search",
            False,
            "sqlite3.Connection.enable_load_extension is unavailable — "
            "semantic recall falls back to full-text search only",
            "Use Homebrew Python or a uv-managed Python built with loadable "
            "SQLite extensions, then reinstall with that interpreter.",
        )
    return _sqlite_vector_probe()


def _sqlite_vector_probe() -> Check:
    """Probe the store after package and interpreter checks (ADR-1089)."""
    try:
        store = SqliteMemoryStore(db_path=get_memory_settings().SQLITE_FALLBACK_PATH)
        try:
            has_vec = store.has_vec
        finally:
            store.close()
    except Exception as exc:  # noqa: BLE001 — source: ADR-0322
        return Check(
            "SQLite vector search",
            False,
            f"could not probe: {type(exc).__name__}: {exc}",
            "",
        )
    if has_vec:
        return Check("SQLite vector search", True, "sqlite-vec loaded")
    return Check(
        "SQLite vector search",
        False,
        "sqlite-vec is installed but failed to load — this Python's sqlite3 "
        "was likely built without loadable-extension support (common on "
        "macOS system/Framework Python) — semantic recall falls back to "
        "full-text search only",
        "Use a Python built with extension loading enabled (Homebrew or "
        "uv-managed Python), then reinstall with that interpreter.",
    )


def _recorded_failures() -> Check:
    """Report historical fallback failures recorded in this process.

    A separate doctor process has its own counters; this is not a persistent
    health history. Source: issue #685, silent_failure.status contract.
    """
    failures = silent_failure.status()
    detail = "; ".join(
        redact_text(f"{component}: {entry['count']} failure(s), {entry['last_error']}")
        for component, entry in sorted(failures.items())
    )
    return Check(
        "Recorded component failures",
        not failures,
        detail or "No failures recorded in this process",
        "Inspect the reported fallbacks; lifetime counts do not show current health."
        if failures
        else "",
        optional=True,
    )


def _artifact_identity() -> Check:
    """source: issue #729 — which artifact the checks below describe."""
    return artifact_identity(Check)


def _reranker_identity() -> Check:
    """source: issue #734 — are the reranker weights the published ones."""
    return reranker_identity(Check)


def _embedding_identity() -> Check:
    """source: issue #734 — are the cached embedding weights intact."""
    return embedding_identity(Check)


def _plugin_pairing() -> Check:
    """source: issue #729 — is the running code the Claude plugin's own."""
    return plugin_pairing(Check)


CHECKS: list[Callable[[], Check]] = [
    _python_version,
    _artifact_identity,  # optional — names the running artifact (#729)
    _plugin_pairing,  # optional — Claude plugin/runtime pairing (#729)
    _pg_driver,
    _database_url,
    _pg_connection,
    _pg_extensions,
    _pgvector_iterative_scan,
    _methodology_dir,
    _auto_capture,
    _i10_config,
    _reranker_identity,  # optional — reranker weights vs pinned digest (#734)
    _embedding_identity,  # optional — embedding weights vs declared digest (#734)
    _codebase_pipeline,  # optional — doesn't fail doctor
    _worktree_locations,  # optional — doesn't fail doctor
    _recorded_failures,  # historical warning, not a readiness verdict
]

SQLITE_CHECKS: list[Callable[[], Check]] = [
    _python_version,
    _artifact_identity,  # optional — names the running artifact (#729)
    _plugin_pairing,  # optional — Claude plugin/runtime pairing (#729)
    _sqlite_store,
    _sqlite_vector_search,
    _methodology_dir,
    _auto_capture,
    _i10_config,
    _reranker_identity,  # optional — reranker weights vs pinned digest (#734)
    _embedding_identity,  # optional — embedding weights vs declared digest (#734)
    _codebase_pipeline,  # optional — doesn't fail doctor
    _worktree_locations,  # optional — doesn't fail doctor
    _recorded_failures,  # historical warning, not a readiness verdict
]


def _managed_server() -> Check:
    """source: ADR-1114 — attaches first, so the checks after it use the server."""
    return managed_server(Check)


def active_checks() -> list[Callable[[], Check]]:
    """Backend-appropriate check list (single point of truth).

    source: ADR-0322
    source: ADR-1114 (a managed marker: the server check first)"""
    # A BackendMarkerError propagates: the doctor names the corrupt marker
    # instead of running the other backend's checks (source: ADR-1104).
    if effective_backend(os.environ) == "sqlite":
        return SQLITE_CHECKS
    if managed_selected(os.environ):
        return [_managed_server, *CHECKS]
    return CHECKS


def run() -> int:
    """Entry point. Dispatches to subcommand if given, else full check.

    The report prints U+2192 (fix hints): stdout is set to UTF-8 first, so a
    Windows pipe in cp1252 cannot crash the preflight on the very failure it
    reports.

    source: ADR-0322 (output encoding: ADR-1098)"""
    use_utf8_output()
    argv = sys.argv[1:]
    if argv and argv[0] == "mcp":
        flags = argv[1:]
        json_output = "--json" in flags
        copy_header = "--copy" in flags
        return run_mcp(json_output=json_output, copy_header=copy_header)
    if argv and argv[0] == "manifest":
        # source: issue #734 — the run's code and models as one JSON document
        wire_composition_root()  # the manifest reads the core reranker seam
        print(json.dumps(effective_manifest(), indent=2))
        return 0
    if is_native_intel_macos():
        print(
            "Notice: native Intel macOS is deprecated. "
            "This does not block installation or use.\n"
            "  Migration: https://github.com/cdeust/Cortex/blob/main/docs/runbooks/macos-intel-deprecation.md"
        )
    return _run_full_check()


def _run_full_check() -> int:
    """source: ADR-0322"""
    checks = [c() for c in active_checks()]
    width = max(len(c.name) for c in checks) + 2

    print("Cortex doctor — setup verification")
    print("=" * 60)
    required_fails: list[Check] = []
    optional_warnings: list[Check] = []
    for c in checks:
        if c.ok:
            mark = "OK  "
        elif c.optional:
            mark = "WARN"
        else:
            mark = "FAIL"
        print(f"  [{mark}] {c.name.ljust(width)} {c.detail}")
        if not c.ok:
            if c.optional:
                optional_warnings.append(c)
            else:
                required_fails.append(c)

    print("=" * 60)
    if not required_fails and not optional_warnings:
        print("All checks passed. Cortex is ready.")
        return 0

    if required_fails:
        print(f"{len(required_fails)} required check(s) failed. Fixes:")
        for i, c in enumerate(required_fails, 1):
            print(f"  {i}. {c.name}:")
            if c.fix:
                print(f"     → {c.fix}")
            else:
                print(f"     → Review output above: {c.detail}")

    if optional_warnings:
        print(
            f"\n{len(optional_warnings)} optional capability "
            f"{'is' if len(optional_warnings) == 1 else 'are'} unavailable "
            "(Cortex core features still work):"
        )
        for i, c in enumerate(optional_warnings, 1):
            print(f"  {i}. {c.name}:")
            if c.fix:
                print(f"     → {c.fix}")
            else:
                print(f"     → Review output above: {c.detail}")

    return 1 if required_fails else 0


if __name__ == "__main__":
    sys.exit(run())
