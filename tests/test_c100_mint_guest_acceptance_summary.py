"""Offline tests for the fail-closed Mint guest acceptance summary.

No Linux Mint guest, compiled Qt binary, command execution or network access
is used here. These tests check composition of already-observed results only.
"""
import json
import unittest

from canopy_features.mint import guest_acceptance_summary as summary
from canopy_features.mint.guest_acceptance_summary import SummaryError
from tests.subtest_tables_support import assert_rows


COMMANDS = {
    "mint_guest_preflight": "python3 tools/mint_guest_preflight.py --json",
    "qt_build": "cmake --build build/classic",
    "mint_qt_smoke": "python3 -m tools.mint_classic_qt_smoke --source-sha abc",
    "evidence_integrity":
        "python3 tools/mint_acceptance_report_gate --evidence-dir /tmp/evidence",
    "runtime_app_launch":
        "canopy-classic-spike --enable-system-apps --self-test-system-apps-fixture",
}

# Excerpts mirror the markers printed by the real tools and compiled Qt code.
PASS_OUTPUT = {
    "mint_guest_preflight": "MINT_GUEST_PREFLIGHT_READY_FOR_TESTS: Mint=21.3 Qt=6.4.0",
    "qt_build": "[100%] Built target canopy-classic-spike",
    "mint_qt_smoke": "MINT_CLASSIC_QT_SMOKE_PASS",
    "evidence_integrity":
        '{"kind": "offline-screenshot-evidence-integrity", "status": "PASS"}',
    "runtime_app_launch":
        "SYSTEM_APP_LAUNCH_FIXTURE_PASS: GIO accepted isolated desktop entry",
}
FAIL_OUTPUT = {
    "mint_guest_preflight": "MINT_GUEST_PREFLIGHT_BLOCKED: guest is not verified as Linux Mint",
    "qt_build": "ninja: build stopped: subcommand failed",
    "mint_qt_smoke": "MINT_CLASSIC_QT_SMOKE_FAIL",
    "evidence_integrity": "MINT_EVIDENCE_GATE_FAIL: screenshot SHA-256 mismatch",
    "runtime_app_launch": "SYSTEM_APP_LAUNCH_FIXTURE_FAIL: GIO desktop launch unsuccessful",
}
SKIP_OUTPUT = "no Linux Mint guest available; execution skipped"


def record(gate, result, command=None, excerpt=None):
    if excerpt is None:
        excerpt = {"PASS": PASS_OUTPUT[gate], "FAIL": FAIL_OUTPUT[gate],
                   "BLOCKED": FAIL_OUTPUT[gate]}.get(result, SKIP_OUTPUT)
    return {
        "gate": gate,
        "command": command or COMMANDS[gate],
        "result": result,
        "output_excerpt": excerpt,
    }


def all_pass():
    return [record(gate, "PASS") for gate in summary.REQUIRED_GATES]


class MintGuestAcceptanceSummaryTests(unittest.TestCase):
    def test_empty_results_fail_closed(self):
        result = summary.compose([])
        assert_rows(self, (
            ("result['status']", self.assertEqual, lambda: result['status'], lambda: 'NO_EVIDENCE'),
            ("result['missing_gates']", self.assertEqual, lambda: result['missing_gates'], lambda: list(summary.REQUIRED_GATES)),
            ("result['guest_execution']", self.assertEqual, lambda: result['guest_execution'], lambda: 'NOT_RUN'),
            ("result['mint_guest_acceptance']", self.assertEqual, lambda: result['mint_guest_acceptance'], lambda: 'NOT_ESTABLISHED'),
            ("result['linux_mint_execution_independently_...", self.assertIs, lambda: result['linux_mint_execution_independently_proven'], lambda: False),
            ("result['owner_visual_approval']", self.assertEqual, lambda: result['owner_visual_approval'], lambda: 'NOT_ESTABLISHED'),
        ))

    def test_skipped_guest_execution_never_becomes_acceptance(self):
        results = [record(gate, "PASS") for gate in summary.REQUIRED_GATES
                   if gate != "mint_qt_smoke"]
        results.append(record("mint_qt_smoke", "SKIPPED"))
        result = summary.compose(results)
        assert_rows(self, (
            ("result['status']", self.assertEqual, lambda: result['status'], lambda: 'EVIDENCE_INCOMPLETE'),
            ("result['guest_execution']", self.assertEqual, lambda: result['guest_execution'], lambda: 'SKIPPED'),
            ("result['skipped_gates']", self.assertEqual, lambda: result['skipped_gates'], lambda: ['mint_qt_smoke']),
            ("result['missing_gates']", self.assertEqual, lambda: result['missing_gates'], lambda: []),
            ("result['mint_guest_acceptance']", self.assertEqual, lambda: result['mint_guest_acceptance'], lambda: 'NOT_ESTABLISHED'),
            ("result['linux_mint_execution_independently_...", self.assertIs, lambda: result['linux_mint_execution_independently_proven'], lambda: False),
            ("'ACCEPTED'", self.assertNotIn, lambda: 'ACCEPTED', lambda: json.dumps(result)),
        ))

    def test_not_run_guest_execution_counts_as_skipped(self):
        results = all_pass()
        smoke = record("mint_qt_smoke", "PASS")
        results[results.index(smoke)] = record("mint_qt_smoke", "NOT_RUN")
        result = summary.compose(results)
        assert_rows(self, (
            ("result['status']", self.assertEqual, lambda: result['status'], lambda: 'EVIDENCE_INCOMPLETE'),
            ("result['guest_execution']", self.assertEqual, lambda: result['guest_execution'], lambda: 'SKIPPED'),
            ("result['skipped_gates']", self.assertEqual, lambda: result['skipped_gates'], lambda: ['mint_qt_smoke']),
            ("result['mint_guest_acceptance']", self.assertEqual, lambda: result['mint_guest_acceptance'], lambda: 'NOT_ESTABLISHED'),
        ))

    def test_incomplete_evidence_missing_gates_fail_closed(self):
        results = [record("mint_guest_preflight", "PASS"),
                   record("qt_build", "PASS")]
        result = summary.compose(results)
        assert_rows(self, (
            ("result['status']", self.assertEqual, lambda: result['status'], lambda: 'EVIDENCE_INCOMPLETE'),
            ("result['passed_gates']", self.assertEqual, lambda: result['passed_gates'], lambda: ['mint_guest_preflight', 'qt_build']),
            ("result['missing_gates']", self.assertEqual, lambda: result['missing_gates'], lambda: ['mint_qt_smoke', 'evidence_integrity', 'runtime_app_launch']),
            ("result['guest_execution']", self.assertEqual, lambda: result['guest_execution'], lambda: 'NOT_RUN'),
            ("result['mint_guest_acceptance']", self.assertEqual, lambda: result['mint_guest_acceptance'], lambda: 'NOT_ESTABLISHED'),
        ))

    def test_failed_or_blocked_gate_fails_closed(self):
        for failed_status in ("FAIL", "BLOCKED"):
            for gate in summary.REQUIRED_GATES:
                with self.subTest(status=failed_status, gate=gate):
                    results = [record(name, "PASS")
                               for name in summary.REQUIRED_GATES if name != gate]
                    results.append(record(gate, failed_status))
                    result = summary.compose(results)
                    self.assertEqual(result["status"], "EVIDENCE_FAILED")
                    self.assertEqual(result["failed_gates"], [gate])
                    self.assertEqual(result["mint_guest_acceptance"],
                                     "NOT_ESTABLISHED")
                    if gate == "mint_qt_smoke":
                        self.assertEqual(result["guest_execution"], "FAILED")

    def test_all_automated_gates_pass_still_requires_independent_proof(self):
        result = summary.compose(all_pass())
        assert_rows(self, (
            ("result['status']", self.assertEqual, lambda: result['status'], lambda: 'AUTOMATED_GATES_PASS'),
            ("result['passed_gates']", self.assertEqual, lambda: result['passed_gates'], lambda: list(summary.REQUIRED_GATES)),
            ("result['guest_execution']", self.assertEqual, lambda: result['guest_execution'], lambda: 'COMMAND_RESULT_RECEIVED'),
            ("result['linux_mint_execution_independently_...", self.assertIs, lambda: result['linux_mint_execution_independently_proven'], lambda: False),
            ("result['mint_guest_acceptance']", self.assertEqual, lambda: result['mint_guest_acceptance'], lambda: 'NOT_ESTABLISHED'),
            ("result['real_application_launch']", self.assertEqual, lambda: result['real_application_launch'], lambda: 'NOT_RUN'),
            ("result['compositor_session_switching']", self.assertEqual, lambda: result['compositor_session_switching'], lambda: 'NOT_RUN'),
            ("result['owner_visual_approval']", self.assertEqual, lambda: result['owner_visual_approval'], lambda: 'NOT_ESTABLISHED'),
        ))
        for gate in summary.REMAINING_ACCEPTANCE_GATES:
            self.assertIn(gate, result["remaining_acceptance_gates"])

    def test_unknown_or_malformed_records_rejected(self):
        valid = record("qt_build", "PASS")
        bad_records = [
            {"gate": "qt_build", "command": COMMANDS["qt_build"],
             "result": "PASS"},
            dict(valid, extra="field"),
            dict(valid, gate="not_a_gate"),
            dict(valid, gate=""),
            dict(valid, result="YES"),
            dict(valid, result=True),
            dict(valid, result=None),
            dict(valid, command="echo unrelated"),
            dict(valid, command=""),
            dict(valid, output_excerpt=123),
            dict(valid, output_excerpt=""),
            dict(valid, output_excerpt="x" * (summary.MAX_EXCERPT_CHARS + 1)),
            "not a record",
        ]
        for bad in bad_records:
            with self.subTest(bad=str(bad)[:40]):
                with self.assertRaises(SummaryError):
                    summary.compose([bad])

    def test_duplicate_gate_rejected(self):
        with self.assertRaisesRegex(SummaryError, "duplicate"):
            summary.compose([record("qt_build", "PASS"),
                             record("qt_build", "FAIL")])

    def test_input_shape_and_size_are_bounded(self):
        for value in (None, "results", {"gate": "qt_build"}):
            with self.subTest(value=value):
                with self.assertRaises(SummaryError):
                    summary.compose(value)
        oversized = [record("qt_build", "PASS")] * (summary.MAX_RESULTS + 1)
        with self.assertRaisesRegex(SummaryError, "too many"):
            summary.compose(oversized)

    def test_pass_result_requires_corroborating_output_marker(self):
        for gate in summary.REQUIRED_GATES:
            if gate == "qt_build":  # no stable build marker
                continue
            with self.subTest(gate=gate):
                bad = record(gate, "PASS", excerpt=SKIP_OUTPUT)
                with self.assertRaisesRegex(SummaryError, "output marker"):
                    summary.compose([bad])

    def test_skipped_result_contradicted_by_success_marker_rejected(self):
        for gate in summary.REQUIRED_GATES:
            if gate == "qt_build":
                continue
            with self.subTest(gate=gate):
                bad = record(gate, "SKIPPED", excerpt=PASS_OUTPUT[gate])
                with self.assertRaisesRegex(SummaryError, "contradicted"):
                    summary.compose([bad])

    def test_failed_result_requires_failure_output_marker(self):
        for gate in summary.REQUIRED_GATES:
            if gate == "qt_build":  # no stable build marker
                continue
            with self.subTest(gate=gate):
                bad = record(gate, "FAIL", excerpt=SKIP_OUTPUT)
                with self.assertRaisesRegex(SummaryError, "output marker"):
                    summary.compose([bad])

    def test_evidence_gate_accepts_compact_json_spacing(self):
        result = summary.compose([
            record("evidence_integrity", "PASS",
                   excerpt='{"status":"PASS","screenshots_verified":3}'),
        ])
        self.assertEqual(result["passed_gates"], ["evidence_integrity"])

    def test_command_text_and_excerpt_not_echoed(self):
        results = all_pass()
        results[0] = record("mint_guest_preflight", "PASS",
                            excerpt="/home/secret PRIVATE_TOKEN=hidden "
                                    "MINT_GUEST_PREFLIGHT_READY_FOR_TESTS")
        serialized = json.dumps(summary.compose(results))
        assert_rows(self, (
            ("'/home/secret'", self.assertNotIn, lambda: '/home/secret', lambda: serialized),
            ("'PRIVATE_TOKEN'", self.assertNotIn, lambda: 'PRIVATE_TOKEN', lambda: serialized),
            ("'hidden'", self.assertNotIn, lambda: 'hidden', lambda: serialized),
            ("COMMANDS['mint_guest_preflight']", self.assertNotIn, lambda: COMMANDS['mint_guest_preflight'], lambda: serialized),
        ))

    def test_composition_is_deterministic(self):
        self.assertEqual(summary.compose(all_pass()), summary.compose(all_pass()))


if __name__ == "__main__":
    unittest.main()
