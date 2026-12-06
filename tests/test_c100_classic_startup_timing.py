"""Guard: Classic startup timing can be measured, and the XDG scan stays off
the startup path.

Why this test exists
--------------------
``prototype/classic`` builds its application catalogue by scanning
``$XDG_DATA_DIRS`` (on a Plasma dock that includes ``/var/lib/snapd/desktop``)
for ``*.desktop`` entries. That scan used to run inside
``LauncherOverlay``'s ``Component.onCompleted``, i.e. synchronously inside
``engine.load``, so every one of those files delayed the first frame even
though the launcher is hidden at startup.

The change this test guards defers the scan to ``openLauncher()``. A guard
that only asserted "starts fast" would pass on any machine with an empty XDG
tree, so it asserts structure instead:

* the first frame is measured, on the child's own clock, with the fixed
  fixture's ~500 desktop entries in ``XDG_DATA_DIRS``;
* ``launcher_discovery_start`` is *absent* before the first frame (the scan is
  not on the startup path);
* the overlay still completes construction (``launcher`` present);
* with the measurement-only open probe, the deferred scan *does* run after the
  frame and still reports a positive duration (deferred, not deleted).

Honesty contract
----------------
* No Qt 6 toolchain (g++ plus qmake6): skip, and the message names the
  toolchain that is missing. Nothing is claimed about startup on that host.
* Toolchain present but the measured binary absent: FAIL, naming the
  artifact. A skipped timing test on a machine that could have measured is a
  silent pass, which is exactly what this contract forbids.
* Binary present but a run produces no ``frame.first`` stage, or the stage
  stream is not monotonic: FAIL. The harness has no "unknown" outcome.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.qa import classic_startup_measure as measure

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.qt_toolchain_support import qt_toolchain
except ImportError:  # pragma: no cover - only the direct-script path
    from qt_toolchain_support import qt_toolchain

ROOT = Path(__file__).resolve().parents[1]
BINARY_CANDIDATES = (
    "build-startup/canopy-classic-spike.exe",
    "build/classic/canopy-classic-spike.exe",
    "build/canopy-classic-spike.exe",
)
# One run per condition is enough to prove the structure; repetition is the
# harness's job (--runs), not this guard's, so the suite stays fast.
TIMEOUT_S = 60.0


def find_binary() -> Path | None:
    override = os.environ.get("CANOPY_CLASSIC_BINARY")
    if override:
        candidate = Path(override)
        return candidate if candidate.is_file() else None
    for relative in BINARY_CANDIDATES:
        candidate = ROOT / relative
        if candidate.is_file():
            return candidate
    return None


class ClassicStartupTimingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        toolchain = qt_toolchain(require_qmake=True)
        if toolchain is None:
            raise unittest.SkipTest(
                "Qt 6 toolchain absent (g++ and qmake6 not found): Classic "
                "startup timing cannot be measured and is not claimed")
        cls.qt_bin = Path(toolchain[0]).resolve().parent
        cls.binary = find_binary()
        if cls.binary is None:
            raise AssertionError(
                "measured artifact missing: built "
                "canopy-classic-spike(.exe) not found; looked for "
                + ", ".join(BINARY_CANDIDATES)
                + ". Build it with: PATH=/c/msys64/ucrt64/bin:$PATH cmake -S "
                  "prototype/classic -B build-startup -G Ninja "
                  "-DCMAKE_BUILD_TYPE=Release && cmake --build build-startup")
        cls.work = Path(tempfile.mkdtemp(prefix="canopy-startup-guard-"))
        cls.fixture = measure.build_fixture(
            cls.work / "xdg-fixture", human=120, snap=400)
        cls.environment = cls.child_environment()

    @classmethod
    def child_environment(cls) -> dict:
        environment = dict(os.environ)
        environment["PATH"] = f"{cls.qt_bin}{os.pathsep}{environment.get('PATH', '')}"
        environment["QT_QPA_PLATFORM"] = "offscreen"
        environment["XDG_DATA_DIRS"] = cls.fixture["xdg_data_dirs"]
        environment["CANOPY_STARTUP_TIMING"] = "1"
        environment["LOCALAPPDATA"] = str(cls.work / "LocalAppData")
        environment["XDG_DATA_HOME"] = str(cls.work / "data")
        environment.pop("CANOPY_STARTUP_OPEN_LAUNCHER", None)
        return environment

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "work", None) is not None:
            shutil.rmtree(cls.work, ignore_errors=True)

    def test_first_frame_is_measured_and_stage_order_is_real(self):
        result = measure.run_once(self.binary, self.environment, TIMEOUT_S)
        stages = result["stage_ms"]
        self.assertIn(measure.FRAME_STAGE, stages,
                      "harness returned no first-frame stage")
        self.assertIn("launcher", stages,
                      "launcher overlay never completed construction")
        # One clock, printed in program order: a non-monotonic stream would
        # mean the stages are not comparable.
        ordered = list(stages.values())
        self.assertEqual(ordered, sorted(ordered),
                         f"stage stream is not monotonic: {stages}")
        self.assertLess(stages["engine_context_ready"], stages["main_qml_loaded"],
                        "engine.load is not bounded by its marks")
        self.assertGreaterEqual(stages[measure.FRAME_STAGE], stages["window_visible"],
                                "first frame preceded the visible window")
        self.assertGreater(result["wall_ms"], 0.0)

    def test_xdg_scan_is_not_on_the_startup_path(self):
        result = measure.run_once(self.binary, self.environment, TIMEOUT_S)
        stages = result["stage_ms"]
        frame = stages[measure.FRAME_STAGE]
        self.assertNotIn(
            measure.DISCOVERY_START, stages,
            "the XDG catalogue scan ran before the first frame again: "
            f"stages={stages}")
        self.assertNotIn(measure.DISCOVERY_DONE, stages,
                         f"XDG scan completed before the frame: {stages}")
        # The deferred scan must not have been smuggled in after the frame by
        # a startup timer either: without the open probe there is no launcher
        # open, so no discovery pair at all.
        self.assertLessEqual(max(stages.values()), frame,
                             f"stages after the first frame without an open: {stages}")

    def test_deferred_scan_still_runs_when_the_launcher_opens(self):
        environment = dict(self.environment)
        environment["CANOPY_STARTUP_OPEN_LAUNCHER"] = "1"
        result = measure.run_once(self.binary, environment, TIMEOUT_S,
                                  stop_at_frame=False)
        stages = result["stage_ms"]
        frame = stages[measure.FRAME_STAGE]
        self.assertIn(measure.DISCOVERY_START, stages,
                      "opening the launcher did not start the XDG scan; the "
                      "catalogue would stay empty")
        self.assertIn(measure.DISCOVERY_DONE, stages,
                      "the XDG scan started but never completed")
        self.assertGreater(stages[measure.DISCOVERY_START], frame,
                           "the scan ran before the first frame, i.e. it is "
                           "back on the startup path")
        self.assertGreaterEqual(stages[measure.DISCOVERY_DONE],
                                stages[measure.DISCOVERY_START])

    def test_a_run_that_cannot_measure_never_passes(self):
        # Negative control: the same binary without CANOPY_STARTUP_TIMING
        # prints no stage lines, so the harness must refuse rather than
        # return an empty, repairable-looking result.
        environment = dict(self.environment)
        del environment["CANOPY_STARTUP_TIMING"]
        with self.assertRaises(measure.MeasureError) as caught:
            measure.run_once(self.binary, environment, 20.0)
        self.assertIn(measure.FRAME_STAGE, str(caught.exception))

    def test_missing_artifact_is_named_not_skipped(self):
        with self.assertRaises(measure.MeasureError) as caught:
            measure.run_once(self.work / "does-not-exist.exe",
                             self.environment, 5.0)
        self.assertIn("does-not-exist.exe", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
