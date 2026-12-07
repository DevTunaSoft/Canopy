"""Tests for doctor's gate-reachability audit.

Each test builds a disposable repository tree on disk so the scanner reads the
same files a real worktree has: no network, no subprocess, no VM.

The rule under test, stated once: a gate referenced only from a test counts as
called, because a test that invokes a gate enforces it. A gate no check, no
workflow, no tool and no test runs is a FAIL, and the row names the file.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import doctor  # noqa: E402  # type: ignore[import-not-found]
from tools.doctor import (  # noqa: E402  # type: ignore[import-not-found]
    FAIL,
    PASS,
    WARN,
    CommandResult,
    Context,
    HostFilesystem,
    check_gates,
    exit_code,
    gate_inventory,
    run_checks,
    to_json,
)


def gate_source(body: str = "print('gate')\n") -> str:
    return "#!/usr/bin/env python3\n" + body


# Every file the fixture writes. Paths are relative to the temporary root.
FILES = {
    # Gates called from each of the four places the doctor understands.
    "tools/check_foundation.py":
        "import subprocess\nimport sys\n"
        "subprocess.run([sys.executable, 'tools/qa/alpha_gate.py'], check=True)\n",
    "tools/qa/alpha_gate.py": gate_source(),
    "tools/qa/beta_gate.py": gate_source(),
    "tools/qa/gamma_check.py": gate_source(),
    "tools/qa/delta_guard.py": gate_source(),
    "tools/qa/epsilon_gate.py":
        '"""Epsilon.\n\nExit codes: 0 clean, 1 failed.\n"""\n' + gate_source(),
    "tools/qa/orphan_gate.py": gate_source(),
    "tools/qa/doc_gate.py": gate_source(),
    "tools/qa/commenter_gate.py":
        '"""See tools/qa/orphan_gate.py for the sibling check."""\n' + gate_source(),

    # A tool the workflow runs, and a tool nothing runs.
    "tools/runner_tool.py":
        "import subprocess\n"
        "subprocess.run(['python', 'tools/qa/delta_guard.py'])\n",
    "tools/dead_runner.py":
        "import subprocess\n"
        "subprocess.run(['python', 'tools/qa/epsilon_gate.py'])\n",
    "tools/measure-memory.sh": "#!/bin/sh\nfree -m\n",

    # The three gates docs/QUALITY.md names as enforced.
    "tools/qa/pr_claim_check.py":
        gate_source('"""Compare a PR body with GitHub.\n\nExit codes: 0 clean, 1 contradicted.\n"""\n'),
    "tools/qa/state_matrix.py":
        gate_source('"""Enumerate shell states.\n\nExit codes: 0 reported, 1 --fail-on.\n"""\n'),
    "tools/qa/acceptance_bundle.py":
        gate_source('"""Assemble one acceptance run.\n\nExit codes: 0 clean, 1 failed.\n"""\n'),
    "tools/qa/acceptance_run.sh":
        "#!/bin/sh\npython tools/qa/acceptance_bundle.py\n",

    ".github/workflows/foundation.yml": (
        "jobs:\n"
        "  foundation:\n"
        "    steps:\n"
        "      - run: python tools/check_foundation.py\n"
        "      - run: python tools/qa/beta_gate.py\n"
        "      - run: python tools/runner_tool.py\n"
    ),
    "tests/test_gamma_check.py":
        "from tools.qa import gamma_check\n"
        "gamma_check.main([])\n",
    "tests/test_c100_pr_claim_check.py":
        "from tools.qa import pr_claim_check as pcc\n"
        "pcc.main(['7'])\n",
    "tests/test_c100_state_matrix.py":
        "from tools.qa import state_matrix\n"
        "state_matrix.main(['--fail-on', 'missing'])\n",
    "tests/test_c100_acceptance_run_script.py":
        "SCRIPT = 'tools/qa/acceptance_run.sh'\n",
    "docs/QUALITY.md": "`tools/qa/doc_gate.py` is enforced by the quality page.\n",
}


class GateRepo:
    """A temporary worktree containing FILES, plus helpers to inspect it."""

    def __init__(self, files=None):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)
        for relative, text in (files or FILES).items():
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def context(self) -> Context:
        return Context(
            repo_root=self.root,
            home=self.root,
            fs=HostFilesystem(),
            run=lambda argv, timeout: CommandResult(127, "", "not found", missing=True),
            python_version=(3, 12, 0),
            executable="python",
            elevated=False,
            now=0.0,
            lock_path=self.root / "build.lock",
            vm_key=self.root / "key",
            lock_reader=lambda path: ("absent", "no build lock"),
        )

    def info(self, name: str):
        for entry in gate_inventory(self.context()):
            if entry.path.endswith("/" + name) or entry.path == name:
                return entry
        raise AssertionError("no gate entry for %s: %s" % (
            name, [entry.path for entry in gate_inventory(self.context())]))

    def cleanup(self) -> None:
        self._dir.cleanup()


class GateCase(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = GateRepo()

    def tearDown(self) -> None:
        self.repo.cleanup()


class CallerClassTests(GateCase):
    def test_gate_called_from_check_foundation_passes(self):
        entry = self.repo.info("alpha_gate.py")
        self.assertEqual(entry.status, PASS, entry.detail)
        self.assertEqual(entry.foundation, ("tools/check_foundation.py",))
        self.assertIn("check_foundation.py", entry.detail)

    def test_gate_called_from_a_workflow_passes(self):
        entry = self.repo.info("beta_gate.py")
        self.assertEqual(entry.status, PASS, entry.detail)
        self.assertEqual(entry.workflow, (".github/workflows/foundation.yml",))

    def test_gate_called_only_from_a_test_counts_as_called(self):
        entry = self.repo.info("gamma_check.py")
        self.assertEqual(entry.status, WARN, entry.detail)
        self.assertEqual(entry.tests, ("tests/test_gamma_check.py",))
        self.assertTrue(entry.called)
        self.assertIn("tests/test_gamma_check.py", entry.detail)

    def test_gate_called_from_a_tool_ci_runs_passes(self):
        entry = self.repo.info("delta_guard.py")
        self.assertEqual(entry.status, PASS, entry.detail)
        self.assertIn("runner_tool.py", entry.detail)
        self.assertIn("CI runs", entry.detail)

    def test_gate_called_from_a_dead_tool_warns(self):
        entry = self.repo.info("epsilon_gate.py")
        self.assertEqual(entry.status, WARN, entry.detail)
        self.assertIn("dead_runner.py", entry.detail)
        self.assertIn("nothing runs", entry.detail)

    def test_gate_with_no_caller_fails(self):
        entry = self.repo.info("orphan_gate.py")
        self.assertEqual(entry.status, FAIL, entry.detail)
        self.assertFalse(entry.called)
        self.assertIn("no caller", entry.detail)

    def test_doc_mention_does_not_count_as_a_caller(self):
        entry = self.repo.info("doc_gate.py")
        self.assertEqual(entry.status, FAIL, entry.detail)
        self.assertFalse(entry.called)

    def test_docstring_mention_is_not_a_caller(self):
        # commenter_gate's docstring names orphan_gate; documentation cannot
        # run a gate, so the orphan stays a FAIL.
        self.assertEqual(self.repo.info("orphan_gate.py").status, FAIL)
        self.assertEqual(self.repo.info("commenter_gate.py").status, FAIL)


class AuditedGateTests(GateCase):
    def test_pr_claim_check_names_the_missing_workflow_edge(self):
        entry = self.repo.info("pr_claim_check.py")
        self.assertEqual(entry.status, WARN, entry.detail)
        self.assertEqual(entry.tests, ("tests/test_c100_pr_claim_check.py",))
        self.assertIn("no workflow step", entry.detail)

    def test_state_matrix_names_the_missing_fail_on_edge(self):
        entry = self.repo.info("state_matrix.py")
        self.assertEqual(entry.status, WARN, entry.detail)
        self.assertIn("--fail-on missing", entry.detail)
        self.assertIn("no job runs", entry.detail)

    def test_acceptance_bundle_names_the_acceptance_run_edge(self):
        entry = self.repo.info("acceptance_bundle.py")
        self.assertEqual(entry.status, WARN, entry.detail)
        self.assertIn("tools/qa/acceptance_run.sh", entry.detail)
        self.assertIn("no workflow runs acceptance_run.sh", entry.detail)

    def test_audited_gates_are_warnings_not_failures(self):
        rows = {row.name: row for row in check_gates(self.repo.context())}
        for name in ("gate:qa/pr_claim_check.py", "gate:qa/state_matrix.py",
                     "gate:qa/acceptance_bundle.py"):
            self.assertIn(name, rows)
            self.assertEqual(rows[name].status, WARN, rows[name].detail)

    def test_orphan_fail_row_names_the_file(self):
        rows = {row.name: row for row in check_gates(self.repo.context())}
        self.assertIn("gate:qa/orphan_gate.py", rows)
        self.assertEqual(rows["gate:qa/orphan_gate.py"].status, FAIL)


class InventoryTests(GateCase):
    def test_gate_declared_only_by_its_exit_codes_is_enumerated(self):
        entry = self.repo.info("epsilon_gate.py")
        self.assertEqual(entry.path, "tools/qa/epsilon_gate.py")

    def test_measurement_tool_is_not_a_gate(self):
        paths = [entry.path for entry in gate_inventory(self.repo.context())]
        self.assertNotIn("tools/measure-memory.sh", paths)

    def test_inventory_reports_every_caller_class(self):
        entry = self.repo.info("delta_guard.py")
        self.assertEqual(entry.tools, ("tools/runner_tool.py",))
        self.assertEqual(entry.foundation, ())

    def test_json_inventory_lists_every_gate(self):
        context = self.repo.context()
        payload = to_json(context, [])
        reported = [row["gate"] for row in payload["gates"]]
        self.assertEqual(reported, [entry.path for entry in gate_inventory(context)])


class ExitCodeTests(GateCase):
    def test_any_fail_makes_the_gate_rows_exit_nonzero(self):
        rows = check_gates(self.repo.context())
        self.assertEqual(exit_code(rows), 1)
        self.assertTrue(any(row.status == FAIL for row in rows))

    def test_all_called_gates_exit_zero(self):
        files = {
            "tools/check_foundation.py":
                "import subprocess\n"
                "subprocess.run(['python', 'tools/qa/alpha_gate.py'])\n",
            "tools/qa/alpha_gate.py": gate_source(),
            ".github/workflows/foundation.yml":
                "jobs:\n  foundation:\n    steps:\n"
                "      - run: python tools/check_foundation.py\n",
        }
        repo = GateRepo(files)
        try:
            rows = check_gates(repo.context())
        finally:
            repo.cleanup()
        self.assertEqual([row.status for row in rows], [PASS])
        self.assertEqual(exit_code(rows), 0)

    def test_empty_tools_tree_passes(self):
        repo = GateRepo({"README.md": "nothing here\n"})
        try:
            rows = check_gates(repo.context())
        finally:
            repo.cleanup()
        self.assertEqual(rows[0].name, "gates")
        self.assertEqual(rows[0].status, PASS)

    def test_run_checks_flattens_gate_rows(self):
        context = self.repo.context()
        with mock.patch.object(doctor, "CHECKS", (doctor.check_gates,)):
            rows = run_checks(context)
        names = [row.name for row in rows]
        self.assertIn("gates", names)
        self.assertIn("gate:qa/orphan_gate.py", names)
        self.assertGreater(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
