"""Shared HTTP plumbing for the marketplace pin-staleness gate.

What tells a service that did not answer from one that refused is no rule of this file:
ci_no_answer.py has it, for each program that asks. The gate waits for nothing. It fails
on a silence, and is started again.

source: ADR-0754"""

from __future__ import annotations

import http.client
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

# See marketplace_pins_semver.py's identical bootstrap comment.
_scripts_dir = str(Path(__file__).resolve().parent)
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)
from ci_no_answer import is_silent, is_silent_elsewhere, told  # noqa: E402

API_TIMEOUT_S = 15  # source: ADR-0754

# source: ADR-0754
HTTP_NOT_FOUND = 404

# The service of which ci_no_answer.py knows the words and the headers.
GITHUB = "api.github.com"


class NoAnswerError(Exception):
    """The service did not answer: the same question can get its answer later."""


class OtherAnswerError(Exception):
    """The service answered something else than what this gate reads."""


class NotThereError(OtherAnswerError):
    """The service answered that it has no such thing."""


def api_headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "pin-gate"}
    if token := os.environ.get("GITHUB_TOKEN", ""):
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _said(refusal: urllib.error.HTTPError) -> Exception:
    """What an answer with the status of an error is. Who gave it is who answered: a
    redirection can lead elsewhere."""
    status, said = refusal.code, f"HTTP {refusal.code}"
    if urllib.parse.urlsplit(refusal.geturl()).hostname == GITHUB:
        silent = is_silent(status, told(refusal), headers=refusal.headers)
    else:
        silent = is_silent_elsewhere(status, "")
    if silent:
        return NoAnswerError(said)
    return (NotThereError if status == HTTP_NOT_FOUND else OtherAnswerError)(said)


def read_json(url: str, headers: dict[str, str]) -> object:
    """What the service answers, or the error that says why there is no JSON of it."""
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=API_TIMEOUT_S) as response:
            body = response.read()
    except urllib.error.HTTPError as refusal:
        raise _said(refusal) from refusal
    except (OSError, http.client.HTTPException) as failure:
        if is_silent_elsewhere(None, str(failure)):
            raise NoAnswerError(failure.__class__.__name__) from failure
        # Whoever has another certificate is not known to be the service, and a person
        # has to see it.
        said = "a certificate, or a connection, that does not hold"
        raise OtherAnswerError(said) from failure
    try:
        return json.loads(body)
    except (ValueError, RecursionError) as text:
        raise OtherAnswerError("a text that is not JSON") from text


class Reading(NamedTuple):
    """What a service said, or why that is not known."""

    answered: bool
    understood: bool
    value: object
    why: str


def read(ask: Callable[[], object]) -> Reading:
    try:
        return Reading(True, True, ask(), "")
    except NoAnswerError as silence:
        return Reading(False, False, None, f"no answer ({silence})")
    except OtherAnswerError as other:
        return Reading(True, False, None, str(other))
