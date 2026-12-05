"""The Settings tile opens the panel, and the panel carries the host's page.

The chain had four finished ends and no wire between the last two::

    settings_targets.resolve_settings_target("audio")   #1029  decides the page
        -> {"argv": ["systemsettings", "kcm_pulseaudio"], ...}
    SystemAppLauncher / SettingsTargetLaunch            #1051  carries that argv
    SettingsPanel.qml openSystemSettings()              #1063  routes to it
        when its ``settingsTarget`` property is supplied
    Main.qml                                            THIS   supplies it and
        opens the panel from the Settings dock tile

Nothing supplied ``settingsTarget``, so the panel could only ever mean the
control centre home, and the Settings tile had no handler in Main.qml at all
(the host bridge opens the panel only on the ``--enable-system-apps`` path).
This file proves the link:

* Main.qml declares the host-injected ``settingsTarget`` binding, guarded the
  same way ``canopyNotificationSource`` is: an absent host value is "no
  target", never a guess;
* the binding is handed to the panel before ``openPanel()`` is called, and the
  panel is reached through ``Window.window.contentItem`` -- the root every
  overlay already uses -- not through ``root.contentItem``, which does not
  contain it;
* the Settings tile is attached from *outside* the frozen dock block, so the
  dock's FNV1a64 fingerprint does not move, and the handler never calls the
  systemsettings application launcher;
* a click on the Audio row's resolved target reaches the panel's own resolver
  (``settingsTargetState``/``settingsPageLabel``/``openSystemSettings``) and
  ends in ``launchProgram("systemsettings", ["kcm_pulseaudio"])``;
* an unknown or unreadable target is refused visibly and is *never* retried on
  the control-centre home slot (#1063's rule);
* a build with no ``canopySettingsTargetLauncher`` refuses and starts nothing.

How the behaviour is tested
---------------------------
The real QML functions are extracted from ``Main.qml`` and ``SettingsPanel.qml``
by name and executed in Node with stub host entries that record every call.
Nothing is re-implemented in Python: the assertions are about what the shipped
handlers do. If ``node`` is absent the behavioural classes skip and say so; the
source contracts still run.

SYNTHETIC: no Qt runtime, no ``systemsettings`` process, no desktop session and
no guest. A green run means the request is routed and the tile opens the panel,
not that a window was photographed.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_QML = CLASSIC / "Main.qml"
PANEL = CLASSIC / "SettingsPanel.qml"
MAIN_CPP = CLASSIC / "main.cpp"
FROZEN_TEST = ROOT / "tests" / "test_classic_dock_frozen.py"
NODE = shutil.which("node")

#: The dock block's reviewed fingerprint, owned by test_classic_dock_frozen.py.
DOCK_FNV64 = 0x4AC162B6D0FD5D40

#: The panel functions that decide where an action goes, in dependency order.
PANEL_FUNCTIONS = (
    "settingsEntryAvailable",
    "settingsTargetState",
    "settingsPageLabel",
    "openSystemSettings",
)

#: The Main.qml functions that carry the target and open the panel.
MAIN_FUNCTIONS = ("findSettingsPanel", "openSettingsPanel", "attachSettingsTile")

#: The resolver's decision for the row whose page the user asked for.
AUDIO_TARGET = {
    "status": "module",
    "argv": ["systemsettings", "kcm_pulseaudio"],
    "module": "kcm_pulseaudio",
    "title": "Sound",
    "reason": "module-targeted",
}


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def function_block(source: str, name: str) -> str:
    """The shipped ``function name(...) { ... }`` block, braces balanced."""
    lines = normalized(source).split("\n")
    starts = [i for i, line in enumerate(lines)
              if line.strip().startswith("function " + name + "(")]
    if len(starts) != 1:
        raise AssertionError("%s found %d times" % (name, len(starts)))
    depth = 0
    for index in range(starts[0], len(lines)):
        depth += lines[index].count("{") - lines[index].count("}")
        if depth == 0 and index > starts[0]:
            return "\n".join(lines[starts[0]:index + 1])
    raise AssertionError("unbalanced function " + name)


def binding_expression(source: str) -> str:
    """The right-hand side of ``property var settingsTarget:`` as written."""
    lines = normalized(source).split("\n")
    starts = [i for i, line in enumerate(lines)
              if re.search(r"^\s*(?:readonly\s+)?property\s+var\s+settingsTarget\s*:",
                           line)]
    if len(starts) != 1:
        raise AssertionError("settingsTarget binding found %d times" % len(starts))
    head = lines[starts[0]].split(":", 1)[1]
    parts = [head]
    index = starts[0]
    while True:
        tail = parts[-1].strip()
        depth = sum(part.count("(") - part.count(")") for part in parts)
        nxt = lines[index + 1].strip() if index + 1 < len(lines) else ""
        continues = (depth != 0
                     or tail.endswith(("&&", "||", "?", ":", "+"))
                     or nxt.startswith(("&&", "||", "?", ":")))
        if not continues:
            break
        index += 1
        parts.append(lines[index])
    return " ".join(part.strip() for part in parts).strip()


def frozen_dock_slice(source: str) -> str:
    """Exactly the bytes test_classic_dock_frozen.py fingerprints."""
    start = source.index("    Rectangle {\n        id: dock")
    assert source.endswith("\n}\n")
    return source[start:-1]


def fnv1a64(content: bytes) -> int:
    digest = 0xCBF29CE484222325
    for byte in content:
        digest = ((digest ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return digest


def panel_functions() -> str:
    return "\n\n".join(function_block(PANEL.read_text(encoding="utf-8"), name)
                       for name in PANEL_FUNCTIONS)


def main_functions() -> str:
    return "\n\n".join(function_block(MAIN_QML.read_text(encoding="utf-8"), name)
                       for name in MAIN_FUNCTIONS)


_NODE_CACHE: dict = {}


def run_node(script: str, key: str):
    """Execute one scenario script in Node once, cached per key."""
    if NODE is None:
        raise unittest.SkipTest("node is not installed")
    if key in _NODE_CACHE:
        return _NODE_CACHE[key]
    scratch = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    handle = tempfile.NamedTemporaryFile(
        mode="w", suffix=".js", prefix="canopy_settings_bind_",
        dir=str(scratch), delete=False, encoding="utf-8")
    try:
        handle.write('"use strict";\nvar out;\n' + script
                     + "\nprocess.stdout.write(JSON.stringify(out));\n")
        handle.close()
        completed = subprocess.run([NODE, handle.name], capture_output=True,
                                   text=True, timeout=120, cwd=str(ROOT))
    finally:
        Path(handle.name).unlink(missing_ok=True)
    if completed.returncode != 0:
        raise AssertionError("node harness failed: %s" % completed.stderr)
    _NODE_CACHE[key] = json.loads(completed.stdout)
    return _NODE_CACHE[key]


def binding_value(host_json):
    """Evaluate Main.qml's ``settingsTarget`` binding with a host value.

    ``host_json`` is the JSON text of the value the host published, or the
    literal ``undefined`` for a host that publishes nothing at all.
    """
    expression = binding_expression(MAIN_QML.read_text(encoding="utf-8"))
    return run_node(
        "var canopySettingsTarget = %s;\nout = (%s);\n" % (host_json, expression),
        key="binding:" + host_json,
    )


def target_round_trip(host_json, entry_present=True, page_ok=True, home_ok=True):
    """Host value -> Main.qml binding -> panel resolver -> one executor call."""
    expression = binding_expression(MAIN_QML.read_text(encoding="utf-8"))
    entry = ""
    if entry_present:
        entry = """
    var canopySettingsTargetLauncher = {
        launchProgram: function (program, args) {
            calls.push({slot: "launchProgram", program: program,
                        arguments: args});
            return %s;
        },
        launchControlCentre: function () {
            calls.push({slot: "launchControlCentre"});
            return %s;
        }
    };
""" % ("true" if page_ok else "false", "true" if home_ok else "false")
    script = """
var canopySettingsTarget = %s;
var rootSettings = (%s);            // Main.qml's host-injected binding
var settingsTarget = rootSettings;  // what openSettingsPanel() hands over
var settingsProgram = "systemsettings";
var settingsModuleMaxChars = 60;
var selectionMessage = "";
var calls = [];
var failures = [];
function settingsLaunchFailed(key) { failures.push(key); }
var canopySystemLaunchEnabled = true;
var canopySystemLauncher = {
    canLaunch: function () { return true; },
    launch: function (name) {
        calls.push({slot: "legacy-dock-label", name: name});
        return true;
    }
};
%s

%s

openSystemSettings();
out = {calls: calls, failures: failures, message: selectionMessage,
       state: settingsTargetState(), page: settingsPageLabel(),
       target: settingsTarget};
""" % (host_json, expression, entry, panel_functions())
    return run_node(script, key="trip:%s:%s:%s:%s" % (host_json, entry_present,
                                                     page_ok, home_ok))


def tile_click(tree_js, target_json="null"):
    """Run Main.qml's ``openSettingsPanel()`` against a fake overlay tree."""
    script = """
var log = [];
var warnings = [];
function makePanel(hasOpen) {
    var panel = {
        objectName: "canopySettingsPanel",
        settingsTarget: "untouched",
        openPanel: function () { log.push({call: "openPanel",
                                           target: panel.settingsTarget}); }
    };
    if (!hasOpen)
        delete panel.openPanel;
    return panel;
}
var contentItem = %s;
var Window = {window: {contentItem: contentItem}};
var console = {warn: function (message) { warnings.push(message); }};
var settingsTarget = %s;
var root = {settingsTarget: settingsTarget};
%s
out = {result: openSettingsPanel(), log: log, warnings: warnings};
""" % (tree_js, target_json, main_functions())
    return run_node(script, key="tile:%s:%s" % (tree_js, target_json))


def attach_tiles(children_js):
    """Run Main.qml's ``attachSettingsTile()`` against a fake dockRow."""
    script = """
var warnings = [];
var connections = [];
function makeTile(name) {
    return {
        objectName: "canopyDockTile",
        iconName: name,
        activated: {connect: function (fn) {
            connections.push({tile: name, fn: fn});
        }}
    };
}
var dockRow = {children: %s};
var console = {warn: function (message) { warnings.push(message); }};
var root = {openSettingsPanel: function () { return true; }};
%s
out = {result: attachSettingsTile(), connections: connections,
       warnings: warnings};
""" % (children_js, main_functions())
    return run_node(script, key="attach:%s" % children_js)


class SettingsTargetBindingTests(unittest.TestCase):
    """The binding exists, is host-guarded, and reaches the panel untouched."""

    @classmethod
    def setUpClass(cls):
        cls.source = normalized(MAIN_QML.read_text(encoding="utf-8"))

    def test_binding_property_declared_exactly_once(self):
        self.assertEqual(
            len(re.findall(r"property\s+var\s+settingsTarget\s*:", self.source)), 1)

    def test_binding_reads_the_host_published_name(self):
        expression = binding_expression(self.source)
        self.assertIn("canopySettingsTarget", expression)

    def test_binding_is_typeof_guarded_so_absence_is_not_an_error(self):
        expression = binding_expression(self.source)
        self.assertIn('typeof canopySettingsTarget !== "undefined"', expression)

    def test_binding_is_declared_before_the_frozen_dock_block(self):
        # Everything before the dock block is outside the fingerprinted slice.
        self.assertLess(self.source.index("property var settingsTarget"),
                        self.source.index("    Rectangle {\n        id: dock"))

    def test_binding_is_declared_before_the_host_creates_the_panel(self):
        cpp = normalized(MAIN_CPP.read_text(encoding="utf-8"))
        load = cpp.index('engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")))')
        panel = cpp.index('QUrl(QStringLiteral("qrc:/Canopy/Classic/SettingsPanel.qml"))')
        created = cpp.index("createWithInitialProperties", panel)
        self.assertLess(load, created,
                        "the QML root, and so its binding, must exist before the "
                        "panel instance is created")

    def test_absent_host_value_is_null(self):
        self.assertIsNone(binding_value("undefined"))

    def test_null_host_value_is_null(self):
        self.assertIsNone(binding_value("null"))

    def test_supplied_target_passes_through_unchanged(self):
        value = binding_value(json.dumps(AUDIO_TARGET))
        self.assertEqual(value, AUDIO_TARGET)

    def test_supplied_argv_order_is_preserved(self):
        value = binding_value(json.dumps(AUDIO_TARGET))
        self.assertEqual(value["argv"], ["systemsettings", "kcm_pulseaudio"])

    def test_a_hostile_value_is_passed_through_for_the_panel_to_judge(self):
        # Main.qml must not sanitise or repair: refusal belongs to the resolver.
        hostile = {"argv": ["rm", "-rf"], "title": "Sound"}
        self.assertEqual(binding_value(json.dumps(hostile)), hostile)


class SettingsTileTests(unittest.TestCase):
    """The tile opens the panel through the panel's own entry point."""

    @classmethod
    def setUpClass(cls):
        cls.source = normalized(MAIN_QML.read_text(encoding="utf-8"))
        cls.handler = function_block(cls.source, "openSettingsPanel")

    def test_handler_is_declared_outside_the_frozen_dock_block(self):
        self.assertLess(self.source.index("function openSettingsPanel("),
                        self.source.index("    Rectangle {\n        id: dock"))

    def test_handler_never_calls_the_application_launcher(self):
        self.assertNotIn("canopySystemLauncher", self.handler)
        self.assertNotIn('.launch(', self.handler)

    def test_handler_opens_the_panel_by_its_entry_point(self):
        self.assertIn("panel.openPanel()", self.handler)

    def test_handler_finds_the_panel_through_the_overlay_root(self):
        self.assertIn("Window.window.contentItem", self.handler)
        self.assertNotIn("root.contentItem", self.handler)

    def test_click_sets_the_target_before_opening(self):
        panel = tile_click(
            '{objectName: "windowContent", children: [{objectName: "wrap", '
            'children: [makePanel(true)]}]}',
            json.dumps(AUDIO_TARGET))
        self.assertTrue(panel["result"])
        self.assertEqual(panel["log"], [
            {"call": "openPanel", "target": AUDIO_TARGET},
        ])

    def test_click_without_a_panel_refuses_and_warns(self):
        panel = tile_click('{objectName: "windowContent", children: []}')
        self.assertFalse(panel["result"])
        self.assertEqual(panel["log"], [])
        self.assertIn("CANOPY_SETTINGS_PANEL_UNAVAILABLE", panel["warnings"][0])

    def test_click_with_a_panel_missing_its_entry_point_refuses(self):
        panel = tile_click(
            '{objectName: "windowContent", children: [makePanel(false)]}')
        self.assertFalse(panel["result"])
        self.assertEqual(panel["log"], [])

    def test_the_settings_tile_is_the_one_connected(self):
        attached = attach_tiles(
            '[makeTile("Files"), makeTile("Settings"), makeTile("Photos")]')
        self.assertTrue(attached["result"])
        self.assertEqual([entry["tile"] for entry in attached["connections"]],
                         ["Settings"])

    def test_the_tile_is_connected_exactly_once(self):
        attached = attach_tiles('[makeTile("Settings")]')
        self.assertEqual(len(attached["connections"]), 1)

    def test_a_dock_without_a_settings_tile_says_so(self):
        attached = attach_tiles('[makeTile("Files"), makeTile("Photos")]')
        self.assertFalse(attached["result"])
        self.assertEqual(attached["connections"], [])
        self.assertIn("CANOPY_SETTINGS_TILE_MISSING", attached["warnings"][0])

    def test_attach_is_called_from_the_existing_completed_handler(self):
        # One Component.onCompleted per object.  The root window's handler is
        # the one that attaches the dock; the trunk's badge layer carries its
        # own handler on its own Item, so count the root-level handler only.
        root_handlers = list(re.finditer(r"^    Component\.onCompleted:", self.source,
                                        re.MULTILINE))
        self.assertEqual(len(root_handlers), 1)
        handler = self.source[root_handlers[0].start():]
        handler = handler[:handler.index("\n    }")]
        self.assertIn("root.attachSettingsTile()", handler)
        self.assertEqual(self.source.count("root.attachSettingsTile()"), 1)
        completed = function_block(self.source, "attachSettingsTile")
        self.assertIn("dockRow.children", completed)
        self.assertIn('"canopyDockTile"', completed)
        self.assertIn('"Settings"', completed)


class RowToPageTests(unittest.TestCase):
    """A resolver page target survives binding -> handler -> panel resolver."""

    def test_audio_row_opens_the_audio_page(self):
        result = target_round_trip(json.dumps(AUDIO_TARGET))
        self.assertEqual(result["calls"], [{
            "slot": "launchProgram",
            "program": "systemsettings",
            "arguments": ["kcm_pulseaudio"],
        }])
        self.assertEqual(result["failures"], [])
        self.assertIn("Sound", result["message"])

    def test_the_page_is_named_by_the_panel_resolver(self):
        result = target_round_trip(json.dumps(AUDIO_TARGET))
        self.assertEqual(result["state"], "page")
        self.assertEqual(result["page"], "Sound")

    def test_no_target_opens_the_control_centre(self):
        result = target_round_trip("undefined")
        self.assertEqual(result["state"], "absent")
        self.assertEqual(result["calls"], [{"slot": "launchControlCentre"}])

    def test_unknown_module_is_refused_by_the_resolver(self):
        target = dict(AUDIO_TARGET, argv=["systemsettings", "kcm_Not_A_Module"],
                      module="kcm_Not_A_Module")
        result = target_round_trip(json.dumps(target))
        self.assertEqual(result["state"], "invalid")
        self.assertEqual(result["calls"], [])
        self.assertEqual(result["failures"], ["settings_target_invalid"])

    def test_unreadable_target_is_refused_without_a_launch(self):
        for hostile in (
            {"argv": "systemsettings kcm_pulseaudio"},   # not a list
            {"argv": ["open", "kcm_pulseaudio"]},        # wrong program
            {"argv": ["systemsettings", "kcm_a", "x"]},  # too many slots
            {"argv": []},                                # no program at all
            {},                                          # no argv
        ):
            with self.subTest(target=hostile):
                result = target_round_trip(json.dumps(hostile))
                self.assertEqual(result["state"], "invalid")
                self.assertEqual(result["calls"], [])

    def test_a_refused_page_never_degrades_to_the_home_slot(self):
        target = dict(AUDIO_TARGET, argv=["systemsettings", "kcm_Not_A_Module"])
        result = target_round_trip(json.dumps(target))
        self.assertNotIn("launchControlCentre",
                         [call["slot"] for call in result["calls"]])

    def test_a_refused_executor_keeps_the_page_failure_distinct(self):
        result = target_round_trip(json.dumps(AUDIO_TARGET), page_ok=False)
        self.assertEqual([call["slot"] for call in result["calls"]],
                         ["launchProgram"])
        self.assertEqual(result["failures"], ["settings_target_page"])

    def test_absent_entry_refuses_visibly_and_starts_nothing(self):
        result = target_round_trip(json.dumps(AUDIO_TARGET), entry_present=False)
        self.assertEqual(result["calls"], [])
        self.assertEqual(result["failures"], ["settings_target_entry_missing"])
        self.assertIn("no settings-page launch entry", result["message"])

    def test_absent_entry_does_not_fall_back_to_the_dock_label(self):
        result = target_round_trip(json.dumps(AUDIO_TARGET), entry_present=False)
        self.assertNotIn("legacy-dock-label",
                         [call["slot"] for call in result["calls"]])


class DockFingerprintTests(unittest.TestCase):
    """The dock is frozen; the new routing lives outside it."""

    def test_dock_fingerprint_is_unchanged(self):
        source = MAIN_QML.read_text(encoding="utf-8")
        self.assertEqual(fnv1a64(frozen_dock_slice(source).encode("ascii")),
                         DOCK_FNV64,
                         "the frozen dock block changed")

    def test_fingerprint_matches_the_frozen_gate_constant(self):
        gate = FROZEN_TEST.read_text(encoding="utf-8")
        match = re.search(r"APPROVED_DOCK_FNV64\s*=\s*(0x[0-9a-fA-F]+)", gate)
        self.assertIsNotNone(match)
        self.assertEqual(int(match.group(1), 16), DOCK_FNV64)

    def test_fingerprint_is_the_same_value_as_the_stored_snapshot(self):
        # The new routing must not appear inside the fingerprinted bytes.
        snapshot = frozen_dock_slice(MAIN_QML.read_text(encoding="utf-8"))
        for forbidden in ("settingsTarget", "openPanel", "attachSettingsTile",
                          "canopySettingsTarget"):
            self.assertNotIn(forbidden, snapshot)


class NegativeControlTests(unittest.TestCase):
    """Remove the wire and the gate must fail, not pass vacuously."""

    def test_removing_the_binding_is_detected(self):
        source = normalized(MAIN_QML.read_text(encoding="utf-8"))
        start = source.index("    readonly property var settingsTarget:")
        end = source.index("\n\n", start)
        mutated = source[:start] + source[end:]
        with self.assertRaises(AssertionError):
            binding_expression(mutated)

    def test_removing_the_binding_changes_the_audio_route(self):
        # With no binding the panel sees no target: it opens the control centre
        # instead of the Audio page. That is the defect this file guards.
        result = target_round_trip("undefined")
        self.assertEqual(result["calls"], [{"slot": "launchControlCentre"}])
        self.assertNotEqual(result["state"], "page")

    def test_removing_the_tile_handler_is_detected(self):
        source = normalized(MAIN_QML.read_text(encoding="utf-8"))
        start = source.index("    function openSettingsPanel(")
        end = source.index("\n    }\n", start) + len("\n    }\n")
        mutated = source[:start] + source[end:]
        with self.assertRaises(AssertionError):
            function_block(mutated, "openSettingsPanel")

    def test_removing_the_tile_attachment_is_detected(self):
        # Behavioural control: execute the shipped attachSettingsTile() with its
        # one connect() call deleted. It must then connect nothing, so the
        # positive test above cannot pass vacuously.
        source = normalized(MAIN_QML.read_text(encoding="utf-8"))
        handler = function_block(source, "attachSettingsTile")
        mutated = handler.replace(
            "tile.activated.connect(root.openSettingsPanel)", "/* removed */")
        self.assertNotIn("connect(", mutated)
        script = """
var warnings = [];
var connections = [];
var tile = {objectName: "canopyDockTile", iconName: "Settings",
            activated: {connect: function (fn) { connections.push(fn); }}};
var dockRow = {children: [tile]};
var console = {warn: function (message) { warnings.push(message); }};
var root = {openSettingsPanel: function () { return true; }};
%s
out = {result: attachSettingsTile(), connections: connections,
       warnings: warnings};
""" % mutated
        mutated_result = run_node(script, key="negative:attach")
        self.assertTrue(mutated_result["result"])       # the tile was found
        self.assertEqual(mutated_result["connections"], [])  # nothing attached


if __name__ == "__main__":
    unittest.main()
