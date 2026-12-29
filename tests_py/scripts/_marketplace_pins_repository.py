"""A small repository of GitHub for the tests of the names of a pin: it has commits,
branches and tags, and it knows no other question than those of the gate."""

from __future__ import annotations

import io
import json
import re
import unittest
import urllib.error
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

from tests_py.scripts._marketplace_pins_services import PLUGIN, refusal
from tests_py.scripts._marketplace_pins_test_loader import gate

OLD, NEW, LATER, SIDE, ALONE = (digit * 40 for digit in "12345")
API = "https://api.github.com/repos/" + PLUGIN
QUESTIONS = {
    r"/releases\?per_page=100": "releases",
    r"": "repository",
    r"/git/matching-refs/heads/([^/?]+)": "branch",
    r"/compare/([^/?]+)\.\.\.([^/?]+)": "compare",
}


class Repository:
    """A repository of GitHub: the commits of each branch, the oldest one first, the
    commit of each tag, and the tags that have a release. The question `silent` gets
    another answer, which is none at all when no test gives it."""

    def __init__(self, silent: str = "", silence=None, **changed: dict) -> None:
        self.branches = {
            "trunk": (OLD, NEW, LATER),
            "at/release": (OLD, NEW),
            "stopped": (OLD,),
            "side": (OLD, SIDE),
            "pages": (ALONE,),
            "both": (OLD,),
        } | changed.get("branches", {})
        self.tags = {"v1.1.0": OLD, "v1.2.0": NEW, "both": NEW}
        self.tags |= changed.get("tags", {})
        self.releases = changed.get("releases", ("v1.2.0", "v1.1.0"))
        self.silent, self.silence = silent, silence
        self.asked: list[str] = []

    def commit(self, name: str) -> str | None:
        kind, _, short = name.removeprefix("refs/").partition("/")
        if name.startswith("refs/"):
            found = self.tags if kind == "tags" else self.ends
            return found.get(short) if kind in ("heads", "tags") else None
        every = {it for commits in self.branches.values() for it in commits}
        return name if name in every else self.ends.get(name)

    @property
    def ends(self) -> dict[str, str]:
        return {name: commits[-1] for name, commits in self.branches.items()}

    def history(self, commit: str) -> tuple[str, ...]:
        [found] = {
            commits[: commits.index(commit) + 1]
            for commits in self.branches.values()
            if commit in commits
        }
        return found

    def compare(self, base: str, head: str) -> object:
        ends = self.commit(unquote(base)), self.commit(unquote(head))
        if None in ends or not {*self.history(ends[0])} & {*self.history(ends[1])}:
            return refusal(404, "Not Found")
        if ends[0] == ends[1]:
            return {"status": "identical"}
        behind, ahead = (it in self.history(o) for it, o in (ends[::-1], ends))
        return {"status": "behind" if behind else "ahead" if ahead else "diverged"}

    def answer(self, kind: str, *said: str) -> object:
        if kind == "releases":
            return [{"tag_name": tag} for tag in self.releases]
        if kind == "repository":
            return {"default_branch": "trunk"}
        if kind == "branch":
            begun = [it for it in self.branches if it.startswith(unquote(said[0]))]
            return [{"ref": f"refs/heads/{name}"} for name in begun]
        return self.compare(*said)

    def open(self, request, timeout: float) -> io.BytesIO:
        for path, kind in QUESTIONS.items():
            if found := re.fullmatch(re.escape(API) + path, request.full_url):
                asked = " ".join([kind, *map(unquote, found.groups())])
                self.asked.append(asked)
                if asked == self.silent and self.silence:
                    return io.BytesIO(self.silence)
                answer = self.answer(kind, *found.groups())
                if asked == self.silent:
                    answer = refusal(503)
                if isinstance(answer, urllib.error.HTTPError):
                    answer.url = request.full_url
                    raise answer
                return io.BytesIO(json.dumps(answer).encode())
        raise AssertionError(f"nobody has an answer to {request.full_url}")


def said(at: Repository, pin: str | None = "1.2.0", **source: object) -> list[str]:
    """What the gate says of the plugin that is pinned so."""
    source = {"source": "github", "repo": PLUGIN, **source}
    with mock.patch("urllib.request.urlopen", at.open):
        failures, primary = gate._check_plugin_pin("p", pin, source, Path("."))
    assert primary is None
    return failures


def labels(failures: list[str]) -> list[str]:
    return [line.partition(": ")[0] for line in failures]


class Names(unittest.TestCase):
    def assert_said(self, wanted: list[str], pin: str | None = "1.2.0", **source):
        failures = said(Repository(), pin, **source)
        self.assertEqual(labels(failures), wanted, failures)
        return failures
