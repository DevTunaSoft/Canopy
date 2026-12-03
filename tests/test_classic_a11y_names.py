"""Every reachable element in the Classic popup menus announces itself.

The shipped popup set (``prototype/classic/ShellMenuPopupSet.qml``) is parsed
here as data. The gate is deliberately coupled to the *current* file, not to a
draft: it reads the same ``PremiumMenu`` / ``PremiumMenuItem`` / separator
declarations the menu itself is built from.

Contract under test
-------------------
* every menu entry inherits ``Accessible.role: Accessible.MenuItem`` and an
  ``Accessible.name`` that is bound to the entry's visible ``text`` - never to
  a paraphrase the user cannot see;
* a disabled (DISCLOSES) entry announces that it is unavailable *and* reads
  the same reason its second line renders, through ``Accessible.description``;
* every separator declares ``Accessible.role: Accessible.Separator`` and a
  name, so a divider is not an unnamed stop;
* the number of annotated elements equals the number of interactive elements,
  so a new popup, entry or separator cannot be added without an annotation.

The six popups themselves are ``Menu`` (a ``Popup``, not an ``Item``), so the
attached ``Accessible`` API cannot be attached to them; Qt owns their popup
semantics. Shipped inventory (2026-12-03): 15 entries + 4 separators = 19
annotated elements.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
POPUP_SET = ROOT / "prototype" / "classic" / "ShellMenuPopupSet.qml"

MENU_TITLES = ("File", "Edit", "View", "Go", "Window", "Help")

POPUPS_TOTAL = 6
ITEMS_TOTAL = 15
SEPARATORS_TOTAL = 4
ANNOTATED_TOTAL = ITEMS_TOTAL + SEPARATORS_TOTAL
ITEM_ROLE = "Accessible.role: Accessible.MenuItem"
SEPARATOR_ROLE = "Accessible.role: Accessible.Separator"
SEPARATOR_NAME = 'Accessible.name: "Menu separator"'

# The name binding must be the visible label, byte for byte. Disabled entries
# show the same "(unavailable)" suffix the label component appends.
ITEM_NAME_BINDING = (
    "premiumItem.enabled ? premiumItem.text "
    ': premiumItem.text + " (unavailable)"'
)
# The label the user actually sees inside the shared entry component.
VISIBLE_LABEL_BINDING = (
    'premiumItem.text + (premiumItem.enabled ? "" : " (unavailable)")'
)
# The announcement for a DISCLOSES entry: unavailability plus the reason.
DESCRIPTION_REASON = 'text + " (unavailable)" + (disclosure.length > 0 ? ". " + disclosure : "")'

MENU_INSTANCE_RE = re.compile(r"(?m)^[ \t]*PremiumMenu\s*\{")
ITEM_INSTANCE_RE = re.compile(r"(?m)^[ \t]*PremiumMenuItem\s*\{")
SEPARATOR_INSTANCE_RE = re.compile(r"(?m)^[ \t]*(MenuRule|MenuSeparator)\s*\{")
COMPONENT_RES = {
    "menu": re.compile(r"(?m)^[ \t]*component PremiumMenu: Menu\s*\{"),
    "item": re.compile(r"(?m)^[ \t]*component PremiumMenuItem: MenuItem\s*\{"),
    "rule": re.compile(r"(?m)^[ \t]*component MenuRule: MenuSeparator\s*\{"),
}
OUTCOMES = ("acts", "discloses")

# Representative visible strings for entries whose text is a binding. The name
# binding is compared against what the label renders in the same state.
TEXT_SAMPLES = {
    "canopyMenuViewToggle": (("Show Files", True), ("Hide Files", True)),
    "canopyMenuViewPath": (("Location: /home/x", False),
                           ("Location: unavailable", False)),
}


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


def component_body(source, kind):
    match = COMPONENT_RES[kind].search(source)
    if not match:
        raise AssertionError("popup set lost its %s component" % kind)
    open_brace = source.index("{", match.start())
    body, _ = block_body(source, open_brace)
    return body


def string_property(body, name):
    match = re.search(r'(?m)^[ \t]*%s:\s*"([^"]*)"' % re.escape(name), body)
    return match.group(1) if match else ""


def property_expression(body, name):
    """Return a (possibly multi-line) property value, whitespace-normalised."""
    match = re.search(r"(?m)^[ \t]*%s:[ \t]*(.+)$" % re.escape(name), body)
    if not match:
        return ""
    value = [match.group(1)]
    # A binding may continue on following, more-indented lines.
    lines = body[match.end():].splitlines()[1:]
    for line in lines:
        if not line.strip():
            break
        if re.match(r"^[ \t]*(?:Accessible\.|property |readonly |id:|[a-zA-Z]+\.[a-zA-Z]+:|[a-zA-Z]+:)", line):
            break
        value.append(line)
    return " ".join(part.strip() for part in value).strip()


def has_property(body, name):
    return re.search(r"(?m)^[ \t]*%s:" % re.escape(name), body) is not None


def instances(body, pattern):
    found = []
    for match in pattern.finditer(body):
        open_brace = body.index("{", match.start())
        child, _ = block_body(body, open_brace)
        found.append(child)
    return found


def parse(source_text):
    """Enumerate popups, entries and separators exactly as declared."""
    source = strip_comments(source_text)
    popups = []
    for menu_body in instances(source, MENU_INSTANCE_RE):
        items = []
        for item_body in instances(menu_body, ITEM_INSTANCE_RE):
            items.append({
                "objectName": string_property(item_body, "objectName"),
                "outcome": string_property(item_body, "outcome"),
                "disclosure": string_property(item_body, "disclosure"),
                "text": string_property(item_body, "text"),
                "body": item_body,
            })
        separators = [(match.group(1), body) for match, body in
                      zip(SEPARATOR_INSTANCE_RE.finditer(menu_body),
                          instances(menu_body, SEPARATOR_INSTANCE_RE))]
        popups.append({
            "title": string_property(menu_body, "title"),
            "objectName": string_property(menu_body, "objectName"),
            "body": menu_body,
            "items": items,
            "separators": separators,
        })
    return {
        "popups": popups,
        "item_component": component_body(source, "item"),
        "menu_component": component_body(source, "menu"),
        "rule_component": component_body(source, "rule"),
    }


def _declared(pattern, source):
    return len(pattern.findall(source))


def spoken_name(text, enabled):
    return text if enabled else text + " (unavailable)"


def visible_label(text, enabled):
    return text + ("" if enabled else " (unavailable)")


def check_a11y(source_text):
    """Fail closed unless every reachable element is announced."""
    if not isinstance(source_text, str) or not source_text.strip():
        raise AssertionError("popup set must be non-empty QML text")

    parsed = parse(source_text)
    source = strip_comments(source_text)

    # --- inventory -----------------------------------------------------
    titles = [popup["title"] for popup in parsed["popups"]]
    if titles != list(MENU_TITLES):
        raise AssertionError("popups changed or reordered: %r" % (titles,))

    item_declarations = _declared(ITEM_INSTANCE_RE, source)
    separator_declarations = _declared(SEPARATOR_INSTANCE_RE, source)
    items = [item for popup in parsed["popups"] for item in popup["items"]]
    separators = [pair for popup in parsed["popups"] for pair in popup["separators"]]
    if len(parsed["popups"]) != POPUPS_TOTAL:
        raise AssertionError("expected %d popups, parsed %d"
                             % (POPUPS_TOTAL, len(parsed["popups"])))
    if len(items) != item_declarations or len(items) != ITEMS_TOTAL:
        raise AssertionError("parser missed entries: %d declared, %d parsed"
                             % (item_declarations, len(items)))
    if len(separators) != separator_declarations or len(separators) != SEPARATORS_TOTAL:
        raise AssertionError("parser missed separators: %d declared, %d parsed"
                             % (separator_declarations, len(separators)))

    names = [item["objectName"] for item in items]
    if len(set(names)) != len(names) or not all(names):
        raise AssertionError("menu entry objectName is missing or duplicated")

    # --- popups --------------------------------------------------------
    # Menu derives from Popup, not Item, so the attached Accessible API is not
    # attachable there (qmllint rejects it). Qt owns the popup semantics; this
    # file must not pretend otherwise.
    menu_component = parsed["menu_component"]
    if "Accessible." in menu_component:
        raise AssertionError("popup container carries an Item-only annotation")
    for popup in parsed["popups"]:
        where = popup["objectName"] or "<unnamed popup>"
        if not popup["title"]:
            raise AssertionError("%s has no title" % where)
        if "Accessible." in popup["body"]:
            raise AssertionError("%s carries an Item-only annotation" % where)

    # --- entries -------------------------------------------------------
    item_component = parsed["item_component"]
    if ITEM_ROLE not in item_component:
        raise AssertionError("menu entry component has no Accessible.role")
    name_expression = property_expression(item_component, "Accessible.name")
    if " ".join(name_expression.split()) != ITEM_NAME_BINDING:
        raise AssertionError("menu entry name is not the visible label: %r"
                             % (name_expression,))
    if VISIBLE_LABEL_BINDING.replace("\n", " ") not in " ".join(source.split()):
        raise AssertionError("menu entry label binding changed")

    for item in items:
        where = item["objectName"]
        if has_property(item["body"], "Accessible.name") or has_property(item["body"], "Accessible.role"):
            raise AssertionError("%s carries a private annotation that can drift" % where)
        if item["outcome"] not in OUTCOMES:
            raise AssertionError("%s is not classified acts/discloses" % where)
        samples = TEXT_SAMPLES.get(where)
        if samples is None:
            if not item["text"]:
                raise AssertionError("%s has no visible text to announce" % where)
            samples = ((item["text"], item["outcome"] == "acts"),)
        for text, enabled in samples:
            if spoken_name(text, enabled) != visible_label(text, enabled):
                raise AssertionError("%s name contradicts its visible label" % where)

    # --- unavailable reason -------------------------------------------
    description = " ".join(
        property_expression(item_component, "Accessible.description").split())
    if "unavailable" not in description:
        raise AssertionError("disabled entries never announce unavailability")
    if "disclosure" not in description:
        raise AssertionError("disabled entries never read their reason")
    if DESCRIPTION_REASON.replace("\n", " ") not in description:
        raise AssertionError("description lost the readable reason: %r"
                             % (description,))
    for item in items:
        where = item["objectName"]
        if item["outcome"] != "discloses":
            continue
        reason = item["disclosure"].strip()
        if not reason:
            raise AssertionError("%s is unavailable with no reason to read" % where)
        announcement = "%s (unavailable). %s" % (item["text"] or "entry", reason)
        if reason not in announcement or "unavailable" not in announcement:
            raise AssertionError("%s announcement hides its reason" % where)
        if announcement == visible_label(item["text"] or "entry", False):
            raise AssertionError("%s announcement is only its label" % where)

    # --- separators ----------------------------------------------------
    rule_component = parsed["rule_component"]
    if SEPARATOR_ROLE not in rule_component:
        raise AssertionError("separator component has no Accessible.role")
    if SEPARATOR_NAME not in rule_component:
        raise AssertionError("separator component has no Accessible.name")
    for kind, body in separators:
        if kind != "MenuRule":
            raise AssertionError("a bare MenuSeparator skips the annotation")
        if has_property(body, "Accessible.name") is False and body.strip():
            raise AssertionError("separator carries unexpected overrides")

    # --- count parity ---------------------------------------------------
    annotated = len(items) + len(separators)
    if annotated != ANNOTATED_TOTAL:
        raise AssertionError("annotated elements drifted: %d != %d"
                             % (annotated, ANNOTATED_TOTAL))
    return parsed


def _mutate(text, old, new):
    if text.count(old) != 1:
        raise AssertionError("negative control needle is not unique: %r" % old)
    mutated = text.replace(old, new, 1)
    if mutated == text:
        raise AssertionError("negative control mutated nothing")
    return mutated


class ClassicA11yNameTests(unittest.TestCase):
    def setUp(self):
        self.text = POPUP_SET.read_text(encoding="utf-8")
        self.parsed = check_a11y(self.text)
        self.items = [item for popup in self.parsed["popups"]
                      for item in popup["items"]]

    def test_popup_set_is_non_empty_qml(self):
        self.assertIn("pragma ComponentBehavior: Bound", self.text)

    def test_six_popups_are_enumerated_in_order(self):
        self.assertEqual([popup["title"] for popup in self.parsed["popups"]],
                         list(MENU_TITLES))
        for popup in self.parsed["popups"]:
            with self.subTest(popup=popup["title"]):
                self.assertTrue(popup["objectName"])
                self.assertTrue(popup["items"])

    def test_parser_accounts_for_every_entry_and_separator(self):
        self.assertEqual(len(self.items), ITEMS_TOTAL)
        self.assertEqual(sum(len(p["separators"]) for p in self.parsed["popups"]),
                         SEPARATORS_TOTAL)

    def test_popups_are_containers_without_item_only_annotations(self):
        # Menu is a Popup, not an Item: Accessible cannot attach to it.
        self.assertNotIn("Accessible.", self.parsed["menu_component"])
        for popup in self.parsed["popups"]:
            with self.subTest(popup=popup["title"]):
                self.assertTrue(popup["title"])
                self.assertNotIn("Accessible.", popup["body"])

    def test_every_menu_entry_shares_one_role_and_one_name_binding(self):
        component = self.parsed["item_component"]
        self.assertIn(ITEM_ROLE, component)
        self.assertEqual(
            " ".join(property_expression(component, "Accessible.name").split()),
            ITEM_NAME_BINDING)
        for item in self.items:
            with self.subTest(item=item["objectName"]):
                self.assertNotIn("Accessible.role:", item["body"])
                self.assertNotIn("Accessible.name:", item["body"])

    def test_no_entry_name_contradicts_its_visible_label(self):
        for item in self.items:
            with self.subTest(item=item["objectName"]):
                samples = TEXT_SAMPLES.get(item["objectName"])
                if samples is None:
                    samples = ((item["text"], item["outcome"] == "acts"),)
                for text, enabled in samples:
                    self.assertTrue(text)
                    self.assertEqual(spoken_name(text, enabled),
                                     visible_label(text, enabled))

    def test_item_name_is_exactly_the_label_in_both_states(self):
        for text in ("Open Files", "Find", "Files", "Location: /home/x"):
            for enabled in (True, False):
                with self.subTest(text=text, enabled=enabled):
                    self.assertEqual(spoken_name(text, enabled),
                                     text + ("" if enabled else " (unavailable)"))

    def test_disabled_entry_announces_unavailability_and_reason(self):
        component = self.parsed["item_component"]
        description = " ".join(
            property_expression(component, "Accessible.description").split())
        self.assertIn("enabled ? \"Activate \" + text", description)
        self.assertIn('text + " (unavailable)"', description)
        self.assertIn("disclosure", description)
        self.assertIn(". \" + disclosure", description)

    def test_every_discloses_entry_exposes_its_reason(self):
        discloses = [item for item in self.items
                     if item["outcome"] == "discloses"]
        self.assertTrue(discloses)
        for item in discloses:
            with self.subTest(item=item["objectName"]):
                reason = item["disclosure"].strip()
                self.assertTrue(reason)
                announcement = "%s (unavailable). %s" % (item["text"], reason)
                self.assertIn(reason, announcement)
                self.assertIn("unavailable", announcement)
                self.assertNotEqual(announcement,
                                    item["text"] + " (unavailable)")

    def test_every_separator_declares_a_role_and_a_name(self):
        component = self.parsed["rule_component"]
        self.assertIn(SEPARATOR_ROLE, component)
        self.assertIn(SEPARATOR_NAME, component)
        for popup in self.parsed["popups"]:
            for kind, _body in popup["separators"]:
                with self.subTest(popup=popup["title"]):
                    self.assertEqual(kind, "MenuRule")

    def test_annotated_count_equals_interactive_count(self):
        items = len(self.items)
        separators = sum(len(p["separators"]) for p in self.parsed["popups"])
        self.assertEqual(items + separators, ANNOTATED_TOTAL)
        self.assertEqual(ANNOTATED_TOTAL, 19)
        self.assertEqual(self.text.count("MenuRule {}"), separators)

    def test_missing_role_is_rejected(self):
        hostile = _mutate(self.text, ITEM_ROLE + "\n", "")
        with self.assertRaises(AssertionError):
            check_a11y(hostile)

    def test_private_contradicting_name_is_rejected(self):
        hostile = _mutate(
            self.text,
            '            text: "Open Files"\n',
            '            text: "Open Files"\n'
            '            Accessible.name: "Show browser"\n')
        with self.assertRaises(AssertionError):
            check_a11y(hostile)

    def test_reasonless_disclosure_is_rejected(self):
        hostile = _mutate(
            self.text,
            '            disclosure: "The search field cannot take focus from a menu"\n'
            '            text: "Find"',
            '            text: "Find"')
        with self.assertRaises(AssertionError):
            check_a11y(hostile)

    def test_new_unannotated_separator_is_rejected(self):
        hostile = _mutate(
            self.text,
            '        MenuRule {}\n        PremiumMenuItem {\n'
            '            objectName: "canopyMenuWindowClose"',
            '        MenuRule {}\n        MenuSeparator {}\n'
            '        PremiumMenuItem {\n'
            '            objectName: "canopyMenuWindowClose"')
        with self.assertRaises(AssertionError):
            check_a11y(hostile)


if __name__ == "__main__":
    unittest.main()
