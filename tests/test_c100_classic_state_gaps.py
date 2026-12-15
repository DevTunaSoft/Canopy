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
    facts = "\n".join(f"  {k} = {v}" for k, v in sorted(run.facts.items()))
    reasons = ", ".join(run.verdict.reasons) if run.verdict else "no verdict"
    test.assertTrue(run.verdict is not None and run.verdict.passed,
                    "state legs failed: %s\n%s\n%s" % (reasons, facts,
                                                       run.output[-1500:]))


# ---------------------------------------------------------------------------
# Source contracts: the same claims without a Qt toolchain.
# ---------------------------------------------------------------------------
def _source(path: Path) -> str:
    return strip_comments(normalized(path.read_text(encoding="utf-8")))


def _blocks(source: str, opener: str) -> list[str]:
    """Every balanced block opened by ``opener`` (a regex match)."""
    opens = [source.find("{", match.end() - 1)
             for match in re.finditer(opener, source)]
    return [block_body(source, at)[0] for at in opens if at >= 0]


class DockTileContract(unittest.TestCase):
    """One rectangle carries the hover fill and the focus border."""

    def test_hover_fill_and_focus_border_share_one_rectangle(self):
        background = _blocks(_source(DOCK_TILE), r"\bbackground:\s*Item\s*\{")
        self.assertEqual(len(background), 1,
                         "DockTile.qml must declare exactly one background Item")
        rectangles = _blocks(background[0], r"\bRectangle\s*\{")
        halo = [i for i, body in enumerate(rectangles)
                if all(re.search(needle, body) for needle in (
                    r"visible:\s*tile\.hovered\s*\|\|\s*tile\.activeFocus",
                    r'color:\s*tile\.hovered\s*\?\s*"#30ffffff"',
                    r"border\.width:\s*tile\.activeFocus\s*\?\s*2\s*:\s*0"))]
        self.assertEqual(len(halo), 1,
                         "exactly one rectangle paints the fill and the border")
        body = rectangles[halo[0]]
        self.assertRegex(body, r"border\.color:\s*tile\.activeFocus\s*\?")
        self.assertRegex(body, r"width:\s*56\b")
        self.assertRegex(body, r"height:\s*56\b")
        for index, other in enumerate(rectangles):
            if index != halo[0]:
                self.assertNotRegex(other, r"tile\.(hovered|activeFocus)",
                                    "no second rectangle may paint hover or focus")

    def test_focus_border_is_not_bound_to_hover(self):
        source = _source(DOCK_TILE)
        self.assertNotRegex(source, r"border\.width:\s*tile\.hovered",
                            "a focus border bound to hover is 'no dock focus'")
        self.assertNotRegex(source, r"visible:\s*tile\.hovered\s*$",
                            "the halo must stay visible for keyboard focus alone")


class SettingsDismissContract(unittest.TestCase):
    """The dismiss scrim is a separate surface painted under the card."""

    def test_scrim_is_a_sibling_below_the_card_and_dismisses_only_on_click(self):
        source = _source(SETTINGS)
        card = source.find('objectName: "canopySettingsPanelCard"')
        scrim = source.find("onClicked: settingsPanel.closePanel()")
        self.assertGreater(min(card, scrim), 0, "card or dismiss scrim not found")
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
    def test_shell_is_at_rest_at_start_and_after_every_overlay_closes(self):
        # The classifier asserts all four overlays: nothing opened/visible at
        # rest, open+focus on demand, and a close that restores both.
        run = measured(probe.REST)
        assert_passes(self, run)
        for key in OVERLAY_FILES:
            self.assertIs(run.facts.get(f"{key}_opened_at_rest"), False)
            self.assertIs(run.facts.get(f"{key}_visible_at_rest"), False)
            self.assertIs(run.facts.get(f"{key}_focus_returns_to_root"), True)


# ---------------------------------------------------------------------------
# 2. settings/none/hover-panel/overlays/unlocked/none -- the refusal path.
# ---------------------------------------------------------------------------
class SettingsHoverState(unittest.TestCase):
    def test_hover_inside_the_panel_is_not_the_dismiss_surface(self):
        # The classifier asserts: hover target inside the card, panel still
        # open/visible/focused after hover and after an inside click, and the
        # outside click hitting the scrim and dismissing to the root.
        run = measured(probe.SETTINGS_HOVER)
        assert_passes(self, run)
        self.assertIs(run.facts.get("outside_hit_is_scrim"), True,
                      "the outside click must be the dismissal path, or the "
                      "inside-click leg above proves nothing")


# ---------------------------------------------------------------------------
# 3. closed/none/hover-dock/dock-tile/unlocked/none -- two halos, one tile.
# ---------------------------------------------------------------------------
class DockTileHoverFocusState(unittest.TestCase):
    def test_hover_and_focus_paint_from_one_rectangle(self):
        run = measured(probe.DOCK_TILE)
        assert_passes(self, run)
        self.assertEqual([run.facts.get(key) for key in
                          ("halo_x", "halo_y", "halo_width", "halo_height")],
                         [1, 7, 56, 56])
        self.assertEqual([run.facts.get("both_fill"),
                          run.facts.get("both_border_width"),
                          run.facts.get("both_border_color")],
                         ["#30ffffff", 2, "#aac9f2ff"])

    def test_focus_border_is_visible_while_the_tile_is_hovered(self):
        run = measured(probe.DOCK_TILE)
        assert_passes(self, run)
        hover_edge = probe.rgb(run.facts, "hover_edge")
        both_edge = probe.rgb(run.facts, "both_edge")
        self.assertGreaterEqual(
            max(abs(a - b) for a, b in zip(hover_edge, both_edge)), 12,
            "the focus border must change the edge pixel while hovered")
        self.assertLessEqual(
            max(abs(a - b) for a, b in zip(
                probe.rgb(run.facts, "focus_only_edge"), both_edge)), 6,
            "the border looks the same with and without hover")
        self.assertIs(run.facts.get("focus_only_tile_hovered"), False)
        self.assertEqual(run.facts.get("focus_only_border_width"), 2)

    def test_hover_fill_survives_the_focus_border(self):
        run = measured(probe.DOCK_TILE)
        assert_passes(self, run)
        alpha = 0x30 / 255.0
        expected = [255 * alpha + value * (1 - alpha)
                    for value in probe.rgb(run.facts, "rest_mid")]
        self.assertLessEqual(
            max(abs(a - b) for a, b in zip(
                probe.rgb(run.facts, "both_mid"), expected)), 3,
            "the focused halo must still paint the hover fill")


if __name__ == "__main__":
    unittest.main()
