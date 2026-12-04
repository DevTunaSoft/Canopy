"""Offline unit tests for trusted window-role mapping.

No window manager, Qt bridge or live window is observed; every case is a pure
transform of host-supplied records.
"""
from dataclasses import FrozenInstanceError
import unittest

from canopy_features.windows import window_roles as roles


def record(window_id=1, app_id="nemo", hints=("app",), parent_id=None):
    return roles.WindowRecord(window_id, app_id, tuple(hints), parent_id)


class ClassificationTests(unittest.TestCase):
    def test_app_hint_is_trusted(self):
        resolved = roles.classify(record(hints=("app",)))
        self.assertEqual(resolved, roles.ResolvedRole("app", True, False))

    def test_missing_hint_is_untrusted_unknown(self):
        self.assertEqual(roles.classify(record(hints=())),
                         roles.ResolvedRole("unknown", False, False))

    def test_unrecognized_hint_fails_closed(self):
        self.assertEqual(roles.classify(record(hints=("overlay",))),
                         roles.ResolvedRole("unknown", False, False))

    def test_mixed_trusted_hints_are_ambiguous(self):
        resolved = roles.classify(record(hints=("app", "dialog")))
        self.assertEqual(resolved, roles.ResolvedRole("unknown", False, True))

    def test_repeated_identical_hints_are_not_ambiguous(self):
        resolved = roles.classify(record(hints=("app", "app")))
        self.assertEqual(resolved, roles.ResolvedRole("app", True, False))

    def test_untrusted_role_request_is_refused(self):
        with self.assertRaises(roles.WindowRoleError):
            roles.policy_for("overlay")
        with self.assertRaises(roles.WindowRoleError):
            roles.policy_for(None)

    def test_policy_lookup_returns_the_frozen_policy(self):
        policy = roles.policy_for("dialog")
        self.assertTrue(policy.transient)
        self.assertFalse(policy.switchable)


class DockGroupTests(unittest.TestCase):
    def test_app_windows_group_by_app_id(self):
        groups = roles.build_dock_groups((
            record(1, "nemo"), record(2, "firefox"), record(3, "nemo"),
        ))
        self.assertEqual(groups, (
            roles.DockGroup(("app", "firefox"), (2,)),
            roles.DockGroup(("app", "nemo"), (1, 3)),
        ))

    def test_transient_window_joins_its_parent_group(self):
        groups = roles.build_dock_groups((
            record(1, "nemo"),
            record(2, "nemo", hints=("dialog",), parent_id=1),
        ))
        self.assertEqual(groups, (roles.DockGroup(("app", "nemo"), (1, 2)),))

    def test_orphan_transient_window_is_not_merged_into_an_app(self):
        groups = roles.build_dock_groups((
            record(1, "nemo"),
            record(2, "nemo", hints=("dialog",), parent_id=99),
        ))
        self.assertEqual(groups, (
            roles.DockGroup(("app", "nemo"), (1,)),
            roles.DockGroup(("orphan", "nemo"), (2,)),
        ))

    def test_parent_cycle_terminates_at_a_bounded_orphan(self):
        groups = roles.build_dock_groups((
            record(1, "nemo", hints=("dialog",), parent_id=2),
            record(2, "nemo", hints=("dialog",), parent_id=1),
        ))
        self.assertEqual(groups, (roles.DockGroup(("orphan", "nemo"), (1, 2)),))

    def test_non_groupable_roles_are_omitted(self):
        groups = roles.build_dock_groups((
            record(1, "desktop", hints=("desktop",)),
            record(2, "nemo", hints=("app",)),
        ))
        self.assertEqual(groups, (roles.DockGroup(("app", "nemo"), (2,)),))

    def test_transient_without_a_parent_gets_an_orphan_group(self):
        groups = roles.build_dock_groups((
            record(1, "splash", hints=("splash",)),
        ))
        self.assertEqual(groups, (roles.DockGroup(("orphan", "splash"), (1,)),))

    def test_duplicate_window_id_is_refused(self):
        with self.assertRaises(roles.WindowRoleError):
            roles.build_dock_groups((record(1), record(1)))

    def test_oversized_record_set_is_refused(self):
        records = tuple(record(index + 1) for index in range(roles.MAX_WINDOWS + 1))
        with self.assertRaises(roles.WindowRoleError):
            roles.build_dock_groups(records)

    def test_malformed_records_are_refused(self):
        with self.assertRaises(roles.WindowRoleError):
            roles.build_dock_groups(({"window_id": 1},))
        with self.assertRaises(roles.WindowRoleError):
            roles.build_dock_groups((record(0),))
        with self.assertRaises(roles.WindowRoleError):
            roles.build_dock_groups((record(1, "nemo\x07"),))
        with self.assertRaises(roles.WindowRoleError):
            roles.build_dock_groups("nemo")


class SwitchOrderTests(unittest.TestCase):
    def test_switch_order_keeps_apps_in_input_order(self):
        order = roles.switch_order((
            record(3, "nemo"),
            record(1, "firefox"),
            record(2, "nemo", hints=("dialog",), parent_id=3),
        ))
        self.assertEqual(order, (3, 1))

    def test_switch_order_skips_untrusted_and_non_switchable_roles(self):
        order = roles.switch_order((
            record(1, "nemo", hints=()),
            record(2, "dock", hints=("dock",)),
            record(3, "firefox"),
        ))
        self.assertEqual(order, (3,))

    def test_records_are_frozen(self):
        frozen = record()
        with self.assertRaises(FrozenInstanceError):
            frozen.app_id = "changed"


if __name__ == "__main__":
    unittest.main()
