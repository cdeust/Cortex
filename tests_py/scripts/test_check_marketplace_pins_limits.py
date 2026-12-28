"""GitHub answers 403 for good, and past a limit too: what it writes beside that status
tells the two apart (scripts/ci_no_answer.py, scripts/marketplace_pins_http.py).

Past a limit nobody knows yet what was asked, and a later run can know it. The gate does
not wait for that itself: a limit can last an hour, and a machine would wait with it.
"""

from __future__ import annotations

import http.client
import unittest

from tests_py.scripts._marketplace_pins_services import Services, check, refusal, served

VERSION = "4.17.2"
# source: https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api#exceeding-the-rate-limit
# and #checking-the-status-of-your-rate-limit; the messages are those of GitHub.
QUOTA = "API rate limit exceeded for installation ID 7."
SECONDARY = (
    "You have exceeded a secondary rate limit. Please wait a few minutes before you "
    "try again."
)
NO_PERMISSION = "Resource not accessible by integration"
LEFT = {"x_ratelimit_remaining": "4999", "x_ratelimit_reset": "1798207200"}
SPENT = {**LEFT, "x_ratelimit_remaining": "0"}


class Unread:
    """A body that ends before its end, as that of a connection that was cut."""

    def read(self, *_size: int) -> bytes:
        raise http.client.IncompleteRead(b"{")

    def close(self) -> None:
        pass


def cut(code: int, **headers: str):
    refused = refusal(code, **headers)
    refused.read = Unread().read
    return refused


class TestALimit(unittest.TestCase):
    """The registry is behind, and GitHub is asked whether the tag is there."""

    def says(self, answer: Exception) -> str:
        services = Services(registry=served("4.17.1"), tag=answer)
        failures, notices = check(services, VERSION)
        self.assertEqual((len(failures), notices), (1, []))
        self.assertEqual(services.asked(), ["registry", "tag"])
        self.assertIn("HTTP 4", failures[0])
        return failures[0].partition(": ")[0]

    def test_each_sign_of_a_limit_makes_it_a_silence(self):
        for name, answer in (
            ("the quota", refusal(403, QUOTA, **SPENT)),
            ("the quota, by its header alone", refusal(403, **SPENT)),
            ("a secondary limit", refusal(403, SECONDARY, **LEFT)),
            ("one with its time", refusal(403, SECONDARY, retry_after="60", **LEFT)),
            ("its time alone", refusal(403, retry_after="60")),
            ("a body that nobody can read", cut(403, **SPENT)),
            ("the status of a limit", refusal(429, **LEFT)),
        ):
            with self.subTest(name):
                self.assertEqual(self.says(answer), "REGISTRY_UNANSWERED")

    def test_a_refusal_that_no_wait_changes_stays_one(self):
        for name, answer in (
            ("a permission", refusal(403, NO_PERMISSION, **LEFT)),
            ("one that says nothing more", refusal(403)),
            ("a body that nobody can read", cut(403, **LEFT)),
            # The last question of a quota has its answer.
            ("a thing that is not there", refusal(404, "Not Found", **SPENT)),
            # GitHub can send the question elsewhere, and then its words are not these.
            ("another host", refusal(403, QUOTA, "https://example.invalid/", **SPENT)),
        ):
            with self.subTest(name):
                self.assertEqual(self.says(answer), "REGISTRY_TAG_UNREAD")


class TestAnotherService(unittest.TestCase):
    def test_what_it_writes_beside_its_status_excuses_nothing(self):
        """Nobody told what the registry means by these."""
        for name, answer in (
            ("the words", refusal(403, QUOTA)),
            ("the headers", refusal(403, **SPENT)),
            ("a time", refusal(403, retry_after="60")),
        ):
            with self.subTest(name):
                failures, notices = check(Services(registry=answer), VERSION)
                self.assertEqual((len(failures), notices), (1, []))
                self.assertIn("REGISTRY_NOT_UNDERSTOOD: ", failures[0])
                self.assertIn("HTTP 403", failures[0])


if __name__ == "__main__":
    unittest.main()
