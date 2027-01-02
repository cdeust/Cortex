"""The server process leaves by itself when its host stops it.

source: ADR-1158
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time

import pytest

# source: ADR-1158 -- Claude Code 2.1.358 sends SIGINT, then SIGTERM 0.1 s later
_SECOND_SIGNAL_S = 0.1
# source: ADR-1158 -- a slow machine is not a server that hangs: it never left before
_LEAVES_WITHIN_S = 30

_CLIENT = {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "test", "version": "1"},
}


@pytest.fixture
def server(tmp_path):
    database = str(tmp_path / "memory.db")
    env = {
        **os.environ,
        "CORTEX_CLAUDE_DIR": str(tmp_path),
        "CORTEX_MEMORY_STORE_BACKEND": "sqlite",
        "CORTEX_MEMORY_DB_PATH": database,
        "CORTEX_MEMORY_SQLITE_FALLBACK_PATH": database,
    }
    env.pop("DATABASE_URL", None)
    with (tmp_path / "stderr").open("w") as errors:
        process = subprocess.Popen(
            [sys.executable, "-m", "mcp_server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=errors,
            text=True,
            env=env,
        )
        try:
            hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
            process.stdin.write(json.dumps({**hello, "params": _CLIENT}) + "\n")
            process.stdin.flush()
            assert json.loads(process.stdout.readline())["id"] == 1
            yield process
        finally:
            process.kill()
            process.wait()
            process.stdin.close()
            process.stdout.close()


@pytest.mark.skipif(os.name == "nt", reason="Windows has no SIGINT for another process")
def test_it_leaves_on_the_two_signals_of_the_host_while_stdin_stays_open(server):
    server.send_signal(signal.SIGINT)
    time.sleep(_SECOND_SIGNAL_S)
    if server.poll() is None:
        server.send_signal(signal.SIGTERM)
    assert server.wait(_LEAVES_WITHIN_S) == 0


def test_it_leaves_at_the_end_of_its_input(server):
    server.stdin.close()
    assert server.wait(_LEAVES_WITHIN_S) == 0
