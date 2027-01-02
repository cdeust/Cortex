"""The history's tests run without the embedding model (ADR-1160).

What they assert must not depend on the model being on this machine. Those about the
meaning of a passage bring their own model: ``_history_repo.use_engine``."""

from __future__ import annotations

import sys

import pytest


class _NoModel:
    """An install without the semantic-search set."""

    mode = "fallback"
    model_name = "none"


@pytest.fixture(autouse=True)
def _history_by_words(monkeypatch: pytest.MonkeyPatch) -> None:
    module = sys.modules.get("mcp_server.handlers.history_search")
    if module is not None:
        monkeypatch.setattr(module, "get_embedding_engine", _NoModel)
