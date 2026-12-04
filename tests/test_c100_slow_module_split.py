"""Fidelity gate for the split of the two slowest modules.

`tests.test_c100_acceptance_script_contract` and `tests.test_five_dock_centering`
were split by test class into three modules each, sharing one helper module per
family. This gate freezes the pre-split inventory of those two modules - every
test id, the SHA-256 of every test function's source, and which tests carry a
`skipTest` guard - and re-derives it from the split modules. A moved, renamed,
edited, added, dropped or newly skippable test fails here.

Test ids are recorded without their module prefix because the split necessarily
changes which module owns a class; the class and method names are frozen.
"""
import hashlib
import importlib
import inspect
import textwrap
import unittest

# Frozen pre-split inventory, taken from the modules at the split's base commit.
BEFORE_TEST_IDS = (
    "CiPackStagingContractTests.test_acceptance_doc_records_bounded_jitter_not_zero_pixels",
    "CiPackStagingContractTests.test_acceptance_doc_records_normalized_pack_identity_not_raw_hash",
    "CiPackStagingContractTests.test_ci_exports_validates_and_stages_the_v3_pack",
    "CiPackStagingContractTests.test_ci_requires_verified_runtime_and_rejects_fallback",
    "CiPackStagingContractTests.test_ci_verifies_default_activation_identity_not_a_widened_rectangle",
    "FailClosedTests.test_help_exits_zero_without_any_settings",
    "FailClosedTests.test_missing_out_dir",
    "FailClosedTests.test_missing_ssh_host",
    "FailClosedTests.test_missing_ssh_key",
    "FailClosedTests.test_missing_ssh_port",
    "FailClosedTests.test_missing_vboxmanage",
    "FailClosedTests.test_missing_vm_name",
    "FailClosedTests.test_missing_workdir",
    "FiveIconPixelLockTests.test_calendar_photos_music_change_rejected",
    "FiveIconPixelLockTests.test_ci_sized_one_level_frozen_noise_is_not_artwork_change",
    "FiveIconPixelLockTests.test_five_changes_and_clock_allowed",
    "FiveIconPixelLockTests.test_frozen_identity_mode_accepts_identical_v3_captures",
    "FiveIconPixelLockTests.test_frozen_identity_still_rejects_artwork_and_non_icon_changes",
    "FiveIconPixelLockTests.test_frozen_slot_larger_delta_alpha_and_excess_noise_still_fail",
    "FiveIconPixelLockTests.test_missing_target_or_unexpected_pixel_fails",
    "FiveIconPixelLockTests.test_noise_exception_does_not_excuse_missing_target_or_other_changes",
    "FiveIconPixelLockTests.test_one_level_frozen_noise_within_bound_is_recorded_not_rejected",
    "FiveIconSourceContractTests.test_default_runtime_and_exact_rollbacks_are_preserved",
    "FiveIconSourceContractTests.test_only_five_optical_offsets_and_three_frozen",
    "FiveIconSourceContractTests.test_runtime_distinguishes_verified_pack_from_fallback",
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
    "StubCaptureTests.test_stub_capture_is_complete_and_has_eight_states",
    "StubCaptureTests.test_stub_capture_names_the_script_and_harness_version",
    "StubCaptureTests.test_stub_capture_records_measured_menu_click",
    "StubCaptureTests.test_stub_capture_records_valid_image_metadata",
    "StubCaptureTests.test_verify_accepts_an_explicit_manifest_path",
    "StubCaptureTests.test_verify_passes_on_the_script_own_capture",
    "StubCaptureTests.test_verify_rejects_a_dimension_mismatch",
    "StubCaptureTests.test_verify_rejects_a_missing_metadata_field",
    "StubCaptureTests.test_verify_rejects_a_missing_screenshot",
    "StubCaptureTests.test_verify_rejects_a_state_count_mismatch",
    "StubCaptureTests.test_verify_rejects_a_wrong_hash",
    "StubCaptureTests.test_verify_rejects_a_wrong_size",
    "StubCaptureTests.test_verify_rejects_a_zero_byte_screenshot",
    "StubCaptureTests.test_verify_rejects_an_unsafe_screenshot_path",
    "StubCaptureTests.test_verify_reports_missing_manifest_without_vm",
    "V3PackNormalizedIdentityTests.test_full_identity_gate_accepts_bounded_noise_and_rejects_wrong_pin",
    "V3PackNormalizedIdentityTests.test_identical_exports_pass_bounded_comparison",
    "V3PackNormalizedIdentityTests.test_larger_delta_alpha_and_excess_channels_fail_closed",
    "V3PackNormalizedIdentityTests.test_missing_and_extra_pngs_fail_closed",
    "V3PackNormalizedIdentityTests.test_one_level_noise_up_to_cap_is_recorded_not_rejected",
    "V3PackNormalizedIdentityTests.test_rounding_merges_observed_aa_pairs_but_not_larger_steps",
    "VerifiedProductionPackActivationTests.test_cli_writes_activation_report_and_fails_closed",
    "VerifiedProductionPackActivationTests.test_fallback_fail_missing_and_duplicate_markers_fail_closed",
    "VerifiedProductionPackActivationTests.test_verified_log_is_accepted",
)

SIX_MODULES = (
    "tests.test_c100_acceptance_script_contract",
    "tests.test_c100_acceptance_script_contract_capture",
    "tests.test_c100_acceptance_script_contract_guest",
    "tests.test_five_dock_centering",
    "tests.test_five_dock_centering_pixels",
    "tests.test_five_dock_centering_pack",
)

# Test methods that could call skipTest before the split. Every one of them is
# guarded by "bash is not available"; this freeze proves no new skip path was
# added by the split, and that none was removed either.
BEFORE_SKIP_GUARDED = frozenset((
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

BEFORE_SOURCE_SHA256 = {
    "CiPackStagingContractTests.test_acceptance_doc_records_bounded_jitter_not_zero_pixels": "9a090cd8ec96428ebd6fc7cbdff4effa03f312a184f47922c99981da26bb2875",
    "CiPackStagingContractTests.test_acceptance_doc_records_normalized_pack_identity_not_raw_hash": "0cf4b49afb56776b7dffa5aa82677cf9d7651ed539f19e64178b3187c80ab0d3",
    "CiPackStagingContractTests.test_ci_exports_validates_and_stages_the_v3_pack": "77e6791bfeb54d027e3ed2e6ad2bead56b3e35a59b7c1ee4a311e01cbc371de2",
    "CiPackStagingContractTests.test_ci_requires_verified_runtime_and_rejects_fallback": "741bf47c9be7c7b5a0e573e3472b062ebddfb14ac6d14c41d5fad075be310c54",
    "CiPackStagingContractTests.test_ci_verifies_default_activation_identity_not_a_widened_rectangle": "af06864d507d1d4a209b54a75566c4856c38e8aa80f25cf29a55837011168d61",
    "FailClosedTests.test_help_exits_zero_without_any_settings": "58ecbf9c11cf2490e089e80d68b1e80f99d329debf3318ab5ebb5bd21b85a8c6",
    "FailClosedTests.test_missing_out_dir": "2c8119e54e6e119c203465d9a82f06d51ec00abffdc9ec6c2da337fa5006a549",
    "FailClosedTests.test_missing_ssh_host": "2c8119e54e6e119c203465d9a82f06d51ec00abffdc9ec6c2da337fa5006a549",
    "FailClosedTests.test_missing_ssh_key": "2c8119e54e6e119c203465d9a82f06d51ec00abffdc9ec6c2da337fa5006a549",
    "FailClosedTests.test_missing_ssh_port": "2c8119e54e6e119c203465d9a82f06d51ec00abffdc9ec6c2da337fa5006a549",
    "FailClosedTests.test_missing_vboxmanage": "2c8119e54e6e119c203465d9a82f06d51ec00abffdc9ec6c2da337fa5006a549",
    "FailClosedTests.test_missing_vm_name": "2c8119e54e6e119c203465d9a82f06d51ec00abffdc9ec6c2da337fa5006a549",
    "FailClosedTests.test_missing_workdir": "2c8119e54e6e119c203465d9a82f06d51ec00abffdc9ec6c2da337fa5006a549",
    "FiveIconPixelLockTests.test_calendar_photos_music_change_rejected": "dab403f5a130e4565615fc2d45717a961fa7afa095c195826e475c34e74e4e1e",
    "FiveIconPixelLockTests.test_ci_sized_one_level_frozen_noise_is_not_artwork_change": "ee56d95794c0ebe20b91776107881c661af0a8d80d954cfcd230f42c3e567244",
    "FiveIconPixelLockTests.test_five_changes_and_clock_allowed": "baaf9a2dd2c139ea641f6e29ada53daeae078bb8e49e50c4cfd55c0d6f61238a",
    "FiveIconPixelLockTests.test_frozen_identity_mode_accepts_identical_v3_captures": "1a64692a39882fb2b2c19bfd68fed6330a380d30f254eb0ff0378c25ef8d4417",
    "FiveIconPixelLockTests.test_frozen_identity_still_rejects_artwork_and_non_icon_changes": "a4f641e844dd639ccdd42a057911a4a21674622b90a2ca0d5a017ec18e37b336",
    "FiveIconPixelLockTests.test_frozen_slot_larger_delta_alpha_and_excess_noise_still_fail": "1106308ee47d98abbc82be6862559b0c64b9f625847770a85c015b99ec30328c",
    "FiveIconPixelLockTests.test_missing_target_or_unexpected_pixel_fails": "fb3b7d518ad4999a13c0710ffb97f6a70ca5a912a67f07aa7c17057979524c92",
    "FiveIconPixelLockTests.test_noise_exception_does_not_excuse_missing_target_or_other_changes": "65f921fde0bcc15e7d85dae6e39a5730088655c0b5eb636c265422c0601589f3",
    "FiveIconPixelLockTests.test_one_level_frozen_noise_within_bound_is_recorded_not_rejected": "f573c9719b0ad08605509d5ef715e6c021f321b7328fb51d3460080664b113b9",
    "FiveIconSourceContractTests.test_default_runtime_and_exact_rollbacks_are_preserved": "917e47e40eb75b4710d3e953e2f6856e1c42f1ec241bb17c70ecf76925544165",
    "FiveIconSourceContractTests.test_only_five_optical_offsets_and_three_frozen": "9c6ad17a30faee55d42ff7590d13dc7b2f3d1e7ac086d64e47ad9b00d85271d1",
    "FiveIconSourceContractTests.test_runtime_distinguishes_verified_pack_from_fallback": "097050e10ce80382deac092c5d7058c2ef101beef976bd254d2886bd0bdf80dc",
    "GuestDispatchTests.test_dispatch_forwards_arguments_to_the_named_command": "333f861318cedcd5bdecfec9c3f532a364c19ac8e0a9c853c4c4c5bc706fc7df",
    "GuestDispatchTests.test_dispatch_table_covers_every_cmd_function": "5439549e36283e46d28bdfa28c4ffd6a1b2f9ac345e10625874349d417cf5844",
    "GuestDispatchTests.test_empty_verb_prints_usage_and_fails": "853e81c018585af7275f388313c77a1d8c3a325df314836eea5190b5effc3bde",
    "GuestDispatchTests.test_helper_defines_and_calls_a_dispatcher": "44a68e9e9ef5459c6fc3c0e0599a99a4b53075f0df7c6ccaa4db4f5761e13659",
    "GuestDispatchTests.test_known_verb_still_succeeds_and_prints": "38af9ee7da5bd4e74769ff5894fd61e90ba7411dbf0bf6d308f4cbce3e744aee",
    "GuestDispatchTests.test_measurement_reads_the_window_accessibility_tree": "01f60cdfeba02ff93c45d45b7984bf9ccec9ae8bc6d6048666e310341e3aa01b",
    "GuestDispatchTests.test_selftest_verbs_are_gated_out_of_production": "a610a2cc5d76644657d5305e76607b528e5833b6f264ab6021b2475881bef65c",
    "GuestDispatchTests.test_unknown_verb_error_names_the_verb": "b85c93feaf899ef32cd2c0ff582df677dbe389626f51471c9ff12bbdf04f6993",
    "GuestDispatchTests.test_unknown_verb_exits_non_zero": "a6982d0cae710241a661552c4bab5335080229b5026295a9643dc14dbe83f4bb",
    "GuestDispatchTests.test_unknown_verb_lists_the_known_verbs": "f3fd90102fb7cf9e65ba5dbc5c8f06adc2493fca71365eab7e5e5c9330cc4a76",
    "GuestDispatchTests.test_verb_that_exits_zero_without_output_is_a_failure": "f5a081012acc0e75fb2d6c567583fe2ed640ae53aa18e05a341f5c1e1a6a1bfa",
    "MeasurementAndSelfCheckTests.test_self_check_derives_button_centres_from_the_stub_window": "b8914b2e870dbde6f5949cbb093fc50efc440759999d7fe233d140e670f1f5f9",
    "MeasurementAndSelfCheckTests.test_self_check_exits_zero": "47a40203222fb339da22b9147d10d7776333e050750cfd69f218150c9b681969",
    "MeasurementAndSelfCheckTests.test_self_check_fails_a_missing_button_by_name": "bb55093ed4835611224a62eaae1de8f7128d06b340cacaeb0de39938ad1611a8",
    "MeasurementAndSelfCheckTests.test_self_check_fails_the_state_with_exit_two_when_unmeasured": "e3d9ce2407907a395e15ff093a482c1336f0305b7ff7e3a487254009bdfaa0dc",
    "MeasurementAndSelfCheckTests.test_self_check_is_documented_in_usage": "30b0152d1fb8479493673766e0d58635deb91b255f1a7172e80c442ca8bb2d04",
    "MeasurementAndSelfCheckTests.test_self_check_needs_no_external_tool": "c4d2cdf1b7378a0741ddc3e506d2d059698165825d5543891e7c672bae11dc71",
    "MeasurementAndSelfCheckTests.test_self_check_proves_empty_output_fails": "5d6bfdddbca8b17640ead38cca199e464846a41f9f2c023412624c81a33801bf",
    "MeasurementAndSelfCheckTests.test_self_check_proves_the_dispatch_table_is_complete": "8358ce4bc8c3198360c5501b1a303ed1e59c1b1b985328b4df1219fc762719dd",
    "MeasurementAndSelfCheckTests.test_self_check_proves_unknown_verb_fails": "3e0c07cbeef06c55374eb3fbe0d46f1bf733bc8968e64522d695512b19b59ffe",
    "MeasurementAndSelfCheckTests.test_self_check_rejects_a_rectangle_outside_the_menu_bar": "0cadfbfca6f00b0be181b00d9cc94354ef4f2b993a924734f04da11311c18f08",
    "MeasurementAndSelfCheckTests.test_self_check_reports_all_nine_checks": "9fcc6bf10b4b76a9d31c8fc63d31099186416294d550f2e9a2e7ffd460eabbd0",
    "MenuGeometryTests.test_a_missing_button_fails_the_state_by_name": "ae41342fa9b377b644960f8944a55c3a5e21bb1b5daf0436169bb95c07cc2be3",
    "MenuGeometryTests.test_geometry_derivation_validates_the_measured_rectangle": "f170073b13ff9d6f8f4c2d61bb009a418ece71602dd6886d8d5b029d52b0f933",
    "MenuGeometryTests.test_host_guest_wrapper_rejects_empty_output": "ec1ef94999e2f6cdaab41e7b803502267c504b3fb12dce159e739a09af736cd2",
    "MenuGeometryTests.test_manifest_records_the_measured_click_evidence": "4d53ea1d07fa7b5f79ca7d9a847116780b8438e9002a80be4d2a2b2ebe8e66d1",
    "MenuGeometryTests.test_measurement_is_required_before_any_click_at": "ff38f2bf0cc0d95a8ddf995e9967d7dbab67c0e742762ea22d3d7f561d4b6328",
    "MenuGeometryTests.test_menu_states_measure_before_clicking": "cceade3c9b98054b287833524e3eb20890e2608d311adb828547853ce7821a68",
    "MenuGeometryTests.test_no_hardcoded_menu_offsets_remain": "bd4660ecfadd9ff0c744f9ad912d3093d4648db04c06b76e1a13f275dd7d8f50",
    "MenuGeometryTests.test_trigger_text_does_not_claim_a_pixel_offset": "d76b9f2251e7bf5f2b7811746ef80a122dd1704c09a135415c2d3df623ceaa39",
    "ScriptContractTests.test_acceptance_set_is_named_and_every_state_has_a_trigger": "f6ce267b0967af9519f82fa04368cac9b01ebeb197f287f5cf2e0771f04dbe63",
    "ScriptContractTests.test_bash_syntax_is_valid": "3b657eb506c652f3fd1eb01971ada0e4aaa69b2eb2a28a424fadf9c86b4fd360",
    "ScriptContractTests.test_cleanup_kills_app_and_releases_guest_and_build_lock": "aabda1660158af02fdc9827dcb588a26010c6fb8909c6b309bafa9704b183bf6",
    "ScriptContractTests.test_each_required_setting_has_flag_and_environment_variable": "55eca2e4a76098976465be4839709c679b18ba1b96caab168f0f82091b2e93a9",
    "ScriptContractTests.test_every_state_has_a_trigger_implementation": "f87755856c3d238244e7e52fe6a68fcc2b1f62aec2649cc15e8dc4fdfc29f149",
    "ScriptContractTests.test_howto_documents_the_three_failure_modes_with_one_line_fixes": "dcc2dc3de23042d5048b780665b415bd89bdbf81f1fbec0591210cd5a8c929f0",
    "ScriptContractTests.test_howto_stays_under_eighty_lines": "b289ec99bd7d141a9fb2307f5aea4f4b4e11d696fa0e65c2e31d53e590a38b50",
    "ScriptContractTests.test_manifest_records_harness_identity": "675ee07802a85cc8719b5e796d5a61c373dbe9d272262ea27f5441522af230a3",
    "ScriptContractTests.test_manifest_records_per_state_image_digest_fields": "886e31ce94e2208c7d55385e6fcd5ed658964fa7727ab66dc8b602420d6ac175",
    "ScriptContractTests.test_manifest_records_sha_trigger_and_window_list": "0d37ed3f6db808fb4b6f0a9916a94eb593df476462aa5d4feafde0f57a8a9f69",
    "ScriptContractTests.test_opt_in_flag_is_wired_through": "c4a4a4a7b45498bd6451b05ae1da610bc58771aba69b93d2d0c8b87586e8f380",
    "ScriptContractTests.test_png_dimension_reader_checks_signature_and_ihdr": "652da6f0763e83f7c4eb8206e57030f2770c00c6f8bd6caca1a78402c03e8648",
    "ScriptContractTests.test_screenshot_metadata_is_read_after_fsync": "82e2e6a8ee982bda50ecdca406120e45efbfee367f4994ec4414a20392306b66",
    "ScriptContractTests.test_script_has_no_executable_pkill_f_with_a_path": "3a5249ccdb11d4afea8d80828859dab61b687ebe187ce619cdbb0b30938ffe7b",
    "ScriptContractTests.test_verify_mode_is_documented_and_parsed": "41926e930832a59a669e3ddb96ecdcf43e1701eb4879d5eff361ad911e2898fc",
    "ScriptContractTests.test_verify_names_every_failure_reason": "6b64a748c56d274e67d68df37a379777e71c5e3793b7699a0c4fcec972760336",
    "ScriptContractTests.test_verify_runs_before_capture_settings_are_required": "f46cd065890f280ebd8f56dc6c094a22d1aa96114db08e2c4f649434ea83af87",
    "ScriptContractTests.test_window_is_selected_by_geometry_and_pid_not_first_match": "a5089c319d1a610f3bd5586cacdbb7bff1aafa9260a0240789fc38dd4cdd574e",
    "StubCaptureTests.test_stub_capture_is_complete_and_has_eight_states": "b1f0a120c651c00b61914a7a12f139f21a30b6ee5de0cefe8f213068d91076f4",
    "StubCaptureTests.test_stub_capture_names_the_script_and_harness_version": "c0d5fe62799f4d6a88d312b105c585889018343f0f8c7881d50c097531e96ab6",
    "StubCaptureTests.test_stub_capture_records_measured_menu_click": "44677de0c29eeae712024a5687d361a9b1104615fbaa2df4ee5218421f9f00ab",
    "StubCaptureTests.test_stub_capture_records_valid_image_metadata": "9548bc973d6dbb062f1a6c108014bce8c59960f1a420c95fce227a48a44ab3e1",
    "StubCaptureTests.test_verify_accepts_an_explicit_manifest_path": "5850c3811ca040fa4d07ac5758e955e177493776051f31918a2b7c2c0816ca42",
    "StubCaptureTests.test_verify_passes_on_the_script_own_capture": "a412e49c3d1927969644b170f02871fe3b597a43f01ba9a754c9ef9ff1e37ff1",
    "StubCaptureTests.test_verify_rejects_a_dimension_mismatch": "479ff919a1d2e6385ec408f31d266c4e8169b4cb69f790db838013ccb4b2bc90",
    "StubCaptureTests.test_verify_rejects_a_missing_metadata_field": "154683fabbb313f6c5deef48b6291a3b06989317c9bddcc03dec6bdcafe609b2",
    "StubCaptureTests.test_verify_rejects_a_missing_screenshot": "78b7ecb48615ee0af9294bd8e7040a80b2ccac493391e1623e686b7954a1e5c2",
    "StubCaptureTests.test_verify_rejects_a_state_count_mismatch": "4cbc520aaee4770286d30891565890cc093ba650d0e29d0623a9662f9dc49a8b",
    "StubCaptureTests.test_verify_rejects_a_wrong_hash": "b208869e305737a80c34a42a8c28e28395a98e217b8e166a19fba18117b16df1",
    "StubCaptureTests.test_verify_rejects_a_wrong_size": "3789b9ce112b11bc93d08f40e81d9c08c88ca2985a893628f9edbdd8d921bc02",
    "StubCaptureTests.test_verify_rejects_a_zero_byte_screenshot": "7701b8f0c3464c848b8944aa5c5814c1cb90effe093ad066393679fec2766391",
    "StubCaptureTests.test_verify_rejects_an_unsafe_screenshot_path": "b5e76a4e73f653e3d316fb32600614ea40e45e6c0f1361311a83b888ace40da7",
    "StubCaptureTests.test_verify_reports_missing_manifest_without_vm": "083ecca4cf7380320a9dbbf57ed7973733a8c5c33367987b2e1a1693f986629e",
    "V3PackNormalizedIdentityTests.test_full_identity_gate_accepts_bounded_noise_and_rejects_wrong_pin": "5d523e965714c57dfbba1f3889feb3cd22db4dc463c47ee9740a7682e7a82782",
    "V3PackNormalizedIdentityTests.test_identical_exports_pass_bounded_comparison": "f1d067576296689f4bab911fe2a3dd43724c7433e6d9a4992b0d43373407a21e",
    "V3PackNormalizedIdentityTests.test_larger_delta_alpha_and_excess_channels_fail_closed": "04300f863c54638779c5db46951f2eb6a036a6c5ad00a505d492c2065a7fcdc8",
    "V3PackNormalizedIdentityTests.test_missing_and_extra_pngs_fail_closed": "e068c20b2fc198bd2be057ec42fa12ad8429b20af6dbdfdb9b4765c153145e91",
    "V3PackNormalizedIdentityTests.test_one_level_noise_up_to_cap_is_recorded_not_rejected": "bc36bafa07ef14be7e822eb26d6585c10006ff19ae96e6ab78f673d789313372",
    "V3PackNormalizedIdentityTests.test_rounding_merges_observed_aa_pairs_but_not_larger_steps": "089302102c718be206d44a5e4a0480157d492843237c33046bb2ee5f6f667d06",
    "VerifiedProductionPackActivationTests.test_cli_writes_activation_report_and_fails_closed": "ec00cc5599b52d0a54cac490548390324b4d1bf11f612c223a75c2ec0dd4f977",
    "VerifiedProductionPackActivationTests.test_fallback_fail_missing_and_duplicate_markers_fail_closed": "3c703e274c6fabcdba4b75d38ebcb6d68121a8de30ef171baab7c140f6135b4a",
    "VerifiedProductionPackActivationTests.test_verified_log_is_accepted": "e263594dbd5679265cc1bfaa806b15d7bdc52fb3a6b83ac8890093bed5b8270c",
}


def _canonical(func):
    source = textwrap.dedent(inspect.getsource(func))
    lines = [line.rstrip() for line in source.strip().splitlines()]
    return "\n".join(lines)


def _inventory():
    seen = {}
    for module_name in SIX_MODULES:
        module = importlib.import_module(module_name)
        for name, obj in vars(module).items():
            if not (isinstance(obj, type) and issubclass(obj, unittest.TestCase)):
                continue
            for attr in dir(obj):
                if not attr.startswith("test"):
                    continue
                method = getattr(obj, attr)
                if not callable(method):
                    continue
                seen[name + "." + attr] = _canonical(method)
    return seen


class SlowModuleSplitFidelityTests(unittest.TestCase):
    def setUp(self):
        self.inventory = _inventory()

    def test_every_frozen_test_id_still_exists_and_nothing_was_added(self):
        self.assertEqual(sorted(self.inventory), sorted(BEFORE_TEST_IDS))

    def test_test_count_is_unchanged(self):
        self.assertEqual(len(self.inventory), len(BEFORE_TEST_IDS))
        self.assertEqual(len(self.inventory), 97)

    def test_every_test_function_is_byte_identical(self):
        mismatched = sorted(
            test_id for test_id, source in self.inventory.items()
            if hashlib.sha256(source.encode()).hexdigest()
            != BEFORE_SOURCE_SHA256[test_id]
        )
        self.assertEqual(mismatched, [])

    def test_no_test_gained_a_skip_path(self):
        guarded = frozenset(
            test_id for test_id, source in self.inventory.items()
            if "skipTest" in source
        )
        self.assertEqual(guarded, BEFORE_SKIP_GUARDED)

    def test_the_split_modules_are_discoverable_and_own_distinct_classes(self):
        owners = {}
        for module_name in SIX_MODULES:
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
        self.assertEqual(len(owners), 11)


if __name__ == "__main__":
    unittest.main()
