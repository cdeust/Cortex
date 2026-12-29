"""Tests of what the gate asks of server.json: a description that the public MCP
registry takes.

source: ADR-1030"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests_py.scripts._marketplace_pins_test_loader import gate


class TestServerJsonSchema(unittest.TestCase):
    """SERVER_JSON_DESCRIPTION_TOO_LONG/TOO_SHORT — offline, schema-derived
    (maxLength=100, minLength=1, both read live from
    https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json
    2026-08-10). Distinct defect class from REGISTRY_VERSION_STALE: a
    server.json can have the exactly-correct version and still be
    unpublishable (422) because of an unrelated schema field.
    """

    def test_absent_server_json_is_not_a_failure(self):
        with TemporaryDirectory() as d:
            self.assertEqual(gate.check_server_json_schema(Path(d)), [])

    def test_compliant_description_passes(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root / "server.json").write_text(json.dumps({"description": "x" * 100}))
            self.assertEqual(gate.check_server_json_schema(root), [])

    def test_incident_replay_144_char_description_never_publishable(self):
        """The neighboring incident this check exists to close: a 422 at
        publish time (ai-architect-mcp-codebase v0.9.1, 144-char
        description) that could never be recovered from once tagged — the
        fix landed on `main` only, not in the tagged tree. This test
        proves the check fires BEFORE a tag would ever be cut.
        """
        with TemporaryDirectory() as d:
            root = Path(d)
            description = "x" * 144
            (root / "server.json").write_text(json.dumps({"description": description}))
            failures = gate.check_server_json_schema(root)
            self.assertEqual(len(failures), 1)
            self.assertIn("SERVER_JSON_DESCRIPTION_TOO_LONG", failures[0])
            self.assertIn("144", failures[0])
            self.assertIn("100", failures[0])

    def test_off_by_one_boundary(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root / "server.json").write_text(json.dumps({"description": "x" * 101}))
            failures = gate.check_server_json_schema(root)
            self.assertEqual(len(failures), 1)
            self.assertIn("TOO_LONG", failures[0])

    def test_empty_description_fails(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root / "server.json").write_text(json.dumps({"description": ""}))
            failures = gate.check_server_json_schema(root)
            self.assertEqual(len(failures), 1)
            self.assertIn("SERVER_JSON_DESCRIPTION_TOO_SHORT", failures[0])

    def test_missing_description_key_fails(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root / "server.json").write_text(json.dumps({"name": "x"}))
            failures = gate.check_server_json_schema(root)
            self.assertEqual(len(failures), 1)
            self.assertIn("SERVER_JSON_DESCRIPTION_TOO_SHORT", failures[0])

    def test_real_current_server_json_is_compliant(self):
        """Not a fixture — the actual committed server.json this PR ships.
        Direct verification requested by review: fetched-at-tag v4.17.2 was
        ALREADY compliant (95 chars, pre-dating this PR); this asserts the
        working-tree copy this PR carries (98 chars) also is, which is what
        the NEXT tag will publish.
        """
        repo_root = Path(__file__).resolve().parents[2]
        failures = gate.check_server_json_schema(repo_root)
        self.assertEqual(failures, [], "server.json must stay registry-publishable")


if __name__ == "__main__":
    unittest.main()
