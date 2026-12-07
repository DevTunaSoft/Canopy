"""Close three of the 21 reachable-but-untested states the matrix calls MISSING.

``tools/qa/state_matrix.py`` reports 523 Classic states with no test. The triage
(``docs/evidence/state-matrix-triage-20261206.md``) found 21 of them reachable
and untested; these are the three it ranks first, each measured against the real
QML sources by ``tools/qa/classic_state_gap_probe.py`` -- a compiled offscreen
probe that loads the components through their own public methods and real
pointer events, not a mock of them.

1. ``closed/none/idle/none/unlocked/none`` -- the shell at rest. Nothing open,
   nothing visible, focus owned by the window root; and every overlay that is
   opened returns the shell to exactly that state when closed. This is the
   premise the matrix's 756 ``IMPOSSIBLE`` verdicts rest on.
2. ``settings/none/hover-panel/overlays/unlocked/none`` -- settings open with
   the pointer over the panel's own surface. The hover target is inside the
   card, not the dismiss scrim; the panel stays open and keeps focus, while a
   click on the scrim does dismiss (so the outside path is proved, not assumed).
3. ``closed/none/hover-dock/dock-tile/unlocked/none`` -- a dock tile hovered and
   focused at once. ``DockTile.qml`` paints the hover fill and the 2px keyboard
   focus border from one 56x56 rectangle; the focus border is visible in pixels
   while the tile is hovered, and the hover fill survives it.

Each runtime test is a gate: the probe's verdict names the failed leg, and the
measurement is of rendered state (effective visibility, window focus, sampled
pixels), so a regression in the QML changes a fact rather than a comment.
"""
from __future__ import annotations

import re
from pathlib import Path
import unittest

from tests.qml_source_support import block_body, normalized, strip_comments
from tools.qa import classic_state_gap_probe as probe

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
DOCK_TILE = CLASSIC / "DockTile.qml"
SETTINGS = CLASSIC / "SettingsPanel.qml"

# The overlay roots the shell composes, with the file that owns each one.
OVERLAY_FILES = {
    "launcher": "LauncherOverlay.qml",
    "settings": "SettingsPanel.qml",
    "center": "NotificationCenter.qml",
    "controls": "QuickControlsOverlay.qml",
}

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


def assert_passes(test: unittest.TestCase, run: probe.Run) -> None:
    facts = "\n".join(f"  {key} = {value}"
                      for key, value in sorted(run.facts.items()))
    test.assertTrue(
        run.verdict is not None and run.verdict.passed,
        "state legs failed: %s\n%s\n%s"
        % (", ".join(run.verdict.reasons) if run.verdict else "no verdict",
           facts, run.output[-1500:]))


def fact(test: unittest.TestCase, run: probe.Run, key: str):
    test.assertIn(key, run.facts, "fact not measured: " + key)
    return run.facts[key]


# ---------------------------------------------------------------------------
# Source contracts: the same claims without a Qt toolchain.
# ---------------------------------------------------------------------------
def _source(path: Path) -> str:
    return strip_comments(normalized(path.read_text(encoding="utf-8")))


def _blocks(source: str, opener: str) -> list[str]:
    """Every balanced block opened by ``opener`` (a regex match)."""
    blocks = []
    for match in re.finditer(opener, source):
        brace = source.find("{", match.end() - 1)
        if brace < 0:
            continue
        body, _ = block_body(source, brace)
        blocks.append(body)
    return blocks


class DockTileContract(unittest.TestCase):
    """One rectangle carries the hover fill and the focus border."""

    def test_hover_fill_and_focus_border_share_one_rectangle(self):
        source = _source(DOCK_TILE)
        background = _blocks(source, r"\bbackground:\s*Item\s*\{")
        self.assertEqual(len(background), 1,
                         "DockTile.qml must declare exactly one background Item")
        rectangles = _blocks(background[0], r"\bRectangle\s*\{")
        self.assertGreaterEqual(len(rectangles), 1)

        fill = [index for index, body in enumerate(rectangles)
                if re.search(r"color:\s*tile\.hovered\s*\?", body)]
        border = [index for index, body in enumerate(rectangles)
                  if re.search(r"border\.width:\s*tile\.activeFocus\s*\?", body)]
        shown = [index for index, body in enumerate(rectangles)
                 if re.search(r"visible:\s*tile\.hovered\s*\|\|\s*tile\.activeFocus",
                              body)]
        self.assertEqual(len(fill), 1, "exactly one rectangle paints the hover fill")
        self.assertEqual(fill, border,
                         "the focus border must be painted by the same rectangle "
                         "as the hover fill, not a second one")
        self.assertEqual(fill, shown,
                         "the fill/border rectangle must be visible for hover OR focus")

        halo = rectangles[fill[0]]
        self.assertRegex(halo, r"border\.color:\s*tile\.activeFocus\s*\?")
        self.assertRegex(halo, r"border\.width:\s*tile\.activeFocus\s*\?\s*2\s*:\s*0")
        self.assertRegex(halo, r"color:\s*tile\.hovered\s*\?\s*\"#30ffffff\"\s*:\s*\"#18ffffff\"")
        self.assertRegex(halo, r"width:\s*56\b")
        self.assertRegex(halo, r"height:\s*56\b")

    def test_focus_border_is_not_bound_to_hover(self):
        source = _source(DOCK_TILE)
        self.assertNotRegex(
            source, r"border\.width:\s*tile\.hovered",
            "the focus border bound to hover is the 'dock has no focus' defect")
        self.assertNotRegex(
            source, r"visible:\s*tile\.hovered\s*$",
            "the halo must stay visible for keyboard focus alone")


class RestStateContract(unittest.TestCase):
    """Every overlay root starts closed and only shows itself when opened."""

    def test_overlays_start_closed_and_visibility_follows_opened(self):
        for key, filename in OVERLAY_FILES.items():
            with self.subTest(overlay=key):
                source = _source(CLASSIC / filename)
                self.assertRegex(source, r"property bool opened:\s*false\b")
                self.assertRegex(source, r"visible:\s*opened\b")
                self.assertNotRegex(source, r"visible:\s*true\b")


class SettingsDismissContract(unittest.TestCase):
    """The dismiss scrim is a separate surface painted under the card."""

    def test_scrim_is_a_sibling_below_the_card_and_dismisses_only_on_click(self):
        source = _source(SETTINGS)
        card = source.find('objectName: "canopySettingsPanelCard"')
        self.assertGreater(card, 0, "settings card not found")
        scrim = source.find("onClicked: settingsPanel.closePanel()")
        self.assertGreater(scrim, 0, "dismiss scrim not found")
        self.assertLess(scrim, card,
                        "the scrim is declared before the card, so it paints under it")
        mouse_area = _blocks(source[:card], r"\bMouseArea\s*\{")
        self.assertTrue(mouse_area, "the scrim MouseArea must exist before the card")
        body = mouse_area[-1]
        self.assertIn("onClicked: settingsPanel.closePanel()", body)
        self.assertNotRegex(
            body, r"on(Entered|Exited|PositionChanged)",
            "hover is not a dismissal trigger: only a click outside closes the panel")


# ---------------------------------------------------------------------------
# 1. closed/none/idle/none/unlocked/none -- the shell at rest.
# ---------------------------------------------------------------------------
class RestState(unittest.TestCase):
    def test_no_overlay_is_open_or_visible_before_any_open(self):
        run = measured(probe.REST)
        assert_passes(self, run)
        self.assertIs(fact(self, run, "focus_is_shell_root_at_rest"), True)
        for key in OVERLAY_FILES:
            with self.subTest(overlay=key):
                self.assertIs(fact(self, run, f"{key}_opened_at_rest"), False)
                self.assertIs(fact(self, run, f"{key}_visible_at_rest"), False)

    def test_every_overlay_returns_to_rest_after_close(self):
        run = measured(probe.REST)
        assert_passes(self, run)
        for key in OVERLAY_FILES:
            with self.subTest(overlay=key):
                self.assertIs(fact(self, run, f"{key}_opened_after_open"), True)
                self.assertIs(fact(self, run, f"{key}_visible_after_open"), True)
                self.assertIs(fact(self, run, f"{key}_focus_inside_after_open"), True)
                self.assertIs(fact(self, run, f"{key}_opened_after_close"), False)
                self.assertIs(fact(self, run, f"{key}_visible_after_close"), False)
                self.assertIs(fact(self, run, f"{key}_focus_returns_to_root"), True)


# ---------------------------------------------------------------------------
# 2. settings/none/hover-panel/overlays/unlocked/none -- the refusal path.
# ---------------------------------------------------------------------------
class SettingsHoverState(unittest.TestCase):
    def test_pointer_inside_the_open_panel_is_not_the_dismiss_surface(self):
        run = measured(probe.SETTINGS_HOVER)
        assert_passes(self, run)
        self.assertIs(fact(self, run, "inside_hit_is_in_card"), True)
        self.assertIs(fact(self, run, "opened_after_hover_inside"), True)
        self.assertIs(fact(self, run, "visible_after_hover_inside"), True)
        self.assertIs(fact(self, run, "focus_inside_after_hover"), True)

    def test_click_inside_the_card_does_not_dismiss_but_the_scrim_does(self):
        run = measured(probe.SETTINGS_HOVER)
        assert_passes(self, run)
        self.assertIs(fact(self, run, "opened_after_inside_click"), True)
        self.assertIs(fact(self, run, "visible_after_inside_click"), True)
        # The other half: the outside click really is a dismissal, so the
        # inside-click assertion is not vacuous.
        self.assertIs(fact(self, run, "outside_hit_is_scrim"), True)
        self.assertIs(fact(self, run, "opened_after_outside_click"), False)
        self.assertIs(fact(self, run, "visible_after_outside_click"), False)
        self.assertIs(fact(self, run, "focus_at_root_after_outside_click"), True)


# ---------------------------------------------------------------------------
# 3. closed/none/hover-dock/dock-tile/unlocked/none -- two halos, one tile.
# ---------------------------------------------------------------------------
class DockTileHoverFocusState(unittest.TestCase):
    def test_hover_and_focus_paint_from_one_rectangle(self):
        run = measured(probe.DOCK_TILE)
        assert_passes(self, run)
        self.assertEqual(fact(self, run, "halo_width"), 56)
        self.assertEqual(fact(self, run, "halo_height"), 56)
        self.assertEqual(fact(self, run, "halo_x"), 1)
        self.assertEqual(fact(self, run, "halo_y"), 7)
        self.assertIs(fact(self, run, "rest_halo_visible"), False)
        self.assertIs(fact(self, run, "both_halo_visible"), True)
        self.assertEqual(fact(self, run, "both_fill"), "#30ffffff")
        self.assertEqual(fact(self, run, "both_border_width"), 2)
        self.assertEqual(fact(self, run, "both_border_color"), "#aac9f2ff")
        self.assertIs(fact(self, run, "both_tile_hovered"), True)
        self.assertIs(fact(self, run, "both_tile_focused"), True)

    def test_focus_border_is_visible_while_the_tile_is_hovered(self):
        run = measured(probe.DOCK_TILE)
        assert_passes(self, run)
        hover_edge = tuple(fact(self, run, f"hover_edge_{channel}")
                           for channel in "rgb")
        both_edge = tuple(fact(self, run, f"both_edge_{channel}")
                          for channel in "rgb")
        focus_edge = tuple(fact(self, run, f"focus_only_edge_{channel}")
                           for channel in "rgb")
        self.assertGreaterEqual(
            max(abs(a - b) for a, b in zip(hover_edge, both_edge)), 12,
            "the focus border must change the edge pixel while hovered")
        self.assertLessEqual(
            max(abs(a - b) for a, b in zip(focus_edge, both_edge)), 6,
            "the border looks the same with and without hover")
        self.assertIs(fact(self, run, "focus_only_tile_hovered"), False)
        self.assertEqual(fact(self, run, "focus_only_border_width"), 2)

    def test_hover_fill_survives_the_focus_border(self):
        run = measured(probe.DOCK_TILE)
        assert_passes(self, run)
        backdrop = tuple(fact(self, run, f"rest_mid_{channel}") for channel in "rgb")
        both_mid = tuple(fact(self, run, f"both_mid_{channel}") for channel in "rgb")
        expected = tuple(255 * (0x30 / 255.0) + value * (1 - 0x30 / 255.0)
                         for value in backdrop)
        self.assertLessEqual(
            max(abs(a - b) for a, b in zip(both_mid, expected)), 3,
            "the focused halo must still paint the hover fill, not replace it")


if __name__ == "__main__":
    unittest.main()
