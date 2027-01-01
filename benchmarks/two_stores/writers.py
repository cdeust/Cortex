"""Four sessions that write at the same time, through ``remember``: is any memory lost?

Measure E of benchmarks/two_stores/PROTOCOL.md. The store must be empty.

    python -m benchmarks.two_stores.writers --work DIR --store sqlite
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
from pathlib import Path

from benchmarks.two_stores.bench import open_store
from mcp_server.handlers import remember

# source: PROTOCOL.md, measure E
SESSIONS, NOTES = 4, 60


def write(session: int) -> None:
    """One session's notes, all different; prints how many were kept."""
    kept = 0
    for i in range(NOTES):
        text = (
            f"session {session} note {i}: worker {session * 1000 + i * 7919} of queue "
            f"{i * 31}-{session} restarts after step {i * i}-{session}"
        )
        asked = {"content": text, "force": True, "directory": f"/bench/{session}"}
        kept += bool(asyncio.run(remember.handler(asked)).get("stored"))
    print("kept", kept)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--store", choices=["pg", "sqlite"], required=True)
    parser.add_argument("--session", type=int)
    args = parser.parse_args()
    store = open_store(args)
    if args.session is not None:
        write(args.session)
        return
    if store.count_memories()["total"]:
        raise SystemExit("the store is not empty")
    again = [sys.executable, "-m", "benchmarks.two_stores.writers", *sys.argv[1:]]
    running = [
        subprocess.Popen(
            [*again, "--session", str(n)], stdout=subprocess.PIPE, text=True
        )
        for n in range(SESSIONS)
    ]
    said = sum(int(p.communicate()[0].rsplit("kept ", 1)[1]) for p in running)
    print("asked", SESSIONS * NOTES, "| said kept", said, end=" | ")
    print("in the store", store.count_memories()["total"])


if __name__ == "__main__":
    main()
