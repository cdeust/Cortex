"""Shared HTTP plumbing for the marketplace pin-staleness gate.

source: ADR-0754"""

from __future__ import annotations

import http.client
import json
import os
import urllib.error
import urllib.request

API_TIMEOUT_S = 15  # source: ADR-0754

# source: ADR-0754
HTTP_NOT_FOUND = 404

# A refusal that says nothing of the question: the same one can get its answer later.
# source: https://www.rfc-editor.org/rfc/rfc9110, 15.5.9 (408) and 15.6 (5xx);
# https://www.rfc-editor.org/rfc/rfc6585, 4 (429)
ASK_AGAIN = frozenset({408, 429})
SERVER_ERRORS = 500  # source: RFC 9110, 15.6


class NoAnswerError(Exception):
    """The service did not answer: the same question can get its answer later."""


class OtherAnswerError(Exception):
    """The service answered something else than what this gate reads."""


def api_headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "pin-gate"}
    if token := os.environ.get("GITHUB_TOKEN", ""):
        headers["Authorization"] = f"Bearer {token}"
    return headers


def read_json(url: str, headers: dict[str, str]) -> object:
    """What the service answers, or the error that says why there is no JSON of it."""
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=API_TIMEOUT_S) as response:
            body = response.read()
    except urllib.error.HTTPError as refusal:
        said = f"HTTP {refusal.code}"
        if refusal.code in ASK_AGAIN or refusal.code >= SERVER_ERRORS:
            raise NoAnswerError(said) from refusal
        raise OtherAnswerError(said) from refusal
    except (OSError, http.client.HTTPException) as silence:
        raise NoAnswerError(silence.__class__.__name__) from silence
    try:
        return json.loads(body)
    except ValueError as text:
        raise OtherAnswerError("a text that is not JSON") from text
