"""Source contract: a target that compiles a launch route must compile the
outcome it reports from.

The defect this pins is a link failure, not a compile failure. `SystemAppLauncher.cpp`
includes `LaunchObservation.h` and calls `LaunchObservation::processNameFor`,
`startClockNow` and `observeStart` inside `#ifdef CANOPY_HAVE_GIO`. A host
without the gio-unix-2.0 dev package compiles that block out, so a target that
forgets `LaunchObservation.cpp` still links there -- every Windows developer
box -- and fails only on the GIO-enabled CI job:

    FAILED: [code=1] canopy-safe-uri-open-test
    collect2: error: ld returned 1 exit status

So the membership is checked against parsed CMake target forms, never against
raw CMake text: a filename that appears in a comment, in a variable, or on
another target's command line is not a member of this target. Every target that
compiles a launch route is discovered from the CMake files themselves, so a
target added later is covered without editing a list here.
"""
from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

from tests.cmake_target_membership import (
    CLASSIC_DIR,
    EXPECTED_LAUNCH_ROUTE_TARGETS,
    LAUNCH_ROUTE_SOURCES,
    REQUIRED_LAUNCH_OUTCOME_SOURCES,
    classic_target_membership,
    cmake_target_names,
    launch_route_membership,
)

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
CMAKE = CLASSIC / "CMakeLists.txt"


from tests.subtest_tables_support import assert_rows
from tests.launch_obs_assert_support import assert_rows3
class LaunchOutcomeTargetMembershipTests(unittest.TestCase):
    def test_every_target_that_compiles_a_launch_route_compiles_the_outcome(self):
        routes, missing = launch_route_membership()
        # Fail closed: an empty discovery means the parser stopped seeing the
        # tree, which must not read as "nothing to check".
        self.assertTrue(routes, "no target in %s compiles a launch route" % CMAKE)
        assert_rows3(self, (
            ("line 47", self.assertEqual, lambda: missing, lambda: {}, 'target(s) link the launcher/terminal code without the sources that code needs'),
            ("line 50", self.assertEqual, lambda: sorted(set(EXPECTED_LAUNCH_ROUTE_TARGETS) - set(routes)), lambda: [], 'discovery lost a target known to compile a launch route'),
        ))

    def test_the_safe_uri_target_is_one_of_them(self):
        # This is the target the CI link failure named. Asserted separately so a
        # change that quietly stops compiling SystemAppLauncher.cpp into it
        # (and therefore empties its requirements) cannot pass unnoticed.
        members, commands = classic_target_membership(target="canopy-safe-uri-open-test")
        assert_rows(self, (
            ("line 58", self.assertIn, lambda: 'qt_add_executable', lambda: commands),
            ("line 59", self.assertIn, lambda: 'SystemAppLauncher.cpp', lambda: members),
            ("line 60", self.assertIn, lambda: 'SafeUriOpenTest.cpp', lambda: members),
            ("line 61", self.assertEqual, lambda: sorted(set(REQUIRED_LAUNCH_OUTCOME_SOURCES) - members), lambda: []),
        ))

    def test_terminal_backend_target_compiles_the_outcome(self):
        members, commands = classic_target_membership(
            target="canopy-terminal-backend-test")
        assert_rows(self, (
            ("line 66", self.assertIn, lambda: 'qt_add_executable', lambda: commands),
            ("line 67", self.assertEqual, lambda: sorted(set(REQUIRED_LAUNCH_OUTCOME_SOURCES) - members), lambda: []),
        ))

    def test_every_member_exists_on_disk(self):
        for target in cmake_target_names():
            members, _ = classic_target_membership(target=target)
            self.assertEqual(
                sorted(name for name in members if not (CLASSIC / name).is_file()), [],
                "%s names a source that is not on disk" % target)

    def test_the_route_sources_really_include_the_observation(self):
        # The rule above is only meaningful while the launcher still calls
        # LaunchObservation: if the call were removed, the requirement would be
        # stale and this test should be revisited deliberately, not silently.
        launcher = (CLASSIC / "SystemAppLauncher.cpp").read_text(encoding="utf-8")
        self.assertIn('#include "LaunchObservation.h"', launcher)
        for symbol in ("LaunchObservation::processNameFor",
                       "LaunchObservation::startClockNow",
                       "LaunchObservation::observeStart"):
            with self.subTest(symbol=symbol):
                self.assertIn(symbol, launcher)


class MembershipProbeTests(unittest.TestCase):
    """Prove the check is target-scoped by mutating the real CMakeLists in place."""

    SAFE_URI_CMD = "qt_add_executable(canopy-safe-uri-open-test "

    def _run_with_dropped(self, drop: tuple[str, ...], as_comment: bool = False):
        """Drop sources from the safe-uri target's own line, evaluate, restore.

        The line is edited generically -- tokens are read from the file, never
        spelled out here -- so the probe works on a target that is already
        correct and cannot be mistaken for a hardcoded expectation.
        """
        original = CMAKE.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        text = original.decode("utf-8")
        start = text.index(self.SAFE_URI_CMD)
        end = text.index(")", start) + 1
        command = text[start:end]
        tokens = command[command.index("(") + 1:command.rindex(")")].split()
        for name in drop:
            self.assertIn(name, tokens,
                          "%s is not on the canopy-safe-uri-open-test command "
                          "line at all -- the defect this test exists for is "
                          "already present" % name)
        kept = [token for token in tokens if token not in drop]
        replacement = "qt_add_executable(" + " ".join(kept) + ")"
        if as_comment:
            replacement += "\n# " + " ".join(drop)
        try:
            CMAKE.write_bytes((text[:start] + replacement + text[end:]).encode("utf-8"))
            # The dropped file is still named on another target's command line.
            for name in drop:
                self.assertIn(name, CMAKE.read_text(encoding="utf-8"))
            return launch_route_membership()
        finally:
            CMAKE.write_bytes(original)
            self.assertEqual(hashlib.sha256(CMAKE.read_bytes()).hexdigest(), digest)

    def test_membership_probes_catch_dropped_sources(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_probe_removing_the_observation_from_the_safe_uri_target_is_caught"):
            # The exact CI defect: LaunchObservation.cpp stays a member of the
            # terminal-backend and spike targets, so a raw substring check over the
            # file still passes. Only membership scoped to the target fails.
            _routes, missing = self._run_with_dropped(("LaunchObservation.cpp",))
            self.assertEqual(missing, {"canopy-safe-uri-open-test": ["LaunchObservation.cpp"]})
        with self.subTest(case="test_probe_removing_the_outcome_header_is_caught"):
            _routes, missing = self._run_with_dropped(("LaunchOutcome.h",))
            self.assertEqual(missing, {"canopy-safe-uri-open-test": ["LaunchOutcome.h"]})

    def test_probe_commented_out_sources_are_not_members(self):
        # A commented-out source is not compiled, however visible it looks.
        _routes, missing = self._run_with_dropped(
            ("LaunchObservation.cpp", "LaunchObservation.h"), as_comment=True)
        self.assertEqual(missing, {"canopy-safe-uri-open-test":
                                   ["LaunchObservation.cpp", "LaunchObservation.h"]})


if __name__ == "__main__":
    unittest.main()
