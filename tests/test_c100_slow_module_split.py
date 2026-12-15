"""Fidelity gate for the split of the two slowest test modules.

`tests.test_c100_acceptance_script_contract` and `tests.test_five_dock_centering`
were split by test class into three modules each, sharing one helper module per
family. This gate freezes, per module, which test ids that module must expose,
which tests carry a `skipTest` guard, and which class each module owns, then
re-derives all three from the split modules. A renamed, added, dropped,
relocated or newly skippable test fails here.

This file carries no digests of test bodies, deliberately
---------------------------------------------------------
An earlier revision of this gate froze a SHA-256 of all 107 test functions as a
literal table, to prove the move did not edit a body. That was wrong on its own
terms. A pin exists for an approved asset that must not change silently; a test
body is meant to change, so a table freezing 107 of them fires on the first
legitimate edit and keeps firing until someone widens the exception list until
the pin audit means nothing. It also bought nothing the census does not: a test
dropped from the split is missing from its module's id tuple, which names it,
while an edited body that keeps its name only changed a hash nobody could
interpret - and the safe edit (rewriting an assertion while moving it) is
caught by review of the diff that moved it, which a digest could never show.
This module is the proof of one refactor, not a pin ledger: it freezes where
each test lives and that none gained a skip path, not what the tests say.
"""
import importlib
import inspect
import unittest

# Frozen pre-split inventory, taken from this branch's trunk (110 ids: 84 in
# the acceptance family, 26 in five-dock), grown by the three ids that check the
# capture manifest's recorded harness digest. The census is per module because
# the split's one risk is a test landing in the wrong module or vanishing between
# them; a total alone would let 43/15/22 pass as 44/15/22.
MODULE_IDS = {
    "tests.test_c100_acceptance_script_contract": (
        "ExitStatusMappingTests.test_3840_is_sigterm_shifted_not_another_spelling_of_two",
        "ExitStatusMappingTests.test_a_script_level_exit_keeps_its_number_on_both_platforms",
        "ExitStatusMappingTests.test_a_signal_death_is_encoded_per_platform",
        "ExitStatusMappingTests.test_an_impossible_exit_status_is_a_programming_error",
        "ExitStatusMappingTests.test_decode_names_what_each_status_means",
        "ExitStatusMappingTests.test_the_host_maps_to_one_named_platform",
        "ExitStatusObservationTests.test_a_genuine_configuration_failure_refuses_with_two",
        "ExitStatusObservationTests.test_a_genuine_success_is_exit_zero",
        "ExitStatusObservationTests.test_a_hard_killed_script_is_a_signal_not_an_exit",
        "ExitStatusObservationTests.test_a_signal_terminated_script_is_a_signal_not_a_refusal",
        "FailClosedTests.test_help_exits_zero_without_any_settings",
        "FailClosedTests.test_missing_out_dir",
        "FailClosedTests.test_missing_ssh_host",
        "FailClosedTests.test_missing_ssh_key",
        "FailClosedTests.test_missing_ssh_port",
        "FailClosedTests.test_missing_vboxmanage",
        "FailClosedTests.test_missing_vm_name",
        "FailClosedTests.test_missing_workdir",
        "MenuGeometryTests.test_a_missing_button_fails_the_state_by_name",
        "MenuGeometryTests.test_geometry_derivation_validates_the_measured_rectangle",
        "MenuGeometryTests.test_host_guest_wrapper_rejects_empty_output",
        "MenuGeometryTests.test_manifest_records_the_measured_click_evidence",
        "MenuGeometryTests.test_measurement_is_required_before_any_click_at",
        "MenuGeometryTests.test_menu_states_measure_before_clicking",
        "MenuGeometryTests.test_no_hardcoded_menu_offsets_remain",
        "MenuGeometryTests.test_trigger_text_does_not_claim_a_pixel_offset",
        "ScriptContractTests.test_acceptance_set_is_named_and_every_state_has_a_trigger",
        "ScriptContractTests.test_bash_syntax_is_valid",
        "ScriptContractTests.test_cleanup_kills_app_and_releases_guest_and_build_lock",
        "ScriptContractTests.test_each_required_setting_has_flag_and_environment_variable",
        "ScriptContractTests.test_every_state_has_a_trigger_implementation",
        "ScriptContractTests.test_howto_documents_the_three_failure_modes_with_one_line_fixes",
        "ScriptContractTests.test_howto_stays_under_eighty_lines",
        "ScriptContractTests.test_manifest_records_harness_identity",
        "ScriptContractTests.test_manifest_records_per_state_image_digest_fields",
        "ScriptContractTests.test_manifest_records_sha_trigger_and_window_list",
        "ScriptContractTests.test_opt_in_flag_is_wired_through",
        "ScriptContractTests.test_png_dimension_reader_checks_signature_and_ihdr",
        "ScriptContractTests.test_screenshot_metadata_is_read_after_fsync",
        "ScriptContractTests.test_script_has_no_executable_pkill_f_with_a_path",
        "ScriptContractTests.test_verify_mode_is_documented_and_parsed",
        "ScriptContractTests.test_verify_names_every_failure_reason",
        "ScriptContractTests.test_verify_runs_before_capture_settings_are_required",
        "ScriptContractTests.test_window_is_selected_by_geometry_and_pid_not_first_match",
    ),
    "tests.test_c100_acceptance_script_contract_capture": (
        "StubCaptureTests.test_stub_capture_is_complete_and_has_eight_states",
        "StubCaptureTests.test_stub_capture_names_the_script_and_harness_version",
        "StubCaptureTests.test_stub_capture_records_measured_menu_click",
        "StubCaptureTests.test_stub_capture_records_valid_image_metadata",
        "StubCaptureTests.test_verify_accepts_an_explicit_manifest_path",
        "StubCaptureTests.test_verify_passes_on_the_script_own_capture",
        "StubCaptureTests.test_verify_rejects_a_capture_script_digest_from_another_harness",
        "StubCaptureTests.test_verify_rejects_a_dimension_mismatch",
        "StubCaptureTests.test_verify_rejects_a_forged_capture_script_digest",
        "StubCaptureTests.test_verify_rejects_a_manifest_with_no_capture_script_digest",
        "StubCaptureTests.test_verify_rejects_a_missing_metadata_field",
        "StubCaptureTests.test_verify_rejects_a_missing_screenshot",
        "StubCaptureTests.test_verify_rejects_a_state_count_mismatch",
        "StubCaptureTests.test_verify_rejects_a_wrong_hash",
        "StubCaptureTests.test_verify_rejects_a_wrong_size",
        "StubCaptureTests.test_verify_rejects_a_zero_byte_screenshot",
        "StubCaptureTests.test_verify_rejects_an_unsafe_screenshot_path",
        "StubCaptureTests.test_verify_reports_missing_manifest_without_vm",
    ),
    "tests.test_c100_acceptance_script_contract_guest": (
        "GuestDispatchTests.test_dispatch_forwards_arguments_to_the_named_command",
        "GuestDispatchTests.test_dispatch_table_covers_every_cmd_function",
        "GuestDispatchTests.test_empty_verb_prints_usage_and_fails",
        "GuestDispatchTests.test_helper_defines_and_calls_a_dispatcher",
        "GuestDispatchTests.test_known_verb_still_succeeds_and_prints",
        "GuestDispatchTests.test_measurement_reads_the_window_accessibility_tree",
        "GuestDispatchTests.test_selftest_verbs_are_gated_out_of_production",
        "GuestDispatchTests.test_unknown_verb_error_names_the_verb",
        "GuestDispatchTests.test_unknown_verb_exits_non_zero",
        "GuestDispatchTests.test_unknown_verb_lists_the_known_verbs",
        "GuestDispatchTests.test_verb_that_exits_zero_without_output_is_a_failure",
        "MeasurementAndSelfCheckTests.test_self_check_derives_button_centres_from_the_stub_window",
        "MeasurementAndSelfCheckTests.test_self_check_exits_zero",
        "MeasurementAndSelfCheckTests.test_self_check_fails_a_missing_button_by_name",
        "MeasurementAndSelfCheckTests.test_self_check_fails_the_state_with_exit_two_when_unmeasured",
        "MeasurementAndSelfCheckTests.test_self_check_is_documented_in_usage",
        "MeasurementAndSelfCheckTests.test_self_check_needs_no_external_tool",
        "MeasurementAndSelfCheckTests.test_self_check_proves_empty_output_fails",
        "MeasurementAndSelfCheckTests.test_self_check_proves_the_dispatch_table_is_complete",
        "MeasurementAndSelfCheckTests.test_self_check_proves_unknown_verb_fails",
        "MeasurementAndSelfCheckTests.test_self_check_rejects_a_rectangle_outside_the_menu_bar",
        "MeasurementAndSelfCheckTests.test_self_check_reports_all_nine_checks",
    ),
    "tests.test_five_dock_centering": (
        "CiPackStagingContractTests.test_acceptance_doc_records_bounded_jitter_not_zero_pixels",
        "CiPackStagingContractTests.test_acceptance_doc_records_normalized_pack_identity_not_raw_hash",
        "CiPackStagingContractTests.test_ci_exports_validates_and_stages_the_v3_pack",
        "CiPackStagingContractTests.test_ci_requires_verified_runtime_and_rejects_fallback",
        "CiPackStagingContractTests.test_ci_verifies_default_activation_identity_not_a_widened_rectangle",
        "FiveIconSourceContractTests.test_default_runtime_and_exact_rollbacks_are_preserved",
        "FiveIconSourceContractTests.test_only_five_optical_offsets_and_three_frozen",
        "FiveIconSourceContractTests.test_runtime_distinguishes_verified_pack_from_fallback",
    ),
    "tests.test_five_dock_centering_pixels": (
        "FiveIconPixelLockTests.test_calendar_photos_music_change_rejected",
        "FiveIconPixelLockTests.test_ci_sized_one_level_frozen_noise_is_not_artwork_change",
        "FiveIconPixelLockTests.test_five_changes_and_clock_allowed",
        "FiveIconPixelLockTests.test_frozen_identity_mode_accepts_identical_v3_captures",
        "FiveIconPixelLockTests.test_frozen_identity_still_rejects_artwork_and_non_icon_changes",
        "FiveIconPixelLockTests.test_frozen_slot_larger_delta_alpha_and_excess_noise_still_fail",
        "FiveIconPixelLockTests.test_missing_target_or_unexpected_pixel_fails",
        "FiveIconPixelLockTests.test_noise_exception_does_not_excuse_missing_target_or_other_changes",
        "FiveIconPixelLockTests.test_one_level_frozen_noise_within_bound_is_recorded_not_rejected",
    ),
    "tests.test_five_dock_centering_pack": (
        "V3PackNormalizedIdentityTests.test_full_identity_gate_accepts_bounded_noise_and_rejects_wrong_pin",
        "V3PackNormalizedIdentityTests.test_identical_exports_pass_bounded_comparison",
        "V3PackNormalizedIdentityTests.test_larger_delta_alpha_and_excess_channels_fail_closed",
        "V3PackNormalizedIdentityTests.test_missing_and_extra_pngs_fail_closed",
        "V3PackNormalizedIdentityTests.test_one_level_noise_up_to_cap_is_recorded_not_rejected",
        "V3PackNormalizedIdentityTests.test_rounding_merges_observed_aa_pairs_but_not_larger_steps",
        "VerifiedProductionPackActivationTests.test_cli_writes_activation_report_and_fails_closed",
        "VerifiedProductionPackActivationTests.test_fallback_fail_missing_and_duplicate_markers_fail_closed",
        "VerifiedProductionPackActivationTests.test_verified_log_is_accepted",
    ),
}

# Pinned per-module counts, also checked against the loader's own discovery so
# a module that stops being discoverable cannot pass on its class list alone.
MODULE_COUNTS = {
    "tests.test_c100_acceptance_script_contract": 44,
    "tests.test_c100_acceptance_script_contract_capture": 18,
    "tests.test_c100_acceptance_script_contract_guest": 22,
    "tests.test_five_dock_centering": 8,
    "tests.test_five_dock_centering_pixels": 9,
    "tests.test_five_dock_centering_pack": 9,
}

BEFORE_TEST_IDS = tuple(sorted(
    test_id for ids in MODULE_IDS.values() for test_id in ids))
TOTAL_TESTS = 110

# Test methods that could call skipTest before the split. Each is guarded by
# "bash is not available", except the hard-kill probe, which Windows cannot
# separate from exit 1. This freeze proves no new skip path was added by the
# split, and that none was removed either.
BEFORE_SKIP_GUARDED = frozenset((
    "ExitStatusObservationTests.test_a_hard_killed_script_is_a_signal_not_an_exit",
    "FailClosedTests.test_help_exits_zero_without_any_settings",
    "FailClosedTests.test_missing_out_dir",
    "FailClosedTests.test_missing_ssh_host",
    "FailClosedTests.test_missing_ssh_key",
    "FailClosedTests.test_missing_ssh_port",
    "FailClosedTests.test_missing_vboxmanage",
    "FailClosedTests.test_missing_vm_name",
    "FailClosedTests.test_missing_workdir",
    "ScriptContractTests.test_bash_syntax_is_valid",
))


def _module_ids(module_name):
    """Every test id the module exposes, as ``Class.method``."""
    module = importlib.import_module(module_name)
    found = set()
    for name, obj in vars(module).items():
        if not (isinstance(obj, type) and issubclass(obj, unittest.TestCase)):
            continue
        for attr in dir(obj):
            if not attr.startswith("test"):
                continue
            method = getattr(obj, attr)
            if callable(method):
                found.add(name + "." + attr)
    return found


def _inventory():
    return {module_name: _module_ids(module_name) for module_name in MODULE_IDS}


def _source(method):
    try:
        return inspect.getsource(method)
    except (OSError, TypeError):
        return ""


class SlowModuleSplitFidelityTests(unittest.TestCase):
    def setUp(self):
        self.inventory = _inventory()

    def test_each_module_owns_exactly_its_frozen_ids(self):
        for module_name, frozen in MODULE_IDS.items():
            with self.subTest(module=module_name):
                present = self.inventory[module_name]
                self.assertEqual(sorted(present), sorted(frozen),
                                 module_name + " no longer exposes its frozen ids")
                self.assertEqual(len(present), MODULE_COUNTS[module_name],
                                 module_name + " changed size")
                discovered = unittest.TestLoader().loadTestsFromName(module_name)
                self.assertEqual(discovered.countTestCases(),
                                 MODULE_COUNTS[module_name],
                                 module_name + " discovery count moved")

    def test_every_frozen_test_id_still_exists_and_nothing_was_added(self):
        present = sorted(
            test_id for ids in self.inventory.values() for test_id in ids)
        self.assertEqual(present, sorted(BEFORE_TEST_IDS))

    def test_test_count_is_unchanged(self):
        self.assertEqual(len(BEFORE_TEST_IDS), TOTAL_TESTS)
        self.assertEqual(sum(MODULE_COUNTS.values()), TOTAL_TESTS)
        self.assertEqual(
            sum(len(ids) for ids in self.inventory.values()), TOTAL_TESTS)

    def test_no_test_gained_a_skip_path(self):
        guarded = set()
        for module_name in MODULE_IDS:
            module = importlib.import_module(module_name)
            for name, obj in vars(module).items():
                if not (isinstance(obj, type)
                        and issubclass(obj, unittest.TestCase)):
                    continue
                for attr in dir(obj):
                    if not attr.startswith("test"):
                        continue
                    method = getattr(obj, attr)
                    if callable(method) and "skipTest" in _source(method):
                        guarded.add(name + "." + attr)
        self.assertEqual(guarded, set(BEFORE_SKIP_GUARDED))

    def test_the_split_modules_are_discoverable_and_own_distinct_classes(self):
        owners = {}
        for module_name in MODULE_IDS:
            module = importlib.import_module(module_name)
            classes = [
                name for name, obj in vars(module).items()
                if isinstance(obj, type) and issubclass(obj, unittest.TestCase)
                and obj is not unittest.TestCase
            ]
            self.assertTrue(classes, module_name + " exposes no test class")
            for name in classes:
                self.assertNotIn(name, owners, name + " lives in two modules")
                owners[name] = module_name
        self.assertEqual(len(owners), 13)


if __name__ == "__main__":
    unittest.main()
