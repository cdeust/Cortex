"""Tests for staleness file-reference extraction, incl. Windows paths.

source: RAPPORT_INSTALLATION_CORTEX_WINDOWS.md §5.6
"""

from __future__ import annotations

import pytest

from mcp_server.core.cited_files import (
    ABSENT,
    CHANGED,
    GONE,
    REMOVAL_TOLD,
    SAME,
    UNCOMPARED,
    UNREACHABLE,
)
from mcp_server.core.staleness import assess_staleness, extract_file_references


def test_extracts_unix_relative_path():
    refs = extract_file_references("see src/core/staleness.py for details")
    assert "src/core/staleness.py" in refs


def test_extracts_windows_relative_backslash_path():
    refs = extract_file_references("see src\\core\\staleness.py for details")
    # Normalized to forward slashes regardless of separator used.
    assert "src/core/staleness.py" in refs


def test_extracts_windows_drive_absolute_path():
    refs = extract_file_references(
        "memory references C:\\Users\\me\\proj\\app.py which is gone"
    )
    assert "C:/Users/me/proj/app.py" in refs


def test_backslash_and_forward_slash_dedupe_to_one_ref():
    content = "src/a.py and src\\a.py are the same file"
    refs = extract_file_references(content)
    assert refs.count("src/a.py") == 1
    assert "src\\a.py" not in refs


def test_excludes_urls():
    # A URL must yield no filesystem references at all (stronger than checking
    # for a single host substring, which CodeQL flags as incomplete URL
    # sanitization — py/incomplete-url-substring-sanitization).
    refs = extract_file_references("docs at https://example.com/page.html")
    assert refs == []


def test_zero_score_never_stale_at_threshold_zero():
    # Regression (I6-D6): threshold=0.0 ("flag anything with one missing
    # reference") must not flag a memory whose refs ALL resolve. The naive
    # `score >= threshold` boundary made 0.0 >= 0.0 true, permanently
    # blocking de-stale rehabilitation at this threshold.
    report = assess_staleness(
        memory_id=1,
        content="See real.py",
        statuses={"real.py": SAME},
        threshold=0.0,
    )
    assert report.staleness_score == 0.0
    assert report.is_stale is False


def test_any_gone_file_still_stale_at_threshold_zero():
    report = assess_staleness(
        memory_id=1,
        content="See src/missing.py",
        statuses={"src/missing.py": GONE},
        threshold=0.0,
    )
    assert report.staleness_score > 0.0
    assert report.is_stale is True


@pytest.mark.parametrize("end", [".", ".)", "]", ">", ";", "!", "?", "`.", "", ","])
def test_a_path_is_read_whatever_ends_its_sentence(end):
    """Defect 6 of the installed 4.24.0: "see config/settings.py." gave no path."""
    refs = extract_file_references(f"see config/settings.py{end}")
    assert refs == ["config/settings.py"]


def test_paths_separated_by_one_space_are_all_read():
    refs = extract_file_references("moved a/b.py c/d.py e/f.py together")
    assert refs == ["a/b.py", "c/d.py", "e/f.py"]


def test_a_windows_path_is_read_before_a_full_stop():
    assert extract_file_references(r"see src\core\app.py.") == ["src/core/app.py"]


@pytest.mark.parametrize(
    ("status", "stale", "label"),
    [
        (GONE, True, "missing_files: src/a.py"),
        (CHANGED, False, "changed_files: src/a.py"),
        (ABSENT, False, "missing_not_known_to_have_existed: src/a.py"),
        (REMOVAL_TOLD, False, "missing_as_told: src/a.py"),
        (UNREACHABLE, False, "project_not_on_this_machine: src/a.py"),
        (UNCOMPARED, False, "not_compared: src/a.py"),
        (SAME, False, "all_refs_valid"),
    ],
)
def test_only_a_file_that_went_hides_the_memory(status, stale, label):
    report = assess_staleness(1, "See src/a.py", statuses={"src/a.py": status})
    assert (report.is_stale, report.reason) == (stale, label)
    assert report.staleness_score == float(stale)
    assert report.total_refs == 1


def test_the_report_separates_missing_from_changed():
    statuses = {"a/gone.py": GONE, "a/never.py": ABSENT, "a/new.py": CHANGED}
    report = assess_staleness(
        1, "a/gone.py, a/never.py, a/new.py", statuses=statuses, threshold=0.5
    )
    assert report.missing_refs == ["a/gone.py", "a/never.py"]
    assert report.changed_refs == ["a/new.py"]
    assert report.staleness_score == 0.3333
    assert report.is_stale is False


def test_a_removal_the_memory_tells_is_listed_as_missing():
    report = assess_staleness(1, "a/b.py", statuses={"a/b.py": REMOVAL_TOLD})
    assert report.missing_refs == ["a/b.py"]


def test_the_reason_names_the_first_three_files():
    statuses = {f"a/{i}.py": GONE for i in range(4)}
    report = assess_staleness(1, " ".join(statuses), statuses=statuses)
    assert report.reason == "missing_files: a/0.py, a/1.py, a/2.py"


def test_the_reason_says_when_nothing_was_looked_at():
    assert assess_staleness(1, "no file here", statuses={}).reason == "no_refs"
    assert assess_staleness(1, "See src/a.py").reason == "no_existence_data"
