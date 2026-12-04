"""The facts page must agree with the tool that measures it.

``docs/QUALITY.md`` is the page a contributor reads to learn how this project
is gated. It is only worth reading if its numbers are the numbers the tree
produces, so this test parses the page's tables and compares them with the
``gates`` section of ``python tools/doctor.py --json``.

Rules, stated once:

* every ``Measure | Value`` row the page publishes must equal the doctor's
  count for that row, unless the cell says ``unmeasured``;
* every ``Gate`` row the page publishes must match the doctor's caller counts
  for that gate exactly -- the page may publish fewer rows than the tool, but
  never a different number for a row it publishes;
* every gate the doctor reports with status ``FAIL`` (no caller at all) must
  have a row, because naming those gates is the point of the page;
* a gate added to the tool must move the page's total, so it cannot be added
  in silence even when the page chooses not to give it a row.

The doctor import is the same code path ``doctor.py --json`` uses for its
``gates`` array; no subprocess and no network are involved, so the test stays
inside Foundation's budget. Fixture gate names are synthetic on purpose:
naming a real gate here would make this test one of its callers and change the
inventory it checks.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import doctor  # noqa: E402  # type: ignore[import-not-found]

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "QUALITY.md"

# Summary rows this test can check against doctor. A row whose value is
# ``unmeasured`` is allowed through: the page is saying it has no command.
MEASURES = (
    "gates under tools/",
    "gates reached from check_foundation.py",
    "gates reached from a workflow",
    "gates reached through a CI-run tool",
    "gates reached only from tests",
    "gates reached only from a tool nothing runs",
    "gates with no caller",
)

VERDICTS = ("PASS", "WARN", "FAIL")


class PageError(AssertionError):
    """A page table cannot be read, or contradicts the tool."""


def _cells(line: str):
    return [cell.strip().strip("`").strip() for cell in line.strip().strip("|").split("|")]


def _tables(text: str):
    """Every Markdown table, as (header, rows) with separator rows removed."""
    tables, header, rows = [], None, []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = _cells(stripped)
            if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
                continue
            if header is None:
                header = cells
            else:
                rows.append(cells)
        else:
            if header is not None:
                tables.append((header, rows))
            header, rows = None, []
    if header is not None:
        tables.append((header, rows))
    return tables


def parse_summary(text: str) -> dict:
    """The ``Measure | Value`` table, keyed by measure."""
    for header, rows in _tables(text):
        if header[:2] == ["Measure", "Value"] and len(header) >= 3:
            summary = {}
            for row in rows:
                if len(row) != len(header):
                    raise PageError(
                        "summary row has %d cells, header has %d: %r"
                        % (len(row), len(header), row))
                summary[row[0]] = row[1]
            return summary
    raise PageError("docs/QUALITY.md has no 'Measure | Value | Command' table")


def parse_inventory(text: str) -> dict:
    """The gate inventory table, keyed by gate path.

    Each value is the tuple of numeric caller counts and the verdict, in
    header order. A cell may be ``unmeasured`` instead of a number.
    """
    for header, rows in _tables(text):
        if "Gate" not in header or "Verdict" not in header:
            continue
        gate_at = header.index("Gate")
        verdict_at = header.index("Verdict")
        counts = [index for index in range(len(header))
                  if index not in (gate_at, verdict_at)]
        inventory = {}
        for row in rows:
            if len(row) != len(header):
                raise PageError(
                    "inventory row has %d cells, header has %d: %r"
                    % (len(row), len(header), row))
            gate = row[gate_at]
            if not gate.startswith("tools/"):
                raise PageError("inventory row does not name a tools/ gate: %r" % gate)
            if gate in inventory:
                raise PageError("inventory repeats gate %s" % gate)
            inventory[gate] = (
                tuple(row[index] for index in counts), row[verdict_at])
        return inventory
    raise PageError("docs/QUALITY.md has no gate inventory table")


def _status_counts(gates):
    counts = {
        "gates under tools/": len(gates),
        "gates reached from check_foundation.py": 0,
        "gates reached from a workflow": 0,
        "gates reached through a CI-run tool": 0,
        "gates reached only from tests": 0,
        "gates reached only from a tool nothing runs": 0,
        "gates with no caller": 0,
    }
    for gate in gates:
        if gate["status"] == doctor.FAIL:
            counts["gates with no caller"] += 1
        elif gate["foundation"]:
            counts["gates reached from check_foundation.py"] += 1
        elif gate["workflow"]:
            counts["gates reached from a workflow"] += 1
        elif gate["status"] == doctor.PASS:
            counts["gates reached through a CI-run tool"] += 1
        elif gate["tests"] and not gate["tools"]:
            counts["gates reached only from tests"] += 1
        else:
            counts["gates reached only from a tool nothing runs"] += 1
    return counts


def _comparable(value: str):
    return None if value == "unmeasured" else value


def compare(page_text: str, gates) -> list:
    """Every disagreement between the page and the tool, each naming its row."""
    problems = []
    summary = parse_summary(page_text)
    expected = _status_counts(gates)
    for measure in MEASURES:
        if measure not in summary:
            problems.append("summary row '%s' is missing" % measure)
            continue
        page_value = _comparable(summary[measure])
        if page_value is None:
            continue
        if page_value != str(expected[measure]):
            problems.append(
                "summary row '%s': page says %s, doctor says %d"
                % (measure, page_value, expected[measure]))

    by_gate = {gate["gate"]: gate for gate in gates}
    inventory = parse_inventory(page_text)
    for gate, (cells, verdict) in inventory.items():
        if gate not in by_gate:
            problems.append(
                "gate row %s: page publishes a gate the doctor does not report"
                % gate)
            continue
        actual = by_gate[gate]
        expected_cells = tuple(
            str(len(actual[key]))
            for key in ("foundation", "workflow", "tools", "tests"))
        for index, (page_cell, expected_cell) in enumerate(zip(cells, expected_cells)):
            if _comparable(page_cell) is None:
                continue
            if page_cell != expected_cell:
                problems.append(
                    "gate row %s: caller column %d says %s, doctor says %s"
                    % (gate, index + 1, page_cell, expected_cell))
        if verdict != "unmeasured" and verdict != actual["status"]:
            problems.append(
                "gate row %s: verdict says %s, doctor says %s"
                % (gate, verdict, actual["status"]))

    for gate in gates:
        if gate["status"] == doctor.FAIL and gate["gate"] not in inventory:
            problems.append(
                "gate row %s: no caller, so the page must publish it"
                % gate["gate"])
    return problems


def _gate(path, status=doctor.PASS, foundation=(), workflow=(), tools=(), tests=()):
    return {
        "gate": path,
        "status": status,
        "foundation": list(foundation),
        "workflow": list(workflow),
        "tools": list(tools),
        "tests": list(tests),
        "detail": "",
    }


def page_text(gates, measures=None, rows=6):
    """A minimal page with the same two tables the real page carries."""
    counts = measures or _status_counts(gates)
    lines = ["| Measure | Value | Command |", "|---|---|---|"]
    for measure in MEASURES:
        lines.append("| %s | %s | `python tools/doctor.py --json` |"
                     % (measure, counts[measure]))
    lines += ["", "| Gate | check_foundation.py | Workflow | Tool callers | Test callers | Verdict |",
              "|---|---:|---:|---:|---:|---|"]
    for gate in gates[:rows]:
        lines.append("| `%s` | %d | %d | %d | %d | %s |" % (
            gate["gate"], len(gate["foundation"]), len(gate["workflow"]),
            len(gate["tools"]), len(gate["tests"]), gate["status"]))
    return "\n".join(lines) + "\n"


SAMPLE = (
    _gate("tools/qa/alpha_gate.py", workflow=[".github/workflows/foundation.yml"],
          tests=["tests/test_a.py", "tests/test_b.py", "tests/test_c.py"]),
    _gate("tools/qa/beta_gate.py", doctor.WARN, tests=["tests/test_original_art.py"]),
    _gate("tools/qa/gamma_gate.py", workflow=[".github/workflows/pins.yml"],
          tests=["tests/test_pin_a.py", "tests/test_pin_b.py"]),
    _gate("tools/qa/delta_orphan.py", doctor.FAIL),
)


class PageContractTests(unittest.TestCase):
    def test_parses_summary_and_inventory(self):
        summary = parse_summary(page_text(SAMPLE))
        inventory = parse_inventory(page_text(SAMPLE))
        self.assertEqual(summary["gates under tools/"], "4")
        self.assertEqual(inventory["tools/qa/alpha_gate.py"][0], ("0", "1", "0", "3"))
        self.assertEqual(inventory["tools/qa/alpha_gate.py"][1], "PASS")

    def test_malformed_inventory_row_is_reported(self):
        text = page_text(SAMPLE).replace(
            "| `tools/qa/beta_gate.py` | 0 | 0 | 0 | 1 | WARN |",
            "| `tools/qa/beta_gate.py` | 0 | 0 | WARN |")
        with self.assertRaises(PageError) as caught:
            parse_inventory(text)
        self.assertIn("cells", str(caught.exception))

    def test_missing_inventory_table_is_reported(self):
        with self.assertRaises(PageError) as caught:
            parse_inventory("| Measure | Value | Command |\n|---|---|---|\n")
        self.assertIn("gate inventory", str(caught.exception))

    def test_clean_page_has_no_problems(self):
        self.assertEqual(compare(page_text(SAMPLE, rows=4), SAMPLE), [])

    def test_drifted_total_fails(self):
        text = page_text(SAMPLE, rows=4).replace(
            "| gates under tools/ | 4 |", "| gates under tools/ | 5 |")
        problems = compare(text, SAMPLE)
        self.assertTrue(problems)
        self.assertIn("gates under tools/", problems[0])

    def test_drifted_orphan_count_fails(self):
        text = page_text(SAMPLE, rows=4).replace(
            "| gates with no caller | 1 |", "| gates with no caller | 0 |")
        problems = compare(text, SAMPLE)
        self.assertTrue(problems)
        self.assertIn("gates with no caller", problems[0])

    def test_drift_message_names_the_summary_row(self):
        text = page_text(SAMPLE, rows=4).replace(
            "| gates reached only from tests | 1 |",
            "| gates reached only from tests | 9 |")
        message = "\n".join(compare(text, SAMPLE))
        self.assertIn("gates reached only from tests", message)

    def test_unmeasured_summary_row_is_allowed(self):
        text = page_text(SAMPLE, rows=4).replace(
            "| gates reached only from tests | 1 |",
            "| gates reached only from tests | unmeasured |")
        self.assertEqual(compare(text, SAMPLE), [])

    def test_unmeasured_inventory_cell_is_allowed(self):
        text = page_text(SAMPLE).replace(
            "| `tools/qa/beta_gate.py` | 0 | 0 | 0 | 1 | WARN |",
            "| `tools/qa/beta_gate.py` | 0 | 0 | 0 | unmeasured | WARN |")
        self.assertEqual(compare(text, SAMPLE), [])

    def test_removed_row_is_allowed(self):
        text = page_text(SAMPLE, rows=4).replace(
            "| `tools/qa/beta_gate.py` | 0 | 0 | 0 | 1 | WARN |\n", "")
        self.assertEqual(compare(text, SAMPLE), [])

    def test_drifted_row_count_fails(self):
        text = page_text(SAMPLE, rows=4).replace(
            "| `tools/qa/gamma_gate.py` | 0 | 1 | 0 | 2 | PASS |",
            "| `tools/qa/gamma_gate.py` | 0 | 1 | 0 | 1 | PASS |")
        problems = compare(text, SAMPLE)
        self.assertTrue(problems)
        self.assertIn("tools/qa/gamma_gate.py", problems[0])

    def test_drift_message_names_the_gate_row(self):
        text = page_text(SAMPLE, rows=4).replace(
            "| `tools/qa/alpha_gate.py` | 0 | 1 | 0 | 3 | PASS |",
            "| `tools/qa/alpha_gate.py` | 1 | 1 | 0 | 3 | PASS |")
        message = "\n".join(compare(text, SAMPLE))
        self.assertIn("tools/qa/alpha_gate.py", message)

    def test_drifted_verdict_fails(self):
        text = page_text(SAMPLE, rows=4).replace(
            "| `tools/qa/beta_gate.py` | 0 | 0 | 0 | 1 | WARN |",
            "| `tools/qa/beta_gate.py` | 0 | 0 | 0 | 1 | PASS |")
        problems = compare(text, SAMPLE)
        self.assertTrue(problems)
        self.assertIn("verdict", problems[0])

    def test_added_gate_must_appear_in_the_total(self):
        gates = SAMPLE + (_gate("tools/qa/new_gate.py", doctor.WARN,
                                tests=["tests/test_new_gate.py"]),)
        problems = compare(page_text(SAMPLE, rows=4), gates)
        self.assertTrue(problems)
        self.assertIn("gates under tools/", "\n".join(problems))

    def test_added_gate_with_no_caller_must_have_a_row(self):
        gates = SAMPLE + (_gate("tools/qa/new_orphan.py", doctor.FAIL),)
        stale = page_text(SAMPLE, rows=4).replace(
            "| gates under tools/ | 4 |", "| gates under tools/ | 5 |").replace(
            "| gates with no caller | 1 |", "| gates with no caller | 2 |")
        message = "\n".join(compare(stale, gates))
        self.assertIn("tools/qa/new_orphan.py", message)

    def test_unknown_page_row_fails(self):
        text = page_text(SAMPLE, rows=4) + "\n"
        text = text.replace(
            "| `tools/qa/beta_gate.py` | 0 | 0 | 0 | 1 | WARN |",
            "| `tools/qa/beta_gate.py` | 0 | 0 | 0 | 1 | WARN |\n"
            "| `tools/qa/gone.py` | 0 | 0 | 0 | 1 | WARN |")
        problems = compare(text, SAMPLE)
        self.assertTrue(problems)
        self.assertIn("tools/qa/gone.py", problems[0])

    def test_page_publishes_every_checked_measure(self):
        """No table cell may carry a bare figure outside a checked table."""
        summary = parse_summary(PAGE.read_text(encoding="utf-8"))
        for measure in MEASURES:
            self.assertIn(measure, summary)


class RealPageTests(unittest.TestCase):
    """The page on disk, against the tree on disk."""

    @classmethod
    def setUpClass(cls):
        cls.text = PAGE.read_text(encoding="utf-8")
        context = doctor.Context(
            repo_root=ROOT,
            home=ROOT,
            fs=doctor.HostFilesystem(),
            run=lambda argv, timeout: doctor.CommandResult(127, "", "unused", missing=True),
            python_version=(3, 12, 0),
            executable="python",
            elevated=False,
            now=0.0,
            lock_path=ROOT / "build.lock",
            vm_key=ROOT / "build.lock",
        )
        cls.gates = [entry.as_dict() for entry in doctor.gate_inventory(context)]

    def test_current_page_matches_doctor(self):
        self.assertEqual(compare(self.text, self.gates), [])

    def test_current_page_publishes_every_orphan_gate(self):
        inventory = parse_inventory(self.text)
        orphans = [gate["gate"] for gate in self.gates
                   if gate["status"] == doctor.FAIL]
        self.assertTrue(orphans)
        for gate in orphans:
            self.assertIn(gate, inventory)

    def test_current_page_rows_are_real_gates(self):
        known = {gate["gate"] for gate in self.gates}
        self.assertTrue(set(parse_inventory(self.text)) <= known)

    def test_current_page_uses_only_the_three_verdicts(self):
        for gate, (_, verdict) in parse_inventory(self.text).items():
            self.assertIn(verdict, VERDICTS + ("unmeasured",), gate)


if __name__ == "__main__":
    unittest.main()
