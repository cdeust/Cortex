"""Intel deprecation is advice in the human report, not a check or JSON field.

source: docs/runbooks/macos-intel-deprecation.md
"""

from __future__ import annotations

import ctypes
import errno
import json
import sys
from types import SimpleNamespace

import pytest

from mcp_server import doctor
from mcp_server.shared import platform as host_platform

# source: Apple's in-process sysctlbyname() example; its output buffer is a C int.
_INT_SIZE = ctypes.sizeof(ctypes.c_int)
# source: README.md install notice and docs/runbooks/macos-intel-deprecation.md.
_NOTICE = (
    "Notice: native Intel macOS is deprecated. "
    "This does not block installation or use.\n"
    "  Migration: https://github.com/cdeust/Cortex/blob/main/docs/runbooks/macos-intel-deprecation.md\n"
)


def _fake_sysctl(monkeypatch, response):
    def read(name, out, length, replacement, replacement_size):
        assert response is not None, "this platform must not query Rosetta"
        assert name == b"sysctl.proc_translated" and replacement is None
        assert replacement_size == 0
        assert read.argtypes == [
            ctypes.c_char_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_size_t),
            ctypes.c_void_p,
            ctypes.c_size_t,
        ]
        assert read.restype is ctypes.c_int
        size = ctypes.cast(length, ctypes.POINTER(ctypes.c_size_t)).contents
        assert size.value == _INT_SIZE
        code, value, size.value, error = response
        ctypes.cast(out, ctypes.POINTER(ctypes.c_int)).contents.value = value
        ctypes.set_errno(error)
        return code

    def load(lib, *, use_errno):
        assert lib is None and use_errno is True
        return SimpleNamespace(sysctlbyname=read)

    monkeypatch.setattr(ctypes, "CDLL", load)


@pytest.mark.parametrize(
    ("system", "machine", "response", "visible"),
    [
        ("darwin", "x86_64", (0, 0, _INT_SIZE, 0), True),
        ("darwin", "x86_64", (-1, 0, _INT_SIZE, errno.ENOENT), True),
        ("darwin", "x86_64", (0, 1, _INT_SIZE, 0), False),  # Rosetta
        ("darwin", "x86_64", (-1, 0, _INT_SIZE, errno.EPERM), False),
        ("darwin", "x86_64", (0, 0, 1, 0), False),
        ("darwin", "x86_64", (0, 2, _INT_SIZE, 0), False),
        ("darwin", "arm64", None, False),
        ("linux", "x86_64", None, False),
        ("win32", "AMD64", None, False),
    ],
)
def test_human_notice_only_for_confirmed_intel(
    monkeypatch, capsys, system, machine, response, visible
):
    monkeypatch.setattr(host_platform, "sys", SimpleNamespace(platform=system))
    monkeypatch.setattr(host_platform, "machine", lambda: machine)
    _fake_sysctl(monkeypatch, response)
    monkeypatch.setattr(sys, "argv", ["cortex-doctor"])
    monkeypatch.setattr(
        doctor, "active_checks", lambda: [lambda: doctor.Check("Store", True, "ready")]
    )

    assert doctor.run() == 0

    captured = capsys.readouterr()
    divider = "=" * 60
    report = (
        f"Cortex doctor — setup verification\n{divider}\n"
        f"  [OK  ] Store   ready\n{divider}\n"
        "All checks passed. Cortex is ready.\n"
    )
    assert captured.out == (_NOTICE + report if visible else report)
    assert captured.err == ""


def test_unreadable_machine_keeps_human_report_without_notice(monkeypatch, capsys):
    def unreadable_machine():
        raise OSError("the OS did not report a machine")

    monkeypatch.setattr(host_platform, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(host_platform, "machine", unreadable_machine)
    _fake_sysctl(monkeypatch, None)
    monkeypatch.setattr(sys, "argv", ["cortex-doctor"])
    monkeypatch.setattr(
        doctor, "active_checks", lambda: [lambda: doctor.Check("Store", True, "ready")]
    )

    assert doctor.run() == 0

    captured = capsys.readouterr()
    assert captured.out.startswith("Cortex doctor — setup verification\n")
    assert captured.out.endswith("All checks passed. Cortex is ready.\n")
    assert captured.err == ""


@pytest.mark.parametrize(
    ("kernel_value", "translated"), [(0, False), (1, True), (2, None)]
)
def test_rosetta_identifies_translated_but_not_unknown(
    monkeypatch, kernel_value, translated
):
    _fake_sysctl(monkeypatch, (0, kernel_value, _INT_SIZE, 0))

    assert host_platform._rosetta() is translated


def test_a_required_check_still_fails_with_the_notice(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "is_native_intel_macos", lambda: True)
    monkeypatch.setattr(sys, "argv", ["cortex-doctor"])
    monkeypatch.setattr(
        doctor,
        "active_checks",
        lambda: [lambda: doctor.Check("Store", False, "unavailable")],
    )

    assert doctor.run() == 1

    captured = capsys.readouterr()
    assert captured.out.startswith(_NOTICE + "Cortex doctor — setup verification\n")
    assert "1 required check(s) failed." in captured.out
    assert captured.err == ""


@pytest.mark.parametrize(
    "argv",
    [
        ["manifest"],
        ["mcp"],
        ["mcp", "--copy"],
        ["mcp", "--json"],
        ["mcp", "--json", "--copy"],
    ],
)
def test_mcp_and_manifest_reports_do_not_probe_or_print_notice(
    monkeypatch, capsys, argv
):
    def unexpected_probe():
        pytest.fail("machine-readable reports must not run the Intel probe")

    def report_mcp(*, json_output, copy_header):
        assert json_output is ("--json" in argv)
        assert copy_header is ("--copy" in argv)
        print('{"probe": "ready"}' if json_output else "MCP probe: ready")
        return 3

    monkeypatch.setattr(sys, "argv", ["cortex-doctor", *argv])
    monkeypatch.setattr(doctor, "is_native_intel_macos", unexpected_probe)
    monkeypatch.setattr(doctor, "wire_composition_root", lambda: None)
    monkeypatch.setattr(doctor, "effective_manifest", lambda: {"probe": "ready"})
    monkeypatch.setattr(doctor, "run_mcp", report_mcp)

    assert doctor.run() == (0 if argv == ["manifest"] else 3)
    captured = capsys.readouterr()
    if argv == ["manifest"] or "--json" in argv:
        assert json.loads(captured.out) == {"probe": "ready"}
    else:
        assert captured.out == "MCP probe: ready\n"
    assert captured.err == ""
