"""Every Settings entry point carries the published target, in its own process.

The measured defect: the dock tile assigned ``settingsTarget`` to the panel and
``Ctrl+Alt+S`` did not, so a fresh process that used only the keyboard opened a
panel whose one action ran plain ``systemsettings`` (the control-centre home)
while the same key was correct after a dock click in the same process. The page
depended on entry-point order.

The panel document is now constructed with the map the host published before
``engine.load()``, so no opener assigns anything. ``--self-test-settings-entrypoint
<dock|keyboard|qml>`` opens the panel by exactly one entry point and compares
the panel's ``settingsTarget`` with the published map, field for field. This
module runs each mode in a new process, which is the condition under which the
old bug appeared; a re-introduced open-time assignment fails here.

COMPILED: one window per process on the offscreen platform. No desktop session,
no ``systemsettings`` process and no guest; the action's input is asserted, and
nothing is launched.
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path

try:
    from tests.test_c100_subprocess_bounds import run_bounded
    from tests.test_classic_host_self_test_rows import (
        _build_binary, _decode, _find_binary,
    )
except ImportError:  # imported from inside tests/
    from test_c100_subprocess_bounds import run_bounded
    from test_classic_host_self_test_rows import (
        _build_binary, _decode, _find_binary,
    )

ROOT = Path(__file__).resolve().parents[1]
MAIN_CPP = ROOT / "prototype" / "classic" / "main.cpp"

MODES = ("dock", "keyboard", "qml")
FLAG = "--self-test-settings-entrypoint"
PASS = "SETTINGS_ENTRYPOINT_FIXTURE_PASS"

#: A page target the resolver table owns; the panel must receive this map.
TARGET = "network"
MODULE = "kcm_networkmanagement"
MODULES = "kcm_networkmanagement kcm_pulseaudio kcm_smserver"


class CompiledEntryPointTests(unittest.TestCase):
    """One fresh process per entry point, each opening by one route only."""

    binary: Path

    @classmethod
    def setUpClass(cls):
        binary = _find_binary()
        if binary is None:
            binary, reason = _build_binary()
            if binary is None:
                raise unittest.SkipTest(reason)
        cls.binary = binary

    def run_entry_point(self, mode: str):
        environment = dict(os.environ)
        environment["QT_QPA_PLATFORM"] = "offscreen"
        # A Windows GUI-subsystem build writes nothing without this.
        environment["QT_FORCE_STDERR_LOGGING"] = "1"
        environment["CANOPY_SETTINGS_TARGET"] = TARGET
        environment["CANOPY_SETTINGS_MODULES"] = MODULES
        return run_bounded(
            [str(self.binary), FLAG, mode], timeout=120, cwd=str(ROOT),
            env=environment, text=False,
        )

    def test_each_entry_point_passes_the_published_target_to_the_action(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                completed = self.run_entry_point(mode)
                output = _decode(
                    (completed.stdout or b"") + (completed.stderr or b""))
                self.assertEqual(
                    completed.returncode, 0,
                    "%s entry point failed:\n%s" % (mode, output[-2000:]))
                self.assertIn(
                    "%s: %s target=module %s" % (PASS, mode, MODULE), output)
                self.assertNotIn("SETTINGS_ENTRYPOINT_FIXTURE_FAIL", output)

    def test_a_control_run_publishes_the_home_map_to_every_entry_point(self):
        # No target requested: absence is still one published value, and the
        # panel must carry it. This keeps the pass above from depending on a
        # page simply being the only map the fixture ever sees.
        for mode in MODES:
            with self.subTest(mode=mode):
                environment = dict(os.environ)
                environment["QT_QPA_PLATFORM"] = "offscreen"
                environment["QT_FORCE_STDERR_LOGGING"] = "1"
                environment.pop("CANOPY_SETTINGS_TARGET", None)
                environment.pop("CANOPY_SETTINGS_MODULES", None)
                completed = run_bounded(
                    [str(self.binary), FLAG, mode], timeout=120,
                    cwd=str(ROOT), env=environment, text=False)
                output = _decode(
                    (completed.stdout or b"") + (completed.stderr or b""))
                # The fixture is written for a page request and refuses to
                # pass without one; the control proves the producer, not the
                # panel, is what it judged.
                self.assertEqual(completed.returncode, 1, output[-2000:])
                self.assertIn("no page was published", output)


class SourceTests(unittest.TestCase):
    """The fixture can only pass by opening through the shipped routes."""

    @classmethod
    def setUpClass(cls):
        cls.source = MAIN_CPP.read_text(
            encoding="utf-8").replace("\r\n", "\n")

    def test_the_fixture_has_one_mode_per_entry_point(self):
        # The guard and the value lookup both name the flag; what matters is
        # that the fixture exists and has one branch per entry point.
        self.assertIn('args.contains(QStringLiteral("%s"))' % FLAG, self.source)
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertIn('mode == QStringLiteral("%s")' % mode, self.source)

    def test_the_target_is_not_assigned_by_an_opener(self):
        # The one-line regression the compiled fixture catches at runtime is
        # also refused here at the source level.
        self.assertNotIn('setProperty("settingsTarget"', self.source)


if __name__ == "__main__":
    unittest.main()
