#!/usr/bin/env python3
"""Apply the first eight criteria to the candidate repositories, in order.

    python -m benchmarks.history.tasks.screen LIST --clones DIR --downloads JSON \
        --cut DATE --out FILE [--jobs N]

``LIST`` is ``candidates.txt``; ``--downloads`` is the list of the most downloaded
packages published before the cut. Commits alone are cloned until criterion 8, which
needs the files. The report has one record per repository, with the first criterion
it fails.

source: PROTOCOL.md, "Frozen repositories: criteria" """

from __future__ import annotations

import argparse
import json
import re
import statistics
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from benchmarks.history.tasks.mine import find_candidates
from benchmarks.history.tasks.trees import git
from mcp_server.infrastructure.history_git import last_commit_before, resolve_commit

MIN_YEARS = 4  # source: PROTOCOL.md, criterion 4
MIN_COMMITS = 1000  # source: PROTOCOL.md, criterion 5
SAMPLE = 1000  # source: PROTOCOL.md, criterion 6
MIN_BODY = 100  # source: PROTOCOL.md, criterion 6
FAMOUS = 1000  # source: PROTOCOL.md, criterion 7
MIN_ACTIVE = 15  # source: PROTOCOL.md, criterion 8
_USER = "cdeust"  # source: PROTOCOL.md, criterion 3 — owner of Cortex on GitHub
_DAYS = 365.25  # source: mean Julian year, in days
_SWE_BENCH = frozenset(  # source: arXiv:2310.06770v3, figure 3 and table 17
    "astropy django flask matplotlib pylint pytest requests scikit-learn seaborn "
    "sphinx sympy xarray astroid marshmallow pvlib pydicom pyvista sqlfluff".split()
)
_LICENCE_FILE = re.compile(r"^(?:LICEN[CS]E|COPYING)[^/]*$", re.IGNORECASE)
_PERMISSIVE = re.compile(
    r"Permission is hereby granted, free of charge|"
    r"Redistribution and use in source and binary forms|"
    r"Apache License Version 2\.0|Licensed under the Apache License|"
    r"Permission to use, copy, modify, and(?:/or)? distribute",
)
_BOT = re.compile(r"\[bot\]|^(?:dependabot|renovate|pyup|pre-commit-ci)", re.IGNORECASE)


class RejectedError(Exception):
    """The first criterion a repository fails."""


def clone(name: str, folder: Path, *options: str) -> Path:
    """A bare clone of the repository in ``folder``, made once."""
    target = folder / f"{name.replace('/', '__')}.git"
    if not target.exists():
        folder.mkdir(parents=True, exist_ok=True)
        url = f"https://github.com/{name}"
        try:
            git(folder, "clone", "-q", "--bare", *options, url, target.name)
        except RuntimeError as failed:
            raise RejectedError("1 clone") from failed
    return target


def _licence(root: Path, cut: str) -> None:
    listed = git(root, "ls-tree", "--name-only", cut).decode().splitlines()
    files = [name for name in listed if _LICENCE_FILE.match(name)]
    texts = [git(root, "show", f"{cut}:{f}").decode(errors="replace") for f in files]
    if not any(_PERMISSIVE.search(" ".join(text.split())) for text in texts):
        raise RejectedError("2 licence")


def median_body(root: Path, cut: str) -> float:
    """Median length of a message without its subject and its trailers."""
    form = "--format=%x1e%an%x1f%b%x1f%(trailers:only=true)"
    log = git(root, "log", "--no-merges", form, cut).decode(errors="replace")
    sizes = []
    for record in log.split("\x1e")[1:]:
        author, body, trailers = record.split("\x1f")
        if not _BOT.search(author):
            sizes.append(max(0, len(body.strip()) - len(trailers.strip())))
    return statistics.median(sizes[:SAMPLE])


def _past(root: Path, cut: str, cut_date: str, record: dict) -> None:
    log = git(root, "log", "--no-merges", "--format=%ct", cut).decode().split()
    age = datetime.fromisoformat(cut_date).timestamp() - min(map(int, log))
    record["years"] = round(age / 86400 / _DAYS, 1)  # source: 86 400 seconds a day
    record["commits"] = len(log)
    if record["years"] < MIN_YEARS:
        raise RejectedError("4 age")
    if record["commits"] < MIN_COMMITS:
        raise RejectedError("5 commits")
    record["median_body"] = median_body(root, cut)
    if record["median_body"] < MIN_BODY:
        raise RejectedError("6 messages")


def screen(line: str, folder: Path, famous: frozenset[str], cut_date: str) -> dict:
    """The record of one repository: what was measured, and ``failed``."""
    name, package = line.split()
    record: dict = {"repository": name, "package": package}
    try:
        root = clone(name, folder / "commits", "--filter=tree:0")
        cut = record["cut_sha"] = last_commit_before(root, cut_date)
        _licence(root, cut)
        if name.split("/")[0].lower() == _USER:
            raise RejectedError("3 owner")
        _past(root, cut, cut_date, record)
        if package in famous or name.split("/")[1].lower() in _SWE_BENCH:
            raise RejectedError("7 famous")
        root = clone(name, folder / "full")
        record["tip"] = resolve_commit(root, "HEAD")
        found, _dropped = find_candidates(root, cut, cut_date, record["tip"])
        record["after_cut"] = len(found)
        if len(found) < MIN_ACTIVE:
            raise RejectedError("8 activity")
    except RejectedError as failed:
        record["failed"] = str(failed)
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("list", type=Path)
    parser.add_argument("--clones", type=Path, required=True)
    parser.add_argument("--downloads", type=Path, required=True)
    parser.add_argument("--cut", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args()
    rows = json.loads(args.downloads.read_text("utf-8"))["rows"]
    famous = frozenset(row["project"].replace(".", "-") for row in rows[:FAMOUS])
    lines = [
        line
        for line in args.list.read_text("utf-8").splitlines()
        if line and not line.startswith("#")
    ]
    with ThreadPoolExecutor(args.jobs) as pool:
        records = list(
            pool.map(lambda x: screen(x, args.clones, famous, args.cut), lines)
        )
    args.out.write_text(json.dumps(records, indent=1) + "\n", encoding="utf-8")
    for record in records:
        print(json.dumps(record))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
