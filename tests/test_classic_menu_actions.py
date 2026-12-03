"""Every Classic menu entry must act, or say why it cannot.

The shipped popup set is parsed here as data, not read as prose. Each
``PremiumMenuItem`` block in ``ShellMenuPopupSet.qml`` must declare exactly one
``outcome``:

* ``"acts"``      - it declares a ``capability`` that exists in
                    ``CAPABILITIES`` below, carries an ``onTriggered`` handler
                    which really invokes that capability, and is not statically
                    disabled;
* ``"discloses"`` - it is not implemented, so it carries a short
                    ``disclosure`` reason, has no trigger at all, and the
                    shared item component renders that reason while keeping the
                    entry disabled.

Shipped inventory (2026-12-03):

    File    Open Files        acts        files.open
    File    Close Files       acts        files.close
    File    Go Home           acts        files.home
    Edit    Find              discloses   search field cannot take focus
    Edit    Clear Search      acts        files.clear-search
    View    Show/Hide Files   acts        files.toggle
    View    Focus Search      discloses   search field cannot take focus
    View    Location: ...     discloses   status row, open folder
    Go      Back              acts        files.back
    Go      Up                acts        files.up
    Go      Home              acts        files.home
    Window  Files             acts        files.toggle
    Window  Close Files       acts        files.close
    Help    Browse App...     acts        shell.launcher
    Help    About Canopy...   acts        shell.about

Adding an entry without an outcome fails the gate: the parser enumerates the
document, so the new block is checked like every other one.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
POPUP_SET = ROOT / "prototype" / "classic" / "ShellMenuPopupSet.qml"

MENU_TITLES = ("File", "Edit", "View", "Go", "Window", "Help")

OUTCOMES = ("acts", "discloses")

# Every capability a menu entry may claim, with the source token that proves
# the trigger really performs it. ``files.toggle`` has two honest forms: the
# checkable Window entry flips ``visible`` through ``checked``, while the View
# entry closes or reopens the same window.
CAPABILITIES = {
    "files.open": ("shellMenus.filesWindow.visible = true",),
    "files.close": ("shellMenus.filesWindow.requestClose()",),
    "files.home": ("shellMenus.filesWindow.navigate(shellMenus.homePath)",),
    "files.clear-search": ('shellMenus.filesWindow.setSearch("")',),
    "files.toggle": ("shellMenus.filesWindow.visible = checked",
                     "shellMenus.filesWindow.requestClose()"),
    "files.back": ("shellMenus.filesWindow.goBack()",),
    "files.up": ("shellMenus.filesWindow.goUp()",),
    "shell.launcher": ("shellMenus.showLauncherRequested()",),
    "shell.about": ("shellMenus.aboutRequested()",),
}

# The inventory of objects a menu action may touch. A trigger that reaches for
# anything else has an action target the inventory does not describe, and the
# gate rejects it until the target is added here (and classified above).
ACTION_TARGETS = (
    "shellMenus.filesWindow",
    "shellMenus.homePath",
    "shellMenus.showLauncherRequested",
    "shellMenus.aboutRequested",
)

ITEMS_TOTAL = 15
DISCLOSURE_MAX = 60
# The shared component must keep both halves of the contract: an entry that is
# not "acts" is disabled, and a disabled entry with a reason renders it. These
# are checked here so deleting either half fails the same gate as an
# unclassified entry.
COMPONENT_CONTRACT = (
    'enabled: outcome === "acts" && available',
    "visible: !premiumItem.enabled && premiumItem.disclosure.length > 0",
    "text: premiumItem.disclosure",
)
TARGET_RE = re.compile(r"shellMenus(?:\.\w+)+")
ITEM_DECL_RE = re.compile(r"(?m)^[ \t]*PremiumMenuItem\s*\{")
MENU_DECL_RE = re.compile(r"(?m)^[ \t]*PremiumMenu\s*\{")


def strip_comments(text):
    """Drop // and /* */ comments without touching string contents."""
    out = []
    i = 0
    quote = None
    while i < len(text):
        char = text[i]
        if quote:
            out.append(char)
            if char == "\\" and i + 1 < len(text):
                out.append(text[i + 1])
                i += 2
                continue
            if char == quote:
                quote = None
            i += 1
            continue
        if char in "\"'":
            quote = char
            out.append(char)
            i += 1
            continue
        if text.startswith("//", i):
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        if text.startswith("/*", i):
            close = text.find("*/", i + 2)
            i = len(text) if close < 0 else close + 2
            continue
        out.append(char)
        i += 1
    return "".join(out)


def block_body(text, open_brace):
    """Return the text between a balanced pair of braces and its end index."""
    depth = 0
    i = open_brace
    while i < len(text):
        char = text[i]
        if char == '"':
            i += 1
            while i < len(text):
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    break
                i += 1
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace + 1:i], i
        i += 1
    raise AssertionError("unbalanced braces at offset %d" % open_brace)


def _string_property(body, name):
    match = re.search(r'(?m)^[ \t]*%s:\s*"([^"]*)"' % re.escape(name), body)
    return match.group(1) if match else ""


def _trigger(body):
    match = re.search(r"(?m)^[ \t]*onTriggered:", body)
    return body[match.end():] if match else ""


def _statically_disabled(body):
    return re.search(r"(?m)^[ \t]*enabled:\s*false", body) is not None


def _items_in(body):
    items = []
    for match in ITEM_DECL_RE.finditer(body):
        open_brace = body.index("{", match.start())
        item_body, _ = block_body(body, open_brace)
        items.append(item_body)
    return items


def parse_menus(text):
    """Enumerate the shipped menus and every entry inside them."""
    source = strip_comments(text)
    menus = []
    for match in MENU_DECL_RE.finditer(source):
        open_brace = source.index("{", match.start())
        menu_body, _ = block_body(source, open_brace)
        title = _string_property(menu_body, "title")
        entries = []
        for item_body in _items_in(menu_body):
            entries.append({
                "menu": title,
                "objectName": _string_property(item_body, "objectName"),
                "outcome": _string_property(item_body, "outcome"),
                "capability": _string_property(item_body, "capability"),
                "disclosure": _string_property(item_body, "disclosure"),
                "trigger": _trigger(item_body),
                "disabled": _statically_disabled(item_body),
                "body": item_body,
            })
        menus.append({"title": title, "items": entries})
    return menus


def check_menus(text):
    """Fail closed unless every enumerated entry is honestly classified."""
    if not isinstance(text, str) or not text.strip():
        raise AssertionError("popup set must be non-empty QML text")

    for token in COMPONENT_CONTRACT:
        if token not in text:
            raise AssertionError(
                "menu component lost its honest-outcome contract: %r" % token)

    menus = parse_menus(text)
    titles = [menu["title"] for menu in menus]
    if titles != list(MENU_TITLES):
        raise AssertionError("menus changed or reordered: %r" % (titles,))

    declarations = len(ITEM_DECL_RE.findall(strip_comments(text)))
    items = [item for menu in menus for item in menu["items"]]
    if len(items) != declarations:
        raise AssertionError(
            "parser missed entries: %d declared, %d parsed"
            % (declarations, len(items)))
    if not items:
        raise AssertionError("no menu entries found")

    names = [item["objectName"] for item in items]
    if len(set(names)) != len(names):
        raise AssertionError("duplicate menu objectName in %r" % (names,))

    for item in items:
        where = item["objectName"] or "<unnamed %s entry>" % item["menu"]
        if not item["objectName"]:
            raise AssertionError("%s entry has no objectName" % item["menu"])
        if item["outcome"] not in OUTCOMES:
            raise AssertionError(
                "%s is unclassified: outcome=%r (must be acts or discloses)"
                % (where, item["outcome"]))

        if item["outcome"] == "acts":
            if item["disclosure"]:
                raise AssertionError("%s acts but carries a disclosure" % where)
            if item["capability"] not in CAPABILITIES:
                raise AssertionError(
                    "%s claims capability %r which is not in the inventory"
                    % (where, item["capability"]))
            if not item["trigger"].strip():
                raise AssertionError("%s claims to act but has no trigger" % where)
            if not any(token in item["trigger"]
                       for token in CAPABILITIES[item["capability"]]):
                raise AssertionError(
                    "%s claims %r but its trigger never performs it"
                    % (where, item["capability"]))
            if item["disabled"]:
                raise AssertionError(
                    "%s claims to act but is statically disabled" % where)
            for target in TARGET_RE.findall(item["trigger"]):
                if not any(target == known or target.startswith(known + ".")
                           for known in ACTION_TARGETS):
                    raise AssertionError(
                        "%s reaches for %r, which is not an inventory target"
                        % (where, target))
        else:
            if item["trigger"].strip():
                raise AssertionError(
                    "%s discloses unavailability but still has a trigger" % where)
            if item["capability"]:
                raise AssertionError(
                    "%s discloses unavailability but claims a capability" % where)
            reason = item["disclosure"].strip()
            if not reason:
                raise AssertionError("%s is disabled with no readable reason" % where)
            if len(reason) > DISCLOSURE_MAX:
                raise AssertionError(
                    "%s reason is not short (%d chars): %r"
                    % (where, len(reason), reason))

    return menus


def _replace_once(text, old, new):
    if text.count(old) != 1:
        raise AssertionError("negative control needle is not unique: %r" % old)
    mutated = text.replace(old, new, 1)
    if mutated == text:
        raise AssertionError("negative control mutated nothing: %r" % old)
    return mutated


class ClassicMenuActionTests(unittest.TestCase):
    def setUp(self):
        self.text = POPUP_SET.read_text(encoding="utf-8")
        self.menus = check_menus(self.text)

    def test_six_approved_menus_are_enumerated_in_order(self):
        self.assertEqual([menu["title"] for menu in self.menus],
                         list(MENU_TITLES))
        for menu in self.menus:
            with self.subTest(menu=menu["title"]):
                self.assertTrue(menu["items"])

    def test_parser_accounts_for_every_declared_item(self):
        parsed = [item for menu in self.menus for item in menu["items"]]
        self.assertEqual(len(parsed), ITEMS_TOTAL)
        self.assertEqual(len(parsed), len(ITEM_DECL_RE.findall(self.text)))
        self.assertEqual(len(set(item["objectName"] for item in parsed)),
                         ITEMS_TOTAL)

    def test_every_item_is_mapped_to_acts_or_discloses(self):
        for menu in self.menus:
            for item in menu["items"]:
                with self.subTest(item=item["objectName"]):
                    self.assertIn(item["outcome"], OUTCOMES)

    def test_no_item_is_left_unmapped(self):
        outcomes = {(item["menu"], item["objectName"]): item["outcome"]
                    for menu in self.menus for item in menu["items"]}
        self.assertEqual(len(outcomes), ITEMS_TOTAL)
        for key, outcome in outcomes.items():
            with self.subTest(menu=key[0], item=key[1]):
                self.assertIn(outcome, OUTCOMES)

    def test_discloses_items_state_a_short_readable_reason(self):
        for menu in self.menus:
            for item in menu["items"]:
                if item["outcome"] != "discloses":
                    continue
                with self.subTest(item=item["objectName"]):
                    reason = item["disclosure"].strip()
                    self.assertTrue(reason)
                    self.assertLessEqual(len(reason), DISCLOSURE_MAX)
                    self.assertEqual(reason, reason.strip())
                    self.assertNotIn("\n", reason)

    def test_discloses_items_have_no_trigger_and_no_capability(self):
        for menu in self.menus:
            for item in menu["items"]:
                if item["outcome"] != "discloses":
                    continue
                with self.subTest(item=item["objectName"]):
                    self.assertEqual(item["trigger"].strip(), "")
                    self.assertEqual(item["capability"], "")

    def test_disabled_entries_render_their_reason(self):
        # The shared component, not each entry, is responsible for both the
        # disabled state and the readable reason: a DISCLOSES entry cannot
        # become a silent no-op by forgetting one line.
        self.assertIn('enabled: outcome === "acts" && available', self.text)
        self.assertIn("visible: !premiumItem.enabled "
                      "&& premiumItem.disclosure.length > 0", self.text)
        self.assertIn("text: premiumItem.disclosure", self.text)
        self.assertIn("implicitHeight: premiumItemContent.implicitHeight", self.text)
        self.assertIn("premiumItemDisclosure.implicitHeight", self.text)

    def test_acts_items_declare_a_known_capability(self):
        for menu in self.menus:
            for item in menu["items"]:
                if item["outcome"] != "acts":
                    continue
                with self.subTest(item=item["objectName"]):
                    self.assertIn(item["capability"], CAPABILITIES)

    def test_acts_trigger_really_invokes_the_declared_capability(self):
        for menu in self.menus:
            for item in menu["items"]:
                if item["outcome"] != "acts":
                    continue
                with self.subTest(item=item["objectName"]):
                    trigger = item["trigger"]
                    self.assertTrue(trigger.strip())
                    self.assertTrue(
                        any(token in trigger
                            for token in CAPABILITIES[item["capability"]]),
                        "%s does not perform %s" % (item["objectName"],
                                                    item["capability"]))

    def test_no_acts_target_is_missing_from_the_inventory(self):
        for menu in self.menus:
            for item in menu["items"]:
                if item["outcome"] != "acts":
                    continue
                for target in TARGET_RE.findall(item["trigger"]):
                    with self.subTest(item=item["objectName"], target=target):
                        self.assertTrue(
                            any(target == known
                                or target.startswith(known + ".")
                                for known in ACTION_TARGETS),
                            "%s reaches for unknown target %s"
                            % (item["objectName"], target))

    def test_every_inventory_capability_is_actually_used(self):
        used = set()
        for menu in self.menus:
            for item in menu["items"]:
                if item["outcome"] == "acts":
                    used.add(item["capability"])
        self.assertEqual(used, set(CAPABILITIES))

    def test_no_acts_item_is_statically_disabled(self):
        for menu in self.menus:
            for item in menu["items"]:
                if item["outcome"] != "acts":
                    continue
                with self.subTest(item=item["objectName"]):
                    self.assertFalse(item["disabled"])

    def test_item_order_labels_and_shortcuts_are_preserved(self):
        expected = [
            ("File", "canopyMenuFileOpen"),
            ("File", "canopyMenuFileClose"),
            ("File", "canopyMenuFileHome"),
            ("Edit", "canopyMenuEditFind"),
            ("Edit", "canopyMenuEditClear"),
            ("View", "canopyMenuViewToggle"),
            ("View", "canopyMenuViewFocusSearch"),
            ("View", "canopyMenuViewPath"),
            ("Go", "canopyMenuGoBack"),
            ("Go", "canopyMenuGoUp"),
            ("Go", "canopyMenuGoHome"),
            ("Window", "canopyMenuWindowFiles"),
            ("Window", "canopyMenuWindowClose"),
            ("Help", "canopyMenuHelpApplications"),
            ("Help", "canopyMenuHelpAbout"),
        ]
        actual = [(item["menu"], item["objectName"])
                  for menu in self.menus for item in menu["items"]]
        self.assertEqual(actual, expected)
        # The four approved separators stay where they were.
        self.assertEqual(self.text.count("MenuSeparator {}"), 4)

    def test_new_unclassified_item_is_rejected(self):
        hostile = _replace_once(
            self.text,
            '        id: fileMenu\n        objectName: "canopyMenuFile"\n'
            '        title: "File"\n',
            '        id: fileMenu\n        objectName: "canopyMenuFile"\n'
            '        title: "File"\n        PremiumMenuItem {\n'
            '            objectName: "canopyMenuFileNew"\n'
            '            text: "New"\n'
            '            onTriggered: shellMenus.filesWindow.visible = true\n'
            "        }\n")
        with self.assertRaises(AssertionError) as raised:
            check_menus(hostile)
        self.assertIn("unclassified", str(raised.exception))

    def test_unknown_outcome_value_is_rejected(self):
        hostile = _replace_once(
            self.text,
            'outcome: "discloses"\n            disclosure: "Status only',
            'outcome: "maybe"\n            disclosure: "Status only')
        with self.assertRaises(AssertionError) as raised:
            check_menus(hostile)
        self.assertIn("unclassified", str(raised.exception))

    def test_missing_disclosure_reason_is_rejected(self):
        hostile = _replace_once(
            self.text,
            '            disclosure: "The search field cannot take focus from a menu"\n'
            '            text: "Find"',
            '            text: "Find"')
        with self.assertRaises(AssertionError) as raised:
            check_menus(hostile)
        self.assertIn("no readable reason", str(raised.exception))

    def test_unknown_capability_is_rejected(self):
        hostile = _replace_once(self.text, 'capability: "files.back"',
                                'capability: "files.jump"')
        with self.assertRaises(AssertionError) as raised:
            check_menus(hostile)
        self.assertIn("not in the inventory", str(raised.exception))

    def test_capability_that_the_trigger_does_not_perform_is_rejected(self):
        hostile = _replace_once(self.text, 'capability: "files.up"',
                                'capability: "files.back"')
        with self.assertRaises(AssertionError) as raised:
            check_menus(hostile)
        self.assertIn("never performs", str(raised.exception))

    def test_acts_item_without_trigger_is_rejected(self):
        hostile = _replace_once(
            self.text,
            "            onTriggered: shellMenus.filesWindow.goUp()\n", "")
        with self.assertRaises(AssertionError) as raised:
            check_menus(hostile)
        self.assertIn("no trigger", str(raised.exception))

    def test_discloses_item_with_a_trigger_is_rejected(self):
        hostile = _replace_once(
            self.text,
            '            disclosure: "Status only, showing the open folder"\n',
            '            disclosure: "Status only, showing the open folder"\n'
            "            onTriggered: shellMenus.filesWindow.navigate("
            "shellMenus.homePath)\n")
        with self.assertRaises(AssertionError) as raised:
            check_menus(hostile)
        self.assertIn("still has a trigger", str(raised.exception))

    def test_statically_disabled_acts_item_is_rejected(self):
        hostile = _replace_once(
            self.text,
            "            capability: \"shell.about\"\n",
            "            capability: \"shell.about\"\n            enabled: false\n")
        with self.assertRaises(AssertionError) as raised:
            check_menus(hostile)
        self.assertIn("statically disabled", str(raised.exception))

    def test_disclosure_line_cannot_be_dropped_from_the_component(self):
        hostile = _replace_once(
            self.text,
            "visible: !premiumItem.enabled && premiumItem.disclosure.length > 0",
            "visible: false")
        with self.assertRaises(AssertionError) as raised:
            check_menus(hostile)
        self.assertIn("contract", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
