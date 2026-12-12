from contextlib import redirect_stdout; import io; import json; from pathlib import Path; import sys; import tempfile; import unittest; sys.path.insert(0, str(Path(__file__).resolve().parents[1])); from tests.subtest_tables_support import assert_one_rows, assert_rows  ; from tools.qa import state_matrix as sm  ; from tools.qa import state_triage as st  # noqa: E402
TEXTLESS_ACTIVE = tuple(
    "{}/none/{}/overlays/unlocked/active".format(panel, pointer)
    for panel in st.TEXTLESS_PANELS
    for pointer in ("idle", "hover-dock", "hover-panel")
); NO_OVERLAY_ACTIVE = (
    "closed/none/idle/overlays/unlocked/active",
    "closed/none/hover-dock/overlays/unlocked/active",
); MENU_SCOPE_ACTIVE = (
    "closed/open-focused/idle/overlays/unlocked/active",
    "closed/open-focused/hover-dock/overlays/unlocked/active",
); FOCUSLESS_ACTIVE = (
    "closed/none/idle/none/unlocked/active",
    "closed/none/idle/dock-tile/unlocked/active",
    "closed/none/hover-dock/none/unlocked/active",
    "closed/none/hover-dock/dock-tile/unlocked/active",
); GENUINE_IME = (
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
        ); cls.census = st.triage(cls.matrix)
    def assert_bucket(self, state_id, bucket, rule_id):
        verdict = st.verdict_for(state_id); self.assertEqual(verdict.state_id, state_id); self.assertEqual(verdict.bucket, bucket, state_id); self.assertEqual(verdict.rule_id, rule_id, state_id)
    def test_census_counts_are_the_remeasured_totals(self):
        assert_rows(self, (("total", self.assertEqual, lambda: self.census.total, lambda: 522), ("buckets", self.assertEqual, lambda: {bucket: self.census.by_bucket.get(bucket, 0) for bucket in st.BUCKETS}, lambda: {st.OVER: 497, st.GAP: 20, st.FAC: 5}), ("no_text", self.assertEqual, lambda: self.census.by_rule["NO-TEXT-TARGET"], lambda: 17), ("ime", self.assertEqual, lambda: self.census.by_rule["IME"], lambda: 5), ("rules_total", self.assertEqual, lambda: sum(self.census.by_rule.values()), lambda: self.census.total), ("buckets_total", self.assertEqual, lambda: sum(self.census.by_bucket.values()), lambda: self.census.total)))
        for label, states, bucket, rule_id in (("textless_panel", TEXTLESS_ACTIVE, st.OVER, "NO-TEXT-TARGET"), ("no_overlay_or_menu", NO_OVERLAY_ACTIVE + MENU_SCOPE_ACTIVE, st.OVER, "NO-TEXT-TARGET"), ("focusless", FOCUSLESS_ACTIVE, st.OVER, "NO-TEXT-TARGET"), ("genuine_ime", GENUINE_IME, st.FAC, "IME")):
            with self.subTest(family=label):
                for state_id in states:
                    self.assert_bucket(state_id, bucket, rule_id)
        self.assertEqual(len(TEXTLESS_ACTIVE), 9)
        for verdict in self.census.verdicts:
            fields = sm.parse_state_id(verdict.state_id)
            with self.subTest(state=verdict.state_id):
                if verdict.bucket == st.FAC: self.assertIsNotNone(st.text_target(fields), verdict.state_id)
                if verdict.bucket == st.OVER and verdict.rule_id == "NO-TEXT-TARGET": self.assertIsNone(st.text_target(fields), verdict.state_id)
                if fields["input-method"] == "active" and st.text_target(fields) is None: self.assertNotEqual(verdict.bucket, st.FAC, verdict.state_id)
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
        assert_rows(self, (("default", self.assertEqual, lambda: resolve().qml, lambda: "prototype/classic/LauncherOverlay.qml"), ("window", self.assertEqual, lambda: resolve(focus="window-content").qml, lambda: "prototype/classic/PreviewWindow.qml"))); assert_one_rows(self, (("settings", self.assertIsNone, lambda: resolve(panel="settings")), ("menu", self.assertIsNone, lambda: resolve(menu="open-focused")), ("closed", self.assertIsNone, lambda: resolve(panel="closed")), ("nofocus", self.assertIsNone, lambda: resolve(focus="none")), ("docktile", self.assertIsNone, lambda: resolve(focus="dock-tile"))))
        assert_rows(self, (("total", self.assertEqual, lambda: self.matrix.total, lambda: 1280), ("reachable", self.assertEqual, lambda: self.matrix.reachable, lambda: 524), ("impossible", self.assertEqual, lambda: self.matrix.impossible, lambda: 756), ("covered", self.assertEqual, lambda: self.matrix.covered, lambda: 2), ("missing", self.assertEqual, lambda: self.matrix.missing, lambda: 522)))
class SourceTests(unittest.TestCase):
    def test_panel_surfaces_and_sources_agree(self):
        values = next(d.values for d in sm.DIMENSIONS if d.name == "panel"); assert_rows(self, (("panels", self.assertEqual, lambda: {value for value in values if value != "closed"}, lambda: set(st.PANEL_QML)), ("union", self.assertEqual, lambda: set(st.PANEL_QML), lambda: set(st.TEXTLESS_PANELS) | set(st.PANEL_TEXT_TARGETS)), ("disjoint", self.assertFalse, lambda: bool(set(st.TEXTLESS_PANELS) & set(st.PANEL_TEXT_TARGETS)), lambda: False), ("sources", self.assertEqual, lambda: st.verify_sources(), lambda: ())))
if __name__ == "__main__":
    unittest.main()
