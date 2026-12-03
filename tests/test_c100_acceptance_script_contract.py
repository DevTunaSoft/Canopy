"""Contract tests for tools/qa/capture_classic_acceptance.sh.

These tests never touch a VM. They parse the script, run `bash -n`, and invoke
only its argument validation in a sanitised environment whose PATH holds ssh
and VBoxManage stubs. A missing setting must exit before either stub is called.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "qa" / "capture_classic_acceptance.sh"
HOWTO = ROOT / "docs" / "evidence" / "ACCEPTANCE_HOWTO.md"
BASH = shutil.which("bash")

REQUIRED = (
    ("--ssh-host", "CANOPY_SSH_HOST", "127.0.0.1"),
    ("--ssh-port", "CANOPY_SSH_PORT", "2223"),
    ("--ssh-key", "CANOPY_SSH_KEY", "/home/canopy/.ssh/id_ed25519"),
    ("--vboxmanage", "CANOPY_VBOXMANAGE", "VBoxManage"),
    ("--vm-name", "CANOPY_VM_NAME", "Canopy-Test-Plasma6"),
    ("--out-dir", "CANOPY_OUT_DIR", "/tmp/canopy-acceptance-out"),
    ("--workdir", "CANOPY_GUEST_WORKDIR", "/home/canopy/canopy-native"),
)
EXPECTED_STATES = 8


def _script_text():
    return SCRIPT.read_text(encoding="utf-8")


def _states():
    block = re.search(r"^STATES=\(\n(.*?)^\)$", _script_text(), re.S | re.M)
    if block is None:
        raise AssertionError("STATES array not found")
    return re.findall(
        r'^"([0-9]{2}-[a-z0-9-]+)\|([^"|]+)"$', block.group(1), re.M)


class ScriptContractTests(unittest.TestCase):
    def test_bash_syntax_is_valid(self):
        if BASH is None:
            self.skipTest("bash is not available")
        result = subprocess.run(
            [BASH, "-n", SCRIPT.as_posix()],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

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


class FailClosedTests(unittest.TestCase):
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
            result = subprocess.run(
                argv, capture_output=True, text=True, timeout=30, env=env)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("missing", result.stderr.lower())
            self.assertIn(omitted_flag, result.stderr)
            self.assertFalse(marker.exists(),
                             "external tool ran before validation finished")

    def test_help_exits_zero_without_any_settings(self):
        if BASH is None:
            self.skipTest("bash is not available")
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("CANOPY_")}
        result = subprocess.run(
            [BASH, SCRIPT.as_posix(), "--help"],
            capture_output=True, text=True, timeout=30, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--ssh-host", result.stdout)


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
