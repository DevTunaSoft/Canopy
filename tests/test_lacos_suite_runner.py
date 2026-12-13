"""Run the out-of-tree LacOS and atomic-update suites, one process per suite.

``unittest discover -s tests`` does not reach ``tools/lacos_*`` or
``canopy_features/atomic_updates/tests``. This module is how those suites run
under that command. Each suite gets its own child interpreter: both LacOS
suites import a bare-named ``synthetic_fixtures`` module, so loading them into
one process would let one shadow the other.

A suite passes when its child exits 0 and its ``Ran N tests`` summary meets a
pinned minimum. Minimums, not exact counts, so adding a test to a suite does
not break this module.
"""

import os
import re
import sys
import unittest
from pathlib import Path

try:  # discover as tests.<module>
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - direct-script path
    from test_c100_subprocess_bounds import run_bounded

REPO_ROOT = Path(__file__).resolve().parents[1]

# Hang guard only, not a performance budget.
SUITE_TIMEOUT_S = 600

RAN_RE = re.compile(r"^Ran (\d+) tests? in \d+(?:\.\d+)?s$", re.MULTILINE)

# (label, unittest discover arguments, minimum number of tests)
SUITES = (
    ("lacos_app_isolation",
     ["-s", "tools/lacos_app_isolation", "-p", "test_*.py"], 20),
    ("lacos_backup_recovery",
     ["-s", "tools/lacos_backup_recovery", "-p", "test_*.py"], 13),
    ("atomic_updates",
     ["-s", "canopy_features/atomic_updates/tests", "-v"], 32),
)


def run_suite(discover_args):
    """Run one suite in a child interpreter rooted at REPO_ROOT.

    Returns (returncode, ran, tail). ``ran`` is the count from the last
    ``Ran N tests`` line on stderr, or None if there is none. ``tail`` is the
    last lines of stderr, for failure messages.
    """
    env = dict(os.environ, PYTHONPATH=str(REPO_ROOT))
    proc = run_bounded(
        [sys.executable, "-m", "unittest", "discover", *discover_args],
        SUITE_TIMEOUT_S, cwd=str(REPO_ROOT), env=env)
    # run_bounded returns text stderr; normalise CRLF before matching.
    text = (proc.stderr or "").replace("\r\n", "\n")
    counts = RAN_RE.findall(text)
    ran = int(counts[-1]) if counts else None
    tail = "\n".join(text.splitlines()[-25:])
    return proc.returncode, ran, tail


class LacosSuiteRunnerTest(unittest.TestCase):
    def test_each_suite_exits_zero_and_meets_minimum_count(self):
        for label, discover_args, minimum in SUITES:
            with self.subTest(suite=label):
                returncode, ran, tail = run_suite(discover_args)
                self.assertEqual(returncode, 0,
                                 "exit status; stderr tail:\n" + tail)
                self.assertIsNotNone(
                    ran, "no 'Ran N tests' line; stderr tail:\n" + tail)
                self.assertGreaterEqual(ran, minimum,
                                        "fewer tests than the pinned minimum")


if __name__ == "__main__":
    unittest.main()
