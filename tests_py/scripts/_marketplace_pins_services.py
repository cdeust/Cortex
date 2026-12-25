"""The MCP registry and GitHub, as the gate sees them through `urlopen`.

Each test gives the answers and gets the requests back, so nothing leaves the machine.
An answer that a test does not give is one that its case must not ask for.
"""

from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from tests_py.scripts._marketplace_pins_test_loader import gate

NAME = "io.github.cdeust/hypermnesia-mcp"
REPOSITORY = "https://github.com/cdeust/Cortex"
OFFICIAL = "io.modelcontextprotocol.registry/official"
KINDS = {
    "registry.modelcontextprotocol.io/": "registry",
    "/git/matching-refs/tags/": "tag",
    "/actions/workflows/release.yml/runs?": "runs",
}


def entry(version: object, name: str = NAME, latest: bool = True) -> dict:
    return {
        "server": {"name": name, "version": version},
        "_meta": {OFFICIAL: {"isLatest": latest}},
    }


def served(*versions: object, cursor: str | None = None) -> dict:
    more = {"nextCursor": cursor} if cursor else {}
    return {"servers": [entry(v) for v in versions], "metadata": {"count": 1, **more}}


def tags(*names: str) -> list[dict]:
    return [{"ref": f"refs/tags/{name}"} for name in names]


def runs(*said: tuple[str, str, str]) -> dict:
    return {
        "total_count": len(said),
        "workflow_runs": [
            {"event": event, "head_branch": branch, "status": status}
            for event, branch, status in said
        ],
    }


def refusal(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.invalid", code, "said", {}, None)


class Services:
    """What each service answers, by its kind."""

    def __init__(self, **answers: object) -> None:
        self.answers = answers
        self.requests: list = []

    def open(self, request, timeout: float):
        self.requests.append(request)
        kind = next(k for part, k in KINDS.items() if part in request.full_url)
        if kind not in self.answers:
            raise AssertionError(f"this case must not ask for the {kind}")
        answer = self.answers[kind]
        if type(answer) is Turns:
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        body = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        return io.BytesIO(body)

    def asked(self) -> list[str]:
        return [
            next(k for part, k in KINDS.items() if part in request.full_url)
            for request in self.requests
        ]


class Turns(list):
    """Answers that are given one after the other."""


def check(services: Services, version: str, **changed: object):
    """What the gate says of this version, with these answers: (failures, notices)."""
    manifest = {
        "name": NAME,
        "version": version,
        "description": "A valid description.",
        "repository": {"url": REPOSITORY, "source": "github"},
        **changed,
    }
    with TemporaryDirectory() as folder:
        (Path(folder) / "server.json").write_text(json.dumps(manifest))
        with mock.patch("urllib.request.urlopen", services.open):
            return gate.check_registry_surface(Path(folder), version)
