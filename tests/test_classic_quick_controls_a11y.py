"""Every element in the Classic quick controls still announces itself, once.

The shipped panel (``prototype/classic/QuickControlsOverlay.qml``) is parsed
here as data. The gate is coupled to the file in the tree, never to a draft.

Contract under test
-------------------
* the row delegate announces its title once (``<title> quick control``) and
  does not swallow, repeat or paraphrase the labels inside it;
* the state badge announces ``<badge> — <title>`` and carries the bounded
  detail of the same state through ``Accessible.description``;
* the status sentence is announced by exactly one node, from
  ``quickControls.statusFor(modelData)``, and never appears a second time in
  the row's own name;
* the control disclosure reaches exactly two places — the disclosure line and
  the control button's ``Accessible.description`` — and no row status line may
  ever equal a control disclosure (the inverted form of the sentence #982
  pinned; see below);
* the Settings button announces the open-settings sentence and the control
  button announces its visible ``text`` byte for byte;
* the live status message keeps ``Accessible.AlertMessage``, its text as the
  name, ``ignored`` while empty, and the announce-once block;
* the panel keeps one focus owner: ``focus: opened``, Escape closes it, the
  shared tab walk requires visible + enabled + ``activeFocusOnTab``, and the
  Settings button precedes the control button inside a row;
* decorative rectangles stay silent: no ``Accessible.name``/``role`` on the
  scrim, the pointer target, the card shadows or the button parts, and the
  message is ignored while it has no text.

Why this file is not #982
--------------------------
#982 pinned the sentence ``Unavailable — no host control interface`` as the
row's status line and called that the contract. That was wrong, not merely
stale: it froze a row describing a denied *control* as if it described the
host's *status*, which is the contradiction #1012 removed. The row may state
what the host observed (or why no status exists) and the denial belongs to the
control; this file asserts that separation instead of the old string.

#982 also asserted an accessibility redesign the panel never shipped: a
``Accessible.Grouping`` row aggregating title + badge + sentence, ignored row
labels, ``Accessible.Button`` on both buttons, and twelve ignored decorative
nodes. The shipped panel announces the row title and lets each label announce
itself; this file freezes that model and rejects the aggregation (see
``test_row_does_not_aggregate_its_children``).

On a base whose overlay still routes the control disclosure into the row
status line (before #1012), the five ``read-only`` cases below are recorded as
expected skips: the panel genuinely does not provide the subject split yet, so
asserting it would only fail for the reason #1012 exists. They run and must
pass on any overlay that paints ``stateReadOnly``.

This gate is STATIC / SYNTHETIC. It reads checked-in QML, never compiles Qt,
never starts a session and never claims a screen reader, AT-SPI or Mint result.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "prototype" / "classic" / "QuickControlsOverlay.qml"

DOMAINS = ("network", "audio", "power", "session")
DENIAL = "Unavailable — no host control interface"
READ_ONLY_MARKER = "Read-only"

ROW_NAME = 'quickControls.titleFor(modelData) + " quick control"'
BADGE_NAME = 'text + " — " + quickControls.titleFor(modelData)'
BADGE_DESCRIPTION = "quickControls.stateDetailFor(modelData)"
STATUS_TEXT = "quickControls.statusFor(modelData)"
DISCLOSURE_TEXT = "quickControls.disclosureFor(modelData)"
SETTINGS_NAME = '"Open " + quickControls.titleFor(modelData) + " settings"'
CONTROL_TEXT = 'quickControls.titleFor(modelData) + " control"'
CONTROL_DESCRIPTION = "quickControls.disclosureFor(modelData)"

ALLOWED_ATTACHED = {"role", "name", "description", "ignored"}

DOMAIN_RE = re.compile(r"readonly property var domains:\s*\[([^\]]*)\]")
DELEGATE_RE = re.compile(r"(?m)^[ \t]*delegate:\s*Rectangle\s*\{")
LABEL_RE = re.compile(r"(?m)^[ \t]*Label\s*\{")
BUTTON_RE = re.compile(r"(?m)^[ \t]*Button\s*\{")
ATTACHED_RE = re.compile(r"Accessible\.([a-zA-Z]+)\s*:")
MESSAGE_OBJECT = 'objectName: "canopyQuickControlsMessage"'


def overlay_text() -> str:
    # Normalise newlines: the needles below are LF, and a Windows checkout with
    # autocrlf must not turn every negative control into a missing needle.
    return (OVERLAY.read_text(encoding="utf-8")
            .replace("\r\n", "\n").replace("\r", "\n"))


def strip_comments(text: str) -> str:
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


def block_body(text: str, open_brace: int):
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


def block_containing(source: str, needle: str) -> str:
    index = source.index(needle)
    open_brace = source.rfind("{", 0, index)
    if open_brace < 0:
        raise AssertionError("no block around %r" % needle)
    body, _ = block_body(source, open_brace)
    return body


def instances(body: str, pattern):
    found = []
    for match in pattern.finditer(body):
        open_brace = body.index("{", match.start())
        child, _ = block_body(body, open_brace)
        found.append(child)
    return found


def sub_block(body: str, key: str, kind: str = "Rectangle") -> str:
    match = re.search(r"(?m)^[ \t]*%s:\s*%s\s*\{" % (re.escape(key), kind), body)
    if not match:
        raise AssertionError("%s block missing" % key)
    open_brace = body.index("{", match.start())
    child, _ = block_body(body, open_brace)
    return child


def string_property(body: str, name: str) -> str:
    match = re.search(r'(?m)^[ \t]*%s:\s*"([^"]*)"' % re.escape(name), body)
    return match.group(1) if match else ""


def property_expression(body: str, name: str) -> str:
    """Return a (possibly multi-line) property value, whitespace-normalised."""
    lines = body.splitlines()
    for index, line in enumerate(lines):
        match = re.match(r"^([ \t]*)%s:[ \t]*(.*)$" % re.escape(name), line)
        if not match:
            continue
        indent = len(match.group(1))
        parts = [match.group(2)]
        for following in lines[index + 1:]:
            stripped = following.strip()
            if not stripped:
                break
            if re.match(r"^[A-Za-z_][\w.]*\s*:", stripped) or stripped[0] in "{}":
                break
            deeper = len(following) - len(following.lstrip())
            if deeper > indent or stripped[0] in "+?:&|.":
                parts.append(stripped)
            else:
                break
        return " ".join(part for part in parts if part).strip()
    return ""


def compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def own_properties(body: str) -> str:
    """The properties a container declares itself, before its first child."""
    match = re.search(r"(?m)^[ \t]*(?:[A-Z][A-Za-z]*|[\w.]+)\s*\{\s*$", body)
    return body[:match.start()] if match else body


def function_body(source: str, name: str) -> str:
    match = re.search(r"function\s+%s\s*\([^)]*\)\s*\{" % re.escape(name), source)
    if match is None:
        raise AssertionError("missing QML function: " + name)
    body, _ = block_body(source, source.index("{", match.start()))
    return body


def has_function(source: str, name: str) -> bool:
    return re.search(r"function\s+%s\s*\(" % re.escape(name), source) is not None


def switch_values(body: str):
    return re.findall(r'case\s+"[^"]*":\s*return\s+"([^"]*)"', body)


def returned_literals(body: str):
    return re.findall(r'return\s+"([^"]*)"', body)


def disclosure_values(source: str):
    """Every sentence a control disclosure can paint."""
    values = switch_values(function_body(source, "disclosureForReason"))
    if has_function(source, "defaultControlDisclosure"):
        values += returned_literals(function_body(source, "defaultControlDisclosure"))
    return [value for value in values if value]


def status_sentence_literals(source: str):
    """Every fixed sentence a row status line can paint."""
    literals = returned_literals(function_body(source, "sentenceFor"))
    for name in ("statusSourceSentence", "unreportedStatusFor"):
        if has_function(source, name):
            literals += returned_literals(function_body(source, name))
    return literals


def splits_subjects(source: str) -> bool:
    return has_function(source, "statusSourceSentence")


def check_status_disclosure_separation(source: str) -> None:
    """No row status line may paint a control disclosure.

    On a panel that splits the two subjects (#1012) the row may not reach the
    disclosure function at all. On the older panel the only permitted path is a
    fallback for a row that holds no observation, and it must stay behind the
    observation guard, so an observed row still never paints the denial.
    """
    disclosures = disclosure_values(source)
    if DENIAL not in disclosures:
        raise AssertionError("the control disclosure table lost its denial")
    for literal in status_sentence_literals(source):
        if literal in disclosures:
            raise AssertionError("a row status line equals a control disclosure: %r"
                                 % (literal,))
    sentence = function_body(source, "sentenceFor")
    if "disclosureFor(" in sentence:
        if splits_subjects(source):
            raise AssertionError("a split panel still routes the disclosure "
                                 "into the row status line")
        guard = "if (view.observed === true)"
        if guard not in sentence \
                or sentence.index(guard) > sentence.index("return disclosureFor(domain)"):
            raise AssertionError("the disclosure fallback is not behind the "
                                 "observation guard")
    if "disclosureFor(" in function_body(source, "statusFor"):
        raise AssertionError("statusFor routes the control disclosure into the row")


def parse(source_text: str) -> dict:
    if not isinstance(source_text, str) or not source_text.strip():
        raise AssertionError("overlay must be non-empty QML text")
    source = strip_comments(source_text)

    domain_match = DOMAIN_RE.search(source)
    if not domain_match:
        raise AssertionError("overlay lost its domain inventory")
    domains = tuple(re.findall(r'"([^"]+)"', domain_match.group(1)))

    delegate_match = DELEGATE_RE.search(source)
    if not delegate_match:
        raise AssertionError("overlay lost its row delegate")
    delegate, _ = block_body(source, source.index("{", delegate_match.start()))

    labels = instances(delegate, LABEL_RE)
    buttons = []
    for button in instances(delegate, BUTTON_RE):
        buttons.append({
            "body": button,
            "role": property_expression(button, "Accessible.role"),
            "name": property_expression(button, "Accessible.name"),
            "description": property_expression(button, "Accessible.description"),
            "text": property_expression(button, "text"),
            "literal_text": string_property(button, "text"),
            "object_name": string_property(button, "objectName"),
            "background": sub_block(button, "background", "Rectangle"),
            "content": sub_block(button, "contentItem", "Label"),
        })

    labels_by_object = {}
    for label in labels:
        name = string_property(label, "objectName")
        if name:
            labels_by_object[name] = label

    own = own_properties(delegate)

    return {
        "text": source_text,
        "source": source,
        "domains": domains,
        "delegate": delegate,
        "labels": labels,
        "labels_by_object": labels_by_object,
        "buttons": buttons,
        "row_name": property_expression(own, "Accessible.name"),
        "row_role": property_expression(own, "Accessible.role"),
        "row_description": property_expression(own, "Accessible.description"),
        "message": block_containing(source, MESSAGE_OBJECT),
        "splits_subjects": splits_subjects(source),
    }


def check_a11y(source_text: str) -> dict:
    """Fail closed unless the panel still announces what it paints, once."""
    parsed = parse(source_text)
    source = parsed["source"]

    # --- inventory ------------------------------------------------------
    if parsed["domains"] != DOMAINS:
        raise AssertionError("domains changed or reordered: %r"
                             % (parsed["domains"],))

    # --- row ------------------------------------------------------------
    if compact(parsed["row_name"]) != compact(ROW_NAME):
        raise AssertionError("row name is not the title plus its kind: %r"
                             % (parsed["row_name"],))
    if parsed["row_description"]:
        raise AssertionError("row carries a second sentence through description")
    for leaked in ("statusFor", "stateLabel", "disclosureFor", "stateDetailFor"):
        if leaked in parsed["row_name"]:
            raise AssertionError("row aggregates its children (%s)" % leaked)

    labels = parsed["labels_by_object"]
    badge = labels.get("canopyQuickState", "")
    status = labels.get("canopyQuickStatus", "")
    disclosure = labels.get("canopyQuickDisclosure", "")
    if not badge or not status or not disclosure:
        raise AssertionError("a row text node is missing")

    # --- badge ----------------------------------------------------------
    if compact(property_expression(badge, "Accessible.name")) != compact(BADGE_NAME):
        raise AssertionError("badge does not announce its state and title")
    if compact(property_expression(badge, "Accessible.description")) \
            != compact(BADGE_DESCRIPTION):
        raise AssertionError("badge description is not the bounded detail")
    if not compact(property_expression(badge, "Accessible.name")).startswith("text+"):
        raise AssertionError("badge name does not start from the visible state")

    # --- status line ----------------------------------------------------
    if compact(property_expression(status, "text")) != compact(STATUS_TEXT):
        raise AssertionError("status line is not statusFor(modelData)")
    if property_expression(status, "Accessible.name") \
            or property_expression(status, "Accessible.description"):
        raise AssertionError("status line announces its text a second time")

    # --- disclosure -----------------------------------------------------
    if compact(property_expression(disclosure, "text")) != compact(DISCLOSURE_TEXT):
        raise AssertionError("disclosure line is not disclosureFor(modelData)")
    if compact(property_expression(disclosure, "Accessible.name")) != "text":
        raise AssertionError("disclosure line does not announce its own text")
    if source.count("quickControls.disclosureFor(modelData)") != 2:
        raise AssertionError("the control disclosure reaches more than two nodes")

    # --- no row line is a control disclosure ----------------------------
    check_status_disclosure_separation(source)

    # --- buttons --------------------------------------------------------
    if len(parsed["buttons"]) != 2:
        raise AssertionError("expected two buttons per row, parsed %d"
                             % len(parsed["buttons"]))
    settings, control = parsed["buttons"]
    if compact(settings["name"]) != compact(SETTINGS_NAME):
        raise AssertionError("Settings button lost its open-settings name")
    if settings["literal_text"] != "Open Settings":
        raise AssertionError("Settings button visible text changed")
    if compact(control["name"]) != "text":
        raise AssertionError("control button name is not its visible text")
    if compact(control["text"]) != compact(CONTROL_TEXT):
        raise AssertionError("control button visible text changed")
    if compact(control["description"]) != compact(CONTROL_DESCRIPTION):
        raise AssertionError("control description is not the disclosure")
    if settings["description"]:
        raise AssertionError("Settings button repeats a disclosure it cannot show")
    for button, where in ((settings, "settings"), (control, "control")):
        for part, label in (("background", "background"), ("content", "label")):
            if property_expression(button[part], "Accessible.name") \
                    or property_expression(button[part], "Accessible.role"):
                raise AssertionError("%s button %s is announced" % (where, label))

    # --- decorative cards ----------------------------------------------
    scrim = block_containing(source, 'objectName: "canopyQuickControlsScrim"')
    if property_expression(scrim, "Accessible.name") \
            or property_expression(scrim, "Accessible.role"):
        raise AssertionError("scrim is announced")
    pointer = instances(scrim, re.compile(r"(?m)^[ \t]*MouseArea\s*\{"))
    if len(pointer) != 1:
        raise AssertionError("scrim lost its single pointer target")
    if property_expression(pointer[0], "Accessible.name"):
        raise AssertionError("pointer-only dismiss target is announced")
    for margin in ("-6", "-11"):
        shadow = block_containing(source, 'anchors.margins: %s' % margin)
        if property_expression(shadow, "Accessible.name") \
                or property_expression(shadow, "Accessible.role"):
            raise AssertionError("card shadow %s is announced" % margin)

    # --- live message ---------------------------------------------------
    message = parsed["message"]
    for marker in ("Accessible.role: Accessible.AlertMessage",
                   "Accessible.name: text",
                   'Accessible.ignored: message.text === ""',
                   "property bool a11yAnnounceReady: false",
                   "Component.onCompleted: a11yAnnounceReady = true",
                   "canopyStatusAnnouncer.nativeAnnounceAvailable"):
        if marker not in message:
            raise AssertionError("status message lost %r" % marker)

    # --- focus ----------------------------------------------------------
    if "focus: opened" not in source:
        raise AssertionError("overlay no longer takes focus when opened")
    if "Keys.onEscapePressed: quickControls.closeControls()" not in source:
        raise AssertionError("Escape no longer closes the overlay")
    if "activeFocusOnTab === true" not in function_body(source, "collectFocusTargets"):
        raise AssertionError("the tab walk accepts nodes that cannot take tab focus")
    if "quickControls.claimOverlayFocus()" not in function_body(source, "openControls"):
        raise AssertionError("opening the overlay no longer claims focus")
    if "quickControls.releaseOverlayFocus()" not in function_body(source, "dismissControls"):
        raise AssertionError("closing the overlay no longer releases focus")
    if source.index("id: settingsButton") > source.index("id: controlButton"):
        raise AssertionError("tab order inside a row no longer starts at Settings")

    # --- annotation hygiene ---------------------------------------------
    for line in source.splitlines():
        if "Accessible." not in line:
            continue
        if any(token in line for token in ("color:", "width:", "height:",
                                           "anchors.", "font.", "radius:")):
            raise AssertionError("annotation carries a visual attribute: %r"
                                 % line.strip())
        for attached in ATTACHED_RE.findall(line):
            if attached not in ALLOWED_ATTACHED:
                raise AssertionError("unknown attached annotation %r" % attached)
    return parsed


def check_read_only(source_text: str) -> dict:
    """The read-only row: one observation, and the denial on the control."""
    parsed = check_a11y(source_text)
    source = parsed["source"]

    if not parsed["splits_subjects"]:
        raise AssertionError("panel has no read-only status vocabulary")
    if 'readonly property string stateReadOnly' not in source:
        raise AssertionError("panel lost the read-only state")
    marker = re.search(r'(?m)^[ \t]*readonly property string readonlyMarker:'
                       r'\s*"([^"]*)"', source)
    if marker is None or marker.group(1) != READ_ONLY_MARKER:
        raise AssertionError("read-only marker is not the SettingsPanel word")

    sentence = function_body(source, "sentenceFor")
    if "if (state === stateReadOnly)" not in sentence:
        raise AssertionError("a read-only row has no sentence branch")
    if "return observedSentence(domain, view)" not in sentence:
        raise AssertionError("a read-only row does not state its observation")
    if "disclosureFor(" in sentence:
        raise AssertionError("a read-only row borrows the control disclosure")

    detail = function_body(source, "stateDetailFor")
    if "return sentenceFor(state, domain)" not in detail:
        raise AssertionError("badge description is not the same state sentence")

    for domain in DOMAINS:
        for value in status_sentence_literals(source):
            if value == DENIAL:
                raise AssertionError(
                    "%s read-only row can paint the control denial" % domain)
    return parsed


def _mutate(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise AssertionError("negative control needle is not unique: %r" % old)
    mutated = text.replace(old, new, 1)
    if mutated == text:
        raise AssertionError("negative control mutated nothing")
    return mutated


class QuickControlsA11yTests(unittest.TestCase):
    def setUp(self):
        self.text = overlay_text()
        self.parsed = check_a11y(self.text)

    # --- inventory ------------------------------------------------------
    def test_overlay_is_the_shipped_qml(self):
        self.assertIn('objectName: "canopyQuickControlsOverlay"', self.text)
        self.assertTrue(self.parsed["delegate"])

    def test_four_domains_are_enumerated_in_order(self):
        self.assertEqual(self.parsed["domains"], DOMAINS)

    # --- row and its labels ---------------------------------------------
    def test_row_announces_its_title_once(self):
        self.assertEqual(compact(self.parsed["row_name"]), compact(ROW_NAME))
        titles = [label for label in self.parsed["labels"]
                  if compact(property_expression(label, "text"))
                  == compact("quickControls.titleFor(modelData)")]
        self.assertEqual(len(titles), 1)
        self.assertFalse(property_expression(titles[0], "Accessible.name"))
        self.assertFalse(property_expression(titles[0], "Accessible.role"))

    def test_row_does_not_aggregate_its_children(self):
        # #982 asked for one Grouping name over ignored labels. The shipped
        # row is a title plus self-announcing labels; a regression that adds
        # the aggregate while leaving the labels live would read twice.
        for leaked in ("statusFor", "stateLabel", "disclosureFor"):
            with self.subTest(leaked=leaked):
                self.assertNotIn(leaked, self.parsed["row_name"])
        self.assertFalse(self.parsed["row_description"])

    def test_badge_announces_state_and_title(self):
        badge = self.parsed["labels_by_object"]["canopyQuickState"]
        self.assertEqual(compact(property_expression(badge, "Accessible.name")),
                         compact(BADGE_NAME))
        self.assertEqual(compact(property_expression(badge, "text")),
                         compact("quickControls.stateLabel(\n"
                                 "                                          "
                                 "quickControls.stateFor(modelData))"))

    def test_badge_description_is_the_bounded_detail(self):
        badge = self.parsed["labels_by_object"]["canopyQuickState"]
        self.assertEqual(compact(property_expression(badge,
                                                     "Accessible.description")),
                         compact(BADGE_DESCRIPTION))

    def test_status_line_is_announced_by_one_node(self):
        status = self.parsed["labels_by_object"]["canopyQuickStatus"]
        self.assertEqual(compact(property_expression(status, "text")),
                         compact(STATUS_TEXT))
        self.assertFalse(property_expression(status, "Accessible.name"))
        self.assertFalse(property_expression(status, "Accessible.description"))
        self.assertEqual(self.parsed["source"].count("quickControls.statusFor("), 1)

    def test_disclosure_line_announces_its_own_text(self):
        disclosure = self.parsed["labels_by_object"]["canopyQuickDisclosure"]
        self.assertEqual(compact(property_expression(disclosure, "text")),
                         compact(DISCLOSURE_TEXT))
        self.assertEqual(compact(property_expression(disclosure,
                                                     "Accessible.name")), "text")

    # --- buttons --------------------------------------------------------
    def test_settings_button_announces_the_open_sentence(self):
        settings = self.parsed["buttons"][0]
        self.assertEqual(settings["literal_text"], "Open Settings")
        self.assertEqual(compact(settings["name"]), compact(SETTINGS_NAME))
        self.assertFalse(settings["description"])

    def test_control_button_announces_its_visible_text(self):
        control = self.parsed["buttons"][1]
        self.assertEqual(compact(control["text"]), compact(CONTROL_TEXT))
        self.assertEqual(compact(control["name"]), "text")
        self.assertEqual(compact(control["description"]),
                         compact(CONTROL_DESCRIPTION))

    def test_button_parts_stay_silent(self):
        for button in self.parsed["buttons"]:
            for part in ("background", "content"):
                with self.subTest(part=part):
                    self.assertFalse(property_expression(button[part],
                                                         "Accessible.name"))
                    self.assertFalse(property_expression(button[part],
                                                         "Accessible.role"))

    # --- the disclosure boundary ----------------------------------------
    def test_no_row_status_line_equals_the_control_disclosure(self):
        source = self.parsed["source"]
        check_status_disclosure_separation(source)
        self.assertIn(DENIAL, disclosure_values(source))
        for literal in status_sentence_literals(source):
            with self.subTest(literal=literal):
                self.assertNotEqual(literal, DENIAL)
                self.assertNotIn("no host control interface", literal)

    def test_control_disclosure_reaches_two_nodes_only(self):
        self.assertEqual(
            self.parsed["source"].count("quickControls.disclosureFor(modelData)"), 2)
        control = self.parsed["buttons"][1]
        self.assertEqual(compact(control["description"]), compact(CONTROL_DESCRIPTION))
        disclosure = self.parsed["labels_by_object"]["canopyQuickDisclosure"]
        self.assertEqual(compact(property_expression(disclosure, "text")),
                         compact(DISCLOSURE_TEXT))

    def test_disclosure_sentences_stay_bounded(self):
        for value in disclosure_values(self.parsed["source"]):
            if value == "Available":
                continue
            with self.subTest(value=value):
                self.assertTrue(value.startswith("Unavailable — "))
                self.assertLessEqual(len(value), 64)

    # --- decorative nodes -------------------------------------------------
    def test_decorative_cards_stay_silent(self):
        scrim = block_containing(self.parsed["source"],
                                 'objectName: "canopyQuickControlsScrim"')
        self.assertFalse(property_expression(scrim, "Accessible.name"))
        pointer = instances(scrim, re.compile(r"(?m)^[ \t]*MouseArea\s*\{"))
        self.assertEqual(len(pointer), 1)
        self.assertFalse(property_expression(pointer[0], "Accessible.name"))

    # --- live message -----------------------------------------------------
    def test_status_message_keeps_alert_role_and_name(self):
        message = self.parsed["message"]
        self.assertIn("Accessible.role: Accessible.AlertMessage", message)
        self.assertIn("Accessible.name: text", message)
        self.assertIn('Accessible.ignored: message.text === ""', message)
        self.assertIn("// A11Y-ANNOUNCE-BEGIN", self.text)
        self.assertIn("// A11Y-ANNOUNCE-END", self.text)
        self.assertIn("canopyStatusAnnouncer.nativeAnnounceAvailable", message)

    # --- focus order ------------------------------------------------------
    def test_focus_owner_and_tab_order(self):
        source = self.parsed["source"]
        self.assertIn("focus: opened", source)
        self.assertIn("Keys.onEscapePressed: quickControls.closeControls()", source)
        walk = function_body(source, "collectFocusTargets")
        for condition in ("item.visible === true", "item.enabled === true",
                          "item.activeFocusOnTab === true"):
            with self.subTest(condition=condition):
                self.assertIn(condition, walk)
        self.assertIn("quickControls.claimOverlayFocus()",
                      function_body(source, "openControls"))
        self.assertIn("quickControls.releaseOverlayFocus()",
                      function_body(source, "dismissControls"))
        self.assertLess(source.index("id: settingsButton"),
                        source.index("id: controlButton"))

    # --- negative controls ------------------------------------------------
    def test_missing_badge_name_is_rejected(self):
        hostile = _mutate(
            self.text,
            '                                Accessible.name: text + " — "\n'
            '                                        '
            '+ quickControls.titleFor(modelData)',
            "")
        with self.assertRaises(AssertionError):
            check_a11y(hostile)

    def test_paraphrased_control_name_is_rejected(self):
        hostile = _mutate(
            self.text,
            "                                Accessible.name: text\n"
            "                                Accessible.description: "
            "quickControls.disclosureFor(modelData)",
            "                                Accessible.name: \"Network control\"\n"
            "                                Accessible.description: "
            "quickControls.disclosureFor(modelData)")
        with self.assertRaises(AssertionError):
            check_a11y(hostile)

    def test_status_text_in_the_row_name_is_rejected(self):
        hostile = _mutate(
            self.text,
            "                    Accessible.name: "
            "quickControls.titleFor(modelData)\n"
            '                            + " quick control"',
            "                    Accessible.name: "
            "quickControls.titleFor(modelData)\n"
            '                            + " quick control"\n'
            "                            + quickControls.statusFor(modelData)")
        with self.assertRaises(AssertionError):
            check_a11y(hostile)

    def test_duplicated_status_announcement_is_rejected(self):
        hostile = _mutate(
            self.text,
            "                                text: "
            "quickControls.statusFor(modelData)\n",
            "                                text: "
            "quickControls.statusFor(modelData)\n"
            "                                Accessible.name: text\n")
        with self.assertRaises(AssertionError):
            check_a11y(hostile)

    def test_disclosure_as_a_status_sentence_is_rejected(self):
        hostile = _mutate(
            self.text,
            'return "Pending — waiting for the host to report a status"',
            'return "Unavailable — no host control interface"')
        with self.assertRaises(AssertionError):
            check_a11y(hostile)

    def test_new_fifth_row_is_rejected(self):
        hostile = _mutate(
            self.text,
            'readonly property var domains: ["network", "audio", "power", '
            '"session"]',
            'readonly property var domains: ["network", "audio", "power", '
            '"session", "bluetooth"]')
        with self.assertRaises(AssertionError):
            check_a11y(hostile)

    def test_unannotated_extra_button_is_rejected(self):
        hostile = _mutate(
            self.text,
            "                            Button {\n"
            "                                id: controlButton",
            '                            Button { text: "Refresh" }\n'
            "                            Button {\n"
            "                                id: controlButton")
        with self.assertRaises(AssertionError):
            check_a11y(hostile)

    def test_announced_scrim_is_rejected(self):
        hostile = _mutate(
            self.text,
            'objectName: "canopyQuickControlsScrim"',
            'objectName: "canopyQuickControlsScrim"\n            Accessible.name: "Dismiss"')
        with self.assertRaises(AssertionError):
            check_a11y(hostile)


class ReadOnlyRowAnnouncementTests(unittest.TestCase):
    """The case the panel needs once a status exists but the control is denied."""

    def setUp(self):
        self.text = overlay_text()
        if not splits_subjects(strip_comments(self.text)):
            self.skipTest("overlay still merges status and disclosure "
                          "(the pre-#1012 panel); the split is asserted on a "
                          "panel that paints stateReadOnly")
        self.parsed = check_read_only(self.text)

    def test_panel_paints_the_read_only_state(self):
        source = self.parsed["source"]
        self.assertIn('readonly property string stateReadOnly: "read-only"', source)
        self.assertIn("case stateReadOnly: return readonlyMarker",
                      function_body(source, "stateLabel"))

    def test_read_only_row_states_the_observation_once(self):
        source = self.parsed["source"]
        sentence = function_body(source, "sentenceFor")
        self.assertIn("if (state === stateReadOnly)\n"
                      "            return observedSentence(domain, view)", sentence)
        # One node carries the sentence; the row name and the badge name do not
        # repeat it, so a screen reader does not hear the status twice by name.
        self.assertEqual(source.count("quickControls.statusFor("), 1)
        self.assertNotIn("statusFor", self.parsed["row_name"])
        badge = self.parsed["labels_by_object"]["canopyQuickState"]
        self.assertNotIn("statusFor", property_expression(badge, "Accessible.name"))
        self.assertNotIn("observedSentence",
                         property_expression(badge, "Accessible.name"))

    def test_read_only_control_description_carries_the_denial(self):
        source = self.parsed["source"]
        control = self.parsed["buttons"][1]
        self.assertEqual(compact(control["description"]),
                         compact(CONTROL_DESCRIPTION))
        self.assertIn('return "Unavailable — no host control interface"',
                      function_body(source, "defaultControlDisclosure"))
        self.assertIn('return "Unavailable — no host control interface"',
                      function_body(source, "disclosureForReason"))
        self.assertNotIn("disclosureFor", function_body(source, "statusFor"))

    def test_read_only_badge_and_status_cannot_contradict(self):
        source = self.parsed["source"]
        badge = self.parsed["labels_by_object"]["canopyQuickState"]
        self.assertEqual(compact(property_expression(badge,
                                                     "Accessible.description")),
                         compact(BADGE_DESCRIPTION))
        self.assertIn("return sentenceFor(state, domain)",
                      function_body(source, "stateDetailFor"))
        self.assertIn("return sentenceFor(stateFor(domain), domain)",
                      function_body(source, "statusFor"))

    def test_read_only_row_never_paints_the_denial(self):
        source = self.parsed["source"]
        for literal in status_sentence_literals(source):
            with self.subTest(literal=literal):
                self.assertNotEqual(literal, DENIAL)
                self.assertNotIn("no host control interface", literal)


if __name__ == "__main__":
    unittest.main()
