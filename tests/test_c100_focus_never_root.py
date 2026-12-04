"""Contract: no Classic overlay release path may focus the window root.

The 2026-12-04 arbitration rule is that focus is a destination or it does not
move. ``Window.window.contentItem`` is the window root: focusing it is the same
as focusing nowhere, because the root draws no focus ring and no keyboard
interaction depends on it. #1033 removed that branch from the launcher and the
notification centre; quick controls and settings still carried two sites each,
all four in the two paths Escape uses to hand focus back:

* ``releaseOverlayFocus()`` - the handoff when an overlay closes, and
* ``closeTopmostOverlay()`` - the second Escape, which used to "clear" focus
  by dropping it on the root.

The documented release order, evaluated top to bottom, is:

    1. the overlay beneath, if the shared stack holds one;
    2. the dock tile the overlay opened from;
    3. the first dock tile;
    4. no focus move at all, reported as the event target ``none``.

The scan covers all four overlay files, not only the two this change edits:
a regression in the launcher or the notification centre must fail here too.
These tests read source text. They do not start Qt, open a window or claim a
desktop acceptance result; frames are evidence of a different kind.
"""
from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"

# All four registered overlays. The launcher and the notification centre were
# fixed by #1033; quick controls and settings are fixed by this change. The
# scan is deliberately the union so neither pair can regress alone.
OVERLAY_FILES = (
    "LauncherOverlay.qml",
    "NotificationCenter.qml",
    "QuickControlsOverlay.qml",
    "SettingsPanel.qml",
)

# A focus call on the window root, however it is spelled: through
# ``Window.window.contentItem`` directly or through a ContentItem alias.
CONTENT_ITEM_FOCUS = re.compile(
    r"contentItem\s*\.\s*force(?:Active)?Focus\s*\(")
# A bare window is not a focus destination either.
BARE_WINDOW_FOCUS = re.compile(
    r"Window\s*\.\s*window\s*\.\s*force(?:Active)?Focus\s*\(")
# ``var root = Window.window.contentItem`` hides the same call from a plain
# scan, so the release paths must not bind the root at all.
ROOT_ALIAS = re.compile(
    r"=\s*Window\s*\.\s*window\s*\.\s*contentItem\s*;")

FOCUS_EVENT = re.compile(
    r"overlayStackEvent\s*\(\s*\"focus\"\s*,\s*overlayId\s*,\s*([^)]+)\)")


def normalized(text):
    if not isinstance(text, str):
        raise AssertionError("QML source must be text")
    return text.replace("\r\n", "\n")


def strip_comments(source):
    """Return source with ``//`` and ``/* */`` comments removed.

    String literals are preserved: a URL is not a comment and must not shift
    line content into the scan's blind spot.
    """
    text = normalized(source)
    out = []
    i = 0
    in_string = False
    quote = ""
    escaped = False
    while i < len(text):
        ch = text[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                in_string = False
            i += 1
            continue
        if ch in ('"', "'"):
            in_string = True
            quote = ch
            out.append(ch)
            i += 1
            continue
        if text.startswith("//", i):
            end = text.find("\n", i)
            if end < 0:
                break
            i = end
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                break
            i = end + 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def function_body(source, name):
    """Extract a QML function block by brace matching."""
    text = normalized(source)
    marker = "function %s(" % name
    start = text.find(marker)
    if start < 0:
        raise AssertionError("missing function " + name)
    if text.find(marker, start + 1) >= 0:
        raise AssertionError("duplicate function " + name)
    brace = text.find("{", start)
    if brace < 0:
        raise AssertionError("unbalanced function " + name)
    depth = 0
    for i in range(brace, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[brace:i + 1]
    raise AssertionError("unbalanced function " + name)


def focus_violations(source):
    """Every forbidden root-focus spelling in *source*, comments removed."""
    code = strip_comments(source)
    found = []
    for label, pattern in (
            ("contentItem focus call", CONTENT_ITEM_FOCUS),
            ("bare window focus call", BARE_WINDOW_FOCUS),
            ("window root alias", ROOT_ALIAS)):
        for match in pattern.finditer(code):
            found.append("%s: %s" % (label, match.group(0).strip()))
    return found


def release_order(body):
    """Return the byte positions of the four documented release steps."""
    markers = (
        ("overlay beneath", "var beneath = topmostOverlay()"),
        ("originating dock tile", "previousFocusItem.forceActiveFocus()"),
        ("first dock tile", "var dock = dockTile()"),
        ("none", 'overlayStackEvent("focus", overlayId, "none")'),
    )
    positions = []
    for label, marker in markers:
        index = body.find(marker)
        if index < 0:
            raise AssertionError("missing release step: " + label)
        positions.append((label, index))
    return positions


class OverlaySources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = {}
        for name in OVERLAY_FILES:
            path = CLASSIC / name
            if not path.is_file():
                raise AssertionError("missing overlay file: " + name)
            cls.sources[name] = path.read_text(encoding="utf-8")

    # -- the scan over all four files -------------------------------------

    def test_all_four_overlays_declare_the_release_path(self):
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                body = function_body(self.sources[name], "releaseOverlayFocus")
                self.assertIn("topmostOverlay()", body)
                self.assertIn("dockTile()", body)
                self.assertIn('"none"', body)

    def test_raw_sources_contain_no_content_item_focus_call(self):
        # Raw bytes, comments included: even a commented-out call invites the
        # next editor to uncomment it, and no comment needs that spelling.
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                self.assertEqual(
                    [], CONTENT_ITEM_FOCUS.findall(self.sources[name]))

    def test_code_only_sources_contain_no_content_item_focus_call(self):
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                self.assertEqual([], focus_violations(self.sources[name]))

    def test_no_bare_window_focus_call(self):
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                self.assertEqual(
                    [], BARE_WINDOW_FOCUS.findall(strip_comments(
                        self.sources[name])))

    def test_release_paths_do_not_alias_the_window_root(self):
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                body = strip_comments(function_body(
                    self.sources[name], "releaseOverlayFocus"))
                self.assertIsNone(ROOT_ALIAS.search(body))

    # -- the documented order ---------------------------------------------

    def test_release_chain_follows_the_documented_order(self):
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                positions = release_order(function_body(
                    self.sources[name], "releaseOverlayFocus"))
                labels = [label for label, _ in positions]
                self.assertEqual(
                    ["overlay beneath", "originating dock tile",
                     "first dock tile", "none"], labels)
                indexes = [index for _, index in positions]
                self.assertEqual(indexes, sorted(indexes))

    def test_release_reports_dock_for_both_dock_steps(self):
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                body = function_body(
                    self.sources[name], "releaseOverlayFocus")
                targets = FOCUS_EVENT.findall(body)
                self.assertEqual(
                    ["beneath", '"dock"', '"dock"', '"none"'], targets)

    def test_release_comment_documents_the_chain(self):
        # The order is a rule, not an accident of statement order: the code
        # that implements it must say so where the next editor reads it.
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                body = normalized(function_body(
                    self.sources[name], "releaseOverlayFocus"))
                self.assertIn("the overlay", body.replace("\n", " "))
                self.assertIn("dock tile", body)
                self.assertIn("no move at all", body)

    def test_release_returns_after_offering_the_underlying_overlay(self):
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                body = function_body(
                    self.sources[name], "releaseOverlayFocus")
                self.assertRegex(
                    body,
                    r'overlayStackEvent\("focus", overlayId, beneath\)\s*'
                    r"return")

    def test_release_returns_after_offering_the_originating_tile(self):
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                body = function_body(
                    self.sources[name], "releaseOverlayFocus")
                self.assertRegex(
                    body,
                    r'previousFocusItem\.forceActiveFocus\(\)\s*'
                    r'overlayStackEvent\("focus", overlayId, "dock"\)\s*'
                    r"previousFocusItem = null\s*return")

    # -- the none case ----------------------------------------------------

    def test_release_none_case_moves_no_focus(self):
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                body = function_body(
                    self.sources[name], "releaseOverlayFocus")
                dock = body.find("var dock = dockTile()")
                self.assertGreaterEqual(dock, 0)
                fallback = body.find("} else {", dock)
                self.assertGreater(fallback, dock)
                tail = body[fallback:]
                self.assertEqual(1, tail.count('"none"'))
                self.assertNotIn("forceActiveFocus", tail)
                self.assertNotIn("contentItem", tail)

    def test_release_none_event_is_the_only_final_step(self):
        # Nothing may follow the none report inside the fallback: a focus
        # move after the event would contradict what was just announced.
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                body = function_body(
                    self.sources[name], "releaseOverlayFocus")
                event = body.find(
                    'overlayStackEvent("focus", overlayId, "none")')
                self.assertGreater(event, 0)
                self.assertNotIn("forceActiveFocus", body[event:])

    # -- Escape keeps its behaviour, not its root drop --------------------

    def test_escape_path_moves_no_focus_onto_the_root(self):
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                body = strip_comments(function_body(
                    self.sources[name], "closeTopmostOverlay"))
                self.assertNotIn("contentItem", body)
                self.assertNotIn("Window.window.contentItem", body)

    def test_second_escape_still_reports_none(self):
        # Quick controls and settings hand focus to the dock on the first
        # Escape and report none on the second. The consume/return contract
        # is unchanged; only the root focus call is gone.
        for name in ("QuickControlsOverlay.qml", "SettingsPanel.qml"):
            with self.subTest(file=name):
                body = function_body(
                    self.sources[name], "closeTopmostOverlay")
                self.assertEqual(
                    1, body.count('overlayStackEvent("focus", overlayId, "none")'))
                self.assertRegex(
                    body,
                    r"if \(dock && Window\.window\) \{\s*"
                    r'(?://[^\n]*\n\s*)*'
                    r'overlayStackEvent\("focus", overlayId, "none"\)\s*'
                    r"return true")

    def test_escape_still_dismisses_its_own_overlay(self):
        expected = {
            "QuickControlsOverlay.qml": "quickControls.dismissControls",
            "SettingsPanel.qml": "settingsPanel.dismissPanel",
            "LauncherOverlay.qml": "launcher.dismissLauncher",
            "NotificationCenter.qml": "notificationCenter.dismissCenter",
        }
        for name, call in expected.items():
            with self.subTest(file=name):
                body = function_body(
                    self.sources[name], "closeTopmostOverlay")
                self.assertIn(call, body)
                self.assertIn('"topmost"', body)

    # -- controls: the scanner fires on regressions, not on QML itself ----

    def test_label_content_item_property_is_not_a_focus_call(self):
        # ``contentItem: Label {`` and ``overlayHost()`` legitimately read the
        # ContentItem. Only a focus call on it is forbidden.
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                self.assertIn("contentItem", self.sources[name])
                self.assertEqual([], focus_violations(self.sources[name]))

    def test_negative_control_readded_call_fails_each_file(self):
        regression = (
            "\n        Window.window.contentItem.forceActiveFocus()\n")
        for name in OVERLAY_FILES:
            with self.subTest(file=name):
                with tempfile.TemporaryDirectory() as scratch:
                    copy = Path(scratch) / name
                    copy.write_text(self.sources[name], encoding="utf-8")
                    body = function_body(
                        copy.read_text(encoding="utf-8"),
                        "releaseOverlayFocus")
                    mutated = normalized(copy.read_text(encoding="utf-8"))
                    mutated = mutated.replace(
                        body, body.replace("{", "{" + regression, 1), 1)
                    copy.write_text(mutated, encoding="utf-8")
                    violations = focus_violations(
                        copy.read_text(encoding="utf-8"))
                    self.assertTrue(violations)
                    self.assertIn("contentItem focus call", violations[0])

    def test_negative_control_alias_fails(self):
        mutated = self.sources["QuickControlsOverlay.qml"].replace(
            "var dock = dockTile()",
            "var root = Window.window.contentItem;\n        var dock = dockTile()",
            1)
        self.assertTrue(focus_violations(mutated))

    def test_negative_control_bare_window_fails(self):
        mutated = self.sources["SettingsPanel.qml"].replace(
            'overlayStackEvent("focus", overlayId, "none")',
            'Window.window.forceActiveFocus()\n'
            '            overlayStackEvent("focus", overlayId, "none")',
            1)
        self.assertTrue(focus_violations(mutated))

    def test_commented_call_is_not_a_violation(self):
        # A comment is not a call. The code-only scan must stay honest in
        # both directions, or the negative control above proves nothing.
        commented = self.sources["SettingsPanel.qml"].replace(
            "var dock = dockTile()",
            "// Window.window.contentItem.forceActiveFocus()\n"
            "        var dock = dockTile()",
            1)
        self.assertEqual([], focus_violations(commented))


if __name__ == "__main__":
    unittest.main()
