"""Draw events of one year of a clone, with git alone: nothing of what is measured.

    python -m benchmarks.history.year.draw CLONE NAME SINCE UNTIL COUNT [TICKETS] > OUT

An event is a commit, merges included, a decision or incident document by the day it was
added, or a ticket of the export ``scripts/export_history_tickets.py`` writes. The order
is drawn from the name, so that two people draw the same events.

source: ADR-1160"""

from __future__ import annotations

import json
import random
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

Event = dict[str, Any]
# One commit per record: its name, its date, its whole message.
_FORMAT = "--format=%H%x01%cs%x01%B"
# source: ADR-1160 -- a choice: the folders where projects write what they decided or
# what broke; a guide or a reference page describes, it does not decide
_DECIDES = re.compile(
    r"(?:^|/)(?:adrs?|decisions?|rfcs?|design|incidents?|postmortems?)/[^/]+"
    r"\.(?:md|rst|txt)$",
    re.I,
)


def _git(clone: str, *arguments: str) -> str:
    command = ["git", "-C", clone, *arguments]
    done = subprocess.run(command, capture_output=True, check=True)
    return done.stdout.decode(errors="replace")


def _commits(clone: str) -> Iterator[Event]:
    for record in _git(clone, "log", "HEAD", "-z", _FORMAT).split("\0"):
        if record.strip():
            sha, date, message = record.strip("\n").split("\x01", 2)
            yield {"source": f"commit:{sha}", "date": date, "text": message.strip()}


def _documents(clone: str) -> Iterator[Event]:
    added = ("log", "-1", "--diff-filter=A", "--format=%cs", "HEAD", "--")
    for path in _git(clone, "ls-tree", "-rz", "--name-only", "HEAD").split("\0"):
        if _DECIDES.search(path):
            text = _git(clone, "show", f"HEAD:{path}")
            date = _git(clone, *added, path).strip()
            yield {"source": f"doc:{path}", "date": date, "text": text}


def _records(folder: Path, kind: str) -> Iterator[Event]:
    for page in sorted(folder.glob(f"{kind}_*.json")):
        yield from json.loads(page.read_bytes())


def _tickets(folder: Path) -> Iterator[Event]:
    """Each issue and pull request with what people, not machines, answered."""
    said: dict[int, list[str]] = {}
    for comment in _records(folder, "comments"):
        if (comment.get("user") or {}).get("type") != "Bot":
            number = int(comment["issue_url"].rsplit("/", 1)[1])
            said.setdefault(number, []).append(comment["body"] or "")
    for ticket in _records(folder, "issues"):
        kind, number = ("pr" if "pull_request" in ticket else "issue"), ticket["number"]
        parts = [ticket["title"], ticket["body"] or "", *said.get(number, [])]
        date = ticket["created_at"][:10]
        yield {"source": f"{kind}:{number}", "date": date, "text": "\n\n".join(parts)}


def draw(
    clone: str, name: str, since: str, until: str, count: int, tickets: str = ""
) -> list[Event]:
    """``count`` events from the day ``since`` on and before the day ``until``."""
    events = [*_commits(clone), *_documents(clone)]
    events += _tickets(Path(tickets)) if tickets else []
    events = [event for event in events if since <= event["date"] < until]
    random.Random(f"year {name}").shuffle(events)  # noqa: S311 -- a draw, not a secret
    return [{"n": n, **event} for n, event in enumerate(events[:count], 1)]


if __name__ == "__main__":
    clone, name, since, until, count, *tickets = sys.argv[1:]
    for event in draw(clone, name, since, until, int(count), *tickets):
        print(json.dumps(event, ensure_ascii=False))
