"""Contract tests for the settings-page target table.

Covers the four shipped domains, the provenance of every module name, the
fallback when a desktop does not ship that module, the refusal of unknown
rows, and the bounds: a fixed table, no scan, no shell, no user config.
"""

import ast
import collections.abc
import types
import unittest
from pathlib import Path

from canopy_features.system import settings_targets as targets


REPORTED = tuple(entry.module for entry in targets.DOMAIN_TARGETS.values())
SOURCE_PATH = Path(targets.__file__)


class EveryDomainTargetsItsPageTests(unittest.TestCase):
    def test_network_targets_network_module(self):
        decision = targets.resolve_settings_target("network", REPORTED)
        self.assertEqual(decision.status, targets.STATUS_MODULE)
        self.assertEqual(decision.module, "kcm_networkmanagement")
        self.assertEqual(decision.argv, ("systemsettings", "kcm_networkmanagement"))

    def test_audio_targets_sound_module(self):
        decision = targets.resolve_settings_target("audio", REPORTED)
        self.assertEqual(decision.status, targets.STATUS_MODULE)
        self.assertEqual(decision.module, "kcm_pulseaudio")
        self.assertEqual(decision.argv, ("systemsettings", "kcm_pulseaudio"))

    def test_power_targets_energy_module(self):
        decision = targets.resolve_settings_target("power", REPORTED)
        self.assertEqual(decision.status, targets.STATUS_MODULE)
        self.assertEqual(decision.module, "kcm_powerdevilprofilesconfig")
        self.assertEqual(
            decision.argv, ("systemsettings", "kcm_powerdevilprofilesconfig")
        )

    def test_session_targets_desktop_session_module(self):
        decision = targets.resolve_settings_target("session", REPORTED)
        self.assertEqual(decision.status, targets.STATUS_MODULE)
        self.assertEqual(decision.module, "kcm_smserver")
        self.assertEqual(decision.argv, ("systemsettings", "kcm_smserver"))

    def test_sound_synonym_reaches_the_same_page_as_audio(self):
        by_alias = targets.resolve_settings_target("sound", REPORTED)
        by_token = targets.resolve_settings_target("audio", REPORTED)
        self.assertEqual(by_alias.argv, by_token.argv)
        self.assertEqual(by_alias.domain, "audio")
        self.assertEqual(targets.resolve_settings_target("sound", REPORTED).status,
                         targets.STATUS_MODULE)

    def test_target_appends_exactly_one_module_argument(self):
        for domain in targets.DOMAINS:
            decision = targets.resolve_settings_target(domain, REPORTED)
            self.assertEqual(len(decision.argv), 2)
            self.assertEqual(decision.argv[0], targets.SETTINGS_PROGRAM)
            self.assertEqual(decision.argv[1], decision.module)
            self.assertTrue(decision.targets_page)

    def test_target_names_the_systemsettings_desktop_entry(self):
        for domain in targets.DOMAINS:
            decision = targets.resolve_settings_target(domain, REPORTED)
            self.assertEqual(decision.desktop_id, targets.SETTINGS_DESKTOP_ID)

    def test_titles_match_the_shell_rows(self):
        titles = {
            domain: targets.resolve_settings_target(domain, REPORTED).title
            for domain in targets.DOMAINS
        }
        self.assertEqual(
            titles,
            {"network": "Network", "audio": "Sound", "power": "Power",
             "session": "Session"},
        )

    def test_resolution_is_repeatable_and_leaves_input_alone(self):
        reported = list(REPORTED)
        first = targets.resolve_settings_target("network", reported)
        second = targets.resolve_settings_target("network", reported)
        self.assertEqual(first, second)
        self.assertEqual(reported, list(REPORTED))


class ProvenanceTests(unittest.TestCase):
    def test_every_entry_quotes_the_desktop_module_list(self):
        for domain, entry in targets.DOMAIN_TARGETS.items():
            self.assertEqual(entry.source, targets.MODULE_LIST_SOURCE)
            self.assertTrue(entry.provenance.startswith(targets.MODULE_LIST_SOURCE))
            self.assertIn(entry.module, entry.provenance)
            self.assertIn(entry.listed_as, entry.provenance)
            self.assertIn(entry.package, entry.provenance)
            decision = targets.resolve_settings_target(domain, REPORTED)
            self.assertEqual(decision.provenance, entry.provenance)

    def test_module_ids_are_distinct_and_well_formed(self):
        ids = [entry.module for entry in targets.DOMAIN_TARGETS.values()]
        self.assertEqual(len(ids), len(set(ids)))
        for module in ids:
            self.assertRegex(module, targets.MODULE_ID_PATTERN)

    def test_table_is_a_pinned_snapshot(self):
        self.assertEqual(
            {domain: entry.module for domain, entry in targets.DOMAIN_TARGETS.items()},
            {
                "network": "kcm_networkmanagement",
                "audio": "kcm_pulseaudio",
                "power": "kcm_powerdevilprofilesconfig",
                "session": "kcm_smserver",
            },
        )

    def test_descriptions_are_recorded_but_never_used_as_keys(self):
        # A desktop reports ids; the translated description is not an id.
        described = tuple(
            entry.listed_as for entry in targets.DOMAIN_TARGETS.values()
        ) + ("kcm_unrelated",)
        for domain in targets.DOMAINS:
            decision = targets.resolve_settings_target(domain, described)
            self.assertEqual(decision.status, targets.STATUS_CONTROL_CENTRE)
            self.assertEqual(decision.reason, targets.REASON_MODULE_NOT_INSTALLED)


class MissingModuleTests(unittest.TestCase):
    def setUp(self):
        self.without_pulseaudio = tuple(m for m in REPORTED if m != "kcm_pulseaudio")

    def test_absent_module_falls_back_to_the_control_centre(self):
        decision = targets.resolve_settings_target("audio", self.without_pulseaudio)
        self.assertEqual(decision.status, targets.STATUS_CONTROL_CENTRE)
        self.assertEqual(decision.argv, ("systemsettings",))
        self.assertEqual(decision.desktop_id, targets.SETTINGS_DESKTOP_ID)
        self.assertFalse(decision.targets_page)

    def test_absent_module_records_the_reason(self):
        decision = targets.resolve_settings_target("audio", self.without_pulseaudio)
        self.assertEqual(decision.reason, targets.REASON_MODULE_NOT_INSTALLED)

    def test_absent_module_invents_no_module_id(self):
        decision = targets.resolve_settings_target("audio", self.without_pulseaudio)
        self.assertIsNone(decision.module)
        self.assertNotIn("kcm_", " ".join(decision.argv))
        self.assertNotIn("kcm_", decision.disclosure)

    def test_absent_module_disclosure_tells_the_user_where_they_landed(self):
        decision = targets.resolve_settings_target("audio", self.without_pulseaudio)
        self.assertIn("Sound", decision.disclosure)
        self.assertIn("home page", decision.disclosure)

    def test_no_module_list_at_all_falls_back_with_its_own_reason(self):
        for supplied in (None,):
            decision = targets.resolve_settings_target("network", supplied)
            self.assertEqual(decision.status, targets.STATUS_CONTROL_CENTRE)
            self.assertEqual(
                decision.reason, targets.REASON_MODULE_LIST_UNAVAILABLE
            )
            self.assertIsNone(decision.module)

    def test_empty_module_list_falls_back(self):
        decision = targets.resolve_settings_target("power", ())
        self.assertEqual(decision.status, targets.STATUS_CONTROL_CENTRE)
        self.assertEqual(decision.reason, targets.REASON_MODULE_LIST_UNAVAILABLE)

    def test_a_bare_string_is_not_a_module_list(self):
        # Iterating a str would yield characters; treat it as no list at all.
        decision = targets.resolve_settings_target("network", "kcm_networkmanagement")
        self.assertEqual(decision.status, targets.STATUS_CONTROL_CENTRE)
        self.assertEqual(decision.reason, targets.REASON_MODULE_LIST_UNAVAILABLE)
        self.assertIsNone(decision.module)

    def test_non_iterable_module_list_falls_back(self):
        for supplied in (42, True, object()):
            decision = targets.resolve_settings_target("session", supplied)
            self.assertEqual(decision.status, targets.STATUS_CONTROL_CENTRE)
            self.assertEqual(
                decision.reason, targets.REASON_MODULE_LIST_UNAVAILABLE
            )

    def test_malformed_reported_ids_are_not_accepted_as_modules(self):
        junk = ("kcm_pulseaudio --extra", "KCM_PULSEAUDIO", "kcm_", 7, None,
                "kcm_pulseaudio;rm")
        decision = targets.resolve_settings_target("audio", junk)
        self.assertEqual(decision.status, targets.STATUS_CONTROL_CENTRE)
        # No usable id at all is "no list", never "the module is missing".
        self.assertEqual(decision.reason, targets.REASON_MODULE_LIST_UNAVAILABLE)
        self.assertIsNone(decision.module)
        self.assertEqual(decision.argv, ("systemsettings",))

    def test_extra_reported_ids_do_not_disturb_a_known_page(self):
        noisy = list(REPORTED) + ["kcm_unrelated", "kcm_unrelated"]
        decision = targets.resolve_settings_target("session", noisy)
        self.assertEqual(decision.status, targets.STATUS_MODULE)
        self.assertEqual(decision.module, "kcm_smserver")


class UnknownDomainTests(unittest.TestCase):
    def test_unknown_domain_is_refused(self):
        decision = targets.resolve_settings_target("bluetooth", REPORTED)
        self.assertEqual(decision.status, targets.STATUS_REFUSED)
        self.assertEqual(decision.reason, targets.REASON_UNKNOWN_DOMAIN)

    def test_unknown_domain_launches_nothing(self):
        decision = targets.resolve_settings_target("bluetooth", REPORTED)
        self.assertEqual(decision.argv, ())
        self.assertIsNone(decision.desktop_id)
        self.assertIsNone(decision.module)
        self.assertIsNone(decision.provenance)
        self.assertFalse(decision.targets_page)

    def test_unknown_domain_disclosure_does_not_name_a_page(self):
        decision = targets.resolve_settings_target("bluetooth", REPORTED)
        self.assertNotIn("kcm_", decision.disclosure)
        self.assertTrue(decision.disclosure)

    def test_non_string_domains_are_refused(self):
        for supplied in (None, 3, b"network", ("network",), ["network"], object()):
            decision = targets.resolve_settings_target(supplied, REPORTED)
            self.assertEqual(decision.status, targets.STATUS_REFUSED)
            self.assertEqual(decision.reason, targets.REASON_UNKNOWN_DOMAIN)
            self.assertEqual(decision.argv, ())

    def test_near_miss_tokens_are_not_matched(self):
        for supplied in ("Network", "network ", " network", "audio\t", "",
                         "net*", "sound "):
            decision = targets.resolve_settings_target(supplied, REPORTED)
            self.assertEqual(decision.status, targets.STATUS_REFUSED)
            self.assertEqual(decision.reason, targets.REASON_UNKNOWN_DOMAIN)

    def test_refusal_keeps_the_requested_token_for_the_record(self):
        self.assertEqual(
            targets.resolve_settings_target("bluetooth", REPORTED).requested,
            "bluetooth",
        )
        self.assertIsNone(targets.resolve_settings_target(3, REPORTED).requested)


class TableOnlyTests(unittest.TestCase):
    def test_table_holds_exactly_the_four_shell_rows(self):
        self.assertEqual(targets.DOMAINS, ("network", "audio", "power", "session"))
        self.assertEqual(tuple(targets.DOMAIN_TARGETS), targets.DOMAINS)

    def test_table_is_immutable(self):
        self.assertIsInstance(targets.DOMAIN_TARGETS, collections.abc.Mapping)
        with self.assertRaises(TypeError):
            targets.DOMAIN_TARGETS["bluetooth"] = targets.DOMAIN_TARGETS["audio"]

    def test_a_fifth_domain_is_one_table_entry(self):
        extended = dict(targets.DOMAIN_TARGETS)
        extended["bluetooth"] = targets.SettingsModule(
            domain="bluetooth",
            title="Bluetooth",
            module="kcm_bluetooth",
            listed_as="Manage Bluetooth devices",
            package="bluez-qt",
        )
        decision = targets.resolve_settings_target(
            "bluetooth", REPORTED + ("kcm_bluetooth",), registry=extended
        )
        self.assertEqual(decision.status, targets.STATUS_MODULE)
        self.assertEqual(decision.argv, ("systemsettings", "kcm_bluetooth"))
        # The shipped table is untouched by the experiment.
        self.assertNotIn("bluetooth", targets.DOMAIN_TARGETS)

    def test_invalid_table_entry_falls_back_instead_of_guessing(self):
        broken = dict(targets.DOMAIN_TARGETS)
        broken["power"] = targets.SettingsModule(
            domain="power", title="Power", module="kcm_power; rm -rf /",
            listed_as="x", package="powerdevil",
        )
        decision = targets.resolve_settings_target("power", REPORTED, registry=broken)
        self.assertEqual(decision.status, targets.STATUS_CONTROL_CENTRE)
        self.assertEqual(decision.reason, targets.REASON_INVALID_MODULE_ID)
        self.assertIsNone(decision.module)
        self.assertEqual(decision.argv, ("systemsettings",))

    def test_non_module_entry_falls_back_instead_of_guessing(self):
        broken = {"power": "kcm_powerdevil"}
        decision = targets.resolve_settings_target("power", REPORTED, registry=broken)
        self.assertEqual(decision.status, targets.STATUS_CONTROL_CENTRE)
        self.assertEqual(decision.reason, targets.REASON_INVALID_ENTRY)

    def test_alias_table_is_data(self):
        self.assertIsInstance(targets.ALIASED_DOMAINS, collections.abc.Mapping)
        self.assertEqual(dict(targets.ALIASED_DOMAINS), {"sound": "audio"})

    def test_resolver_has_no_per_domain_branch(self):
        tree = ast.parse(SOURCE_PATH.read_text(encoding="utf-8"))
        literals = set(targets.DOMAINS) | set(targets.ALIASED_DOMAINS)
        for node in ast.walk(tree):
            if isinstance(node, ast.If):
                for branch in (node.test,) + tuple(node.orelse):
                    for inner in ast.walk(branch):
                        if isinstance(inner, ast.Constant) and inner.value in literals:
                            self.fail(
                                "%r is branched on in code; it belongs in the table"
                                % (inner.value,)
                            )


class BoundsTests(unittest.TestCase):
    ALLOWED_IMPORTS = {"__future__", "collections", "dataclasses", "re", "types",
                       "typing"}
    FORBIDDEN_CALLS = {"open", "eval", "exec", "__import__", "compile"}
    FORBIDDEN_ROOTS = {"os", "subprocess", "shutil", "glob", "socket", "pathlib",
                       "sys", "platform", "ctypes"}

    def setUp(self):
        self.tree = ast.parse(SOURCE_PATH.read_text(encoding="utf-8"))

    def _code_strings(self):
        docstrings = set()
        for node in ast.walk(self.tree):
            body = getattr(node, "body", None)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                 ast.AsyncFunctionDef)) and body:
                first = body[0]
                if (isinstance(first, ast.Expr)
                        and isinstance(first.value, ast.Constant)
                        and isinstance(first.value.value, str)):
                    docstrings.add(id(first.value))
        for node in ast.walk(self.tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in docstrings):
                yield node.value

    def test_module_imports_only_pure_stdlib(self):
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

    def test_module_starts_no_process_and_opens_no_file(self):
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

    def test_module_reads_no_user_configuration_and_no_kcm_directory(self):
        banned = ("kdeglobals", ".config/", "XDG_CONFIG", "kservices", "kcms/",
                  "/usr/lib", "systemsettings.desktop\" ")
        for text in self._code_strings():
            for token in banned:
                self.assertNotIn(token, text, "forbidden runtime string %r" % token)

    def test_module_has_no_module_level_side_effects(self):
        allowed = (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign,
                   ast.FunctionDef, ast.ClassDef, ast.Expr)
        for node in self.tree.body:
            self.assertIsInstance(node, allowed, ast.dump(node)[:80])
            if isinstance(node, ast.Expr):
                self.assertIsInstance(node.value, ast.Constant)

    def test_every_decision_carries_a_reason_and_a_disclosure(self):
        scenarios = [
            ("network", REPORTED),
            ("sound", REPORTED),
            ("power", ()),
            ("session", None),
            ("bluetooth", REPORTED),
            (None, REPORTED),
        ]
        for domain, supplied in scenarios:
            decision = targets.resolve_settings_target(domain, supplied)
            self.assertIn(decision.status, (targets.STATUS_MODULE,
                                            targets.STATUS_CONTROL_CENTRE,
                                            targets.STATUS_REFUSED))
            self.assertTrue(decision.reason)
            self.assertTrue(decision.disclosure)
            # A refusal or a fallback is never reported as a page hit.
            self.assertEqual(decision.targets_page,
                             decision.status == targets.STATUS_MODULE)

    def test_public_surface_is_declared(self):
        for name in targets.__all__:
            self.assertTrue(hasattr(targets, name), name)
        self.assertIsInstance(targets, types.ModuleType)


if __name__ == "__main__":
    unittest.main()
