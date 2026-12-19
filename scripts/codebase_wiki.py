"""Plugin entry point for the artifact-only Codebase wiki command (Cortex #357)."""

from __future__ import annotations

import sys
from pathlib import Path

# source: ADR-0742 (the scripts launcher import path).
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import launcher  # noqa: E402
import launcher_deps  # noqa: E402
import launcher_python  # noqa: E402


def main() -> int:
    """Require the ready plugin runtime, without startup or store side effects."""
    plugin_root, deps_dir = launcher._resolve_paths()
    launcher._use_utf8_output(plugin_root)
    try:
        launcher_python.ensure_supported(
            deps_dir, str(Path(__file__).resolve()), may_provide=False
        )
    except launcher_python.NotProvidedError as error:
        print(
            f"[cortex-launcher] Codebase wiki requires Cortex Python: {error}",
            file=sys.stderr,
        )
        return 1
    if not launcher_deps.set_ready(deps_dir, "base"):
        print(
            "[cortex-launcher] Codebase wiki requires Cortex dependencies. "
            "Run claude --init-only explicitly, then retry.",
            file=sys.stderr,
        )
        return 1
    launcher._set_import_paths(plugin_root, deps_dir)
    from mcp_server.hooks.wiring import wire_composition_root  # noqa: PLC0415 — source: issue #560

    wire_composition_root()
    from mcp_server.handlers.codebase_wiki import main as artifact  # noqa: PLC0415 — import only after adding the installed, locked dependency set

    return artifact(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
