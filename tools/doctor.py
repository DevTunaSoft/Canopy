#!/usr/bin/env python3
"""Canopy host doctor: can this machine actually run the gates it cites?

The acceptance record has a ``host_doctor`` gate that could not be cited
because this tool did not exist.  The honest artefact was a saved stdout
table, which is not evidence a gate can consume.  This module exists so that
gate has a command, a schema and a refusal: when a prerequisite is missing the
doctor says so instead of letting a later step record a skip, a timeout or a
``NOT_RUN`` after hours of work.

Checks, and the failure each one prevents (all observed in this repository's
own runs or in its evidence records):

``python.version``
    The tests assume the interpreter CI pins (3.12) and use ``Path`` APIs and
    typing that need at least 3.10.  A stray 3.8 on ``PATH`` turns the suite
    into import errors or silent skips that read as green.  Below 3.10 fails;
    below 3.12 warns.

``build.compiler``
    A ``g++`` that is not on ``PATH`` turned a real Qt/C++ suite into a skip.
    The runner reported "skipped" rather than "failed", so the suite looked
    like it had run.  The compiler must resolve *and* execute.

``build.cmake``
    ``prototype/classic/CMakeLists.txt`` declares ``cmake_minimum_required``
    3.21.  An older or absent cmake fails at configure time, before a single
    translation unit is compiled, and the failure is easy to mistake for a
    source defect.

``build.ninja``
    The build and test scripts pass ``-G Ninja``.  Without the binary, cmake
    errors with "Could not create named generator Ninja" only after a long
    configure.  Warn rather than fail, because Unix Makefiles still build.

``qt.modules``
    The prototype links Qt 6.4 ``Quick`` and ``QuickControls2`` (``Test`` is
    QUIET/optional).  A missing module fails configure at the first
    ``find_package``, which is exactly the point where a host with "some Qt"
    looks usable and is not.

``vbox.manage``
    ``VBoxManage`` is how the guest is started, snapshotted and inspected.
    When it was absent, the acceptance record carried
    "host-side VBoxManage: NOT_RUN" instead of a result, and the VM-dependent
    gates could never pass.  It must resolve on ``PATH`` or be named by
    ``CANOPY_VBOXMANAGE``; an absent binary warns (CI and guest-only hosts),
    but an explicitly configured path that does not exist fails.

``vbox.vm``
    ``Canopy-Test-Plasma6`` must be registered by that exact name.  Without
    it ``startvm`` fails, or a same-named stale machine is booted and the
    evidence describes a different guest than the one that was tested.

``guest.ssh-key``
    Native gates reach the guest with ``ssh -i ~/.ssh/canopy_plasma6_ed25519
    -p 2223 canopy@127.0.0.1``.  A missing key makes every ssh/scp exit 255,
    which the run then records as "SSH did not become ready" rather than "no
    key".  Missing or empty fails; group/other-readable on POSIX warns
    because OpenSSH refuses it.

``guest.ssh-port``
    Port 2223 is the forwarded guest SSH endpoint.  A refused connection is
    what a powered-off VM looks like, so it warns; it separates "guest is
    down" from "wrong port or no forward", which otherwise costs a debugging
    cycle inside a gate that has already started.

``disk.build-space``
    Qt build trees, VM disks and evidence bundles consume tens of GiB.  A
    host with a few GiB free compiles for twenty minutes and then dies at
    link time with ENOSPC.  Below ``--min-free-gb`` (default 5) fails; below
    ``--warn-free-gb`` (default 15) warns.

Verdicts and exit codes
-----------------------
``ok``      the check ran and the host satisfies it.
``warn``    the host is degraded but the gate can still be attempted.
``fail``    the host cannot satisfy a prerequisite; the doctor exits 1.
``unknown`` the check could not be evaluated (missing probe tool, permission
            error, timeout) and the reason is in ``detail``.  It is never
            reported as ``ok`` and never silently dropped.

Exit 0 when no check failed, exit 1 when any check failed, and exit 3 when the
doctor itself could not run (bad arguments, unreadable repository, internal
error).  ``warn`` and ``unknown`` are counted in the summary line but never
change the exit code.

``--json`` writes one document, schema ``canopy.doctor/1``, with one entry per
check in ``CHECK_IDS`` order.  Each entry carries ``id``, ``title``,
``verdict``, ``detail`` and ``command`` (the argv that was executed, or null
for checks with no external command such as file, socket and disk probes).

The doctor is read-only and dependency-free: it starts nothing, writes nothing
except stdout, makes no network request beyond one local TCP connect to the
guest port, and is bounded by ``--timeout`` per command.  It is expected to run
on a host with no Qt, no VirtualBox and no network -- that is CI -- and still
produce a complete document.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

SCHEMA = "canopy.doctor/1"

OK = "ok"
WARN = "warn"
FAIL = "fail"
UNKNOWN = "unknown"
VERDICTS = (OK, WARN, FAIL, UNKNOWN)

MIN_PYTHON = (3, 10)
CI_PYTHON = (3, 12)
MIN_CMAKE = (3, 21)
DEFAULT_TIMEOUT = 5.0
SSH_PROBE_TIMEOUT = 2.0
DEFAULT_MIN_FREE_GB = 5.0
DEFAULT_WARN_FREE_GB = 15.0

DEFAULT_VM_NAME = "Canopy-Test-Plasma6"
DEFAULT_SSH_HOST = "127.0.0.1"
DEFAULT_SSH_PORT = 2223
DEFAULT_SSH_KEY_NAME = "canopy_plasma6_ed25519"
QT_CMAKE_RELPATH = Path("prototype") / "classic" / "CMakeLists.txt"

CHECK_IDS = (
    "python.version",
    "build.compiler",
    "build.cmake",
    "build.ninja",
    "qt.modules",
    "vbox.manage",
    "vbox.vm",
    "guest.ssh-key",
    "guest.ssh-port",
    "disk.build-space",
)

TITLES = {
    "python.version": "Python interpreter",
    "build.compiler": "C++ compiler (g++)",
    "build.cmake": "CMake",
    "build.ninja": "Ninja generator",
    "qt.modules": "Qt 6 modules linked by the prototype",
    "vbox.manage": "VBoxManage reachability",
    "vbox.vm": "VirtualBox guest registration",
    "guest.ssh-key": "Guest SSH key",
    "guest.ssh-port": "Guest SSH port",
    "disk.build-space": "Free disk space for a build",
}

_CMAKE_VERSION = re.compile(r"version\s+(\d+)\.(\d+)(?:\.(\d+))?", re.IGNORECASE)
_FIND_QT = re.compile(r"find_package\s*\(\s*Qt6\b([^)]*)\)", re.IGNORECASE)
_CMAKE_KEYWORDS = frozenset(
    {"REQUIRED", "QUIET", "COMPONENTS", "OPTIONAL_COMPONENTS", "CONFIG",
     "MODULE", "NO_MODULE", "GLOBAL", "VERSION", "EXACT", "NAMES"}
)


class DoctorError(RuntimeError):
    """Raised when the doctor itself cannot run; mapped to exit code 3."""


@dataclass(frozen=True)
class Probe:
    """Outcome of one bounded external command."""

    argv: tuple
    returncode: Optional[int]
    stdout: str
    stderr: str
    error: str = ""

    @property
    def ran(self) -> bool:
        return self.error == "" and self.returncode is not None

    def line(self) -> str:
        for text in (self.stdout, self.stderr):
            for raw in text.splitlines():
                if raw.strip():
                    return raw.strip()
        return ""


@dataclass(frozen=True)
class CheckResult:
    id: str
    title: str
    verdict: str
    detail: str
    command: Optional[tuple]

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "verdict": self.verdict,
            "detail": self.detail,
            "command": list(self.command) if self.command else None,
        }


def run_probe(argv: Sequence, timeout: float) -> Probe:
    """Run one command with a hard timeout; never raise."""
    argv = tuple(str(part) for part in argv)
    try:
        completed = subprocess.run(
            list(argv),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError:
        return Probe(argv, None, "", "", "not found on PATH")
    except subprocess.TimeoutExpired:
        return Probe(argv, None, "", "", "timed out after %gs" % timeout)
    except OSError as exc:
        return Probe(argv, None, "", "", "could not run: %s" % exc)
    return Probe(argv, completed.returncode, completed.stdout, completed.stderr)


def _result(check_id: str, verdict: str, detail: str, command=None) -> CheckResult:
    return CheckResult(check_id, TITLES[check_id], verdict, detail, tuple(command) if command else None)


def _version_tuple(info: Sequence) -> tuple:
    return tuple(int(part) for part in info[:3])


def _format_version(info: Sequence) -> str:
    return ".".join(str(part) for part in _version_tuple(info))


def check_python_version(version_info: Optional[Sequence] = None,
                         timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """Interpreter version the tests assume (CI pins 3.12)."""
    command = (sys.executable, "--version")
    if version_info is not None:
        info = _version_tuple(version_info)
    else:
        probe = run_probe(command, timeout)
        match = re.search(r"Python\s+(\d+)\.(\d+)\.(\d+)", probe.stdout or probe.stderr)
        if not probe.ran or match is None:
            return _result(
                "python.version", UNKNOWN,
                "could not read the interpreter version from %s: %s"
                % (sys.executable, probe.error or (probe.line() or "no version in output")),
                command)
        info = tuple(int(part) for part in match.groups())
        command = probe.argv
    if info < MIN_PYTHON:
        return _result(
            "python.version", FAIL,
            "Python %s is older than %d.%d; pathlib/typing APIs used by the "
            "suite do not exist and tests fail at import instead of running"
            % (_format_version(info), MIN_PYTHON[0], MIN_PYTHON[1]),
            command)
    if info < CI_PYTHON:
        return _result(
            "python.version", WARN,
            "Python %s is below the %d.%d interpreter CI pins; behaviour may "
            "differ from the gate that will judge the change"
            % (_format_version(info), CI_PYTHON[0], CI_PYTHON[1]),
            command)
    return _result(
        "python.version", OK,
        "Python %s (minimum %d.%d, CI %d.%d)"
        % (_format_version(info), MIN_PYTHON[0], MIN_PYTHON[1], CI_PYTHON[0], CI_PYTHON[1]),
        command)


def check_compiler(timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """g++ must resolve and execute; otherwise C++ suites report a skip."""
    exe = shutil.which("g++")
    if exe is None:
        return _result(
            "build.compiler", FAIL,
            "g++ is not on PATH; the Qt/C++ suite cannot be configured and "
            "test runners report it as skipped, not failed",
            ("g++", "--version"))
    probe = run_probe([exe, "--version"], timeout)
    if not probe.ran:
        return _result(
            "build.compiler", FAIL,
            "g++ resolves to %s but cannot run (%s)" % (exe, probe.error),
            probe.argv)
    if probe.returncode != 0:
        return _result(
            "build.compiler", FAIL,
            "g++ at %s exited %d: %s" % (exe, probe.returncode, probe.line() or "no output"),
            probe.argv)
    return _result("build.compiler", OK, probe.line() or "g++ --version succeeded", probe.argv)


def check_cmake(timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """cmake >= 3.21, the floor declared in prototype/classic/CMakeLists.txt."""
    exe = shutil.which("cmake")
    if exe is None:
        return _result(
            "build.cmake", FAIL,
            "cmake is not on PATH; prototype/classic/CMakeLists.txt cannot be "
            "configured and no target can be built",
            ("cmake", "--version"))
    probe = run_probe([exe, "--version"], timeout)
    if not probe.ran:
        return _result("build.cmake", FAIL, "cmake at %s cannot run (%s)" % (exe, probe.error), probe.argv)
    if probe.returncode != 0:
        return _result(
            "build.cmake", FAIL,
            "cmake --version exited %d: %s" % (probe.returncode, probe.line() or "no output"),
            probe.argv)
    match = _CMAKE_VERSION.search(probe.stdout)
    if match is None:
        return _result(
            "build.cmake", UNKNOWN,
            "cmake ran but its version is not parseable from %r; the 3.21 "
            "floor cannot be evaluated" % (probe.line() or "empty output",),
            probe.argv)
    found = (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))
    if found < MIN_CMAKE:
        return _result(
            "build.cmake", FAIL,
            "cmake %s is older than the %d.%d floor declared by "
            "prototype/classic/CMakeLists.txt"
            % (".".join(str(part) for part in found), MIN_CMAKE[0], MIN_CMAKE[1]),
            probe.argv)
    return _result(
        "build.cmake", OK,
        "cmake %s (floor %d.%d)" % (".".join(str(part) for part in found), MIN_CMAKE[0], MIN_CMAKE[1]),
        probe.argv)


def check_ninja(timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """Ninja is the generator the build scripts ask for."""
    exe = shutil.which("ninja")
    if exe is None:
        return _result(
            "build.ninja", WARN,
            "ninja is not on PATH; CMake falls back to another generator and "
            "scripts that pass -G Ninja fail at configure time",
            ("ninja", "--version"))
    probe = run_probe([exe, "--version"], timeout)
    if not probe.ran:
        return _result("build.ninja", WARN, "ninja at %s cannot run (%s)" % (exe, probe.error), probe.argv)
    if probe.returncode != 0:
        return _result(
            "build.ninja", WARN,
            "ninja --version exited %d: %s" % (probe.returncode, probe.line() or "no output"),
            probe.argv)
    return _result("build.ninja", OK, "ninja %s" % (probe.line() or "present"), probe.argv)


def required_qt_modules(repo: Path) -> list:
    """Modules named by REQUIRED find_package(Qt6 ...) in the prototype."""
    path = Path(repo) / QT_CMAKE_RELPATH
    text = path.read_text(encoding="utf-8", errors="replace")
    modules = []
    for match in _FIND_QT.finditer(text):
        body = match.group(1)
        if not re.search(r"\bREQUIRED\b", body, re.IGNORECASE):
            continue
        upper = body.upper()
        if "COMPONENTS" not in upper:
            continue
        tail = body[upper.index("COMPONENTS") + len("COMPONENTS"):]
        for token in tail.split():
            if token.upper() in _CMAKE_KEYWORDS:
                break
            if re.match(r"^[A-Za-z][A-Za-z0-9_]*$", token) and token not in modules:
                modules.append(token)
    return modules


def _qt_module_config(roots: Sequence[Path], module: str) -> Optional[Path]:
    """CMake config file for one module, including Debian multiarch layouts."""
    leaf = "Qt6%sConfig.cmake" % module
    for root in roots:
        direct = root / "cmake" / ("Qt6" + module) / leaf
        if direct.is_file():
            return direct
        for candidate in sorted(root.glob("*/cmake/Qt6%s/%s" % (module, leaf))):
            if candidate.is_file():
                return candidate
    return None


def _qmake_query(timeout: float):
    """Return (executable, {query: value}, probe) for the first working qmake."""
    for name in ("qmake6", "qmake"):
        exe = shutil.which(name)
        if exe is None:
            continue
        answers = {}
        probe = None
        for key in ("QT_INSTALL_PREFIX", "QT_INSTALL_LIBS", "QT_VERSION"):
            probe = run_probe([exe, "-query", key], timeout)
            if not probe.ran or probe.returncode != 0:
                break
            value = probe.stdout.strip().strip('"')
            if value:
                answers[key] = value
        return exe, answers, probe
    return None, {}, None


def check_qt_modules(repo: Path, timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """Qt modules the prototype links must be findable by CMake."""
    try:
        modules = required_qt_modules(repo)
    except OSError as exc:
        return _result(
            "qt.modules", UNKNOWN,
            "cannot read %s, so the required Qt modules are undetermined: %s"
            % (QT_CMAKE_RELPATH.as_posix(), exc),
            None)
    if not modules:
        return _result(
            "qt.modules", UNKNOWN,
            "no REQUIRED find_package(Qt6 ... COMPONENTS ...) line in %s; "
            "the required module set is undetermined" % QT_CMAKE_RELPATH.as_posix(),
            None)

    qmake, answers, qmake_probe = _qmake_query(timeout)
    pkgconfig = shutil.which("pkg-config")
    roots = []
    for key in ("QT_INSTALL_PREFIX", "QT_INSTALL_LIBS"):
        value = answers.get(key)
        if not value:
            continue
        base = Path(value)
        roots.extend([base, base / "lib", base / "lib64"])
        if key == "QT_INSTALL_LIBS":
            roots.insert(0, base)

    found, missing = {}, []
    for module in modules:
        config = _qt_module_config(roots, module)
        if config is not None:
            found[module] = str(config)
            continue
        if pkgconfig is not None:
            probe = run_probe([pkgconfig, "--exists", "Qt6" + module], timeout)
            if probe.ran and probe.returncode == 0:
                found[module] = "pkg-config"
                continue
        missing.append(module)

    if missing and qmake is None and pkgconfig is None:
        return _result(
            "qt.modules", UNKNOWN,
            "no Qt probe available (qmake6, qmake and pkg-config are all "
            "absent); required modules %s are undetermined" % ", ".join(modules),
            None)
    if missing and qmake is not None and not answers and pkgconfig is None:
        return _result(
            "qt.modules", UNKNOWN,
            "qmake exists but 'qmake -query' failed (%s), and pkg-config is "
            "absent; required modules %s are undetermined"
            % ((qmake_probe.error if qmake_probe and qmake_probe.error else "no output"), ", ".join(modules)),
            qmake_probe.argv if qmake_probe else None)

    version = answers.get("QT_VERSION")
    suffix = " (Qt %s)" % version if version else ""
    if missing:
        return _result(
            "qt.modules", FAIL,
            "missing required Qt6 module(s): %s%s; CMake configure stops at "
            "find_package" % (", ".join(missing), suffix),
            qmake_probe.argv if qmake_probe else None)
    return _result(
        "qt.modules", OK,
        "Qt6 modules present: %s%s" % (", ".join(modules), suffix),
        qmake_probe.argv if qmake_probe else None)


def _vbox_executable():
    """(path or None, explicitly_configured) from CANOPY_VBOXMANAGE or PATH."""
    configured = os.environ.get("CANOPY_VBOXMANAGE")
    if configured:
        return Path(os.path.expanduser(configured)), True
    found = shutil.which("VBoxManage")
    if found:
        return Path(found), False
    return None, False


def check_vbox_manage(timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """VBoxManage must resolve and answer --version."""
    exe, configured = _vbox_executable()
    if exe is None:
        return _result(
            "vbox.manage", WARN,
            "VBoxManage is not on PATH and CANOPY_VBOXMANAGE is unset; VM "
            "boot, snapshot and guest checks cannot be cited and will be "
            "recorded NOT_RUN",
            ("VBoxManage", "--version"))
    if not exe.exists():
        return _result(
            "vbox.manage", FAIL if configured else WARN,
            "VBoxManage was configured as %s but does not exist; VM-dependent "
            "gates cannot run" % exe,
            (str(exe), "--version"))
    probe = run_probe([str(exe), "--version"], timeout)
    if not probe.ran:
        verdict = UNKNOWN if "timed out" in probe.error else FAIL
        return _result(
            "vbox.manage", verdict,
            "VBoxManage at %s could not be evaluated (%s)" % (exe, probe.error),
            probe.argv)
    if probe.returncode != 0:
        return _result(
            "vbox.manage", FAIL,
            "VBoxManage --version exited %d: %s"
            % (probe.returncode, probe.line() or "no output"),
            probe.argv)
    return _result("vbox.manage", OK, "VirtualBox %s" % (probe.line() or "present"), probe.argv)


def check_vbox_vm(timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """The named guest must be registered; registration needs no VM start."""
    exe, _configured = _vbox_executable()
    vm_name = os.environ.get("CANOPY_VM_NAME", DEFAULT_VM_NAME)
    if exe is None:
        return _result(
            "vbox.vm", UNKNOWN,
            "VBoxManage is unavailable, so registration of %r is undetermined" % vm_name,
            ("VBoxManage", "list", "vms"))
    if not exe.exists():
        return _result(
            "vbox.vm", UNKNOWN,
            "configured VBoxManage %s does not exist, so registration of %r "
            "is undetermined" % (exe, vm_name),
            (str(exe), "list", "vms"))
    probe = run_probe([str(exe), "list", "vms"], timeout)
    if not probe.ran:
        return _result(
            "vbox.vm", UNKNOWN,
            "could not enumerate VMs (%s); registration of %r is undetermined"
            % (probe.error, vm_name),
            probe.argv)
    if probe.returncode != 0:
        return _result(
            "vbox.vm", UNKNOWN,
            "VBoxManage list vms exited %d: %s"
            % (probe.returncode, probe.line() or "no output"),
            probe.argv)
    names = re.findall(r'"([^"]+)"\s*\{', probe.stdout)
    if vm_name in names:
        return _result("vbox.vm", OK, "guest %r is registered" % vm_name, probe.argv)
    return _result(
        "vbox.vm", WARN,
        "guest %r is not registered (%d VM(s): %s); startvm would fail or "
        "boot a different machine"
        % (vm_name, len(names), ", ".join(names) if names else "none"),
        probe.argv)


def ssh_key_path() -> Path:
    configured = os.environ.get("CANOPY_SSH_KEY")
    if configured:
        return Path(os.path.expanduser(configured))
    return Path.home() / ".ssh" / DEFAULT_SSH_KEY_NAME


def check_ssh_key() -> CheckResult:
    """The guest key must exist, be a regular file and be non-empty."""
    path = ssh_key_path()
    if not path.exists():
        return _result(
            "guest.ssh-key", FAIL,
            "guest SSH key not found at %s; ssh/scp exit 255 before reaching "
            "the guest (set CANOPY_SSH_KEY to override)" % path,
            None)
    if not path.is_file():
        return _result("guest.ssh-key", FAIL, "%s is not a regular file" % path, None)
    try:
        size = path.stat().st_size
    except OSError as exc:
        return _result("guest.ssh-key", UNKNOWN, "cannot stat %s: %s" % (path, exc), None)
    if size == 0:
        return _result("guest.ssh-key", FAIL, "guest SSH key %s is empty" % path, None)
    if os.name == "posix":
        mode = path.stat().st_mode & 0o777
        if mode & 0o077:
            return _result(
                "guest.ssh-key", WARN,
                "guest SSH key %s has mode %04o; OpenSSH refuses keys readable "
                "by group or other" % (path, mode),
                None)
    return _result("guest.ssh-key", OK, "guest SSH key present at %s (%d bytes)" % (path, size), None)


def check_ssh_port() -> CheckResult:
    """One local TCP connect; a closed port means the guest is not up."""
    host = os.environ.get("CANOPY_SSH_HOST", DEFAULT_SSH_HOST)
    raw_port = os.environ.get("CANOPY_SSH_PORT", str(DEFAULT_SSH_PORT))
    try:
        port = int(raw_port)
        if not 0 < port < 65536:
            raise ValueError("out of range")
    except ValueError:
        return _result(
            "guest.ssh-port", FAIL,
            "CANOPY_SSH_PORT=%r is not a TCP port; the guest endpoint cannot "
            "be determined" % raw_port,
            None)
    try:
        with socket.create_connection((host, port), timeout=SSH_PROBE_TIMEOUT):
            pass
    except ConnectionRefusedError:
        return _result(
            "guest.ssh-port", WARN,
            "connection refused at %s:%d; the guest is powered off or the "
            "forward is not configured" % (host, port),
            None)
    except socket.timeout:
        return _result(
            "guest.ssh-port", WARN,
            "timed out after %gs connecting to %s:%d; the guest may be off, "
            "paused or unreachable" % (SSH_PROBE_TIMEOUT, host, port),
            None)
    except OSError as exc:
        return _result(
            "guest.ssh-port", WARN,
            "could not connect to %s:%d (%s); the guest endpoint is not ready"
            % (host, port, exc),
            None)
    return _result("guest.ssh-port", OK, "guest SSH port reachable at %s:%d" % (host, port), None)


def check_disk_space(repo: Path, min_free_gb: float, warn_free_gb: float) -> CheckResult:
    """Free space for a Qt build tree; ENOSPC at link time wastes the build."""
    try:
        usage = shutil.disk_usage(str(repo))
    except OSError as exc:
        return _result(
            "disk.build-space", UNKNOWN,
            "cannot measure free space at %s: %s" % (repo, exc),
            None)
    free_gb = usage.free / (1024 ** 3)
    detail = "%.1f GiB free at %s (fail below %.0f GiB, warn below %.0f GiB)" % (
        free_gb, repo, min_free_gb, warn_free_gb)
    if free_gb < min_free_gb:
        return _result("disk.build-space", FAIL, detail, None)
    if free_gb < warn_free_gb:
        return _result("disk.build-space", WARN, detail, None)
    return _result("disk.build-space", OK, detail, None)


CHECKS = {
    "python.version": lambda repo, timeout, min_gb, warn_gb: check_python_version(timeout=timeout),
    "build.compiler": lambda repo, timeout, min_gb, warn_gb: check_compiler(timeout),
    "build.cmake": lambda repo, timeout, min_gb, warn_gb: check_cmake(timeout),
    "build.ninja": lambda repo, timeout, min_gb, warn_gb: check_ninja(timeout),
    "qt.modules": lambda repo, timeout, min_gb, warn_gb: check_qt_modules(repo, timeout),
    "vbox.manage": lambda repo, timeout, min_gb, warn_gb: check_vbox_manage(timeout),
    "vbox.vm": lambda repo, timeout, min_gb, warn_gb: check_vbox_vm(timeout),
    "guest.ssh-key": lambda repo, timeout, min_gb, warn_gb: check_ssh_key(),
    "guest.ssh-port": lambda repo, timeout, min_gb, warn_gb: check_ssh_port(),
    "disk.build-space": lambda repo, timeout, min_gb, warn_gb: check_disk_space(repo, min_gb, warn_gb),
}


def run_checks(repo: Path, timeout: float, min_free_gb: float, warn_free_gb: float) -> list:
    """Run every declared check; a crashing check becomes unknown, never absent."""
    results = []
    for check_id in CHECK_IDS:
        try:
            result = CHECKS[check_id](Path(repo), timeout, min_free_gb, warn_free_gb)
        except Exception as exc:  # a broken check must not take the doctor down
            result = _result(
                check_id, UNKNOWN,
                "check raised %s: %s" % (type(exc).__name__, exc),
                None)
        if result.id != check_id:
            raise DoctorError("check %s returned id %r" % (check_id, result.id))
        if result.verdict not in VERDICTS:
            raise DoctorError("check %s returned verdict %r" % (check_id, result.verdict))
        if not result.detail.strip():
            raise DoctorError("check %s returned an empty detail" % check_id)
        results.append(result)
    if tuple(item.id for item in results) != CHECK_IDS:
        raise DoctorError("check set does not match CHECK_IDS")
    return results


def summarize(results: Sequence[CheckResult]) -> dict:
    counts = {verdict: 0 for verdict in VERDICTS}
    for result in results:
        counts[result.verdict] += 1
    counts["total"] = len(results)
    return counts


def exit_code_for(results: Sequence[CheckResult]) -> int:
    return 1 if any(result.verdict == FAIL for result in results) else 0


def build_document(repo: Path, results: Sequence[CheckResult], code: int) -> dict:
    counts = summarize(results)
    return {
        "schema": SCHEMA,
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "host": {
            "platform": sys.platform,
            "python": _format_version(sys.version_info),
            "repo": str(repo),
        },
        "checks": [result.as_dict() for result in results],
        "summary": counts,
        "exit_code": code,
    }


def render_text(repo: Path, results: Sequence[CheckResult], code: int) -> str:
    width = max(len(result.id) for result in results)
    lines = [
        "canopy host doctor (%s)" % SCHEMA,
        "repo: %s" % repo,
        "",
    ]
    for result in results:
        lines.append("  %-5s %-*s  %s" % (result.verdict, width, result.id, result.detail))
    counts = summarize(results)
    lines.append("")
    lines.append(
        "summary: %d ok, %d warn, %d fail, %d unknown (%d checks)"
        % (counts[OK], counts[WARN], counts[FAIL], counts[UNKNOWN], counts["total"]))
    if counts[FAIL]:
        lines.append("result: FAIL (%d failed check(s)) - exit %d" % (counts[FAIL], code))
    else:
        lines.append("result: PASS - exit %d" % code)
    return "\n".join(lines)


class _Parser(argparse.ArgumentParser):
    """Argument errors are tool failures (exit 3), not usage-only exits."""

    def error(self, message):
        raise DoctorError(message)


def _abort(reason: str, as_json: bool) -> int:
    print("doctor: %s" % reason, file=sys.stderr)
    if as_json:
        print(json.dumps({
            "schema": SCHEMA,
            "error": reason,
            "checks": [],
            "summary": {"ok": 0, "warn": 0, "fail": 0, "unknown": 0, "total": 0},
            "exit_code": 3,
        }, indent=2))
    return 3


def default_repo() -> Path:
    return Path(__file__).resolve().parents[1]


def main(argv: Optional[Sequence] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    parser = _Parser(description="Check this host can run Canopy's build and guest gates.")
    parser.add_argument("--json", action="store_true", help="emit %s on stdout" % SCHEMA)
    parser.add_argument("--repo", default=None, help="repository root to inspect")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                        help="per-command timeout in seconds (default %g)" % DEFAULT_TIMEOUT)
    parser.add_argument("--min-free-gb", type=float, default=DEFAULT_MIN_FREE_GB,
                        help="free space below which the build check fails")
    parser.add_argument("--warn-free-gb", type=float, default=DEFAULT_WARN_FREE_GB,
                        help="free space below which the build check warns")
    try:
        args = parser.parse_args(argv)
        if args.timeout <= 0:
            raise DoctorError("--timeout must be positive")
        if args.min_free_gb < 0 or args.warn_free_gb < args.min_free_gb:
            raise DoctorError("--warn-free-gb must be >= --min-free-gb >= 0")
        repo = Path(args.repo).expanduser().resolve() if args.repo else default_repo()
        if not repo.is_dir():
            raise DoctorError("repository root %s is not a directory" % repo)
        results = run_checks(repo, args.timeout, args.min_free_gb, args.warn_free_gb)
        code = exit_code_for(results)
        if args.json:
            print(json.dumps(build_document(repo, results, code), indent=2))
        else:
            print(render_text(repo, results, code))
        return code
    except DoctorError as exc:
        return _abort(str(exc), as_json)
    except Exception as exc:  # never a bare traceback with no exit contract
        return _abort("internal error: %s: %s" % (type(exc).__name__, exc), as_json)


if __name__ == "__main__":
    sys.exit(main())
