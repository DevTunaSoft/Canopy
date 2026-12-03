"""Dock tooltip must not paint above an overlay, and its pins must match.

The measured Classic defect: a dock tooltip that is already visible stays on
top of an overlay opened by keyboard, because ``ToolTip.visible`` was bound to
``hovered`` alone. A tooltip is a separate always-on-top window, so hiding it
once when a surface opens is not enough; visibility has to be a function of the
overlay state. ``DockTile.qml`` now reads the live ``visible`` property of every
window-level overlay surface, which also registers those properties as binding
dependencies: an overlay that opens under an existing tooltip takes the
tooltip down without a pointer move.

This module is a source/binding contract audit, not compiled Qt evidence and
not visual acceptance. It fails closed in three ways: a newly registered
overlay that DockTile does not name, a tooltip binding that no longer gates on
overlay state, and a pin that no longer describes the shipped bytes.

The pins below deliberately compare the shipped file against the literals
themselves. A pin may move only together with the bytes it describes, in the
same reviewed change (see PR body: owner visual approval required).
"""
from __future__ import annotations

import hashlib
import re
import tempfile
import unittest
from pathlib import Path

from tests.test_classic_dock_frozen import DOCK_TILE_GIT_BLOB_SHA1
from tools import protected_asset_guard as guard

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
DOCK = CLASSIC / "DockTile.qml"
MAIN = CLASSIC / "Main.qml"
MAIN_CPP = CLASSIC / "main.cpp"
DOCK_RELATIVE = "prototype/classic/DockTile.qml"
ACTIVATION_HOST_TEST = ROOT / "tests" / "test_classic_window_activation_host.py"

# A full-window overlay surface is a QML component that starts hidden and is
# shown only when its ``opened`` state flips. PreviewWindow and the Files
# window are separate top-level windows, not in-window overlays over the dock.
OVERLAY_OPEN_MARKER = "visible: opened"


def qml_object_name(text: str) -> str | None:
    """First objectName in a component: the root item's identity."""
    match = re.search(r'^[ \t]{0,8}objectName:[ \t]*"([^"]+)"',
                      text, re.MULTILINE)
    return match.group(1) if match else None


def dock_overlay_names(text: str) -> list[str]:
    block = re.search(
        r"readonly property var overlaySurfaceNames:\s*\[(.*?)\]",
        text, re.DOTALL)
    if not block:
        return []
    return re.findall(r'"([^"]+)"', block.group(1))


def discover_overlay_surfaces(root: Path = CLASSIC) -> dict[str, str]:
    """Every in-window overlay surface: a QML component shown by `opened`."""
    found: dict[str, str] = {}
    for path in sorted(root.glob("*.qml")):
        text = path.read_text(encoding="utf-8")
        if OVERLAY_OPEN_MARKER not in text:
            continue
        name = qml_object_name(text)
        if name:
            found[name] = path.name
    return found


def overlay_open(names: list[str], visible: set[str],
                 siblings: list[str] | None = None) -> bool:
    """The decision the QML function must implement, over parsed names."""
    for sibling in (siblings if siblings is not None else names):
        if sibling in visible and sibling in names:
            return True
    return False


def tooltip_visible(binding: str, hovered: bool, open_overlay: bool) -> bool:
    """Evaluate the single parsed guard form, without executing repo code."""
    if binding == "hovered && !tile.overlayOpen()":
        return hovered and not open_overlay
    raise AssertionError("unrecognised ToolTip.visible binding: " + binding)


class DockTooltipOverlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dock = DOCK.read_text(encoding="utf-8")
        cls.dock_bytes = DOCK.read_bytes()
        cls.names = dock_overlay_names(cls.dock)
        cls.surfaces = discover_overlay_surfaces()

    def binding(self) -> str:
        match = re.search(r"^\s*ToolTip\.visible:\s*(.+?)\s*$",
                          self.dock, re.MULTILINE)
        self.assertIsNotNone(match, "DockTile.qml has no ToolTip.visible binding")
        return match.group(1)

    def test_overlay_registry_names_every_overlay_surface(self):
        self.assertTrue(self.surfaces, "overlay census found no surfaces")
        self.assertTrue(self.names, "DockTile.qml names no overlay surfaces")
        self.assertEqual(len(self.names), len(set(self.names)),
                         "duplicate overlay surface name")
        self.assertEqual(sorted(self.names), sorted(self.surfaces),
                         "DockTile.qml must name every in-window overlay")
        # Census hygiene: each counted component is really instantiated by the
        # shell, so a stray QML file cannot force a bogus dock entry.
        main_qml = MAIN.read_text(encoding="utf-8")
        cpp = MAIN_CPP.read_text(encoding="utf-8")
        for name, filename in self.surfaces.items():
            stem = Path(filename).stem
            with self.subTest(overlay=name):
                self.assertTrue(
                    stem + " {" in main_qml
                    or "qrc:/Canopy/Classic/" + filename in cpp,
                    stem + " is not instantiated by the shell")

    def test_new_overlay_surface_is_detected(self):
        # Negative control for the census itself: a component that starts
        # hidden behind `visible: opened` must be counted, so adding one
        # without naming it in DockTile.qml cannot silently pass.
        synthetic = ('Item {\n    objectName: "canopySyntheticOverlay"\n'
                     '    visible: opened\n}\n')
        closed = ('Item {\n    objectName: "canopyNotAnOverlay"\n'
                  '    visible: false\n}\n')
        with tempfile.TemporaryDirectory(prefix="dock-overlay-census-") as temp:
            root = Path(temp)
            (root / "SyntheticOverlay.qml").write_text(synthetic,
                                                       encoding="utf-8")
            (root / "ClosedPanel.qml").write_text(closed, encoding="utf-8")
            self.assertEqual(discover_overlay_surfaces(root),
                             {"canopySyntheticOverlay":
                              "SyntheticOverlay.qml"})

    def test_tooltip_visibility_is_gated_on_overlay_state(self):
        self.assertEqual(self.binding(), "hovered && !tile.overlayOpen()",
                         "a hover-only binding lets the tooltip outlive its hover")

    def test_overlay_open_reads_live_visibility_of_named_surfaces(self):
        # The guard must inspect each sibling's current `visible`; reading it
        # is what makes the tooltip binding re-evaluate when an overlay opens.
        for needle in ("tile.Window.window",
                       "host.contentItem.children",
                       "item.visible",
                       "overlaySurfaceNames.indexOf(item.objectName) >= 0",
                       "return true",
                       "return false"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.dock)

    def test_no_overlay_can_be_open_while_the_tooltip_is_visible(self):
        binding = self.binding()
        # Overlays are opened one at a time by the shell. Even with the pointer
        # still hovering a dock tile (hovered=True) every one must suppress it.
        for name in self.surfaces:
            with self.subTest(overlay=name):
                opened = overlay_open(self.names, {name})
                self.assertTrue(opened, name + " is not treated as open")
                self.assertFalse(
                    tooltip_visible(binding, hovered=True,
                                    open_overlay=opened),
                    "tooltip can paint above open overlay " + name)

    def test_closed_or_foreign_surfaces_do_not_suppress_the_tooltip(self):
        binding = self.binding()
        opened = overlay_open(self.names, set(), siblings=["canopyDock"])
        self.assertFalse(opened)
        self.assertTrue(tooltip_visible(binding, hovered=True,
                                        open_overlay=opened))
        self.assertFalse(tooltip_visible(binding, hovered=False,
                                         open_overlay=False))

    def test_pins_describe_the_shipped_dock_tile(self):
        self.assertEqual(self.dock_bytes.count(b"\r"), 0,
                         "DockTile.qml must stay LF so the pins describe the blob")
        expected_sha, expected_size = guard.PROTECTED_FILES[DOCK_RELATIVE]
        self.assertEqual(hashlib.sha256(self.dock_bytes).hexdigest(),
                         expected_sha,
                         "guard SHA-256 does not describe the shipped DockTile.qml")
        self.assertEqual(len(self.dock_bytes), expected_size,
                         "guard byte count does not describe DockTile.qml")
        blob = hashlib.sha1(b"blob " + str(len(self.dock_bytes)).encode()
                            + b"\0" + self.dock_bytes).hexdigest()
        self.assertEqual(blob, DOCK_TILE_GIT_BLOB_SHA1,
                         "blob pin does not describe the shipped DockTile.qml")
        # The activation-host test carries a second literal copy of the blob
        # pin. Both must move with the bytes or the suite disagrees with itself.
        inline = re.findall(r'"([0-9a-f]{40})"',
                            ACTIVATION_HOST_TEST.read_text(encoding="utf-8"))
        self.assertIn(blob, inline,
                      "activation-host blob literal does not match DockTile.qml")


if __name__ == "__main__":
    unittest.main()
