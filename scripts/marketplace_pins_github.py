"""What GitHub says of a version and of a commit that the marketplace pins.

What the gate says of a pin is no choice of this file. It reads the facts, and the
table `decisions/registry_version.tsv` has the answer for each combination of them, as
it has for the MCP registry (marketplace_pins_registry.py, which says what the words of
the table ask for). A pin passes once GitHub said that it is the latest release, and a
commit once GitHub said that it is on the default branch. Nothing else is good: there is
no notice for a pin that nobody could verify, and no list of what is excused. Whether
the two are the same thing is asked in marketplace_pins_names.py.

source: ADR-0753 (what is compared), ADR-1147 (the rule)"""

from __future__ import annotations

import re
import sys
import urllib.parse
from pathlib import Path

# See marketplace_pins_semver.py's identical bootstrap comment.
_scripts_dir = str(Path(__file__).resolve().parent)
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)
from ci_decisions import decide  # noqa: E402
from marketplace_pins_http import (  # noqa: E402
    NotThereError,
    OtherAnswerError,
    api_headers,
    read,
    read_json,
)
from marketplace_pins_semver import parse_semver  # noqa: E402

REPOSITORY = re.compile(r"[\w.-]+/[\w.-]+")
SHA_DISPLAY_LEN = 12  # source: ADR-0753

# What GitHub says that the pinned commit is to the default branch, and which of these
# are in its history.
# source: https://docs.github.com/en/rest/commits/commits#compare-two-commits, `status`
RELATIONS = ("identical", "behind", "ahead", "diverged")
REACHABLE_FROM_DEFAULT = frozenset({"identical", "behind"})

# How the failures begin that say that nobody answered: the same run can pass later.
UNANSWERED = "PIN_UNANSWERED: "

# What the gate prints for each answer of the table. {pin} and {short} are what the
# marketplace gives, {latest}, {missed}, {status} and {base} what GitHub has, {why} is
# why a fact is not read.
SAYS = {
    "unanswered_releases": UNANSWERED + "{name}: GitHub gave {why} when it was asked "
    "for the releases of {repo}, so nobody knows whether {pin} is the latest",
    "unanswered_commit": UNANSWERED + "{name}: GitHub gave {why} when it was asked for "
    "{repo}@{short}, so nobody knows whether it is on the default branch",
    "fail_releases_unread": "PIN_RELEASES_UNREAD: {name}: nothing says which releases "
    "{repo} has: {why}",
    "fail_commit_unread": "PIN_SHA_UNREAD: {name}: nothing says whether {repo}@{short} "
    "is on the default branch: {why}",
    "fail_no_repository": "PIN_REPOSITORY_MISSING: {name}: GitHub has no repository "
    "{repo} that this gate can see",
    "fail_not_comparable": "UNPARSEABLE: {name}: pin={pin!r} latest={latest!r}",
    "fail_unpublished": "PIN_VERSION_UNPUBLISHED: {name}: pins {pin} but {repo} has no "
    "matching release (latest published is {latest})",
    "fail_behind": "PIN_BEHIND_RELEASE: {name}: pins {pin}, {repo} latest is {latest} "
    "({missed} release(s) never delivered)",
    "fail_commit_absent": "PIN_SHA_UNREACHABLE: {name}: {repo} does not resolve commit "
    "{short} (absent from the repository)",
    "fail_commit_outside": "PIN_SHA_UNREACHABLE: {name}: {repo}@{short} is '{status}' "
    "of {base} — the pin targets a commit outside the default branch (an unmerged PR "
    "head stops resolving once that PR is squashed)",
}


def list_release_tags(repo: str) -> list[str] | None:
    """Raw tag_name of every published release (<=100); None when GitHub has no such
    repository. One without a release has an empty list.

    source: ADR-0753"""
    asked = f"https://api.github.com/repos/{repo}/releases?per_page=100"
    try:
        releases = read_json(asked, api_headers())
        tags = [release["tag_name"] for release in releases]
    except NotThereError:
        return None
    except (LookupError, TypeError) as other:
        raise OtherAnswerError("not a list of releases") from other
    if not all(isinstance(tag, str) for tag in tags):
        raise OtherAnswerError("a release without a tag")
    return tags


def default_branch(repo: str) -> str | None:
    """Repo's default branch; None when the repo does not resolve (404)."""
    try:
        found = read_json(f"https://api.github.com/repos/{repo}", api_headers())
        base = found["default_branch"]
    except NotThereError:
        return None
    except (LookupError, TypeError) as other:
        raise OtherAnswerError("not a repository") from other
    if not isinstance(base, str):
        raise OtherAnswerError("a repository without a default branch")
    return base


def compare_status(repo: str, base: str, head: str) -> str | None:
    """Comparison status of head vs base; None when head does not resolve."""
    ends = "...".join(urllib.parse.quote(end, safe="") for end in (base, head))
    asked = f"https://api.github.com/repos/{repo}/compare/{ends}"
    try:
        status = read_json(asked, api_headers())["status"]
    except NotThereError:
        return None
    except (LookupError, TypeError) as other:
        raise OtherAnswerError("not a comparison") from other
    if status not in RELATIONS:
        raise OtherAnswerError("a comparison without its status")
    return status


def compare_with_default(
    repo: str, sha: str, branch=default_branch, compare=compare_status
) -> tuple[str, str | None] | None:
    """The default branch and what this commit is to it; None without a repository."""
    base = branch(repo)
    return None if base is None else (base, compare(repo, base, sha))


def check_pin_sha(
    name: str, repo: str, sha: str, branch=default_branch, compare=compare_status
) -> str | None:
    """What is wrong with the commit that this plugin is pinned at, or None."""
    github = read(lambda: compare_with_default(repo, sha, branch, compare))
    base, status = github.value or (None, None)
    word = decide(
        "registry_version",
        "commit",
        answered=github.answered,
        understood=github.understood,
        found=github.value is not None,
        there=status is not None,
        reachable=status in REACHABLE_FROM_DEFAULT,
    )
    if word == "pass":
        return None
    short = sha[:SHA_DISPLAY_LEN]
    return SAYS[word].format(
        name=name, repo=repo, short=short, base=base, status=status, why=github.why
    )


def check_github_pin(
    name: str, repo: str, pin: str, list_tags=list_release_tags
) -> str | None:
    """What is wrong with the version that this plugin is pinned at, or None. Two
    questions: is there a release of this version, and is it the latest one?

    source: ADR-0753"""
    github = read(lambda: list_tags(repo))
    tags, pinned = github.value or [], parse_semver(pin)
    versions = [(v, t) for t in tags if (v := parse_semver(t))]
    later = [v for v, _ in versions if pinned and v > pinned]
    word = decide(
        "registry_version",
        "pin",
        answered=github.answered,
        understood=github.understood,
        found=github.value is not None,
        comparable=pinned is not None and bool(versions or not tags),
        published=pinned in [v for v, _ in versions],
        latest=not later,
    )
    if word == "pass":
        return None
    latest = max(versions)[1] if versions else next(iter(tags), "none")
    return SAYS[word].format(
        name=name,
        repo=repo,
        pin=pin,
        latest=latest,
        missed=len(later),
        why=github.why,
    )


def reference_exists(repo: str, kind: str, name: str) -> bool:
    """Whether the repository has this tag (`tags`) or this branch (`heads`). GitHub
    answers every one that begins with the text, and an empty list when none does: an
    absence is said, never guessed.

    source: https://docs.github.com/en/rest/git/refs, "List matching references"
    """
    asked = urllib.parse.quote(name, safe="")
    found = read_json(
        f"https://api.github.com/repos/{repo}/git/matching-refs/{kind}/{asked}",
        api_headers(),
    )
    if not isinstance(found, list):
        raise OtherAnswerError("not a list of references")
    try:
        return f"refs/{kind}/{name}" in [reference["ref"] for reference in found]
    except (LookupError, TypeError) as other:
        raise OtherAnswerError("not a list of references") from other
