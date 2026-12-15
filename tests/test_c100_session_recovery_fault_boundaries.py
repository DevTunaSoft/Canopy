"""T-E1: fault-boundary regressions for session_recovery in CI discovery.

``canopy_features/session_recovery`` ships a real consumer
(``tools/session_recovery/probe_readonly.py``) whose only tests live in
``tools/session_recovery/test_contracts.py`` -- outside ``discover -s tests``,
so CI never runs them. These tests pin only the branches that suite does not
reach: verdict-reason precedence and the checkpoint-history gate in
``contracts.RecoverySnapshot.verdict``, the close/type guards in
``native_integration.PlasmaRecoveryIntegration``, and the duplicate/hostile
edges of the ``logind_upower`` parsers. Pure in-memory units: no suspend,
D-Bus, VM, Qt or I/O. A real suspend/resume cycle stays NOT RUN (guest lane).
"""
from __future__ import annotations

import unittest

from canopy_features.session_recovery.contracts import (
    Checkpoint,
    Fallback,
    Preservation,
    RecoverySnapshot,
    SessionRecoveryError,
    StateCapture,
)
from canopy_features.session_recovery.logind_upower import (
    LogindView,
    PlasmaView,
    PowerView,
    parse_logind_show_session,
    parse_plasma_state,
    parse_upower_info,
)
from canopy_features.session_recovery.native_integration import (
    PlasmaRecoveryIntegration,
)

NATIVE = "NATIVE RUNTIME"
FACT_KEYS = (
    "shell_active", "dock_visible", "launcher_visible",
    "window_visible", "session_present", "workspace_stable",
)


def _facts():
    return {key: True for key in FACT_KEYS}


def _observed(name):
    return Checkpoint(name, "observed", NATIVE)


def _complete_snapshot(checkpoints):
    return RecoverySnapshot(
        evidence_label=NATIVE,
        pre=StateCapture("pre", "host-status-file", "logind", _facts()),
        post=StateCapture("post", "host-status-file", "upower", _facts()),
        suspend=_observed("suspend-confirmed"),
        resume=_observed("resume-confirmed"),
        preservation=Preservation(True, True, True, "host-status-file"),
        reobserved=True,
        checkpoints=checkpoints,
    )


class VerdictPrecedenceGaps(unittest.TestCase):
    def test_resume_missing_is_reported_before_pre_post_state(self):
        snap = RecoverySnapshot(
            evidence_label=NATIVE, suspend=_observed("suspend-confirmed"))
        verdict = snap.verdict()
        self.assertEqual(
            (verdict.outcome, verdict.reason),
            ("NOT RUN", "resume-not-observed"))

    def test_missing_pre_post_is_reported_once_resume_is_observed(self):
        snap = RecoverySnapshot(
            evidence_label=NATIVE,
            suspend=_observed("suspend-confirmed"),
            resume=_observed("resume-confirmed"),
            reobserved=True)
        verdict = snap.verdict()
        self.assertEqual(
            (verdict.outcome, verdict.reason),
            ("NOT RUN", "pre-post-state-missing"))

    def test_empty_checkpoint_history_cannot_pass_complete_facts(self):
        verdict = _complete_snapshot(()).verdict()
        self.assertEqual(
            (verdict.outcome, verdict.reason),
            ("NOT RUN", "pre-post-facts-incomplete"))

    def test_full_checkpoint_history_passes_direct_snapshot(self):
        history = tuple(
            _observed(name) for name in (
                "pre-state-captured", "session-preserved", "work-preserved",
                "suspend-confirmed", "resume-confirmed", "post-state-captured",
                "desktop-reobserved"))
        verdict = _complete_snapshot(history).verdict()
        self.assertEqual(
            (verdict.outcome, verdict.reason),
            ("PASS", "native-suspend-resume-recovery-verified"))

    def test_fallback_refuses_execution_and_named_actions(self):
        with self.assertRaises(SessionRecoveryError):
            Fallback("host-unavailable", executed=True)
        with self.assertRaises(SessionRecoveryError):
            Fallback("host-unavailable", action="restart")
        with self.assertRaises(SessionRecoveryError):
            Fallback("host-unavailable", target="other")


class IntegrationCloseAndTypeGuards(unittest.TestCase):
    def test_close_declares_path_closed_fallback_and_denies(self):
        integration = PlasmaRecoveryIntegration()
        integration.close()
        view = integration.view()
        self.assertTrue(view["closed"])
        self.assertEqual(view["fallback"]["reason"], "path-closed")
        self.assertIs(view["fallback"]["executed"], False)
        self.assertFalse(integration.availability().available)

    def test_double_close_is_idempotent(self):
        integration = PlasmaRecoveryIntegration()
        integration.close()
        integration.close()
        self.assertEqual(integration.view()["fallback"]["reason"], "path-closed")

    def test_closed_integration_refuses_later_mutation(self):
        integration = PlasmaRecoveryIntegration()
        integration.close()
        with self.assertRaises(SessionRecoveryError):
            integration.mark_suspend(True)

    def test_observe_entry_points_require_exact_types(self):
        integration = PlasmaRecoveryIntegration()
        with self.assertRaises(SessionRecoveryError):
            integration.observe_event("not-an-event")
        with self.assertRaises(SessionRecoveryError):
            integration.observe_session_state("not-a-state")


class ParserDuplicateAndHostileEdges(unittest.TestCase):
    def test_upower_first_percentage_and_last_state_win(self):
        view = parse_upower_info(
            "percentage: 10%\npercentage: 99%\n"
            "state: charging\nstate: discharging\n")
        self.assertEqual(
            view.to_dict(), {"state": "discharging", "percentage": 10})

    def test_upower_float_and_negative_percentages_stay_unknown(self):
        self.assertEqual(
            parse_upower_info(
                "state: charging\npercentage: 42.5%\n").to_dict(),
            {"state": "charging", "percentage": None})
        self.assertEqual(
            parse_upower_info("percentage: -5%\n").to_dict(),
            {"state": "unknown", "percentage": None})

    def test_plasma_first_state_wins_with_case_insensitive_key(self):
        self.assertEqual(
            parse_plasma_state("State=suspended\nstate=active\n").to_dict(),
            {"state": "suspended"})

    def test_views_reject_bool_and_int_confusion(self):
        with self.assertRaises(SessionRecoveryError):
            PowerView(state="charging", percentage=True)
        with self.assertRaises(SessionRecoveryError):
            PlasmaView(state="ROOT")
        with self.assertRaises(SessionRecoveryError):
            LogindView(active=1)

    def test_logind_quotes_crlf_and_unknown_lines_fail_closed(self):
        view = parse_logind_show_session(
            'Active="yes"\r\nState="active"\r\n')
        self.assertEqual(
            view.to_dict(),
            {"active": True, "locked": None,
             "state": "active", "session_type": None})
        view = parse_logind_show_session("Foo=bar\nhello\nActive=yes\n")
        self.assertEqual(
            view.to_dict(),
            {"active": True, "locked": None,
             "state": None, "session_type": None})


if __name__ == "__main__":
    unittest.main()
