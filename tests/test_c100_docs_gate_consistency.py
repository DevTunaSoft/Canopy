"""The documents that describe the gate set must describe this tree.

``docs/ARCHITECTURE.md``'s tool table is compared with ``tools/doctor.py``:
every gate present, no missing path, the same caller class, the same verdict,
and never ``none`` for a gate that has a caller. ``RETIRED`` is the only place
a retirement may be declared: a retired gate keeps its row marked
``retired (#PR)``, because deleting the row deletes the disposition.

``docs/PIN_WORKFLOW.md`` and ``tools/kinoite/README.md`` are held to the prose
they were rewritten to carry. The negative controls run the same checker over
synthetic documents, so a broken checker cannot pass by agreeing with itself.
"""
from __future__ import annotations

import functools, re, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import doctor  # noqa: E402  # type: ignore[import-not-found]
from tests.subtest_tables_support import assert_rows, forbid_each, require_each  # noqa: E402

ARCHITECTURE, PIN_WORKFLOW, KINOITE_README = (
    ROOT / "docs" / "ARCHITECTURE.md",
    ROOT / "docs" / "PIN_WORKFLOW.md",
    ROOT / "tools" / "kinoite" / "README.md",
)
RETIRED = {
    "tools/kinoite/validate_evidence.py": "1086",
    "tools/mint_acceptance_report_gate.py": "CDX-IMPL-CORE10B",
    "tools/qa/mint_acceptance_gate_type_tests.py": "CDX-IMPL-CORE10B",
    "tools/qa/mint_guest_preflight_type_tests.py": "CDX-IMPL-CORE10B",
    "tools/qa/mint_smoke_direct_invocation_tests.py": "CDX-IMPL-CORE10B",
    "tools/qa/mint_smoke_type_guard_tests.py": "CDX-IMPL-CORE10B",
    # CDX-IMPL-CORE10-D retired the last two Mint CLI tools; their rows stay.
    "tools/mint_classic_qt_smoke.py": "CDX-IMPL-CORE10-D",
    "tools/mint_guest_preflight.py": "CDX-IMPL-CORE10-D",
}
HEADER = re.compile(r"^\|\s*Tool\s*\|\s*What it proves\s*\|")


@functools.lru_cache(maxsize=None)
def inventory(): return {entry.path: entry for entry in doctor.gate_inventory(doctor.build_context(ROOT))}


def caller_class(entry) -> str: return ("foundation" if entry.foundation else
            "job: %s" % Path(entry.workflow[0]).stem if entry.workflow else
            "tool: %s" % entry.tools[0] if entry.tools else
            "test" if entry.tests else "none")


def normalise(cell: str) -> str: return " ".join(cell.replace("**", "").replace("`", "").split())


def table_rows(text):
    """Parse the tool table: path -> (proof, caller, verdict), plus problems.

    The table starts at its header and ends at the first blank line. A row
    with the wrong number of cells is reported rather than skipped: a
    malformed row must not be able to hide a wrong claim.
    """
    lines = text.splitlines(); start = next((i for i, line in enumerate(lines) if HEADER.match(line)), None)
    if start is None: return {}, ["the tool table header is missing"]
    rows, problems = {}, []
    for line in lines[start + 1:]:
        if not line.strip(): break
        cells = [normalise(cell) for cell in line.strip().strip("|").split("|")]
        if set("".join(cells)) <= set("-: "): continue
        if len(cells) != 4: problems.append("row does not parse: %r" % line[:80]); continue
        if cells[0] in rows: problems.append("duplicate row for %s" % cells[0]); continue
        rows[cells[0]] = tuple(cells[1:])
    return rows, problems


def check_document(text, inventory, exists, retired=RETIRED):
    """Return every way a document disagrees with the instrumented tree."""
    rows, problems = table_rows(text)
    problems += ["%s is retired (#%s) but the table does not record it"
                 % (path, retired[path]) for path in retired if path not in rows]
    for path, (_proof, caller, verdict) in rows.items():
        entry = inventory.get(path); want = (("retired (#%s)" % retired[path], "retired") if path in retired
                else (caller_class(entry), entry.status) if entry else None)
        if want is not None and (caller, verdict) != want: problems.append(
                ("%s must be %r/%r, not %r/%r%s" % (
                    path, want[0], want[1], caller, verdict,
                    "; doctor still reports it as %s" % caller_class(entry) if entry else "")
                 if path in retired else
                 "%s claims %r/%r; doctor reports %r/%r"
                 % (path, caller, verdict, want[0], want[1])))
        elif want is None and not exists(path): problems.append("%s is named as a gate but no such file exists and it is not in the retirement registry" % path)
    problems += ["%s exists and doctor lists it, but the table does not" % path
                 for path in inventory if path not in rows]
    return problems


def real_exists(path: str) -> bool: return (ROOT / path).is_file()


def gate(path, *, foundation=(), workflow=(), tools=(), tests=(),
         status=doctor.PASS, detail=""): return doctor.GateEntry(path=path, foundation=foundation, workflow=workflow,
                            tools=tools, tests=tests, status=status, detail=detail)


def document(rows) -> str: return ("# synthetic\n\n## The tool set\n\n| Tool | What it proves | Caller | Doctor |\n|---|---|---|---|\n" + "".join("| `%s` | proves | %s | %s |\n" % row for row in rows))


BASE = (
    ("tools/qa/alpha_gate.py", "foundation", "PASS"),
    ("tools/qa/beta_gate.py", "job: `pins`", "PASS"),
    ("tools/qa/gamma_gate.py", "test", "WARN"),
)
INVENTORY = {
    "tools/qa/alpha_gate.py": gate("tools/qa/alpha_gate.py",
                                   foundation=("tools/check_foundation.py",)),
    "tools/qa/beta_gate.py": gate("tools/qa/beta_gate.py",
                                  workflow=(".github/workflows/pins.yml",)),
    "tools/qa/gamma_gate.py": gate("tools/qa/gamma_gate.py",
                                   tests=("tests/test_gamma_gate.py",), status=doctor.WARN),
}
OLD = {"tools/qa/old_gate.py": "9999"}
OLD_GATE = gate("tools/qa/old_gate.py", tests=("tests/test_old_gate.py",), status=doctor.WARN)


class RealDocumentTests(unittest.TestCase):
    """The three documents in this tree, checked against the tree."""

    def test_architecture_table_matches_doctor(self):
        text = ARCHITECTURE.read_text(encoding="utf-8"); problems = check_document(text, inventory(), real_exists)
        self.assertEqual(problems, [], "\n".join(problems)); self.assertFalse((ROOT / "tools/kinoite/validate_evidence.py").exists(), "the retired kinoite gate is back on disk")

    def test_pin_workflow_names_the_refresh_flow_and_the_one_commit_rule(self):
        text = " ".join(PIN_WORKFLOW.read_text(encoding="utf-8").split()); assert_rows(self, (
            ("check", self.assertIn, lambda: "python tools/qa/pin_refresh.py check", lambda: text),
            ("explain", self.assertIn, lambda: "python tools/qa/pin_refresh.py explain", lambda: text),
            ("refresh", self.assertIn, lambda: "python tools/qa/pin_refresh.py refresh --reason", lambda: text),
            ("own-commit", self.assertIn, lambda: "A pin moves in its own commit", lambda: text),
            ("commit-change", self.assertIn, lambda: "commit the change", lambda: text.lower()),
        ))

    def test_kinoite_readme_is_a_retirement_notice(self):
        text = " ".join(KINOITE_README.read_text(encoding="utf-8").split()); assert_rows(self, (
            ("retired", self.assertIn, lambda: "retired", lambda: text.lower()),
            ("evidence", self.assertIn, lambda: "validate_evidence.py", lambda: text),
            ("sources", self.assertIn, lambda: "sources.json", lambda: text),
            ("recovery", self.assertIn, lambda: "test_mint_install_recovery_plan.py", lambda: text),
            ("no-worktree", self.assertNotIn, lambda: "validate_evidence.py --worktree", lambda: text),
            ("no-pass", self.assertNotIn, lambda: "A `PASS` from this gate", lambda: text),
        ))


class NegativeControlTests(unittest.TestCase):
    """A broken document must fail the same checker the real one passes."""

    EXISTS = frozenset({"tools/qa/alpha_gate.py", "tools/qa/beta_gate.py",
                        "tools/qa/gamma_gate.py"}).__contains__
    CASES = (
        ("removed gate", BASE + (("tools/qa/gone_check.py", "test", "WARN"),),
         INVENTORY, RETIRED, "is named as a gate"),
        ("missing gate", BASE[:2], INVENTORY, RETIRED,
         "gamma_gate.py exists and doctor lists it"),
        ("caller mismatch", (("tools/qa/alpha_gate.py", "test", "PASS"),) + BASE[1:],
         INVENTORY, RETIRED, "claims 'test'/'PASS'"),
        ("none for a caller", (("tools/qa/alpha_gate.py", "none", "PASS"),) + BASE[1:],
         INVENTORY, RETIRED, "claims 'none'/'PASS'"),
        ("verdict mismatch", (("tools/qa/alpha_gate.py", "foundation", "WARN"),) + BASE[1:],
         INVENTORY, RETIRED, "claims 'foundation'/'WARN'"),
        ("retired gate active", BASE + (("tools/qa/old_gate.py", "test", "WARN"),),
         {**INVENTORY, "tools/qa/old_gate.py": OLD_GATE}, OLD,
         "doctor still reports it as test"),
        ("retired row active", BASE + (("tools/qa/old_gate.py", "test", "WARN"),),
         INVENTORY, OLD, "must be 'retired (#9999)'"),
        ("retired verdict", BASE + (("tools/qa/old_gate.py", "retired (#9999)", "WARN"),),
         INVENTORY, OLD, "not 'retired (#9999)'/'WARN'"),
        ("retired omitted", BASE, INVENTORY, OLD, "does not record it"),
        ("active gate called retired",
         (("tools/qa/alpha_gate.py", "retired (#9999)", "PASS"),) + BASE[1:],
         INVENTORY, RETIRED, "claims 'retired (#9999)'/'PASS'"),
    )

    def test_document_drift_is_reported(self):
        for label, rows, inventory, retired, needle in self.CASES:
            with self.subTest(label=label): problems = check_document(document(rows), inventory, self.EXISTS, retired); self.assertTrue(any(needle in problem for problem in problems), problems)

    def test_row_with_a_fifth_cell_is_reported_not_skipped(self):
        text = document(BASE).replace("job: `pins` | PASS |", "job: `pins` | PASS | extra |"); _rows, problems = table_rows(text); self.assertTrue(any("does not parse" in problem for problem in problems), problems)


if __name__ == "__main__":
    unittest.main()
