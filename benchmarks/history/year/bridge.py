"""Keep one server of the installed plugin running, and hand it the calls of a shell.

    python bridge.py serve SOCKET -- COMMAND...     COMMAND: the one of plugin.json
    python bridge.py SOCKET ask TOOL ARGUMENTS      prints what the tool answers
    python bridge.py SOCKET describe TOOL           prints what the tool says of itself

An agent that has a shell and no MCP client asks the same server, with the same words.

source: ADR-1160"""

from __future__ import annotations

import json
import signal
import socket
import socketserver
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agents"))
from mcp_calls import Server  # noqa: E402 -- found by the line above


def serve(path: str, command: list[str]) -> None:
    """Answer one call at a time, each on its own connection, until stopped (SIGTERM);
    the server it started is then closed and waited for."""
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    server = Server(command)

    class Call(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            answer = server.ask(*json.loads(self.rfile.readline()))
            self.wfile.write(json.dumps(answer).encode())

    Path(path).unlink(missing_ok=True)
    with socketserver.UnixStreamServer(path, Call) as listening:
        print("ready", flush=True)
        try:
            listening.serve_forever()
        finally:
            server.close()


def ask(path: str, method: str, params: dict[str, Any]) -> dict[str, Any]:
    """What the server answers one request."""
    with socket.socket(socket.AF_UNIX) as call:
        call.connect(path)
        call.sendall(json.dumps([method, params]).encode() + b"\n")
        call.shutdown(socket.SHUT_WR)
        with call.makefile("rb") as answer:
            return json.loads(answer.read())


def said(path: str, tool: str, arguments: str) -> str:
    """The text the tool gives an MCP client."""
    params = {"name": tool, "arguments": json.loads(arguments)}
    answer = ask(path, "tools/call", params)
    return "\n".join(part.get("text", "") for part in answer["content"])


def describe(path: str, tool: str) -> str:
    """The description and the fields an MCP client is given."""
    (found,) = (t for t in ask(path, "tools/list", {})["tools"] if t["name"] == tool)
    shown = {key: found[key] for key in ("name", "description", "inputSchema")}
    return json.dumps(shown, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        serve(sys.argv[2], sys.argv[4:])
    elif sys.argv[2] == "ask":
        print(said(sys.argv[1], *sys.argv[3:]))
    else:
        print(describe(sys.argv[1], sys.argv[3]))
