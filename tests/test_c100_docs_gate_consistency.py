"""The documents that describe the gate set must describe this tree.

A doc that names a gate nobody can run, and a doc that forgets a gate everyone
runs, are the same defect as a test that asserts the wrong thing: a reader
cannot tell the tree from the prose. This module keeps three documents honest
against the tool that already measures them:

* ``docs/ARCHITECTURE.md`` - its tool table's gate rows are compared with
  ``tools/doctor.py --json``: every gate present, no missing path, the same
  caller class, the same verdict, and never ``none`` for a gate that has a
  caller.
* ``docs/PIN_WORKFLOW.md`` - must name the three-command refresh flow and the
  rule that a pin moves in its own commit.
* ``tools/kinoite/README.md`` - must stay a retirement notice: the reason, the
  PR that retired the gate, and what replaced its one user-visible claim.

Retirement is a first-class state. A retired gate keeps a row marked
``retired (#PR)``, because deleting the row deletes the disposition. The
registry below is the only place a retirement is allowed to be declared; a row
that claims retirement for a gate doctor still reports, or an active caller for
a gate in the registry, fails.

The negative controls at the bottom run the same checker over synthetic
documents, so a broken checker cannot pass by agreeing with itself.
"""
from __future__ import annotations

import functools
import re
import sys
import unittest
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import doctor  # noqa: E402  # type: ignore[import-not-found]

ARCHITECTURE = ROOT / "docs" / "ARCHITECTURE.md"
PIN_WORKFLOW = ROOT / "docs" / "PIN_WORKFLOW.md"
KINOITE_README = ROOT / "tools" / "kinoite" / "README.md"

# Every gate the tree has retired, and the PR that decided it. A retirement is
# a decision with an author, not a file that quietly stopped existing.
RETIRED: Dict[str, str] = {
    "tools/kinoite/validate_evidence.py": "1086",
}

TOOL_TABLE_HEADER = re.compile(r"^\|\s*Tool\s*\|\s*What it proves\s*\|")
ROW = re.compile(
    r"^\|\s*`(?P<path>[^`]+)`\s*\|\s*(?P<proof>[^|]*?)\s*\|\s*"
    r"(?P<caller>[^|]*?)\s*\|\s*(?P<verdict>[^|]*?)\s*\|\s*$"
)


@functools.lru_cache(maxsize=None)
def gate_inventory() -> Dict[str, doctor.GateEntry]:
    """The doctor's real gate inventory for this worktree."""
    return {entry.path: entry for entry in doctor.gate_inventory(doctor.build_context(ROOT))}


def canonical(entry: doctor.GateEntry) -> str:
    """The caller class doctor reports, in the table's own vocabulary."""
    if entry.foundation:
        return "foundation"
    if entry.workflow:
        return "job: %s" % Path(entry.workflow[0]).stem
    if entry.tools:
        return "tool: %s" % entry.tools[0]
    if entry.tests:
        return "test"
    return "none"


def normalise(cell: str) -> str:
    """Strip Markdown emphasis and backticks from one table cell."""
    text = cell.replace("**", "").replace("`", "")
    return " ".join(text.split())


def table_rows(text: str) -> Tuple[Dict[str, Tuple[str, str, str]], List[str]]:
    """Parse the tool table: path -> (proof, caller, verdict), plus problems.

    The table starts at its header and ends at the first blank line. A row with
    the wrong number of cells is reported rather than skipped: a malformed row
    must not be able to hide a wrong claim.
    """
    lines = text.splitlines()
    start = next(
        (index for index, line in enumerate(lines) if TOOL_TABLE_HEADER.match(line)),
        None,
    )
    if start is None:
        return {}, ["the tool table header is missing"]
    rows: Dict[str, Tuple[str, str, str]] = {}
    problems: List[str] = []
    for line in lines[start + 1:]:
        if not line.strip():
            break
        if set(line.replace("|", "").strip()) <= set("-: "):
            continue
        if not line.startswith("|"):
            problems.append("unparsed line inside the tool table: %r" % line[:80])
            continue
        # An unescaped pipe inside a cell would split it; count before matching.
        if line.count(" | ") < 3:
            problems.append("row has fewer than four cells: %r" % line[:80])
            continue
        match = ROW.match(line)
        if match is None:
            problems.append("row does not parse: %r" % line[:80])
            continue
        path = match.group("path").strip()
        if path in rows:
            problems.append("duplicate row for %s" % path)
            continue
        rows[path] = (
            match.group("proof"),
            normalise(match.group("caller")),
            normalise(match.group("verdict")),
        )
    return rows, problems


def check_document(
    text: str,
    inventory: Mapping[str, doctor.GateEntry],
    exists: Callable[[str], bool],
    retired: Mapping[str, str] = RETIRED,
) -> List[str]:
    """Return every way a document disagrees with the instrumented tree."""
    rows, problems = table_rows(text)
    for path in retired:
        if path not in rows:
            problems.append(
                "%s is retired (#%s) but the table does not record it"
                % (path, retired[path])
            )
    for path, (_proof, caller, verdict) in rows.items():
        entry = inventory.get(path)
        if path in retired:
            expected = "retired (#%s)" % retired[path]
            if caller != expected:
                if entry is not None:
                    problems.append(
                        "%s is marked %r but doctor reports it as %r - a "
                        "retired gate cannot be active" % (path, caller, canonical(entry))
                    )
                else:
                    problems.append(
                        "%s must be marked %r, not %r"
                        % (path, expected, caller)
                    )
            if verdict != "retired":
                problems.append(
                    "%s is retired; its Doctor cell must read 'retired', not %r"
                    % (path, verdict)
                )
            continue
        if entry is None:
            if not exists(path):
                problems.append(
                    "%s is named as a gate but no such file exists and it is "
                    "not in the retirement registry" % path
                )
            # A helper that is not a gate: doctor has no caller to compare.
            continue
        if caller == "retired" or caller.startswith("retired ("):
            problems.append(
                "%s is marked retired but doctor reports it as %r - a gate "
                "that runs cannot be retired" % (path, canonical(entry))
            )
            continue
        expected = canonical(entry)
        if caller != expected:
            if caller == "none":
                problems.append(
                    "%s claims 'none' but doctor reports a caller: %s"
                    % (path, expected)
                )
            else:
                problems.append(
                    "%s claims caller %r; doctor reports %r"
                    % (path, caller, expected)
                )
        if verdict != entry.status:
            problems.append(
                "%s claims doctor verdict %r; doctor reports %r (%s)"
                % (path, verdict, entry.status, entry.detail)
            )
    for path in inventory:
        if path not in rows:
            problems.append(
                "%s exists and doctor lists it, but the table does not" % path
            )
    return problems


def real_exists(path: str) -> bool:
    return (ROOT / path).is_file()


def gate(path: str, *, foundation=(), workflow=(), tools=(), tests=(),
         status: str = doctor.PASS, detail: str = "") -> doctor.GateEntry:
    """A synthetic GateEntry for the negative controls."""
    return doctor.GateEntry(
        path=path,
        foundation=tuple(foundation),
        workflow=tuple(workflow),
        tools=tuple(tools),
        tests=tuple(tests),
        status=status,
        detail=detail,
    )


def document(rows: Sequence[Tuple[str, str, str]]) -> str:
    """A minimal tool-table document for the negative controls."""
    lines = [
        "# synthetic",
        "",
        "## The tool set",
        "",
        "| Tool | What it proves | Caller | Doctor |",
        "|---|---|---|---|",
    ]
    lines.extend("| `%s` | proves | %s | %s |" % row for row in rows)
    return "\n".join(lines) + "\n"


class RealDocumentTests(unittest.TestCase):
    """The three documents in this tree, checked against the tree."""

    def test_architecture_table_matches_doctor(self):
        problems = check_document(
            ARCHITECTURE.read_text(encoding="utf-8"),
            gate_inventory(),
            real_exists,
        )
        self.assertEqual(problems, [], "\n".join(problems))

    def test_architecture_table_records_the_retirement(self):
        rows, _problems = table_rows(ARCHITECTURE.read_text(encoding="utf-8"))
        for path, pr in RETIRED.items():
            self.assertIn(path, rows)
            _proof, caller, verdict = rows[path]
            self.assertEqual(caller, "retired (#%s)" % pr)
            self.assertEqual(verdict, "retired")
            self.assertFalse(real_exists(path), "%s is back on disk" % path)

    def test_pin_workflow_names_the_refresh_flow(self):
        text = PIN_WORKFLOW.read_text(encoding="utf-8")
        for command in (
            "python tools/qa/pin_refresh.py check",
            "python tools/qa/pin_refresh.py explain",
            "python tools/qa/pin_refresh.py refresh --reason",
        ):
            self.assertIn(command, text, command)
        self.assertIn("tools/qa/pin_refresh.py", text)

    def test_pin_workflow_states_the_pin_moves_in_its_own_commit(self):
        text = " ".join(PIN_WORKFLOW.read_text(encoding="utf-8").split())
        self.assertIn("A pin moves in its own commit", text)
        self.assertIn("commit the change", text.lower())

    def test_kinoite_readme_is_a_retirement_notice(self):
        text = " ".join(KINOITE_README.read_text(encoding="utf-8").split())
        self.assertIn("#1086", text)
        self.assertIn("text_path", text)
        self.assertIn("33.7 s", text)
        self.assertIn("test_mint_install_recovery_plan.py", text)
        self.assertIn("retired", text.lower())

    def test_kinoite_readme_does_not_document_the_retired_gate(self):
        text = KINOITE_README.read_text(encoding="utf-8")
        self.assertNotIn("validate_evidence.py --worktree", text)
        self.assertNotIn("A `PASS` from this gate", text)


class NegativeControlTests(unittest.TestCase):
    """A broken document must fail the same checker the real one passes."""

    INVENTORY = {
        "tools/qa/alpha_gate.py": gate(
            "tools/qa/alpha_gate.py",
            foundation=("tools/check_foundation.py",),
        ),
        "tools/qa/beta_gate.py": gate(
            "tools/qa/beta_gate.py",
            workflow=(".github/workflows/pins.yml",),
        ),
        "tools/qa/gamma_gate.py": gate(
            "tools/qa/gamma_gate.py",
            tests=("tests/test_gamma_gate.py",),
            status=doctor.WARN,
        ),
    }
    PRESENT = {"tools/qa/alpha_gate.py", "tools/qa/beta_gate.py",
               "tools/qa/gamma_gate.py"}
    EXISTS = PRESENT.__contains__

    def assert_fails(self, rows, needle):
        problems = check_document(document(rows), self.INVENTORY, self.EXISTS, {})
        self.assertTrue(
            any(needle in problem for problem in problems),
            "expected %r in %r" % (needle, problems),
        )

    def test_removed_gate_named_in_a_document_fails(self):
        rows = [
            ("tools/qa/alpha_gate.py", "foundation", "PASS"),
            ("tools/qa/beta_gate.py", "job: pins", "PASS"),
            ("tools/qa/gamma_gate.py", "test", "WARN"),
            ("tools/qa/gone_check.py", "test", "WARN"),
        ]
        self.assert_fails(rows, "gone_check.py is named as a gate")

    def test_missing_gate_in_a_document_fails(self):
        rows = [
            ("tools/qa/alpha_gate.py", "foundation", "PASS"),
            ("tools/qa/beta_gate.py", "job: pins", "PASS"),
        ]
        self.assert_fails(rows, "gamma_gate.py exists and doctor lists it")

    def test_caller_class_mismatch_fails(self):
        rows = [
            ("tools/qa/alpha_gate.py", "test", "PASS"),
            ("tools/qa/beta_gate.py", "job: pins", "PASS"),
            ("tools/qa/gamma_gate.py", "test", "WARN"),
        ]
        self.assert_fails(rows, "alpha_gate.py claims caller 'test'")

    def test_none_for_a_gate_with_a_caller_fails(self):
        rows = [
            ("tools/qa/alpha_gate.py", "none", "PASS"),
            ("tools/qa/beta_gate.py", "job: pins", "PASS"),
            ("tools/qa/gamma_gate.py", "test", "WARN"),
        ]
        self.assert_fails(rows, "alpha_gate.py claims 'none'")

    def test_verdict_mismatch_fails(self):
        rows = [
            ("tools/qa/alpha_gate.py", "foundation", "WARN"),
            ("tools/qa/beta_gate.py", "job: pins", "PASS"),
            ("tools/qa/gamma_gate.py", "test", "WARN"),
        ]
        self.assert_fails(rows, "alpha_gate.py claims doctor verdict 'WARN'")

    def test_retired_gate_marked_active_fails(self):
        inventory = dict(self.INVENTORY)
        inventory["tools/qa/old_gate.py"] = gate(
            "tools/qa/old_gate.py", tests=("tests/test_old_gate.py",),
            status=doctor.WARN,
        )
        rows = [
            ("tools/qa/alpha_gate.py", "foundation", "PASS"),
            ("tools/qa/beta_gate.py", "job: pins", "PASS"),
            ("tools/qa/gamma_gate.py", "test", "WARN"),
            ("tools/qa/old_gate.py", "test", "WARN"),
        ]
        problems = check_document(
            document(rows), inventory, self.EXISTS,
            {"tools/qa/old_gate.py": "9999"},
        )
        self.assertTrue(
            any("a retired gate cannot be active" in problem for problem in problems),
            problems,
        )

    def test_retired_row_marked_active_fails(self):
        inventory = dict(self.INVENTORY)
        rows = [
            ("tools/qa/alpha_gate.py", "foundation", "PASS"),
            ("tools/qa/beta_gate.py", "job: pins", "PASS"),
            ("tools/qa/gamma_gate.py", "test", "WARN"),
            ("tools/qa/old_gate.py", "test", "WARN"),
        ]
        problems = check_document(
            document(rows), inventory, self.EXISTS,
            {"tools/qa/old_gate.py": "9999"},
        )
        self.assertTrue(
            any("must be marked 'retired (#9999)'" in problem for problem in problems),
            problems,
        )

    def test_retired_gate_omitted_from_a_document_fails(self):
        rows = [
            ("tools/qa/alpha_gate.py", "foundation", "PASS"),
            ("tools/qa/beta_gate.py", "job: pins", "PASS"),
            ("tools/qa/gamma_gate.py", "test", "WARN"),
        ]
        problems = check_document(
            document(rows), self.INVENTORY, self.EXISTS,
            {"tools/qa/old_gate.py": "9999"},
        )
        self.assertTrue(
            any("does not record it" in problem for problem in problems),
            problems,
        )

    def test_a_correct_document_passes(self):
        rows = [
            ("tools/qa/alpha_gate.py", "foundation", "PASS"),
            ("tools/qa/beta_gate.py", "job: `pins`", "PASS"),
            ("tools/qa/gamma_gate.py", "test", "WARN"),
        ]
        problems = check_document(document(rows), self.INVENTORY, self.EXISTS, {})
        self.assertEqual(problems, [], problems)

    def test_row_with_a_fifth_cell_is_reported_not_skipped(self):
        text = document([
            ("tools/qa/alpha_gate.py", "foundation", "PASS"),
            ("tools/qa/beta_gate.py", "job: pins", "PASS"),
            ("tools/qa/gamma_gate.py", "test", "WARN"),
        ]).replace("| `tools/qa/beta_gate.py` | proves | job: pins | PASS |",
                   "| `tools/qa/beta_gate.py` | proves | job: pins | PASS | extra |")
        _rows, problems = table_rows(text)
        self.assertTrue(
            any("does not parse" in problem for problem in problems),
            problems,
        )


if __name__ == "__main__":
    unittest.main()
