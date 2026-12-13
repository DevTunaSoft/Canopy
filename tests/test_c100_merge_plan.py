"""C100: the merge planner orders a queue it can actually execute.

Every test builds its own fixture pin table and fixture pull-request
descriptions.  No test talks to GitHub, no test merges anything, and the one
subprocess test runs the planner in dry-run mode only.
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tools.qa import merge_plan

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

REPO = Path(__file__).resolve().parents[1]
TRUNK = "integration/canopy-plasma6-20261127"

PIN_SOURCES = {
    "tests/test_native_display_response.py": '''
"""fixture"""
MERGED_SHA256 = {
    "src/main.cpp":
        "1" * 64,
    "tests/test_display.py":
        "2" * 64,
}
''',
    "tests/test_classic_status_a11y.py": '''
BASE_VISUAL_PROJECTION_SHA256 = {
    "Panel.qml": "3" * 64,
    "Overlay.qml": "4" * 64,
}
''',
    "tests/test_nd041_native_settings_controls_wiring.py": '''
RENDERED_VISUAL_SHA256 = {
    "Panel.qml": "5" * 64,
}
''',
    "tests/test_classic_qt_source.py": '''
class TestApproved(unittest.TestCase):
    def test_restored_geometry_leaves_approved_visual_blobs_unchanged(self):
        pinned = {
            "art/Icon.png": "6" * 40,
        }
''',
    "tools/protected_asset_guard.py": '''
PROTECTED_FILES = {
    "art/owner.png": ("7" * 64, 10),
}
''',
    merge_plan.MANIFEST_PATH: json.dumps({
        "schema_version": 1,
        "icons": [{"name": "Icon", "path": "icons/Icon.png", "sha256": "8" * 64}],
        "wallpaper": {"path": "wallpaper/Wave.png", "sha256": "9" * 64},
    }),
}


def fixture_pins() -> merge_plan.PinIndex:
    """A pin table built from module sources, parsed by the real loader."""
    def read(rel: str) -> str:
        try:
            return PIN_SOURCES[rel]
        except KeyError as exc:
            raise FileNotFoundError(rel) from exc
    return merge_plan.PinIndex.load(read)


def pr(number, base, head, files=(), state="CLEAN"):
    return merge_plan.PullRequest(number=number, base=base, head=head,
                                  files=tuple(files), merge_state=state)


def queue(*rows, conflicts=None, behind=(), **extra):
    data = {
        "trunk": TRUNK,
        "pull_requests": [
            {"number": row[0], "base": row[1], "head": row[2],
             "files": list(row[3]),
             "merge_state": row[4] if len(row) > 4 else "CLEAN"}
            for row in rows
        ],
        "conflicts": conflicts or [],
        "behind": list(behind),
    }
    data.update(extra)
    return merge_plan.FixtureProvider(data)


class PinDiscoveryTests(unittest.TestCase):
    def test_pin_table_discovery_resolves_every_kind(self):
        pins = fixture_pins()
        keys = {table.key for table in pins.tables}
        self.assertEqual(
            keys, {"MERGED_SHA256", "BASE_VISUAL_PROJECTION_SHA256",
                   "RENDERED_VISUAL_SHA256", "pinned", "PROTECTED_FILES",
                   "manifest"})
        self.assertIn("src/main.cpp", pins.paths)
        # a basename table resolves against its source root
        self.assertIn("prototype/classic/Panel.qml", pins.paths)
        self.assertIn("art/Icon.png", pins.paths)
        self.assertIn("prototype/classic/assets/approved/icons/Icon.png", pins.paths)

    def test_a_file_in_two_tables_reports_both_pins(self):
        pins = fixture_pins()
        keys = tuple(table.key for table in pins.tables_for("prototype/classic/Panel.qml"))
        self.assertEqual(keys, ("BASE_VISUAL_PROJECTION_SHA256",
                                "RENDERED_VISUAL_SHA256"))

    def test_missing_pin_table_fails_closed(self):
        with self.assertRaises(merge_plan.PlanError):
            merge_plan.PinIndex.load(lambda rel: "X = 1\n")


class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.pins = fixture_pins()

    def test_stack_parent_merges_before_child_even_when_child_is_numbered_first(self):
        provider = queue(
            (1, "feat/parent", "feat/child", ["src/other.cpp"]),
            (2, TRUNK, "feat/parent", ["src/other.cpp"]),
        )
        plan = merge_plan.build_plan(TRUNK, [provider.pull(1), provider.pull(2)],
                                     self.pins)
        self.assertLess(plan.merge_step(2), plan.merge_step(1))
        self.assertEqual(merge_plan.validate_plan(plan), [])
        self.assertEqual(plan.verdict(), "PLAN OK")

    def test_two_pin_movers_get_a_refresh_between_them(self):
        provider = queue(
            (10, TRUNK, "a", ["src/main.cpp"]),
            (11, TRUNK, "b", ["src/main.cpp"]),
        )
        plan = merge_plan.build_plan(TRUNK, [provider.pull(10), provider.pull(11)],
                                     self.pins)
        first, second = plan.merge_step(10), plan.merge_step(11)
        between = [s for s in plan.steps if first < s.index < second]
        self.assertEqual([s.action for s in between if s.action != "SYNC"], ["REFRESH"])
        self.assertEqual(between[0].pin, "MERGED_SHA256")
        self.assertEqual(merge_plan.validate_plan(plan), [])

    def test_refresh_names_the_table_and_the_file_it_rewrites(self):
        provider = queue((12, TRUNK, "a", ["src/main.cpp"]))
        plan = merge_plan.build_plan(TRUNK, [provider.pull(12)], self.pins)
        refresh = [s for s in plan.steps if s.action == merge_plan.REFRESH]
        self.assertEqual(len(refresh), 1)
        self.assertEqual(refresh[0].pin, "MERGED_SHA256")
        self.assertEqual(refresh[0].file, "tests/test_native_display_response.py")
        self.assertIn("REFRESH MERGED_SHA256 -> tests/test_native_display_response.py",
                      plan.render())

    def test_no_pin_pull_requests_keep_input_order_without_a_refresh(self):
        provider = queue(
            (20, TRUNK, "a", ["docs/a.md"]),
            (21, TRUNK, "b", ["docs/b.md"]),
        )
        plan = merge_plan.build_plan(TRUNK, [provider.pull(20), provider.pull(21)],
                                     self.pins)
        self.assertEqual([s.pr for s in plan.steps if s.action == "MERGE"], [20, 21])
        self.assertFalse([s for s in plan.steps if s.action == merge_plan.REFRESH])
        self.assertEqual(plan.rows()[0][2], "-")

    def test_a_pull_request_that_moves_two_pins_gets_two_refreshes(self):
        provider = queue((30, TRUNK, "a", ["prototype/classic/Panel.qml"]))
        plan = merge_plan.build_plan(TRUNK, [provider.pull(30)], self.pins)
        refresh = [s for s in plan.steps if s.action == merge_plan.REFRESH]
        self.assertEqual(sorted(s.pin for s in refresh),
                         ["BASE_VISUAL_PROJECTION_SHA256", "RENDERED_VISUAL_SHA256"])
        self.assertEqual(plan.rows()[0][2],
                         "BASE_VISUAL_PROJECTION_SHA256, RENDERED_VISUAL_SHA256")

    def test_three_pin_movers_are_serialized_one_refresh_each(self):
        provider = queue(
            (40, TRUNK, "a", ["src/main.cpp"]),
            (41, TRUNK, "b", ["src/main.cpp"]),
            (42, TRUNK, "c", ["src/main.cpp"]),
        )
        plan = merge_plan.build_plan(
            TRUNK, [provider.pull(n) for n in (40, 41, 42)], self.pins)
        merges = [s.pr for s in plan.steps if s.action == "MERGE"]
        self.assertEqual(merges, [40, 41, 42])
        for first, second in zip(merges, merges[1:]):
            between = [s for s in plan.steps
                       if plan.merge_step(first) < s.index < plan.merge_step(second)]
            self.assertTrue(any(s.action == "REFRESH" and s.pin == "MERGED_SHA256"
                                for s in between))
        self.assertEqual(merge_plan.validate_plan(plan), [])

    def test_a_clean_but_behind_branch_still_gets_a_sync_first(self):
        provider = queue((55, TRUNK, "a", ["docs/a.md"]), behind=[55])
        plan = merge_plan.build_plan(TRUNK, [provider.pull(55)], self.pins,
                                     needs_sync=provider.needs_sync)
        self.assertEqual([s.action for s in plan.steps], ["SYNC", "MERGE"])

    def test_sync_precedes_every_merge_after_the_first(self):
        provider = queue(
            (50, TRUNK, "a", ["docs/a.md"]),
            (51, TRUNK, "b", ["docs/b.md"]),
        )
        plan = merge_plan.build_plan(TRUNK, [provider.pull(50), provider.pull(51)],
                                     self.pins)
        self.assertEqual(plan.steps[0].action, "MERGE")
        second_merge = plan.merge_step(51)
        self.assertEqual(plan.steps[second_merge - 2].action, "SYNC")
        self.assertEqual(plan.steps[second_merge - 2].pr, 51)


class BlockerTests(unittest.TestCase):
    def setUp(self):
        self.pins = fixture_pins()

    def test_parent_missing_from_the_input_is_reported_not_planned(self):
        provider = queue((60, "feat/not-in-input", "feat/orphan", ["src/main.cpp"]))
        plan = merge_plan.build_plan(TRUNK, [provider.pull(60)], self.pins)
        self.assertTrue(plan.blocked)
        self.assertIsNone(plan.merge_step(60))
        self.assertIn("feat/not-in-input", plan.rows()[0][4])
        self.assertIn("PLAN BLOCKED: #60", plan.render())

    def test_child_of_a_deferred_parent_is_not_planned(self):
        provider = queue(
            (61, "feat/absent", "feat/a", ["docs/a.md"]),
            (62, "feat/a", "feat/b", ["docs/b.md"]),
        )
        plan = merge_plan.build_plan(TRUNK, [provider.pull(61), provider.pull(62)],
                                     self.pins)
        self.assertTrue(plan.blocked)
        self.assertIsNone(plan.merge_step(62))
        self.assertIn("parent #61", [pr.blocker for pr in plan.prs
                                     if pr.number == 62][0])

    def test_conflicting_pin_movers_defer_the_later_one(self):
        provider = queue(
            (70, TRUNK, "a", ["src/main.cpp"]),
            (71, TRUNK, "b", ["src/main.cpp"]),
            conflicts=[{"a": 70, "b": 71, "paths": ["src/main.cpp"]}],
        )
        plan = merge_plan.build_plan(
            TRUNK, [provider.pull(70), provider.pull(71)], self.pins,
            conflicts=provider.conflicts)
        self.assertEqual(plan.merge_step(70), 1)
        self.assertIsNone(plan.merge_step(71))
        deferred = [pr for pr in plan.prs if pr.number == 71][0]
        self.assertIn("conflicts with #70 on src/main.cpp", deferred.blocker)
        self.assertEqual(deferred.deferred_after, "MERGED_SHA256")

    def test_a_conflict_confined_to_the_pin_table_does_not_defer(self):
        provider = queue(
            (72, TRUNK, "a", ["src/main.cpp"]),
            (73, TRUNK, "b", ["src/main.cpp"]),
            conflicts=[{"a": 72, "b": 73,
                        "paths": ["tests/test_native_display_response.py"]}],
        )
        plan = merge_plan.build_plan(
            TRUNK, [provider.pull(72), provider.pull(73)], self.pins,
            conflicts=provider.conflicts)
        self.assertIsNotNone(plan.merge_step(73))
        self.assertFalse(plan.blocked)

    def test_a_content_conflict_with_the_trunk_blocks_the_branch(self):
        provider = queue((74, TRUNK, "a", ["src/main.cpp"]))
        provider._sync = {74: frozenset({"src/other.cpp"})}
        plan = merge_plan.build_plan(TRUNK, [provider.pull(74)], self.pins,
                                     sync_conflicts=provider.sync_conflicts)
        self.assertTrue(plan.blocked)
        self.assertIsNone(plan.merge_step(74))
        self.assertIn("merging the trunk into the branch conflicts on src/other.cpp",
                      plan.rows()[0][4])

    def test_a_sync_conflict_in_the_pin_table_is_a_note_not_a_blocker(self):
        provider = queue((75, TRUNK, "a", ["src/main.cpp"]))
        provider._sync = {75: frozenset({"tests/test_native_display_response.py"})}
        plan = merge_plan.build_plan(TRUNK, [provider.pull(75)], self.pins,
                                     sync_conflicts=provider.sync_conflicts)
        self.assertFalse(plan.blocked)
        self.assertEqual(plan.merge_step(75), 1)
        self.assertTrue(any("SYNC conflicts in the pin table only" in note
                            for note in plan.notes))

    def test_blocked_verdict_names_the_reason(self):
        provider = queue((80, "feat/absent", "feat/orphan", ["docs/a.md"]))
        plan = merge_plan.build_plan(TRUNK, [provider.pull(80)], self.pins)
        self.assertEqual(
            plan.verdict(),
            "PLAN BLOCKED: #80 base 'feat/absent' is not the trunk and its parent "
            "is not in the input")

    def test_duplicate_pull_request_is_refused(self):
        provider = queue((90, TRUNK, "a", ["docs/a.md"]))
        with self.assertRaises(merge_plan.PlanError):
            merge_plan.build_plan(TRUNK, [provider.pull(90), provider.pull(90)],
                                  self.pins)


class CheckabilityTests(unittest.TestCase):
    def setUp(self):
        self.pins = fixture_pins()

    def _stack_plan(self):
        provider = queue(
            (1, "feat/parent", "feat/child", ["src/main.cpp"]),
            (2, TRUNK, "feat/parent", ["src/main.cpp"]),
        )
        return provider, merge_plan.build_plan(
            TRUNK, [provider.pull(1), provider.pull(2)], self.pins)

    def test_negative_control_reversing_the_stack_fails_validation(self):
        provider, valid = self._stack_plan()
        self.assertEqual(merge_plan.validate_plan(valid), [])
        reversed_plan = merge_plan.build_plan(
            TRUNK, [provider.pull(1), provider.pull(2)], self.pins,
            order_override=[1, 2])
        problems = merge_plan.validate_plan(reversed_plan)
        self.assertTrue(problems)
        self.assertIn("child #1 merges before parent #2", problems[0])

    def test_negative_control_a_dropped_refresh_fails_validation(self):
        provider = queue(
            (3, TRUNK, "a", ["src/main.cpp"]),
            (4, TRUNK, "b", ["src/main.cpp"]),
        )
        plan = merge_plan.build_plan(TRUNK, [provider.pull(3), provider.pull(4)],
                                     self.pins)
        self.assertEqual(merge_plan.validate_plan(plan), [])
        plan.steps = [s for s in plan.steps if s.action != "REFRESH"]
        problems = merge_plan.validate_plan(plan)
        self.assertTrue(any("no REFRESH MERGED_SHA256" in p for p in problems))

    def test_table_has_the_required_columns_in_order(self):
        _, plan = self._stack_plan()
        header = plan.table().splitlines()[0]
        cells = [cell.strip() for cell in header.split("|")]
        self.assertEqual(cells, ["pr", "base", "pins moved", "position in order",
                                 "blocker"])

    def test_every_input_pull_request_has_exactly_one_row(self):
        provider = queue(
            (1, "feat/parent", "feat/child", []),
            (2, TRUNK, "feat/parent", []),
            (5, "feat/absent", "feat/orphan", []),
        )
        plan = merge_plan.build_plan(
            TRUNK, [provider.pull(1), provider.pull(2), provider.pull(5)], self.pins)
        self.assertEqual([row[0] for row in plan.rows()], ["#1", "#2", "#5"])

    def test_json_plan_carries_verdict_steps_and_positions(self):
        _, plan = self._stack_plan()
        data = json.loads(json.dumps(plan.to_json()))
        self.assertEqual(data["verdict"], "PLAN OK")
        self.assertEqual(data["trunk"], TRUNK)
        self.assertEqual([s["action"] for s in data["steps"]],
                         ["MERGE", "REFRESH", "SYNC", "MERGE", "REFRESH"])
        self.assertEqual({pr["number"]: pr["position"] for pr in data["pull_requests"]},
                         {2: 1, 1: 4})
        self.assertTrue(any(table["key"] == "MERGED_SHA256"
                            for table in data["pin_tables"]))


class CliTests(unittest.TestCase):
    def test_apply_is_refused_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "queue.json"
            fixture.write_text(json.dumps({
                "trunk": TRUNK,
                "pull_requests": [{"number": 1, "base": TRUNK, "head": "a",
                                   "files": ["docs/a.md"]}],
            }), encoding="utf-8")
            err = io.StringIO()
            with redirect_stderr(err):
                code = merge_plan.main(["--fixture", str(fixture), "--apply"])
            self.assertEqual(code, merge_plan.EXIT_ERROR)
            self.assertIn("never merges", err.getvalue())

    def test_fixture_queue_prints_an_executable_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "queue.json"
            fixture.write_text(json.dumps({
                "trunk": TRUNK,
                "pull_requests": [
                    {"number": 2, "base": TRUNK, "head": "feat/parent",
                     "files": ["prototype/classic/main.cpp"]},
                    {"number": 3, "base": "feat/parent", "head": "feat/child",
                     "files": ["prototype/classic/main.cpp"]},
                ],
            }), encoding="utf-8")
            out = run_required(
                [sys.executable, str(REPO / "tools/qa/merge_plan.py"),
                 "--fixture", str(fixture), "--repo", str(REPO)],
                timeout=180, encoding="utf-8", cwd=str(REPO),
                label="merge_plan.py " + str(fixture))
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("MERGE #2", out.stdout)
            self.assertIn("REFRESH MERGED_SHA256", out.stdout)
            self.assertTrue(out.stdout.strip().endswith("PLAN OK"), out.stdout)

    def test_json_mode_prints_only_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "queue.json"
            fixture.write_text(json.dumps({
                "trunk": TRUNK,
                "pull_requests": [{"number": 4, "base": TRUNK, "head": "a",
                                   "files": []}],
            }), encoding="utf-8")
            out = run_required(
                [sys.executable, str(REPO / "tools/qa/merge_plan.py"),
                 "--fixture", str(fixture), "--repo", str(REPO), "--json"],
                timeout=180, encoding="utf-8", cwd=str(REPO),
                label="merge_plan.py --json " + str(fixture))
            self.assertEqual(out.returncode, 0, out.stderr)
            data = json.loads(out.stdout)
            self.assertEqual(data["verdict"], "PLAN OK")


class RealTreeTests(unittest.TestCase):
    def test_the_repository_pin_tables_name_main_cpp(self):
        pins = merge_plan.PinIndex.load(merge_plan.reader_from_disk(REPO))
        tables = {table.key: table for table in pins.tables}
        self.assertIn("prototype/classic/main.cpp", tables["MERGED_SHA256"].paths)
        self.assertEqual(tables["RENDERED_VISUAL_SHA256"].module,
                         "tests/test_nd041_native_settings_controls_wiring.py")


if __name__ == "__main__":
    unittest.main()
