"""Regression tests for Classic CLI option validation (non-visual, deterministic).

The compiled Classic binary used to ignore unknown or malformed options and
enter its GUI event loop, so bounded launches timed out instead of reporting a
diagnostic.  These tests exercise the real C++ validator through a compiled
C++17 harness, check that main.cpp wires it in before any GUI work, and
optionally smoke-test a compiled binary named by ``CANOPY_CLASSIC_BINARY``.

No artwork, QML, wallpaper, dock geometry or visual constant is touched.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
HEADER, MAIN = CLASSIC / "cli_argument_validation.h", CLASSIC / "main.cpp"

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
    "--self-test-settings-entrypoint",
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


COMPILE_BLOCKED_MARKER = "HARNESS_COMPILE_BLOCKED"
COMPILE_ATTEMPT_LIMIT = 2
COMPILE_TIMEOUT_SECONDS, DIAGNOSTICS_ENV, UCRT64_BIN, DIAGNOSTICS_FILENAME = (
    90,
    "CANOPY_CLI_COMPILE_DIAGNOSTICS_DIR",
    "C:/msys64/ucrt64/bin",
    "compile_diagnostics.json",
)


def _compile_environment():
    """Child environment with the real UCRT64 tool directory first on PATH.

    The default terminal PATH on this host can resolve ``g++`` through a stub
    whose ``cc1plus.exe`` cannot find ``libisl-23.dll``.  Put the UCRT64 bin
    directory first exactly once, preserving every other PATH entry.
    """
    env = dict(os.environ)
    if Path(UCRT64_BIN).is_dir():
        normalized = os.path.normcase(os.path.normpath(UCRT64_BIN))
        entries = [entry for entry in env.get("PATH", "").split(os.pathsep)
                   if entry and os.path.normcase(os.path.normpath(entry)) != normalized]
        env["PATH"] = os.pathsep.join([UCRT64_BIN] + entries)
    return env


def _diagnostics_directory(workspace):
    """Durable diagnostics root, or the private workspace when unset."""
    configured = os.environ.get(DIAGNOSTICS_ENV, "")
    return Path(configured) if configured else Path(workspace)


def _attempt_record(number, command, completed, workdir, env):
    """One self-contained compile record for the persisted diagnostics."""
    return {
        "attempt": number,
        "command": list(command),
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "path": env.get("PATH", ""),
        "workdir": str(workdir),
        "returncode": completed.returncode,
    }


def _write_diagnostics(directory, compiler, attempts, blocked=False):
    """Persist all compile attempts atomically; emit the blocked marker."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "compiler": compiler,
        "attempt_limit": COMPILE_ATTEMPT_LIMIT,
        "attempts": attempts,
        "blocked": blocked,
        "blocked_marker": COMPILE_BLOCKED_MARKER if blocked else None,
        "header": str(HEADER),
    }
    target = directory / DIAGNOSTICS_FILENAME
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8")
    temporary.replace(target)
    if blocked:
        last = attempts[-1] if attempts else {}
        (directory / (COMPILE_BLOCKED_MARKER + ".txt")).write_text(
            COMPILE_BLOCKED_MARKER + "\n"
            + "compiler=" + str(compiler) + "\n"
            + "attempts=" + str(len(attempts)) + "\n"
            + "returncode=" + str(last.get("returncode")) + "\n"
            + "workdir=" + str(last.get("workdir")) + "\n"
            + "stderr=" + str(last.get("stderr", "")).strip() + "\n",
            encoding="utf-8")
    return target


def _compile_harness(workspace, compiler, env, runner=subprocess.run,
                     diagnostics_dir=None):
    """Compile once, then retry once in a fresh bounded private directory.

    Returns ``(binary, attempts, diagnostics_path)``.  Diagnostics are
    rewritten after every attempt so a timeout still leaves a useful record.
    """
    workspace = Path(workspace)
    diagnostics_root = (Path(diagnostics_dir) if diagnostics_dir is not None
                        else _diagnostics_directory(workspace))
    target_name, attempts, binary, diagnostics = (
        "harness.exe" if os.name == "nt" else "harness",
        [],
        None,
        None,
    )
    for number in range(1, COMPILE_ATTEMPT_LIMIT + 1):
        workdir = (workspace if number == 1
                   else workspace / ("retry-private-%02d" % number))
        workdir.mkdir(parents=True, exist_ok=True)
        source = workdir / "harness.cpp"
        source.write_text(HARNESS, encoding="utf-8")
        target = workdir / target_name
        command = [compiler, "-std=c++17", "-I" + str(CLASSIC),
                   str(source), "-o", str(target)]
        completed = runner(command, cwd=str(workdir), env=env,
                           capture_output=True, text=True,
                           timeout=COMPILE_TIMEOUT_SECONDS)
        attempts.append(_attempt_record(number, command, completed, workdir, env))
        diagnostics = _write_diagnostics(diagnostics_root, compiler, attempts)
        if completed.returncode == 0 and target.is_file():
            binary = target
            break
    if binary is None:
        diagnostics = _write_diagnostics(diagnostics_root, compiler, attempts,
                                         blocked=True)
    return binary, attempts, diagnostics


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
        main_text, header_text = (
            MAIN.read_text(encoding="utf-8"),
            HEADER.read_text(encoding="utf-8"),
        )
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
        compiler, env, cls.tmp = (
            _compiler(),
            _compile_environment(),
            tempfile.TemporaryDirectory(prefix="canopy-cli-validation-"),
        )
        cls.dir = Path(cls.tmp.name)
        binary, attempts, diagnostics = _compile_harness(cls.dir, compiler, env)
        cls.compile_diagnostics, cls.compile_attempts = str(diagnostics), attempts
        if binary is None:
            raise AssertionError(
                COMPILE_BLOCKED_MARKER
                + ": C++ CLI validator harness failed to compile after "
                + str(len(attempts)) + " bounded private-dir attempts; "
                + "diagnostics=" + str(diagnostics))
        cls.binary = str(binary)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "tmp"):
            cls.tmp.cleanup()

    def _run(self, *args):
        # bounds: leaf harness - this child is the CLI validator harness compiled from HARNESS in
        # this module; that source parses argv and prints ok=/help=/error= with no
        # process-creation call, so it cannot spawn.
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


class CompileHarnessDiagnosticTests(unittest.TestCase):
    """Deterministic probes for the compile diagnostics contract.

    These use an injected runner, so they need neither a compiler nor the
    compiled Classic binary and run on every host.
    """

    def test_compile_environment_prepends_ucrt64_once(self):
        # Build every PATH entry with the host's own separator and a real
        # native directory.  A literal "C:/..." entry would be split into two
        # entries when os.pathsep is ":" on POSIX, testing the wrong contract.
        with tempfile.TemporaryDirectory(prefix="canopy-cli-path-probe-") as tmp:
            root = Path(tmp)
            tool_dir = root / "ucrt64" / "bin"
            tool_dir.mkdir(parents=True)
            absent_dir, first, second = (
                root / "not-present" / "bin",
                str(root / "first"),
                "/probe/second",
            )
            # A duplicate and a trailing-separator alias must collapse to one.
            probe_path = os.pathsep.join(
                [first, second, str(tool_dir) + os.sep, str(tool_dir)])

            with mock.patch.dict(os.environ, {"PATH": probe_path}), \
                    mock.patch.dict(globals(), {"UCRT64_BIN": str(tool_dir)}):
                env = _compile_environment()
                self.assertEqual(os.environ["PATH"], probe_path)
            self.assertEqual(env["PATH"].split(os.pathsep),
                             [str(tool_dir), first, second])
            self.assertIsNot(env, os.environ)

            with mock.patch.dict(os.environ, {"PATH": probe_path}), \
                    mock.patch.dict(globals(), {"UCRT64_BIN": str(absent_dir)}):
                unchanged = _compile_environment()
            self.assertEqual(unchanged["PATH"], probe_path)
            self.assertIsNot(unchanged, os.environ)

    def test_diagnostics_persist_command_output_path_cwd_and_returncode(self):
        completed = subprocess.CompletedProcess(["g++"], 7, "out text", "err text")
        record = _attempt_record(1, ["g++", "-c"], completed,
                                 Path("/probe/workdir"), {"PATH": "/probe/bin"})
        with tempfile.TemporaryDirectory(prefix="canopy-cli-diag-probe-") as tmp:
            path = Path(_write_diagnostics(tmp, "/probe/g++", [record]))
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertFalse((Path(tmp) / (COMPILE_BLOCKED_MARKER + ".txt")).exists())
        attempt = payload["attempts"][0]
        self.assertEqual(attempt["command"], ["g++", "-c"])
        self.assertEqual(attempt["stdout"], "out text")
        self.assertEqual(attempt["stderr"], "err text")
        self.assertEqual(attempt["path"], "/probe/bin")
        self.assertEqual(attempt["workdir"], str(Path("/probe/workdir")))
        self.assertEqual(attempt["returncode"], 7)
        self.assertFalse(payload["blocked"])

    def test_bounded_private_dir_retry_persists_blocked_marker(self):
        calls = []

        def failing_runner(command, **kwargs):
            calls.append(kwargs["cwd"])
            self.assertIn("-std=c++17", command)
            self.assertIn("-I" + str(CLASSIC), command)
            return subprocess.CompletedProcess(command, 3, "",
                                               "libisl-23.dll was not found")

        with tempfile.TemporaryDirectory(prefix="canopy-cli-retry-probe-") as tmp:
            workspace = Path(tmp)
            binary, attempts, diagnostics = _compile_harness(
                workspace, "/probe/g++", {"PATH": "/probe/bin"},
                runner=failing_runner, diagnostics_dir=workspace)
            payload, marker = (
                json.loads(Path(diagnostics).read_text(encoding="utf-8")),
                workspace / (COMPILE_BLOCKED_MARKER + ".txt"),
            )
            self.assertIsNone(binary)
            self.assertEqual(len(attempts), COMPILE_ATTEMPT_LIMIT)
            self.assertEqual(len(set(calls)), COMPILE_ATTEMPT_LIMIT)
            self.assertTrue(all(Path(cwd).is_dir() for cwd in calls))
            self.assertTrue(any("retry-private" in Path(cwd).name for cwd in calls))
            self.assertTrue(payload["blocked"])
            self.assertEqual(payload["blocked_marker"], COMPILE_BLOCKED_MARKER)
            self.assertTrue(marker.is_file())
            marker_text = marker.read_text(encoding="utf-8")
            self.assertIn(COMPILE_BLOCKED_MARKER, marker_text)
            self.assertIn("returncode=3", marker_text)
            for attempt in payload["attempts"]:
                self.assertEqual(attempt["path"], "/probe/bin")
                self.assertEqual(attempt["returncode"], 3)

    def test_successful_compile_does_not_mark_blocked(self):
        calls = []

        def retry_runner(command, **kwargs):
            calls.append(kwargs["cwd"])
            target = Path(command[command.index("-o") + 1])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("stub", encoding="utf-8")
            if len(calls) == 1:
                return subprocess.CompletedProcess(command, 1, "", "stale header")
            return subprocess.CompletedProcess(command, 0, "", "")

        with tempfile.TemporaryDirectory(prefix="canopy-cli-success-probe-") as tmp:
            workspace = Path(tmp)
            binary, attempts, diagnostics = _compile_harness(
                workspace, "/probe/g++", {"PATH": "/probe/bin"},
                runner=retry_runner, diagnostics_dir=workspace)
            payload = json.loads(Path(diagnostics).read_text(encoding="utf-8"))
            self.assertEqual(len(attempts), 2)
            self.assertEqual(binary.name, "harness.exe" if os.name == "nt" else "harness")
            self.assertFalse(payload["blocked"])
            self.assertFalse((workspace / (COMPILE_BLOCKED_MARKER + ".txt")).exists())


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
        # bounds: leaf harness - this child is the CLI validator harness compiled from HARNESS in
        # this module; that source parses argv and prints ok=/help=/error= with no
        # process-creation call, so it cannot spawn.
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
