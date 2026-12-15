"""Fidelity gate for the split of the last large module.

``tests.test_classic_build_gate`` carried all 21 cases in one module and was the
last module in the suite that took minutes on its own, which set the floor for
any shard that contained it. The cases are still defined once, in
``tools/build/tests/test_classic_build_gate.py``; the discovery layer in
``tests/`` now exposes them through three modules grouped by the class each case
exercises. This gate freezes the pre-split inventory - every test id, the
SHA-256 of every test function's source, and which tests carry a ``skipTest``
guard - and re-derives it from the split modules. A moved, renamed, edited,
added, dropped or newly skippable test fails here.

Test ids are recorded without their module prefix because the split necessarily
changes which module owns a class; the class and method names are frozen. The
same class object must be the one the tool-scoped module defines, which proves
the split imports one definition instead of copying test bodies or re-running
module setup per test.
"""
import hashlib
import importlib
import inspect
import textwrap
import unittest

# Frozen pre-split inventory, taken from the module at the split's base commit.
BEFORE_TEST_IDS = (
    "GreenTests.test_full_gate_selftest_covers_all_negative_controls",
    "GreenTests.test_png_generator_and_strict_parser",
    "GreenTests.test_synthetic_bundle_is_green",
    "NegativeControlTests.test_binary_manifest_hash_mismatch",
    "NegativeControlTests.test_capability_marker_missing",
    "NegativeControlTests.test_manifest_path_traversal",
    "NegativeControlTests.test_missing_selftest_marker",
    "NegativeControlTests.test_reproducibility_hash_mismatch",
    "NegativeControlTests.test_uniform_screenshot",
    "NegativeControlTests.test_untouched_log_hash_mismatch",
    "NegativeControlTests.test_wrong_screenshot_resolution",
    "NegativeControlTests.test_wrong_source_sha",
    "NegativeControlTests.test_wrong_toolchain_record",
    "PinContractTests.test_build_rejects_stale_pin_before_any_build",
    "PinContractTests.test_correct_pin_passes",
    "PinContractTests.test_gate_cli_requires_explicit_source_pin",
    "PinContractTests.test_malformed_pin_fails_closed",
    "PinContractTests.test_no_hardcoded_integration_sha_in_build_script",
    "PinContractTests.test_no_hardcoded_integration_sha_in_gate",
    "PinContractTests.test_stale_pin_fails_closed",
    "RealEvidenceTests.test_real_evidence_if_supplied",
)

# sha256 of the canonical source of each test function at that same commit.
BEFORE_SOURCE_SHA256 = {
    "GreenTests.test_full_gate_selftest_covers_all_negative_controls": "482a2c1cbdcc8bccb79dd676a7bcefc52255c89854f11a7ea09ddc204ac1adb7",
    "GreenTests.test_png_generator_and_strict_parser": "ebd6b8df9f5686acb6bde666d8be6c301d2481eb081de6afeb63f253dbc9ab5d",
    "GreenTests.test_synthetic_bundle_is_green": "e598f3e10f8c11641db144d379176a471a2ca50cf4fcd6965a82950a91e58993",
    "NegativeControlTests.test_binary_manifest_hash_mismatch": "afd4047cde8b9e06878abcc40a319667bf9eadbfc476aa71570809f91101cf39",
    "NegativeControlTests.test_capability_marker_missing": "f1bb2b776fd9f58b085931d21b84abbae66f4e525fe7ea0c03656ed82ea4b605",
    "NegativeControlTests.test_manifest_path_traversal": "96cf7494e028d03140af57d4a9e7fc79c565aabfcbb701b081108105406f9b00",
    "NegativeControlTests.test_missing_selftest_marker": "c0de2a511271a8a371748e63d32ee699c4caff2f0693cc793ca693e9dce44771",
    "NegativeControlTests.test_reproducibility_hash_mismatch": "60dc89fdb555462b9b984d981c7e78b4264ff4883d884029dcf388b169e1cb34",
    "NegativeControlTests.test_uniform_screenshot": "3d4e9ac0b3303fc83a4281c12fc3856ddce917fa9720a1ae464ab65aa40f21c3",
    "NegativeControlTests.test_untouched_log_hash_mismatch": "0d1f381f605e0f94735e04048dac3c4d03f68a763a5222845ffd4e0d24b60459",
    "NegativeControlTests.test_wrong_screenshot_resolution": "a002fe7d28397677cac3313f5b49cf3afa64499778ca9ebda6ac0f6ce2aa1c53",
    "NegativeControlTests.test_wrong_source_sha": "8d3e834579cc46c4fb8271db869927429d5d803e06aeff9351270e4fec963c81",
    "NegativeControlTests.test_wrong_toolchain_record": "54b5f7969d2eab2f4e91e1c59e88d6256d73cc9a926d6ce94faa1621845a9a32",
    "PinContractTests.test_build_rejects_stale_pin_before_any_build": "d6f80896b6a75a277a4349d5c7199246d141921d4e23326b8e7db8c965ec4723",
    "PinContractTests.test_correct_pin_passes": "3e4b8b5cbca98acf3b35f52af6a15a7e6e5e93037fcb25f03c2a1f8bfdc3e7bf",
    "PinContractTests.test_gate_cli_requires_explicit_source_pin": "3e034bfb02ec2f51b7a1137eaed6927bcea71a6dfaa0498b9c92d65f3ebb16be",
    "PinContractTests.test_malformed_pin_fails_closed": "8ba60810956cba4b3cea0edc7449b6bd05c325738e2e5b447bffb5b018f3bcc7",
    "PinContractTests.test_no_hardcoded_integration_sha_in_build_script": "23d39935482123236b02433440e5a632c6020fc7cf0841e5d5ccb0850b6414d3",
    "PinContractTests.test_no_hardcoded_integration_sha_in_gate": "e0675cfbd10b77a4556635e1a2a4988f7b0f5993d759b0183375c888c3ae8b6d",
    "PinContractTests.test_stale_pin_fails_closed": "ef9492d992a091e128501d7e0ff242ded2d2fb3406b909f4ab1601a90a774653",
    "RealEvidenceTests.test_real_evidence_if_supplied": "e264f4ab1583aae3fb24428f11fe2e5637085090ee99db22163abdc72218c592",
}

# The only test that calls skipTest before the split.
BEFORE_SKIP_GUARDED = frozenset({
    "RealEvidenceTests.test_real_evidence_if_supplied",
})

SPLIT_MODULES = (
    "tests.test_classic_build_gate",
    "tests.test_classic_build_gate_green",
    "tests.test_classic_build_gate_negative",
)
SOURCE_MODULE = "tools.build.tests.test_classic_build_gate"
EXPECTED_CLASS_OWNERS = {
    "tests.test_classic_build_gate": ("PinContractTests",),
    "tests.test_classic_build_gate_green": ("GreenTests", "RealEvidenceTests"),
    "tests.test_classic_build_gate_negative": ("NegativeControlTests",),
}


def _canonical(func):
    source = textwrap.dedent(inspect.getsource(func))
    lines = [line.rstrip() for line in source.strip().splitlines()]
    return "\n".join(lines)


def _classes(module):
    return [name for name, obj in vars(module).items()
            if isinstance(obj, type) and issubclass(obj, unittest.TestCase)
            and obj is not unittest.TestCase]


def _inventory():
    seen = {}
    for module_name in SPLIT_MODULES:
        module = importlib.import_module(module_name)
        for name in _classes(module):
            obj = getattr(module, name)
            for attr in dir(obj):
                if not attr.startswith("test"):
                    continue
                method = getattr(obj, attr)
                if callable(method):
                    seen[name + "." + attr] = _canonical(method)
    return seen


class ClassicBuildGateSplitFidelityTests(unittest.TestCase):
    def setUp(self):
        self.inventory = _inventory()

    def test_every_frozen_test_id_still_exists_and_nothing_was_added(self):
        self.assertEqual(sorted(self.inventory), sorted(BEFORE_TEST_IDS))

    def test_test_count_is_unchanged(self):
        self.assertEqual(len(self.inventory), len(BEFORE_TEST_IDS))
        self.assertEqual(len(self.inventory), 21)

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
        for module_name in SPLIT_MODULES:
            module = importlib.import_module(module_name)
            classes = _classes(module)
            self.assertTrue(classes, module_name + " exposes no test class")
            self.assertEqual(tuple(classes), EXPECTED_CLASS_OWNERS[module_name],
                             module_name + " owns unexpected classes")
            for name in classes:
                self.assertNotIn(name, owners, name + " lives in two modules")
                owners[name] = module_name
        self.assertEqual(len(owners), 4)

    def test_each_group_is_the_one_definition_the_source_module_owns(self):
        source = importlib.import_module(SOURCE_MODULE)
        for module_name in SPLIT_MODULES:
            module = importlib.import_module(module_name)
            for name in _classes(module):
                self.assertIs(
                    getattr(module, name), getattr(source, name),
                    name + " in " + module_name + " is not the source class")


if __name__ == "__main__":
    unittest.main()
