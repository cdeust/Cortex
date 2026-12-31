"""Which files a fact is about, and which line proves it is still true."""

from __future__ import annotations

import pytest

from mcp_server.core.history_model import PITFALL, Anchor, HistoryFact
from mcp_server.core.history_scope import is_noise, is_test, pick_anchors, scope_paths
from scripts.secret_corpus import samples


def _paths(claim: str, paths: tuple[str, ...], *alive: str) -> tuple[str, ...]:
    fact = HistoryFact(PITFALL, claim, "the quote", "commit:1", "", paths=paths)
    return scope_paths(fact, frozenset(alive))


def test_the_files_the_words_name_come_before_the_files_the_commit_changed():
    changed = ("src/upload.py", "src/pool.py", "tests/test_pool.py", "CHANGELOG.md")
    assert _paths("the upload fails", changed, *changed) == ("src/upload.py",)
    assert _paths("it fails", changed, *changed) == ("src/upload.py", "src/pool.py")


@pytest.mark.parametrize(
    ("words", "named"),
    [
        ("src/net/pool.py leaks", True),
        ("pool.py leaks", True),
        ("the pool leaks", True),
        ("the pools leak", False),
        ("the connection_pool leaks", False),
    ],
)
def test_a_file_is_named_by_its_path_its_name_or_its_stem(words, named):
    changed = ("src/net/pool.py", "src/a.py")
    assert _paths(words, changed, *changed) == (changed[:1] if named else changed)


def test_a_stem_that_is_an_ordinary_word_names_no_file():
    # Three letters are a word like another; so is the first part of a longer name.
    for path, words in ("src/api.py", "the api"), ("src/config.prod.py", "the config"):
        changed = (path, "src/a.py")
        assert _paths(f"{words} is slow", changed, *changed) == changed


def test_eight_files_are_still_about_something():
    changed = tuple(f"src/m{n}.py" for n in range(8))
    assert _paths("it fails", changed, *changed) == changed


def test_a_wide_commit_is_about_no_file_in_particular():
    changed = tuple(f"src/m{n}.py" for n in range(9))
    assert _paths("it fails", changed, *changed) == ()


def test_a_dead_file_is_kept_only_when_none_is_left():
    changed = ("src/a.py", "src/b.py")
    assert _paths("it fails", changed, "src/b.py") == ("src/b.py",)
    assert _paths("it fails", changed) == changed


def test_what_a_release_touches_and_what_a_test_is():
    assert is_noise("CHANGELOG.md") and is_noise("uv.lock") and not is_noise("a.py")
    assert is_test("tests/a.py") and is_test("a_test.go") and not is_test("attest.py")


def _anchor(line: str, **more) -> tuple[Anchor, ...]:
    return pick_anchors({"a.py": [line]}, {"a.py": [line], **more})


def test_a_telling_line_still_there_once_is_an_anchor():
    line = "return retry_upload(connection, attempts)"
    assert _anchor(line) == (Anchor("a.py", line),)
    assert pick_anchors({"a.py": [line]}, {"a.py": [line, line]}) == ()
    assert pick_anchors({"a.py": [line]}, {"a.py": ["other"]}) == ()
    assert pick_anchors({"a.py": [line]}, {"a.py": [line]}, {line}) == ()
    assert pick_anchors({"a.py": [line]}, {}) == ()
    assert _anchor("return x") == ()
    assert _anchor("retry(connection)") == (Anchor("a.py", "retry(connection)"),)


@pytest.mark.parametrize(
    ("told", "other"),
    [
        ("retry_upload(connection, attempts)", "abort(connection)"),  # says more
        ("retry_upload(connection)", "drop_the_upload(connection)"),  # as much, shorter
        ("abort(connection)", "retry(connection)"),  # either: always the same one
    ],
)
def test_the_most_telling_line_is_the_anchor(told, other):
    lines = {"a.py": [other, told]}
    assert pick_anchors(lines, lines) == (Anchor("a.py", told),)


def test_three_files_are_enough_to_see_a_rewrite():
    lines = {f"{name}.py": [f"retry_{name}(connection)"] for name in "abcd"}
    assert [a.path for a in pick_anchors(lines, lines)] == ["a.py", "b.py", "c.py"]


@pytest.mark.parametrize(
    "line",
    [
        '__author__ = "jane.roe@example.com"  # maintainer',
        'connect(host, password="hunter2hunter2", retries=3)',
        *(text for text, _secret in samples().values() if "\n" not in text),
    ],
)
def test_an_address_or_a_secret_is_never_an_anchor(line):
    other = "return retry_upload(connection)"
    found = pick_anchors({"a.py": [line, other]}, {"a.py": [line, other]})
    assert found == (Anchor("a.py", other),)
