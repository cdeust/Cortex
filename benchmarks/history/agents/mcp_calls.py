"""Call tools of an MCP server over its standard input and output.

    python mcp_calls.py CALLS.json -- COMMAND... > ANSWERS.jsonl

``CALLS.json`` is a list of ``[tool, arguments]``. One line per call: the tool,
its arguments, and the answer as the server gave it. The first line lists the
tools the server offers. It stops at the first call that fails, with exit code 1.

source: Model Context Protocol, 2025-06-18, "Lifecycle" and "stdio" ; ADR-1148"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

# source: Model Context Protocol, revision 2025-06-18
_HELLO = {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "bench", "version": "1"},
}


class Server:
    """A server started as a child process, spoken to one request at a time."""

    def __init__(self, command: list[str]) -> None:
        self._process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        )
        self._last = 0
        self.ask("initialize", _HELLO)
        self._send({"method": "notifications/initialized"})

    def _send(self, message: dict[str, Any]) -> None:
        assert self._process.stdin is not None
        self._process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self._process.stdin.flush()

    def ask(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """The result of one request; an error or a dead server raises."""
        self._last += 1
        self._send({"id": self._last, "method": method, "params": params})
        assert self._process.stdout is not None
        for line in self._process.stdout:
            answer = json.loads(line)
            if answer.get("id") == self._last:
                if "error" in answer:
                    raise RuntimeError(f"{method}: {answer['error']}")
                return answer["result"]
        raise RuntimeError(f"{method}: the server ended without an answer")

    def close(self) -> None:
        assert self._process.stdin is not None
        self._process.stdin.close()
        self._process.wait()


def main(arguments: list[str]) -> int:
    calls = json.loads(Path(arguments[0]).read_text(encoding="utf-8"))
    server = Server(arguments[2:])
    print(json.dumps({"tools": server.ask("tools/list", {})["tools"]}), flush=True)
    failed = False
    for tool, given in calls:
        answer = server.ask("tools/call", {"name": tool, "arguments": given})
        line = {"tool": tool, "arguments": given, "answer": answer}
        print(json.dumps(line, ensure_ascii=False), flush=True)
        failed = bool(answer.get("isError"))
        if failed:
            break
    server.close()
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
