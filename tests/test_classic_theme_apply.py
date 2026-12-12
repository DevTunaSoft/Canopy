"""Static gates for applying the stored theme and reduced-motion preference.

These tests parse the checked-in QML. They do not compile Qt, capture a frame
or claim owner visual acceptance. They guard the properties this change owns:

* one palette indirection with a complete token set in light and dark;
* the same complete token set in both modes, sourced from approved colours;
* a theme preference that is read at startup and applied on notification;
* every animation/transition duration going through the one motion policy;
* reduced motion resolving unset -> native hint -> full;
* Settings exposing the theme value domain and applying a pick immediately;
* no component gaining a new hardcoded colour (negative control included).
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
THEME_PATH = CLASSIC / "Theme.qml"
SETTINGS_PATH = CLASSIC / "SettingsPanel.qml"
THEME = THEME_PATH.read_text(encoding="utf-8")
SETTINGS = SETTINGS_PATH.read_text(encoding="utf-8")

HEX_RE = re.compile(r"#[0-9a-fA-F]{6,8}")
ANIMATION_TYPES = (
    "Behavior on", "NumberAnimation", "PropertyAnimation", "ColorAnimation",
    "Vector3dAnimation", "RotationAnimation", "PathAnimation",
    "SmoothedAnimation", "SpringAnimation", "PauseAnimation",
    "SequentialAnimation", "ParallelAnimation", "ScaleAnimator",
    "OpacityAnimator", "XAnimator", "YAnimator",
)
ANIMATION_RE = re.compile(
    r"(?m)^\s*(Behavior on [\w.]+|(?:" + "|".join(ANIMATION_TYPES[1:])
    + r"))\s*\{")

# Existing frozen component-local literals. This change does not own those
# files, so they stay pinned rather than silently rewritten here. The gate
# fails when any file outside Theme.qml gains a literal that is not in this
# baseline; that is the negative control for a colour that bypasses the theme.
# Baseline re-taken on trunk e4a3e273 when this branch was rebased: the
# components below moved in later trunk work, so their literals are the
# trunk set. SettingsPanel.qml stays absent on purpose: it is token-only.
# Re-taken for the carry merge into trunk d68483a8: Main.qml capsule/focus
# work on trunk added six literals this branch never wrote (the branch does
# not touch Main.qml), so the Main.qml set below is the current trunk set.
# No literal was added or removed by this branch in any component.
FROZEN_COMPONENT_HEX = {
    "ClockLabel.qml": ["#f7f5eb"],
    "DockTile.qml": [
        "#18ffffff", "#2f4f69", "#30ffffff", "#496b82", "#aac9f2ff",
    ],
    "FolderTile.qml": ["#34465c", "#a7c7e4", "#dcecfb", "#f0f6fa"],
    "LauncherOverlay.qml": [
        "#263a4f", "#2b3e52", "#2c4055", "#657b90", "#690d1a2b", "#b7d0dce8",
        "#cad7e2", "#dceaf5", "#f3f8fc", "#ffffff",
    ],
    "Main.qml": [
        "#273345", "#2f4f69", "#31475e", "#38ffffff", "#44565d5a", "#496b82",
        "#995e89a9", "#9fb3c8", "#aac9f2ff", "#b0d6e8f6", "#c8323c", "#c9d1da",
        "#e1faffff", "#e8eef5", "#eef2f8", "#f2f6fb", "#f7f5eb", "#fff6f6",
        "#ffffff",
    ],
    "NotificationCenter.qml": [
        "#2b3e52", "#546b80", "#5687b3", "#690d1a2b", "#69798b", "#8a4a32",
        "#b7d0dce8", "#cbdbe8", "#d6e4ee", "#e6eef5", "#f3f8fc", "#ffffff",
    ],
    "PreviewWindow.qml": [
        "#293c51", "#34465c", "#344b62", "#425368", "#4ca2ee", "#566b80",
        "#58b6e8", "#6597c4", "#66717a", "#6a87a2", "#75869a", "#76a2ca",
        "#79899b", "#79bd91", "#8292a3", "#8fb0cd", "#b3c9de", "#b7c6d2",
        "#b9c7d4", "#d1dce6", "#d2e0ec", "#d5e0e9", "#d7e0e8", "#dceaf7",
        "#dfe9f3", "#e5f1fb", "#e6bc6d", "#e6edf2", "#e7817a", "#e7edf3",
        "#e8f0f8", "#edf3f8", "#f8fdff", "#f9fbfd", "#f9fbff", "#fafcff",
        "#ffffff",
    ],
    "QuickControlsOverlay.qml": [
        "#10000000", "#1f000000", "#273345", "#2b3e52", "#2f6b47", "#31475e",
        "#3d6b8a", "#537da4", "#69798b", "#8a3b3b", "#8a5a00", "#b30b1626",
        "#b7d0dce8", "#d5e1ec", "#d7e7f7", "#eef2f8", "#f3f8fc", "#ffffff",
    ],
    "Wallpaper.qml": ["#92c7d9"],
}


def read(name: str) -> str:
    return (CLASSIC / name).read_text(encoding="utf-8")


def object_body(text: str, marker: str) -> str:
    """Return the first brace-balanced body following *marker*."""
    start = text.index(marker)
    brace = text.index("{", start)
    depth = 0
    for index in range(brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[brace + 1:index]
    raise AssertionError("unbalanced object after " + marker)


def function_body(name: str) -> str:
    return object_body(THEME, "function " + name + "(")


def palette_blocks() -> dict[str, str]:
    body = object_body(THEME, "readonly property var palettes")
    return {
        "light": object_body(body, "light:"),
        "dark": object_body(body, "dark:"),
    }


def palette_values() -> dict[str, dict[str, str]]:
    result = {}
    for mode, body in palette_blocks().items():
        result[mode] = dict(re.findall(r"(\w+):\s*\"(#[0-9a-fA-F]{6,8})\"",
                                       body))
    return result


def token_names() -> set[str]:
    return set(re.findall(r"readonly property color (\w+):", THEME))


def animation_blocks(text: str):
    for match in ANIMATION_RE.finditer(text):
        start = match.end() - 1
        depth = 0
        for index in range(start, len(text)):
            if text[index] == "{":
                depth += 1
            elif text[index] == "}":
                depth -= 1
                if depth == 0:
                    yield match.group(1), text[start + 1:index]
                    break


def animation_violations(text: str) -> list[str]:
    """A duration is valid only when it is 0 or routed through the policy."""
    violations = []
    containers = ("SequentialAnimation", "ParallelAnimation")
    for kind, body in animation_blocks(text):
        durations = re.findall(r"(?m)^\s*duration\s*:\s*([^\n]+)", body)
        if not durations:
            # A Behavior/sequence owns no duration itself; its child animation
            # is scanned as its own block.
            if (kind.startswith("Behavior on") or kind in containers) \
                    and list(animation_blocks(body)):
                continue
            violations.append(kind + " declares no duration")
            continue
        for expression in durations:
            value = expression.strip()
            if value == "0":
                continue
            if re.search(r"\.duration\s*\(", value):
                continue
            violations.append(kind + " has literal duration " + value)
    return violations


def transition_violations(text: str) -> list[str]:
    violations = []
    for body in re.finditer(r"\bTransition\s*\{", text):
        block = object_body(text, "Transition {")
        if not animation_blocks(block) and "reducedMotion" not in block:
            violations.append("Transition has no motion-policy gate")
    return violations


def hex_map(texts: dict[str, str]) -> dict[str, list[str]]:
    result = {}
    for name, text in texts.items():
        if name == "Theme.qml":
            continue
        found = sorted(set(HEX_RE.findall(text)))
        if found:
            result[name] = found
    return result


class ThemePaletteTests(unittest.TestCase):
    def test_light_and_dark_define_the_same_complete_token_set(self):
        palettes = palette_values()
        self.assertEqual(set(palettes["light"]), set(palettes["dark"]))
        self.assertEqual(set(palettes["light"]), token_names())
        self.assertGreaterEqual(len(token_names()), 20)
        for token in ("backgroundTop", "backgroundBottom", "foreground",
                      "muted", "accent", "chrome", "dockSurface",
                      "dockBorder", "tile", "tileHover", "indicator",
                      "panelSurface", "panelBorder", "rowSurface",
                      "rowBorder", "headingText", "messageText",
                      "controlSurface", "controlHover", "disabledText"):
            self.assertIn(token, token_names())

    def test_each_token_is_one_indirection_over_the_active_palette(self):
        for token in token_names():
            with self.subTest(token=token):
                self.assertRegex(
                    THEME,
                    r"readonly property color " + token
                    + r":\s*activePalette\." + token)
        direct = re.findall(r'readonly property color \w+:\s*"#', THEME)
        self.assertEqual(direct, [])

    def test_both_modes_are_selected_from_one_effective_mode(self):
        self.assertIn("readonly property var activePalette: palettes[effectiveTheme]",
                      THEME)
        self.assertIn("property string themePreference", THEME)
        self.assertIn("readonly property string effectiveTheme", THEME)
        self.assertIn("palettes[effectiveTheme]", THEME)
        self.assertIn("systemPalette.window.hslLightness < 0.5", THEME)
        self.assertIn("SystemPalette", THEME)

    def test_dark_palette_reuses_approved_classic_colours(self):
        outside = set()
        for path in CLASSIC.glob("*.qml"):
            if path.name == "Theme.qml":
                continue
            outside.update(HEX_RE.findall(path.read_text(encoding="utf-8")))
        approved = set(palette_values()["light"].values()) | outside
        # An opaque colour is still the approved colour when it is the RGB
        # suffix of an existing eight-digit approved value.
        suffixed = {value[-6:] for value in approved if len(value) == 9}
        for token, value in palette_values()["dark"].items():
            with self.subTest(token=token):
                self.assertTrue(
                    value in approved or value[1:] in suffixed,
                    "%s introduces a new colour %s" % (token, value))

    def test_geometry_constants_are_separate_and_unchanged(self):
        for declaration in ("readonly property int barHeight: 32",
                            "readonly property int dockSize: 96",
                            "readonly property int dockPadding: 14",
                            "readonly property int dockSpacing: 7",
                            "readonly property int tileSize: 52",
                            "readonly property int cornerRadius: 24"):
            self.assertIn(declaration, THEME)
        for mode in palette_blocks():
            for geometry in ("barHeight", "dockSize", "dockPadding",
                             "dockSpacing", "tileSize", "cornerRadius"):
                self.assertNotIn(geometry, palette_blocks()[mode])


class ThemePreferenceTests(unittest.TestCase):
    def test_persisted_value_is_read_at_startup(self):
        self.assertIn("Settings {", THEME)
        self.assertIn('category: "appearance"', THEME)
        self.assertIn('property string theme: "system"', THEME)
        self.assertIn("Component.onCompleted: reloadPreferences()", THEME)
        self.assertIn("storedTheme.theme", THEME)
        self.assertIn("hostPreference(\"theme\")", THEME)

    def test_apply_writes_the_durable_value_and_normalizes(self):
        body = function_body("applyThemePreference")
        self.assertIn("normalizeTheme(value)", body)
        self.assertIn("themePreference = normalized", body)
        self.assertIn("storedTheme.theme = normalized", body)
        self.assertIn(
            'return value === "light" || value === "dark" ? value : "system"',
            function_body("normalizeTheme"))

    def test_a_change_notifies_and_applies_without_restart(self):
        self.assertEqual(THEME.count("function onPreferenceChanged(key, value)"),
                         2)
        self.assertIn("themeRoot.consumePreference(key, value)", THEME)
        self.assertIn("themePreference = normalizeTheme(value)",
                      function_body("consumePreference"))
        self.assertNotIn("Timer {", THEME)
        self.assertNotIn("Qt.quit", THEME)


class ReducedMotionTests(unittest.TestCase):
    def test_duration_is_zero_when_reduced(self):
        body = function_body("duration")
        self.assertIn("if (!isFinite(ms) || ms <= 0)", body)
        self.assertIn("return 0", body)
        self.assertIn("return reducedMotion ? 0 : Math.round(ms)", body)

    def test_unset_follows_native_hint_otherwise_full(self):
        body = function_body("resolveReducedMotion")
        self.assertRegex(body, r'if \(u === "reduce"\)\s*\{?\s*return true')
        self.assertRegex(body, r'if \(u === "full"\)\s*\{?\s*return false')
        self.assertIn('return n === "reduce"', body)
        self.assertIn("canopyReducedMotion.userPreference", THEME)
        self.assertIn("canopyReducedMotion.nativePreference", THEME)

    def test_every_animation_and_transition_routes_through_the_policy(self):
        for path in sorted(CLASSIC.glob("*.qml")):
            with self.subTest(file=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertEqual(animation_violations(text), [])
                self.assertEqual(transition_violations(text), [])

    def test_animation_gate_negative_controls(self):
        literal = "NumberAnimation { duration: 180 }"
        policy = "NumberAnimation { duration: canopyTheme.duration(180) }"
        zero = "NumberAnimation { duration: 0 }"
        behavior = ("Behavior on opacity { NumberAnimation { duration: "
                    "settingsPanel.focusTheme.duration(120) } }")
        transition = "Transition {\n    NumberAnimation { duration: 240 }\n}"
        self.assertTrue(animation_violations(literal))
        self.assertEqual(animation_violations(policy), [])
        self.assertEqual(animation_violations(zero), [])
        self.assertEqual(animation_violations(behavior), [])
        self.assertTrue(animation_violations(transition))


class SettingsPanelTests(unittest.TestCase):
    def test_theme_domain_is_system_light_dark(self):
        self.assertRegex(SETTINGS, r'if \(key === "theme"\)\s*'
                                   r'return \["system", "light", "dark"\]')
        for label in ('case "system": return "System"',
                      'case "light": return "Light"',
                      'case "dark": return "Dark"'):
            self.assertIn(label, SETTINGS)

    def test_theme_pick_applies_immediately(self):
        self.assertIn("function localThemeView()", SETTINGS)
        self.assertIn("value: focusTheme.themePreference", SETTINGS)
        self.assertIn("focusTheme.applyThemePreference(value)", SETTINGS)
        self.assertIn("notifyThemeChanged(value)", SETTINGS)
        self.assertIn('targets[i].preferenceChanged("theme", value)', SETTINGS)

    def test_panel_has_no_hardcoded_colour(self):
        self.assertIsNone(HEX_RE.search(SETTINGS))
        referenced = set(re.findall(r"focusTheme\.(\w+)", SETTINGS))
        methods = {"themePreference", "applyThemePreference", "reloadPreferences"}
        self.assertLessEqual(referenced - methods, token_names())

    def test_reduced_motion_domain_still_uses_the_host_store(self):
        self.assertRegex(SETTINGS, r'if \(key === "reduced_motion"\)\s*'
                                   r'return \["unset", "full", "reduce"\]')
        self.assertIn("preferencesController().setPreference(key, value)",
                      SETTINGS)


class HardcodedColourGateTests(unittest.TestCase):
    def current_texts(self) -> dict[str, str]:
        return {path.name: path.read_text(encoding="utf-8")
                for path in CLASSIC.glob("*.qml")}

    def test_no_new_hardcoded_hex_outside_theme(self):
        self.assertEqual(hex_map(self.current_texts()), FROZEN_COMPONENT_HEX)

    def test_negative_control_new_literal_fails(self):
        texts = self.current_texts()
        texts["SettingsPanel.qml"] = texts["SettingsPanel.qml"] + \
            '\n// probe color: "#123456"\n'
        self.assertNotEqual(hex_map(texts), FROZEN_COMPONENT_HEX)

    def test_no_component_duplicates_a_theme_token_outside_the_baseline(self):
        tokens = set(palette_values()["light"].values()) | \
            set(palette_values()["dark"].values())
        for name, text in self.current_texts().items():
            if name == "Theme.qml":
                continue
            found = sorted(set(HEX_RE.findall(text)) & tokens)
            with self.subTest(file=name):
                self.assertLessEqual(set(found),
                                     set(FROZEN_COMPONENT_HEX.get(name, [])))


if __name__ == "__main__":
    unittest.main()
