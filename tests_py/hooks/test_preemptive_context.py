"""Tests for the preemptive_context PostToolUse hook.

The hook is registered in ``.claude-plugin/plugin.json`` and invoked as a
process, which is why no module imports it — it is an entry point, not a
library. #196 covers it as one: every branch of the event path, the
cooldown, and each way priming can fail.

source: ADR-0973"""

from __future__ import annotations

import json
import runpy
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from mcp_server.hooks import preemptive_context as hook
from mcp_server.infrastructure import file_memory_priming, memory_store
from tests_py.hooks.stdin_support import utf8_stdin

# An event path must be absolute on the running platform: ``/a.py`` has no
# drive on Windows, so ``_event_paths`` rightly rejects it there as a relative
# path with no ``cwd`` (#692, class 5). The filesystem root resolves to the
# current drive on Windows and to ``/`` elsewhere.
_ROOT = Path("/").resolve()
A_PY = str(_ROOT / "a.py")
B_PY = str(_ROOT / "b.py")


@pytest.fixture(autouse=True)
def _isolated_cooldown(tmp_path, monkeypatch):
    """Never touch the real shared cooldown file."""
    monkeypatch.setattr(hook, "_COOLDOWN_FILE", tmp_path / "cooldown.json")
    monkeypatch.delenv("CLAUDE_PROJECT_ROOT", raising=False)


# ── Event gating ──────────────────────────────────────────────────────


@pytest.mark.parametrize("tool", ["Bash", "Grep", "Task", ""])
def test_non_file_tools_never_prime(tool):
    with patch.object(hook, "_prime_file_memories") as prime:
        hook.process_event({"tool_name": tool, "tool_input": {"file_path": A_PY}})
    prime.assert_not_called()


@pytest.mark.parametrize("tool", ["Edit", "Write", "Read"])
def test_file_tools_prime_the_touched_path(tool):
    with patch.object(hook, "_prime_file_memories", return_value=2) as prime:
        hook.process_event({"tool_name": tool, "tool_input": {"file_path": A_PY}})
    prime.assert_called_once_with(A_PY, None)


def test_missing_tool_input_does_not_prime():
    with patch.object(hook, "_prime_file_memories") as prime:
        hook.process_event({"tool_name": "Edit"})
    prime.assert_not_called()


def test_null_tool_input_does_not_prime():
    with patch.object(hook, "_prime_file_memories") as prime:
        hook.process_event({"tool_name": "Edit", "tool_input": None})
    prime.assert_not_called()


def test_empty_file_path_does_not_prime():
    with patch.object(hook, "_prime_file_memories") as prime:
        hook.process_event({"tool_name": "Read", "tool_input": {"file_path": ""}})
    prime.assert_not_called()


# ── Cooldown ──────────────────────────────────────────────────────────


def test_second_event_within_the_window_is_skipped():
    with patch.object(hook, "_prime_file_memories", return_value=3) as prime:
        hook.process_event({"tool_name": "Edit", "tool_input": {"file_path": A_PY}})
        hook.process_event({"tool_name": "Edit", "tool_input": {"file_path": A_PY}})
    assert prime.call_count == 1


def test_cooldown_is_per_file():
    with patch.object(hook, "_prime_file_memories", return_value=3) as prime:
        hook.process_event({"tool_name": "Edit", "tool_input": {"file_path": A_PY}})
        hook.process_event({"tool_name": "Edit", "tool_input": {"file_path": B_PY}})
    assert prime.call_count == 2


def test_expired_cooldown_primes_again():
    stale = time.time() - hook._COOLDOWN_SECONDS - 1
    hook._COOLDOWN_FILE.write_text(json.dumps({hook._cooldown_key(A_PY, None): stale}))

    with patch.object(hook, "_prime_file_memories", return_value=1) as prime:
        hook.process_event({"tool_name": "Read", "tool_input": {"file_path": A_PY}})

    prime.assert_called_once()


def test_priming_nothing_sets_the_cooldown():
    """A miss is a completed scan and must respect the same cooldown."""
    with patch.object(hook, "_prime_file_memories", return_value=0):
        hook.process_event({"tool_name": "Edit", "tool_input": {"file_path": A_PY}})

    assert hook._COOLDOWN_FILE.exists()


def test_successful_prime_reports_the_file_it_primed(capsys):
    with patch.object(hook, "_prime_file_memories", return_value=4):
        hook.process_event(
            {
                "tool_name": "Edit",
                "tool_input": {"file_path": str(_ROOT / "deep" / "path" / "store.py")},
            }
        )

    err = capsys.readouterr().err
    assert "primed 4 memories" in err
    assert "store.py" in err


def test_unreadable_cooldown_file_fails_open():
    hook._COOLDOWN_FILE.write_text("{ not json")

    assert hook._check_cooldown("/a.py") is False


def test_cooldown_file_is_pruned_to_fifty_entries():
    hook._COOLDOWN_FILE.write_text(
        json.dumps({f"/f{i}.py": float(i) for i in range(60)})
    )

    hook._update_cooldown("/new.py")

    data = json.loads(hook._COOLDOWN_FILE.read_text())
    assert len(data) == 50
    assert "/new.py" in data, "the newest entry must survive pruning"
    assert "/f0.py" not in data, "the oldest entries are the ones dropped"


def test_update_cooldown_recovers_from_a_corrupt_file():
    hook._COOLDOWN_FILE.write_text("garbage")

    hook._update_cooldown("/a.py")

    # Corrupt input is discarded rather than crashing the hook; the write
    # itself is best-effort, so the contract is only "no exception".
    assert hook._check_cooldown("/nonexistent.py") is False


# ── Priming ───────────────────────────────────────────────────────────


def test_prime_passes_paths_and_scope_to_selected_backend():
    store = MagicMock()
    with (
        patch(
            "mcp_server.infrastructure.memory_store.get_shared_store",
            return_value=store,
        ),
        patch.object(hook, "prime_file_memories", return_value=7) as prime,
    ):
        assert hook._prime_file_memories("/repo/store.py", "/repo") == 7
    prime.assert_called_once_with(store, ["/repo/store.py"], "/repo", hook._HEAT_BOOST)
    store.close.assert_not_called()


def test_failed_update_is_logged_with_its_cause(capsys):
    with patch(
        "mcp_server.infrastructure.memory_store.get_shared_store",
        side_effect=RuntimeError("unavailable"),
    ):
        assert hook._prime_file_memories("/a.py") is None
    assert "prime failed: unavailable" in capsys.readouterr().err


def test_storage_failure_does_not_suppress_recovered_read():
    event = {"tool_name": "Read", "tool_input": {"file_path": A_PY}}
    with (
        patch(
            "mcp_server.infrastructure.memory_store.get_shared_store",
            side_effect=[RuntimeError("offline"), MagicMock()],
        ),
        patch.object(hook, "prime_file_memories", return_value=1) as prime,
    ):
        hook.process_event(event)
        assert not hook._COOLDOWN_FILE.exists()
        hook.process_event(event)
        prime.assert_called_once()
        assert hook._COOLDOWN_FILE.exists()


# ── stdin entry point ─────────────────────────────────────────────────


def test_main_ignores_an_interactive_terminal(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    with patch.object(hook, "process_event") as processed:
        hook.main()
    processed.assert_not_called()


def test_main_ignores_empty_stdin(monkeypatch):
    monkeypatch.setattr(sys, "stdin", utf8_stdin("   \n"))
    with patch.object(hook, "process_event") as processed:
        hook.main()
    processed.assert_not_called()


def test_main_ignores_malformed_json(monkeypatch):
    monkeypatch.setattr(sys, "stdin", utf8_stdin("{not json"))
    with patch.object(hook, "process_event") as processed:
        hook.main()
    processed.assert_not_called()


def test_main_forwards_a_valid_event(monkeypatch):
    event = {"tool_name": "Edit", "tool_input": {"file_path": A_PY}}
    monkeypatch.setattr(sys, "stdin", utf8_stdin(json.dumps(event)))
    with patch.object(hook, "process_event") as processed:
        hook.main()
    processed.assert_called_once_with(event)


@pytest.mark.parametrize("error", [None, RuntimeError("storage is down")])
def test_the_process_closes_the_store_it_opened(tmp_path, monkeypatch, error):
    """ADR-1150: an open pool kept the process alive past its limit of 5 s."""
    store, primed = MagicMock(), MagicMock(return_value=1, side_effect=error)
    event = {"tool_name": "Read", "tool_input": {"file_path": str(tmp_path / "a.py")}}
    memory_store.reset_shared_store()
    monkeypatch.setenv("CORTEX_CLAUDE_DIR", str(tmp_path))
    monkeypatch.setattr(memory_store, "_construct_store", lambda *_a, **_k: store)
    monkeypatch.setattr(file_memory_priming, "prime_file_memories", primed)
    monkeypatch.setattr(sys, "stdin", utf8_stdin(json.dumps(event)))
    monkeypatch.delitem(sys.modules, hook.__name__)
    runpy.run_module(hook.__name__, run_name="__main__")
    assert primed.call_args.args[0] is store
    store.close.assert_called_once_with()
