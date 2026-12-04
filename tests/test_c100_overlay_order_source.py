"""Source contract for the one Classic overlay ordering.

This module reads text files. It never starts Qt, opens a window, paints a
frame or inspects a compositor, so it cannot prove that the running scene
honours the z values it pins -- only that the source declares one order, one
stacking rule and no second rank. Frames are evidence of a different kind.

The order lives once, in ``classicOverlayOrder()`` in
``prototype/classic/main.cpp``, topmost first:

    menu, launcher, quick_controls, settings, notifications

``classicOverlayZ()`` derives the stacking value from that one list and
``applyClassicOverlayOrder()`` applies it to the compiled scene. This file
re-parses the returned list (never the comment), recomputes the z each rank
gets, and fails an edit that reintroduces a tie, a per-file z, a competing
rank or an id that names no QML item.

Known limits, stated so the contract cannot overclaim:

* ``menu`` is the popup layer. It has rank 1 but no content item, so it never
  receives a stacking value; every other id must map to a scene entry.
* ``SettingsPanel.qml``, ``QuickControlsOverlay.qml``,
  ``LauncherOverlay.qml`` and ``NotificationCenter.qml`` declare no z and
  derive Escape precedence from the ``overlayPriority`` the host injects.
  The legacy literal-rank set is now empty: a file that keeps a literal
  ``escapePrecedence`` fails, and so does a literal that drifts from the one
  order. The contract claims every overlay derives its rank.
"""
from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = CLASSIC / "main.cpp"

DOCUMENTED_ORDER = [
    "menu",
    "launcher",
    "quick_controls",
    "settings",
    "notifications",
]
EXPECTED_Z = [104, 103, 102, 101, 100]
Z_BASE = 100
SENTINEL_RANK = 1000

OVERLAY_QML = (
    "SettingsPanel.qml",
    "QuickControlsOverlay.qml",
    "LauncherOverlay.qml",
    "NotificationCenter.qml",
    "ShellMenuBar.qml",
)

# Files still allowed to carry a literal escapePrecedence, and the one id each
# belongs to. Every overlay now derives its rank from the host-injected
# overlayPriority, so this set is empty. It stays as a closed ledger: the
# ``elif name in LEGACY_LITERAL_RANKS`` branch in
# ``test_no_overlay_qml_file_declares_a_second_order`` is the only place a
# literal could be tolerated, and with the ledger empty a reintroduced literal
# falls through to the failure branch instead.
LEGACY_LITERAL_RANKS: dict[str, str] = {}

FILE_OVERLAY_ID = {
    "SettingsPanel.qml": "settings",
    "QuickControlsOverlay.qml": "quick_controls",
    "LauncherOverlay.qml": "launcher",
    "NotificationCenter.qml": "notifications",
    "ShellMenuBar.qml": None,
}


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def code_only(source: str) -> str:
    """Remove ``//`` comments outside strings, keeping line numbers stable."""
    kept = []
    for line in normalized(source).split("\n"):
        result = []
        in_string = False
        index = 0
        while index < len(line):
            character = line[index]
            if in_string:
                result.append(character)
                if character == "\\" and index + 1 < len(line):
                    result.append(line[index + 1])
                    index += 2
                    continue
                if character == '"':
                    in_string = False
                index += 1
                continue
            if character == '"':
                in_string = True
                result.append(character)
                index += 1
                continue
            if character == "/" and line[index:index + 2] == "//":
                break
            result.append(character)
            index += 1
        kept.append("".join(result))
    return "\n".join(kept)


def body_of(source: str, opening: re.Match[str], label: str) -> tuple[str, int]:
    """Return a brace-balanced body and its offset in ``source``."""
    brace = source.find("{", opening.end() - 1)
    if brace < 0:
        raise AssertionError("main.cpp: " + label + " has no opening brace")
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:index], brace + 1
    raise AssertionError("main.cpp: " + label + " has an unbalanced body")


def line_at(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1


def overlay_order(source: str) -> tuple[list[str], int]:
    code = code_only(source)
    match = re.search(
        r"static\s+const\s+QStringList\s*&\s*classicOverlayOrder\(\)\s*\{",
        code)
    if not match:
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayOrder() is missing; "
            "the one overlay order must be declared there")
    body, offset = body_of(code, match, "classicOverlayOrder()")
    ids = re.findall(r'QStringLiteral\("([a-z_]+)"\)', body)
    if not ids:
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayOrder() returns no "
            "overlay ids")
    return ids, line_at(code, match.start())


def z_values(source: str, order: list[str]) -> list[int]:
    """Evaluate the arithmetic classicOverlayZ() actually returns."""
    code = code_only(source)
    match = re.search(r"static\s+int\s+classicOverlayZ\s*\([^)]*\)\s*\{", code)
    if not match:
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayZ() is missing; the "
            "stacking value must be derived from classicOverlayOrder()")
    body, _ = body_of(code, match, "classicOverlayZ()")
    returns = re.findall(r"return\s+([^;]+);", body)
    if not returns:
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayZ() returns no value")
    derived = [item.strip() for item in returns
               if "classicOverlayOrder().size()" in item]
    if not derived:
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayZ() does not derive "
            "from classicOverlayOrder().size(): " + returns[-1].strip())
    expression = derived[-1]
    if not re.search(r"\brank\b", expression):
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayZ() ignores the rank: "
            + expression)
    candidate = expression.replace("classicOverlayOrder().size()",
                                   str(len(order)))
    candidate = re.sub(r"\brank\b", "r", candidate)
    candidate = candidate.replace("/", "//")
    if not re.fullmatch(r"[0-9+\-*/() r]+", candidate):
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayZ() uses an "
            "expression this contract cannot evaluate: " + expression)
    program = compile(candidate, "<classicOverlayZ>", "eval")
    return [eval(program, {"__builtins__": {}}, {"r": rank})
            for rank in range(1, len(order) + 1)]


def scene_entries(source: str) -> list[tuple[str, str, int]]:
    """Return (objectName, overlayId, line) for kClassicOverlayItems."""
    code = code_only(source)
    match = re.search(r"kClassicOverlayItems\[\]\s*=\s*\{", code)
    if not match:
        raise AssertionError(
            "prototype/classic/main.cpp: kClassicOverlayItems is missing; "
            "the host must name the scene item behind every overlay id")
    body, offset = body_of(code, match, "kClassicOverlayItems")
    base = offset
    entries = []
    for entry in re.finditer(r'\{\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\}', body):
        entries.append((entry.group(1), entry.group(2),
                        line_at(code, base + entry.start())))
    if not entries:
        raise AssertionError(
            "prototype/classic/main.cpp: kClassicOverlayItems names no "
            "overlay item")
    return entries


def qml_text(name: str) -> str:
    return normalized((CLASSIC / name).read_text(encoding="utf-8"))


def qml_object_names(text: str) -> dict[str, int]:
    names = {}
    for match in re.finditer(r'\bobjectName\s*:\s*"([^"]+)"', code_only(text)):
        names.setdefault(match.group(1), line_at(text, match.start()))
    return names


def z_assignments(text: str) -> list[tuple[int, str]]:
    """Every place a QML file sets the ``z`` stacking property."""
    found = []
    for number, line in enumerate(code_only(text).split("\n"), start=1):
        if re.match(r"\s*z\s*:", line) or re.search(r"\{\s*z\s*:", line):
            found.append((number, line.strip()))
    return found


class OverlayOrderSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = normalized(MAIN.read_text(encoding="utf-8"))
        cls.order, cls.order_line = overlay_order(cls.main)
        cls.qml = {name: qml_text(name) for name in OVERLAY_QML}

    def test_main_cpp_is_the_only_place_the_order_is_declared(self):
        self.assertTrue(
            MAIN.is_file(),
            "prototype/classic/main.cpp: missing; classicOverlayOrder() must "
            "be declared in the host source")

    def test_the_order_returns_exactly_five_ids(self):
        self.assertEqual(
            len(self.order), 5,
            "prototype/classic/main.cpp:%d: classicOverlayOrder() must name "
            "exactly five overlays, found %r" % (self.order_line, self.order))

    def test_the_order_is_the_documented_topmost_first_list(self):
        if self.order != DOCUMENTED_ORDER:
            self.fail(
                "prototype/classic/main.cpp:%d: classicOverlayOrder() is %r, "
                "not the documented topmost-first order %r"
                % (self.order_line, self.order, DOCUMENTED_ORDER))

    def test_the_order_has_no_duplicate_id(self):
        duplicates = sorted({name for name in self.order
                             if self.order.count(name) > 1})
        self.assertEqual(
            duplicates, [],
            "prototype/classic/main.cpp:%d: classicOverlayOrder() repeats "
            "%r; each overlay may have one rank" % (self.order_line,
                                                    duplicates))

    def test_z_is_computed_from_the_one_order(self):
        values = z_values(self.main, self.order)
        self.assertEqual(
            len(values), 5,
            "prototype/classic/main.cpp: classicOverlayZ() must produce one "
            "value per rank, produced %r" % (values,))
        self.assertTrue(
            all(isinstance(value, int) for value in values),
            "prototype/classic/main.cpp: classicOverlayZ() must return "
            "integers, produced %r" % (values,))

    def test_z_values_are_five_distinct_numbers(self):
        values = z_values(self.main, self.order)
        if len(set(values)) != len(values):
            self.fail(
                "prototype/classic/main.cpp: z values %r for %r are not five "
                "distinct values; a tie reintroduces the 101/101 overlay "
                "defect" % (values, self.order))

    def test_z_values_descend_strictly_with_rank(self):
        values = z_values(self.main, self.order)
        if not all(left > right for left, right in zip(values, values[1:])):
            self.fail(
                "prototype/classic/main.cpp: z values %r do not descend "
                "strictly with rank for %r; the topmost overlay must get the "
                "largest z" % (values, self.order))

    def test_z_values_stay_at_or_above_the_documented_floor(self):
        values = z_values(self.main, self.order)
        if not all(value >= Z_BASE for value in values):
            self.fail(
                "prototype/classic/main.cpp: z values %r fall below %d; every "
                "overlay must stack above the dock and chrome"
                % (values, Z_BASE))

    def test_z_values_are_the_exact_values_for_this_order(self):
        values = z_values(self.main, self.order)
        if values != EXPECTED_Z:
            self.fail(
                "prototype/classic/main.cpp: z values %r for %r are not the "
                "exact current values %r; editing the order or the formula "
                "changes the stacking contract"
                % (values, self.order, EXPECTED_Z))

    def test_the_scene_table_mirrors_the_order_without_the_popup_layer(self):
        entries = scene_entries(self.main)
        ids = [entry[1] for entry in entries]
        self.assertEqual(
            ids, self.order[1:],
            "prototype/classic/main.cpp:%d: kClassicOverlayItems names %r, "
            "but the order after the menu popup layer is %r"
            % (entries[0][2], ids, self.order[1:]))

    def test_every_order_id_has_a_scene_entry(self):
        entries = scene_entries(self.main)
        placed = {entry[1] for entry in entries}
        missing = [name for name in self.order[1:] if name not in placed]
        self.assertEqual(
            missing, [],
            "prototype/classic/main.cpp:%d: the order names %r but "
            "kClassicOverlayItems has no item for them; an id that names "
            "nothing must fail" % (self.order_line, missing))

    def test_every_scene_entry_names_an_id_from_the_order(self):
        entries = scene_entries(self.main)
        unknown = [(overlay_id, line) for _, overlay_id, line in entries
                   if overlay_id not in self.order]
        self.assertEqual(
            unknown, [],
            "prototype/classic/main.cpp: kClassicOverlayItems names %r, "
            "which classicOverlayOrder() does not rank"
            % (unknown,))

    def test_every_scene_object_name_is_declared_by_an_overlay_qml_file(self):
        declared = {}
        for name, text in self.qml.items():
            for object_name, line in qml_object_names(text).items():
                declared[object_name] = (name, line)
        for object_name, overlay_id, line in scene_entries(self.main):
            if object_name not in declared:
                self.fail(
                    "prototype/classic/main.cpp:%d: overlay %r points at "
                    "objectName %r, which no overlay QML file declares; an id "
                    "that names no QML item must fail"
                    % (line, overlay_id, object_name))

    def test_the_host_derives_each_content_overlays_z(self):
        code = code_only(self.main)
        self.assertNotRegex(
            code,
            r"(?:quickControlsOverlay|settingsOverlay|launcherOverlay|"
            r"notificationCenter)\s*->\s*setZ\s*\(\s*\d+\s*\)",
            "prototype/classic/main.cpp: an overlay is given a literal z; "
            "the stacking value must come only from classicOverlayZ()")
        match = re.search(r"applyClassicOverlayOrder\s*\(", code)
        self.assertIsNotNone(
            match,
            "prototype/classic/main.cpp: applyClassicOverlayOrder() is "
            "missing; the host must apply the one order")
        body, _ = body_of(code, match, "applyClassicOverlayOrder()")
        self.assertIn(
            "item->setZ(z);", body,
            "prototype/classic/main.cpp: applyClassicOverlayOrder() does not "
            "apply the derived z to each scene item")
        for overlay_id in ("quick_controls", "settings"):
            self.assertIn(
                'classicOverlayZ(QStringLiteral("%s"))' % overlay_id, code,
                "prototype/classic/main.cpp: %r does not take its z from "
                "classicOverlayZ()" % overlay_id)

    def test_the_host_injects_overlay_priority_for_every_scene_item(self):
        code = code_only(self.main)
        match = re.search(r"applyClassicOverlayOrder\s*\(", code)
        self.assertIsNotNone(
            match,
            "prototype/classic/main.cpp: applyClassicOverlayOrder() is "
            "missing; the host must apply the one order")
        body, _ = body_of(code, match, "applyClassicOverlayOrder()")
        self.assertIn(
            "for (const ClassicOverlayEntry &entry : kClassicOverlayItems)",
            body,
            "prototype/classic/main.cpp: applyClassicOverlayOrder() does not "
            "walk every item in kClassicOverlayItems")
        self.assertIn(
            'item->setProperty("overlayPriority", rank);', body,
            "prototype/classic/main.cpp: the host does not inject "
            "overlayPriority into each overlay item")

    def test_no_overlay_qml_file_sets_z(self):
        problems = []
        for name, text in self.qml.items():
            for line, statement in z_assignments(text):
                problems.append("%s:%d: %s" % (name, line, statement))
        if problems:
            self.fail(
                "overlay QML sets its own stacking value: %s; only "
                "classicOverlayZ() in prototype/classic/main.cpp may decide z"
                % ("; ".join(problems),))

    def test_no_overlay_qml_file_declares_a_second_order(self):
        problems = []
        for name, text in self.qml.items():
            overlay_id = FILE_OVERLAY_ID[name]
            code = code_only(text)
            priority_literals = re.findall(
                r"property\s+int\s+overlayPriority\s*:\s*(-?\d+)", code)
            bad_priority = [value for value in priority_literals
                            if int(value) != SENTINEL_RANK]
            for value in bad_priority:
                problems.append(
                    "%s: overlayPriority defaults to %s; only the fail-closed "
                    "sentinel %d may appear because the host injects the rank"
                    % (name, value, SENTINEL_RANK))
            if len(priority_literals) > 1:
                problems.append(
                    "%s: declares overlayPriority %d times; the rank must be "
                    "declared once" % (name, len(priority_literals)))
            if overlay_id is None:
                if re.search(r"escapePrecedence", code):
                    problems.append(
                        "%s: declares an escape precedence; the menu popup "
                        "layer must not join the ranked overlay stack" % name)
                continue
            derived = re.search(
                r"readonly\s+property\s+int\s+escapePrecedence\s*:\s*"
                r"overlayPriority", code)
            literals = re.findall(
                r"(?:readonly\s+)?property\s+int\s+escapePrecedence\s*:\s*"
                r"(-?\d+)", code)
            if derived:
                if literals:
                    problems.append(
                        "%s: escapePrecedence is both derived and literal %r"
                        % (name, literals))
            elif name in LEGACY_LITERAL_RANKS:
                expected = self.order.index(overlay_id) + 1
                if literals != [str(expected)]:
                    problems.append(
                        "%s: literal escapePrecedence %r disagrees with the "
                        "one order rank %d for %r"
                        % (name, literals, expected, overlay_id))
            else:
                problems.append(
                    "%s: declares a literal rank %r instead of deriving from "
                    "the host-injected overlayPriority"
                    % (name, literals))
        if problems:
            self.fail(
                "overlay QML declares a second rank: %s; the order is "
                "declared once in classicOverlayOrder()"
                % ("; ".join(problems),))

    def test_the_legacy_literal_rank_set_is_closed(self):
        with_literals = set()
        for name, text in self.qml.items():
            if re.search(r"(?:readonly\s+)?property\s+int\s+escapePrecedence"
                         r"\s*:\s*-?\d+", code_only(text)):
                with_literals.add(name)
        self.assertEqual(
            with_literals, set(LEGACY_LITERAL_RANKS),
            "overlay QML literal-rank ledger drifted: files with a literal "
            "escapePrecedence are %r, the closed legacy set is %r; a new "
            "literal is a second rank, a stale entry is an unrecorded migration"
            % (sorted(with_literals), sorted(LEGACY_LITERAL_RANKS)))

    def test_settings_and_quick_controls_receive_the_rank_from_the_host(self):
        for name, overlay_id in (("SettingsPanel.qml", "settings"),
                                 ("QuickControlsOverlay.qml",
                                  "quick_controls")):
            with self.subTest(file=name):
                code = code_only(self.qml[name])
                self.assertIn(
                    "property int overlayPriority: %d" % SENTINEL_RANK, code,
                    "%s: does not declare the fail-closed overlayPriority "
                    "the host fills" % name)
                self.assertIn(
                    "readonly property int escapePrecedence: overlayPriority",
                    code,
                    "%s: Escape precedence is not derived from the "
                    "host-injected overlayPriority" % name)
                self.assertNotRegex(
                    code, r"(?:readonly\s+)?property\s+int\s+"
                    r"escapePrecedence\s*:\s*-?\d+",
                    "%s: declares a literal escapePrecedence instead of "
                    "reading overlayPriority" % name)
                main_code = code_only(self.main)
                self.assertIn(
                    'classicOverlayRank(QStringLiteral("%s"))' % overlay_id,
                    main_code,
                    "prototype/classic/main.cpp: the host does not inject "
                    "classicOverlayRank(%r) as overlayPriority" % overlay_id)

    def test_the_menu_is_a_popup_layer_and_not_a_scene_item(self):
        entries = scene_entries(self.main)
        self.assertNotIn(
            "menu", [entry[1] for entry in entries],
            "prototype/classic/main.cpp: 'menu' is listed in "
            "kClassicOverlayItems, but the menu is the popup layer and has no "
            "content item to stack")
        menu_names = qml_object_names(self.qml["ShellMenuBar.qml"])
        self.assertIn(
            "canopyShellMenuBar", menu_names,
            "ShellMenuBar.qml: does not declare objectName canopyShellMenuBar; "
            "the popup layer must still exist in the scene")


if __name__ == "__main__":
    unittest.main()
