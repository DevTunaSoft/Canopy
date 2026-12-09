"""Portability contract for the Classic launcher-apps Qt probe.

``test_classic_launcher_apps`` compiles a C++ probe.  When the host simply has
no toolchain that must be a named skip, not an error that hides a real build
regression.  This module proves the classification with fake environment trees
and proves how ``unittest`` reports each outcome.

Nothing here compiles Qt or touches a guest, display, real XDG directory or
network; the fakes are ordinary files in temporary directories.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.test_classic_launcher_apps import (
    TOOLCHAIN_FAILURE_REASONS,
    TOOLCHAIN_REASONS,
    TOOLCHAIN_SKIP_REASONS,
    ToolchainStatus,
    classify_toolchain,
    require_toolchain,
)

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT, PROBE_MODULE = Path(__file__).resolve().parents[1], "tests.test_classic_launcher_apps"


def _completed(command, returncode, stdout=b""):
    return subprocess.CompletedProcess(command, returncode, stdout, b"")


class FakeRunner:
    """Answer compiler and qmake calls from a fake tree without executing it."""

    def __init__(self, compiler_rc=0, syntax_rc=None, queries=None):
        self.compiler_rc, self.syntax_rc, self.queries, self.calls, self.sources = (
            compiler_rc,
            compiler_rc if syntax_rc is None else syntax_rc,
            dict(queries or {}),
            [],
            [],
        )

    def __call__(self, command, **kwargs):
        command = [str(part) for part in command]
        self.calls.append(command)
        name = Path(command[0]).name.lower()
        if name.startswith("g++"):
            if "-fsyntax-only" in command:
                return _completed(command, self.syntax_rc)
            for part in command[1:]:
                if part.endswith(".cpp"):
                    self.sources.append(
                        Path(part).read_text(encoding="utf-8"))
                    break
            return _completed(command, self.compiler_rc)
        if name.startswith("qmake"):
            flag = command[-1]
            return _completed(command, 0,
                              self.queries.get(flag, "").encode("utf-8"))
        return _completed(command, 1, b"unexpected tool")


class FakeTree:
    """A throwaway toolchain tree whose presence is controlled by the test."""

    def __init__(self, root):
        self.root = Path(root)
        self.bin = self.root / "bin"
        self.bin.mkdir(parents=True, exist_ok=True)
        self.qt = self.root / "qt"
        self.includes, self.libs, self.qt_bin = (
            self.qt / "include",
            self.qt / "lib",
            self.qt / "bin",
        )

    @staticmethod
    def _tool(directory, name):
        directory.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            path = directory / (name + ".bat")
            path.write_text("@exit /b 0\r\n", encoding="utf-8")
        else:
            path = directory / name
            path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            path.chmod(0o755)
        return path

    def compiler(self):
        return self._tool(self.bin, "g++")

    def qmake(self):
        return self._tool(self.bin, "qmake6")

    def moc(self):
        self.qt_bin.mkdir(parents=True, exist_ok=True)
        path = self.qt_bin / ("moc.exe" if os.name == "nt" else "moc")
        path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        if os.name != "nt":
            path.chmod(0o755)
        return path

    def headers(self):
        core = self.includes / "QtCore"
        core.mkdir(parents=True, exist_ok=True)
        (core / "QCoreApplication").write_text("// fixture\n",
                                               encoding="utf-8")
        self.libs.mkdir(parents=True, exist_ok=True)
        self.qt_bin.mkdir(parents=True, exist_ok=True)

    def queries(self):
        return {
            "QT_INSTALL_HEADERS": str(self.includes),
            "QT_INSTALL_LIBS": str(self.libs),
            "QT_HOST_LIBEXECS": str(self.qt_bin),
            "QT_INSTALL_LIBEXECS": str(self.qt_bin),
            "QT_HOST_BINS": str(self.qt_bin),
            "QT_INSTALL_BINS": str(self.qt_bin),
        }

    def environ(self):
        return {"PATH": str(self.bin)}

    def classify(self, runner):
        return classify_toolchain(environ=self.environ(), runner=runner,
                                  which=shutil.which, timeout=5)


def _status(reason, detail="fixture"):
    return ToolchainStatus("g++", None, None, None, reason, detail)


def _run_case(setup):
    executed = []

    class Case(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            setup()

        def test_body(self):
            executed.append(True)

    result = unittest.TestResult()
    unittest.TestSuite([Case("test_body")]).run(result)
    return result, executed


class ToolchainClassificationTests(unittest.TestCase):
    def test_reason_vocabulary_is_the_four_named_outcomes(self):
        self.assertEqual(set(TOOLCHAIN_REASONS),
                         {"no-compiler", "compiler-failed",
                          "no-qt-headers", "no-moc"})
        self.assertEqual(set(TOOLCHAIN_SKIP_REASONS),
                         {"no-compiler", "no-qt-headers", "no-moc"})
        self.assertEqual(set(TOOLCHAIN_FAILURE_REASONS),
                         {"compiler-failed"})

    def test_absent_compiler_is_classified_without_running_anything(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree, runner = FakeTree(tmp), FakeRunner()
            status = tree.classify(runner)
        self.assertEqual(status.reason, "no-compiler")
        self.assertIsNone(status.gpp)
        self.assertIn(status.reason, TOOLCHAIN_SKIP_REASONS)
        self.assertEqual(runner.calls, [])

    def test_broken_compiler_is_classified_compiler_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            compiler, runner = tree.compiler(), FakeRunner(compiler_rc=1)
            status = tree.classify(runner)
        self.assertEqual(status.reason, "compiler-failed")
        self.assertEqual(Path(status.gpp), compiler)
        self.assertFalse(status.usable)
        self.assertIn(status.reason, TOOLCHAIN_FAILURE_REASONS)
        self.assertTrue(runner.calls)
        self.assertFalse(any("qmake" in call[0] for call in runner.calls))

    def test_missing_qmake_is_classified_no_qt_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            tree.compiler()
            runner = FakeRunner()
            status = tree.classify(runner)
        self.assertEqual(status.reason, "no-qt-headers")
        self.assertEqual(status.reason in TOOLCHAIN_SKIP_REASONS, True)
        self.assertIsNone(status.moc)
        self.assertNotEqual(status.reason, "no-moc")

    def test_unreported_qt_directories_are_classified_no_qt_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            tree.compiler()
            tree.qmake()
            runner = FakeRunner(queries={})
            status = tree.classify(runner)
        self.assertEqual(status.reason, "no-qt-headers")
        self.assertIn("usable Qt", status.detail)
        self.assertIsNone(status.moc)

    def test_headers_rejected_by_the_compiler_are_classified_no_qt_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            tree.compiler()
            tree.qmake()
            tree.headers()
            runner = FakeRunner(compiler_rc=0, syntax_rc=1,
                                queries=tree.queries())
            status = tree.classify(runner)
        self.assertEqual(status.reason, "no-qt-headers")
        self.assertIn("rejected", status.detail)
        syntax_calls = [call for call in runner.calls
                        if "-fsyntax-only" in call]
        self.assertEqual(len(syntax_calls), 1)
        self.assertIn(str(tree.includes), " ".join(syntax_calls[0]))

    def test_missing_moc_is_classified_no_moc(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            tree.compiler()
            tree.qmake()
            tree.headers()
            status = tree.classify(FakeRunner(queries=tree.queries()))
        self.assertEqual(status.reason, "no-moc")
        self.assertIn(status.reason, TOOLCHAIN_SKIP_REASONS)
        self.assertIsNone(status.moc)
        self.assertEqual(status.includes, str(tree.includes))
        self.assertEqual(status.libs, str(tree.libs))

    def test_working_toolchain_is_classified_usable(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            tree.compiler()
            tree.qmake()
            tree.headers()
            moc, status = tree.moc(), tree.classify(FakeRunner(queries=tree.queries()))
        self.assertIsNone(status.reason)
        self.assertTrue(status.usable)
        self.assertEqual(status.moc, str(moc))
        self.assertEqual(status.includes, str(tree.includes))
        self.assertEqual(status.libs, str(tree.libs))

    def test_classification_asks_the_compiler_with_a_two_line_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            tree.compiler()
            tree.qmake()
            tree.headers()
            tree.moc()
            runner = FakeRunner(queries=tree.queries())
            tree.classify(runner)
        self.assertTrue(runner.sources)
        lines = [line for line in runner.sources[0].splitlines() if line]
        self.assertEqual(len(lines), 2)
        self.assertIn("int main()", lines[0])
        self.assertIn("return 0;", lines[1])

    def test_skip_reasons_raise_skiptest_with_the_named_reason(self):
        for reason in TOOLCHAIN_SKIP_REASONS:
            with self.assertRaises(unittest.SkipTest) as caught:
                require_toolchain(_status(reason))
            self.assertIn(reason, str(caught.exception))
            self.assertIn("fixture", str(caught.exception))

    def test_compiler_failed_raises_error_not_skip(self):
        with self.assertRaises(RuntimeError) as caught:
            require_toolchain(_status("compiler-failed"))
        self.assertIn("compiler-failed", str(caught.exception))
        self.assertNotIsInstance(caught.exception, unittest.SkipTest)

    def test_usable_status_passes_through_unchanged(self):
        status = ToolchainStatus("g++", "moc", "include", "lib", None)
        self.assertIs(require_toolchain(status), status)

    def test_skip_is_reported_as_skipped_and_the_body_does_not_run(self):
        result, executed = _run_case(
            lambda: require_toolchain(_status("no-moc")))
        self.assertEqual(result.testsRun, 0)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.failures, [])
        self.assertEqual(len(result.skipped), 1)
        self.assertIn("no-moc", result.skipped[0][1])
        self.assertEqual(executed, [])
        self.assertTrue(result.wasSuccessful())

    def test_compiler_failure_is_an_error_and_the_body_does_not_run(self):
        result, executed = _run_case(
            lambda: require_toolchain(_status("compiler-failed")))
        self.assertEqual(result.skipped, [])
        self.assertEqual(len(result.errors), 1)
        self.assertIn("compiler-failed", result.errors[0][1])
        self.assertFalse(result.wasSuccessful())
        self.assertEqual(executed, [])

    def test_probe_failure_after_clean_classification_stays_an_error(self):
        def setup():
            require_toolchain(ToolchainStatus("g++", "moc", "include", "lib",
                                              None))
            raise RuntimeError("launcher_backend_probe compile failed rc=1")

        result, executed = _run_case(setup)
        self.assertEqual(result.skipped, [])
        self.assertEqual(len(result.errors), 1)
        self.assertIn("launcher_backend_probe", result.errors[0][1])
        self.assertFalse(result.wasSuccessful())
        self.assertEqual(executed, [])

    def test_actual_module_skips_when_no_compiler_is_configured(self):
        env = os.environ.copy()
        env.pop("CANOPY_QT_QMAKE", None)
        env["CANOPY_QT_GPP"] = str(ROOT / "no-such-compiler-20261204")
        result = run_required(
            [sys.executable, "-m", "unittest", "-v", PROBE_MODULE],
            120, cwd=str(ROOT), env=env, text=False,
            label="python -m unittest " + PROBE_MODULE)
        output = (result.stdout + result.stderr).decode("utf-8", "replace")
        self.assertEqual(result.returncode, 0, output[-4000:])
        self.assertIn("no-compiler", output)
        self.assertIn("skipped", output.lower())
        self.assertNotIn("ERROR", output)
        self.assertIn("OK (skipped=1)", output)

    def test_actual_module_errors_when_the_compiler_is_broken(self):
        env = os.environ.copy()
        env.pop("CANOPY_QT_QMAKE", None)
        env["CANOPY_QT_GPP"] = sys.executable
        result = run_required(
            [sys.executable, "-m", "unittest", "-v", PROBE_MODULE],
            120, cwd=str(ROOT), env=env, text=False,
            label="python -m unittest " + PROBE_MODULE)
        output = (result.stdout + result.stderr).decode("utf-8", "replace")
        self.assertNotEqual(result.returncode, 0, output[-4000:])
        self.assertIn("compiler-failed", output)
        self.assertIn("ERROR", output)
        self.assertIn("FAILED (errors=1)", output)


if __name__ == "__main__":
    unittest.main()
