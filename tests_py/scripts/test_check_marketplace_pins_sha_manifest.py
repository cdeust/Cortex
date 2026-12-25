"""Tests for scripts/check_marketplace_pins.py — sha reachability + root
manifest split checks. Split out of test_check_marketplace_pins.py (issue:
that file crossed the 300-line §4.1 cap once PIN_VERSION_UNPUBLISHED
coverage was added); same `gate` module instance via
_marketplace_pins_test_loader.py.
"""

from __future__ import annotations

import json
import unittest
import urllib.error
from pathlib import Path
from tempfile import TemporaryDirectory

from tests_py.scripts._marketplace_pins_test_loader import gate


class TestPinShaReachability(unittest.TestCase):
    """PIN_SHA_UNREACHABLE — a pinned commit must live on the default branch."""

    @staticmethod
    def _probe(status):
        return dict(branch=lambda r: "main", compare=lambda r, b, h: status)

    def test_identical_and_behind_pass(self):
        for status in ("identical", "behind"):
            with self.subTest(status=status):
                self.assertEqual(
                    gate.check_pin_sha("p", "o/r", "a" * 40, **self._probe(status)),
                    (None, None),
                )

    def test_ahead_is_the_cortex_351_incident(self):
        # Regression: Cortex #351 pinned cortex-viz at an unmerged PR head
        # twice (ee0d41db, then 7e297ebc), both `ahead` of main.
        failure, notice = gate.check_pin_sha(
            "hypermnesia-mcp-viz",
            "cdeust/cortex-viz",
            "7e297ebc31af3f4be0a5d06974c7f11a72070b99",
            **self._probe("ahead"),
        )
        self.assertIn("PIN_SHA_UNREACHABLE", failure)
        self.assertIn("7e297ebc31af", failure)
        self.assertIn("main", failure)
        self.assertIsNone(notice)

    def test_diverged_flagged(self):
        failure, _ = gate.check_pin_sha("p", "o/r", "b" * 40, **self._probe("diverged"))
        self.assertIn("PIN_SHA_UNREACHABLE", failure)

    def test_absent_commit_flagged_not_crashed(self):
        failure, notice = gate.check_pin_sha("p", "o/r", "c" * 40, **self._probe(None))
        self.assertIn("PIN_SHA_UNREACHABLE", failure)
        self.assertIn("absent", failure)
        self.assertIsNone(notice)

    def test_unknown_repo_degrades_to_notice(self):
        failure, notice = gate.check_pin_sha(
            "p", "o/r", "d" * 40, branch=lambda r: None, compare=lambda *a: "ahead"
        )
        self.assertIsNone(failure)  # fail-open, same contract as the version path
        self.assertIn("does not resolve", notice)

    def test_network_failure_degrades_to_notice(self):
        def down(_repo):
            raise urllib.error.URLError("offline")

        failure, notice = gate.check_pin_sha("p", "o/r", "e" * 40, branch=down)
        self.assertIsNone(failure)
        self.assertIn("network degraded", notice)

    def test_compare_outage_degrades_to_notice(self):
        def down(*_a):
            raise TimeoutError("slow")

        failure, notice = gate.check_pin_sha(
            "p", "o/r", "f" * 40, branch=lambda r: "main", compare=down
        )
        self.assertIsNone(failure)
        self.assertIn("network degraded", notice)


class TestRootManifestSplit(unittest.TestCase):
    """Each repository that has this gate ships a server.json and a manifest.json."""

    def _issues(self, pin: str, **versions: str | None):
        """What the gate says of a root with these files; None is a file without a
        version."""
        with TemporaryDirectory() as d:
            for name, version in versions.items():
                held = {"name": "x"} | ({"version": version} if version else {})
                (Path(d) / f"{name}.json").write_text(json.dumps(held))
            return gate.check_root_manifests(Path(d), pin)

    def test_three_way_split_third_leg_flagged(self):
        issues = self._issues("0.8.0", server="0.8.2", manifest="0.8.0")
        self.assertEqual(len(issues), 1, issues)
        self.assertIn("SERVER_JSON_SPLIT", issues[0])

    def test_ap_172_incident_replay_manifest_json_two_releases_stale(self):
        """The exact tree that exited 0 before this check existed.

        ai-architect-mcp-codebase carried manifest.json 0.8.0 while server.json and
        every marketplace pin read 0.8.2. The gate passed, and the wrong
        version shipped inside every .mcpb bundle for two releases.
        """
        issues = self._issues("0.8.2", server="0.8.2", manifest="0.8.0")
        self.assertEqual(len(issues), 1, issues)
        self.assertIn("MANIFEST_JSON_SPLIT", issues[0])
        self.assertIn("0.8.0", issues[0])

    def test_both_stale_are_reported_separately(self):
        issues = self._issues("0.8.2", server="0.8.1", manifest="0.8.0")
        self.assertEqual(len(issues), 2, issues)

    def test_aligned_passes(self):
        self.assertEqual(self._issues("0.8.2", server="0.8.2", manifest="0.8.2"), [])

    def test_a_file_that_is_not_there_is_named(self):
        """A release without its manifest.json has no bundle, and nothing said so."""
        for there, absent in (("server", "manifest"), ("manifest", "server")):
            with self.subTest(absent=absent):
                issues = self._issues("0.8.2", **{there: "0.8.2"})
                self.assertEqual(len(issues), 1, issues)
                word = f"{absent.upper()}_JSON_UNREAD: {absent}.json"
                self.assertTrue(issues[0].startswith(word), issues[0])

    def test_a_file_that_nobody_can_read_is_named(self):
        for held in (b"", b"{", b"[]", b'"0.8.2"', b"\xff"):
            with self.subTest(held), TemporaryDirectory() as d:
                (Path(d) / "server.json").write_text('{"version": "0.8.2"}')
                (Path(d) / "manifest.json").write_bytes(held)
                issues = gate.check_root_manifests(Path(d), "0.8.2")
                self.assertEqual(len(issues), 1, issues)
                self.assertIn("MANIFEST_JSON_UNREAD", issues[0])

    def test_a_file_without_its_version_is_named(self):
        issues = self._issues("0.8.2", server="0.8.2", manifest=None)
        self.assertEqual(len(issues), 1, issues)
        self.assertIn("MANIFEST_JSON_SPLIT: manifest.json has no version", issues[0])


if __name__ == "__main__":
    unittest.main()
