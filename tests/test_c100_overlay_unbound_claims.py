"""Bind two claims ADR-0004 recorded as unbound, and audit the rest.

This module reads text. It never starts Qt, opens a window, paints a frame or
runs ``main.cpp``, so it cannot prove that the C++ refusal path executes. What
it can prove is narrower and stated per claim:

1. **The fail-closed refusal predicate.** ``main.cpp`` refuses the process when
   the derived overlay ranks are not consecutive or the derived z values are
   not strictly descending (``CLASSIC_OVERLAY_ORDER_FAIL:``, ``return 1``).
   The guard is located in source and its two conditions are read out of the
   expression. The same predicate is then reimplemented here in Python and
   recomputed over the parsed order: the current order passes, a deliberately
   tied order fails both conditions. That proves the *predicate*, not the C++
   execution -- no test here starts the app or observes exit status 1.
2. **The duplicated carrier list.** ``SettingsPanel.qml`` and
   ``QuickControlsOverlay.qml`` each carry the same ``objectName`` array for
   finding the shared focus stack. The ADR calls this the one place a new
   overlay must also be added and notes that nothing tests it. This module
   parses both arrays, requires them to be identical, and requires every name
   to be declared as an ``objectName`` by exactly one Classic QML file. A
   rename in one panel only now fails instead of falling back silently.

It also parses the ADR's own ``## Not bound`` section: a limitation that has
since become bindable and is still listed is a stale claim, and fails. This
branch is stacked on PR #917's head because trunk does not yet contain the
refusal path; PR #925 is also unmerged, so the ADR is absent here and that
check skips with the reason recorded. The stale-entry logic is exercised
against synthetic ADR text so the skip is not a hole.

The module docstring is the claim boundary: predicate, not process; duplicate
list, not focus behaviour; ADR text, not the ADR author's intent.
"""
from __future__ import annotations

from pathlib import Path
import re
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN, SETTINGS, QUICK, ADR, Z_BASE = (
    CLASSIC / "main.cpp",
    CLASSIC / "SettingsPanel.qml",
    CLASSIC / "QuickControlsOverlay.qml",
    ROOT / "docs" / "decisions" / "ADR-0004-overlay-order.md",
    100,
)

# The four content overlays and the Classic file that declares each one. The
# carrier array must name exactly these objectNames; a rename in one file only
# breaks both the array comparison and this mapping.
CARRIER_DECLARING_FILE = {
    "canopyApplicationLauncher": "LauncherOverlay.qml",
    "canopySettingsPanel": "SettingsPanel.qml",
    "canopyNotificationCenterOverlay": "NotificationCenter.qml",
    "canopyQuickControlsOverlay": "QuickControlsOverlay.qml",
}

# Claims this module now binds. If the ADR still lists one under "Not bound",
# the limitation is stale: this test file is executable proof that it is no
# longer untested.
BOUND_CLAIM_PATTERNS = {
    "CLASSIC_OVERLAY_ORDER_FAIL":
        "test_c100_overlay_unbound_claims.py exercises the refusal predicate",
    "objectName` list":
        "test_c100_overlay_unbound_claims.py pins the duplicated carrier list",
}


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def code_only(source: str) -> str:
    """Blank full-line ``//`` comments so they cannot satisfy a check.

    Lines are kept (as empty strings) so offsets and line numbers still refer
    to the original file.
    """
    return "\n".join("" if line.lstrip().startswith("//") else line
                     for line in normalized(source).split("\n"))


def brace_block(source: str, opening: int) -> str:
    """Return the text between the brace at ``opening`` and its match."""
    depth = 0
    for index in range(opening, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening + 1:index]
    raise AssertionError("unbalanced brace at offset %d" % opening)


def named_body(source: str, pattern: str) -> str:
    return named_body_span(source, pattern)[0]


def named_body_span(source: str, pattern: str) -> tuple[str, int]:
    """Return a brace body and the offset where that body starts."""
    code = code_only(source)
    match = re.search(pattern, code)
    if not match:
        raise AssertionError("missing declaration matching " + pattern)
    opening = code.index("{", match.end() - 1)
    return brace_block(code, opening), opening + 1


def guard_block(source: str):
    """Return (start_line, end_line, text) for the refusal block, 1-based."""
    lines, start = normalized(source).split("\n"), None
    for index, line in enumerate(lines):
        if ("if (!applyClassicOverlayOrder" in line
                and not line.lstrip().startswith("//")):
            start = index
            break
    if start is None:
        return None
    depth = 0
    for index in range(start, len(lines)):
        depth += lines[index].count("{") - lines[index].count("}")
        if index > start and depth == 0:
            return start + 1, index + 1, "\n".join(lines[start:index + 1])
    return None


def overlay_order(source: str) -> list[str]:
    body = named_body(source, r"classicOverlayOrder\s*\(\s*\)\s*\{")
    return re.findall(r'QStringLiteral\("([^"]+)"\)', body)


def scene_items(source: str) -> list[tuple[str, str]]:
    body = named_body(source, r"kClassicOverlayItems\[\]\s*=\s*\{")
    return re.findall(r'\{\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\}', body)


def carrier_list(source: str) -> tuple[list[str], int]:
    """Return the objectNames ``overlayStack()`` tries, and the line they sit on."""
    body, offset = named_body_span(
        source, r"\bfunction\s+" + re.escape("overlayStack") + r"\s*\(")
    match = re.search(r"var\s+names\s*=\s*\[(.*?)\]", body, re.S)
    if not match:
        raise AssertionError("overlayStack() has no names array")
    line = code_only(source)[:offset + match.start()].count("\n") + 1
    return re.findall(r'"([^"]+)"', match.group(1)), line


def declared_object_names(source: str) -> set[str]:
    return set(re.findall(r'objectName\s*:\s*"([^"]+)"', code_only(source)))


def order_pairs(order: list[str], content_ids: list[str]) -> list[tuple[int, int]]:
    """Mirror the guard's inputs: menu first, then each content overlay."""
    ranks = {name: index + 1 for index, name in enumerate(order)}

    def rank(name: str) -> int:
        return ranks.get(name, 0)

    def z(name: str) -> int:
        return Z_BASE + (len(order) - rank(name)) if rank(name) else 0

    pairs = [(rank("menu"), z("menu"))]
    pairs.extend((rank(name), z(name)) for name in content_ids)
    return pairs


def predicate_failures(pairs: list[tuple[int, int]]) -> list[tuple[str, str]]:
    """Recompute ``rank != previousRank + 1 || z >= previousZ`` over pairs."""
    failures = []
    previous_rank, previous_z = pairs[0]
    for row, (rank, z) in enumerate(pairs[1:], start=1):
        if rank != previous_rank + 1:
            failures.append(("consecutive",
                             "row %d: rank %d does not follow rank %d"
                             % (row, rank, previous_rank)))
        if z >= previous_z:
            failures.append(("descending",
                             "row %d: z %d is not strictly below z %d"
                             % (row, z, previous_z)))
        previous_rank, previous_z = rank, z
    return failures


def guard_violations(
        source: str,
        label: str = "prototype/classic/main.cpp") -> list[str]:
    """Return every way the refusal path fails its source contract."""
    problems, code, block = [], code_only(source), guard_block(source)
    if block is None:
        return ["%s: no `if (!applyClassicOverlayOrder(...))` refusal block"
                % label]
    start, end, body = block

    order_line = None
    for number, line in enumerate(code.split("\n"), start=1):
        if re.search(r"static const QStringList &classicOverlayOrder\s*\(", line):
            order_line = number
            break
    main_line = None
    for number, line in enumerate(code.split("\n"), start=1):
        if re.match(r"int main\s*\(", line):
            main_line = number
            break
    if order_line is None:
        problems.append("%s: classicOverlayOrder() is not defined" % label)
    elif start <= order_line or (main_line is not None and start <= main_line):
        problems.append(
            "%s:%d: refusal block is not after classicOverlayOrder() and inside "
            "main(); the order must be computed before it is checked"
            % (label, start))

    if "CLASSIC_OVERLAY_ORDER_FAIL:" not in body:
        problems.append("%s:%d: refusal block does not name the diagnostic "
                        "prefix CLASSIC_OVERLAY_ORDER_FAIL:"
                        % (label, start))
    if "qCritical()" not in body:
        problems.append("%s:%d: refusal block does not write the reason with "
                        "qCritical()" % (label, start))
    if "return 1;" not in body:
        problems.append("%s:%d: refusal block does not exit nonzero (`return 1;`)"
                        % (label, start))
    if "applyClassicOverlayOrder(window, &orderReason)" not in body:
        problems.append("%s:%d: refusal block does not call "
                        "applyClassicOverlayOrder(window, &orderReason)"
                        % (label, start))

    condition = re.search(
        r"if\s*\(\s*rank\s*!=\s*previousRank\s*\+\s*1\s*\|\|\s*"
        r"z\s*>=\s*previousZ\s*\)", code)
    if not condition:
        condition_line = start
        problems.append(
            "%s:%d: guard condition is not the fail-closed predicate: expected "
            "`rank != previousRank + 1` (consecutive ranks) and `z >= previousZ` "
            "(strictly descending z) joined by `||`"
            % (label, condition_line))
    else:
        condition_line = code[:condition.start()].count("\n") + 1
        if not re.search(r"rank\s*!=\s*previousRank\s*\+\s*1",
                         condition.group(0)):
            problems.append("%s:%d: guard does not test consecutive ranks"
                            % (label, condition_line))
        if not re.search(r"z\s*>=\s*previousZ", condition.group(0)):
            problems.append("%s:%d: guard does not test strictly descending z"
                            % (label, condition_line))

    if '"order is not strictly topmost-first at "' not in code:
        problems.append("%s:%d: refusal reason does not name the failing "
                        "overlay (`order is not strictly topmost-first at `)"
                        % (label, start))
    if "previousRank = classicOverlayRank(QStringLiteral(\"menu\"))" not in code:
        problems.append("%s:%d: guard does not seed previousRank from the menu "
                        "rank" % (label, start))
    if "previousZ = classicOverlayZ(QStringLiteral(\"menu\"))" not in code:
        problems.append("%s:%d: guard does not seed previousZ from the menu z"
                        % (label, start))
    if '"CLASSIC_OVERLAY_ORDER_OK: one ordering drives z and focus rank"' not in \
            "\n".join(normalized(source).split("\n")[end - 1:end + 3]):
        problems.append("%s:%d: refusal block has no success path after the "
                        "guard" % (label, end))

    try:
        order = overlay_order(source)
        items = scene_items(source)
    except AssertionError as error:
        problems.append("%s: %s" % (label, error))
        return problems
    if order[:1] != ["menu"]:
        problems.append("%s: classicOverlayOrder() does not start with `menu`"
                        % label)
    if [overlay_id for _, overlay_id in items] != order[1:]:
        problems.append(
            "%s: kClassicOverlayItems order %s does not mirror "
            "classicOverlayOrder() %s minus `menu`"
            % (label, [overlay_id for _, overlay_id in items], order[1:]))
    return problems


def carrier_violations(
    classic_dir: Path,
    settings_label: str = "prototype/classic/SettingsPanel.qml",
    quick_label: str = "prototype/classic/QuickControlsOverlay.qml",
) -> list[str]:
    """Return every way the duplicated carrier arrays disagree or name nothing."""
    problems = []
    settings_source = (classic_dir / "SettingsPanel.qml").read_text(
        encoding="utf-8")
    quick_source = (classic_dir / "QuickControlsOverlay.qml").read_text(
        encoding="utf-8")
    try:
        settings_names, settings_line = carrier_list(settings_source)
    except AssertionError as error:
        return ["%s: %s" % (settings_label, error)]
    try:
        quick_names, quick_line = carrier_list(quick_source)
    except AssertionError as error:
        return ["%s: %s" % (quick_label, error)]

    if settings_names != quick_names:
        problems.append(
            "%s:%d: carrier list %s is not identical to %s:%d: %s"
            % (settings_label, settings_line, settings_names,
               quick_label, quick_line, quick_names))
    if len(settings_names) != len(set(settings_names)):
        problems.append("%s:%d: carrier list repeats a name: %s"
                        % (settings_label, settings_line, settings_names))

    declarations = {}
    for qml in sorted(classic_dir.glob("*.qml")):
        declarations[qml.name] = declared_object_names(
            qml.read_text(encoding="utf-8"))

    for qml_name, names in (("SettingsPanel.qml", settings_names),
                            ("QuickControlsOverlay.qml", quick_names)):
        label, line = (
            settings_label if qml_name == "SettingsPanel.qml" else quick_label,
            settings_line if qml_name == "SettingsPanel.qml" else quick_line,
        )
        for name in names:
            owners = [file for file, declared in declarations.items()
                      if name in declared]
            if not owners:
                problems.append(
                    "%s:%d: carrier %r is declared by no Classic QML "
                    "(renamed in one file only?)" % (label, line, name))
            elif CARRIER_DECLARING_FILE.get(name) not in owners:
                problems.append(
                    "%s:%d: carrier %r is declared by %s, not by the file the "
                    "carrier map expects (%s)"
                    % (label, line, name, owners,
                       CARRIER_DECLARING_FILE.get(name)))
            elif len(owners) != 1:
                problems.append(
                    "%s:%d: carrier %r is declared by more than one QML: %s"
                    % (label, line, name, owners))

    main_source = (classic_dir / "main.cpp").read_text(encoding="utf-8")
    try:
        scene_names = [object_name for object_name, _ in scene_items(main_source)]
    except AssertionError as error:
        return problems + ["prototype/classic/main.cpp: %s" % error]
    if set(scene_names) != set(settings_names):
        problems.append(
            "%s:%d: carrier names %s do not match the scene table objectNames "
            "%s in prototype/classic/main.cpp"
            % (settings_label, settings_line, settings_names, scene_names))
    missing = [name for name in CARRIER_DECLARING_FILE if name not in settings_names]
    if missing:
        problems.append(
            "%s:%d: carrier list omits scene overlays %s; an overlay missing "
            "from it falls back to its own carrier"
            % (settings_label, settings_line, missing))
    return problems


def not_bound_entries(source: str) -> list[tuple[int, str]]:
    """Return (line, joined bullet text) for the ADR's ``## Not bound`` section."""
    lines, start = normalized(source).split("\n"), None
    for index, line in enumerate(lines):
        if line.strip() == "## Not bound":
            start = index
            break
    if start is None:
        return []
    entries, current = [], None
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if line.startswith("## "):
            break
        if line.startswith("- "):
            if current:
                entries.append(current)
            current = [index + 1, line[2:].strip()]
        elif current and line.strip():
            current[1] += " " + line.strip()
    if current:
        entries.append(current)
    return [(line, text) for line, text in entries]


def stale_not_bound_claims(
    source: str,
    label: str = "docs/decisions/ADR-0004-overlay-order.md",
) -> list[str]:
    """Flag 'Not bound' bullets this test file now binds."""
    problems = []
    for line, text in not_bound_entries(source):
        for pattern, why in BOUND_CLAIM_PATTERNS.items():
            if pattern in text:
                problems.append(
                    "%s:%d: 'Not bound' still lists %r, but %s; the limitation "
                    "is stale and must be removed or rebound"
                    % (label, line, pattern, why))
    return problems


def copy_classic(destination: Path) -> Path:
    """Copy main.cpp and every QML file into a scratch Classic directory."""
    scratch = destination / "classic"
    scratch.mkdir(parents=True)
    (scratch / "main.cpp").write_text(MAIN.read_text(encoding="utf-8"),
                                      encoding="utf-8")
    for qml in CLASSIC.glob("*.qml"):
        (scratch / qml.name).write_text(qml.read_text(encoding="utf-8"),
                                        encoding="utf-8")
    return scratch


class RefusalPathTests(unittest.TestCase):
    """Claim 1: the guard exists, names both conditions, exits nonzero."""

    @classmethod
    def setUpClass(cls):
        cls.source = MAIN.read_text(encoding="utf-8")
        cls.code, cls.block = code_only(cls.source), guard_block(cls.source)

    def test_guard_exists_inside_main_after_the_order_is_computed(self):
        self.assertIsNotNone(
            self.block,
            "%s: no `if (!applyClassicOverlayOrder(...))` refusal block"
            % MAIN)
        start = self.block[0]
        order_line = self.assert_contains_line(
            r"static const QStringList &classicOverlayOrder\s*\(", MAIN)
        main_line = self.assert_contains_line(r"^int main\s*\(", MAIN)
        self.assertGreater(
            start, order_line,
            "%s:%d: refusal block precedes classicOverlayOrder() at line %d, so "
            "it cannot check the computed order" % (MAIN, start, order_line))
        self.assertGreater(
            start, main_line,
            "%s:%d: refusal block is outside main(); it must run before the "
            "window loop" % (MAIN, start))

    def assert_contains_line(self, pattern: str, path: Path) -> int:
        for number, line in enumerate(self.code.split("\n"), start=1):
            if re.search(pattern, line):
                return number
        self.fail("%s: no line matching %r" % (path, pattern))

    def test_guard_names_the_diagnostic_prefix(self):
        self.assertIn(
            "CLASSIC_OVERLAY_ORDER_FAIL:", self.block[2],
            "%s:%d: refusal block does not name CLASSIC_OVERLAY_ORDER_FAIL:"
            % (MAIN, self.block[0]))

    def test_guard_writes_the_reason_before_exiting(self):
        self.assertIn(
            "qCritical()", self.block[2],
            "%s:%d: refusal block does not write the reason with qCritical()"
            % (MAIN, self.block[0]))
        self.assertLess(
            self.block[2].index("qCritical()"),
            self.block[2].index("return 1;"),
            "%s:%d: refusal block exits before writing the reason"
            % (MAIN, self.block[0]))

    def test_guard_exits_nonzero(self):
        self.assertIn(
            "return 1;", self.block[2],
            "%s:%d: refusal block does not `return 1;`" % (MAIN, self.block[0]))
        self.assertNotIn(
            "return 0;", self.block[2],
            "%s:%d: refusal block exits zero on a refused order"
            % (MAIN, self.block[0]))

    def test_guard_lists_the_consecutive_rank_condition(self):
        condition = self.condition()
        self.assertRegex(
            condition, r"rank\s*!=\s*previousRank\s*\+\s*1",
            "%s:%d: guard does not test consecutive ranks "
            "(`rank != previousRank + 1`)" % (MAIN, self.condition_line()))

    def test_guard_lists_the_strictly_descending_z_condition(self):
        condition = self.condition()
        self.assertRegex(
            condition, r"z\s*>=\s*previousZ",
            "%s:%d: guard does not test strictly descending z "
            "(`z >= previousZ`)" % (MAIN, self.condition_line()))

    def test_guard_joins_both_conditions_in_one_refusal(self):
        condition = self.condition()
        self.assertIn(
            "||", condition,
            "%s:%d: guard conditions are not joined, so one can pass while the "
            "other fails unnoticed" % (MAIN, self.condition_line()))

    def test_guard_is_fail_closed_not_inverted(self):
        condition = self.condition()
        self.assertNotRegex(
            condition, r"rank\s*==\s*previousRank|z\s*<=\s*previousZ",
            "%s:%d: guard accepts the order it should refuse (condition looks "
            "inverted)" % (MAIN, self.condition_line()))
        problems = guard_violations(self.source)
        self.assertEqual(
            [], problems,
            "\n".join(problems) or "%s: guard contract is clean" % MAIN)

    def test_scene_table_mirrors_the_order_without_the_popup_layer(self):
        order, items = overlay_order(self.source), scene_items(self.source)
        self.assertEqual(
            ["menu", "launcher", "quick_controls", "settings", "notifications"],
            order,
            "%s: classicOverlayOrder() is not the documented topmost-first "
            "list" % MAIN)
        self.assertEqual(
            order[1:], [overlay_id for _, overlay_id in items],
            "%s: kClassicOverlayItems does not mirror the order minus `menu`"
            % MAIN)

    def test_current_order_passes_the_recomputed_predicate(self):
        order, content = (
            overlay_order(self.source),
            [overlay_id for _, overlay_id in scene_items(self.source)],
        )
        failures = predicate_failures(order_pairs(order, content))
        self.assertEqual(
            [], failures,
            "%s:%d: the current order fails the guard predicate: %s"
            % (MAIN, self.condition_line(), failures))

    def test_a_deliberately_tied_order_fails_both_conditions(self):
        order, content = (
            overlay_order(self.source),
            [overlay_id for _, overlay_id in scene_items(self.source)],
        )
        pairs = order_pairs(order, content)
        # Tie quick_controls and settings at one rank, and leave the remaining
        # rows where they were, so both halves of the guard see a violation.
        tied = [pairs[0], pairs[1], (3, 102), (3, 102), (5, 100)]
        failures = predicate_failures(tied)
        kinds = {kind for kind, _ in failures}
        self.assertIn(
            "consecutive", kinds,
            "%s:%d: tied rank 3/3 did not trip the consecutive-rank condition: "
            "%s" % (MAIN, self.condition_line(), failures))
        self.assertIn(
            "descending", kinds,
            "%s:%d: tied z 102/102 did not trip the descending-z condition: %s"
            % (MAIN, self.condition_line(), failures))

    def condition(self) -> str:
        match = re.search(
            r"if\s*\(\s*rank\s*!=\s*previousRank\s*\+\s*1\s*\|\|\s*"
            r"z\s*>=\s*previousZ\s*\)", self.code)
        if not match:
            self.fail(
                "%s:%d: guard condition is not the fail-closed predicate "
                "`rank != previousRank + 1 || z >= previousZ`"
                % (MAIN, self.block[0]))
        return match.group(0)

    def condition_line(self) -> int:
        match = re.search(r"if\s*\(\s*rank\s*!=\s*previousRank", self.code)
        return self.code[:match.start()].count("\n") + 1 if match else self.block[0]


class CarrierListTests(unittest.TestCase):
    """Claim 2: the two panels claim the same carrier names."""

    @classmethod
    def setUpClass(cls):
        cls.settings_source, cls.quick_source = (
            SETTINGS.read_text(encoding="utf-8"),
            QUICK.read_text(encoding="utf-8"),
        )
        cls.settings_names, cls.settings_line = carrier_list(cls.settings_source)
        cls.quick_names, cls.quick_line = carrier_list(cls.quick_source)

    def test_settings_panel_claims_four_carriers(self):
        self.assertEqual(
            ["canopyApplicationLauncher", "canopySettingsPanel",
             "canopyNotificationCenterOverlay", "canopyQuickControlsOverlay"],
            self.settings_names,
            "%s:%d: overlayStack() no longer claims the four scene overlays: %s"
            % (SETTINGS, self.settings_line, self.settings_names))

    def test_quick_controls_claims_the_same_four_carriers(self):
        self.assertEqual(
            self.settings_names, self.quick_names,
            "%s:%d: carrier list %s differs from %s:%d: %s; the duplication is "
            "no longer identical"
            % (QUICK, self.quick_line, self.quick_names,
               SETTINGS, self.settings_line, self.settings_names))

    def test_both_lists_are_identical_as_a_set(self):
        self.assertEqual(
            set(self.settings_names), set(self.quick_names),
            "%s:%d and %s:%d disagree on the carrier names"
            % (SETTINGS, self.settings_line, QUICK, self.quick_line))

    def test_every_claimed_name_is_declared_by_the_expected_qml(self):
        declarations = {}
        for qml in sorted(CLASSIC.glob("*.qml")):
            declarations[qml.name] = declared_object_names(
                qml.read_text(encoding="utf-8"))
        for name in self.settings_names:
            expected = CARRIER_DECLARING_FILE.get(name)
            self.assertIsNotNone(
                expected,
                "%s:%d: carrier %r has no declaring file in the map"
                % (SETTINGS, self.settings_line, name))
            owners = [file for file, declared in declarations.items()
                      if name in declared]
            self.assertEqual(
                [expected], owners,
                "%s:%d: carrier %r should be declared only by %s, found %s"
                % (SETTINGS, self.settings_line, name, expected, owners))

    def test_each_name_is_declared_exactly_once(self):
        for name in self.settings_names:
            count = sum(
                qml.read_text(encoding="utf-8").count(
                    'objectName: "%s"' % name)
                for qml in CLASSIC.glob("*.qml"))
            self.assertEqual(
                1, count,
                "%s:%d: carrier %r is declared %d times; a duplicate objectName "
                "makes the lookup ambiguous"
                % (SETTINGS, self.settings_line, name, count))

    def test_carrier_list_matches_the_cpp_scene_table(self):
        scene = [object_name for object_name, _ in
                 scene_items(MAIN.read_text(encoding="utf-8"))]
        self.assertEqual(
            sorted(scene), sorted(self.settings_names),
            "%s:%d: carrier names %s do not match the scene table objectNames "
            "%s" % (SETTINGS, self.settings_line,
                    self.settings_names, scene))

    def test_live_carrier_contract_reports_no_violations(self):
        problems = carrier_violations(CLASSIC)
        self.assertEqual(
            [], problems,
            "\n".join(problems) or "%s: carrier contract is clean" % SETTINGS)


class StaleAdrTests(unittest.TestCase):
    """Claim 3: the ADR's own 'Not bound' list does not outlive its truth."""

    def test_not_bound_entries_are_parsed_from_the_adr(self):
        if not ADR.is_file():
            self.skipTest(
                "%s is absent at this head: PR #925 "
                "(docs/adr-0004-overlay-order-20261203) is not merged. Nothing "
                "to audit; the stale-entry logic runs against a synthetic ADR "
                "in test_a_stale_not_bound_entry_is_rejected."
                % ADR)
        entries = not_bound_entries(ADR.read_text(encoding="utf-8"))
        self.assertTrue(
            entries,
            "%s: ADR-0004 has no parsable '## Not bound' bullets" % ADR)

    def test_no_listed_claim_is_stale_when_the_adr_is_present(self):
        if not ADR.is_file():
            self.skipTest(
                "%s is absent at this head: PR #925 is not merged, so the "
                "ADR's list cannot be checked live; see the synthetic control."
                % ADR)
        problems = stale_not_bound_claims(ADR.read_text(encoding="utf-8"))
        self.assertEqual(
            [], problems,
            "\n".join(problems)
            or "%s: no 'Not bound' claim is stale" % ADR)

    def test_a_stale_not_bound_entry_is_rejected(self):
        synthetic = (
            "# ADR-0004: synthetic\n\n"
            "## Not bound\n\n"
            "- The fail-closed refusal at `main.cpp:3988-3992`\n"
            "  (`CLASSIC_OVERLAY_ORDER_FAIL`, exit 1) is implemented but no\n"
            "  test exercises it.\n"
            "- The pixel counts in `manifest.json` cannot be recomputed.\n"
        )
        problems = stale_not_bound_claims(synthetic)
        self.assertTrue(
            any("CLASSIC_OVERLAY_ORDER_FAIL" in problem for problem in problems),
            "docs/decisions/ADR-0004-overlay-order.md:5 (synthetic) still lists "
            "the refusal as unbound after this module binds it, but the audit "
            "returned: %s" % problems)
        self.assertTrue(
            any("stale" in problem for problem in problems),
            "docs/decisions/ADR-0004-overlay-order.md:5 (synthetic) stale claim "
            "was not described as stale: %s" % problems)
        self.assertFalse(
            any("pixel counts" in problem for problem in problems),
            "docs/decisions/ADR-0004-overlay-order.md:7 (synthetic) control "
            "flagged an unrelated claim: %s" % problems)


class NegativeControlTests(unittest.TestCase):
    """The contract must fail on an edited copy, not only on the real files."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.classic = copy_classic(Path(self.temp.name))

    def test_unmodified_scratch_copy_passes(self):
        self.assertEqual(
            [], carrier_violations(self.classic),
            "scratch copy of %s fails before any edit; the control is invalid"
            % CLASSIC)
        scratch_source = (self.classic / "main.cpp").read_text(encoding="utf-8")
        block = guard_block(scratch_source) or (0, 0, "")
        self.assertEqual(
            [], guard_violations(scratch_source),
            "scratch copy of %s:%d fails before any edit; the control is invalid"
            % (MAIN, block[0]))

    def test_a_renamed_carrier_in_one_qml_is_rejected(self):
        path = self.classic / "SettingsPanel.qml"
        source = path.read_text(encoding="utf-8")
        source = source.replace('"canopyQuickControlsOverlay"',
                                '"canopyQuickControlsRenamed"', 1)
        path.write_text(source, encoding="utf-8")
        problems = carrier_violations(self.classic)
        expected = ("SettingsPanel.qml:%d: carrier list"
                    % carrier_list(source)[1])
        self.assertTrue(
            any(expected in problem for problem in problems),
            "renaming the carrier in SettingsPanel.qml only was not reported "
            "against %r; got: %s" % (expected, problems))
        self.assertTrue(
            any("canopyQuickControlsRenamed" in problem for problem in problems),
            "%s:%d: renamed carrier was not named in the failure: %s"
            % (SETTINGS, carrier_list(source)[1], problems))

    def test_an_inverted_guard_condition_is_rejected(self):
        path = self.classic / "main.cpp"
        source = path.read_text(encoding="utf-8")
        inverted = source.replace(
            "if (rank != previousRank + 1 || z >= previousZ) {",
            "if (rank == previousRank + 1 || z <= previousZ) {")
        self.assertNotEqual(
            source, inverted,
            "%s:%d: could not invert the guard condition; the control did not "
            "edit the file" % (MAIN, (guard_block(source) or (0, 0, ""))[0]))
        path.write_text(inverted, encoding="utf-8")
        problems, block = guard_violations(inverted), guard_block(inverted) or (0, 0, "")
        self.assertTrue(
            any("fail-closed predicate" in problem for problem in problems),
            "%s:%d: inverted guard was not reported as a broken predicate: %s"
            % (MAIN, block[0], problems))
        self.assertTrue(
            any("main.cpp:%d" % block[0] in problem
                for problem in problems),
            "%s:%d: inverted guard failure does not name main.cpp and its block "
            "line: %s" % (MAIN, block[0], problems))


if __name__ == "__main__":
    unittest.main()
