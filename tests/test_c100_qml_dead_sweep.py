"""Liveness guard for the 2026-12-06 QML dead sweep.

Every name asserted absent here was removed because the reference graph found
no incoming edge: no QML read, no ``setProperty``/``invokeMethod``/``findChild``
string in ``main.cpp``, no pin.  The declaration is gone, so a reappearing use
would be a dangling reference at load time.  This module fails if one returns.

What this does not prove: that the removed names were the only dead ones, or
that the remaining QML evaluates.  It is a negative pin over one sweep, not a
parser.  The four ids also keep their element ``objectName`` because the host
looks those up; only the id itself was removed, and that is asserted too.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLASSIC = REPO / "prototype" / "classic"

# (file, dead id, objectName the host still resolves on the same element)
REMOVED_IDS = (
    ("LauncherOverlay.qml", "gridSurface", "canopyLauncherGridSurface"),
    ("PreviewWindow.qml", "closePreviewButton", "canopyPreviewClose"),
    ("PreviewWindow.qml", "contentArea", None),
    ("QuickControlsOverlay.qml", "controlRow", "canopyQuickControlRow"),
)

# Removed from WindowActivationIndicators.qml: the host reads only
# indicatorsAvailable and sequence; nothing called these projections.
REMOVED_ADAPTER_FUNCTIONS = ("running", "active", "activation")

# Removed after the sweep: three more adapter projections that no host, QML
# file, evaluated string or pin reads. tests/test_nd037_... used to pin them;
# that pin now names the two properties main.cpp really reads.
REMOVED_ADAPTER_PROJECTIONS = (
    "readonly property int liveWindowCount",
    "function referenceStatus(windowId, serial, owner)",
    "function activationForWindow(appId, originApp, windowId, serial, owner)",
)


def read(name: str) -> str:
    return (CLASSIC / name).read_text(encoding="utf-8")


class RemovedIdTests(unittest.TestCase):
    def test_ids_are_gone_and_never_dotted(self):
        for name, dead_id, object_name in REMOVED_IDS:
            text = read(name)
            with self.subTest(file=name, id=dead_id):
                self.assertNotIn("id: " + dead_id, text)
                self.assertIsNone(
                    re.search(r"\b" + re.escape(dead_id) + r"\s*\.", text),
                    "reference to a removed id: " + dead_id,
                )

    def test_elements_survive_under_their_object_name(self):
        for name, _dead_id, object_name in REMOVED_IDS:
            if object_name is None:
                continue
            with self.subTest(file=name, objectName=object_name):
                self.assertIn('objectName: "' + object_name + '"', read(name))


class RemovedPropertyTests(unittest.TestCase):
    def test_panel_status_is_gone_from_the_tree(self):
        pattern = re.compile(r"\bpanelStatus\b")
        for path in sorted(CLASSIC.glob("*.qml")) + sorted(CLASSIC.glob("*.cpp")) + \
                sorted(CLASSIC.glob("*.h")):
            text = path.read_text(encoding="utf-8", errors="replace")
            with self.subTest(file=path.name):
                self.assertIsNone(pattern.search(text),
                                  "panelStatus reappeared in " + path.name)
        # The read sibling is wired to a disclosure and must stay.
        self.assertIn("panelStatusLine", read("NotificationCenter.qml"))


class RemovedAdapterFunctionTests(unittest.TestCase):
    def test_projection_functions_stay_removed(self):
        adapter = read("WindowActivationIndicators.qml")
        for function in REMOVED_ADAPTER_FUNCTIONS:
            with self.subTest(function=function):
                self.assertNotIn("function " + function + "(", adapter)

    def test_no_qml_calls_the_removed_projections(self):
        pattern = re.compile(
            r"canopyWindowActivation\.(running|active|activation)\s*\(")
        for path in sorted(CLASSIC.glob("*.qml")):
            with self.subTest(file=path.name):
                self.assertIsNone(pattern.search(path.read_text(encoding="utf-8")))

    def test_host_reads_data_and_never_invokes_the_adapter(self):
        main = (CLASSIC / "main.cpp").read_text(encoding="utf-8")
        self.assertNotIn("invokeMethod(activationAdapter", main)
        self.assertIn('activationAdapter->property("indicatorsAvailable")', main)

    def test_pinned_adapter_projections_are_gone(self):
        adapter = read("WindowActivationIndicators.qml")
        for marker in REMOVED_ADAPTER_PROJECTIONS:
            with self.subTest(marker=marker):
                self.assertNotIn(marker, adapter)
        # The C++ falls through to these symbols; if a projection returns it
        # would reach them again, so assert the adapter no longer names them.
        for symbol in ("state.liveWindowCount", "state.referenceStatus",
                       "resolveActivationWithReference"):
            with self.subTest(symbol=symbol):
                self.assertNotIn(symbol, adapter)


if __name__ == "__main__":
    unittest.main()
