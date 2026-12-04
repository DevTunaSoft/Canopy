"""Every reachable element in the Classic quick controls announces itself.

The shipped panel (``prototype/classic/QuickControlsOverlay.qml``) is parsed
here as data. The gate is coupled to the current file, not to a draft.

Contract under test
-------------------
* the row is one grouping node whose name is the visible title, the visible
  state badge and the visible sentence, in that order, so a screen reader
  hears ``Network, UNAVAILABLE, Unavailable — no host control interface``
  rather than ``Network``;
* the per-row Settings and control buttons declare ``Accessible.Button``; a
  button name is its visible ``text`` byte for byte, never a paraphrase;
* a disabled button reads the same bounded disclosure string the row shows,
  through ``Accessible.description``;
* the labels inside a row (title, badge, sentence, disclosure), the button
  backgrounds and text, the scrim and its pointer handler, and the two card
  shadows are ignored, because the row already carries their meaning;
* annotation count equals interactive count: one grouping node plus two
  buttons per domain, four domains, twelve elements. A fifth domain is
  rejected, so a new row cannot be added silently.

Shipped inventory (2026-12-03): 4 rows x 3 interactive nodes = 12 annotated
elements. Static: no Qt compile, no screen reader and no AT-SPI claim.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "prototype" / "classic" / "QuickControlsOverlay.qml"

DOMAINS = ("network", "audio", "power", "session")
ROWS_TOTAL = 4
INTERACTIVE_PER_ROW = 3          # one grouping row + two buttons
INTERACTIVE_TOTAL = ROWS_TOTAL * INTERACTIVE_PER_ROW
IGNORED_TOTAL = 12               # scrim, pointer, 2 shadows, 4 labels, 4 button parts

ROW_ROLE = "Accessible.role: Accessible.Grouping"
BUTTON_ROLE = "Accessible.role: Accessible.Button"
ROW_NAME = (
    'quickControls.titleFor(modelData) + ", "'
    " + quickControls.stateLabel(quickControls.stateFor(modelData))"
    ' + ", " + quickControls.statusFor(modelData)'
)
ROW_DESCRIPTION = (
    "quickControls.stateFor(modelData) === quickControls.stateAvailable"
    " ? quickControls.stateDetailFor(modelData) : \"\""
)
BUTTON_DESCRIPTION = "quickControls.disclosureFor(modelData)"
ALLOWED_ATTACHED = {"role", "name", "description", "ignored"}

DOMAIN_RE = re.compile(r"readonly property var domains:\s*\[([^\]]*)\]")
DELEGATE_RE = re.compile(r"(?m)^[ \t]*delegate:\s*Rectangle\s*\{")
LABEL_RE = re.compile(r"(?m)^[ \t]*Label\s*\{")
BUTTON_RE = re.compile(r"(?m)^[ \t]*Button\s*\{")
ROLE_RE = re.compile(r"(?m)^[ \t]*Accessible\.role:")
NAME_RE = re.compile(r"(?m)^[ \t]*Accessible\.name:")
DESCRIPTION_RE = re.compile(r"(?m)^[ \t]*Accessible\.description:")
IGNORED_RE = re.compile(r"(?m)^[ \t]*Accessible\.ignored:\s*true\s*$")
ATTACHED_RE = re.compile(r"Accessible\.([a-zA-Z]+)\s*:")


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


def instances(body, pattern):
    found = []
    for match in pattern.finditer(body):
        open_brace = body.index("{", match.start())
        child, _ = block_body(body, open_brace)
        found.append(child)
    return found


def string_property(body, name):
    match = re.search(r'(?m)^[ \t]*%s:\s*"([^"]*)"' % re.escape(name), body)
    return match.group(1) if match else ""


def property_expression(body, name):
    """Return a (possibly multi-line) property value, whitespace-normalised."""
    match = re.search(r"(?m)^[ \t]*%s:[ \t]*(.+)$" % re.escape(name), body)
    if not match:
        return ""
    value = [match.group(1)]
    lines = body[match.end():].splitlines()[1:]
    for line in lines:
        if not line.strip():
            break
        if re.match(r"^[ \t]*(?:Accessible\.|property |readonly |id:"
                    r"|[a-zA-Z]+\.[a-zA-Z]+:|[a-zA-Z]+:)", line):
            break
        value.append(line)
    return " ".join(part.strip() for part in value).strip()


def sub_block(body, key, kind="Rectangle"):
    match = re.search(r"(?m)^[ \t]*%s:\s*%s\s*\{" % (re.escape(key), kind), body)
    if not match:
        raise AssertionError("%s block missing" % key)
    open_brace = body.index("{", match.start())
    child, _ = block_body(body, open_brace)
    return child


def block_containing(source, needle):
    index = source.index(needle)
    open_brace = source.rfind("{", 0, index)
    if open_brace < 0:
        raise AssertionError("no block around %r" % needle)
    body, _ = block_body(source, open_brace)
    return body


def compact(text):
    return re.sub(r"\s+", "", text)


def labels_by_object(rows):
    found = {}
    for body in rows:
        object_name = string_property(body, "objectName")
        if object_name:
            found[object_name] = body
    return found


def parse(source_text):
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
    open_brace = source.index("{", delegate_match.start())
    delegate, _ = block_body(source, open_brace)

    labels = instances(delegate, LABEL_RE)
    buttons = instances(delegate, BUTTON_RE)
    button_parts = []
    for button in buttons:
        button_parts.append({
            "body": button,
            "role": property_expression(button, "Accessible.role"),
            "name": property_expression(button, "Accessible.name"),
            "description": property_expression(button, "Accessible.description"),
            "text": property_expression(button, "text"),
            "literal_text": string_property(button, "text"),
            "background": sub_block(button, "background", "Rectangle"),
            "content": sub_block(button, "contentItem", "Label"),
        })

    return {
        "source": source,
        "domains": domains,
        "delegate": delegate,
        "labels": labels,
        "labels_by_object": labels_by_object(labels),
        "buttons": button_parts,
        "row_role": property_expression(delegate, "Accessible.role"),
        "row_name": property_expression(delegate, "Accessible.name"),
        "row_description": property_expression(delegate, "Accessible.description"),
        "delegate_roles": len(ROLE_RE.findall(delegate)),
        "delegate_names": len(NAME_RE.findall(delegate)),
        "delegate_descriptions": len(DESCRIPTION_RE.findall(delegate)),
        "delegate_ignored": len(IGNORED_RE.findall(delegate)),
        "ignored_total": len(IGNORED_RE.findall(source)),
    }


def rendered_row_name(title, badge, sentence):
    return "%s, %s, %s" % (title, badge, sentence)


def disclosure_values(source):
    start = source.index("function disclosureForReason(reason)")
    body, _ = block_body(source, source.index("{", start))
    return re.findall(r'case "[^"]+": return "([^"]*)"', body)


def check_a11y(source_text):
    """Fail closed unless every reachable element is announced once."""
    parsed = parse(source_text)

    # --- inventory -----------------------------------------------------
    if parsed["domains"] != DOMAINS:
        raise AssertionError("domains changed or reordered: %r"
                             % (parsed["domains"],))
    if len(set(parsed["domains"])) != ROWS_TOTAL:
        raise AssertionError("a row was added or duplicated silently")

    # --- row -----------------------------------------------------------
    if parsed["row_role"] != "Accessible.Grouping":
        raise AssertionError("row has no grouping role")
    if compact(parsed["row_name"]) != compact(ROW_NAME):
        raise AssertionError("row name is not title + badge + sentence: %r"
                             % (parsed["row_name"],))
    if compact(parsed["row_description"]) != compact(ROW_DESCRIPTION):
        raise AssertionError("row description is not the bounded state detail")
    labels = parsed["labels_by_object"]
    badge = labels.get("canopyQuickState", "")
    sentence = labels.get("canopyQuickStatus", "")
    disclosure = labels.get("canopyQuickDisclosure", "")
    if not badge or not sentence or not disclosure:
        raise AssertionError("a row text node is missing")
    if compact(property_expression(badge, "text")) not in compact(parsed["row_name"]):
        raise AssertionError("row name omits the visible state badge")
    if compact(property_expression(sentence, "text")) not in compact(parsed["row_name"]):
        raise AssertionError("row name omits the visible sentence")
    title_labels = [body for body in parsed["labels"]
                    if compact(property_expression(body, "text"))
                    == compact("quickControls.titleFor(modelData)")]
    if len(title_labels) != 1:
        raise AssertionError("row has no single visible title label")
    if compact("quickControls.titleFor(modelData)") not in compact(parsed["row_name"]):
        raise AssertionError("row name omits the visible title")

    # --- row text nodes ------------------------------------------------
    for name, body in labels.items():
        if "Accessible.name:" in body or "Accessible.role:" in body:
            raise AssertionError("%s announces itself a second time" % name)
        if "Accessible.ignored: true" not in body:
            raise AssertionError("%s is neither announced once nor ignored" % name)

    # --- buttons -------------------------------------------------------
    if len(parsed["buttons"]) != 2:
        raise AssertionError("expected two buttons per row, parsed %d"
                             % len(parsed["buttons"]))
    settings, control = parsed["buttons"]
    for button, where in ((settings, "settings"), (control, "control")):
        if button["role"] != "Accessible.Button":
            raise AssertionError("%s button has no Button role" % where)
        if compact(button["name"]) != "text":
            raise AssertionError("%s button name is not its visible text" % where)
        if compact(button["description"]) != compact(BUTTON_DESCRIPTION):
            raise AssertionError("%s button never reads its reason" % where)
        if "Accessible.ignored: true" not in button["background"]:
            raise AssertionError("%s button background is announced" % where)
        if "Accessible.ignored: true" not in button["content"]:
            raise AssertionError("%s button label is announced twice" % where)
    if settings["literal_text"] != "Open Settings":
        raise AssertionError("Settings button visible text changed")
    if compact(control["text"]) != compact(
            'quickControls.titleFor(modelData) + " control"'):
        raise AssertionError("control button visible text changed")

    # --- bounded reason -------------------------------------------------
    values = disclosure_values(parsed["source"])
    if not values or "Available" not in values:
        raise AssertionError("disclosure table is missing")
    for value in values:
        if value == "Available":
            continue
        if not value.startswith("Unavailable — "):
            raise AssertionError("unbounded disclosure: %r" % (value,))
        if len(value) > 64:
            raise AssertionError("disclosure exceeds the 64-char bound")
    sentence_fn = block_body(
        parsed["source"],
        parsed["source"].index("{", parsed["source"].index(
            "function sentenceFor(state, domain)")))
    if "if (state === stateUnavailable)" not in sentence_fn[0]:
        raise AssertionError("unavailable sentence is not the disclosure")
    if "return disclosureFor(domain)" not in sentence_fn[0]:
        raise AssertionError("unavailable sentence invents its own reason")

    # --- decorative nodes ----------------------------------------------
    if parsed["ignored_total"] != IGNORED_TOTAL:
        raise AssertionError("decorative inventory drifted: %d ignored"
                             % parsed["ignored_total"])
    scrim = block_containing(parsed["source"],
                             'objectName: "canopyQuickControlsScrim"')
    if "Accessible.ignored: true" not in scrim:
        raise AssertionError("scrim is announced")
    pointer = instances(scrim, re.compile(r"(?m)^[ \t]*MouseArea\s*\{"))
    if len(pointer) != 1 or "Accessible.ignored: true" not in pointer[0]:
        raise AssertionError("pointer-only dismiss target is announced")
    for margin, color in (("-6", "#1f000000"), ("-11", "#10000000")):
        shadow = 'anchors.margins: %s\n        radius: panel.radius + %s\n' \
                 '        color: "%s"\n        Accessible.ignored: true' \
                 % (margin, margin.lstrip("-"), color)
        if shadow not in parsed["source"]:
            raise AssertionError("card shadow %s is announced" % margin)

    # --- count parity ---------------------------------------------------
    if parsed["delegate_roles"] != INTERACTIVE_PER_ROW:
        raise AssertionError("row has %d roles for %d interactive nodes"
                             % (parsed["delegate_roles"], INTERACTIVE_PER_ROW))
    if parsed["delegate_names"] != INTERACTIVE_PER_ROW:
        raise AssertionError("row has %d names for %d interactive nodes"
                             % (parsed["delegate_names"], INTERACTIVE_PER_ROW))
    if parsed["delegate_descriptions"] != INTERACTIVE_PER_ROW:
        raise AssertionError("row has %d reasons for %d interactive nodes"
                             % (parsed["delegate_descriptions"],
                                INTERACTIVE_PER_ROW))
    annotated = parsed["delegate_roles"] * ROWS_TOTAL
    interactive = (1 + len(parsed["buttons"])) * len(parsed["domains"])
    if annotated != interactive or annotated != INTERACTIVE_TOTAL:
        raise AssertionError("annotated %d != interactive %d"
                             % (annotated, interactive))

    # --- static headings and live message ------------------------------
    heading = block_containing(parsed["source"], "id: heading")
    if "Accessible.role: Accessible.StaticText" not in heading \
            or 'Accessible.name: "Quick controls"' not in heading:
        raise AssertionError("heading is not announced once")
    subheading = block_containing(parsed["source"], "id: subheading")
    if "Accessible.role: Accessible.StaticText" not in subheading \
            or "Accessible.name: text" not in subheading:
        raise AssertionError("summary sentence is not announced")
    message = block_containing(parsed["source"],
                               'objectName: "canopyQuickControlsMessage"')
    for marker in ("Accessible.role: Accessible.AlertMessage",
                   "Accessible.name: text",
                   'Accessible.ignored: message.text === ""',
                   "property bool a11yAnnounceReady: false",
                   "Component.onCompleted: a11yAnnounceReady = true",
                   "canopyStatusAnnouncer.nativeAnnounceAvailable"):
        if marker not in message:
            raise AssertionError("status message lost %r" % marker)

    # --- no visual attribute rides on an annotation --------------------
    for line in parsed["source"].splitlines():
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


def _mutate(text, old, new):
    if text.count(old) != 1:
        raise AssertionError("negative control needle is not unique: %r" % old)
    mutated = text.replace(old, new, 1)
    if mutated == text:
        raise AssertionError("negative control mutated nothing")
    return mutated


class ClassicQuickControlsA11yTests(unittest.TestCase):
    def setUp(self):
        self.text = OVERLAY.read_text(encoding="utf-8")
        self.parsed = check_a11y(self.text)

    def test_overlay_is_non_empty_qml(self):
        self.assertIn('objectName: "canopyQuickControlsOverlay"', self.text)
        self.assertTrue(self.parsed["delegate"])

    def test_four_domains_are_enumerated_in_order(self):
        self.assertEqual(self.parsed["domains"], DOMAINS)
        self.assertEqual(len(self.parsed["domains"]), ROWS_TOTAL)

    def test_row_declares_grouping_role_and_aggregate_name(self):
        self.assertEqual(self.parsed["row_role"], "Accessible.Grouping")
        self.assertEqual(compact(self.parsed["row_name"]), compact(ROW_NAME))

    def test_row_name_reads_title_badge_and_sentence(self):
        cases = (
            ("Network", "UNAVAILABLE",
             "Unavailable — no host control interface",
             "Network, UNAVAILABLE, Unavailable — no host control interface"),
            ("Power", "UNAVAILABLE",
             "Unavailable — privileged host changes are not performed",
             "Power, UNAVAILABLE, Unavailable — privileged host changes "
             "are not performed"),
            ("Network", "AVAILABLE", "Connected",
             "Network, AVAILABLE, Connected"),
            ("Network", "PENDING",
             "Pending — waiting for the host to report a status",
             "Network, PENDING, Pending — waiting for the host to report "
             "a status"),
        )
        for title, badge, sentence, expected in cases:
            with self.subTest(title=title, badge=badge):
                self.assertEqual(rendered_row_name(title, badge, sentence),
                                 expected)
                self.assertIn("Network" if title == "Network" else title,
                              expected)
                self.assertIn(badge, expected)
                self.assertIn(sentence, expected)
                self.assertNotEqual(expected, title)

    def test_row_labels_are_ignored_not_double_announced(self):
        for name in ("canopyQuickState", "canopyQuickStatus",
                     "canopyQuickDisclosure"):
            with self.subTest(label=name):
                body = self.parsed["labels_by_object"][name]
                self.assertIn("Accessible.ignored: true", body)
                self.assertNotIn("Accessible.name:", body)
                self.assertNotIn("Accessible.role:", body)

    def test_every_button_declares_button_role_and_visible_name(self):
        for index, button in enumerate(self.parsed["buttons"]):
            with self.subTest(button=index):
                self.assertEqual(button["role"], "Accessible.Button")
                self.assertEqual(compact(button["name"]), "text")
                self.assertTrue(button["text"])

    def test_button_names_are_exactly_their_visible_labels(self):
        settings, control = self.parsed["buttons"]
        self.assertEqual(settings["literal_text"], "Open Settings")
        self.assertEqual(settings["name"], "text")
        self.assertEqual(compact(control["text"]),
                         compact('quickControls.titleFor(modelData) + " control"'))
        self.assertEqual(control["name"], "text")

    def test_disabled_controls_read_the_same_bounded_disclosure(self):
        self.assertEqual(compact(self.parsed["row_description"]),
                         compact(ROW_DESCRIPTION))
        for index, button in enumerate(self.parsed["buttons"]):
            with self.subTest(button=index):
                self.assertEqual(compact(button["description"]),
                                 compact(BUTTON_DESCRIPTION))
        for value in disclosure_values(self.parsed["source"]):
            if value != "Available":
                self.assertTrue(value.startswith("Unavailable — "))
                self.assertLessEqual(len(value), 64)

    def test_unavailable_row_sentence_is_the_disclosure_reason(self):
        source = self.parsed["source"]
        start = source.index("function sentenceFor(state, domain)")
        sentence, _ = block_body(source, source.index("{", start))
        self.assertIn("if (state === stateUnavailable)", sentence)
        self.assertIn("return disclosureFor(domain)", sentence)
        self.assertIn("function disclosureFor(domain)", source)

    def test_decorative_nodes_are_ignored(self):
        self.assertEqual(self.parsed["ignored_total"], IGNORED_TOTAL)
        self.assertEqual(self.parsed["delegate_ignored"], 8)
        scrim = block_containing(self.parsed["source"],
                                 'objectName: "canopyQuickControlsScrim"')
        self.assertIn("Accessible.ignored: true", scrim)
        for button in self.parsed["buttons"]:
            with self.subTest(button=button["literal_text"] or "control"):
                self.assertIn("Accessible.ignored: true", button["background"])
                self.assertIn("Accessible.ignored: true", button["content"])

    def test_annotation_count_equals_interactive_count(self):
        self.assertEqual(self.parsed["delegate_roles"], INTERACTIVE_PER_ROW)
        self.assertEqual(self.parsed["delegate_names"], INTERACTIVE_PER_ROW)
        annotated = self.parsed["delegate_roles"] * len(self.parsed["domains"])
        self.assertEqual(annotated, INTERACTIVE_TOTAL)
        self.assertEqual(INTERACTIVE_TOTAL, 12)

    def test_heading_and_summary_are_announced_once(self):
        for needle in ("id: heading", "id: subheading"):
            with self.subTest(node=needle):
                body = block_containing(self.parsed["source"], needle)
                self.assertEqual(
                    body.count("Accessible.role: Accessible.StaticText"), 1)
                self.assertIn("Accessible.name:", body)

    def test_status_message_keeps_alert_role_and_name(self):
        body = block_containing(self.parsed["source"],
                                'objectName: "canopyQuickControlsMessage"')
        self.assertIn("Accessible.role: Accessible.AlertMessage", body)
        self.assertIn("Accessible.name: text", body)
        self.assertIn('Accessible.ignored: message.text === ""', body)
        self.assertIn("canopyStatusAnnouncer.nativeAnnounceAvailable", body)
        self.assertIn("// A11Y-ANNOUNCE-BEGIN", self.text)
        self.assertIn("// A11Y-ANNOUNCE-END", self.text)

    def test_missing_row_role_is_rejected(self):
        hostile = _mutate(self.text, ROW_ROLE + "\n", "")
        with self.assertRaises(AssertionError):
            check_a11y(hostile)

    def test_paraphrased_button_name_is_rejected(self):
        hostile = _mutate(
            self.text,
            '                                Accessible.name: text\n'
            '                                Accessible.description: '
            'quickControls.disclosureFor(modelData)\n'
            '                                onClicked: '
            'quickControls.openSettings(modelData)',
            '                                Accessible.name: "Open settings"\n'
            '                                Accessible.description: '
            'quickControls.disclosureFor(modelData)\n'
            '                                onClicked: '
            'quickControls.openSettings(modelData)')
        with self.assertRaises(AssertionError):
            check_a11y(hostile)

    def test_unignored_badge_is_rejected(self):
        hostile = _mutate(
            self.text,
            '                                objectName: "canopyQuickState"\n'
            '                                text: quickControls.stateLabel(\n'
            '                                          '
            'quickControls.stateFor(modelData))\n'
            '                                color: '
            'quickControls.stateColor(\n'
            '                                           '
            'quickControls.stateFor(modelData))\n'
            '                                font.pixelSize: 9\n'
            '                                font.weight: Font.DemiBold\n'
            '                                font.letterSpacing: 0.8\n'
            '                                Accessible.ignored: true',
            '                                objectName: "canopyQuickState"\n'
            '                                text: quickControls.stateLabel(\n'
            '                                          '
            'quickControls.stateFor(modelData))\n'
            '                                color: '
            'quickControls.stateColor(\n'
            '                                           '
            'quickControls.stateFor(modelData))\n'
            '                                font.pixelSize: 9\n'
            '                                font.weight: Font.DemiBold\n'
            '                                font.letterSpacing: 0.8\n'
            '                                Accessible.name: text')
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
            '                            Button {\n'
            '                                id: controlButton',
            '                            Button { text: "Refresh" }\n'
            '                            Button {\n'
            '                                id: controlButton')
        with self.assertRaises(AssertionError):
            check_a11y(hostile)


if __name__ == "__main__":
    unittest.main()
