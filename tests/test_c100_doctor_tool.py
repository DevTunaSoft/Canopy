"""Tests for the read-only environment doctor.

Everything the doctor touches is injected: commands go through a fake runner
and filesystem reads through a fake tree, so no real toolchain, VM or lock is
needed and nothing on the host is touched.
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.doctor import (  # noqa: E402  # type: ignore[import-not-found]
    FAIL,
    PASS,
    WARN,
    CheckResult,
    CommandResult,
    Context,
    HostFilesystem,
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
    counts,
    exit_code,
    main,
    render_table,
    run_checks,
    to_json,
    verdict,
)

ROOT = Path("/work/repo")
HOME = Path("/home/u")
UCRT = Path("C:/msys64/ucrt64/bin")
PYTHON = "C:/msys64/ucrt64/bin/python3.exe"
VBOX = "C:/Program Files/Oracle/VirtualBox/VBoxManage.exe"
LOCK = HOME / "scratch" / "build.lock"
VM_KEY = HOME / ".ssh" / "canopy_plasma6_ed25519"
NOW = 1_800_000_000.0
QMAKE = UCRT / "qmake6.exe"


def key(*parts: object) -> str:
    return " ".join(str(part) for part in parts)


class FakeFilesystem:
    """In-memory stand-in for HostFilesystem; keys are normalized like the host."""

    def __init__(self, files=None, dirs=None, disk_gb=50.0, bins=None, mtimes=None):
        self.files = {self._key(path): text for path, text in (files or {}).items()}
        self.dirs = {self._key(path) for path in (dirs or ())}
        self.mtimes = {self._key(path): value for path, value in (mtimes or {}).items()}
        self.disk_gb = disk_gb
        self.bins = dict(bins or {})
        self.reads = []

    @staticmethod
    def _key(path: object) -> str:
        return os.path.normcase(os.path.normpath(str(path)))

    def is_file(self, path: object) -> bool:
        return self._key(path) in self.files

    def is_dir(self, path: object) -> bool:
        return self._key(path) in self.dirs

    def exists(self, path: object) -> bool:
        return self.is_file(path) or self.is_dir(path)

    def read_text(self, path: object):
        self.reads.append(str(path))
        return self.files.get(self._key(path))

    def mtime(self, path: object):
        return self.mtimes.get(self._key(path))

    def disk_free_gb(self, path: object):
        return self.disk_gb

    def which(self, name: str):
        return self.bins.get(name)


class FakeRunner:
    """Keyed command runner; unknown commands behave like a missing binary."""

    def __init__(self, responses=None):
        self.responses = dict(responses or {})
        self.calls = []

    def __call__(self, argv, timeout):
        command = key(*argv)
        self.calls.append((command, timeout))
        if command in self.responses:
            return self.responses[command]
        for prefix, result in self.responses.items():
            if prefix.endswith("*") and command.startswith(prefix[:-1]):
                return result
        return CommandResult(127, "", "not found", missing=True)

    def commands(self):
        return [call[0] for call in self.calls]


def base_files():
    return {
        str(ROOT / "rust/rust-toolchain.toml"):
            '[toolchain]\nchannel = "1.100.1"\ncomponents = ["clippy", "rustfmt"]\n',
        str(UCRT / "cmake.exe"): "",
        str(UCRT / "ninja.exe"): "",
        str(UCRT / "g++.exe"): "",
        str(QMAKE): "",
        str(VM_KEY): "",
    }


def base_responses():
    return {
        "git --version": CommandResult(0, "git version 2.56.1.windows.1\n"),
        key("git", "-C", ROOT, "rev-parse", "--show-toplevel"): CommandResult(0, "%s\n" % ROOT),
        key("git", "-C", ROOT, "status", "--porcelain"): CommandResult(0, ""),
        "pip -V": CommandResult(
            0, "pip 25.0.1 from C:/Python/Lib/site-packages/pip (python 3.14)\n"),
        key(PYTHON, "-m", "pip", "-V"): CommandResult(
            0, "pip 25.0.1 from C:/Python/Lib/site-packages/pip (python 3.14)\n"),
        key(UCRT / "cmake.exe", "--version"): CommandResult(0, "cmake version 4.5.1\n"),
        key(UCRT / "ninja.exe", "--version"): CommandResult(0, "1.13.2\n"),
        key(UCRT / "g++.exe", "--version"): CommandResult(
            0, "g++.exe (Rev7, Built by MSYS2 project) 16.2.0\n"),
        key(QMAKE, "-query", "QT_VERSION"): CommandResult(0, "6.12.0\n"),
        "cargo --version": CommandResult(0, "cargo 1.100.1 (hash 2026-01-01)\n"),
        "rustc --version": CommandResult(0, "rustc 1.100.1 (hash 2026-01-01)\n"),
        key(VBOX, "list", "vms"): CommandResult(
            0, '"Canopy-Test-Plasma6" {3aecd840-4dd6-4481-913f-64a289da406d}\n'
               '"canopy-accept-20261202" {312e9a47}\n'),
    }


class DoctorTestCase(unittest.TestCase):
    def context(self, fs=None, runner=None, **overrides):
        values = dict(
            repo_root=ROOT,
            home=HOME,
            fs=fs if fs is not None else FakeFilesystem(base_files()),
            run=runner if runner is not None else FakeRunner(base_responses()),
            python_version=(3, 14, 10),
            executable=PYTHON,
            elevated=True,
            now=NOW,
            lock_path=LOCK,
            vm_key=VM_KEY,
            vm_name="Canopy-Test-Plasma6",
            vboxmanage=VBOX,
            ucrt64_bin=UCRT,
            timeout=8.0,
            lock_reader=lambda path: ("absent", "no build lock at %s" % path),
        )
        values.update(overrides)
        return Context(**values)


class PythonCheckTests(DoctorTestCase):
    def test_matching_interpreter_passes(self):
        result = check_python(self.context())
        self.assertEqual(result.status, PASS, result.detail)
        self.assertIn("3.14.10", result.detail)

    def test_pip_from_another_interpreter_warns(self):
        responses = base_responses()
        responses["pip -V"] = CommandResult(
            0, "pip 25.0.1 from C:/Python312/Lib/site-packages/pip (python 3.12)\n")
        result = check_python(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("3.12", result.detail)
        self.assertIn("3.14", result.detail)

    def test_no_pip_anywhere_warns(self):
        responses = base_responses()
        del responses["pip -V"]
        del responses[key(PYTHON, "-m", "pip", "-V")]
        result = check_python(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("pip", result.detail)

    def test_old_interpreter_fails(self):
        result = check_python(self.context(python_version=(3, 8, 10)))
        self.assertEqual(result.status, FAIL, result.detail)
        self.assertIn("older than", result.detail)


class GitCheckTests(DoctorTestCase):
    def test_git_and_root_pass(self):
        result = check_git(self.context())
        self.assertEqual(result.status, PASS, result.detail)
        self.assertIn("2.56.1", result.detail)

    def test_missing_git_fails(self):
        result = check_git(self.context(runner=FakeRunner({})))
        self.assertEqual(result.status, FAIL, result.detail)
        self.assertIn("not found", result.detail)

    def test_git_timeout_fails(self):
        responses = {"git --version": CommandResult(124, "", "timed out", timed_out=True)}
        result = check_git(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, FAIL, result.detail)
        self.assertIn("timed out", result.detail)

    def test_not_a_repository_fails(self):
        responses = base_responses()
        responses[key("git", "-C", ROOT, "rev-parse", "--show-toplevel")] = CommandResult(
            128, "", "fatal: not a git repository")
        result = check_git(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, FAIL, result.detail)
        self.assertIn("not a git repository", result.detail)

    def test_different_repository_root_warns(self):
        responses = base_responses()
        responses[key("git", "-C", ROOT, "rev-parse", "--show-toplevel")] = CommandResult(
            0, "C:/somewhere/else\n")
        result = check_git(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("differs", result.detail)


class TreeCheckTests(DoctorTestCase):
    def test_clean_tree_passes(self):
        result = check_tree(self.context())
        self.assertEqual(result.status, PASS, result.detail)

    def test_dirty_tree_warns_with_counts(self):
        responses = base_responses()
        responses[key("git", "-C", ROOT, "status", "--porcelain")] = CommandResult(
            0, " M tools/doctor.py\n?? scratch/x.log\n")
        result = check_tree(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("2 uncommitted", result.detail)
        self.assertIn("1 untracked", result.detail)

    def test_status_failure_warns(self):
        responses = base_responses()
        responses[key("git", "-C", ROOT, "status", "--porcelain")] = CommandResult(
            128, "", "fatal: index.lock exists")
        result = check_tree(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("index.lock", result.detail)


class BuildToolTests(DoctorTestCase):
    def test_cmake_from_ucrt64_passes(self):
        result = check_cmake(self.context())
        self.assertEqual(result.status, PASS, result.detail)
        self.assertIn("4.5.1", result.detail)

    def test_cmake_missing_fails(self):
        files = base_files()
        del files[str(UCRT / "cmake.exe")]
        result = check_cmake(self.context(fs=FakeFilesystem(files)))
        self.assertEqual(result.status, FAIL, result.detail)
        self.assertIn("cannot configure", result.detail)

    def test_missing_required_command_is_named_and_fails_the_run(self):
        files = base_files()
        del files[str(UCRT / "cmake.exe")]
        context = self.context(fs=FakeFilesystem(files))
        checks = run_checks(context)
        rows = {check.name: check for check in checks}
        self.assertEqual(len(checks), 13)
        self.assertEqual(rows["cmake"].status, FAIL, rows["cmake"].detail)
        self.assertIn("cmake", rows["cmake"].detail)
        self.assertEqual(exit_code(checks), 1)

    def test_command_with_no_version_output_is_a_named_failure(self):
        responses = base_responses()
        responses[key(UCRT / "cmake.exe", "--version")] = CommandResult(0, "")
        result = check_cmake(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, FAIL, result.detail)
        self.assertIn("no version output", result.detail)

    def test_ninja_missing_fails(self):
        files = base_files()
        del files[str(UCRT / "ninja.exe")]
        result = check_ninja(self.context(fs=FakeFilesystem(files)))
        self.assertEqual(result.status, FAIL, result.detail)

    def test_compiler_missing_fails(self):
        files = base_files()
        del files[str(UCRT / "g++.exe")]
        result = check_compiler(self.context(fs=FakeFilesystem(files)))
        self.assertEqual(result.status, FAIL, result.detail)
        self.assertIn("not found", result.detail)

    def test_tool_outside_ucrt64_warns(self):
        files = base_files()
        del files[str(UCRT / "cmake.exe")]
        fs = FakeFilesystem(files, bins={"cmake": "C:/Program Files/CMake/bin/cmake.exe"})
        responses = base_responses()
        responses[key("C:/Program Files/CMake/bin/cmake.exe", "--version")] = CommandResult(
            0, "cmake version 4.5.1\n")
        result = check_cmake(self.context(fs=fs, runner=FakeRunner(responses)))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("not MSYS2 UCRT64", result.detail)

    def test_cmake_timeout_fails(self):
        responses = base_responses()
        responses[key(UCRT / "cmake.exe", "--version")] = CommandResult(
            124, "", "timed out", timed_out=True)
        result = check_cmake(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, FAIL, result.detail)
        self.assertIn("timed out", result.detail)


class QtCheckTests(DoctorTestCase):
    def test_qmake_version_passes(self):
        result = check_qt(self.context())
        self.assertEqual(result.status, PASS, result.detail)
        self.assertIn("6.12.0", result.detail)

    def test_pkg_config_fallback_passes(self):
        files = base_files()
        del files[str(QMAKE)]
        fs = FakeFilesystem(files, bins={"pkg-config": "C:/msys64/ucrt64/bin/pkg-config.exe"})
        responses = base_responses()
        responses[key("C:/msys64/ucrt64/bin/pkg-config.exe", "--modversion", "Qt6Core")] = (
            CommandResult(0, "6.12.0\n"))
        result = check_qt(self.context(fs=fs, runner=FakeRunner(responses)))
        self.assertEqual(result.status, PASS, result.detail)
        self.assertIn("pkg-config", result.detail)

    def test_no_qt_warns(self):
        files = base_files()
        del files[str(QMAKE)]
        result = check_qt(self.context(fs=FakeFilesystem(files)))
        self.assertEqual(result.status, WARN, result.detail)


class RustCheckTests(DoctorTestCase):
    def test_pinned_toolchain_passes(self):
        result = check_rust(self.context())
        self.assertEqual(result.status, PASS, result.detail)
        self.assertIn("1.100.1", result.detail)

    def test_toolchain_mismatch_warns(self):
        responses = base_responses()
        responses["rustc --version"] = CommandResult(0, "rustc 1.99.0 (hash)\n")
        result = check_rust(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("1.100.1", result.detail)

    def test_missing_cargo_warns(self):
        responses = base_responses()
        del responses["cargo --version"]
        result = check_rust(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("cargo", result.detail)

    def test_missing_optional_command_keeps_a_named_row(self):
        responses = base_responses()
        del responses["cargo --version"]
        context = self.context(runner=FakeRunner(responses))
        checks = run_checks(context)
        rows = {check.name: check for check in checks}
        self.assertEqual(len(checks), 13)
        self.assertEqual(rows["rust"].status, WARN, rows["rust"].detail)
        self.assertIn("cargo", rows["rust"].detail)
        self.assertEqual(exit_code(checks), 0)

    def test_missing_manifest_warns(self):
        files = base_files()
        del files[str(ROOT / "rust/rust-toolchain.toml")]
        result = check_rust(self.context(fs=FakeFilesystem(files)))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("rust-toolchain.toml", result.detail)


class DiskCheckTests(DoctorTestCase):
    def test_ample_space_passes(self):
        result = check_disk(self.context())
        self.assertEqual(result.status, PASS, result.detail)

    def test_low_space_fails(self):
        result = check_disk(self.context(fs=FakeFilesystem(base_files(), disk_gb=1.2)))
        self.assertEqual(result.status, FAIL, result.detail)
        self.assertIn("1.2 GiB", result.detail)

    def test_tight_space_warns(self):
        result = check_disk(self.context(fs=FakeFilesystem(base_files(), disk_gb=5.0)))
        self.assertEqual(result.status, WARN, result.detail)

    def test_unreadable_space_warns(self):
        result = check_disk(self.context(fs=FakeFilesystem(base_files(), disk_gb=None)))
        self.assertEqual(result.status, WARN, result.detail)


class LockCheckTests(DoctorTestCase):
    def test_absent_lock_passes(self):
        result = check_lock(self.context())
        self.assertEqual(result.status, PASS, result.detail)

    def test_live_lock_warns(self):
        context = self.context(lock_reader=lambda path: (
            "live", "build lock held by integrator pid 4242 (live)"))
        result = check_lock(context)
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("4242", result.detail)

    def test_stale_lock_warns(self):
        context = self.context(lock_reader=lambda path: (
            "stale", "stale build lock at %s (owner_dead), file age 12m" % path))
        result = check_lock(context)
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("stale", result.detail)

    def test_reader_crash_warns(self):
        def broken(path):
            raise OSError("cannot stat")
        result = check_lock(self.context(lock_reader=broken))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("cannot stat", result.detail)

    def test_lock_tool_that_does_not_load_warns_not_passes(self):
        fs = FakeFilesystem(base_files(), mtimes={str(LOCK): NOW - 600})
        fs.files[FakeFilesystem._key(LOCK)] = "agent7 2026-12-03T02:00:00Z\n"
        # The tool path exists (as a path), but repo_root is a fixture that the
        # real loader cannot import: the row must say "unknown", never PASS.
        fs.files[FakeFilesystem._key(ROOT / "tools/qa/integrator_lock.py")] = ""
        context = self.context(fs=fs, lock_reader=None)
        result = check_lock(context)
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("did not load", result.detail)

    def test_missing_lock_tool_is_a_named_failure_not_a_pass(self):
        # The probe path is gone and there is no lock file: the old fallback
        # would report PASS "no build lock". Absence of the classifier is a
        # named FAIL, never a pass.
        context = self.context(fs=FakeFilesystem({}), lock_reader=None)
        result = check_lock(context)
        self.assertEqual(result.status, FAIL, result.detail)
        self.assertIn("integrator_lock.py", result.detail)
        self.assertIn("missing", result.detail)

    def test_real_lock_tool_reports_live_temp_lock(self):
        self.assertTrue((Path(__file__).resolve().parents[1]
                         / "tools/qa/integrator_lock.py").is_file())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "build.lock"
            payload = {
                "owner": "doctor-test",
                "pid": os.getpid(),
                "ts": datetime.now(timezone.utc).isoformat(),
                "token": "t",
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            context = self.context(
                repo_root=Path(__file__).resolve().parents[1],
                fs=HostFilesystem(), lock_path=path, lock_reader=None,
            )
            result = check_lock(context)
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("doctor-test", result.detail)

    def test_real_lock_tool_reports_stale_dead_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "build.lock"
            path.write_text("0", encoding="utf-8")  # legacy lock, dead PID
            context = self.context(
                repo_root=Path(__file__).resolve().parents[1],
                fs=HostFilesystem(), lock_path=path, lock_reader=None,
            )
            result = check_lock(context)
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("stale", result.detail.lower())


class VmCheckTests(DoctorTestCase):
    def test_key_and_registration_pass(self):
        self.assertEqual(check_vm_key(self.context()).status, PASS)
        result = check_vm(self.context())
        self.assertEqual(result.status, PASS, result.detail)
        self.assertIn("not started", result.detail)

    def test_missing_key_warns(self):
        files = base_files()
        del files[str(VM_KEY)]
        result = check_vm_key(self.context(fs=FakeFilesystem(files)))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("guest SSH", result.detail)

    def test_unregistered_vm_warns(self):
        responses = base_responses()
        responses[key(VBOX, "list", "vms")] = CommandResult(0, '"other-vm" {abc}\n')
        result = check_vm(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("not registered", result.detail)

    def test_vbox_timeout_warns(self):
        responses = base_responses()
        responses[key(VBOX, "list", "vms")] = CommandResult(
            124, "", "timed out", timed_out=True)
        result = check_vm(self.context(runner=FakeRunner(responses)))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("timed out", result.detail)


class ElevationCheckTests(DoctorTestCase):
    def test_elevated_passes(self):
        self.assertEqual(check_elevated(self.context()).status, PASS)

    def test_unelevated_warns(self):
        result = check_elevated(self.context(elevated=False))
        self.assertEqual(result.status, WARN, result.detail)
        self.assertIn("not elevated", result.detail)


class ProbeInventoryTests(unittest.TestCase):
    """The repository inputs the doctor reads must exist at this head.

    A probe path that moved is a tool bug, not a host condition: these tests
    fail loudly so the probe is fixed instead of silently degrading.
    """

    def test_repository_probe_paths_exist(self):
        root = Path(__file__).resolve().parents[1]
        for relative in ("rust/rust-toolchain.toml", "tools/qa/integrator_lock.py"):
            path = root / relative
            self.assertTrue(path.is_file(), "probe path missing: %s" % path)

    def test_every_check_reports_when_every_input_is_absent(self):
        context = DoctorTestCase().context(
            fs=FakeFilesystem({}), runner=FakeRunner({}), lock_reader=None)
        checks = run_checks(context)
        self.assertEqual(len(checks), 13)
        statuses = {check.name: check for check in checks}
        self.assertEqual(set(statuses),
                         {"python", "git", "tree", "cmake", "ninja", "compiler",
                          "qt", "rust", "disk", "lock", "vm-key", "vm", "elevated"})
        self.assertEqual(statuses["lock"].status, FAIL, statuses["lock"].detail)
        self.assertIn("integrator_lock.py", statuses["lock"].detail)
        self.assertEqual(statuses["rust"].status, WARN, statuses["rust"].detail)
        self.assertIn("rust-toolchain.toml", statuses["rust"].detail)
        self.assertEqual(statuses["cmake"].status, FAIL, statuses["cmake"].detail)
        self.assertNotIn("SKIPPED", [check.status for check in checks])
        self.assertEqual(exit_code(checks), 1)


class VerdictTests(DoctorTestCase):
    def test_all_green_verdict_passes_and_exits_zero(self):
        checks = run_checks(self.context())
        self.assertEqual([check.status for check in checks], [PASS] * 13,
                         [(c.name, c.detail) for c in checks])
        self.assertEqual(verdict(checks), PASS)
        self.assertEqual(exit_code(checks), 0)

    def test_warnings_keep_exit_zero(self):
        context = self.context(elevated=False, fs=FakeFilesystem(base_files(), disk_gb=5.0))
        checks = run_checks(context)
        self.assertEqual(verdict(checks), WARN)
        self.assertEqual(exit_code(checks), 0)
        self.assertEqual(counts(checks)[FAIL], 0)

    def test_one_failure_exits_one(self):
        context = self.context(fs=FakeFilesystem(base_files(), disk_gb=0.5))
        checks = run_checks(context)
        self.assertEqual(verdict(checks), FAIL)
        self.assertEqual(exit_code(checks), 1)

    def test_json_mode_emits_every_check(self):
        context = self.context(elevated=False)
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = main(["--json"], context=context)
        payload = json.loads(stream.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["verdict"], WARN)
        self.assertEqual(len(payload["checks"]), 13)
        self.assertEqual(payload["counts"][WARN], 1)
        self.assertIn("elevated", [row["check"] for row in payload["checks"]])

    def test_json_carries_the_preflight_contract_fields(self):
        # The #990 host_doctor gate requires tool=canopy-doctor plus verdict,
        # counts and a re-readable checks array; nothing may be missing.
        context = self.context()
        payload = to_json(context, run_checks(context))
        self.assertEqual(payload["tool"], "canopy-doctor")
        for key in ("verdict", "counts", "checks", "summary", "repo_root"):
            self.assertIn(key, payload)
        self.assertEqual(set(payload["counts"]), {PASS, WARN, FAIL})
        self.assertEqual(sum(payload["counts"].values()), len(payload["checks"]))
        self.assertTrue(all({"check", "status", "detail"} <= set(row)
                            for row in payload["checks"]))

    def test_table_and_json_carry_the_same_rows(self):
        context = self.context(elevated=False)
        checks = run_checks(context)
        table = render_table(context, checks)
        payload = to_json(context, checks)
        lines = table.splitlines()
        self.assertTrue(lines[0].startswith("Canopy doctor - "))
        table_rows = []
        for line in lines[2:]:
            if not line.strip() or line.startswith("VERDICT:"):
                continue
            table_rows.append(line.split()[0])
        json_rows = [row["check"] for row in payload["checks"]]
        self.assertEqual(table_rows, json_rows)
        self.assertEqual(len(table_rows), len(payload["checks"]))
        for row in payload["checks"]:
            line = [item for item in lines[2:] if item.split() and
                    item.split()[0] == row["check"]][0]
            self.assertIn(row["status"], line)

    def test_table_trims_output_to_one_line(self):
        responses = base_responses()
        responses[key(UCRT / "cmake.exe", "--version")] = CommandResult(
            0, "cmake version 4.5.1\nCopyright 2000-2026 Kitware, Inc.\n")
        context = self.context(runner=FakeRunner(responses))
        table = render_table(context, run_checks(context))
        cmake_row = [line for line in table.splitlines() if line.startswith("cmake")][0]
        self.assertIn("4.5.1", cmake_row)
        self.assertNotIn("Copyright", cmake_row)
        self.assertIn("VERDICT:", table)

    def test_crashing_check_becomes_warning_not_traceback(self):
        checks = run_checks(object())
        self.assertEqual(len(checks), 13)
        self.assertTrue(all(check.status == WARN for check in checks))
        self.assertTrue(all("check error" in check.detail for check in checks))

    def test_check_result_detail_is_single_line(self):
        result = CheckResult("x", PASS, "first line\nsecond line")
        self.assertEqual(result.detail, "first line")

    def test_long_detail_keeps_the_head_and_the_reason(self):
        detail = "Python 3.14.9 at " + "C:/very/long/path/" * 12 + \
            "; pip 25.0.1 -> Python 3.12 (interpreter 3.14); no pip module here"
        result = CheckResult("python", WARN, detail)
        self.assertLessEqual(len(result.detail), 140)
        self.assertTrue(result.detail.startswith("Python 3.14.9 at "))
        self.assertIn("...", result.detail)
        self.assertTrue(result.detail.endswith("no pip module here"))


if __name__ == "__main__":
    unittest.main()
