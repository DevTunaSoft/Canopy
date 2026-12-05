"""Guest helper and self-check contract tests for the capture script."""
import os
import tempfile
import unittest
from pathlib import Path

from tests.acceptance_script_contract_support import (
    BASH,
    ExitContractAssertions,
    SCRIPT,
    _guest_helper_text,
    _helper_cmd_names,
    _write_tool,
)

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required


class GuestDispatchTests(ExitContractAssertions, unittest.TestCase):
    """Runs the embedded guest helper exactly as the script uploads it."""

    @classmethod
    def setUpClass(cls):
        if BASH is None:
            raise unittest.SkipTest("bash is not available")
        cls._tmp = tempfile.TemporaryDirectory()
        cls.helper = Path(cls._tmp.name) / "helper.sh"
        cls.helper.write_text(_guest_helper_text(), encoding="utf-8",
                              newline="\n")
        cls.env = {key: value for key, value in os.environ.items()
                   if not key.startswith("CANOPY_")}
        cls.env["DISPLAY"] = ":0"
        cls.env["XDG_RUNTIME_DIR"] = cls._tmp.name

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _run(self, *args, extra_env=None):
        env = dict(self.env)
        env.update(extra_env or {})
        return run_required([BASH, self.helper.as_posix(), *args], 30, env=env,
            label="bash guest-helper.sh " + " ".join(str(a) for a in args))

    def test_helper_defines_and_calls_a_dispatcher(self):
        text = _guest_helper_text()
        self.assertIn("dispatch() {", text)
        self.assertIn('dispatch "$@"', text)
        self.assertNotRegex(text.rstrip().splitlines()[-1], r"^cmd_",
                            "helper must end by dispatching, not by defining only")

    def test_dispatch_table_covers_every_cmd_function(self):
        result = self._run("--verbs")
        self.assert_succeeded(result)
        listed = set(result.stdout.split())
        expected = {name.replace("_", "-") for name in _helper_cmd_names()}
        self.assertTrue(expected, "no cmd_* functions found in the helper")
        self.assertEqual(sorted(expected - listed), [],
                         "cmd_* functions missing from the dispatch table")

    def test_unknown_verb_exits_non_zero(self):
        result = self._run("no-such-verb")
        self.assert_failed(result)
        self.assertNotEqual(result.returncode, 99)

    def test_unknown_verb_error_names_the_verb(self):
        result = self._run("no-such-verb")
        self.assertIn("unknown verb: no-such-verb", result.stderr)

    def test_unknown_verb_lists_the_known_verbs(self):
        result = self._run("no-such-verb")
        self.assertIn("known verbs:", result.stderr)
        self.assertIn("inspect", result.stderr)

    def test_verb_that_exits_zero_without_output_is_a_failure(self):
        result = self._run("selftest-empty",
                           extra_env={"CANOPY_HELPER_SELFTEST": "1"})
        self.assert_failed(result)
        self.assertIn("returned success with empty output", result.stderr)

    def test_known_verb_still_succeeds_and_prints(self):
        result = self._run("selftest-ok",
                           extra_env={"CANOPY_HELPER_SELFTEST": "1"})
        self.assert_succeeded(result)
        self.assertEqual(result.stdout.strip(), "SELFTEST_OK")

    def test_selftest_verbs_are_gated_out_of_production(self):
        result = self._run("selftest-ok")
        self.assert_failed(result)
        self.assertIn("unknown verb: selftest-ok", result.stderr)

    def test_dispatch_forwards_arguments_to_the_named_command(self):
        missing = Path(self._tmp.name) / "definitely-not-a-checkout"
        result = self._run("inspect", missing.as_posix(), "build/app")
        self.assert_failed(result)
        self.assertIn("working directory not found", result.stderr)

    def test_empty_verb_prints_usage_and_fails(self):
        result = self._run()
        self.assert_failed(result)
        self.assertIn("usage:", result.stderr)

    def test_measurement_reads_the_window_accessibility_tree(self):
        text = _guest_helper_text()
        self.assertIn("MENU_BUTTON name=", text)
        self.assertIn("Atspi", text)
        self.assertIn("no_atspi_client", text)
        self.assertIn("atspi_unavailable", text)
        self.assertIn("cmd_measure_menu", text)


class MeasurementAndSelfCheckTests(ExitContractAssertions, unittest.TestCase):
    """No VM: the stub window is a synthetic MENU_BUTTON table."""

    @classmethod
    def setUpClass(cls):
        if BASH is None:
            raise unittest.SkipTest("bash is not available")
        cls._tmp = tempfile.TemporaryDirectory()
        cls.env = {key: value for key, value in os.environ.items()
                   if not key.startswith("CANOPY_")}
        cls.env["HOME"] = cls._tmp.name
        cls.result = run_required([BASH, SCRIPT.as_posix(), "--self-check"], 120,
            env=cls.env, label="bash acceptance_run.sh --self-check")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_self_check_exits_zero(self):
        self.assert_succeeded(self.result)

    def test_self_check_is_documented_in_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith("CANOPY_")}
            env["HOME"] = tmp
            result = run_required([BASH, SCRIPT.as_posix(), "--help"], 30, env=env,
                label="bash acceptance_run.sh --help")
        self.assert_succeeded(result)
        self.assertIn("--self-check", result.stdout)
        self.assertIn("stub window", result.stdout)

    def test_self_check_reports_all_nine_checks(self):
        self.assertEqual(self.result.stdout.count("self-check: PASS"), 9,
                         self.result.stdout)

    def test_self_check_proves_unknown_verb_fails(self):
        self.assertIn("PASS unknown_verb_fails", self.result.stdout)

    def test_self_check_proves_empty_output_fails(self):
        self.assertIn("PASS empty_output_fails", self.result.stdout)

    def test_self_check_proves_the_dispatch_table_is_complete(self):
        self.assertIn("PASS dispatch_covers_every_verb", self.result.stdout)

    def test_self_check_derives_button_centres_from_the_stub_window(self):
        self.assertIn("PASS derive_centre_file=287,116", self.result.stdout)
        self.assertIn("PASS derive_centre_edit=339,116", self.result.stdout)

    def test_self_check_fails_a_missing_button_by_name(self):
        self.assertIn("PASS missing_button_fails reason=button_unmeasured",
                      self.result.stdout)

    def test_self_check_fails_the_state_with_exit_two_when_unmeasured(self):
        self.assertIn("PASS state_fails_by_name rc=2 reason=button_unmeasured",
                      self.result.stdout)

    def test_self_check_rejects_a_rectangle_outside_the_menu_bar(self):
        self.assertIn("PASS offbar_button_fails reason=button_outside_menu_bar",
                      self.result.stdout)

    def test_self_check_needs_no_external_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = Path(tmp) / "bin"
            sandbox.mkdir()
            marker = Path(tmp) / "external-tool-called"
            for tool in ("ssh", "VBoxManage"):
                _write_tool(sandbox / tool,
                            "#!/bin/sh\nprintf '%s\\n' \"$0\" >> '"
                            + marker.as_posix() + "'\nexit 99\n")
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith("CANOPY_")}
            env["HOME"] = tmp
            env["PATH"] = str(sandbox) + os.pathsep + os.environ.get("PATH", "")
            result = run_required([BASH, SCRIPT.as_posix(), "--self-check"], 120, env=env,
                label="bash acceptance_run.sh --self-check")
            self.assert_succeeded(result)
            self.assertFalse(marker.exists(),
                             "self-check called ssh or VBoxManage")


if __name__ == "__main__":
    unittest.main()
