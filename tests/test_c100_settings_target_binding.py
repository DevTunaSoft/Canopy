"""The Settings tile has one path to one resolved page.

The chain was assembled in three parts: #1063 routed the panel's one action
through the argv entry, #1098 gave the panel a page target and opened it from
Main.qml, and #1110 published the resolved target before QML loaded. The host
also connected the tile to ``SettingsDockLaunchBridge`` (the adapter that logs
the activation), so the tile ended up with two handlers: a QML handler that
assigned the page and opened the panel, and the host bridge that opened the
panel again and logged the line. The page worked only because the QML handler
happened to connect first.

This module pins the collapsed contract -- one published value, one construction
site:

    main.cpp publishes canopySettingsTarget before engine.load()
      -> the panel document is created with that map as settingsTarget
      -> every opener opens that same panel
         (dock tile, Ctrl+Alt+S, a QML caller of openPanel())
      -> the panel's one action routes the page the host published

Main.qml declares no Settings tile handler and connects nothing. The target is
an initial property of the panel document, so no opener assigns it and the
order in which entry points run cannot change the page. The construction
assignment and the absence of an open-time write are asserted from the shipped
source; the panel's routing decision is executed in Node against its real
functions.

SYNTHETIC: no Qt runtime, no ``systemsettings`` process, no desktop session and
no guest. A green run means one construction site is wired and the page is
routed; the compiled per-entry-point proof lives in
``tests/test_classic_settings_target_entrypoints.py``.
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

try:
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # discovery with tests/ itself on the path
    from test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_QML = CLASSIC / "Main.qml"
PANEL = CLASSIC / "SettingsPanel.qml"
MAIN_CPP = CLASSIC / "main.cpp"
DOCK_TILE = CLASSIC / "DockTile.qml"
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

#: The resolver's decision for the row whose page the user asked for.
AUDIO_TARGET = {
    "status": "module",
    "argv": ["systemsettings", "kcm_pulseaudio"],
    "module": "kcm_pulseaudio",
    "title": "Sound",
    "reason": "module-targeted",
}

HOME_TARGET = {
    "status": "control-centre",
    "argv": ["systemsettings"],
    "module": None,
    "title": None,
    "reason": "no-row-requested",
}

CONNECT_SETTINGS = re.compile(
    r"QObject::connect\(tile, SIGNAL\(activated\(QString\)\),\s*\n"
    r"\s*settingsBridge, SLOT\(activate\(QString\)\)\)")

CONSTRUCTION_ASSIGNMENT = (
    'initial.insert(QStringLiteral("settingsTarget"), resolvedSettingsTarget);')

BRIDGE_HEADER = "class SettingsDockLaunchBridge final : public QObject"


def construction_assignment(source: str) -> int:
    """Index of the one construction-time target assignment, or raise."""

    if source.count(CONSTRUCTION_ASSIGNMENT) != 1:
        raise AssertionError(
            "construction target assignment found %d times"
            % source.count(CONSTRUCTION_ASSIGNMENT))
    return source.index(CONSTRUCTION_ASSIGNMENT)


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def class_body(source: str, header: str) -> str:
    """The shipped ``class ... { ... };`` body, from header to its closing."""

    start = source.index(header)
    end = source.index("\n};", start)
    return source[start:end]


def function_block(source: str, name: str) -> str:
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


def git_blob_sha1(content: bytes) -> str:
    header = b"blob " + str(len(content)).encode("ascii") + b"\0"
    return hashlib.sha1(header + content).hexdigest()


def panel_functions() -> str:
    return "\n\n".join(function_block(PANEL.read_text(encoding="utf-8"), name)
                       for name in PANEL_FUNCTIONS)


_NODE_CACHE: dict = {}


def run_node(script: str, key: str):
    """Execute one scenario script in Node once, cached per key."""
    if NODE is None:
        raise unittest.SkipTest("node is not installed")
    if key in _NODE_CACHE:
        return _NODE_CACHE[key]
    scratch = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    handle = tempfile.NamedTemporaryFile(
        mode="w", suffix=".js", prefix="canopy_settings_one_path_",
        dir=str(scratch), delete=False, encoding="utf-8")
    try:
        handle.write('"use strict";\nvar out;\n' + script
                     + "\nprocess.stdout.write(JSON.stringify(out));\n")
        handle.close()
        completed = run_bounded([NODE, handle.name], timeout=120,
                                 cwd=str(ROOT), label="settings one path")
    finally:
        Path(handle.name).unlink(missing_ok=True)
    if completed.returncode != 0:
        raise AssertionError("node harness failed: %s" % completed.stderr)
    _NODE_CACHE[key] = json.loads(completed.stdout)
    return _NODE_CACHE[key]


def route_target(target_json: str, entry_present: bool = True,
                 page_ok: bool = True, home_ok: bool = True):
    """Set the panel's settingsTarget exactly as the bridge does, then route."""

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
var settingsTarget = %s;   // what SettingsDockLaunchBridge::activate assigns
var settingsProgram = "systemsettings";
var settingsModuleMaxChars = 60;
var selectionMessage = "";
var calls = [];
var failures = [];
// Tripwire: ADR-0007 deleted the unemitted signal; a recorded entry fails.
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
       state: settingsTargetState(), page: settingsPageLabel()};
""" % (target_json, entry, panel_functions())
    return run_node(script, key="route:%s:%s:%s:%s"
                    % (target_json, entry_present, page_ok, home_ok))


class OneDockPathTests(unittest.TestCase):
    """One handler, one published target, one activation line."""

    @classmethod
    def setUpClass(cls):
        cls.cpp = normalized(MAIN_CPP.read_text(encoding="utf-8"))
        cls.qml = normalized(MAIN_QML.read_text(encoding="utf-8"))
        cls.bridge = class_body(cls.cpp, BRIDGE_HEADER)

    def test_main_qml_declares_no_settings_tile_handler(self):
        for name in ("findSettingsPanel", "openSettingsPanel",
                     "attachSettingsTile"):
            with self.subTest(name=name):
                self.assertNotIn("function " + name + "(", self.qml)
        self.assertNotIn("activated.connect", self.qml)
        self.assertNotIn("settingsTarget", self.qml)

    def test_the_tile_has_exactly_one_activation_connection(self):
        self.assertEqual(len(CONNECT_SETTINGS.findall(self.cpp)), 1)
        self.assertEqual(
            self.cpp.count(
                "auto *settingsBridge = new SettingsDockLaunchBridge("), 1)
        self.assertIn("CANOPY_SETTINGS_DOCK_PANEL_CONNECTED", self.cpp)

    def test_the_one_connection_is_the_host_bridge(self):
        match = CONNECT_SETTINGS.search(self.cpp)
        self.assertIsNotNone(match)
        # The bridge is constructed with the panel's lazy provider and no
        # target: the panel document already carries the published map, so the
        # bridge has nothing to write. A target argument here would be the
        # second assignment this change exists to remove.
        construction = self.cpp[:match.start()]
        self.assertIn("SettingsDockLaunchBridge(\n"
                      "                        settingsPanelProvider, "
                      "settingsFallback,", construction)

    def test_the_panel_is_constructed_with_the_published_target(self):
        initial = self.cpp.index("QVariantMap initial;")
        assigned = construction_assignment(self.cpp)
        factory = self.cpp.index(
            'settingsPanel.setFactory("SETTINGS_PANEL_FAIL:"', initial)
        self.assertLess(initial, assigned)
        self.assertLess(assigned, factory,
                        "the target must be an initial property of the panel")

    def test_no_opener_assigns_the_target_after_construction(self):
        # The defect: the dock bridge wrote settingsTarget and the keyboard
        # path did not, so the page depended on which entry point ran first.
        # The target is now a construction input, and no opener may write it.
        self.assertNotIn('setProperty("settingsTarget"', self.cpp)
        self.assertNotIn("m_target", class_body(self.cpp, BRIDGE_HEADER))

    def test_the_assigned_target_is_the_published_map(self):
        # One producer, one name: the map the panel is constructed with is the
        # map the host registered as canopySettingsTarget before engine.load().
        self.assertEqual(
            self.cpp.count('QStringLiteral("canopySettingsTarget")'), 1)
        registration = self.cpp.index('QStringLiteral("canopySettingsTarget")')
        load = self.cpp.index(
            'engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")))')
        self.assertLess(registration, load)
        self.assertIn("const QVariantMap resolvedSettingsTarget", self.cpp)
        self.assertIn("canopy_settings_target::publishedTarget()", self.cpp)

    def test_bridge_logs_the_accepted_activation_line(self):
        self.assertIn('logDockActivated(name, QStringLiteral("panel"))',
                      self.bridge)
        self.assertIn('QStringLiteral("CANOPY_DOCK_ACTIVATED \\"%1\\" %2")',
                      self.cpp)
        # One open in the bridge: no second opener on the Settings path.
        self.assertEqual(self.bridge.count('"openPanel"'), 1)

    def test_the_bridge_keeps_the_application_fallback_for_a_missing_panel(self):
        self.assertIn("SettingsAppLaunchFallback", self.bridge)
        self.assertIn('QStringLiteral("refused:no_target")', self.bridge)

    def test_the_dock_bytes_are_untouched(self):
        # DockTile.qml is pinned by the frozen gate as a committed git blob;
        # the dock block inside Main.qml is pinned by FNV1a64. Both must hold.
        gate = FROZEN_TEST.read_text(encoding="utf-8")
        match = re.search(r"DOCK_TILE_GIT_BLOB_SHA1\s*=\s*\"([0-9a-f]{40})\"",
                          gate)
        self.assertIsNotNone(match)
        self.assertEqual(git_blob_sha1(DOCK_TILE.read_bytes()), match.group(1))
        self.assertEqual(
            fnv1a64(frozen_dock_slice(self.qml).encode("ascii")), DOCK_FNV64,
            "the frozen dock block changed")
        match = re.search(r"APPROVED_DOCK_FNV64\s*=\s*(0x[0-9a-fA-F]+)", gate)
        self.assertIsNotNone(match)
        self.assertEqual(int(match.group(1), 16), DOCK_FNV64)


class PanelRoutingTests(unittest.TestCase):
    """The panel's one action goes to the resolved page, never somewhere else."""

    def test_page_target_reaches_the_argv_entry_once(self):
        result = route_target(json.dumps(AUDIO_TARGET))
        self.assertEqual(result["state"], "page")
        self.assertEqual(result["page"], "Sound")
        self.assertEqual(result["calls"], [{
            "slot": "launchProgram", "program": "systemsettings",
            "arguments": ["kcm_pulseaudio"]}])
        self.assertEqual(result["failures"], [])
        self.assertIn("Sound", result["message"])

    def test_home_target_reaches_the_control_centre_slot(self):
        result = route_target(json.dumps(HOME_TARGET))
        self.assertEqual(result["state"], "home")
        self.assertEqual(result["calls"], [{"slot": "launchControlCentre"}])
        self.assertEqual(result["failures"], [])

    def test_absent_target_means_the_home_slot(self):
        result = route_target("null")
        self.assertEqual(result["state"], "absent")
        self.assertEqual(result["calls"], [{"slot": "launchControlCentre"}])

    def test_unreadable_target_is_refused_and_never_retargeted(self):
        for hostile in (
            {"argv": "systemsettings kcm_pulseaudio"},    # not a list
            {"argv": ["open", "kcm_pulseaudio"]},         # wrong program
            {"argv": ["systemsettings", "kcm_a", "x"]},   # too many slots
            {"argv": []},                                 # no program at all
            {},
        ):
            with self.subTest(target=hostile):
                result = route_target(json.dumps(hostile))
                self.assertEqual(result["state"], "invalid")
                self.assertEqual(result["calls"], [])
                self.assertEqual(result["failures"], [])
                self.assertIn("nothing was opened", result["message"])

    def test_missing_entry_refuses_visibly_with_zero_calls(self):
        result = route_target(json.dumps(AUDIO_TARGET), entry_present=False)
        self.assertEqual(result["calls"], [])
        self.assertEqual(result["failures"], [])
        self.assertIn("no settings-page launch entry", result["message"])
        self.assertNotIn("legacy-dock-label",
                         [call["slot"] for call in result["calls"]])

    def test_a_refused_page_never_degrades_to_the_home_slot(self):
        result = route_target(json.dumps(AUDIO_TARGET), page_ok=False)
        self.assertEqual(result["calls"], [{
            "slot": "launchProgram", "program": "systemsettings",
            "arguments": ["kcm_pulseaudio"]}])
        self.assertEqual(result["failures"], [])
        self.assertIn("could not open the Sound page", result["message"])


class NegativeControlTests(unittest.TestCase):
    """Remove the wire and the gate must fail, not pass vacuously."""

    def test_a_second_connection_is_detected(self):
        cpp = normalized(MAIN_CPP.read_text(encoding="utf-8"))
        match = CONNECT_SETTINGS.search(cpp)
        self.assertIsNotNone(match)
        doubled = (cpp[:match.end()] + "\n" + cpp[match.start():match.end()]
                   + cpp[match.end():])
        self.assertEqual(len(CONNECT_SETTINGS.findall(doubled)), 2)

    def test_removing_the_construction_assignment_is_detected(self):
        cpp = normalized(MAIN_CPP.read_text(encoding="utf-8"))
        # The shipped bytes carry exactly one assignment.
        self.assertGreaterEqual(construction_assignment(cpp), 0)
        # Remove the one line an opener-independent target depends on: the
        # finder the positive test uses must now fail. This is the source half
        # of the compiled RED shown in
        # tests/test_classic_settings_target_entrypoints.py.
        mutated = cpp.replace(CONSTRUCTION_ASSIGNMENT + "\n", "", 1)
        with self.assertRaises(AssertionError):
            construction_assignment(mutated)
        self.assertNotIn(CONSTRUCTION_ASSIGNMENT, mutated)

    def test_a_returning_qml_handler_is_detected(self):
        # The handler is gone from Main.qml; if it came back, the one-path
        # assertion above must see a second opener.
        qml = normalized(MAIN_QML.read_text(encoding="utf-8"))
        self.assertNotIn("function openSettingsPanel(", qml)
        mutated = qml + "\n    function openSettingsPanel() { return true }\n"
        with self.assertRaises(AssertionError):
            self.assertNotIn("function openSettingsPanel(", mutated)


if __name__ == "__main__":
    unittest.main()
