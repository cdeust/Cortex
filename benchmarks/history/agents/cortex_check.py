"""Say what an installed Cortex serves with; fail when it would serve less.

    python3 cortex_check.py > SERVED.json

Run as the plugin runs its own modules (``CLAUDE_PLUGIN_ROOT`` and
``CLAUDE_PLUGIN_DATA`` set, its launcher's paths). Without its embedding model or
its reranker the product goes on with a lesser one and only logs it: here that is
exit code 1, before any agent is started. It writes nothing to the store.

source: the launcher and ``mcp_server`` of the release under test, v4.24.0 ; ADR-1148"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

_TEXT = "what an installed memory serves with"
_COUNTS = """SELECT count(*) AS memories, count(embedding) AS embedded,
    current_setting('server_version') AS postgresql,
    (SELECT extversion FROM pg_extension WHERE extname = 'vector') AS pgvector
  FROM memories"""


def _wire() -> None:
    """The import paths and the store the plugin gives its server and hooks."""
    root = os.environ["CLAUDE_PLUGIN_ROOT"]
    sys.path[:0] = [f"{root}/scripts", root]
    import launcher  # noqa: PLC0415 — found only once the plugin's paths are set
    import launcher_backend  # noqa: PLC0415 — found only once the plugin's paths are set

    launcher._set_import_paths(*launcher._resolve_paths())
    launcher_backend.apply()
    from mcp_server.hooks.wiring import wire_composition_root  # noqa: PLC0415 — found only once the plugin's paths are set

    wire_composition_root()


def _embedding() -> dict[str, Any]:
    from mcp_server.infrastructure.embedding_engine import get_embedding_engine  # noqa: PLC0415 — found only once the plugin's paths are set
    from mcp_server.infrastructure.embedding_weights_cache import (  # noqa: PLC0415 — found only once the plugin's paths are set
        embedding_hub_cache,
        file_sha256,
        repo_cache_dir,
        weights_path,
    )

    engine = get_embedding_engine()
    engine.encode(_TEXT)
    folder = repo_cache_dir(embedding_hub_cache(), engine.model_name)
    return {
        "model": engine.model_name,
        "revision": engine.revision,
        "mode": engine.mode,
        "sha256": file_sha256(weights_path(folder, engine.revision)),
    }


def _reranker() -> dict[str, Any]:
    from mcp_server.core.reranker import ensure_reranker_loaded  # noqa: PLC0415 — found only once the plugin's paths are set
    from mcp_server.infrastructure.reranker_cache import reranker_model_sha256  # noqa: PLC0415 — found only once the plugin's paths are set

    status = ensure_reranker_loaded()
    return {
        "model": Path(status.model_path).name,
        "state": status.state,
        "error": status.error,
        "sha256": reranker_model_sha256(status.model_path),
    }


def _store() -> dict[str, Any]:
    import psycopg  # noqa: PLC0415 — found only once the plugin's paths are set
    from psycopg.rows import dict_row  # noqa: PLC0415 — found only once the plugin's paths are set

    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as store:
        return dict(store.execute(_COUNTS).fetchone() or {})


def main() -> int:
    _wire()
    served = {"embedding": _embedding(), "reranker": _reranker(), "store": _store()}
    served["complete"] = (
        served["embedding"]["mode"] == "neural"
        and served["reranker"]["state"] == "loaded"
        and served["store"]["memories"] == served["store"]["embedded"] > 0
    )
    print(json.dumps(served))
    return 0 if served["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
