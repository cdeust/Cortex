"""The grade a memory gets at the write, from the files it cites (ADR-1153)."""

from __future__ import annotations

from mcp_server.handlers.validate_memory import grade_from_content


def test_a_removal_the_memory_tells_is_not_a_dead_reference(tmp_path):
    report = grade_from_content(
        "We removed `config/old_cache.py` because it served stale prices.",
        base_dir=str(tmp_path),
    )
    assert report.grade == "verifiable"
    assert report.uncheckable_refs == ["config/old_cache.py"]
    assert report.dead_refs == []


def test_a_root_that_is_not_here_is_never_read_in_the_current_folder(
    tmp_path, monkeypatch
):
    """The writer gave a folder this machine does not have: the same path under
    the current folder is another project's file."""
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.py").write_text("TTL = 30\n")
    monkeypatch.chdir(tmp_path)
    report = grade_from_content(
        "The TTL of `config/settings.py` is 30 seconds.",
        base_dir=str(tmp_path / "not-here"),
    )
    assert report.grade == "unverifiable"
    assert report.dead_refs == ["config/settings.py"]
