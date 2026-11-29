"""Regression tests for Classic CLI option validation (non-visual, deterministic).

The compiled Classic binary used to ignore unknown or malformed options and
enter its GUI event loop, so bounded launches timed out instead of reporting a
diagnostic.  These tests exercise the real C++ validator through a compiled
C++17 harness, check that main.cpp wires it in before any GUI work, and
optionally smoke-test a compiled binary named by ``CANOPY_CLASSIC_BINARY``.

No artwork, QML, wallpaper, dock geometry or visual constant is touched.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
HEADER = CLASSIC / "cli_argument_validation.h"
MAIN = CLASSIC / "main.cpp"

VALUE_OPTIONS = frozenset({
    "--approved-art-dir",
    "--owner-icons-preview",
    "--landscape-wallpaper",
    "--terminal-refinement",
    "--export-five-production-icons",
    "--window-activation-snapshot",
    "--launcher-catalog",
    "--self-test-size",
    "--self-test-screenshot",
    "--self-test-launcher-screenshot",
})

HARNESS = r"""
#include "cli_argument_validation.h"
#include <iostream>
#include <string>
#include <vector>

int main(int argc, char *argv[]) {
    std::vector<std::string> args;
    for (int i = 1; i < argc; ++i)
        args.emplace_back(argv[i]);
    const canopy_classic_cli::ValidationResult result =
        canopy_classic_cli::validateArguments(args);
    std::cout << "ok=" << (result.ok ? 1 : 0)
              << " help=" << (result.help ? 1 : 0)
              << " error=" << result.error << "\n";
    if (result.help)
        std::cout << canopy_classic_cli::usage() << "\n";
    return result.ok ? 0 : 2;
}
"""


def _compiler():
    """Return a usable C++17 compiler path, or None on hosts without one."""
    for name in ("CXX", "CC"):
        explicit = os.environ.get(name)
        if explicit and shutil.which(explicit):
            return shutil.which(explicit)
    for candidate in ("g++", "clang++", "c++"):
        found = shutil.which(candidate)
        if found:
            return found
    for candidate in ("C:/msys64/ucrt64/bin/g++.exe",
                      "C:/msys64/mingw64/bin/g++.exe"):
        if Path(candidate).is_file():
            return candidate
    return None


class CliValidatorSourceTests(unittest.TestCase):
    """Source wiring guards: these run on every host, with no compiler."""

    def test_validator_header_exists(self):
        self.assertTrue(
            HEADER.is_file(),
            "missing prototype/classic/cli_argument_validation.h; "
            "invalid CLI options are silently ignored")

    def test_main_validates_qt_filtered_arguments_before_gui_work(self):
        text = MAIN.read_text(encoding="utf-8")
        self.assertIn('#include "cli_argument_validation.h"', text)
        for marker in ("validateArguments(cliArgs)", "CANOPY_CLI_INVALID_OPTIONS:",
                       "QCoreApplication::arguments()", "return 2"):
            self.assertTrue(marker in text,
                            "missing CLI wiring marker: " + marker)
        call = text.index("validateArguments(cliArgs)")
        self.assertLess(call, text.index("QGuiApplication::setApplicationDisplayName"))
        self.assertLess(call, text.index("QQmlApplicationEngine engine;"))

    def test_all_declared_options_are_in_the_validator_allowlist(self):
        if not HEADER.is_file():
            self.skipTest("validator header absent; see test_validator_header_exists")
        main_text = MAIN.read_text(encoding="utf-8")
        header_text = HEADER.read_text(encoding="utf-8")
        declared = set(re.findall(r'"(--[A-Za-z0-9][A-Za-z0-9_-]*)"', main_text))
        declared.discard("--help")
        self.assertTrue(declared, "no Classic options found in main.cpp")
        for option in sorted(declared):
            self.assertIn('"' + option + '"', header_text,
                          "declared option missing from CLI allowlist: " + option)
        for option in sorted(VALUE_OPTIONS):
            self.assertIn('"' + option + '"', header_text,
                          "value-taking option missing from CLI allowlist: " + option)


@unittest.skipUnless(_compiler(), "no C++17 compiler available on this host")
class CliValidatorRuntimeTests(unittest.TestCase):
    """Execute the real C++ validator, not a Python reimplementation."""

    @classmethod
    def setUpClass(cls):
        if not HEADER.is_file():
            raise unittest.SkipTest(
                "validator header absent; see test_validator_header_exists")
        cls.tmp = tempfile.TemporaryDirectory(prefix="canopy-cli-validation-")
        cls.dir = Path(cls.tmp.name)
        source = cls.dir / "harness.cpp"
        source.write_text(HARNESS, encoding="utf-8")
        binary = cls.dir / ("harness.exe" if os.name == "nt" else "harness")
        command = [_compiler(), "-std=c++17", "-I" + str(CLASSIC),
                   str(source), "-o", str(binary)]
        compiled = subprocess.run(command, capture_output=True, text=True)
        if compiled.returncode != 0:
            raise AssertionError("C++ CLI validator harness failed to compile: "
                                 + compiled.stderr.strip())
        cls.binary = str(binary)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "tmp"):
            cls.tmp.cleanup()

    def _run(self, *args):
        return subprocess.run([self.binary, *args], capture_output=True,
                              text=True, timeout=10)

    def _summary(self, completed):
        match = re.match(r"^ok=(\d+) help=(\d+) error=(.*)$",
                         completed.stdout.strip().splitlines()[0])
        assert match is not None, "unexpected harness output: " + repr(completed.stdout[:200])
        return {"ok": match.group(1), "help": match.group(2),
                "error": match.group(3)}

    def test_unknown_option_is_rejected_with_stable_marker(self):
        result = self._run("--totally-invalid-option")
        self.assertEqual(result.returncode, 2)
        summary = self._summary(result)
        self.assertEqual(summary["ok"], "0")
        self.assertEqual(summary["help"], "0")
        self.assertEqual(summary["error"],
                         "CANOPY_CLI_UNKNOWN_OPTION: --totally-invalid-option")

    def test_malformed_equals_form_is_rejected_as_unknown(self):
        result = self._run("--self-test-size=1200x750")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self._summary(result)["error"],
                         "CANOPY_CLI_UNKNOWN_OPTION: --self-test-size=1200x750")

    def test_missing_value_is_rejected_without_entering_gui(self):
        for option in ("--self-test-size", "--window-activation-snapshot"):
            with self.subTest(option=option):
                result = self._run(option)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(self._summary(result)["error"],
                                 "CANOPY_CLI_MISSING_VALUE: " + option)

    def test_duplicate_value_option_is_rejected(self):
        result = self._run("--self-test-size", "1200x750",
                           "--self-test-size", "760x500")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self._summary(result)["error"],
                         "CANOPY_CLI_DUPLICATE_OPTION: --self-test-size")

    def test_duplicate_flag_is_rejected(self):
        result = self._run("--self-test-approved", "--self-test-approved")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self._summary(result)["error"],
                         "CANOPY_CLI_DUPLICATE_OPTION: --self-test-approved")

    def test_unexpected_positional_argument_is_rejected(self):
        result = self._run("stray-file.png")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self._summary(result)["error"],
                         "CANOPY_CLI_UNEXPECTED_POSITIONAL_ARGUMENT: stray-file.png")

    def test_no_arguments_control_is_accepted(self):
        result = self._run()
        self.assertEqual(result.returncode, 0)
        summary = self._summary(result)
        self.assertEqual(summary["ok"], "1")
        self.assertEqual(summary["help"], "0")
        self.assertEqual(summary["error"], "")

    def test_help_control_exits_zero_with_usage(self):
        result = self._run("--help")
        self.assertEqual(result.returncode, 0)
        summary = self._summary(result)
        self.assertEqual(summary["ok"], "1")
        self.assertEqual(summary["help"], "1")
        self.assertIn("Usage:", result.stdout)
        self.assertIn("--help", result.stdout)

    def test_every_declared_option_remains_accepted(self):
        main_text = MAIN.read_text(encoding="utf-8")
        options = sorted(set(re.findall(r'"(--[A-Za-z0-9][A-Za-z0-9_-]*)"',
                                        main_text)))
        args = []
        for option in options:
            args.append(option)
            if option in VALUE_OPTIONS:
                args.append("/tmp/canopy-cli-fixture-value")
        result = self._run(*args)
        self.assertEqual(result.returncode, 0,
                         "a legitimate Classic option was rejected: "
                         + self._summary(result)["error"])


class CompiledBinaryCliTests(unittest.TestCase):
    """Process-level proof when a real compiled binary is supplied."""

    @classmethod
    def setUpClass(cls):
        cls.binary = os.environ.get("CANOPY_CLASSIC_BINARY", "")
        if not cls.binary:
            raise unittest.SkipTest(
                "set CANOPY_CLASSIC_BINARY to a compiled Classic binary "
                "for process-level invalid-option launches")

    def _launch(self, *args):
        env = dict(os.environ)
        env["QT_QPA_PLATFORM"] = "offscreen"
        return subprocess.run([self.binary, *args], capture_output=True,
                              text=True, timeout=5, env=env)

    def test_invalid_options_exit_nonzero_with_diagnostic(self):
        for args in (("--totally-invalid-option",),
                     ("--self-test-size=1200x750",),
                     ("--self-test-size",)):
            with self.subTest(args=args):
                result = self._launch(*args)
                self.assertEqual(result.returncode, 2,
                                 "invalid option did not exit promptly; stderr="
                                 + result.stderr[-300:])
                self.assertIn("CANOPY_CLI_INVALID_OPTIONS:", result.stderr)
                self.assertIn("CANOPY_CLI_", result.stderr)

    def test_valid_control_exits_cleanly(self):
        result = self._launch("--self-test-system-apps-capability")
        self.assertEqual(result.returncode, 0, result.stderr[-300:])

    def test_help_control_exits_cleanly(self):
        result = self._launch("--help")
        self.assertEqual(result.returncode, 0, result.stderr[-300:])
        self.assertIn("Usage:", result.stdout)


if __name__ == "__main__":
    unittest.main()
