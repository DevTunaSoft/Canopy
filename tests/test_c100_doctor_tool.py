"""Tests for ``tools/doctor.py``: verdicts, schema, exit codes, completeness.

Every doctor invocation runs against a fixture repository, a fake ``PATH``
built from generated executables in a temporary directory, a fixture SSH key
and a port owned by the test.  No real compiler, Qt install, VirtualBox, VM or
network is used, and the host's own ``PATH`` and ``~/.ssh`` are never read.
"""
from __future__ import annotations

import contextlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Optional
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "doctor.py"

sys.path.insert(0, str(ROOT))

from tools.doctor import (  # noqa: E402  # type: ignore[import-not-found]
    CHECK_IDS,
    FAIL,
    OK,
    SCHEMA,
    UNKNOWN,
    VERDICTS,
    WARN,
    check_python_version,
    required_qt_modules,
    run_checks,
)

CMAKE_TEXT = """\
cmake_minimum_required(VERSION 3.21)
project(canopy_classic_spike VERSION 0.1 LANGUAGES CXX)
find_package(Qt6 6.4 REQUIRED COMPONENTS Quick QuickControls2)
find_package(Qt6 6.4 QUIET COMPONENTS Test)
qt_standard_project_setup()
"""


def _sh_quote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def command_stub(bindir: Path, name: str, responses: dict) -> Path:
    """Executable that answers each exact argument string in ``responses``.

    Values are ``output`` or ``(output, exit_code)``; ``output`` is a string or
    a list of lines.  Anything unmatched exits 127, like a missing capability.
    """
    pairs = []
    for args, payload in responses.items():
        lines, code = payload if isinstance(payload, tuple) else (payload, 0)
        if isinstance(lines, str):
            lines = lines.splitlines() if lines else []
        pairs.append((args, list(lines), int(code)))

    if os.name == "nt":
        body = ["@echo off"]
        for index, (args, _lines, _code) in enumerate(pairs):
            body.append('if "%%*"=="%s" goto r%d' % (args, index))
        body.append("exit /b 127")
        for index, (_args, lines, code) in enumerate(pairs):
            body.append(":r%d" % index)
            body.extend("echo %s" % line for line in lines)
            body.append("exit /b %d" % code)
        path = bindir / (name + ".bat")
        path.write_text("\r\n".join(body) + "\r\n", encoding="utf-8")
        return path

    body = ["#!/bin/sh", 'case "$*" in']
    for args, lines, code in pairs:
        commands = "; ".join("echo %s" % _sh_quote(line) for line in lines) or "true"
        body.append("  %s) %s; exit %d ;;" % (_sh_quote(args), commands, code))
    body.extend(["esac", "exit 127"])
    path = bindir / name
    path.write_text("\n".join(body) + "\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def unused_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextlib.contextmanager
def listening_port():
    listener = Listener()
    try:
        yield listener.port
    finally:
        listener.close()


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


class Fixture:
    """Temporary repo, fake PATH, fake Qt prefix and fake SSH key."""

    def __init__(self, base: Path):
        self.base = base
        self.repo = base / "repo"
        self.bin = base / "bin"
        self.home = base / "home"
        self.qt = base / "qt"
        (self.repo / "prototype" / "classic").mkdir(parents=True)
        (self.home / ".ssh").mkdir(parents=True)
        self.bin.mkdir()
        (self.repo / "prototype" / "classic" / "CMakeLists.txt").write_text(
            CMAKE_TEXT, encoding="utf-8")
        self.key = self.home / ".ssh" / "canopy_plasma6_ed25519"
        self.key.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nfixture\n", encoding="utf-8")
        self.default_port = None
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

    def qt_probe(self):
        command_stub(self.bin, "qmake6", {
            "-query QT_INSTALL_PREFIX": str(self.qt),
            "-query QT_INSTALL_LIBS": str(self.qt / "lib"),
            "-query QT_VERSION": "6.10.2",
        })

    def vbox(self, registered=True):
        lines = ['"Canopy-Test-Plasma6" {3aecd840-4dd6-4481-913f-64a289da406d}']
        command_stub(self.bin, "VBoxManage", {
            "--version": "7.2.22r175245",
            "list vms": lines if registered else ['"Other-VM" {00000000-0000-0000-0000-000000000000}'],
        })

    def env(self, path=None, unset=(), **overrides):
        env = {key: value for key, value in os.environ.items() if not key.startswith("CANOPY_")}
        env["PATH"] = str(self.bin) if path is None else path
        env["HOME"] = str(self.home)
        env["USERPROFILE"] = str(self.home)
        env["CANOPY_SSH_KEY"] = str(self.key)
        env["CANOPY_SSH_PORT"] = str(self.default_port if self.default_port is not None else unused_port())
        for key in unset:
            env.pop(key, None)
        env.update({key: str(value) for key, value in overrides.items()})
        return env

    def run(self, *args, path=None, env=None, repo=None, timeout=120):
        command = [sys.executable, str(SCRIPT)]
        target = self.repo if repo is None else Path(repo)
        command += ["--repo", str(target)]
        command += list(args)
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            env=env if env is not None else self.env(path=path),
            timeout=timeout,
        )


class DoctorTestCase(unittest.TestCase):
    # Keep the disk check deterministic; individual tests override the floor.
    DISK = ("--min-free-gb", "0", "--warn-free-gb", "0")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="canopy_doctor_")
        self.addCleanup(self._tmp.cleanup)
        self.fx = Fixture(Path(self._tmp.name))
        self.listener = Listener()
        self.addCleanup(self.listener.close)
        self.fx.default_port = self.listener.port

    def run_json(self, *args, **kwargs):
        proc = self.fx.run("--json", *self.DISK, *args, **kwargs)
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
        self.fx.qt_probe()
        self.fx.vbox()


class PythonVersionTests(unittest.TestCase):
    def test_current_interpreter_is_ok(self):
        result = check_python_version()
        self.assertEqual(result.verdict, OK)
        self.assertEqual(result.command[0], sys.executable)

    def test_version_below_minimum_is_fail(self):
        result = check_python_version((3, 8, 10))
        self.assertEqual(result.verdict, FAIL)
        self.assertIn("older than 3.10", result.detail)

    def test_version_between_minimum_and_ci_is_warn(self):
        result = check_python_version((3, 10, 4))
        self.assertEqual(result.verdict, WARN)
        self.assertIn("below the 3.12", result.detail)


class QtModuleParsingTests(unittest.TestCase):
    def test_required_modules_include_quick_but_not_quiet_test(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prototype" / "classic"
            path.mkdir(parents=True)
            (path / "CMakeLists.txt").write_text(CMAKE_TEXT, encoding="utf-8")
            self.assertEqual(required_qt_modules(Path(tmp)), ["Quick", "QuickControls2"])


class ToolchainVerdictTests(DoctorTestCase):
    def test_compiler_ok_records_the_command(self):
        self.fx.tool_chain()
        _proc, doc = self.run_json()
        item = self.entry(doc, "build.compiler")
        self.assertEqual(item["verdict"], OK)
        self.assertIn("--version", item["command"])
        self.assertTrue(os.path.basename(item["command"][0]).lower().startswith("g++"))

    def test_compiler_missing_is_fail_not_unknown(self):
        self.fx.tool_chain(compiler=False)
        _proc, doc = self.run_json()
        self.assertEqual(self.verdict(doc, "build.compiler"), FAIL)

    def test_compiler_present_but_exiting_nonzero_is_fail(self):
        command_stub(self.fx.bin, "g++", {"--version": ("broken install", 1)})
        _proc, doc = self.run_json()
        item = self.entry(doc, "build.compiler")
        self.assertEqual(item["verdict"], FAIL)
        self.assertIn("exited 1", item["detail"])

    def test_cmake_missing_is_fail(self):
        self.fx.tool_chain(cmake=None)
        _proc, doc = self.run_json()
        self.assertEqual(self.verdict(doc, "build.cmake"), FAIL)

    def test_cmake_below_floor_is_fail(self):
        self.fx.tool_chain(cmake="3.16.3")
        _proc, doc = self.run_json()
        item = self.entry(doc, "build.cmake")
        self.assertEqual(item["verdict"], FAIL)
        self.assertIn("3.21", item["detail"])

    def test_cmake_unparseable_version_is_unknown(self):
        self.fx.tool_chain(cmake="not-a-version")
        _proc, doc = self.run_json()
        self.assertEqual(self.verdict(doc, "build.cmake"), UNKNOWN)

    def test_ninja_missing_is_warn(self):
        self.fx.tool_chain(ninja=False)
        _proc, doc = self.run_json()
        self.assertEqual(self.verdict(doc, "build.ninja"), WARN)

    def test_ninja_present_is_ok(self):
        self.fx.tool_chain()
        _proc, doc = self.run_json()
        self.assertEqual(self.verdict(doc, "build.ninja"), OK)


class QtVerdictTests(DoctorTestCase):
    def test_modules_present_is_ok(self):
        self.fx.qt_probe()
        _proc, doc = self.run_json()
        item = self.entry(doc, "qt.modules")
        self.assertEqual(item["verdict"], OK)
        self.assertIn("Quick", item["detail"])
        self.assertIn("6.10.2", item["detail"])

    def test_missing_required_module_is_fail(self):
        self.fx.qt_probe()
        (self.fx.qt / "lib" / "cmake" / "Qt6Quick" / "Qt6QuickConfig.cmake").unlink()
        _proc, doc = self.run_json()
        item = self.entry(doc, "qt.modules")
        self.assertEqual(item["verdict"], FAIL)
        self.assertIn("Quick", item["detail"])

    def test_no_probe_tool_is_unknown_with_reason(self):
        _proc, doc = self.run_json(path="")
        item = self.entry(doc, "qt.modules")
        self.assertEqual(item["verdict"], UNKNOWN)
        self.assertIn("no Qt probe available", item["detail"])

    def test_missing_cmake_lists_file_is_unknown(self):
        (self.fx.repo / "prototype" / "classic" / "CMakeLists.txt").unlink()
        _proc, doc = self.run_json()
        item = self.entry(doc, "qt.modules")
        self.assertEqual(item["verdict"], UNKNOWN)
        self.assertIn("prototype/classic/CMakeLists.txt", item["detail"])


class VirtualBoxVerdictTests(DoctorTestCase):
    def test_vbox_absent_is_warn(self):
        _proc, doc = self.run_json()
        item = self.entry(doc, "vbox.manage")
        self.assertEqual(item["verdict"], WARN)
        self.assertEqual(item["command"], ["VBoxManage", "--version"])

    def test_vbox_present_is_ok(self):
        self.fx.vbox()
        _proc, doc = self.run_json()
        self.assertEqual(self.verdict(doc, "vbox.manage"), OK)

    def test_vbox_configured_path_missing_is_fail(self):
        missing = self.fx.base / "no-such-vbox" / "VBoxManage"
        _proc, doc = self.run_json(env=self.fx.env(CANOPY_VBOXMANAGE=missing))
        item = self.entry(doc, "vbox.manage")
        self.assertEqual(item["verdict"], FAIL)
        self.assertIn("configured", item["detail"])

    def test_vbox_vm_unregistered_is_warn(self):
        self.fx.vbox(registered=False)
        _proc, doc = self.run_json()
        item = self.entry(doc, "vbox.vm")
        self.assertEqual(item["verdict"], WARN)
        self.assertIn("not registered", item["detail"])

    def test_vbox_vm_unavailable_is_unknown(self):
        _proc, doc = self.run_json()
        item = self.entry(doc, "vbox.vm")
        self.assertEqual(item["verdict"], UNKNOWN)
        self.assertIn("undetermined", item["detail"])


class GuestVerdictTests(DoctorTestCase):
    def test_ssh_key_present_is_ok(self):
        _proc, doc = self.run_json()
        self.assertEqual(self.verdict(doc, "guest.ssh-key"), OK)

    def test_ssh_key_missing_is_fail(self):
        self.fx.key.unlink()
        _proc, doc = self.run_json()
        item = self.entry(doc, "guest.ssh-key")
        self.assertEqual(item["verdict"], FAIL)
        self.assertIn("CANOPY_SSH_KEY", item["detail"])

    def test_ssh_key_defaults_to_home_directory(self):
        _proc, doc = self.run_json(env=self.fx.env(unset=("CANOPY_SSH_KEY",)))
        item = self.entry(doc, "guest.ssh-key")
        self.assertEqual(item["verdict"], OK)
        self.assertIn("canopy_plasma6_ed25519", item["detail"])

    @unittest.skipUnless(os.name == "posix", "POSIX mode bits only")
    def test_ssh_key_readable_by_group_is_warn(self):
        self.fx.key.chmod(0o644)
        _proc, doc = self.run_json()
        item = self.entry(doc, "guest.ssh-key")
        self.assertEqual(item["verdict"], WARN)
        self.assertIn("0644", item["detail"])

    def test_ssh_port_closed_is_warn(self):
        port = unused_port()
        _proc, doc = self.run_json(env=self.fx.env(CANOPY_SSH_PORT=port))
        item = self.entry(doc, "guest.ssh-port")
        self.assertEqual(item["verdict"], WARN)
        # Windows drops the SYN (timeout); POSIX refuses. Both mean "not up".
        self.assertIn(str(port), item["detail"])
        self.assertRegex(item["detail"], r"refused|timed out")

    def test_ssh_port_listening_is_ok(self):
        with listening_port() as port:
            _proc, doc = self.run_json(env=self.fx.env(CANOPY_SSH_PORT=port))
        self.assertEqual(self.verdict(doc, "guest.ssh-port"), OK)

    def test_ssh_port_invalid_value_is_fail(self):
        _proc, doc = self.run_json(env=self.fx.env(CANOPY_SSH_PORT="not-a-port"))
        item = self.entry(doc, "guest.ssh-port")
        self.assertEqual(item["verdict"], FAIL)
        self.assertIn("CANOPY_SSH_PORT", item["detail"])


class DiskVerdictTests(DoctorTestCase):
    def test_free_space_below_floor_is_fail(self):
        _proc, doc = self.run_json("--min-free-gb", "1000000", "--warn-free-gb", "1000000")
        item = self.entry(doc, "disk.build-space")
        self.assertEqual(item["verdict"], FAIL)
        self.assertIn("GiB free", item["detail"])

    def test_free_space_between_floor_and_target_is_warn(self):
        _proc, doc = self.run_json("--min-free-gb", "0", "--warn-free-gb", "1000000")
        self.assertEqual(self.verdict(doc, "disk.build-space"), WARN)


class ExitCodeTests(DoctorTestCase):
    def test_exit_zero_when_every_check_is_ok(self):
        self.happy_host()
        with listening_port() as port:
            proc, doc = self.run_json(env=self.fx.env(CANOPY_SSH_PORT=port))
        self.assertEqual([item["verdict"] for item in doc["checks"]], [OK] * len(CHECK_IDS))
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(doc["exit_code"], 0)

    def test_exit_one_when_a_check_fails(self):
        self.fx.tool_chain(compiler=False)
        proc, doc = self.run_json()
        self.assertEqual(self.verdict(doc, "build.compiler"), FAIL)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(doc["exit_code"], 1)

    def test_warn_and_unknown_never_change_the_exit_code(self):
        self.fx.tool_chain(ninja=False)  # warn
        proc, doc = self.run_json()      # no Qt probe -> unknown, no VBox -> warn/unknown
        verdicts = {item["verdict"] for item in doc["checks"]}
        self.assertIn(WARN, verdicts)
        self.assertIn(UNKNOWN, verdicts)
        self.assertNotIn(FAIL, verdicts)
        self.assertEqual(proc.returncode, 0)

    def test_unknown_argument_exits_three(self):
        proc = self.fx.run("--no-such-flag")
        self.assertEqual(proc.returncode, 3)
        self.assertIn("doctor:", proc.stderr)

    def test_missing_repository_exits_three(self):
        proc = self.fx.run(repo=self.fx.base / "does-not-exist")
        self.assertEqual(proc.returncode, 3)
        self.assertIn("not a directory", proc.stderr)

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
        self.assertEqual(len(doc["checks"]), len(CHECK_IDS))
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
        proc = self.fx.run(*self.DISK)
        self.assertIn("summary:", proc.stdout)
        self.assertRegex(proc.stdout, r"summary: \d+ ok, \d+ warn, \d+ fail, \d+ unknown \(10 checks\)")
        self.assertRegex(proc.stdout, r"result: .*exit \d")

    def test_a_crashing_check_becomes_unknown_not_absent(self):
        def explode(*_args, **_kwargs):
            raise RuntimeError("fixture explosion")

        with mock.patch.dict("tools.doctor.CHECKS", {"build.cmake": explode}):
            results = run_checks(self.fx.repo, 1.0, 0.0, 0.0)
        self.assertEqual([item.id for item in results], list(CHECK_IDS))
        broken = [item for item in results if item.id == "build.cmake"][0]
        self.assertEqual(broken.verdict, UNKNOWN)
        self.assertIn("fixture explosion", broken.detail)


if __name__ == "__main__":
    unittest.main()
