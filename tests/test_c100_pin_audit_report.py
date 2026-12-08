"""C100: every pin the tree records must be visible where reviewers read.

``tools/qa/pin_audit.py`` recomputes the pins it can bind to a source file.
The rest are frozen in ``GAP`` by ``tests/test_c100_pin_audit_live.py``, which
also counts them.  Counting a pin is not the same as showing it: a gap that is
in the census and absent from the tool's output is a pin nobody reviews, which
is how "a pin nobody rostered is an authority nobody reviewed" happens.

This module holds the report to the census:

* the report's gap set equals ``GAP``, key for key, by name;
* each group's count, the one-line summary and the exit code equal the
  census's own counts;
* every gap is printed with a reason;
* an ``unverified`` gap says, in the output, that the pin is relied on but not
  recomputed, so a change to it would not be caught automatically;
* an ``unverified`` gap with an empty reason is an error, not a blank line;
* a fake unverified gap added to a temporary copy of the census appears in the
  report, moves the count, and disappears again when it is removed.
"""
from __future__ import annotations

import contextlib
import io
import re
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from typing import Any

from tools.qa import pin_audit

REPO = Path(__file__).resolve().parents[1]

REPORT: Any = None
_CENSUS: Any = None
_BUILDER: Any = None

UNVERIFIED_COUNT, GAP_TOTAL = re.compile(r"(\d+) unverified"), re.compile(r"(\d+) not recomputed")


def unverified_count(text: str) -> int:
    match = UNVERIFIED_COUNT.search(text)
    if match is None:
        raise AssertionError("the report states no unverified count: " + text)
    return int(match.group(1))


def gap_total(text: str) -> int:
    match = GAP_TOTAL.search(text)
    if match is None:
        raise AssertionError("the report states no gap total: " + text)
    return int(match.group(1))


def census() -> Any:
    """The live census module: the roster the report must reproduce."""

    global _CENSUS
    if _CENSUS is None:
        _CENSUS = pin_audit._import_module(REPO / pin_audit.ROSTER_MODULE)
    return _CENSUS


def report() -> Any:
    """The tool's report for this repository, built once per test module."""

    global REPORT
    if REPORT is None:
        REPORT = pin_audit.audit(REPO)
    return REPORT


def render() -> str:
    return pin_audit.render(report())


def builder() -> Any:
    """``tests/test_c100_pin_audit.py``, whose ``build_repo`` makes a full
    temporary tree with every pin kind.  Reused so the poisoned-roster tests
    audit a tree that is otherwise clean."""

    global _BUILDER
    if _BUILDER is None:
        _BUILDER = pin_audit._import_module(
            REPO / "tests/test_c100_pin_audit.py")
    return _BUILDER


def census_text() -> str:
    return (REPO / pin_audit.ROSTER_MODULE).read_text(encoding="utf-8")


def write_census(root: Path, text: str) -> Path:
    path = root / pin_audit.ROSTER_MODULE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def with_extra_gap(text: str, gap_source: str) -> str:
    """Insert a ``Gap`` at the head of ``_GAP``, the way a real addition lands.

    Appending to ``GAP`` would bypass the ``UNVERIFIED`` set the census derives
    from ``_GAP``; editing ``_GAP`` is what a future author actually does.
    """

    marker = "_GAP = (\n"
    if text.count(marker) != 1:
        raise AssertionError("census does not declare _GAP exactly once")
    return text.replace(marker, marker + gap_source, 1)


_TEMPLATE: "str | None" = None


def template() -> Path:
    """One immutable, fully pinned temporary tree per test module."""

    global _TEMPLATE
    if _TEMPLATE is None:
        _TEMPLATE = tempfile.mkdtemp(prefix="pin-report-template-")
        builder().build_repo(Path(_TEMPLATE))
    return Path(_TEMPLATE)


def tearDownModule() -> None:
    global _TEMPLATE
    if _TEMPLATE is not None:
        shutil.rmtree(_TEMPLATE, ignore_errors=True)
        _TEMPLATE = None


class FixtureTree(unittest.TestCase):
    """A clean temporary tree, copied fresh, with a census it can poison."""

    def setUp(self) -> None:
        self._temp = tempfile.mkdtemp(prefix="pin-report-")
        self.root = Path(self._temp)
        shutil.copytree(template(), self.root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".git"))

    def tearDown(self) -> None:
        shutil.rmtree(self._temp, ignore_errors=True)

    def audit(self) -> Any:
        return pin_audit.audit(self.root, blob_reader=self._blob)

    def _blob(self, relative: str) -> "bytes | None":
        path = self.root / relative
        return path.read_bytes() if path.is_file() else None

    def poisoned(self, suffix: str) -> Any:
        write_census(self.root, census_text() + suffix)
        return self.audit()


class InventoryAgreementTests(unittest.TestCase):
    """The report must name exactly the pins the census classifies."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.census, cls.report, cls.text = census(), report(), render()
        cls.mine, cls.roster = {gap.key: gap for gap in cls.report.gaps}, dict(cls.census.GAP)

    def test_report_names_every_census_gap(self):
        """Requirement: no gap may be in the census and invisible in the tool."""

        self.assertEqual(set(self.mine), set(self.roster),
                         "the report and the census disagree about which pins "
                         "are gaps")
        for key in sorted(self.roster):
            module, table, entry = key
            name = ("%s:%s[%s]" % (module, table, entry) if entry
                    else "%s:%s" % (module, table))
            with self.subTest(pin=name):
                self.assertIn(name, self.text, "gap is not printed by name")

    def test_report_gap_count_equals_the_census(self):
        self.assertEqual(len(self.report.gaps), len(self.roster))
        self.assertEqual(self.report.errors, [])
        self.assertEqual(self.report.gap_errors, [])

    def test_groups_partition_the_roster_without_loss(self):
        grouped = self.report.gaps_by_kind
        flat = [gap.key for group in grouped.values() for gap in group]
        self.assertEqual(len(flat), len(set(flat)), "a gap is in two groups")
        self.assertEqual(set(flat), set(self.roster))
        self.assertEqual(sum(len(group) for group in grouped.values()),
                         len(self.roster))

    def test_each_group_count_matches_the_census_how(self):
        expected = Counter(gap.how.split(":")[0] for gap in self.roster.values())
        actual = {kind: len(group)
                  for kind, group in self.report.gaps_by_kind.items()}
        self.assertEqual(actual, dict(expected))
        for kind, count in actual.items():
            with self.subTest(how=kind):
                self.assertIn("[%s] %d gap(s)" % (kind, count), self.text)

    def test_every_gap_is_printed_with_a_reason(self):
        for gap in self.report.gaps:
            with self.subTest(pin=gap.name):
                self.assertTrue(gap.explanation.strip(),
                                "gap printed without a reason")
                self.assertIn(gap.name + "\n    reason: " + gap.explanation,
                              self.text)

    def test_report_and_census_agree_on_how_and_reason(self):
        for key, raw in self.roster.items():
            with self.subTest(pin=key):
                gap = self.mine[key]
                self.assertEqual(gap.how, raw.how)
                self.assertEqual(gap.reason, raw.reason)
                self.assertEqual(gap.declared, raw.declared)

    def test_unverified_count_and_names_agree_with_the_census(self):
        expected, actual = (
            {tuple(key) for key in self.census.UNVERIFIED},
            {gap.key for gap in self.report.unverified_gaps},
        )
        self.assertEqual(actual, expected)
        self.assertEqual(unverified_count(self.text), len(expected))
        for module, table, entry in sorted(expected):
            name = ("%s:%s[%s]" % (module, table, entry) if entry
                    else "%s:%s" % (module, table))
            with self.subTest(pin=name):
                self.assertIn(name, self.text)

    def test_report_says_what_unverified_means(self):
        self.assertIn(pin_audit.UNVERIFIED_MEANING, self.text)
        self.assertIn("would not be caught automatically", self.text)
        self.assertIn("[unverified]", self.text)
        _, _, after = self.text.partition("[unverified]")
        self.assertIn(pin_audit.UNVERIFIED_MEANING, after,
                      "the sentence must sit with the unverified group a "
                      "reviewer reads, not in a preamble")

    def test_inventory_total_adds_up_in_the_output(self):
        self.assertEqual(gap_total(self.text), len(self.roster))
        self.assertIn("Inventory: %d pin(s)" % (len(self.report.pins)
                                                + len(self.report.gaps)),
                      self.text)

    def test_declared_gaps_are_marked_in_the_report(self):
        declared = [gap for gap in self.report.gaps if gap.declared]
        self.assertEqual({(gap.module, gap.table) for gap in declared},
                         set(pin_audit.NOT_AUDITED))
        self.assertIn("declared in NOT_AUDITED: %d" % len(declared),
                      self.text)
        for gap in declared:
            with self.subTest(pin=gap.name):
                self.assertIn(gap.name + "\n    reason: ", self.text)
                self.assertIn("declared: %s:%s" % (gap.module, gap.table),
                              self.text)

    def test_cli_summary_and_exit_code_agree_with_the_census(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = pin_audit.main(["report"])
        output = stream.getvalue()
        self.assertEqual(code, pin_audit.EXIT_OK)
        self.assertEqual(unverified_count(output),
                         len(self.census.UNVERIFIED))
        self.assertNotIn("FAIL CLOSED", output)


class RosterValidationTests(FixtureTree):
    """A roster that cannot be trusted is an error, not a quiet omission."""

    def test_unverified_gap_with_an_empty_reason_is_an_error(self):
        report = self.poisoned(
            '\nGAP[("tests/test_zzz_control.py", "CONTROL_SHA256", "")] = Gap(\n'
            '    "tests/test_zzz_control.py", "CONTROL_SHA256", "",\n'
            '    "unverified", "")\n')
        self.assertTrue(report.gap_errors)
        self.assertTrue(any("empty reason" in error
                            for error in report.gap_errors), report.gap_errors)
        self.assertEqual(report.exit_code("report"), pin_audit.EXIT_ERROR)
        text = pin_audit.render(report)
        self.assertIn("FAIL CLOSED", text)
        self.assertIn("tests/test_zzz_control.py:CONTROL_SHA256", text)

    def test_gap_without_a_how_classification_is_an_error(self):
        report = self.poisoned(
            '\nGAP[("tests/test_zzz_control.py", "CONTROL_SHA256", "")] = Gap(\n'
            '    "tests/test_zzz_control.py", "CONTROL_SHA256", "", "")\n')
        self.assertTrue(any("no 'how' classification" in error
                            for error in report.gap_errors),
                        report.gap_errors)
        self.assertEqual(report.exit_code("check"), pin_audit.EXIT_ERROR)

    def test_gap_how_naming_no_source_is_an_error(self):
        report = self.poisoned(
            '\nGAP[("tests/test_zzz_control.py", "CONTROL_SHA256", "")] = Gap(\n'
            '    "tests/test_zzz_control.py", "CONTROL_SHA256", "", "sha256:")\n')
        self.assertTrue(any("names no source" in error
                            for error in report.gap_errors),
                        report.gap_errors)

    def test_gap_the_audit_recomputes_is_an_error(self):
        """A roster entry for an audited pin contradicts the audit's own work."""

        report = self.poisoned(
            '\nGAP[("tests/test_classic_status_a11y.py",\n'
            '     "BASE_VISUAL_PROJECTION_SHA256", "PreviewWindow.qml")] = Gap(\n'
            '    "tests/test_classic_status_a11y.py",\n'
            '    "BASE_VISUAL_PROJECTION_SHA256", "PreviewWindow.qml",\n'
            '    "sha256:prototype/classic/PreviewWindow.qml")\n')
        self.assertTrue(any("rostered as a gap but the audit recomputes it"
                            in error for error in report.gap_errors),
                        report.gap_errors)
        self.assertEqual(report.exit_code("report"), pin_audit.EXIT_ERROR)

    def test_unverified_set_out_of_step_with_how_is_an_error(self):
        """The census's own two statements of "unverified" must agree."""

        report = self.poisoned("\nUNVERIFIED = frozenset()\n")
        self.assertTrue(any("gap roster disagreement" in error
                            for error in report.gap_errors),
                        report.gap_errors)
        self.assertEqual(report.exit_code("report"), pin_audit.EXIT_ERROR)

    def test_tree_without_a_census_says_so_and_is_not_an_error(self):
        report = self.audit()
        self.assertEqual(report.gaps, [])
        self.assertIsNone(report.gap_source)
        self.assertEqual(report.gap_errors, [])
        self.assertEqual(report.exit_code("report"), pin_audit.EXIT_OK)
        self.assertIn("is not present in this tree", pin_audit.render(report))


class NegativeControlTests(FixtureTree):
    """A fake unverified gap must appear, move the count, and leave."""

    FAKE = ('    Gap("tests/test_zzz_negative_control.py",\n'
            '        "FAKE_UNVERIFIED_SHA256", "", "unverified",\n'
            '        "negative control: relied on but not recomputed"),\n')
    KEY, NAME = (
        ("tests/test_zzz_negative_control.py", "FAKE_UNVERIFIED_SHA256", ""),
        "tests/test_zzz_negative_control.py:FAKE_UNVERIFIED_SHA256",
    )

    def test_fake_unverified_gap_appears_then_the_count_returns(self):
        baseline_census = census_text()
        write_census(self.root, baseline_census)
        baseline = self.audit()
        self.assertEqual(baseline.gap_errors, [])
        self.assertEqual(len(baseline.gaps), len(census().GAP))
        before_gaps, before = len(baseline.gaps), len(baseline.unverified_gaps)

        write_census(self.root, with_extra_gap(baseline_census, self.FAKE))
        poisoned = self.audit()
        self.assertEqual(poisoned.gap_errors, [])
        self.assertEqual(len(poisoned.gaps), before_gaps + 1)
        self.assertEqual(len(poisoned.unverified_gaps), before + 1)
        self.assertIn(self.KEY, {gap.key for gap in poisoned.unverified_gaps})
        text = pin_audit.render(poisoned)
        self.assertIn(self.NAME, text)
        self.assertIn("negative control: relied on but not recomputed", text)
        self.assertEqual(unverified_count(text), before + 1)
        self.assertEqual(gap_total(text), before_gaps + 1)
        self.assertEqual(unverified_count(pin_audit.render(baseline)), before)

        write_census(self.root, baseline_census)
        restored = self.audit()
        self.assertEqual(restored.gap_errors, [])
        self.assertEqual(len(restored.gaps), before_gaps)
        self.assertEqual(len(restored.unverified_gaps), before)
        self.assertNotIn(self.KEY, {gap.key for gap in restored.gaps})
        self.assertNotIn(self.NAME, pin_audit.render(restored))
        self.assertEqual(unverified_count(pin_audit.render(restored)), before)


if __name__ == "__main__":
    unittest.main()
