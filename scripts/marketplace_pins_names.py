"""What an entry of the marketplace pins of a plugin of GitHub, and whether its names
agree.

An entry announces a version, and Claude Code installs the commit of the entry (`sha`),
or else the branch or the tag that it gives (`ref`). Each of these can be good apart
while they are not the same thing: the latest version beside the commit of another one.
So the tag of the version has to be the commit that is installed, and a ref beside a
commit has to be that commit too, or a branch that has it. The table
`decisions/registry_version.tsv` has the answer for each combination of the facts, in
its sections `entry` and `name`. A version alone says where nothing is: the default
branch is installed, and only the version is judged.

source: ADR-1147 (the rule)"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import NamedTuple

# See marketplace_pins_semver.py's identical bootstrap comment.
_scripts_dir = str(Path(__file__).resolve().parent)
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)
from ci_decisions import decide  # noqa: E402
from marketplace_pins_github import (  # noqa: E402
    REPOSITORY,
    SHA_DISPLAY_LEN,
    UNANSWERED,
    check_github_pin,
    check_pin_sha,
    compare_status,
    compare_with_default,
    default_branch,
    list_release_tags,
    reference_exists,
)
from marketplace_pins_http import (  # noqa: E402
    NoAnswerError,
    OtherAnswerError,
    read,
)
from marketplace_pins_semver import parse_semver  # noqa: E402

# source: https://json.schemastore.org/claude-code-marketplace.json, `sha`
COMMIT = re.compile(r"[0-9a-f]{40}")

# What the gate prints for each answer of the table that is not good. {said} is the name
# and {beside} what it has to be, {status} is what GitHub says that {beside} is to it,
# and {why} is why a fact is not read.
SAYS = {
    "unanswered_name": UNANSWERED + "{name}: GitHub gave {why} when it was asked for "
    "the {said} of {repo}, so nobody knows whether it names {beside}",
    "fail_name_unread": "PIN_NAME_UNREAD: {name}: nothing says whether the {said} of "
    "{repo} names {beside}: {why}",
    "fail_name_absent": "PIN_NAME_MISSING: {name}: {repo} has no branch and no tag "
    "{text} that shares a history with {beside}",
    "fail_name_elsewhere": "PIN_NAME_ELSEWHERE: {name}: the {said} of {repo} does not "
    "name {beside}, which is '{status}' of it: what is installed is not what the "
    "marketplace announces",
}


class Name(NamedTuple):
    """A name that the entry gives: the tag of its version, or its ref."""

    kind: str
    text: str
    # What it has to name: the pinned commit, or the tag of the version.
    beside: str
    # Whether GitHub said that the release and the commit of the entry are there.
    known: bool


def once(ask: Callable) -> Callable:
    """`ask`, which is asked each of its questions once. An answer that did not come is
    kept too: every check of the entry reads the same."""
    held: dict[tuple, object] = {}

    def answer(*question: str) -> object:
        if question not in held:
            try:
                held[question] = ask(*question)
            except (NoAnswerError, OtherAnswerError) as error:
                held[question] = error
        if isinstance(held[question], Exception):
            raise held[question]
        return held[question]

    return answer


def what_is_pinned(pin: object, source: dict) -> str:
    """The word of the table for what an entry pins, `nothing` when it does not say. A
    version that is not given is the empty text."""
    return decide(
        "registry_version",
        "entry",
        has_version=pin != "",
        has_commit=source.get("sha") is not None,
        has_ref=source.get("ref") is not None,
    )


def fault_of(source: dict) -> str | None:
    """Why this source names nothing of GitHub, or None."""
    repo, sha, ref = (source.get(key) for key in ("repo", "sha", "ref"))
    if not isinstance(repo, str) or not REPOSITORY.fullmatch(repo):
        return "names no repository of GitHub as owner/name"
    if sha is not None and not (isinstance(sha, str) and COMMIT.fullmatch(sha)):
        return "has a sha that is not the 40 small letters and digits of a commit"
    if ref is not None and not (isinstance(ref, str) and ref):
        return "has a ref that is no name of a branch or of a tag"
    return None


def tag_of(pin: str, tags: list[str]) -> str | None:
    """The tag of the release of this version, or None."""
    version = parse_semver(pin)
    found = (tag for tag in tags if version and parse_semver(tag) == version)
    return next(found, None)


def check_name(entry: str, repo: str, it: Name, compare: Callable) -> str | None:
    """What is wrong with this name, or None."""

    def ask() -> tuple[str, str | None]:
        # Git takes the branch when a branch and a tag have one name.
        branch = it.kind == "ref" and reference_exists(repo, "heads", it.text)
        reference = f"refs/{'heads' if branch else 'tags'}/{it.text}"
        return "branch" if branch else "tag", compare(repo, reference, it.beside)

    github = cache(lambda: read(ask))
    a_commit = COMMIT.fullmatch(it.beside) is not None
    word = decide(
        "registry_version",
        "name",
        known=it.known,
        answered=lambda: github().answered,
        understood=lambda: github().understood,
        there=lambda: github().value[1] is not None,
        same=lambda: github().value[1] == "identical",
        # Without a commit the end of the ref is what is installed.
        moves=lambda: a_commit and github().value[0] == "branch",
        holds=lambda: github().value[1] == "behind",
    )
    if word in ("pass", "told"):
        return None
    kind, status = github().value or (it.kind, None)
    tag = it.beside.removeprefix("refs/tags/")
    return SAYS[word].format(
        name=entry,
        repo=repo,
        said=f"{kind} {it.text}",
        text=it.text,
        beside=f"commit {tag[:SHA_DISPLAY_LEN]}" if a_commit else f"the tag {tag}",
        status=status,
        why=github().why,
    )


def check_github_source(name: str, pin: str, source: dict, pins: str) -> list[str]:
    """What is wrong with a plugin of GitHub, for which `what_is_pinned` said `pins`.

    A version and a commit fail apart: the commit of #351 was unreachable while its
    version was the latest."""
    if fault := fault_of(source):
        return [f"UNRECOGNIZED_SOURCE: {name}: source {source!r} {fault}"]
    repo, sha, ref = (source.get(key) for key in ("repo", "sha", "ref"))
    tags, branch, compare = map(
        once, (list_release_tags, default_branch, compare_status)
    )
    said, names, tag = [], [], None
    if pin:
        said.append(check_github_pin(name, repo, pin, tags))
        tag = tag_of(pin, read(lambda: tags(repo)).value or [])
    if pins == "commit":
        said.append(check_pin_sha(name, repo, sha, branch, compare))
        place = read(lambda: compare_with_default(repo, sha, branch, compare)).value
        there = place is not None and place[1] is not None
        if pin:
            names.append(Name("tag", str(tag), sha, there and tag is not None))
        if ref:
            names.append(Name("ref", ref, sha, there))
    elif pins == "ref":
        names.append(Name("ref", ref, f"refs/tags/{tag}", tag is not None))
    said += [check_name(name, repo, it, compare) for it in names]
    # Two questions can find one fault, as when the ref is the tag of the version.
    return [*dict.fromkeys(failure for failure in said if failure)]
