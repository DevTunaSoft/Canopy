"""Tests for tools/qa/state_triage.py -- the OVER/GAP/FAC bucket classifier.

The classifier exists because the first triage labelled every
``input-method=active`` state ``FAC`` ("needs a facility") after looking only at
the ``focus`` dimension.  Nine of those states put focus in a panel that holds
no ``TextField``; the state is its ``input-method=none`` twin, not a facility
request.  These tests pin the corrected census and prove the rule reads the
overlay's contents, not just the focus label.

Run with:
    python -m unittest tests.test_c100_state_triage -v
"""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.subtest_tables_support import assert_one_rows, assert_rows  # noqa: E402
from tools.qa import state_matrix as sm  # noqa: E402
from tools.qa import state_triage as st  # noqa: E402

TEXTLESS_ACTIVE = tuple(
    "{}/none/{}/overlays/unlocked/active".format(panel, pointer)
    for panel in st.TEXTLESS_PANELS
    for pointer in ("idle", "hover-dock", "hover-panel")
)
NO_OVERLAY_ACTIVE = (
    "closed/none/idle/overlays/unlocked/active",
    "closed/none/hover-dock/overlays/unlocked/active",
)
MENU_SCOPE_ACTIVE = (
    "closed/open-focused/idle/overlays/unlocked/active",
    "closed/open-focused/hover-dock/overlays/unlocked/active",
)
FOCUSLESS_ACTIVE = (
    "closed/none/idle/none/unlocked/active",
    "closed/none/idle/dock-tile/unlocked/active",
    "closed/none/hover-dock/none/unlocked/active",
    "closed/none/hover-dock/dock-tile/unlocked/active",
)
GENUINE_IME = (
    "closed/none/idle/window-content/unlocked/active",
    "closed/none/hover-dock/window-content/unlocked/active",
    "launcher/none/idle/overlays/unlocked/active",
    "launcher/none/hover-dock/overlays/unlocked/active",
    "launcher/none/hover-panel/overlays/unlocked/active",
)


class CensusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.matrix = sm.build_matrix(
            sm.load_claims(st.REPO_ROOT / "tools" / "qa" / "state_claims.json")
        )
        cls.census = st.triage(cls.matrix)

    def assert_bucket(self, state_id, bucket, rule_id):
        verdict = st.verdict_for(state_id)
        self.assertEqual(verdict.state_id, state_id)
        self.assertEqual(verdict.bucket, bucket, state_id)
        self.assertEqual(verdict.rule_id, rule_id, state_id)

    def test_census_counts_are_the_remeasured_totals(self):
        assert_rows(self, (("total", self.assertEqual, lambda: self.census.total, lambda: 522), ("buckets", self.assertEqual, lambda: {bucket: self.census.by_bucket.get(bucket, 0) for bucket in st.BUCKETS}, lambda: {st.OVER: 497, st.GAP: 20, st.FAC: 5})))

    def test_rule_census_is_disjoint_and_totals_the_missing_count(self):
        assert_rows(self, (("no_text", self.assertEqual, lambda: self.census.by_rule["NO-TEXT-TARGET"], lambda: 17), ("ime", self.assertEqual, lambda: self.census.by_rule["IME"], lambda: 5), ("rules_total", self.assertEqual, lambda: sum(self.census.by_rule.values()), lambda: self.census.total), ("buckets_total", self.assertEqual, lambda: sum(self.census.by_bucket.values()), lambda: self.census.total)))

    def test_the_nine_textless_panel_states_are_over(self):
        self.assertEqual(len(TEXTLESS_ACTIVE), 9)
        for state_id in TEXTLESS_ACTIVE:
            self.assert_bucket(state_id, st.OVER, "NO-TEXT-TARGET")

    def test_no_overlay_and_open_menu_actives_are_over(self):
        for state_id in NO_OVERLAY_ACTIVE + MENU_SCOPE_ACTIVE:
            self.assert_bucket(state_id, st.OVER, "NO-TEXT-TARGET")

    def test_focus_with_no_text_capable_owner_is_over(self):
        for state_id in FOCUSLESS_ACTIVE:
            self.assert_bucket(state_id, st.OVER, "NO-TEXT-TARGET")

    def test_genuine_ime_states_keep_the_facility(self):
        for state_id in GENUINE_IME:
            self.assert_bucket(state_id, st.FAC, "IME")

    def test_every_fac_state_resolves_a_text_target(self):
        for verdict in self.census.verdicts:
            fields = sm.parse_state_id(verdict.state_id)
            if verdict.bucket == st.FAC:
                self.assertIsNotNone(st.text_target(fields), verdict.state_id)
            if verdict.bucket == st.OVER and verdict.rule_id == "NO-TEXT-TARGET":
                self.assertIsNone(st.text_target(fields), verdict.state_id)

    def test_active_states_without_a_text_target_are_never_fac(self):
        for verdict in self.census.verdicts:
            fields = sm.parse_state_id(verdict.state_id)
            if fields["input-method"] == "active" and st.text_target(fields) is None:
                self.assertNotEqual(verdict.bucket, st.FAC, verdict.state_id)

    def test_text_target_reads_panel_menu_and_focus(self):
        def resolve(panel="launcher", menu="none", focus="overlays", pointer="idle"):
            return st.text_target(
                {
                    "panel": panel,
                    "menu": menu,
                    "pointer": pointer,
                    "focus": focus,
                    "session": "unlocked",
                    "input-method": "active",
                }
            )

        assert_rows(self, (("default", self.assertEqual, lambda: resolve().qml, lambda: "prototype/classic/LauncherOverlay.qml"), ("window", self.assertEqual, lambda: resolve(focus="window-content").qml, lambda: "prototype/classic/PreviewWindow.qml")))
        assert_one_rows(self, (("settings", self.assertIsNone, lambda: resolve(panel="settings")), ("menu", self.assertIsNone, lambda: resolve(menu="open-focused")), ("closed", self.assertIsNone, lambda: resolve(panel="closed")), ("nofocus", self.assertIsNone, lambda: resolve(focus="none")), ("docktile", self.assertIsNone, lambda: resolve(focus="dock-tile"))))

    def test_rules_are_invariant_to_dimensions_they_do_not_read(self):
        for rule in st.RULES:
            for state in sm.enumerate_states():
                if not rule.holds(state.fields):
                    continue
                for dimension in sm.DIMENSIONS:
                    if dimension.name in rule.reads:
                        continue
                    for value in dimension.values:
                        flipped = dict(state.fields)
                        flipped[dimension.name] = value
                        self.assertTrue(
                            rule.holds(flipped),
                            "{} depends on unread dimension {} at {}".format(
                                rule.rule_id, dimension.name, state.id
                            ),
                        )

    def test_triage_does_not_change_matrix_coverage(self):
        assert_rows(self, (("total", self.assertEqual, lambda: self.matrix.total, lambda: 1280), ("reachable", self.assertEqual, lambda: self.matrix.reachable, lambda: 524), ("impossible", self.assertEqual, lambda: self.matrix.impossible, lambda: 756), ("covered", self.assertEqual, lambda: self.matrix.covered, lambda: 2), ("missing", self.assertEqual, lambda: self.matrix.missing, lambda: 522)))


class SourceTests(unittest.TestCase):
    def test_panel_surfaces_cover_every_open_panel(self):
        values = next(d.values for d in sm.DIMENSIONS if d.name == "panel")
        assert_rows(self, (("panels", self.assertEqual, lambda: {value for value in values if value != "closed"}, lambda: set(st.PANEL_QML)), ("union", self.assertEqual, lambda: set(st.PANEL_QML), lambda: set(st.TEXTLESS_PANELS) | set(st.PANEL_TEXT_TARGETS))))
        self.assertFalse(set(st.TEXTLESS_PANELS) & set(st.PANEL_TEXT_TARGETS))

    def test_source_declarations_agree_with_the_qml(self):
        self.assertEqual(st.verify_sources(), ())

    def test_source_check_bites_on_a_new_text_field(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for qml in set(st.PANEL_QML.values()) | {st.WINDOW_TEXT_TARGET.qml}:
                path = root / qml
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("Item {}\n", encoding="utf-8")
            launcher = root / st.PANEL_TEXT_TARGETS["launcher"].qml
            launcher.write_text("TextField {}\n", encoding="utf-8")
            preview = root / st.WINDOW_TEXT_TARGET.qml
            preview.write_text("TextField {}\n", encoding="utf-8")
            self.assertEqual(st.verify_sources(root), ())
            settings = root / st.PANEL_QML["settings"]
            settings.write_text("Item { TextField {} }\n", encoding="utf-8")
            problems = st.verify_sources(root)
            self.assertEqual(len(problems), 1)
            self.assertIn("settings", problems[0])

    def test_cli_json_matches_the_census(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = st.main(["--format", "json"])
        document = json.loads(out.getvalue())
        assert_rows(self, (("code", self.assertEqual, lambda: code, lambda: 0), ("total", self.assertEqual, lambda: document["buckets"]["total"], lambda: 522), ("over", self.assertEqual, lambda: document["buckets"][st.OVER], lambda: 497), ("fac", self.assertEqual, lambda: document["buckets"][st.FAC], lambda: 5)))


if __name__ == "__main__":
    unittest.main()
