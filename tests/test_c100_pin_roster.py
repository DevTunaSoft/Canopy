"""C100: an unrostered pin fails with the line that rostered it.

``tests/test_c100_pin_audit_live.py`` freezes the pins the audit does not
recompute in ``GAP``.  A pin that is neither recomputed by a ``PinKind`` nor
named there is a failure, but the old message printed only the key::

    in the tree but neither audited nor rostered (1):
        tests/test_x.py:TABLE['']

Read by the author of a PR that added a *correct* pin, that message says "your
change is broken" and nothing else.  #1063 did exactly that: it declared a
second ``RENDERED_VISUAL_SHA256`` (the digest was right) in a module the audit
does not own, and its own foundation job failed with a key and no remedy, so
the stacked #1098 inherited the identical failure.

The roster is a tuple of ``Gap(...)`` entries in the inventory test; this
module holds the mechanism that turns a missing entry into the exact source
line that fixes it, and proves the ordering trap:

* a pin plus its roster entry in one change passes;
* the pin alone fails, naming the entry to add;
* a roster entry with no pin fails, naming the entry to delete;
* the negative control -- a roster that covers everything -- passes, which is
  what shows the check passes because of the roster and not because it cannot
  fail.

Nothing here weakens the gate: the message is the ``AssertionError`` text the
inventory test raises, never a warning.
"""
from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

from tests.test_c100_pin_audit_live import GAP, Gap, discover, flatten
from tools.qa import pin_audit

REPO = Path(__file__).resolve().parents[1]

RENDERED_OWNER = "tests/test_nd041_native_settings_controls_wiring.py"
RENDERED_TABLE = "RENDERED_VISUAL_SHA256"
PANEL = "prototype/classic/SettingsPanel.qml"
OVERLAY = "prototype/classic/QuickControlsOverlay.qml"

# The #1063 pin, reconstructed: the same table name declared a second time in
# a module that is not its PinKind owner.  The value is recomputed below, never
# copied, so the fixture cannot drift from the file it pins.
LATE_MODULE = "tests/test_c100_settings_launch_wiring.py"
LATE_KEY = (LATE_MODULE, RENDERED_TABLE, "")


def rendered_digest(relative: str = PANEL) -> str:
    """sha256 of the rendered half, through the projection's own vocabulary."""

    digest = pin_audit.projection(pin_audit.RENDERED_HALF + ":" + relative)
    if digest is None:
        raise AssertionError(
            "cannot recompute the rendered half of " + relative)
    return digest


def rendered_table() -> dict[str, str]:
    """The owning table, read without importing the module."""

    tree = ast.parse((REPO / RENDERED_OWNER).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if isinstance(target, ast.Name) and target.id == RENDERED_TABLE:
            return dict(ast.literal_eval(node.value))
    raise AssertionError("no " + RENDERED_TABLE + " in " + RENDERED_OWNER)


def gap_from_line(line: str) -> Gap:
    """Paste a printed remedy into the roster tuple and read it back.

    The remedy is a source line, so this compiles it at the indentation the
    roster uses.  A line that does not parse, or that names different fields,
    fails here rather than in a contributor's editor.
    """

    namespace = {"Gap": Gap}
    exec(compile("GAP = (\n%s\n)\n" % line, "<roster remedy>", "exec"),
         namespace)
    entries = namespace["GAP"]
    if len(entries) != 1:
        raise AssertionError("remedy produced %d entries" % len(entries))
    return entries[0]


def remedy_line(text: str) -> str:
    """The ``Gap(...)`` block the failure text prints, de-indented."""

    lines = text.splitlines()
    for index, line in enumerate(lines):
        if not line.lstrip().startswith("Gap("):
            continue
        block = [line[4:]]
        while not block[-1].rstrip().endswith("),"):
            index += 1
            block.append(lines[index][4:])
        return "\n".join(block)
    raise AssertionError("failure text prints no Gap(...) remedy")


class RosterLineTests(unittest.TestCase):
    """The printed remedy is the roster's own syntax, not prose about it."""

    def test_every_roster_line_recreates_its_fields(self):
        self.assertTrue(GAP)
        for gap in GAP.values():
            with self.subTest(pin=gap.key):
                line = pin_audit.gap_source_line(
                    gap.module, gap.table, gap.entry, gap.how, gap.reason,
                    gap.declared)
                self.assertEqual(gap_from_line(line), gap)

    def test_every_roster_line_names_a_supported_projection(self):
        for gap in GAP.values():
            with self.subTest(pin=gap.key):
                kind = gap.how.partition(":")[0]
                self.assertIn(kind, pin_audit.ROSTER_PROJECTIONS)

    def test_an_unknown_projection_fails_closed(self):
        with self.assertRaises(pin_audit.PinAuditError):
            pin_audit.projection("sha512:" + PANEL, REPO)


class RenderedPinTests(unittest.TestCase):
    """RENDERED_VISUAL_SHA256 is sound; a second copy is still unrostered."""

    def test_recorded_rendered_halves_recompute_from_the_files(self):
        table = rendered_table()
        self.assertEqual(sorted(table), ["QuickControlsOverlay.qml",
                                         "SettingsPanel.qml"])
        for name, recorded in sorted(table.items()):
            with self.subTest(file=name):
                self.assertEqual(
                    rendered_digest("prototype/classic/" + name), recorded,
                    "recorded rendered-half pin is stale: " + name)

    def test_scalar_pin_in_another_module_is_discovered(self):
        root = self._late_tree()
        pins, _ = discover(root)
        self.assertIn(LATE_KEY, flatten(pins))

    def test_the_remedy_names_the_pin_the_file_and_the_line(self):
        text = pin_audit.closure_failure_text(
            {LATE_KEY: rendered_digest()}, set(), set(), root=REPO)
        self.assertIsNotNone(text)
        self.assertIn(LATE_MODULE, text)
        self.assertIn(RENDERED_TABLE, text)
        self.assertIn(PANEL, text)
        self.assertIn(pin_audit.RENDERED_HALF + ":" + PANEL, text)
        self.assertIn("add this line to GAP in " + pin_audit.ROSTER_OWNER,
                      text)
        expected = pin_audit.gap_source_line(
            LATE_MODULE, RENDERED_TABLE, "",
            pin_audit.RENDERED_HALF + ":" + PANEL)
        self.assertEqual(remedy_line(text), expected)

    def test_the_printed_remedy_rosters_the_pin(self):
        text = pin_audit.closure_failure_text(
            {LATE_KEY: rendered_digest()}, set(), set(), root=REPO)
        gap = gap_from_line(remedy_line(text))
        self.assertEqual(gap.key, LATE_KEY)
        self.assertEqual(
            pin_audit.projection(gap.how, REPO), rendered_digest(),
            "the rostered projection must reproduce the pin it rosters")
        self.assertIsNone(pin_audit.closure_failure_text(
            {LATE_KEY: rendered_digest()}, set(), {gap.key}, root=REPO))

    def test_a_value_matching_no_file_is_not_guessed(self):
        text = pin_audit.closure_failure_text(
            {LATE_KEY: "0" * 64}, set(), set(), root=REPO)
        self.assertIn("not determinable", text)
        self.assertNotIn(PANEL, text)

    def test_the_remedy_cites_the_declaring_line(self):
        text = pin_audit.closure_failure_text(
            {LATE_KEY: rendered_digest()}, set(), set(), root=REPO,
            declared_at=lambda key: 46)
        self.assertIn("%s:46" % LATE_MODULE, text)

    def _late_tree(self) -> Path:
        root = Path(tempfile.mkdtemp(prefix="pin-roster-"))
        target = root / LATE_MODULE
        target.parent.mkdir(parents=True)
        source = (REPO / "tests" / "test_classic_status_a11y.py").read_text(
            encoding="utf-8")
        target.write_text(
            source + "\n\n%s = (\n    %r\n)\n"
            % (RENDERED_TABLE, rendered_digest()),
            encoding="utf-8")
        return root


class OrderingTrapTests(unittest.TestCase):
    """One change, two files: the pin and the line that trusts it."""

    def setUp(self):
        self.value = rendered_digest()

    def test_pin_and_roster_entry_in_one_change_passes(self):
        self.assertIsNone(pin_audit.closure_failure_text(
            {LATE_KEY: self.value}, set(), {LATE_KEY}, root=REPO))

    def test_pin_without_a_roster_entry_fails_by_name(self):
        text = pin_audit.closure_failure_text(
            {LATE_KEY: self.value}, set(), set(), root=REPO)
        self.assertIsNotNone(text)
        self.assertIn("has no roster entry", text)
        self.assertIn("%s:%s" % (LATE_MODULE, RENDERED_TABLE), text)
        self.assertEqual(gap_from_line(remedy_line(text)).key, LATE_KEY)

    def test_roster_entry_without_the_pin_fails_as_stale(self):
        detail = {LATE_KEY: (pin_audit.RENDERED_HALF + ":" + PANEL, "")}
        text = pin_audit.closure_failure_text(
            {}, set(), {LATE_KEY}, root=REPO, roster_detail=detail)
        self.assertIsNotNone(text)
        self.assertIn("stale", text)
        self.assertIn("%s:%s" % (LATE_MODULE, RENDERED_TABLE), text)
        self.assertIn("delete this line", text)
        self.assertEqual(
            gap_from_line(remedy_line(text)).key, LATE_KEY)
        # ...and removing the entry is the fix.
        self.assertIsNone(pin_audit.closure_failure_text(
            {}, set(), set(), root=REPO))

    def test_negative_control_a_permissive_roster_passes_everything(self):
        """The control that makes the check always pass.

        With a roster that covers every discovered pin the closure is clean;
        with the honest roster it is not.  That difference is the proof that a
        green run comes from the roster, not from a check that cannot fail.
        """

        mine = {LATE_KEY: self.value}
        self.assertIsNotNone(pin_audit.closure_failure_text(
            mine, set(), set(), root=REPO))
        self.assertIsNone(pin_audit.closure_failure_text(
            mine, set(), set(mine), root=REPO))

    def test_an_audited_pin_needs_no_roster_entry(self):
        self.assertIsNone(pin_audit.closure_failure_text(
            {LATE_KEY: self.value}, {LATE_KEY}, set(), root=REPO))


class FailureShapeTests(unittest.TestCase):
    """The text is a failure, and it names every side of the mismatch."""

    def test_the_text_is_a_failure_not_a_warning(self):
        text = pin_audit.closure_failure_text(
            {LATE_KEY: rendered_digest()}, set(), set(), root=REPO)
        self.assertIsNotNone(text)
        self.assertIn("not a warning", text)
        self.assertFalse([line for line in text.splitlines()
                          if line.strip().lower().startswith("warn")])
        # The inventory test asserts on this text, so it fails the gate.
        with self.assertRaises(AssertionError):
            self.assertIsNone(text)

    def test_an_audited_pin_absent_from_the_tree_is_named(self):
        text = pin_audit.closure_failure_text(
            {}, {LATE_KEY}, set(), root=REPO)
        self.assertIn("%s:%s" % (LATE_MODULE, RENDERED_TABLE), text)
        self.assertIn("PinKind", text)

    def test_a_rostered_pin_the_audit_also_recomputes_is_a_conflict(self):
        text = pin_audit.closure_failure_text(
            {LATE_KEY: rendered_digest()}, {LATE_KEY}, {LATE_KEY},
            root=REPO)
        self.assertIn("also recomputed by the audit", text)
        self.assertIn("delete this line", text)

    def test_each_unrostered_pin_gets_its_own_line(self):
        other = ("tests/test_tomorrow.py", "TOMORROW_SHA256", "")
        text = pin_audit.closure_failure_text(
            {LATE_KEY: rendered_digest(), other: "1" * 64}, set(), set(),
            root=REPO)
        self.assertEqual(text.count("  fix:         add this line"), 2)
        for key in (LATE_KEY, other):
            self.assertIn("%s:%s" % (key[0], key[1]), text)

    def test_a_closed_inventory_has_no_message(self):
        self.assertIsNone(pin_audit.closure_failure_text(
            {LATE_KEY: rendered_digest()}, {LATE_KEY}, set(), root=REPO))


if __name__ == "__main__":
    unittest.main()
