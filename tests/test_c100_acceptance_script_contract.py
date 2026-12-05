"""Contract tests for the acceptance capture script's source text and exit status.

The fast half of the family: `bash -n`, required flags, triggers, manifest keys,
and what a return code means on each host. The stub capture and the guest
helper live in tests.test_c100_acceptance_script_contract_capture and
tests.test_c100_acceptance_script_contract_guest.
"""
import os
import re
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.acceptance_script_contract_support import (
    BASH,
    EXIT_CODE_MAX,
    EXPECTED_STATES,
    ExitContractAssertions,
    HARD_KILL_SKIP_REASON,
    HOWTO,
    LOW_BYTE,
    PLATFORM_POSIX,
    PLATFORM_WINDOWS,
    REQUIRED,
    SCRIPT,
    SIGNAL_BITS,
    THIS_PLATFORM,
    _function_body,
    _script_text,
    _states,
    acceptable_exit_codes,
    decode_exit,
    describe_exit,
    platform_name,
    signal_exit_code,
)

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required


class ScriptContractTests(ExitContractAssertions, unittest.TestCase):
    def test_bash_syntax_is_valid(self):
        if BASH is None:
            self.skipTest("bash is not available")
        result = run_required([BASH, "-n", SCRIPT.as_posix()], 30,
            label="bash -n acceptance_run.sh")
        self.assert_succeeded(result)

    def test_each_required_setting_has_flag_and_environment_variable(self):
        text = _script_text()
        for flag, env, _ in REQUIRED:
            with self.subTest(flag=flag):
                self.assertIn(f"{flag})", text)
                self.assertIn(f"{env}:-", text)
                self.assertIn(flag, text.split("usage()", 1)[1])

    def test_script_has_no_executable_pkill_f_with_a_path(self):
        for number, raw in enumerate(_script_text().splitlines(), 1):
            line = raw.split("#", 1)[0]
            if not re.search(r"\bpkill\b[^|;&]*\s-f\b", line):
                continue
            with self.subTest(line=number):
                self.assertNotIn("/", line, "pkill -f shares a line with a path")
                self.assertNotRegex(line, r"\$(\{)?(BIN|WORKDIR|BIN_ABS)")
                self.assertNotIn("`", line)

    def test_acceptance_set_is_named_and_every_state_has_a_trigger(self):
        states = _states()
        self.assertEqual(len(states), EXPECTED_STATES)
        names = [name for name, _ in states]
        self.assertEqual(len(set(names)), len(names))
        for name, trigger in states:
            with self.subTest(state=name):
                self.assertTrue(trigger.strip(), f"{name} has no trigger")
                self.assertGreater(len(trigger.split()), 3)

    def test_every_state_has_a_trigger_implementation(self):
        text = _script_text()
        for name, _ in _states():
            function = "setup_" + name.replace("-", "_")
            with self.subTest(state=name):
                self.assertIn(f"{function}()", text)

    def test_manifest_records_sha_trigger_and_window_list(self):
        text = _script_text()
        for key in ('"git_sha"', '"binary_sha256"', '"trigger"',
                    '"window_list"', '"states"', '"screenshot"'):
            with self.subTest(key=key):
                self.assertIn(key, text)

    def test_manifest_records_per_state_image_digest_fields(self):
        text = _script_text()
        for key in ('"screenshot_sha256"', '"screenshot_bytes"',
                    '"screenshot_width"', '"screenshot_height"'):
            with self.subTest(key=key):
                self.assertIn(key, text)
        # The existing "screenshot" key stays the relative path; no rename.
        self.assertRegex(
            text, r'"screenshot": "%s".*"screenshot_sha256": "%s"')

    def test_manifest_records_harness_identity(self):
        text = _script_text()
        self.assertIn('HARNESS_VERSION="', text)
        self.assertIn('"harness_version"', text)
        self.assertIn('"capture_script_sha256"', text)
        self.assertIn('SCRIPT_SHA256=$(sha256_file "$0")', text)

    def test_screenshot_metadata_is_read_after_fsync(self):
        body = _script_text().split('for row in "${STATES[@]}"', 1)[1]
        order = ['fsync_file "$shot"', 'file_bytes "$shot"',
                 'sha256_file "$shot"', 'png_dimensions "$shot"',
                 '"screenshot_sha256"']
        positions = [body.index(token) for token in order]
        self.assertEqual(positions, sorted(positions),
                         "image metadata must be computed after fsync")

    def test_verify_mode_is_documented_and_parsed(self):
        text = _script_text()
        self.assertIn("--verify) VERIFY=1", text)
        self.assertIn("--manifest) MANIFEST=", text)
        usage = text.split("usage()", 1)[0]
        self.assertIn("--verify", usage)
        self.assertIn("--manifest", usage)
        self.assertIn("no guest, no VM, no SSH", usage)

    def test_verify_runs_before_capture_settings_are_required(self):
        text = _script_text()
        self.assertLess(text.index('if [ "$VERIFY" = 1 ]'),
                        text.index('[ -n "$SSH_HOST" ] || die'))

    def test_verify_names_every_failure_reason(self):
        text = _script_text()
        for reason in ("manifest_missing", "screenshot_missing",
                       "screenshot_sha256_mismatch",
                       "screenshot_size_mismatch",
                       "screenshot_dimension_mismatch"):
            with self.subTest(reason=reason):
                self.assertIn(f"reason={reason}", text)

    def test_png_dimension_reader_checks_signature_and_ihdr(self):
        text = _script_text()
        self.assertIn("89504e470d0a1a0a", text)
        self.assertIn("49484452", text)
        self.assertIn("-N24", text)

    def test_opt_in_flag_is_wired_through(self):
        text = _script_text()
        self.assertIn("--enable-system-apps)", text)
        self.assertIn('--enable-system-apps', text)
        self.assertIn("ENABLE_SYSTEM_APPS=1", text)

    def test_cleanup_kills_app_and_releases_guest_and_build_lock(self):
        text = _script_text()
        self.assertRegex(text, r"trap finalize EXIT INT TERM")
        finalize = text.split("finalize() {", 1)[1].split("\ntrap finalize", 1)[0]
        self.assertIn("guest kill", finalize)
        self.assertIn("inhibit-stop", finalize)
        self.assertIn("guest unlock", finalize)
        self.assertIn("release_build_lock", finalize)
        self.assertIn("rm -f \"$BUILD_LOCK\"", text)

    def test_window_is_selected_by_geometry_and_pid_not_first_match(self):
        text = _script_text()
        self.assertIn("xdotool getwindowgeometry --shell", text)
        self.assertIn("xdotool getwindowpid", text)
        self.assertRegex(text, r'WIDTH:-0}" -gt 100')
        self.assertRegex(text, r'HEIGHT:-0}" -gt 100')

    def test_howto_documents_the_three_failure_modes_with_one_line_fixes(self):
        text = HOWTO.read_text(encoding="utf-8")
        for phrase in ("session re-locked", "wrong virtual terminal",
                       "single-instance lock"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text.lower())
        self.assertEqual(text.count("**One line"), 3)
        self.assertIn("sudo loginctl unlock-sessions", text)
        self.assertIn("sudo chvt 1", text)
        self.assertIn("canopy-classic-spike.lock", text)

    def test_howto_stays_under_eighty_lines(self):
        self.assertLess(len(HOWTO.read_text(encoding="utf-8").splitlines()), 80)


class MenuGeometryTests(unittest.TestCase):
    """The menu states must measure, never carry a pixel offset."""

    def test_menu_states_measure_before_clicking(self):
        first = _function_body("setup_02_menu_first")
        second = _function_body("setup_03_menu_second")
        self.assertIn("measure_menu_required 02-menu-first File", first)
        self.assertIn("measure_menu_required 03-menu-second Edit", second)
        for body in (first, second):
            self.assertIn('guest click-at "$CLICK_X" "$CLICK_Y"', body)

    def test_no_hardcoded_menu_offsets_remain(self):
        text = _script_text()
        self.assertNotIn("46 12", text)
        self.assertNotIn("120 12", text)
        self.assertNotRegex(text, r'guest click "\$WINDOW" \d')

    def test_trigger_text_does_not_claim_a_pixel_offset(self):
        for name, trigger in _states():
            if name.startswith(("02-", "03-")):
                with self.subTest(state=name):
                    self.assertNotRegex(trigger, r"\+?\d+\s*,\s*\+?\d+")
                    self.assertIn("measured", trigger)

    def test_a_missing_button_fails_the_state_by_name(self):
        text = _script_text()
        self.assertIn("reason=button_unmeasured", text)
        self.assertIn('die "state $state failed: $DERIVE_REASON"', text)

    def test_measurement_is_required_before_any_click_at(self):
        measure = _function_body("measure_menu_required")
        self.assertIn("derive_button_target", measure)
        self.assertIn("reason=measure_unavailable", measure)
        first = _function_body("setup_02_menu_first")
        self.assertLess(first.index("measure_menu_required"),
                        first.index("guest click-at"))

    def test_geometry_derivation_validates_the_measured_rectangle(self):
        derive = _function_body("derive_button_target")
        for reason in ("button_ambiguous", "button_geometry_implausible",
                       "button_outside_window", "button_outside_menu_bar"):
            with self.subTest(reason=reason):
                self.assertIn(reason, derive)

    def test_manifest_records_the_measured_click_evidence(self):
        text = _script_text()
        for key in ('"click_button"', '"click_x"', '"click_y"',
                    '"click_source"'):
            with self.subTest(key=key):
                self.assertIn(key, text)

    def test_host_guest_wrapper_rejects_empty_output(self):
        self.assertIn("exited 0 with empty output", _script_text())


class ExitStatusMappingTests(unittest.TestCase):
    """The exit-status algebra, checked on both platforms without spawning."""

    def test_a_script_level_exit_keeps_its_number_on_both_platforms(self):
        for platform in (PLATFORM_POSIX, PLATFORM_WINDOWS):
            with self.subTest(platform=platform):
                for code in (0, 1, 2, 15, 143, EXIT_CODE_MAX):
                    self.assertEqual(
                        acceptable_exit_codes(code, platform), {code})

    def test_a_signal_death_is_encoded_per_platform(self):
        self.assertEqual(acceptable_exit_codes("SIGTERM", PLATFORM_POSIX),
                         {-15})
        self.assertEqual(acceptable_exit_codes("SIGTERM", PLATFORM_WINDOWS),
                         {3840})
        self.assertEqual(acceptable_exit_codes("SIGINT", PLATFORM_WINDOWS),
                         {512})
        self.assertEqual(
            signal_exit_code(signal.SIGTERM, PLATFORM_WINDOWS), 15 << 8)
        self.assertEqual(
            signal_exit_code(signal.SIGTERM, PLATFORM_POSIX), -15)

    def test_3840_is_sigterm_shifted_not_another_spelling_of_two(self):
        self.assertEqual(15 << SIGNAL_BITS, 3840)
        self.assertEqual(3840 >> SIGNAL_BITS, 15)
        self.assertEqual(3840 & LOW_BYTE, 0)
        for platform in (PLATFORM_POSIX, PLATFORM_WINDOWS):
            with self.subTest(platform=platform):
                self.assertNotIn(3840, acceptable_exit_codes(2, platform))
                self.assertNotIn(512, acceptable_exit_codes(2, platform))
                self.assertNotIn(signal_exit_code(15, platform),
                                 acceptable_exit_codes(2, platform))

    def test_decode_names_what_each_status_means(self):
        self.assertEqual(decode_exit(2, PLATFORM_WINDOWS), ("exit", 2))
        self.assertEqual(decode_exit(3840, PLATFORM_WINDOWS), ("signal", 15))
        self.assertEqual(decode_exit(2, PLATFORM_POSIX), ("exit", 2))
        self.assertEqual(decode_exit(-15, PLATFORM_POSIX), ("signal", 15))
        self.assertIn("SIGTERM", describe_exit(3840, PLATFORM_WINDOWS))
        self.assertIn("3840", describe_exit(3840, PLATFORM_WINDOWS))

    def test_the_host_maps_to_one_named_platform(self):
        self.assertIn(THIS_PLATFORM, (PLATFORM_POSIX, PLATFORM_WINDOWS))
        self.assertEqual(platform_name(), THIS_PLATFORM)
        self.assertEqual(platform_name(PLATFORM_POSIX), PLATFORM_POSIX)

    def test_an_impossible_exit_status_is_a_programming_error(self):
        for bad in (-1, EXIT_CODE_MAX + 1, 3840):
            with self.subTest(exit=bad):
                with self.assertRaises(ValueError):
                    acceptable_exit_codes(bad, PLATFORM_WINDOWS)
        with self.assertRaises(ValueError):
            acceptable_exit_codes("SIGNOTREAL", PLATFORM_POSIX)
        with self.assertRaises(ValueError):
            acceptable_exit_codes(2, "linux")


class ExitStatusObservationTests(ExitContractAssertions, unittest.TestCase):
    """Real processes: a success, a refusal, a signal death and a hard kill."""

    @classmethod
    def setUpClass(cls):
        if BASH is None:
            raise unittest.SkipTest("bash is not available")
        cls._tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _env(self):
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("CANOPY_")}
        env["HOME"] = self._tmp.name
        return env

    def _probe(self, body):
        path = Path(self._tmp.name) / "probe.sh"
        path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8",
                        newline="\n")
        return path

    def _run(self, *argv):
        return run_required([BASH, *argv], 120,
            label="bash acceptance_run.sh " + " ".join(argv),
            env=self._env())

    def test_a_genuine_success_is_exit_zero(self):
        result = self._run(SCRIPT.as_posix(), "--help")
        self.assert_succeeded(result)
        self.assertEqual(decode_exit(result.returncode), ("exit", 0))

    def test_a_genuine_configuration_failure_refuses_with_two(self):
        result = self._run(SCRIPT.as_posix())
        self.assert_refused(result)
        self.assertEqual(decode_exit(result.returncode), ("exit", 2))
        self.assertIn("error:", result.stderr)
        self.assertIn("--ssh-host", result.stderr)

    def test_a_signal_terminated_script_is_a_signal_not_a_refusal(self):
        path = self._probe("kill -TERM $$\nsleep 5")
        result = self._run(path.as_posix())
        expected = acceptable_exit_codes("SIGTERM")
        self.assertIn(result.returncode, expected,
                      f"expected a SIGTERM death {sorted(expected)}, "
                      f"observed rc={result.returncode}")
        self.assertEqual(decode_exit(result.returncode),
                         ("signal", signal.SIGTERM))
        # The refusal assertion must never absorb a signal death.
        self.assertNotIn(result.returncode, acceptable_exit_codes(2))

    def test_a_hard_killed_script_is_a_signal_not_an_exit(self):
        if THIS_PLATFORM == PLATFORM_WINDOWS:
            self.skipTest(HARD_KILL_SKIP_REASON)
        path = self._probe("printf 'READY\\n'\nexec sleep 30")
        proc = subprocess.Popen([BASH, path.as_posix()],
                                stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=self._env())
        try:
            self.assertEqual(proc.stdout.readline().strip(), b"READY")
            proc.kill()
            code = proc.wait(timeout=60)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=60)
            proc.stdout.close()
            proc.stderr.close()
        self.assertEqual(code, -signal.SIGKILL)
        self.assertEqual(decode_exit(code), ("signal", signal.SIGKILL))


class FailClosedTests(ExitContractAssertions, unittest.TestCase):
    def _run_with_missing(self, omitted_flag):
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = Path(tmp) / "bin"
            sandbox.mkdir()
            marker = Path(tmp) / "external-tool-called"
            for tool in ("ssh", "VBoxManage"):
                stub = sandbox / tool
                stub.write_text(
                    "#!/bin/sh\nprintf '%s\\n' \"$0\" >> '" + marker.as_posix()
                    + "'\nexit 99\n", encoding="utf-8", newline="\n")
                stub.chmod(0o755)
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith("CANOPY_")}
            env["HOME"] = tmp
            env["PATH"] = str(sandbox)
            argv = [BASH, SCRIPT.as_posix()]
            for flag, _env, value in REQUIRED:
                if flag != omitted_flag:
                    argv += [flag, value]
            result = run_required(argv, 30, env=env,
                label="bash acceptance_run.sh (missing flag)")
            self.assert_refused(result)
            self.assertIn("missing", result.stderr.lower())
            self.assertIn(omitted_flag, result.stderr)
            self.assertFalse(marker.exists(),
                             "external tool ran before validation finished")

    def test_help_exits_zero_without_any_settings(self):
        if BASH is None:
            self.skipTest("bash is not available")
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("CANOPY_")}
        result = run_required([BASH, SCRIPT.as_posix(), "--help"], 30, env=env,
            label="bash acceptance_run.sh --help")
        self.assert_succeeded(result)
        self.assertIn("--ssh-host", result.stdout)
        self.assertIn("--verify", result.stdout)



def _missing_test(flag):
    def test(self):
        if BASH is None:
            self.skipTest("bash is not available")
        self._run_with_missing(flag)
    return test


for _flag in [row[0] for row in REQUIRED]:
    setattr(FailClosedTests,
            "test_missing_" + _flag.lstrip("-").replace("-", "_"),
            _missing_test(_flag))




if __name__ == "__main__":
    unittest.main()
