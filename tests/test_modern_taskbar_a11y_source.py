"""Declarative accessibility contract for the Modern (Redmond) taskbar source.

The exact-head audit (CDX-A11Y-1217) found zero ``Accessible.*`` declarations
in ``tools/shell_packs/modern/**`` against 125 in the Cupertino/Classic QML.
This module closes the *source* half of that gap: every control a user can
operate in the Modern taskbar must declare its own role, name, description,
focus policy, press action, tab stop and Return/Space activation, and each
container must declare a role and a name.

FAIL-CLOSED: the census is derived from the source, not from a fixed list of
line numbers. An interactive element that is added without a declared contract
fails, and deleting a declared surface fails. Each rule is proved load-bearing
by a negative control that mutates the source in memory.

STATIC / SYNTHETIC: this reads checked-in QML. It never compiles Qt, opens a
window, drives a keyboard, contacts AT-SPI, starts Orca or claims a native,
screen-reader or visual acceptance result. Accessibility acceptance remains a
separate, owner-gated runtime requirement.
"""
from __future__ import annotations

import json
import re
import shutil
import unittest
from pathlib import Path

from tests.qml_source_support import (block_body, function_body_named,
                                      normalized)

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "tools" / "shell_packs" / "modern" / "ui" / "Main.qml"
JS_TIMEOUT_SECONDS = 120

# Every interactive control. A delegate template is keyed by the literal
# prefix of its dynamic objectName, which is exactly what the source declares.
CONTROL_ROLES = {
    "canopyModernTaskTile_": "Accessible.Button",
    "canopyModernTaskbarOverflow": "Accessible.Button",
    "canopyModernOverflowEntry_": "Accessible.MenuItem",
}
# Non-interactive containers still need to be addressable accessibility nodes.
SURFACE_ROLES = {
    "canopyModernTaskbarDescriptor": "Accessible.Grouping",
    "canopyModernTaskbarOverflowPanel": "Accessible.PopupMenu",
}
# A declared name must be computed from the same value the label draws.
NAME_TOKENS = {
    "canopyModernTaskTile_": "modelData.label",
    "canopyModernOverflowEntry_": "modelData.label",
    "canopyModernTaskbarOverflow": "overflowOpen",
}

ELEMENT_START = re.compile(r"^\s*(?:delegate:\s*)?(?:[A-Z][A-Za-z0-9_]*)\s*\{")
OBJECT_NAME = re.compile(r'objectName:\s*"([^"]+)"')
INTERACTIVE = re.compile(r"(?m)^\s*MouseArea\s*\{|onClicked\s*:")
PRESS_ACTION = re.compile(r"(?m)^\s*Accessible\.onPressAction\s*:")


def binding(block: str, name: str) -> str:
    """The first line of one QML property binding, or an empty string."""
    match = re.search(r"(?m)^[ \t]*%s:[ \t]*(.+)$" % re.escape(name), block)
    return match.group(1).strip() if match else ""


def element_blocks(source: str) -> dict[str, str]:
    """Map each declared ``objectName`` to its balanced QML element text.

    The element start is the nearest less-indented type declaration before the
    ``objectName`` line, so a dynamic delegate name is keyed by its literal
    prefix. A duplicate literal fails rather than overwriting an earlier one.
    """
    text = normalized(source)
    lines = text.split("\n")
    offsets: list[int] = []
    at = 0
    for line in lines:
        offsets.append(at)
        at += len(line) + 1
    found: dict[str, str] = {}
    for index, line in enumerate(lines):
        match = OBJECT_NAME.search(line)
        if not match:
            continue
        name = match.group(1)
        indent = len(line) - len(line.lstrip())
        start = None
        for back in range(index, -1, -1):
            candidate = lines[back]
            if not ELEMENT_START.match(candidate):
                continue
            if len(candidate) - len(candidate.lstrip()) < indent:
                start = back
                break
        if start is None:
            raise AssertionError("no element start for objectName %r" % name)
        _body, end = block_body(text, text.index("{", offsets[start]))
        block = text[offsets[start]:end + 1]
        if name in found:
            raise AssertionError("objectName %r declared twice" % name)
        found[name] = block
    return found


def census(source: str) -> dict[str, str]:
    """The declared surfaces, failing on missing or undeclared controls."""
    elements = element_blocks(source)
    for name in (*CONTROL_ROLES, *SURFACE_ROLES):
        if name not in elements:
            raise AssertionError("Modern Main.qml lost %r" % name)
    for name, block in elements.items():
        if name in CONTROL_ROLES or name in SURFACE_ROLES:
            continue
        if INTERACTIVE.search(block):
            raise AssertionError(
                "undeclared interactive Modern surface %r has no role+name "
                "contract" % name)
    return elements


def check_control(name: str, block: str) -> dict[str, str]:
    """All five declarative properties plus real keyboard activation."""
    role = binding(block, "Accessible.role")
    if role != CONTROL_ROLES[name]:
        raise AssertionError("%s role %r, expected %r"
                             % (name, role, CONTROL_ROLES[name]))
    label = binding(block, "Accessible.name")
    if not label:
        raise AssertionError("%s declares no accessible name" % name)
    if name in NAME_TOKENS and NAME_TOKENS[name] not in label:
        raise AssertionError("%s name %r is not bound to %r"
                             % (name, label, NAME_TOKENS[name]))
    if not binding(block, "Accessible.description"):
        raise AssertionError("%s declares no accessible description" % name)
    # Qt 6.12's Accessible attached type exposes ``focusable: bool``; the
    # earlier ``Accessible.focusPolicy: Accessible.StrongFocus`` token did not
    # compile (qmltypes + qmltestrunner: "Cannot assign to non-existent
    # property focusPolicy"). Corrected from the Qt API, not to match code.
    if binding(block, "Accessible.focusable") != "true":
        raise AssertionError("%s is not a strong accessibility focus target" % name)
    if not PRESS_ACTION.search(block):
        raise AssertionError("%s declares no accessible press action" % name)
    if "activeFocusOnTab: true" not in block:
        raise AssertionError("%s is not a tab stop" % name)
    if "Keys.onReturnPressed:" not in block or "Keys.onSpacePressed:" not in block:
        raise AssertionError("%s has no Return/Space activation" % name)
    return {"role": role, "name": label}


def check_surface(name: str, block: str) -> dict[str, str]:
    role = binding(block, "Accessible.role")
    if role != SURFACE_ROLES[name]:
        raise AssertionError("%s role %r, expected %r"
                             % (name, role, SURFACE_ROLES[name]))
    label = binding(block, "Accessible.name")
    if not label:
        raise AssertionError("%s declares no accessible name" % name)
    if not binding(block, "Accessible.description"):
        raise AssertionError("%s declares no accessible description" % name)
    return {"role": role, "name": label}


def drop_line(block: str, token: str) -> str:
    """One line containing ``token`` removed; refuses an ambiguous needle."""
    lines = block.split("\n")
    hits = [index for index, line in enumerate(lines) if token in line]
    if len(hits) != 1:
        raise AssertionError("negative control %r hits %d lines"
                             % (token, len(hits)))
    return "\n".join(lines[:hits[0]] + lines[hits[0] + 1:])


def with_element(source: str, name: str, block: str) -> str:
    """Replace one declared element in the source with a mutated copy."""
    original = element_blocks(source)[name]
    if original == block:
        raise AssertionError("negative control mutated nothing")
    mutated = source.replace(original, block, 1)
    if mutated == source:
        raise AssertionError("element %r was not found in source" % name)
    return mutated


def execute_qml_function(body: str, documents: list) -> list:
    """Evaluate one QML (JavaScript) function body over a list of documents.

    The helper is real JavaScript, so it runs in a real engine: ``node`` in a
    bounded child process, with the watched property rebound before each call
    exactly as the host would rebind it. No Qt engine, window or AT-SPI bus is
    involved. The module skips (NOT RUN, never a pass) when node is absent.
    """
    node = shutil.which("node")
    if node is None:
        raise unittest.SkipTest("node is not available to evaluate QML functions")
    script = "\n".join([
        "const documents = JSON.parse(process.argv[1]);",
        "let notificationBadges = null;",
        "let notificationUnreadTotal = 0;",
        "function notificationUnread() {",
        body,
        "}",
        "const out = [];",
        "for (const document of documents) {",
        "    notificationBadges = document;",
        "    const total = notificationUnread();",
        "    if (total !== notificationUnreadTotal) notificationUnreadTotal = total;",
        "    out.push(notificationUnreadTotal);",
        "}",
        "console.log(JSON.stringify(out));",
    ])
    argv = [node, "-e", script, json.dumps(documents)]
    completed = run_bounded(argv, JS_TIMEOUT_SECONDS, label="modern-a11y-js")
    if completed.returncode != 0:
        raise AssertionError("node evaluation failed: " + completed.stderr)
    return json.loads(completed.stdout)


class ModernTaskbarAccessibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MAIN.read_bytes().decode("utf-8")
        cls.elements = census(cls.source)
        cls.controls = {
            name: check_control(name, cls.elements[name])
            for name in CONTROL_ROLES
        }
        cls.surfaces = {
            name: check_surface(name, cls.elements[name])
            for name in SURFACE_ROLES
        }

    def test_all_interactive_controls_are_declared(self):
        self.assertEqual(set(self.controls), set(CONTROL_ROLES))
        for name, expected in CONTROL_ROLES.items():
            with self.subTest(control=name):
                self.assertEqual(self.controls[name]["role"], expected)

    def test_task_tile_carries_the_full_contract(self):
        block = self.elements["canopyModernTaskTile_"]
        self.assertEqual(binding(block, "Accessible.name"), "modelData.label")
        self.assertEqual(binding(block, "Accessible.focusable"), "true")
        self.assertTrue(PRESS_ACTION.search(block))
        self.assertIn("activeFocusOnTab: true", block)

    def test_overflow_control_carries_the_full_contract(self):
        block = self.elements["canopyModernTaskbarOverflow"]
        self.assertIn("overflowOpen", binding(block, "Accessible.name"))
        self.assertIn("overflowCount()", binding(block, "Accessible.name"))
        self.assertEqual(binding(block, "Accessible.focusable"), "true")
        self.assertTrue(PRESS_ACTION.search(block))

    def test_overflow_menu_entry_carries_the_full_contract(self):
        block = self.elements["canopyModernOverflowEntry_"]
        self.assertEqual(binding(block, "Accessible.role"), "Accessible.MenuItem")
        self.assertEqual(binding(block, "Accessible.name"), "modelData.label")
        self.assertTrue(PRESS_ACTION.search(block))
        self.assertIn("activeFocusOnTab: true", block)

    def test_menu_and_root_surfaces_are_addressable(self):
        self.assertEqual(set(self.surfaces), set(SURFACE_ROLES))
        self.assertEqual(self.surfaces["canopyModernTaskbarOverflowPanel"]["role"],
                         "Accessible.PopupMenu")
        self.assertEqual(self.surfaces["canopyModernTaskbarDescriptor"]["role"],
                         "Accessible.Grouping")

    def test_names_track_the_visible_model_label(self):
        for name in ("canopyModernTaskTile_", "canopyModernOverflowEntry_"):
            with self.subTest(control=name):
                block = self.elements[name]
                self.assertIn("modelData.label", binding(block, "text"))
                self.assertIn("modelData.label", self.controls[name]["name"])

    def test_every_control_is_keyboard_operable(self):
        for name in CONTROL_ROLES:
            with self.subTest(control=name):
                block = self.elements[name]
                self.assertIn("Keys.onReturnPressed:", block)
                self.assertIn("Keys.onSpacePressed:", block)

    def test_decorative_children_are_hidden_from_the_a11y_tree(self):
        for name in ("canopyModernTaskTile_", "canopyModernTaskbarOverflow"):
            with self.subTest(control=name):
                self.assertIn("Accessible.ignored: true", self.elements[name])

    def test_accessibility_declarations_are_present_not_token(self):
        declarations = re.findall(r"(?m)^\s*Accessible\.[A-Za-z]+:", self.source)
        # Three controls x five properties plus two containers x three
        # properties; decorative ignored nodes may add more, never fewer.
        self.assertGreaterEqual(len(declarations), 21)

    def test_negative_control_deleted_tile_role_fails_closed(self):
        name = "canopyModernTaskTile_"
        hostile = with_element(
            self.source, name, drop_line(self.elements[name],
                                         "Accessible.role: Accessible.Button"))
        with self.assertRaises(AssertionError):
            check_control(name, element_blocks(hostile)[name])

    def test_negative_control_deleted_entry_name_fails_closed(self):
        name = "canopyModernOverflowEntry_"
        hostile = with_element(
            self.source, name, drop_line(self.elements[name],
                                         "Accessible.name: modelData.label"))
        with self.assertRaises(AssertionError):
            check_control(name, element_blocks(hostile)[name])

    def test_negative_control_deleted_press_action_fails_closed(self):
        name = "canopyModernTaskbarOverflow"
        hostile = with_element(
            self.source, name,
            drop_line(self.elements[name], "Accessible.onPressAction:"))
        with self.assertRaises(AssertionError):
            check_control(name, element_blocks(hostile)[name])

    def test_negative_control_deleted_focusable_fails_closed(self):
        name = "canopyModernOverflowEntry_"
        hostile = with_element(
            self.source, name,
            drop_line(self.elements[name], "Accessible.focusable:"))
        with self.assertRaises(AssertionError):
            check_control(name, element_blocks(hostile)[name])

    def test_negative_control_new_interactive_surface_fails_closed(self):
        hostile = self.source + '''
Item {
    objectName: "canopyModernUndeclaredButton"
    MouseArea { anchors.fill: parent }
}
'''
        with self.assertRaises(AssertionError):
            census(hostile)

    def test_negative_control_removed_menu_surface_fails_closed(self):
        hostile = self.source.replace(
            self.elements["canopyModernTaskbarOverflowPanel"], "", 1)
        self.assertNotEqual(hostile, self.source)
        with self.assertRaises(AssertionError):
            census(hostile)

    def test_negative_control_role_downgrade_fails_closed(self):
        name = "canopyModernOverflowEntry_"
        block = self.elements[name].replace(
            "Accessible.role: Accessible.MenuItem",
            "Accessible.role: Accessible.Button", 1)
        hostile = with_element(self.source, name, block)
        with self.assertRaises(AssertionError):
            check_control(name, element_blocks(hostile)[name])

    def test_notification_badge_affordance_carries_the_a11y_contract(self):
        # RED-06 requires notification badges *and* accessibility in the
        # shell. The badge is a host-fed, non-interactive announcement: it
        # declares a role, a name that carries the count, and is never a tab
        # stop, so it cannot steal focus from the controls.
        name = "canopyModernNotificationBadge"
        self.assertIn(name, self.elements)
        block = self.elements[name]
        self.assertEqual(binding(block, "Accessible.role"),
                         "Accessible.Notification")
        self.assertIn("notificationUnread()", binding(block, "Accessible.name"))
        self.assertTrue(binding(block, "Accessible.description"))
        self.assertIn("activeFocusOnTab: false", block)
        self.assertNotIn("MouseArea", block)

    def test_notification_badge_projection_is_fail_closed(self):
        # The pack's existing host API: one watched document with a status and
        # per-application counts, as canopy_features.notifications.badge_model
        # produces. A malformed document keeps the last valid total; it is
        # never read as zero. Only a valid document can lower or clear it.
        body = function_body_named(self.source, "notificationUnread")
        self.assertIn("status", body)
        self.assertIn("counts", body)
        documents = [
            None,
            {"status": "ok", "counts": {"files": 2, "mail": 3}},   # 5
            {"status": "stale", "counts": {"files": 9}},           # 0: says nothing
            {"status": "absent", "counts": {}},                    # 0
            {"status": "ok", "counts": {"files": 0}},              # 0
            # Malformed input is not zero: it keeps the previous valid total.
            {"status": "ok", "counts": {"files": 4}},              # 4
            {"status": "ok", "counts": {"files": -1}},             # 4
            {"status": "ok", "counts": {"files": 1.5}},            # 4
            {"status": "bogus", "counts": {}},                     # 4
            ["not", "a", "document"],                             # 4
            # A valid document with no counts clears the badge.
            {"status": "ok", "counts": {}},                        # 0
        ]
        self.assertEqual(execute_qml_function(body, documents),
                         [0, 5, 0, 0, 0, 4, 4, 4, 4, 4, 0])

    def test_negative_control_bad_notification_document_does_not_clear(self):
        # A hostile document must keep the last total, not silently reset it.
        body = function_body_named(self.source, "notificationUnread")
        documents = [{"status": "ok", "counts": {"files": 7}},
                     {"status": "ok", "counts": {"files": "seven"}},
                     {"status": "ok", "counts": {"files": 2}}]
        self.assertEqual(execute_qml_function(body, documents), [7, 7, 2])


if __name__ == "__main__":
    unittest.main()
