"""What cleaning takes out of a history event, and what it must leave."""

from __future__ import annotations

import pytest

from mcp_server.core.history_model import quoted_in
from mcp_server.core.history_text import clean_text, cleaned, is_clean, sentences
from scripts.secret_corpus import samples

_CORPUS = samples()

_PEOPLE = [
    "Co-Authored-By: Jane Roe <jane@example.com>",
    "co-authored-by: Jane Roe",
    "Signed-off-by: Jane Roe <jane@example.com>",
    "Reviewed-by: Jane Roe",
    "Tested-by: Jane Roe\nAcked-by: Jane Roe",
    "Mentored-by: Jane Roe",
    "Based-on-patch-by: Jane Roe",
    "Cc: Jane Roe <jane@example.com>",
    "> Reviewed-by: Jane Roe",
    "- Helped-by: Jane Roe",
    "**Reported-by:** Jane Roe",
    "Suggested-by: Jane\n  Roe <jane@example.com>",
    "Author: Jane Roe",
    "Thanks-to: Jane Roe",
    "On-behalf-of: @org <jane@example.com>",
    "Claude-Session: https://example.com/Jane",
]


@pytest.mark.parametrize("trailer", _PEOPLE)
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_a_people_trailer_is_dropped(trailer, newline):
    text = f"The cache was cold.\n\n{trailer}\nFixes: #12".replace("\n", newline)
    kept = clean_text(text)
    assert "Jane" not in kept and "Roe" not in kept
    assert kept.startswith("The cache was cold.") and kept.endswith("Fixes: #12")


@pytest.mark.parametrize(
    "line",
    [
        "Fixes: #12",
        "Refs: ADR-1148",
        "Introduced-by: 1a2b3c4",
        "Caused-by: a race between two writers",
        "The queue is drained step-by-step: first the head.",
    ],
)
def test_a_line_about_the_change_stays(line):
    assert clean_text(f"title\n\n{line}") == f"title\n\n{line}"


@pytest.mark.parametrize(
    "address",
    [
        "jane@example.com",
        "<jane.roe+git@mail.example.co.uk>",
        "o'neil@example.org",
        "root@10.0.0.1",
        "jane@users.noreply.example.com",
        "jané@exämple.com",
    ],
)
def test_an_address_is_dropped_and_the_sentence_keeps_its_end(address):
    kept = clean_text(f"Ask {address}. The cache was cold.")
    assert "@" not in kept
    assert kept.endswith(". The cache was cold.")


@pytest.mark.parametrize(
    "text",
    [
        "Pin lodash@4.17.21 and actions/checkout@v4.1.2 now.",
        "The @lru_cache decorator holds the store.",
        "matrix a @ b is wrong",
    ],
)
def test_a_version_or_a_decorator_is_not_an_address(text):
    assert clean_text(text) == text


def test_a_long_run_of_letters_is_cleaned_at_once():
    text = "a" * 200_000
    assert clean_text(text) == text


def test_a_hidden_comment_is_dropped():
    assert clean_text("seen <!-- template\ntext --> end") == "seen  end"


@pytest.mark.parametrize("rule_id", sorted(_CORPUS))
def test_a_secret_is_dropped(rule_id):
    text, secret = _CORPUS[rule_id]
    assert secret not in cleaned(f"The token leaked.\n\n{text}")
    assert not is_clean(text)


def test_cleaning_twice_changes_nothing():
    text = "\n".join([*_PEOPLE, *(t for t, _s in _CORPUS.values()), "x@y.org x"])
    once = cleaned(text)
    assert cleaned(once) == once


def test_a_sentence_is_words_of_the_text():
    text = (
        "# Title\n\nThe lock is kept,\ne.g. for v3.11. It is not blocking!\n"
        "- first item\n- second one. With two parts\n\n```\ncode. Not Prose.\n```\n"
        "1. counted?  Yes"
    )
    found = sentences(text)
    assert found[:2] == [
        "The lock is kept, e.g. for v3.11.",
        "It is not blocking!",
    ]
    assert not any("code" in s or "Title" in s for s in found)
    assert all(quoted_in(s, text) for s in found)
