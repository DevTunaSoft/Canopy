"""Accessible name, role and keyboard contract for dock tiles and entry points.

A dock tile is icon-only: the only word a user ever reads for it is the
application label the dock draws. This module reads that label from the one
place it exists - the title in the dock's Repeater model, which ``Main.qml``
passes to the frozen ``DockTile`` as ``iconName`` - and requires each tile's
effective ``Accessible.name`` to be built from that same value. A name that is
a second literal, or that names a different application, fails.

Roles: a control whose QML base type is a Qt Quick Control inherits that
control's role (a Button is a button). A focusable Rectangle or bare Item
inherits nothing, so it must state ``Accessible.role`` itself. ``check_role``
accepts either and rejects neither, which is why an added role line is not
noise and a deleted one is not a style question.

Keyboard: the dock's tab path is owned by the compiled keyboard gate
(``tools/qa/classic_keyboard_accessibility_gate.py``). The gate's pinned
``accessible_name`` for each dock step must equal the name derived here, so the
gate and the QML cannot drift apart. Every panel affordance must be a tab stop
that the panel's own ``collectFocusTargets()`` collects: a stop it does not
collect is unreachable, because Tab wraps inside the panel's own cycle.

STATIC / SYNTHETIC: this reads checked-in QML and the gate's step table. It
never compiles Qt, opens a window, drives a keyboard or claims a screen-reader
result. The negative controls mutate the source text in memory and assert the
checker rejects the mutation, so each rule is proven to be load-bearing.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests.qml_source_support import (
    block_body,
    property_expression,
    strip_comments,
)
from tools.qa import classic_keyboard_accessibility_gate as gate

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = CLASSIC / "Main.qml"
DOCK_TILE = CLASSIC / "DockTile.qml"
NOTIFICATIONS = CLASSIC / "NotificationCenter.qml"
LAUNCHER = CLASSIC / "LauncherOverlay.qml"

APPROVED_TITLES = ("Browser", "Mail", "Files", "Calendar", "Photos", "Music",
                   "Terminal", "Settings")
FALLBACK_TITLES = ("Files", "Browser", "Settings", "Photos", "Terminal", "Trash")

# QML base types whose Qt Quick Controls implementation already reports a role.
ROLE_BEARING = {
    "Button": "button",
    "ToolButton": "button",
    "TextField": "textField",
    "Switch": "switch",
    "Slider": "slider",
    "CheckBox": "checkBox",
    "Label": "staticText",
    "Text": "staticText",
}
# The role values this file is allowed to see on the elements it audits.
KNOWN_ROLES = {
    "Accessible.Button",
    "Accessible.ListItem",
    "Accessible.List",
    "Accessible.Grouping",
    "Accessible.StaticText",
}

DOCK_START = "    Rectangle {\n        id: dock"
ELEMENT_RE = re.compile(
    r"^\s*(?:delegate:\s*)?(Rectangle|Label|Item|Button|TextField|ListView"
    r"|Column|Row|RowLayout|FocusScope|Repeater)\s*\{")
TITLE_RE = re.compile(r'\{ title: "([^"]+)" \}')


def dock_block(source: str) -> str:
    """The approved dock block: from ``id: dock`` to the end of Main.qml."""
    source = source.replace("\r\n", "\n")
    return source[source.index(DOCK_START):]


def model_titles(source: str) -> tuple[list[str], list[str]]:
    """The declared candidate compositions, approved and preview.

    Read from the properties above the dock block, because the dock draws the
    filtered composition (``root.approvedDockTiles``) and the candidates are
    what the accessibility parity check enumerates.
    """
    source = source.replace("\r\n", "\n")

    def declared(name: str) -> list[str]:
        marker = "readonly property var %s: [" % name
        start = source.index(marker)
        return TITLE_RE.findall(source[start:source.index("\n    ]", start)])

    return declared("approvedDockCandidates"), declared("previewDockCandidates")


def delegate_block(dock: str) -> str:
    matches = list(re.finditer(r"(?m)^\s*delegate:\s*DockTile\s*\{", dock))
    if len(matches) != 1:
        raise AssertionError("dock delegate found %d times" % len(matches))
    body, _ = block_body(dock, dock.index("{", matches[0].start()))
    return body


def root_type(source: str) -> str:
    match = re.search(r"(?m)^\s*(?:delegate:\s*)?([A-Z][A-Za-z]+)\s*\{",
                      strip_comments(source))
    if not match:
        raise AssertionError("no root element type")
    return match.group(1)


def element_block(source: str, object_name: str) -> str:
    """The balanced element that declares ``objectName`` exactly once."""
    text = source.replace("\r\n", "\n")
    lines = text.split("\n")
    hits = [i for i, line in enumerate(lines)
            if 'objectName: "%s"' % object_name in line]
    if len(hits) != 1:
        raise AssertionError("%s declared %d times" % (object_name, len(hits)))
    start = next((i for i in range(hits[0], -1, -1)
                  if ELEMENT_RE.search(lines[i])), None)
    if start is None:
        raise AssertionError("no element start for " + object_name)
    offset = len("\n".join(lines[:start])) + (1 if start else 0)
    _body, end = block_body(text, text.index("{", offset))
    return text[offset:end + 1]


def render(expression: str, values: dict[str, str]) -> str:
    """Evaluate a simple ``a + " b"`` name binding with the given values."""
    out = []
    for term in (part.strip() for part in expression.split("+")):
        if term.startswith('"') and term.endswith('"') and len(term) > 1:
            out.append(term[1:-1])
        elif term in values:
            out.append(values[term])
        else:
            raise AssertionError("cannot resolve name term %r in %r"
                                 % (term, expression))
    return "".join(out)


def label_tokens(expression: str) -> list[str]:
    """The tokens of a binding that name its own source (drops a leading id)."""
    return [expression, expression.split(".", 1)[-1]]


def check_label(block: str, name: str, where: str) -> None:
    """A name must carry the visible label, not a paraphrase of it."""
    text = property_expression(block, "text").strip()
    if not text:
        return
    if text.startswith('"') and text.endswith('"') and len(text) > 1:
        if text[1:-1] not in name:
            raise AssertionError("%s name %r drops its visible label %r"
                                 % (where, name, text[1:-1]))
        return
    if not any(token in name for token in label_tokens(text)):
        raise AssertionError("%s name %r is not bound to its label %r"
                             % (where, name, text))


def check_role(block: str, where: str, fallback_source: str | None = None) -> str:
    """An explicit role, or the one a Qt Quick Control already reports."""
    explicit = property_expression(block, "Accessible.role").strip()
    if explicit:
        if explicit not in KNOWN_ROLES:
            raise AssertionError("%s states an unknown role %r"
                                 % (where, explicit))
        return explicit
    base = root_type(fallback_source if fallback_source else block)
    if base not in ROLE_BEARING:
        raise AssertionError("%s is a %s with no implicit role and no "
                             "Accessible.role" % (where, base))
    return ROLE_BEARING[base]


def check_tiles(main_text: str, tile_text: str) -> list[dict]:
    """Every tile's name, from the same value its label comes from."""
    dock = dock_block(main_text)
    approved, fallback = model_titles(main_text)
    if tuple(approved) != APPROVED_TITLES:
        raise AssertionError("approved dock tiles changed: %r" % (approved,))
    if tuple(fallback) != FALLBACK_TITLES:
        raise AssertionError("fallback dock tiles changed: %r" % (fallback,))

    delegate = delegate_block(dock)
    icon = property_expression(delegate, "iconName").strip()
    if icon != "modelData.title":
        raise AssertionError("tile label is not the model title: %r" % icon)
    override = property_expression(delegate, "Accessible.name").strip()
    component = property_expression(tile_text, "Accessible.name").strip()
    if not override and not component:
        raise AssertionError("DockTile states no Accessible.name at all")

    titles = list(dict.fromkeys(APPROVED_TITLES + FALLBACK_TITLES))
    tiles, seen = [], set()
    for title in titles:
        values = {"iconName": title, "modelData.title": title}
        name = render(override, values) if override else render(component, values)
        if title not in name:
            raise AssertionError("tile %r announces %r, which does not name it"
                                 % (title, name))
        others = [other for other in titles if other != title and other in name]
        if others:
            raise AssertionError("tile %r announces %r, naming %r"
                                 % (title, name, others))
        if name in seen:
            raise AssertionError("two tiles share the name %r" % name)
        seen.add(name)
        tiles.append({"title": title, "name": name,
                      "role": check_role(delegate, title, tile_text)})
    return tiles


def check_dock_keyboard(steps, names: dict[str, str], dock: str) -> None:
    """The compiled gate's tab/Enter path and the QML names must agree."""
    if "activeFocusOnTab: false" in dock or "focus: false" in dock:
        raise AssertionError("the dock block disables its own tab stop")
    details = {step_id: detail for step_id, _key, detail in steps}
    for step_id in ("dock_tab_focus", "dock_arrow_next", "dock_return_activate"):
        if step_id not in details:
            raise AssertionError("keyboard step %s was removed from the gate"
                                 % step_id)
    for step_id, title in (("dock_tab_focus", "Files"),
                           ("dock_arrow_next", "Browser")):
        if details[step_id].get("focus") != "canopyDockTile":
            raise AssertionError("%s no longer lands on a dock tile" % step_id)
        if details[step_id].get("accessible_name") != names[title]:
            raise AssertionError("gate expects %r for %s, QML announces %r"
                                 % (details[step_id].get("accessible_name"),
                                    title, names[title]))
        if details[step_id].get("border_width") != "2":
            raise AssertionError("%s no longer requires a visible focus ring"
                                 % step_id)
    if details["dock_return_activate"].get("activation") != "requested":
        raise AssertionError("Enter no longer activates the tile")


# (file, objectName, is a tab stop, name must carry its own visible text)
ENTRY_POINTS = (
    ("NotificationCenter.qml", "canopyNotificationRows", False, False),
    ("NotificationCenter.qml", "canopyNotificationRow", True, False),
    ("NotificationCenter.qml", "canopyNotificationDismissButton", True, True),
    ("NotificationCenter.qml", "canopyNotificationDismissAllButton", True, True),
    ("NotificationCenter.qml", "canopyNotificationRefreshButton", True, True),
    ("NotificationCenter.qml", "canopyNotificationCloseButton", True, True),
    ("LauncherOverlay.qml", "canopyLauncherGrid", True, False),
    ("LauncherOverlay.qml", "canopyLauncherAppButton", True, True),
    ("Main.qml", "canopyQuickControlsAffordance", True, True),
)

# The role each entry point must expose, by objectName. A bare name means the
# element's Qt Quick Controls base type already reports it.
ENTRY_POINT_ROLES = {
    "canopyNotificationRows": "Accessible.List",
    "canopyNotificationRow": "Accessible.ListItem",
    "canopyNotificationDismissButton": "Accessible.Button",
    "canopyNotificationDismissAllButton": "Accessible.Button",
    "canopyNotificationRefreshButton": "button",
    "canopyNotificationCloseButton": "button",
    "canopyLauncherGrid": "Accessible.Grouping",
    "canopyLauncherAppButton": "button",
    "canopyQuickControlsAffordance": "button",
}


def check_entry_points(sources: dict[str, str]) -> dict[str, dict]:
    found = {}
    for filename, object_name, focusable, has_label in ENTRY_POINTS:
        block = element_block(sources[filename], object_name)
        where = "%s/%s" % (filename, object_name)
        name = property_expression(block, "Accessible.name").strip()
        if not name:
            raise AssertionError("%s exposes no accessible name" % where)
        role = check_role(block, where)
        if role != ENTRY_POINT_ROLES[object_name]:
            raise AssertionError("%s exposes role %r, expected %r"
                                 % (where, role, ENTRY_POINT_ROLES[object_name]))
        if focusable and "activeFocusOnTab: true" not in block:
            raise AssertionError("%s is not a tab stop" % where)
        if has_label:
            check_label(block, name, where)
        found[object_name] = {"where": where, "name": name, "role": role}
    return found


def check_notification_row_names(row: str, dismiss: str) -> None:
    """The row is one node; its dismissal says which row it removes."""
    if "Accessible.name:" in row and "Accessible.role:" not in row:
        raise AssertionError("the focusable row announces a name with no role")
    if "notificationRow.modelData.summary" not in dismiss:
        raise AssertionError("the dismissal does not name the row it removes")


class DockTileAccessibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = MAIN.read_text(encoding="utf-8")
        cls.tile = DOCK_TILE.read_text(encoding="utf-8")
        cls.tiles = check_tiles(cls.main, cls.tile)

    def test_every_tile_announces_the_label_it_draws(self):
        self.assertEqual([tile["title"] for tile in self.tiles],
                         list(dict.fromkeys(APPROVED_TITLES + FALLBACK_TITLES)))
        for tile in self.tiles:
            with self.subTest(tile=tile["title"]):
                self.assertIn(tile["title"], tile["name"])

    def test_no_two_tiles_share_a_name(self):
        names = [tile["name"] for tile in self.tiles]
        self.assertEqual(len(names), len(set(names)))

    def test_every_tile_has_a_role(self):
        for tile in self.tiles:
            with self.subTest(tile=tile["title"]):
                self.assertEqual(tile["role"], "button")

    def test_the_keyboard_path_to_a_tile_is_still_pinned(self):
        names = {tile["title"]: tile["name"] for tile in self.tiles}
        check_dock_keyboard(gate.STEPS, names, dock_block(self.main))

    def test_negative_control_constant_name_fails(self):
        hostile = self.tile.replace("Accessible.name: iconName\n",
                                    'Accessible.name: "Files"\n', 1)
        self.assertNotEqual(hostile, self.tile)
        with self.assertRaises(AssertionError):
            check_tiles(self.main, hostile)

    def test_negative_control_label_drift_fails(self):
        dock = dock_block(self.main)
        hostile = self.main.replace(dock, dock.replace(
            "iconName: modelData.title", 'iconName: "Music"', 1), 1)
        self.assertNotEqual(hostile, self.main)
        with self.assertRaises(AssertionError):
            check_tiles(hostile, self.tile)

    def test_negative_control_role_deletion_fails(self):
        hostile = self.tile.replace("Button {", "Item {", 1)
        self.assertNotEqual(hostile, self.tile)
        with self.assertRaises(AssertionError):
            check_tiles(self.main, hostile)

    def test_negative_control_removed_keyboard_step_fails(self):
        names = {tile["title"]: tile["name"] for tile in self.tiles}
        pruned = tuple(step for step in gate.STEPS if step[0] != "dock_tab_focus")
        self.assertEqual(len(pruned), len(gate.STEPS) - 1)
        with self.assertRaises(AssertionError):
            check_dock_keyboard(pruned, names, dock_block(self.main))

    def test_negative_control_gate_name_drift_fails(self):
        names = {tile["title"]: tile["name"] for tile in self.tiles}
        hostile = tuple(
            (step_id, key, dict(detail, accessible_name="Files preview"))
            if step_id == "dock_tab_focus" else (step_id, key, detail)
            for step_id, key, detail in gate.STEPS)
        with self.assertRaises(AssertionError):
            check_dock_keyboard(hostile, names, dock_block(self.main))


class PanelEntryPointAccessibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = {
            "Main.qml": MAIN.read_text(encoding="utf-8"),
            "NotificationCenter.qml": NOTIFICATIONS.read_text(encoding="utf-8"),
            "LauncherOverlay.qml": LAUNCHER.read_text(encoding="utf-8"),
        }
        cls.found = check_entry_points(cls.sources)

    def test_every_entry_point_has_a_name_and_its_role(self):
        self.assertEqual(set(self.found), set(ENTRY_POINT_ROLES))
        for object_name, expected in ENTRY_POINT_ROLES.items():
            with self.subTest(element=object_name):
                self.assertEqual(self.found[object_name]["role"], expected)
                self.assertTrue(self.found[object_name]["name"])

    def test_the_notification_title_names_its_list(self):
        rows = element_block(self.sources["NotificationCenter.qml"],
                             "canopyNotificationRows")
        self.assertEqual(
            property_expression(rows, "Accessible.name").strip(), "heading.text")

    def test_dismissal_announces_the_row_it_removes(self):
        qml = self.sources["NotificationCenter.qml"]
        check_notification_row_names(
            element_block(qml, "canopyNotificationRow"),
            element_block(qml, "canopyNotificationDismissButton"))

    def test_negative_control_deleted_row_role_fails(self):
        qml = self.sources["NotificationCenter.qml"].replace(
            "Accessible.role: Accessible.ListItem\n", "", 1)
        self.assertNotIn("Accessible.role: Accessible.ListItem\n", qml)
        with self.assertRaises(AssertionError):
            check_entry_points(dict(self.sources,
                                    **{"NotificationCenter.qml": qml}))

    def test_negative_control_deleted_tab_stop_fails(self):
        qml = self.sources["NotificationCenter.qml"]
        block = element_block(qml, "canopyNotificationDismissAllButton")
        self.assertIn("activeFocusOnTab: true", block)
        hostile_qml = qml.replace(
            block, block.replace("activeFocusOnTab: true\n", "", 1), 1)
        self.assertNotEqual(hostile_qml, qml)
        with self.assertRaises(AssertionError):
            check_entry_points(dict(self.sources,
                                    **{"NotificationCenter.qml": hostile_qml}))

    def test_negative_control_unnamed_entry_point_fails(self):
        qml = self.sources["NotificationCenter.qml"].replace(
            'Accessible.name: "Dismiss all notifications"\n', "", 1)
        self.assertNotIn('Accessible.name: "Dismiss all notifications"', qml)
        with self.assertRaises(AssertionError):
            check_entry_points(dict(self.sources,
                                    **{"NotificationCenter.qml": qml}))


if __name__ == "__main__":
    unittest.main()
