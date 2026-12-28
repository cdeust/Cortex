"""What the gate says of a plugin that is pinned at a version, and at a commit, of
another repository (scripts/marketplace_pins_github.py).

It is the rule of the registry: only what GitHub said is good. A pin that nobody could
verify was a notice on a green run once, and nobody reads the log of a success. The
answers come through `urlopen`, as those of GitHub do.
"""

from __future__ import annotations

import contextlib
import io
import json
import ssl
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from urllib.error import URLError

from tests_py.scripts._marketplace_pins_services import (
    NAME,
    PLUGIN,
    SHA,
    Services,
    refusal,
    releases,
    served,
)
from tests_py.scripts._marketplace_pins_test_loader import gate

import ci_decisions

LATEST = releases("v1.1.0", "v1.2.0", "nightly")
BRANCH = {"default_branch": "trunk"}
BEHIND = {"status": "behind"}
VERIFIED = {
    "releases": LATEST,
    "repository": BRANCH,
    "compare": BEHIND,
    "tagged": {"status": "identical"},
}

QUOTA = refusal(403, "API rate limit exceeded", x_ratelimit_remaining="0")
SILENCES = {
    "nobody is there": URLError(ConnectionRefusedError(111, "Connection refused")),
    "too late": TimeoutError("timed out"),
    "it is down": refusal(503),
    "a quota": QUOTA,
}
UNTRUSTED = URLError(ssl.SSLCertVerificationError("certificate verify failed"))


def said(services: Services, pin: str = "1.2.0", **source: object) -> list[str]:
    """What the gate says of the plugin that is pinned so."""
    pinned = {"source": "github", "repo": PLUGIN, "sha": SHA, **source}
    with mock.patch("urllib.request.urlopen", services.open):
        failures, primary = gate._check_plugin_pin("p", pin, pinned, Path("."))
    assert primary is None
    return failures


def labels(failures: list[str]) -> list[str]:
    return [line.partition(": ")[0] for line in failures]


class TestWhatIsGood(unittest.TestCase):
    def test_the_latest_release_and_a_commit_of_the_default_branch_say_nothing(self):
        for status in ("behind", "identical"):
            with self.subTest(status):
                services = Services(**{**VERIFIED, "compare": {"status": status}})
                self.assertEqual(said(services), [])
                self.assertEqual(services.asked(), [*VERIFIED])

    def test_a_pin_without_a_commit_asks_for_the_releases_alone(self):
        services = Services(releases=LATEST)
        self.assertEqual(said(services, sha=None), [])
        self.assertEqual(services.asked(), ["releases"])


class TestASilence(unittest.TestCase):
    def test_each_question_without_an_answer_fails_with_the_word_of_a_silence(self):
        for asked in VERIFIED:
            for name, silence in SILENCES.items():
                with self.subTest(asked, silence=name):
                    failures = said(Services(**{**VERIFIED, asked: silence}))
                    self.assertEqual(labels(failures), ["PIN_UNANSWERED"])
                    self.assertIn("no answer (", failures[0])

    def test_what_no_later_run_changes_is_no_silence(self):
        unread = {
            "releases": "PIN_RELEASES_UNREAD",
            "repository": "PIN_SHA_UNREAD",
            "compare": "PIN_SHA_UNREAD",
            "tagged": "PIN_NAME_UNREAD",
        }
        for asked, label in unread.items():
            for answer in (
                UNTRUSTED,
                refusal(403, "Resource not accessible by integration"),
                refusal(401, "Bad credentials"),
                b"<html>",
                {"message": "of another form"},
                [1],
                [{"tag_name": 7}],
                {"default_branch": None, "status": "closer"},
            ):
                with self.subTest(asked, answer=answer):
                    failures = said(Services(**{**VERIFIED, asked: answer}))
                    self.assertEqual(labels(failures), [label])

    def test_an_answer_of_another_form_is_named(self):
        for asked, answer, named in (
            ("releases", [1], "not a list of releases"),
            ("releases", [{"tag_name": 7}], "a release without a tag"),
            ("repository", [1], "not a repository"),
            (
                "repository",
                {"default_branch": None},
                "a repository without a default branch",
            ),
            ("compare", [1], "not a comparison"),
            ("compare", {"status": "closer"}, "a comparison without its status"),
        ):
            with self.subTest(asked, answer=answer):
                [failure] = said(Services(**{**VERIFIED, asked: answer}))
                self.assertEqual(failure.rpartition(": ")[2], named)

    def test_a_stale_pin_is_said_beside_a_silence_about_its_commit(self):
        services = Services(**{**VERIFIED, "repository": refusal(502)})
        failures = said(services, "1.1.0")
        self.assertEqual(labels(failures), ["PIN_BEHIND_RELEASE", "PIN_UNANSWERED"])


class TestWhatIsNotThere(unittest.TestCase):
    def test_a_repository_that_is_not_there_fails(self):
        """GitHub gives an empty list for a repository without a release, so a 404 is
        about the repository. Its version and its commit fail for it, and it is said
        once."""
        nothing = refusal(404, "Not Found")
        services = Services(releases=nothing, repository=nothing)
        failures = said(services)
        self.assertEqual(labels(failures), ["PIN_REPOSITORY_MISSING"])
        self.assertEqual(services.asked(), ["releases", "repository"])

    def test_a_repository_without_a_release_has_not_published_the_pin(self):
        failures = said(Services(**{**VERIFIED, "releases": []}))
        self.assertEqual(labels(failures), ["PIN_VERSION_UNPUBLISHED"])
        self.assertIn("latest published is none", failures[0])

    def test_a_commit_that_is_not_there_is_named(self):
        services = Services(**{**VERIFIED, "compare": refusal(404, "Not Found")})
        [failure] = said(services)
        self.assertIn("PIN_SHA_UNREACHABLE", failure)
        self.assertIn(f"{PLUGIN} does not resolve commit {SHA[:12]} (absent", failure)

    def test_a_commit_that_the_default_branch_does_not_have_is_named(self):
        for status in ("ahead", "diverged"):
            with self.subTest(status):
                services = Services(**{**VERIFIED, "compare": {"status": status}})
                [failure] = said(services)
                self.assertIn("PIN_SHA_UNREACHABLE", failure)
                self.assertNotIn("absent", failure)

    def test_a_source_without_a_repository_asks_nothing(self):
        for repo in (None, 7, "", "one", "a/b/c", "a b/c", "https://github.com/a/b"):
            with self.subTest(repo):
                failures = said(Services(), repo=repo)
                self.assertEqual(labels(failures), ["UNRECOGNIZED_SOURCE"])


class TestTheTable(unittest.TestCase):
    def test_each_word_ends_the_check_and_has_its_text(self):
        """A pin has no notice: it passes, or it fails."""
        github = sys.modules[gate.check_github_pin.__module__]
        words = {
            answer
            for name in ("pin", "commit")
            for _, answer in ci_decisions.section_of("registry_version", name).lines
        }
        self.assertEqual(words - {"pass"}, {*github.SAYS})
        for word, text in github.SAYS.items():
            with self.subTest(word):
                silent = text.startswith("PIN_UNANSWERED: ")
                self.assertTrue(word.startswith("unanswered_" if silent else "fail_"))


class TestTheModules(unittest.TestCase):
    def test_each_of_them_finds_the_others_when_it_is_read_by_its_path(self):
        load = (
            "import importlib.util as u, sys; s = u.spec_from_file_location('m', "
            "sys.argv[1]); m = u.module_from_spec(s); sys.modules['m'] = m; "
            "s.loader.exec_module(m)"
        )
        for name in ("http", "github", "names", "registry"):
            with self.subTest(name):
                module = Path(gate.__file__).with_name(f"marketplace_pins_{name}.py")
                command = [sys.executable, "-I", "-c", load, str(module)]
                played = subprocess.run(command, capture_output=True, cwd="/")
                self.assertEqual(played.stderr, b"")


class TestTheWholeProgram(unittest.TestCase):
    """The exit code and the last line, by which `job-retry.yml` starts a job again."""

    def run_it(
        self, pin: object = "1.2.0", kind: str = "github", **answers: object
    ) -> tuple[int, list[str]]:
        plugin = {"source": kind, "repo": PLUGIN, "sha": SHA}
        plugins = [
            {"name": "own", "version": "1.2.0", "source": "./"},
            {"name": "p", "version": pin, "source": plugin},
        ]
        server = {"name": NAME, "version": "1.2.0", "description": "A description."}
        services = Services(**{"registry": served("1.2.0"), **VERIFIED, **answers})
        with TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as t:
            marketplace = Path(d) / ".claude-plugin/marketplace.json"
            marketplace.parent.mkdir()
            marketplace.write_text(json.dumps({"plugins": plugins}))
            (Path(d) / "manifest.json").write_text(json.dumps({"version": "1.2.0"}))
            (Path(d) / "server.json").write_text(json.dumps(server))
            with (
                mock.patch.object(gate, "MARKETPLACE", marketplace),
                mock.patch("urllib.request.urlopen", services.open),
            ):
                return gate.main(), t.getvalue().splitlines()

    def test_one_rule_for_the_registry_and_for_a_pin(self):
        self.assertEqual(self.run_it(), (0, ["All marketplace pins current."]))
        silent, newer = refusal(503), served("1.3.0")
        for name, answers, last in (
            ("the releases", {"releases": silent}, gate.SILENCE),
            ("the commit", {"compare": silent}, gate.SILENCE),
            ("the registry", {"registry": silent}, gate.SILENCE),
            ("both", {"registry": silent, "releases": silent}, gate.SILENCE),
            ("a silence beside a fault", {"registry": newer, "releases": silent}, "2 "),
            ("a stale pin", {"pin": "1.1.0", "compare": silent}, "2 failure(s)."),
            ("a refusal", {"releases": refusal(403, "Forbidden")}, "1 failure(s)."),
        ):
            with self.subTest(name):
                code, lines = self.run_it(**answers)
                self.assertEqual(code, 1, lines)
                self.assertTrue(lines[-1].startswith(last), lines)

    def test_an_entry_without_a_version_and_a_commit_pins_nothing(self):
        """No service is asked, and no manifest is compared with it."""
        for source in (
            {"source": "github", "repo": PLUGIN},
            {"source": "npm", "package": "p"},
            "./plugins/p",
            "./",
        ):
            for pin in (None, ""):
                with self.subTest(source=source, pin=pin):
                    said = gate._check_plugin_pin("p", pin, source, Path("/absent"))
                    self.assertEqual(said, ([], None))

    def test_a_commit_is_verified_beside_no_version_too(self):
        """A marketplace may give the commit of a plugin alone. Nothing else is a pin
        then: the version of its own manifest is the one that is installed."""
        outside = {"compare": {"status": "ahead"}}
        for pin in (None, ""):
            with self.subTest(pin=pin):
                self.assertEqual(self.run_it(pin, releases=refusal(404))[0], 0)
                code, lines = self.run_it(pin, **outside)
                self.assertEqual(code, 1, lines)
                self.assertTrue(lines[0].startswith("PIN_SHA_UNREACHABLE: p: "), lines)
                code, lines = self.run_it(pin, kind="url")
                self.assertEqual(code, 1, lines)
                self.assertTrue(lines[0].startswith("UNVERIFIED_SOURCE_TYPE: "), lines)
        for pin in (0, False, []):
            with self.subTest(pin=pin):
                code, lines = self.run_it(pin)
                self.assertEqual(code, 1, lines)
                self.assertTrue(lines[0].startswith("PIN_NOT_TEXT: p: "), lines)


if __name__ == "__main__":
    unittest.main()
