"""Public MCP registry cross-check for the marketplace pin-staleness gate.

What the gate says is no choice of this file. It reads the facts, and the table
`decisions/registry_version.tsv` has the answer for each combination of them. The
table is what the program rattle/registry_version of ai-architect-mcp-codebase
prints, and that program is proved there. Nobody keeps a list of what is excused.

A word of the table is an order: `behind` asks for the release, `ask_again` asks the
registry once more, `pass` ends without a word, and `notice_` and `fail_` begin the
others. The proof reads the words by the same rule (its proofs/Words.antt).

source: ADR-0756 (server.json), ADR-1147 (the rule)"""

from __future__ import annotations

import re
import sys
import urllib.parse
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

# See marketplace_pins_semver.py's identical bootstrap comment.
_scripts_dir = str(Path(__file__).resolve().parent)
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)
from ci_decisions import decide  # noqa: E402
from marketplace_pins_github import (  # noqa: E402
    ReleaseRun,
    release_runs,
    tag_exists,
)
from marketplace_pins_http import NoAnswerError, OtherAnswerError, read_json  # noqa: E402
from marketplace_pins_manifests import read_manifest  # noqa: E402
from marketplace_pins_semver import compare_versions  # noqa: E402

REGISTRY_API = "https://registry.modelcontextprotocol.io/v0/servers"
OFFICIAL = "io.modelcontextprotocol.registry/official"

# The token of GitHub is not for the registry, so it is not among these.
REGISTRY_HEADERS = {"Accept": "application/json", "User-Agent": "pin-gate"}

# What GitHub says of a run that goes on by itself: made and not queued yet, queued, at
# the front of the queue, in progress. No other word excuses anything. A run that is
# `waiting` stands before a protection rule of its environment, such as an approval: a
# person has to act first, and a notice would hide that.
# source: https://docs.github.com/en/pull-requests/reference/status-checks
UNDER_WAY = frozenset({"requested", "queued", "pending", "in_progress"})

GITHUB_REPOSITORY = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?")

# What the gate prints for each answer of the table. {name}, {version} and {tag} are of
# this repository, {served} is what the registry has, {why} is why a fact is not read.
SAYS = {
    "notice_unanswered": "NOTICE: registry: {why}; {name} is not verified in this run",
    "notice_not_tagged": "NOTICE: registry: {name} serves {served}, this repository is "
    "at {version}: there is no tag {tag} yet",
    "notice_waits": "NOTICE: registry: {name} serves {served}, this repository is at "
    "{version}: it waits for the release of {tag}, which goes on",
    "fail_not_served": "REGISTRY_VERSION_STALE: {name}: the MCP registry serves "
    "{served}, this repository is at {version}, and no release of {tag} goes on",
    "fail_silent_since": "REGISTRY_VERSION_STALE: {name}: the MCP registry served "
    "{served}, this repository is at {version}, and no release of {tag} goes on; asked "
    "again, the registry gave {why}",
    "fail_newer": "REGISTRY_VERSION_AHEAD: {name}: the MCP registry serves {served}, "
    "and this repository is only at {version}",
    "fail_same_rank": "REGISTRY_VERSION_SAME_RANK: {name}: the MCP registry serves "
    "{served}, this repository is at {version}, and neither comes after the other: "
    "release another number",
    "fail_not_comparable": "REGISTRY_VERSION_NOT_COMPARABLE: {name}: the MCP registry "
    "serves {served!r}, this repository is at {version!r}, and one of the two is no "
    "semantic version",
    "fail_not_understood": "REGISTRY_NOT_UNDERSTOOD: {name}: the MCP registry "
    "answered {why}, so this gate checks nothing until it can read that",
    "fail_tag_unread": "REGISTRY_TAG_UNREAD: {name}: the MCP registry serves {served}, "
    "this repository is at {version}, and nothing says whether {tag} is there: {why}",
    "fail_runs_unread": "REGISTRY_RUNS_UNREAD: {name}: the MCP registry serves "
    "{served}, this repository is at {version}, and nothing says whether the release "
    "of {tag} goes on: {why}",
}


class Reading(NamedTuple):
    """What a service said, or why that is not known."""

    answered: bool
    understood: bool
    value: object
    why: str


def _read(ask: Callable[[], object]) -> Reading:
    try:
        return Reading(True, True, ask(), "")
    except NoAnswerError as silence:
        return Reading(False, False, None, f"no answer ({silence})")
    except OtherAnswerError as other:
        return Reading(True, False, None, str(other))


def latest_registry_version(name: str) -> str | None:
    """The version that the registry says is the latest of this server; None when it
    has none.

    source: https://registry.modelcontextprotocol.io/openapi.yaml, "List MCP servers":
    `version=latest` keeps the latest version of each server, and `search` finds each
    name that holds the text"""
    asked = urllib.parse.urlencode({"search": name, "version": "latest", "limit": 100})
    data = read_json(f"{REGISTRY_API}?{asked}", REGISTRY_HEADERS)
    try:
        mine = [e for e in data["servers"] if e["server"]["name"] == name]
        latest = [
            e["server"]["version"]
            for e in mine
            if e["_meta"][OFFICIAL]["isLatest"] is True
        ]
        more = data["metadata"].get("nextCursor")
    except (AttributeError, LookupError, TypeError) as other:
        raise OtherAnswerError("something that is not its list of servers") from other
    if len(latest) == 1 and isinstance(latest[0], str):
        return latest[0]
    if mine or more:
        raise OtherAnswerError(f"a list that does not say the latest version of {name}")
    return None


def _compared(version: str, registry: Reading) -> dict[str, bool]:
    """The facts of this answer of the registry, beside the repository's version."""
    there = registry.value
    order = compare_versions(there, version) if isinstance(there, str) else None
    return {
        "answered": registry.answered,
        "understood": registry.understood,
        "listed": there is not None,
        "same_text": there == version,
        "comparable": order is not None,
        "newer": order == 1,
        "older": order == -1,
    }


def _counts(run: ReleaseRun, tag: str) -> bool:
    """Whether this run is one that the push of the tag started and that goes on."""
    weight = decide(
        "registry_version",
        "run",
        by_push=run.event == "push",
        of_the_tag=run.branch == tag,
        under_way=run.status in UNDER_WAY,
    )
    return weight == "counts"


def _repository(url: object) -> str:
    found = GITHUB_REPOSITORY.fullmatch(url) if isinstance(url, str) else None
    if not found:
        raise OtherAnswerError("server.json names no repository of GitHub")
    return found[1]


def _release(repository: object, tag: str) -> tuple[str, str]:
    """What excuses a registry that is behind, and why a fact of it is not read. The
    runs are asked only when the tag is there."""
    there = _read(lambda: tag_exists(_repository(repository), tag))
    runs = lru_cache(lambda: _read(lambda: release_runs(_repository(repository), tag)))
    said = decide(
        "registry_version",
        "release",
        tag_read=there.understood,
        tagged=there.value is True,
        runs_read=lambda: runs().understood,
        some_run_going=lambda: any(_counts(run, tag) for run in runs().value),
    )
    return said, runs().why if said == "fail_runs_unread" else there.why


def check_registry_version(name: str, version: str, repository: object):
    """(failure, notice) of this server, whose repository has this version. Both are
    None when the registry serves the same one."""
    tag = f"v{version}"
    registry = _read(lambda: latest_registry_version(name))
    served, why = registry.value, registry.why
    said = decide("registry_version", "served", **_compared(version, registry))
    if said == "behind":
        said, why = _release(repository, tag)
    if said == "ask_again":
        # The release can have ended since the first question, and the registry answers
        # from a cache.
        again = _read(lambda: latest_registry_version(name))
        said = decide("registry_version", "again", **_compared(version, again))
        # Without a new answer, the first one is what is known.
        served, why = (again.value if again.understood else served), again.why
    if said == "pass":
        return None, None
    served = "no version" if served is None else served
    text = SAYS[said].format(
        name=name, version=version, tag=tag, served=served, why=why
    )
    return (None, text) if said.startswith("notice_") else (text, None)


# source: ADR-0756
SERVER_JSON_DESCRIPTION_MIN_LENGTH = 1
SERVER_JSON_DESCRIPTION_MAX_LENGTH = 100


def _repository_fault(manifest: dict) -> list[str]:
    """What the registry would refuse in `repository`, which may be absent.

    source: https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json,
    `Repository`"""
    if "repository" not in manifest:
        return []
    repository = manifest["repository"]
    if isinstance(repository, dict) and all(
        isinstance(repository.get(key), str) for key in ("url", "source")
    ):
        return []
    return [
        f"SERVER_JSON_REPOSITORY_INVALID: server.json gives {repository!r} as its "
        f"repository; the MCP registry schema requires an object with a `url` and a "
        f"`source`"
    ]


def check_server_json_schema(root: Path) -> list[str]:
    """Offline, schema-derived validity checks on server.json's own fields
        — distinct from check_registry_version's cross-repo VERSION check.
        Catches the class of defect that produces a 422 at publish time (schema
        violation), which a version-only comparison cannot see: a server.json
        can have the exactly-correct version and still be unpublishable.

    source: ADR-0756 (the description), ADR-1147 (the repository)"""
    manifest, unread = read_manifest(root / "server.json")
    if unread:
        return []
    failures = _repository_fault(manifest)
    description = manifest.get("description")
    length = len(description) if isinstance(description, str) else 0
    if length > SERVER_JSON_DESCRIPTION_MAX_LENGTH:
        failures.append(
            f"SERVER_JSON_DESCRIPTION_TOO_LONG: server.json description is "
            f"{length} chars; the MCP registry schema caps it at "
            f"{SERVER_JSON_DESCRIPTION_MAX_LENGTH} — a tag cut from this "
            f"tree cannot be published (422) and there is no way to publish "
            f"an already-tagged violation after the fact, only a new tag"
        )
    if length < SERVER_JSON_DESCRIPTION_MIN_LENGTH:
        failures.append(
            f"SERVER_JSON_DESCRIPTION_TOO_SHORT: server.json description is "
            f"empty or no text; the MCP registry schema requires at least "
            f"{SERVER_JSON_DESCRIPTION_MIN_LENGTH} char"
        )
    return failures


def check_registry_surface(root: Path, primary_pin: str):
    """Cross-check server.json's own registry `name` against what the
        public MCP registry actually serves, AND server.json's own schema
        validity (description length, form of the repository).

    source: ADR-0756 (what is compared), ADR-1147 (no file, and no name)"""
    failures = check_server_json_schema(root)
    manifest, _ = read_manifest(root / "server.json")
    name = manifest.get("name")
    if not (name and isinstance(name, str)):
        # Nothing could be compared, in this run or in any later one.
        unnamed = (
            "REGISTRY_NAME_MISSING: no server.json with a name to ask the registry for"
        )
        return [*failures, unnamed], []
    repository = manifest.get("repository")
    url = repository.get("url") if isinstance(repository, dict) else None
    failure, notice = check_registry_version(name, primary_pin, url)
    return failures + [failure] * bool(failure), [notice] * bool(notice)
