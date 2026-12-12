"""Contract tests for the settings launch request boundary.

Covers each domain's argv reaching the launcher, the control-centre fallback
when a module is absent, the named refusal of an unknown row, the enforced argv
shape (one or two elements, no spaces, allowlisted program, resolver module id),
the resolver's reason reaching the caller verbatim, and the claim that no new
exec surface was introduced: same GIO bridge, same allowlist, same desktop ids.
"""

import ast
import re
import types
import unittest
from pathlib import Path

from canopy_features.apps import launch_argv
from canopy_features.system import app_launcher as launcher
from canopy_features.system import settings_targets as targets
from tests.subtest_tables_support import assert_one_rows, assert_rows


REPORTED = tuple(entry.module for entry in targets.DOMAIN_TARGETS.values())
ROOT = Path(__file__).resolve().parents[1]
SOURCE_PATH = Path(launcher.__file__)
CPP_PATH = ROOT / "prototype" / "classic" / "SystemAppLauncher.cpp"


def _read_cpp_settings_candidates():
    """The desktop ids in ``candidatesFor("Settings")``, read from the source."""
    text = CPP_PATH.read_text(encoding="utf-8")
    marker = text.index('QStringLiteral("Settings"), {')
    block = text[marker:text.index("}}", marker)]
    return tuple(re.findall(r'QStringLiteral\("([^"]+\.desktop)"\)', block))


class EveryDomainRequestsItsPageTests(unittest.TestCase):
    def test_network_requests_the_network_module(self):
        launch = launcher.settings_launch_for_domain("network", REPORTED)
        self.assertEqual(launch.argv, ("systemsettings", "kcm_networkmanagement"))
        self.assertEqual(launch.status, targets.STATUS_MODULE)
        self.assertTrue(launch.targets_page)
        self.assertEqual(launch.module, "kcm_networkmanagement")

    def test_audio_requests_the_sound_module(self):
        launch = launcher.settings_launch_for_domain("audio", REPORTED)
        self.assertEqual(launch.argv, ("systemsettings", "kcm_pulseaudio"))
        self.assertEqual(launch.status, targets.STATUS_MODULE)

    # One row per former sibling method; the label is that method's name.
    POWER_REQUESTS_ENERGY_ROWS_CASES = (
        # label, v0, v1, v2
        ('test_power_requests_the_energy_module', 'power', 'systemsettings', 'kcm_powerdevilprofilesconfig'),
        ('test_session_requests_the_desktop_session_module', 'session', 'systemsettings', 'kcm_smserver'),
    )

    def test_power_requests_energy_rows(self):
        for label, v0, v1, v2 in self.POWER_REQUESTS_ENERGY_ROWS_CASES:
            with self.subTest(label):
                launch = launcher.settings_launch_for_domain(v0, REPORTED)
                self.assertEqual(launch.argv, (v1, v2))

    def test_sound_synonym_reaches_the_same_argv_as_audio(self):
        by_alias = launcher.settings_launch_for_domain("sound", REPORTED)
        by_token = launcher.settings_launch_for_domain("audio", REPORTED)
        self.assertEqual(by_alias.argv, by_token.argv)
        self.assertEqual(by_alias.domain, "audio")

    def test_every_domain_requests_exactly_program_plus_module(self):
        for domain in targets.DOMAINS:
            launch = launcher.settings_launch_for_domain(domain, REPORTED)
            self.assertEqual(len(launch.argv), 2, domain)
            self.assertEqual(launch.argv[0], targets.SETTINGS_PROGRAM, domain)
            self.assertEqual(launch.argv[1], targets.DOMAIN_TARGETS[domain].module)
            self.assertIs(launcher.validate_settings_argv(launch.argv), launch.argv)
            self.assertTrue(launch.requestable, domain)
            self.assertEqual(launch.reason, targets.REASON_MODULE_TARGETED)

    def test_a_page_request_is_not_a_desktop_file_name(self):
        launch = launcher.settings_launch_for_domain("network", REPORTED)
        self.assertFalse(any(token.endswith(".desktop") for token in launch.argv))


class MissingModuleFallsBackToTheCentreTests(unittest.TestCase):
    def test_absent_module_requests_the_control_centre(self):
        launch = launcher.settings_launch_for_domain("network", ("kcm_other",))
        self.assertEqual(launch.argv, ("systemsettings",))
        self.assertEqual(launch.status, targets.STATUS_CONTROL_CENTRE)
        self.assertFalse(launch.targets_page)
        self.assertTrue(launch.requestable)

    def test_absent_module_reason_is_module_not_installed(self):
        launch = launcher.settings_launch_for_domain("power", ("kcm_other",))
        assert_rows(self, (
            ('launch.reason', self.assertEqual, lambda: launch.reason, lambda: targets.REASON_MODULE_NOT_INSTALLED),
            ('launch.row_reason', self.assertEqual, lambda: launch.row_reason, lambda: "module-not-installed"),
            ('launch.row_reason #2', self.assertNotEqual, lambda: launch.row_reason, lambda: "failed"),
        ))

    def test_absent_module_keeps_the_row_title_in_its_disclosure(self):
        launch = launcher.settings_launch_for_domain("audio", ("kcm_other",))
        self.assertIn("Sound", launch.disclosure)
        self.assertTrue(launch.disclosure)

    def test_no_module_list_also_falls_back_to_the_centre(self):
        launch = launcher.settings_launch_for_domain("network", None)
        assert_rows(self, (
            ('launch.argv', self.assertEqual, lambda: launch.argv, lambda: ("systemsettings",)),
            ('launch.reason', self.assertEqual, lambda: launch.reason, lambda: targets.REASON_MODULE_LIST_UNAVAILABLE),
            ('launch.status', self.assertEqual, lambda: launch.status, lambda: targets.STATUS_CONTROL_CENTRE),
        ))

    def test_empty_module_list_is_not_treated_as_absence_evidence(self):
        launch = launcher.settings_launch_for_domain("session", ())
        self.assertEqual(launch.argv, ("systemsettings",))
        self.assertEqual(launch.reason, targets.REASON_MODULE_LIST_UNAVAILABLE)

    def test_malformed_registry_module_still_falls_back(self):
        broken: dict = {
            "network": targets.SettingsModule(
                domain="network", title="Network", module="kcm_bad module",
                listed_as="Edit network connections", package="plasma-nm",
            )
        }
        decision = targets.resolve_settings_target(
            "network", REPORTED, registry=broken
        )
        launch = launcher.request_settings_launch(decision)
        self.assertEqual(launch.argv, ("systemsettings",))
        self.assertEqual(launch.reason, targets.REASON_INVALID_MODULE_ID)

    def test_invalid_table_entry_falls_back_to_the_centre(self):
        broken: dict = {"network": "not-a-module-record"}
        decision = targets.resolve_settings_target(
            "network", REPORTED, registry=broken
        )
        launch = launcher.request_settings_launch(decision)
        assert_rows(self, (
            ('launch.status', self.assertEqual, lambda: launch.status, lambda: targets.STATUS_CONTROL_CENTRE),
            ('launch.argv', self.assertEqual, lambda: launch.argv, lambda: ("systemsettings",)),
            ('launch.reason', self.assertEqual, lambda: launch.reason, lambda: targets.REASON_INVALID_ENTRY),
        ))


class UnknownDomainIsRefusedByNameTests(unittest.TestCase):
    def test_unlisted_domain_launches_nothing(self):
        launch = launcher.settings_launch_for_domain("bluetooth", REPORTED)
        self.assertEqual(launch.argv, ())
        self.assertEqual(launch.status, targets.STATUS_REFUSED)
        self.assertFalse(launch.requestable)
        self.assertFalse(launch.targets_page)

    def test_unlisted_domain_carries_the_named_refusal(self):
        launch = launcher.settings_launch_for_domain("bluetooth", REPORTED)
        self.assertEqual(launch.reason, targets.REASON_UNKNOWN_DOMAIN)
        self.assertEqual(launch.row_reason, "unknown-domain")
        self.assertTrue(launch.disclosure)
        self.assertEqual(launch.claims, ())

    def test_missing_domain_is_refused(self):
        launch = launcher.settings_launch_for_domain(None, REPORTED)
        assert_rows(self, (
            ('launch.status', self.assertEqual, lambda: launch.status, lambda: targets.STATUS_REFUSED),
            ('launch.reason', self.assertEqual, lambda: launch.reason, lambda: targets.REASON_UNKNOWN_DOMAIN),
            ('launch.argv', self.assertEqual, lambda: launch.argv, lambda: ()),
        ))

    # One row per former sibling method; the label is that method's name.
    NON_STRING_DOMAIN_ROWS_CASES = (
        # label, v0
        ('test_non_string_domain_is_refused', 42),
        ('test_dock_label_is_not_a_domain_token', 'Settings'),
    )

    def test_non_string_domain_rows(self):
        for label, v0 in self.NON_STRING_DOMAIN_ROWS_CASES:
            with self.subTest(label):
                launch = launcher.settings_launch_for_domain(v0, REPORTED)
                self.assertEqual(launch.status, targets.STATUS_REFUSED)
                self.assertEqual(launch.argv, ())

    def test_empty_domain_is_refused(self):
        launch = launcher.settings_launch_for_domain("", REPORTED)
        self.assertEqual(launch.status, targets.STATUS_REFUSED)
        self.assertEqual(launch.reason, targets.REASON_UNKNOWN_DOMAIN)

    def test_malformed_decision_is_refused_with_its_own_reason(self):
        launch = launcher.request_settings_launch(object())
        assert_rows(self, (
            ('launch.status', self.assertEqual, lambda: launch.status, lambda: targets.STATUS_REFUSED),
            ('launch.reason', self.assertEqual, lambda: launch.reason, lambda: launcher.REASON_INVALID_DECISION),
            ('launch.argv', self.assertEqual, lambda: launch.argv, lambda: ()),
        ))


class ArgvShapeIsEnforcedTests(unittest.TestCase):
    def test_three_elements_are_refused(self):
        self.assertIsNone(
            launcher.validate_settings_argv(
                ("systemsettings", "kcm_pulseaudio", "kcm_powerdevilprofilesconfig")
            )
        )

    def test_zero_elements_are_refused(self):
        self.assertIsNone(launcher.validate_settings_argv(()))

    # One row per former sibling method; the label is that method's name.
    BYTES_ELEMENT_ROWS_CASES = (
        # label, v0, v1
        ('test_space_in_the_module_is_refused', 'systemsettings', 'kcm_pulseaudio kcm_powerdevilprofilesconfig'),
        ('test_space_in_the_program_is_refused', 'systemsettings --list', 'kcm_pulseaudio'),
        ('test_bytes_element_is_refused', 'systemsettings', b'kcm_pulseaudio'),
    )

    def test_bytes_element_rows(self):
        for label, v0, v1 in self.BYTES_ELEMENT_ROWS_CASES:
            with self.subTest(label):
                self.assertIsNone(launcher.validate_settings_argv((v0, v1)))

    def test_single_smuggled_token_is_refused(self):
        self.assertIsNone(
            launcher.validate_settings_argv(
                ("systemsettings kcm_pulseaudio",)
            )
        )

    def test_non_allowlisted_program_is_refused(self):
        for program in ("bash", "sh", "/usr/bin/systemsettings", "gio"):
            self.assertIsNone(
                launcher.validate_settings_argv((program, "kcm_pulseaudio")),
                program,
            )

    def test_non_module_second_element_is_refused(self):
        for module in ("network", "kcm_Network", "kcm_net-work", "--list",
                       "kcm_", "kcm_pulseaudio;rm"):
            self.assertIsNone(
                launcher.validate_settings_argv(("systemsettings", module)),
                module,
            )

    def test_list_is_not_an_argv_tuple(self):
        self.assertIsNone(
            launcher.validate_settings_argv(["systemsettings", "kcm_pulseaudio"])
        )

    def test_desktop_id_is_not_a_launch_input(self):
        self.assertIsNone(
            launcher.validate_settings_argv(("systemsettings.desktop",))
        )
        self.assertIsNone(
            launcher.validate_settings_argv(
                ("systemsettings.desktop", "kcm_pulseaudio")
            )
        )

    def test_the_two_legitimate_shapes_round_trip(self):
        for argv in (("systemsettings",), ("systemsettings", "kcm_smserver")):
            self.assertIs(launcher.validate_settings_argv(argv), argv)

    def test_tampered_decision_argv_is_refused_not_rebuilt(self):
        smuggled = targets.SettingsTarget(
            requested="network", domain="network", title="Network",
            status=targets.STATUS_MODULE, module="kcm_networkmanagement",
            desktop_id=targets.SETTINGS_DESKTOP_ID,
            argv=("systemsettings kcm_networkmanagement",),
            reason=targets.REASON_MODULE_TARGETED,
            disclosure="System Settings opened on the Network page.",
            provenance=None,
        )
        launch = launcher.request_settings_launch(smuggled)
        assert_rows(self, (
            ('launch.status', self.assertEqual, lambda: launch.status, lambda: targets.STATUS_REFUSED),
            ('launch.argv', self.assertEqual, lambda: launch.argv, lambda: ()),
            ('launch.reason', self.assertEqual, lambda: launch.reason, lambda: launcher.REASON_INVALID_ARGV),
        ))

    def test_decision_module_must_match_its_argv(self):
        mismatched = targets.SettingsTarget(
            requested="network", domain="network", title="Network",
            status=targets.STATUS_MODULE, module="kcm_powerdevilprofilesconfig",
            desktop_id=targets.SETTINGS_DESKTOP_ID,
            argv=("systemsettings", "kcm_networkmanagement"),
            reason=targets.REASON_MODULE_TARGETED,
            disclosure="System Settings opened on the Network page.",
            provenance=None,
        )
        launch = launcher.request_settings_launch(mismatched)
        self.assertEqual(launch.status, targets.STATUS_REFUSED)
        self.assertEqual(launch.reason, launcher.REASON_INVALID_ARGV)


class ReasonReachesTheCallerTests(unittest.TestCase):
    def test_targeted_reason_is_copied_verbatim(self):
        launch = launcher.settings_launch_for_domain("network", REPORTED)
        self.assertEqual(launch.reason, targets.REASON_MODULE_TARGETED)
        self.assertEqual(launch.to_dict()["reason"], "module-targeted")

    def test_not_installed_reason_is_copied_verbatim(self):
        launch = launcher.settings_launch_for_domain("network", ("kcm_other",))
        self.assertEqual(launch.reason, "module-not-installed")
        self.assertEqual(launch.to_dict()["row_reason"], "module-not-installed")

    def test_unavailable_reason_is_copied_verbatim(self):
        launch = launcher.settings_launch_for_domain("session", None)
        self.assertEqual(launch.reason, "module-list-unavailable")

    def test_unknown_domain_reason_is_copied_verbatim(self):
        launch = launcher.settings_launch_for_domain("printer", REPORTED)
        self.assertEqual(launch.to_dict()["reason"], "unknown-domain")
        self.assertEqual(launch.to_dict()["row_reason"], "unknown-domain")

    def test_every_outcome_carries_a_reason_and_a_disclosure(self):
        cases = [
            ("network", REPORTED),
            ("sound", REPORTED),
            ("power", ()),
            ("session", None),
            ("bluetooth", REPORTED),
            (None, REPORTED),
        ]
        for domain, supplied in cases:
            launch = launcher.settings_launch_for_domain(domain, supplied)
            self.assertTrue(launch.reason, domain)
            self.assertTrue(launch.disclosure, domain)
            self.assertIn(launch.status, (targets.STATUS_MODULE,
                                          targets.STATUS_CONTROL_CENTRE,
                                          targets.STATUS_REFUSED))

    def test_requestable_implies_claims_and_refused_implies_none(self):
        good = launcher.settings_launch_for_domain("network", REPORTED)
        self.assertEqual(good.claims, launcher.FIXED_CLAIMS)
        bad = launcher.settings_launch_for_domain("bluetooth", REPORTED)
        self.assertEqual(bad.claims, ())
        for claim in launcher.FIXED_CLAIMS:
            self.assertIsInstance(claim, str)
            self.assertTrue(claim)


class NoNewExecSurfaceTests(unittest.TestCase):
    ALLOWED_IMPORTS = {"__future__", "re", "dataclasses", "typing",
                       "canopy_features"}
    FORBIDDEN_ROOTS = {"subprocess", "os", "shutil", "ctypes", "pty", "socket",
                       "importlib", "multiprocessing", "threading"}
    FORBIDDEN_CALLS = {"exec", "eval", "compile", "__import__", "open",
                       "system", "popen", "spawn", "spawnl", "spawnv"}

    def setUp(self):
        self.tree = ast.parse(SOURCE_PATH.read_text(encoding="utf-8"))

    def test_imports_only_the_resolver_the_argv_builder_and_the_stdlib(self):
        imported = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "no relative imports expected")
                imported.add((node.module or "").split(".")[0])
        self.assertTrue(imported)
        self.assertLessEqual(imported, self.ALLOWED_IMPORTS)

    def test_starts_no_process_and_opens_no_file(self):
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name):
                self.assertNotIn(func.id, self.FORBIDDEN_CALLS)
            elif isinstance(func, ast.Attribute):
                root = func
                while isinstance(root, ast.Attribute):
                    root = root.value
                if isinstance(root, ast.Name):
                    self.assertNotIn(root.id, self.FORBIDDEN_ROOTS)

    def test_no_module_level_side_effect_beyond_definitions(self):
        allowed = (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign,
                   ast.FunctionDef, ast.ClassDef, ast.Expr)
        for node in self.tree.body:
            self.assertIsInstance(node, allowed, ast.dump(node)[:80])
            if isinstance(node, ast.Expr):
                self.assertIsInstance(node.value, ast.Constant)

    def test_reuses_the_tested_argv_builder(self):
        self.assertTrue(hasattr(launch_argv, "build_launch_argv"))
        source = SOURCE_PATH.read_text(encoding="utf-8")
        assert_rows(self, (
            ('source', self.assertRegex, lambda: source, lambda: r"from canopy_features\.apps\.launch_argv import [^\n]*build_launch_argv"),
            ('"build_launch_argv("', self.assertIn, lambda: "build_launch_argv(", lambda: source),
            ('"allowed_executables=ALLOWED_EXECUTABLES"', self.assertIn, lambda: "allowed_executables=ALLOWED_EXECUTABLES", lambda: source),
        ))

    def test_allowlist_is_the_resolvers_single_program(self):
        self.assertEqual(launcher.ALLOWED_EXECUTABLES,
                         frozenset({targets.SETTINGS_PROGRAM}))
        self.assertEqual(len(launcher.ALLOWED_EXECUTABLES), 1)

    def test_bridge_is_the_same_gio_bridge(self):
        self.assertEqual(launcher.GIO_BRIDGE, "gio")

    def test_candidate_list_is_the_compiled_settings_row(self):
        self.assertEqual(launcher.SETTINGS_CANDIDATES,
                         _read_cpp_settings_candidates())

    def test_no_desktop_file_was_fabricated_for_the_control_centre(self):
        self.assertNotIn("systemsettings.desktop", launcher.SETTINGS_CANDIDATES)
        self.assertNotIn(".desktop", launcher.SETTINGS_DOCK_LABEL)

    def test_dock_label_entry_is_still_declared_argv_incapable(self):
        capability = launcher.launcher_capability()
        dock_label = capability.entry("dock-label")
        assert_one_rows(self, (
            ('dock_label.accepts_argv', self.assertFalse, lambda: dock_label.accepts_argv),
            ('dock_label.arguments_delivered', self.assertFalse, lambda: dock_label.arguments_delivered),
            ('dock_label.can_carry_module', self.assertFalse, lambda: dock_label.can_carry_module),
        ))
        assert_rows(self, (
            ('dock_label.accepts', self.assertEqual, lambda: dock_label.accepts, lambda: "dock-label"),
            ('capability.entry("settings-argv").accepts_argv', self.assertEqual, lambda: capability.entry("settings-argv").accepts_argv, lambda: True),
            ('capability.settings_label', self.assertEqual, lambda: capability.settings_label, lambda: "Settings"),
            ('capability.bridge', self.assertEqual, lambda: capability.bridge, lambda: "gio"),
            ('capability.settings_candidates', self.assertEqual, lambda: capability.settings_candidates, lambda: launcher.SETTINGS_CANDIDATES),
        ))

    def test_capability_bridge_is_plain_data(self):
        capability = launcher.launcher_capability().to_dict()
        assert_rows(self, (
            ('capability["can_carry_module"]', self.assertIs, lambda: capability["can_carry_module"], lambda: True),
            ('capability["entries"]["dock-label"]["can_carry_module"]', self.assertIs, lambda: capability["entries"]["dock-label"]["can_carry_module"], lambda: False),
            ('capability["entries"]["settings-argv"]\n                      ["can_carry_module"]', self.assertIs, lambda: capability["entries"]["settings-argv"]
                      ["can_carry_module"], lambda: True),
        ))
        self.assertTrue(launcher.LAUNCHER_ARGV_CAPABLE)
        self.assertTrue(launcher.LAUNCHER_ARGUMENTS_DELIVERED)
        self.assertEqual(launcher.LAUNCHER_ACCEPTS, "argv+dock-label")

    def test_launch_record_holds_no_privileged_action(self):
        launch = launcher.settings_launch_for_domain("power", REPORTED)
        banned = ("suspend", "lock", "shutdown", "reboot", "poweroff")
        for token in launch.argv:
            for word in banned:
                self.assertNotIn(word, token)

    def test_public_surface_is_declared(self):
        for name in launcher.__all__:
            self.assertTrue(hasattr(launcher, name), name)
        self.assertIsInstance(launcher, types.ModuleType)


if __name__ == "__main__":
    unittest.main()
