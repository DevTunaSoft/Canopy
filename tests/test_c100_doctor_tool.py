"""Tests for ``tools/doctor.py``: rows, verdicts, schema, exit codes.

Every test runs against a fixture repository, a fake ``PATH`` built from
generated executables in a temporary directory, a fixture SSH key and a
fixture build-lock path.  The host's toolchain, ``PATH``, ``~/.ssh`` and VM are
never consulted, and the fixture repository contains a copy of the doctor so
its default repository root is the fixture.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Optional
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "doctor.py"

sys.path.insert(0, str(ROOT))

from tools import doctor  # noqa: E402  # type: ignore[import-not-found]
from tools.doctor import (  # noqa: E402  # type: ignore[import-not-found]
    CHECK_IDS,
    FAIL,
    OK,
    SCHEMA,
    UNKNOWN,
    VERDICTS,
    WARN,
    Probe,
    check_cmake,
    check_compiler,
    check_disk,
    check_elevated,
    check_git,
    check_lock,
    check_ninja,
    check_python,
    check_qt,
    check_rust,
    check_tree,
    check_vm,
    check_vm_key,
    required_qt_modules,
    run_checks,
)

RUNBOOK_ROWS = (
    "python", "git", "tree", "cmake", "ninja", "compiler", "qt", "rust",
    "disk", "lock", "vm-key", "vm", "elevated",
)

CMAKE_TEXT = """\
cmake_minimum_required(VERSION 3.21)
project(canopy_classic_spike VERSION 0.1 LANGUAGES CXX)
find_package(Qt6 6.4 REQUIRED COMPONENTS Quick QuickControls2)
find_package(Qt6 6.4 QUIET COMPONENTS Test)
qt_standard_project_setup()
"""

RUST_TOOLCHAIN = """\
[toolchain]
channel = "1.83.0"
components = ["clippy"]
"""


def _sh_quote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def command_stub(bindir: Path, name: str, responses: dict,
                 fallback: Optional[tuple] = None) -> Path:
    """Executable answering each exact argument string in ``responses``.

    A value is ``output`` or ``(output, exit_code)``; ``output`` is a string or
    a list of lines.  ``fallback`` answers everything else; without it the stub
    exits 127, like a missing capability.
    """
    pairs = []
    for args, payload in responses.items():
        lines, code = payload if isinstance(payload, tuple) else (payload, 0)
        if isinstance(lines, str):
            lines = lines.splitlines() if lines else []
        pairs.append((args, list(lines), int(code)))
    fallback_lines, fallback_code = (fallback or ([], 127))
    if isinstance(fallback_lines, str):
        fallback_lines = fallback_lines.splitlines() if fallback_lines else []
    fallback_lines = list(fallback_lines)

    if os.name == "nt":
        body = ["@echo off"]
        for index, (args, _lines, _code) in enumerate(pairs):
            body.append('if "%%*"=="%s" goto r%d' % (args, index))
        body.append("goto rfb")
        for index, (_args, lines, code) in enumerate(pairs):
            body.append(":r%d" % index)
            body.extend("echo %s" % line for line in lines)
            body.append("exit /b %d" % code)
        body.append(":rfb")
        body.extend("echo %s" % line for line in fallback_lines)
        body.append("exit /b %d" % fallback_code)
        path = bindir / (name + ".bat")
        path.write_text("\r\n".join(body) + "\r\n", encoding="utf-8")
        return path

    body = ["#!/bin/sh", 'case "$*" in']
    for args, lines, code in pairs:
        commands = "; ".join("echo %s" % _sh_quote(line) for line in lines) or "true"
        body.append("  %s) %s; exit %d ;;" % (_sh_quote(args), commands, code))
    commands = "; ".join("echo %s" % _sh_quote(line) for line in fallback_lines) or "true"
    body.append("  *) %s; exit %d ;;" % (commands, fallback_code))
    body.append("esac")
    path = bindir / name
    body.append("exit %d" % fallback_code)
    path.write_text("\n".join(body) + "\n", encoding="utf-8")
    path.chmod(0o755)
    return path


class Listener:
    """A local port that accepts and closes connections for the whole test."""

    def __init__(self):
        import threading

        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(64)
        self.port = self._sock.getsockname()[1]
        self._thread = threading.Thread(target=self._accept, daemon=True)
        self._thread.start()

    def _accept(self):
        while True:
            try:
                connection, _address = self._sock.accept()
            except OSError:
                return
            connection.close()

    def close(self):
        self._sock.close()


@contextlib.contextmanager
def unused_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        yield sock.getsockname()[1]


class Fixture:
    """Temporary repository, fake PATH, fake Qt prefix and fake SSH key."""

    def __init__(self, base: Path):
        self.base = base
        self.repo = base / "repo"
        self.bin = base / "bin"
        self.home = base / "home"
        self.qt = base / "qt"
        (self.repo / "prototype" / "classic").mkdir(parents=True)
        (self.repo / "rust").mkdir(parents=True)
        (self.repo / "tools").mkdir(parents=True)
        (self.home / ".ssh").mkdir(parents=True)
        self.bin.mkdir()
        (self.repo / "prototype" / "classic" / "CMakeLists.txt").write_text(
            CMAKE_TEXT, encoding="utf-8")
        (self.repo / "rust" / "rust-toolchain.toml").write_text(
            RUST_TOOLCHAIN, encoding="utf-8")
        shutil.copyfile(SCRIPT, self.repo / "tools" / "doctor.py")
        self.doctor = self.repo / "tools" / "doctor.py"
        self.key = self.home / ".ssh" / "canopy_plasma6_ed25519"
        self.key.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nfixture\n", encoding="utf-8")
        if os.name == "posix":
            self.key.chmod(0o600)
        self.lock = self.home / "scratch" / "build.lock"
        for module in ("Quick", "QuickControls2"):
            folder = self.qt / "lib" / "cmake" / ("Qt6" + module)
            folder.mkdir(parents=True)
            (folder / ("Qt6%sConfig.cmake" % module)).write_text("# fixture\n", encoding="utf-8")

    def tool_chain(self, compiler=True, cmake: Optional[str] = "3.28.3", ninja=True):
        if compiler:
            command_stub(self.bin, "g++", {"--version": "g++ (GCC) 13.2.0"})
        if cmake:
            command_stub(self.bin, "cmake", {"--version": "cmake version %s" % cmake})
        if ninja:
            command_stub(self.bin, "ninja", {"--version": "1.11.1"})

    def git(self, root=None, status=""):
        command_stub(self.bin, "git", {
            "--version": "git version 2.45.2",
            "rev-parse --show-toplevel": str(root if root is not None else self.repo),
            "status --porcelain": status,
        })

    def qt_probe(self, prefix=None):
        command_stub(self.bin, "qmake6", {
            "-query QT_INSTALL_PREFIX": str(prefix if prefix is not None else self.qt),
            "-query QT_INSTALL_LIBS": str((prefix if prefix is not None else self.qt) / "lib"),
            "-query QT_VERSION": "6.10.2",
        })

    def rustc(self, version="1.83.0"):
        command_stub(self.bin, "rustc", {"--version": "rustc %s (abc123 2024-11-26)" % version})

    def vbox(self, registered=True, listing_exit=0):
        names = ('"Canopy-Test-Plasma6" {3aecd840-4dd6-4481-913f-64a289da406d}'
                 if registered else '"Other-VM" {00000000-0000-0000-0000-000000000000}')
        command_stub(self.bin, "VBoxManage", {
            "--version": "7.2.22r175245",
            "list vms": (names, listing_exit),
        })

    def shell(self, elevated=True):
        command_stub(self.bin, "powershell", {}, fallback=("True" if elevated else "False", 0))

    def env(self, path=None, unset=(), **overrides):
        env = {key: value for key, value in os.environ.items() if not key.startswith("CANOPY_")}
        env["PATH"] = str(self.bin) if path is None else path
        env["HOME"] = str(self.home)
        env["USERPROFILE"] = str(self.home)
        env["CANOPY_SSH_KEY"] = str(self.key)
        env["CANOPY_BUILD_LOCK"] = str(self.lock)
        for key in unset:
            env.pop(key, None)
        env.update({key: str(value) for key, value in overrides.items()})
        return env

    def run(self, *args, path=None, env=None, timeout=120):
        command = [sys.executable, str(self.doctor), *args]
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            cwd=str(self.repo),
            env=env if env is not None else self.env(path=path),
            timeout=timeout,
        )


@contextlib.contextmanager
def fake_environment(fixture: Fixture, **overrides):
    """Apply the fixture environment to this process for a direct check call."""
    with mock.patch.dict(os.environ, fixture.env(**overrides), clear=True):
        yield


class DoctorTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="canopy_doctor_")
        self.addCleanup(self._tmp.cleanup)
        self.fx = Fixture(Path(self._tmp.name))

    def run_json(self, *args, **kwargs):
        proc = self.fx.run("--json", *args, **kwargs)
        self.assertTrue(proc.stdout.strip(), "no JSON on stdout; stderr=%r" % proc.stderr)
        return proc, json.loads(proc.stdout)

    def entry(self, doc, check_id):
        for item in doc["checks"]:
            if item["id"] == check_id:
                return item
        self.fail("check %r missing from document" % check_id)

    def verdict(self, doc, check_id):
        return self.entry(doc, check_id)["verdict"]

    def happy_host(self):
        self.fx.tool_chain()
        self.fx.git()
        self.fx.qt_probe()
        self.fx.rustc()
        self.fx.vbox()
        if os.name == "nt":
            self.fx.shell()


class ContractTests(unittest.TestCase):
    def test_rows_are_the_runbook_rows_in_order(self):
        self.assertEqual(CHECK_IDS, RUNBOOK_ROWS)
        self.assertEqual(len(set(CHECK_IDS)), len(CHECK_IDS))

    def test_every_row_has_a_title(self):
        for check_id in CHECK_IDS:
            self.assertTrue(doctor.TITLES[check_id].strip())


class PythonRowTests(unittest.TestCase):
    def test_current_interpreter_is_ok_or_pip_warn(self):
        result = check_python()
        self.assertIn(result.verdict, (OK, WARN))
        self.assertIn("Python", result.detail)
        self.assertEqual(result.command[0], sys.executable)

    def test_old_interpreter_fails(self):
        result = check_python(version_info=(3, 8, 10))
        self.assertEqual(result.verdict, FAIL)
        self.assertIn("older than 3.10", result.detail)

    def test_interpreter_below_ci_warns(self):
        result = check_python(version_info=(3, 10, 4), pip_probe=Probe((), 0, "", ""))
        self.assertEqual(result.verdict, WARN)
        self.assertIn("below the 3.12", result.detail)

    def test_foreign_pip_warns(self):
        pip = Probe(("pip",), 0, "pip 24.0 from /x (python 3.11)", "")
        result = check_python(version_info=(3, 12, 4), pip_probe=pip)
        self.assertEqual(result.verdict, WARN)
        self.assertIn("pip belongs to python 3.11", result.detail)

    def test_missing_pip_warns(self):
        pip = Probe(("pip",), 1, "", "No module named pip")
        result = check_python(version_info=(3, 12, 4), pip_probe=pip)
        self.assertEqual(result.verdict, WARN)
        self.assertIn("no pip", result.detail)


class GitRowTests(DoctorTestCase):
    def test_matching_worktree_is_ok(self):
        self.fx.git()
        with fake_environment(self.fx):
            result = check_git(self.fx.repo)
        self.assertEqual(result.verdict, OK)
        self.assertIn("worktree root", result.detail)

    def test_different_root_warns(self):
        self.fx.git(root=self.fx.base / "other")
        with fake_environment(self.fx):
            result = check_git(self.fx.repo)
        self.assertEqual(result.verdict, WARN)
        self.assertIn("not", result.detail)

    def test_missing_git_fails(self):
        with fake_environment(self.fx):
            result = check_git(self.fx.repo)
        self.assertEqual(result.verdict, FAIL)
        self.assertIn("SHA", result.detail)

    def test_not_a_worktree_fails(self):
        command_stub(self.fx.bin, "git", {
            "--version": "git version 2.45.2",
            "rev-parse --show-toplevel": ("fatal: not a git repository", 128),
        })
        with fake_environment(self.fx):
            result = check_git(self.fx.repo)
        self.assertEqual(result.verdict, FAIL)
        self.assertIn("not a git worktree", result.detail)


class TreeRowTests(DoctorTestCase):
    def test_clean_tree_is_ok(self):
        self.fx.git()
        with fake_environment(self.fx):
            result = check_tree(self.fx.repo)
        self.assertEqual(result.verdict, OK)
        self.assertIn("clean", result.detail)

    def test_dirty_tree_warns_with_paths(self):
        self.fx.git(status="?? scratch/run.log\n M tools/doctor.py")
        with fake_environment(self.fx):
            result = check_tree(self.fx.repo)
        self.assertEqual(result.verdict, WARN)
        self.assertIn("scratch/run.log", result.detail)
        self.assertIn("2 uncommitted", result.detail)

    def test_missing_git_is_unknown(self):
        with fake_environment(self.fx):
            result = check_tree(self.fx.repo)
        self.assertEqual(result.verdict, UNKNOWN)


class ToolchainRowTests(DoctorTestCase):
    def test_compiler_ok_records_command(self):
        self.fx.tool_chain()
        with fake_environment(self.fx):
            result = check_compiler()
        self.assertEqual(result.verdict, OK)
        self.assertIn("--version", result.command)
        self.assertTrue(os.path.basename(result.command[0]).lower().startswith("g++"))

    def test_compiler_missing_fails(self):
        with fake_environment(self.fx):
            result = check_compiler()
        self.assertEqual(result.verdict, FAIL)
        self.assertIn("skipped", result.detail)

    def test_compiler_nonzero_fails(self):
        command_stub(self.fx.bin, "g++", {"--version": ("broken", 1)})
        with fake_environment(self.fx):
            result = check_compiler()
        self.assertEqual(result.verdict, FAIL)
        self.assertIn("exited 1", result.detail)

    def test_compiler_outside_ucrt64_warns(self):
        self.fx.tool_chain()
        with fake_environment(self.fx, CANOPY_UCRT64_BIN=self.fx.base / "ucrt64"):
            result = check_compiler()
        self.assertEqual(result.verdict, WARN)
        self.assertIn("CANOPY_UCRT64_BIN", result.detail)

    def test_cmake_missing_fails(self):
        self.fx.tool_chain(cmake=None)
        with fake_environment(self.fx):
            result = check_cmake()
        self.assertEqual(result.verdict, FAIL)

    def test_cmake_below_floor_fails(self):
        self.fx.tool_chain(cmake="3.16.3")
        with fake_environment(self.fx):
            result = check_cmake()
        self.assertEqual(result.verdict, FAIL)
        self.assertIn("3.21", result.detail)

    def test_cmake_unparseable_is_unknown(self):
        self.fx.tool_chain(cmake="not-a-version")
        with fake_environment(self.fx):
            result = check_cmake()
        self.assertEqual(result.verdict, UNKNOWN)

    def test_ninja_missing_warns(self):
        self.fx.tool_chain(ninja=False)
        with fake_environment(self.fx):
            result = check_ninja()
        self.assertEqual(result.verdict, WARN)

    def test_ninja_present_is_ok(self):
        self.fx.tool_chain()
        with fake_environment(self.fx):
            result = check_ninja()
        self.assertEqual(result.verdict, OK)


class QtRowTests(DoctorTestCase):
    def test_required_modules_are_quick_and_controls(self):
        self.assertEqual(required_qt_modules(self.fx.repo), ["Quick", "QuickControls2"])

    def test_modules_present_is_ok(self):
        self.fx.qt_probe()
        with fake_environment(self.fx):
            result = check_qt(self.fx.repo)
        self.assertEqual(result.verdict, OK)
        self.assertIn("6.10.2", result.detail)

    def test_missing_required_module_warns(self):
        self.fx.qt_probe()
        (self.fx.qt / "lib" / "cmake" / "Qt6Quick" / "Qt6QuickConfig.cmake").unlink()
        with fake_environment(self.fx):
            result = check_qt(self.fx.repo)
        self.assertEqual(result.verdict, WARN)
        self.assertIn("Quick", result.detail)
        self.assertIn("no usable Qt", result.detail)

    def test_no_probe_tool_is_unknown(self):
        with fake_environment(self.fx, PATH=""):
            result = check_qt(self.fx.repo)
        self.assertEqual(result.verdict, UNKNOWN)
        self.assertIn("no Qt probe available", result.detail)

    def test_missing_cmake_file_is_unknown(self):
        (self.fx.repo / "prototype" / "classic" / "CMakeLists.txt").unlink()
        with fake_environment(self.fx):
            result = check_qt(self.fx.repo)
        self.assertEqual(result.verdict, UNKNOWN)
        self.assertIn("prototype/classic/CMakeLists.txt", result.detail)


class RustRowTests(DoctorTestCase):
    def test_matching_toolchain_is_ok(self):
        self.fx.rustc()
        with fake_environment(self.fx):
            result = check_rust(self.fx.repo)
        self.assertEqual(result.verdict, OK)
        self.assertIn("1.83.0", result.detail)

    def test_missing_rustc_warns(self):
        with fake_environment(self.fx):
            result = check_rust(self.fx.repo)
        self.assertEqual(result.verdict, WARN)
        self.assertIn("rustc is not on PATH", result.detail)

    def test_channel_mismatch_warns(self):
        self.fx.rustc(version="1.90.0")
        with fake_environment(self.fx):
            result = check_rust(self.fx.repo)
        self.assertEqual(result.verdict, WARN)
        self.assertIn("pinned channel 1.83.0", result.detail)

    def test_missing_pin_warns(self):
        (self.fx.repo / "rust" / "rust-toolchain.toml").unlink()
        self.fx.rustc()
        with fake_environment(self.fx):
            result = check_rust(self.fx.repo)
        self.assertEqual(result.verdict, WARN)
        self.assertIn("no pinned toolchain", result.detail)


class DiskRowTests(DoctorTestCase):
    GIB = 1024 ** 3

    def test_below_two_gib_fails(self):
        result = check_disk(self.fx.repo, free_bytes=int(1.5 * self.GIB))
        self.assertEqual(result.verdict, FAIL)
        self.assertIn("1.5 GiB", result.detail)

    def test_between_two_and_ten_gib_warns(self):
        result = check_disk(self.fx.repo, free_bytes=int(5 * self.GIB))
        self.assertEqual(result.verdict, WARN)

    def test_ample_space_is_ok(self):
        result = check_disk(self.fx.repo, free_bytes=int(40 * self.GIB))
        self.assertEqual(result.verdict, OK)


class LockRowTests(DoctorTestCase):
    NOW = 1_800_000_000.0

    def test_absent_lock_is_ok(self):
        with fake_environment(self.fx):
            result = check_lock(now=self.NOW)
        self.assertEqual(result.verdict, OK)
        self.assertIn("no build lock", result.detail)

    def test_fresh_lock_warns_held(self):
        self.fx.lock.parent.mkdir(parents=True)
        self.fx.lock.write_text("12345\n", encoding="utf-8")
        os.utime(self.fx.lock, (self.NOW - 600, self.NOW - 600))
        with fake_environment(self.fx):
            result = check_lock(now=self.NOW)
        self.assertEqual(result.verdict, WARN)
        self.assertIn("is held", result.detail)

    def test_old_lock_warns_stale(self):
        self.fx.lock.parent.mkdir(parents=True)
        self.fx.lock.write_text("12345\n", encoding="utf-8")
        os.utime(self.fx.lock, (self.NOW - 6 * 3600, self.NOW - 6 * 3600))
        with fake_environment(self.fx):
            result = check_lock(now=self.NOW)
        self.assertEqual(result.verdict, WARN)
        self.assertIn("stale build lock", result.detail)


class GuestKeyRowTests(DoctorTestCase):
    def test_present_key_is_ok(self):
        with fake_environment(self.fx):
            result = check_vm_key()
        self.assertEqual(result.verdict, OK)

    def test_missing_key_warns(self):
        self.fx.key.unlink()
        with fake_environment(self.fx):
            result = check_vm_key()
        self.assertEqual(result.verdict, WARN)
        self.assertIn("CANOPY_SSH_KEY", result.detail)

    def test_empty_key_warns(self):
        self.fx.key.write_text("", encoding="utf-8")
        with fake_environment(self.fx):
            result = check_vm_key()
        self.assertEqual(result.verdict, WARN)
        self.assertIn("empty", result.detail)

    @unittest.skipUnless(os.name == "posix", "POSIX mode bits only")
    def test_group_readable_key_warns(self):
        self.fx.key.chmod(0o644)
        with fake_environment(self.fx):
            result = check_vm_key()
        self.assertEqual(result.verdict, WARN)
        self.assertIn("0644", result.detail)


class VmRowTests(DoctorTestCase):
    def test_vbox_missing_warns(self):
        with unused_port() as port, fake_environment(self.fx):
            result = check_vm(port=port)
        self.assertEqual(result.verdict, WARN)
        self.assertIn("VBoxManage", result.detail)

    def test_registered_guest_and_open_port_is_ok(self):
        self.fx.vbox()
        listener = Listener()
        self.addCleanup(listener.close)
        with fake_environment(self.fx):
            result = check_vm(port=listener.port)
        self.assertEqual(result.verdict, OK)
        self.assertIn("registered", result.detail)

    def test_unregistered_guest_warns(self):
        self.fx.vbox(registered=False)
        listener = Listener()
        self.addCleanup(listener.close)
        with fake_environment(self.fx):
            result = check_vm(port=listener.port)
        self.assertEqual(result.verdict, WARN)
        self.assertIn("not registered", result.detail)

    def test_closed_port_warns(self):
        self.fx.vbox()
        with unused_port() as port, fake_environment(self.fx):
            result = check_vm(port=port)
        self.assertEqual(result.verdict, WARN)
        self.assertRegex(result.detail, r"refused|timed out")

    def test_unlistable_vms_is_unknown(self):
        self.fx.vbox(listing_exit=1)
        with fake_environment(self.fx):
            result = check_vm(port=2223)
        self.assertEqual(result.verdict, UNKNOWN)
        self.assertIn("undetermined", result.detail)


class ElevatedRowTests(DoctorTestCase):
    @unittest.skipUnless(os.name == "nt", "Windows elevation probe")
    def test_elevated_shell_is_ok(self):
        self.fx.shell(elevated=True)
        with fake_environment(self.fx):
            result = check_elevated()
        self.assertEqual(result.verdict, OK)

    @unittest.skipUnless(os.name == "nt", "Windows elevation probe")
    def test_unelevated_shell_warns(self):
        self.fx.shell(elevated=False)
        with fake_environment(self.fx):
            result = check_elevated()
        self.assertEqual(result.verdict, WARN)

    @unittest.skipUnless(os.name == "nt", "Windows elevation probe")
    def test_missing_powershell_is_unknown(self):
        with fake_environment(self.fx):
            result = check_elevated()
        self.assertEqual(result.verdict, UNKNOWN)
        self.assertIn("undetermined", result.detail)

    @unittest.skipUnless(os.name == "posix", "POSIX euid")
    def test_non_root_warns(self):
        with fake_environment(self.fx), mock.patch.object(os, "geteuid", return_value=1000):
            result = check_elevated()
        self.assertEqual(result.verdict, WARN)

    @unittest.skipUnless(os.name == "posix", "POSIX euid")
    def test_root_is_ok(self):
        with fake_environment(self.fx), mock.patch.object(os, "geteuid", return_value=0):
            result = check_elevated()
        self.assertEqual(result.verdict, OK)


class ExitCodeTests(DoctorTestCase):
    def test_exit_zero_when_nothing_fails(self):
        self.happy_host()
        proc, doc = self.run_json()
        self.assertNotIn(FAIL, [item["verdict"] for item in doc["checks"]])
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(doc["exit_code"], 0)

    def test_exit_one_when_a_check_fails(self):
        self.fx.tool_chain(compiler=False)
        proc, doc = self.run_json()
        self.assertEqual(self.verdict(doc, "compiler"), FAIL)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(doc["exit_code"], 1)

    def test_warn_and_unknown_never_change_the_exit_code(self):
        self.fx.tool_chain(ninja=False)  # warn
        self.fx.git()                     # git/tree ok
        proc, doc = self.run_json()       # no Qt probe -> unknown, no VBox -> warn
        verdicts = {item["verdict"] for item in doc["checks"]}
        self.assertIn(WARN, verdicts)
        self.assertIn(UNKNOWN, verdicts)
        self.assertNotIn(FAIL, verdicts)
        self.assertEqual(proc.returncode, 0)

    def test_unknown_argument_exits_three(self):
        proc = self.fx.run("--no-such-flag")
        self.assertEqual(proc.returncode, 3)
        self.assertIn("doctor:", proc.stderr)

    def test_repository_flag_is_rejected(self):
        # The runbook says --json is the tool's only flag.
        proc = self.fx.run("--repo", ".")
        self.assertEqual(proc.returncode, 3)

    def test_unreadable_repository_exits_three(self):
        missing = self.fx.base / "does-not-exist"
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(doctor, "default_repo", return_value=missing), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = doctor.main(["--json"])
        self.assertEqual(code, 3)
        doc = json.loads(stdout.getvalue())
        self.assertEqual(doc["schema"], SCHEMA)
        self.assertEqual(doc["checks"], [])
        self.assertEqual(doc["exit_code"], 3)
        self.assertIn("not a directory", doc["error"])

    def test_json_tool_failure_still_emits_a_document(self):
        proc = self.fx.run("--json", "--no-such-flag")
        self.assertEqual(proc.returncode, 3)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["schema"], SCHEMA)
        self.assertEqual(doc["exit_code"], 3)
        self.assertEqual(doc["checks"], [])
        self.assertIn("error", doc)


class DocumentTests(DoctorTestCase):
    def test_json_schema_fields(self):
        self.happy_host()
        proc, doc = self.run_json()
        self.assertEqual(doc["schema"], SCHEMA)
        self.assertEqual(doc["exit_code"], proc.returncode)
        self.assertEqual(doc["host"]["platform"], sys.platform)
        self.assertEqual(Path(doc["host"]["repo"]).resolve(), self.fx.repo.resolve())
        self.assertEqual(len(doc["checks"]), len(CHECK_IDS))
        for item in doc["checks"]:
            self.assertEqual(set(item), {"id", "title", "verdict", "detail", "command"})
            self.assertIn(item["verdict"], VERDICTS)
            self.assertTrue(item["detail"].strip())
            self.assertTrue(item["command"] is None or isinstance(item["command"], list))
        self.assertEqual(set(doc["summary"]), {"ok", "warn", "fail", "unknown", "total"})

    def test_summary_counts_match_entries(self):
        _proc, doc = self.run_json()
        counts = {verdict: 0 for verdict in VERDICTS}
        for item in doc["checks"]:
            counts[item["verdict"]] += 1
        for verdict in VERDICTS:
            self.assertEqual(doc["summary"][verdict], counts[verdict])
        self.assertEqual(doc["summary"]["total"], len(doc["checks"]))

    def test_empty_path_still_produces_a_complete_document(self):
        proc, doc = self.run_json(path="")
        self.assertEqual([item["id"] for item in doc["checks"]], list(CHECK_IDS))
        self.assertEqual(doc["summary"]["total"], len(CHECK_IDS))
        self.assertIn(proc.returncode, (0, 1))

    def test_no_check_is_silently_skipped(self):
        _proc, doc = self.run_json(path="")
        seen = [item["id"] for item in doc["checks"]]
        self.assertEqual(sorted(seen), sorted(CHECK_IDS))
        self.assertEqual(len(set(seen)), len(CHECK_IDS))
        for item in doc["checks"]:
            self.assertNotEqual(item["detail"].strip(), "")
            self.assertIn("command", item)

    def test_text_summary_counts_warn_and_unknown(self):
        self.fx.tool_chain(ninja=False)
        proc = self.fx.run()
        self.assertRegex(proc.stdout, r"summary: \d+ ok, \d+ warn, \d+ fail, \d+ unknown \(13 checks\)")
        self.assertRegex(proc.stdout, r"result: .*exit \d")

    def test_a_crashing_check_becomes_unknown_not_absent(self):
        def explode(*_args, **_kwargs):
            raise RuntimeError("fixture explosion")

        with fake_environment(self.fx), \
                mock.patch.dict("tools.doctor.CHECKS", {"cmake": explode}):
            results = run_checks(self.fx.repo)
        self.assertEqual([item.id for item in results], list(CHECK_IDS))
        broken = [item for item in results if item.id == "cmake"][0]
        self.assertEqual(broken.verdict, UNKNOWN)
        self.assertIn("fixture explosion", broken.detail)


if __name__ == "__main__":
    unittest.main()
