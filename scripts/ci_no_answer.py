"""What a program knows when a service did not give what it was asked for: that the
request is refused, which no wait changes, or nothing, and then the same question can
get its answer later (ADR-0061, point 8).

This file finds the facts in the status, the headers and the words of the answer. The
table `decisions/no_answer.tsv` has the word for each combination of them. It is what
the program rattle/no_answer of ai-architect-mcp-codebase prints, and that program is
proved there (its ADR-0064).

Nobody waits here. A limit of GitHub can last an hour, and a machine would wait with it.
The program ends with SILENCE, and job-retry.yml of that repository starts its job again
after a wait as long as the run has lasted by then, so about twice the one before. That
holds no machine, and it is the exponential wait that GitHub asks for past a limit.

Standard library only: the jobs that ask install nothing. Cortex has a copy of this
file.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from http.client import HTTPException
from types import MappingProxyType
from typing import NamedTuple
from urllib.error import HTTPError

from ci_decisions import decide

# What a program writes on its job when it ends for want of an answer.
# scripts/ci_job_retry.py reads it.
SILENCE = "::notice title=No answer::GITHUB"

# The statuses that say that the request is at fault, and the two of them that say to
# send it again later. 501 and 505 are of the 500s and refuse the request too, for its
# method and for its version.
# source: RFC 9110, sections 15.5 ("the client seems to have erred"), 15.5.9, 15.6.2 and
# 15.6.6; RFC 6585, section 4
BLAMES = (*range(400, 500), 501, 505)
LATER = (408, 429)

# GitHub answers 403 as well as 429 past a limit, and says it in its words, by the time
# after which to ask again, or by a quota of which nothing is left. It also says that
# comments come too quickly.
# source:
# https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api,
# "Exceeding the rate limit" and "Checking the status of your rate limit"
FORBIDDEN = 403
TIME, QUOTA = "retry-after", "x-ratelimit-remaining"
TOO_MUCH = re.compile(r"rate limit|submitted too quickly", re.IGNORECASE)

# To a merge it answers 405 when main moved under it, or while checks that main requires
# have not ended, one by its name and several by their number; if one of them failed it
# says that too, and no wait changes it. It answers 409 when the head is not the one
# that was sent, and also for a while after a push of that very head. While it works on
# a request that got no answer, it says to the next one that a merge is in progress
# (405). A push that it refuses has the same words, "Required status check "gate" is
# expected", and no wait changes that one: only the merge has these statuses.
# source: https://docs.trunk.io/merge-queue/reference/github-api-failures;
# https://github.com/renovatebot/renovate, lib/modules/platform/github/index.ts,
# `Required status check ".+" is expected`; the messages of GitHub quoted in
# nextcloud/circles#3241, spacedentist/spr#154, BernydotJar/LUMA#104 ("5 expected and 1
# failing"), mpaulosky/Auth0-Management#233 and elastic/oblt-aw#2367 (409),
# Ovis-Gestao-de-Ovinos/ovis-site#51 (502, then 405)
OF_A_MERGE = (405, 409)
IN_PROGRESS = "Merge already in progress"
NOT_YET = re.compile(
    rf"(?:Base|Head) branch was modified|{IN_PROGRESS}"
    r"|Required status checks? (?!(?s:.)*\bfailing\b).*\b(?:expected|pending)\b",
    re.IGNORECASE,
)
# The error of GraphQL that is a failure of GitHub.
# source: https://github.com/octokit/plugin-retry.js, src/wrap-request.ts
BROKE = "Something went wrong while executing your query"

# What decides whatever a tool says of the network beside it: a person has to see it,
# and nothing asks for the same thing again. The tool looked at who answered, or at what
# came, and refused it.
# source: curl, git, ssh, cargo, rustup, npm, pip, apt, gh and Bazel against a server
# with a certificate that nobody signed, and with a file that was not the one of its
# digest, 24 December 2026; https://github.com/Debian/apt, apt-pkg/acquire-item.cc, "GPG
# error"
DISTRUST = (
    r"(?i:(?<!signing )certificate)|Host key verification failed"
    # The launcher, bin/ensure-binary.sh, could not get the checksum.
    r"|[Cc]hecksum(?! unavailable)|EINTEGRITY|Hash Sum mismatch|DO NOT MATCH THE HASHES"
    r"|is not signed|GPG error"
)
# Or the server let the tool in, or did not, and said no: a rule of the repository, and
# git by ssh. pip begins a line with ERROR too, and says "fatal" of nothing. One that
# ends a session of ssh gives a number for its reason, and a reason that is not its own
# trouble is about who asks, as 11 is, which says no more than that it ended it. So is
# an alert of TLS, but for the one of an error of its own, and an end of HTTP/2 that
# asks for another version or cipher.
# source:
# https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/
# managing-rulesets/troubleshooting-rules; https://github.com/git/git,
# builtin/receive-pack.c and connect.c; https://github.com/openssh/openssh-portable,
# sshconnect2.c and auth.c; and ssh against a server that said each; RFC 4253, section
# 11.1; RFC 8446, section 6.2, and curl and git against a server that sent the alerts,
# 25 December 2026; RFC 9113, section 7, and https://github.com/hyperium/h2,
# src/frame/reason.rs; for a push that is too big, https://github.com/git/git,
# builtin/index-pack.c
SERVER_SAID_NO = (
    r"\bGH\d{3}: |\((?:push|protected branch hook) declined|remote error: "
    r"|^ERROR: (?=(?s:.)*^fatal: )|Permission denied \("
    r"|Too many authentication failures"
    r"|^Received disconnect from \S+ port \d+:(?!(?:7|1[02]): )"
    r"|(?:(?:ssl|tls)v\d+|ssl/tls) alert (?!internal error)"
    r"|\b(?:HTTP_1_1_REQUIRED|INADEQUATE_SECURITY)\b|endpoint requires HTTP/1\.1"
    r"|security properties do not meet minimum requirements"
    r"|remote: fatal: pack exceeds maximum allowed size"
)
# Or what came was built or installed, and failed there, whatever its own output holds.
# source: cargo 1.97 and apt 2.8, measured with a crate that does not compile, one whose
# build script fails, and a package whose script fails, 24 December 2026
DOES_NOT_WORK = (
    r"could not compile `|failed to run custom build command"
    r"|Sub-process \S*/dpkg returned an error code"
)
REFUSAL = re.compile("|".join((DISTRUST, SERVER_SAID_NO, DOES_NOT_WORK)), re.MULTILINE)


class Heard(NamedTuple):
    """What came in place of the answer that was asked for."""

    status: int | None
    # Whether a text without a status is that of an answer, and about the request.
    blames: bool
    # What the program that asked says, in which a refusal is looked for.
    text: str
    # What the service said beside its status. None: nobody told what it means.
    words: str | None
    headers: Mapping[str, str] = MappingProxyType({})


def says_nothing(it: Heard) -> bool:
    """Whether nothing is known of what was asked, so that a later answer can say it."""
    words = it.words or ""
    merges_later = it.status in OF_A_MERGE and NOT_YET.search(words) is not None
    word = decide(
        "no_answer",
        "reply",
        refused=REFUSAL.search(it.text) is not None,
        blames_request=it.status in BLAMES if it.status else it.blames,
        asks_later=it.status in LATER,
        known=it.words is not None,
        for_now=merges_later or TOO_MUCH.search(words) is not None,
        forbids=it.status == FORBIDDEN,
        gives_a_time=TIME in it.headers,
        spent=it.headers.get(QUOTA) == "0",
    )
    return word == "silent"


def is_silent(
    status: int | None,
    message: str,
    said: bool = False,
    headers: Mapping[str, str] | None = None,
) -> bool:
    """Whether an answer of GitHub other than the one asked for says nothing of what was
    asked. Of a refusal, a wait changes nothing: the credential is wrong, the permission
    is missing, the thing is not there. `said`: there is no status, and the message is
    that of an answer. The message decides nothing but that, and no caller prints it."""
    blames = said and BROKE not in message
    return says_nothing(Heard(status, blames, message, message, headers or {}))


def is_silent_elsewhere(status: int | None, failure: str) -> bool:
    """The same of a service of which nothing is known but the statuses of HTTP.
    `failure` is what the program that asked says of a connection without a status."""
    return says_nothing(Heard(status, False, failure, None))


def told(refused: HTTPError) -> str:
    """What the body of a refused answer of GitHub says, for is_silent alone."""
    try:
        return str(json.loads(refused.read())["message"])
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        return ""
