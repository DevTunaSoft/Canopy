"""Agent 55: deterministic regression gates for bounded visual defect fixes.

STATIC / SYNTHETIC. Reads checked-in QML bytes only; no Qt compile, no runtime
screenshot, no AT-SPI and no Mint desktop claim is made here.

Covers:
* Home status count must describe the eight curated folder tiles actually
  rendered by the Repeater, and must be short enough to leave the fail-closed
  recovery disclosure unelided in the small Files windows.
* The recovery hint, dynamic accessible name, fail-closed Quick-controls
  domains and disabled-button semantics must remain byte-identical.
* The owner-approved 32/96/14/7 dock tuple and its 22 px bottom inset must stay
  untouched; a correctly sized 1200x750/760x500 window leaves the whole dock
  inside the frame. The clipped dock in the captured small frames remains an
  EVIDENCE_ONLY_GAP (framebuffer resize), not a proven product fault.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
PREVIEW, MAIN, THEME, QUICK, LAUNCHER, FIXED_STATUS, OLD_STATUS, HINT = (
    (CLASSIC / "PreviewWindow.qml").read_text(encoding="utf-8"),
    (CLASSIC / "Main.qml").read_text(encoding="utf-8"),
    (CLASSIC / "Theme.qml").read_text(encoding="utf-8"),
    (CLASSIC / "QuickControlsOverlay.qml").read_text(encoding="utf-8"),
    (CLASSIC / "LauncherOverlay.qml").read_text(encoding="utf-8"),
    '? "Home · " + preview.sampleFolders.length + " places"',
    '? "Home · " + fileModel.entryCount + " places · browse under home"',
    "Check availability, then try again",
)
DISCLOSURE = "File manager unavailable · " + HINT
EXPECTED_TILES = ("Desktop", "Documents", "Downloads", "Music", "Pictures",
                  "Public", "Templates", "Videos")


def sample_folder_names() -> list[str]:
    start = PREVIEW.index("readonly property var sampleFolders: [")
    end = PREVIEW.index("]", start)
    return re.findall(r'name: "([^"]+)"', PREVIEW[start:end])


def theme_int(name: str) -> int:
    match = re.search(r"readonly property int " + name + r":\s*(\d+)", THEME)
    if match is None:
        raise AssertionError("Theme.qml lost " + name)
    return int(match.group(1))


class HomeStatusCountTests(unittest.TestCase):
    def test_home_status_count_matches_rendered_tiles(self):
        self.assertEqual(tuple(sample_folder_names()), EXPECTED_TILES)
        self.assertIn("model: preview.sampleFolders", PREVIEW)
        self.assertIn(FIXED_STATUS, PREVIEW)
        self.assertNotIn(OLD_STATUS, PREVIEW)
        self.assertNotIn("browse under home", PREVIEW)
        # Non-home browsing keeps the real model count and cap disclosure.
        self.assertIn(': fileModel.entryCount + " shown · cap " '
                      '+ fileModel.maxEntries', PREVIEW)

    def test_small_window_disclosure_has_a_positive_width_budget(self):
        # SYNTHETIC: a fixed 6 px/character upper-bound projection, not a font
        # metric measurement. Main.qml:71 gives a 780 px Files window at
        # 1200x750 and 688 px at 760x500. The status label starts at 18 px;
        # the 138 px button sits 12 px from the right; the disclosure label
        # has 12 px left / 8 px right margins. Old copy leaves 284 px for a
        # 366 px disclosure at 760x500, reproducing the observed elision.
        advance = 6
        self.assertTrue(FIXED_STATUS in PREVIEW or OLD_STATUS in PREVIEW,
                        "unrecognised Home status expression")
        status_chars = len("Home · 8 places") if FIXED_STATUS in PREVIEW else len(
            "Home · 66 places · browse under home")
        needed = len(DISCLOSURE) * advance
        for screen_width, window_width in ((1200, 780), (760, 688)):
            with self.subTest(screen=screen_width):
                available = window_width - 188 - status_chars * advance
                self.assertGreaterEqual(available, needed,
                                        "recovery disclosure would elide")


class FailClosedBoundaryTests(unittest.TestCase):
    def test_recovery_hint_and_dynamic_a11y_boundary_are_unchanged(self):
        self.assertEqual(PREVIEW.count('"' + HINT + '"'), 1)
        self.assertIn('readonly property string retryHint: "' + HINT + '"',
                      PREVIEW)
        self.assertIn("return preview.feedback(status)", PREVIEW)
        # The footer names the condition the host reported. The old constant
        # "File manager unavailable" was printed for a missing file manager, a
        # disabled launcher and an absent probe alike - a cause the footer had
        # not checked - so it is gone and the derived line is pinned instead.
        self.assertIn("preview.fileManagerUnavailableLine", PREVIEW)
        self.assertNotIn('"File manager unavailable"', PREVIEW)
        self.assertNotIn('"File manager not opened — bridge unavailable"',
                         PREVIEW)
        self.assertIn("Accessible.name: fileManagerStatusLabel.text", PREVIEW)
        self.assertIn("Accessible.role: Accessible.AlertMessage", PREVIEW)
        self.assertIn("elide: Text.ElideRight", PREVIEW)
        # Keep the shared launcher boundary byte-identical too.
        self.assertIn('readonly property string retryHint: "' + HINT + '"',
                      LAUNCHER)

    def test_quick_controls_four_domains_stay_fail_closed_and_disabled(self):
        self.assertIn(
            'readonly property var domains: ["network", "audio", "power", '
            '"session"]', QUICK)
        self.assertIn("readonly property int domainCount: domains.length", QUICK)
        for domain, title in (("network", "Network"), ("audio", "Sound"),
                              ("power", "Power"), ("session", "Session")):
            with self.subTest(domain=domain):
                self.assertIn('case "%s": return "%s"' % (domain, title), QUICK)
        self.assertIn('default: return "Unknown — no host status"', QUICK)
        self.assertIn('status: "unknown"', QUICK)
        privileged = '"Unavailable — privileged host changes are not performed"'
        self.assertGreaterEqual(QUICK.count(privileged), 2)
        self.assertIn(
            "Status comes from the host; unavailable controls stay disabled",
            QUICK)
        self.assertIn("enabled: quickControls.canOpenSettings(modelData)", QUICK)
        self.assertIn("enabled: quickControls.canControl(modelData)", QUICK)
        self.assertIn("&& actionBridge && typeof actionBridge.request "
                      '=== "function"', QUICK)
        self.assertIn("&& bridgeReady()", QUICK)

    def test_quick_controls_rows_are_reachable_at_small_height(self):
        # T-CDX12 Q2/Q4: rows used to be a plain Column clipped by the card,
        # so the lower domains vanished with no way to reach them. It is now
        # a bounded Flickable whose bar appears only on real overflow.
        self.assertIn("Flickable {\n            id: rows\n", QUICK)
        self.assertNotIn("        Column {\n            id: rows\n", QUICK)
        self.assertIn("contentHeight: rowsColumn.implicitHeight", QUICK)
        self.assertIn("anchors.bottom: message.top", QUICK)
        self.assertIn("clip: true", QUICK)
        self.assertIn("active: rows.contentHeight > rows.height + 0.5", QUICK)


class DockGeometryInvariantTests(unittest.TestCase):
    def test_approved_tuple_and_bottom_inset_are_not_changed(self):
        self.assertEqual((theme_int("barHeight"), theme_int("dockSize"),
                          theme_int("dockPadding"), theme_int("dockSpacing")),
                         (32, 96, 14, 7))
        self.assertEqual((theme_int("tileSize"), theme_int("cornerRadius")),
                         (52, 24))
        for needle in ("height: canopyTheme.dockSize",
                       "anchors.horizontalCenter: parent.horizontalCenter",
                       "anchors.bottom: parent.bottom",
                       "anchors.bottomMargin: 22",
                       "width: Math.min(root.width - 32, "
                       "dockRow.implicitWidth + 2 * canopyTheme.dockPadding)"):
            with self.subTest(needle=needle):
                self.assertIn(needle, MAIN)

    def test_correctly_sized_small_windows_keep_the_whole_dock_in_frame(self):
        # QML geometry uses the owner-approved tileSize (52), not the legacy
        # Python mirror's 58 px tile. Both small windows fit this row width.
        dock_width = 8 * theme_int("tileSize") + 7 * theme_int("dockSpacing") \
            + 2 * theme_int("dockPadding")
        for width, height in ((1200, 750), (760, 500)):
            with self.subTest(size="%dx%d" % (width, height)):
                logical = min(width - 32, dock_width)
                bottom = height - 22
                top = bottom - theme_int("dockSize")
                self.assertEqual(logical, dock_width)
                self.assertLessEqual(logical, width - 32)
                self.assertGreaterEqual(top, 0)
                self.assertLessEqual(bottom, height)
                self.assertGreaterEqual((width - logical) / 2, 0)


if __name__ == "__main__":
    unittest.main()
