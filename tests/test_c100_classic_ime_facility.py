"""Close five input-method states the matrix calls ``MISSING``.

``tools/qa/state_matrix.py`` reports 523 unclaimed Classic states; the triage
(``docs/evidence/state-matrix-triage-20261206.md``) put 18 of them in the
``input-method=active`` column and called them facility-bound.  The facility is
a QPA input context, and ``tools/qa/classic_ime_facility_probe.py`` supplies one
on Qt's own seam: a plugin loaded by ``QT_IM_MODULE``, exactly as ibus and
fcitx are.  The shell sees a real ``QInputMethodEvent`` stream; nothing in
``prototype/classic`` is mocked.

The five states, and the defect each one would catch:

* ``launcher/none/idle/overlays/unlocked/active`` -- the launcher search field
  composing.  ``searchQuery`` aliases ``TextField.text``, which excludes the
  preedit; an alias moved to ``displayText`` would filter the app grid on
  candidate text and land a commit on a result the user never chose.
* ``launcher/none/hover-dock/overlays/unlocked/active`` and
  ``launcher/none/hover-panel/overlays/unlocked/active`` -- the same
  composition while the pointer is on the dock or inside the panel.  A hover
  that moved focus or dismissed the panel would drop the preedit.
* ``closed/none/idle/window-content/unlocked/active`` and
  ``closed/none/hover-dock/window-content/unlocked/active`` -- the Files
  window's search field with no shell panel open.  ``onTextChanged`` feeds
  ``preview.setSearch(text)``; the preedit must not reach ``setSearch`` and the
  commit must.
"""
from __future__ import annotations

import unittest

from tools.qa import classic_ime_facility_probe as probe

_MEASURED: dict[str, probe.Run] = {}


def measured(mode: str) -> probe.Run:
    """One real measurement per mode per process; skip only when Qt is absent."""
    if mode not in _MEASURED:
        if probe.toolchain() is None:
            raise unittest.SkipTest("Qt 6 C++ toolchain not available")
        try:
            _MEASURED[mode] = probe.check(mode)
        except probe.ProbeUnavailable as error:
            raise unittest.SkipTest(str(error))
    return _MEASURED[mode]


def assert_passes(test: unittest.TestCase, mode: str) -> probe.Run:
    """The probe's classifier carries the per-leg assertions; name the legs."""
    run = measured(mode)
    facts = " ".join(f"{key}={run.facts[key]}" for key in sorted(run.facts))
    reasons = ", ".join(run.verdict.reasons) if run.verdict else "no verdict"
    test.assertTrue(run.verdict is not None and run.verdict.passed,
                    "state legs failed: %s | %s" % (reasons, facts))
    return run


class LauncherSearchComposing(unittest.TestCase):
    def test_preedit_stays_out_of_the_query_and_the_commit_filters(self):
        run = assert_passes(self, probe.LAUNCHER_IDLE)
        self.assertGreaterEqual(run.facts.get("pixels_during", 0), 1,
                                "the preedit must be painted, not just a property")


class LauncherHoverDockComposing(unittest.TestCase):
    def test_hovering_the_dock_keeps_the_composition_and_its_focus(self):
        run = assert_passes(self, probe.LAUNCHER_HOVER_DOCK)
        self.assertIs(run.facts.get("dock_hovered"), True,
                      "the dock must really be hovered under the open panel")


class LauncherHoverPanelComposing(unittest.TestCase):
    def test_hovering_inside_the_panel_neither_dismisses_nor_recomposes(self):
        run = assert_passes(self, probe.LAUNCHER_HOVER_PANEL)
        self.assertIs(run.facts.get("dock_hovered"), False)


class PreviewSearchComposing(unittest.TestCase):
    def test_preedit_never_reaches_the_file_search_and_the_commit_does(self):
        # searchQuery is the exact string PreviewWindow hands to setSearch();
        # the offscreen home lists no files, so the entry count proves nothing.
        run = assert_passes(self, probe.PREVIEW_IDLE)
        self.assertGreaterEqual(len(run.facts), 1,
                                "the probe must report the facts it measured")


class PreviewHoverDockComposing(unittest.TestCase):
    def test_dock_hover_keeps_the_file_search_composition(self):
        run = assert_passes(self, probe.PREVIEW_HOVER_DOCK)
        self.assertIs(run.facts.get("dock_hovered"), True)


if __name__ == "__main__":
    unittest.main()
