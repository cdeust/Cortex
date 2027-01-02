"""The history's tests run without the embedding model (ADR-1160).

What they assert must not depend on the model being on this machine. Those about the
meaning of a passage bring their own model: ``_history_repo.use_engine``."""

from __future__ import annotations

import sys
from collections.abc import Iterator

import pytest


class _NoModel:
    """An install without the semantic-search set."""

    mode = "fallback"
    model_name = "none"


@pytest.fixture(autouse=True)
def _history_by_words() -> Iterator[None]:
    """Its own patch, not ``monkeypatch``: asked for by every test, that one would be
    undone last, after the store a test had patched is closed."""
    module = sys.modules.get("mcp_server.handlers.history_search")
    with pytest.MonkeyPatch.context() as patch:
        if module is not None:
            patch.setattr(module, "get_embedding_engine", _NoModel)
        yield
