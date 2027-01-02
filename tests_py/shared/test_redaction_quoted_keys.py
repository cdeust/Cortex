"""A key written in quotes is a key too: JSON and Python literals (ADR-1161).

``password: value`` was masked and ``"password": "value"`` was not: the rule
could not step over the quote that closes the key. Every value here is under
gitleaks' entropy floor, so only Cortex's own shape can mask it.
"""

from __future__ import annotations

import ast
import json

import pytest

from mcp_server.shared.redaction_gate import redact_text

KEYS = ["password", "TOKEN", "api_key", "secret", "client-secret", "private-key"]
VALUES = [
    "Hunter2Hunter2",
    "correct horse battery staple",
    'quote"inside',
    "it's-inside",
    "ends-with\\",
    "back\\slash",
    "pässwörd",
    "four",
]


@pytest.mark.parametrize("key", KEYS)
def test_a_quoted_key_is_an_assignment_key(key):
    assert redact_text(f'{{"{key}": "Hunter2Hunter2"}}') == f'{{"{key}": "[REDACTED]"}}'


@pytest.mark.parametrize("value", VALUES)
@pytest.mark.parametrize("ascii_only", [True, False])
@pytest.mark.parametrize("separators", [(", ", ": "), (",", ":")])
def test_json_loses_the_value_and_nothing_else(value, ascii_only, separators):
    data = {"user": "bob", "password": value, "port": 5432}
    options = {"ensure_ascii": ascii_only, "separators": separators}
    redacted = redact_text(json.dumps(data, **options))
    assert json.loads(redacted) == {**data, "password": "[REDACTED]"}


@pytest.mark.parametrize("value", VALUES)
@pytest.mark.parametrize("inner_ascii", [True, False])
@pytest.mark.parametrize("outer_ascii", [True, False])
def test_json_held_in_a_json_string_too(value, inner_ascii, outer_ascii):
    """A tool output is often JSON that carries JSON in one of its strings."""
    inner = {"user": "bob", "password": value, "port": 5432}
    body = json.dumps(inner, ensure_ascii=inner_ascii)
    outer = json.dumps({"body": body, "status": 200}, ensure_ascii=outer_ascii)
    redacted = json.loads(redact_text(outer))
    assert redacted["status"] == 200
    assert json.loads(redacted["body"]) == {**inner, "password": "[REDACTED]"}


@pytest.mark.parametrize("value", VALUES)
def test_a_python_literal_too(value):
    data = {"password": value, "port": 5432}
    redacted = redact_text(repr(data))
    assert ast.literal_eval(redacted) == {**data, "password": "[REDACTED]"}


@pytest.mark.parametrize(
    "text",
    [
        '{"secret": true, "size": 3}',  # the manifest of a Cortex backup
        '{"password": null, "token": 32910}',
        '{"token": self._sandbox_token}',
        '{"password": ""}',
        '{"password": "abc"}',
        '{"secrets": "inherit", "tokens": "12 used"}',
        '{"password": "[REDACTED:github-pat]"}',
        r'{"body": "{\"password\": \"[REDACTED:github-pat]\"}"}',
        r'{"body": "{\"password\": \"abc\"}"}',
        '\\"password\\": \\"no end on this line\n\\"other\\": \\"kept\\"',
    ],
)
def test_only_a_quoted_value_of_four_characters_is_masked(text):
    assert redact_text(text) == text


def test_a_value_ends_at_its_own_quote():
    rest = '"note": "kept", "password": "no end on this line\n"other": "kept"}'
    text = f'{{"token": "Hunter2Hunter2", {rest}'
    assert redact_text(text) == f'{{"token": "[REDACTED]", {rest}'


def test_masking_twice_changes_nothing_more():
    once = redact_text('{"password": "Hunter2Hunter2"}')
    assert redact_text(str(once)) == once
