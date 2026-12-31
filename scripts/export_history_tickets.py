#!/usr/bin/env python3
"""Save a GitHub repository's issues, pull requests and comments to a folder.

    python scripts/export_history_tickets.py <owner>/<repo> --out <folder>

``ingest_history`` takes the folder as ``tickets_path``. It holds
``issues_<n>.json`` (issues and pull requests, open and closed) and
``comments_<n>.json`` (their discussion), each page as GitHub returned it, so
the names of the people who wrote are in it; the folder is readable by you only.
Comments attached to a line of a pull request's diff are another list of
GitHub's, which the history reader does not use: they are not fetched.

Every request is a GET made by ``gh api`` with your own login. The folder appears
only when every page was read: a page GitHub refuses stops the export with
GitHub's message. Each ticket says how many comments it has; when fewer came,
the export names the ticket and ends with status 1.

source: ADR-1148 and https://docs.github.com/en/rest/issues/issues"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

# source: docs.github.com/en/rest/issues — the most records one page may hold
_PER_PAGE = 100
# source: operational cap on one page; ADR-1148
_TIMEOUT_S = 120
_REPOSITORY = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")
# Oldest first: what is written during the export lands on the last page and
# moves no record from a page not read yet to one already read.
_ORDER = "sort=created&direction=asc"
_LISTS = {"issues": "issues?state=all&", "comments": "issues/comments?"}

Runner = Callable[[str], bytes]


class ExportError(Exception):
    """GitHub, or ``gh``, did not answer a page; the message says why."""


def gh_get(endpoint: str) -> bytes:
    """The body of one GET request made by ``gh api``."""
    argv = ["gh", "api", "--method", "GET", endpoint]
    try:
        done = subprocess.run(
            argv, capture_output=True, timeout=_TIMEOUT_S, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExportError(f"{endpoint}: {exc}") from exc
    if done.returncode != 0:
        message = done.stderr.decode("utf-8", "replace").strip()
        raise ExportError(f"{endpoint}: {message}")
    return done.stdout


def save_pages(name: str, repository: str, folder: Path, get: Runner) -> list[Any]:
    """Write every page of one list, up to the first empty one; its records."""
    records: list[Any] = []
    page = 1
    while True:
        query = f"{_LISTS[name]}{_ORDER}&per_page={_PER_PAGE}&page={page}"
        body = get(f"repos/{repository}/{query}")
        found = json.loads(body)
        if not isinstance(found, list):
            raise ExportError(f"{name}, page {page}: not a list of records")
        if not found:
            return records
        (folder / f"{name}_{page}.json").write_bytes(body)
        records += found
        page += 1


def missing_comments(issues: list[Any], comments: list[Any]) -> dict[int, int]:
    """Ticket number to how many of the comments it announces did not come."""
    came = Counter(int(c["issue_url"].rsplit("/", 1)[-1]) for c in comments)
    short = {t["number"]: t["comments"] - came[t["number"]] for t in issues}
    return {number: count for number, count in short.items() if count > 0}


def export(repository: str, out: Path, get: Runner = gh_get) -> dict[str, Any]:
    """Write the folder ``out``, which must not exist yet; the counts."""
    if out.exists():
        raise ExportError(f"{out} exists; name a new folder")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".export-") as holder:
        pages = Path(holder) / "pages"
        pages.mkdir(mode=0o700)  # source: ADR-1112 (owner only)
        issues = save_pages("issues", repository, pages, get)
        comments = save_pages("comments", repository, pages, get)
        pages.rename(out)
    return {
        "folder": str(out),
        "tickets": len(issues),
        "comments": len(comments),
        "missing_comments": missing_comments(issues, comments),
    }


def _repository(text: str) -> str:
    if not _REPOSITORY.fullmatch(text):
        raise argparse.ArgumentTypeError(f"expected <owner>/<repo>, not {text!r}")
    return text


def main(argv: list[str] | None = None, get: Runner = gh_get) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("repository", type=_repository, help="<owner>/<repo>")
    parser.add_argument("--out", type=Path, required=True, help="a new folder")
    args = parser.parse_args(argv)
    try:
        counts = export(args.repository, args.out.expanduser().resolve(), get)
    except (ExportError, OSError, ValueError) as exc:
        print(f"export stopped, nothing written: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(counts))
    if counts["missing_comments"]:
        print(
            "GitHub returned fewer comments than these tickets announce: "
            f"{counts['missing_comments']}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
