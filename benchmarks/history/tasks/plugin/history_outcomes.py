"""A pytest plugin that writes one outcome per test, as JSON.

Loaded with ``-p history_outcomes``. The file named by ``HISTORY_OUTCOMES`` holds
{node id: "passed" | "failed" | "skipped"}. A test that fails in its set-up or
tear-down has failed. An expected failure counts as skipped: it says nothing.

source: docs.pytest.org, "Writing hook functions" (``pytest_runtest_logreport``)"""

import json
import os

_RANK = {"passed": 0, "skipped": 1, "failed": 2}  # source: worst phase wins


class _Outcomes:
    def __init__(self):
        self.found = {}

    def pytest_runtest_logreport(self, report):
        outcome = "skipped" if hasattr(report, "wasxfail") else report.outcome
        before = self.found.get(report.nodeid, "passed")
        self.found[report.nodeid] = max(before, outcome, key=_RANK.__getitem__)

    def pytest_sessionfinish(self):
        with open(os.environ["HISTORY_OUTCOMES"], "w", encoding="utf-8") as out:
            json.dump(self.found, out, sort_keys=True)


def pytest_configure(config):
    # an xdist worker sends its reports to the main process, which writes them
    if not hasattr(config, "workerinput"):
        config.pluginmanager.register(_Outcomes(), "history-outcomes")
