#!/usr/bin/env python3
"""Canopy host doctor: can this machine actually run the gates it cites?

The acceptance record has a ``host_doctor`` gate that could not be cited
because this tool did not exist; its only honest artefact was a saved stdout
table, which no gate can consume.  ``docs/ACCEPTANCE_RUNBOOK.md`` already names
the row ids, the single flag ``--json`` and the environment overrides this tool
honours.  The tool follows that contract, so a run can cite rows instead of
describing them.

Thirteen checks, and the failure each one prevents (all observed in this
repository's runs or in its evidence records):

``python``
    The tests assume the interpreter CI pins (3.12) and use APIs that need at
    least 3.10.  A stray 3.8 turns the suite into import errors or silent
    skips.  The ``pip`` bound to this interpreter is checked too: a pip from
    another interpreter installed nothing and the suite still reported the
    dependency present.  Below 3.10 fails; below 3.12 or a foreign pip warns.

``git``
    Every SHA the evidence records must be read from the checkout that was
    built.  A missing git, or a worktree whose ``rev-parse --show-toplevel`` is
    a different checkout, makes the recorded SHA describe another tree.

``tree``
    Uncommitted or untracked paths mean the tree that ran is not the commit
    that will be named.  A bundle claiming a commit over a dirty tree is false
    evidence, so the row warns.

``compiler``
    A ``g++`` that is not on ``PATH`` turned a real Qt/C++ suite into a skip.
    The runner reported "skipped", not "failed", so the suite looked run.
    Found outside MSYS2 UCRT64 warns, because the binary tested is not the one
    the procedure builds with.

``cmake``
    ``prototype/classic/CMakeLists.txt`` declares a 3.21 floor; older or absent
    cmake fails at configure before a single translation unit is compiled.

``ninja``
    The build scripts pass ``-G Ninja``.  Absent warns (Makefiles still build)
    but the ninja command line fails only after a long configure.

``qt``
    The prototype links Qt 6.4 ``Quick`` and ``QuickControls2`` (``Test`` is
    QUIET/optional).  A missing module fails ``find_package`` at configure --
    the point where "some Qt" looks usable and is not.  No usable host Qt
    warns: a guest capture does not need it, host Qt work does.

``rust``
    ``rust/rust-toolchain.toml`` pins a channel.  An absent rustc, or one from
    another channel, makes ``cargo test`` compile something other than the
    pinned toolchain, so the Rust gate measures the wrong thing.

``disk``
    Qt build trees, VM disks and evidence bundles consume tens of GiB.  Under
    10 GiB warns (captures still fit), under 2 GiB fails; otherwise the build
    dies at link time with ENOSPC after a full compile.

``lock``
    The host build lock means a build owns the tree.  A live lock warns "wait";
    a stale one warns "clear it with the lock tool", never by hand.  An
    unreadable lock is unknown, not "free".

``vm-key``
    Native gates reach the guest with
    ``ssh -i ~/.ssh/canopy_plasma6_ed25519 -p 2223 canopy@127.0.0.1``.  Without
    the key every ssh/scp exits 255 and the run records "SSH did not become
    ready" instead of "no key".  Missing or too-open keys warn; the runbook
    marks this row not tolerable for a run even though it does not fail the
    machine check.

``vm``
    VBoxManage must resolve and answer, ``Canopy-Test-Plasma6`` must be
    registered under that exact name, and the forwarded guest port must accept
    a local TCP connection.  When VBoxManage was absent the record carried
    "host-side VBoxManage: NOT_RUN"; an unregistered name boots a different
    machine; a closed port is a powered-off guest.

``elevated``
    Elevation-only steps (``powercfg``, ``schtasks``, WSL setup) fail or hang
    without it.  Warn when not elevated; unknown when the check cannot be
    evaluated (no PowerShell, or a platform without this notion).

Verdicts and exit codes
-----------------------
``ok``      the check ran and the host satisfies it.
``warn``    degraded, or a row the runbook marks not tolerable for a run.
``fail``    the host cannot do the work at all; the doctor exits 1.
``unknown`` the check could not be evaluated (missing probe tool, unreadable
            file, timeout) and the reason is in ``detail``.  It is never
            reported as ``ok`` and never silently dropped.

Exit 0 when no check failed, 1 when any check failed, and 3 when the doctor
itself could not run (bad arguments, unreadable repository, internal error).
``warn`` and ``unknown`` are counted in the summary line and never change the
exit code; the runbook's "not tolerable" WARNs stop a run by policy, not here.

``--json`` is the only flag.  It writes one document, schema
``canopy.doctor/1``, with one entry per check in ``CHECK_IDS`` order.  Each
entry carries ``id``, ``title``, ``verdict``, ``detail`` and ``command`` (the
argv that was executed, or null for probes with no external command such as
file, socket and disk reads).

The doctor is read-only and dependency-free: it starts no VM, writes no file,
installs nothing, and makes no network request beyond one local TCP connect to
the guest port.  Every command is timeout-bounded, so it produces a complete
document on a host with no Qt, no VirtualBox and no network -- that is CI.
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
MIN_FREE_GB = 2.0
WARN_FREE_GB = 10.0
LOCK_STALE_SECONDS = 4 * 3600

DEFAULT_VM_NAME = "Canopy-Test-Plasma6"
SSH_HOST = "127.0.0.1"
SSH_PORT = 2223
DEFAULT_SSH_KEY_NAME = "canopy_plasma6_ed25519"
QT_CMAKE_RELPATH = Path("prototype") / "classic" / "CMakeLists.txt"
RUST_TOOLCHAIN_RELPATH = Path("rust") / "rust-toolchain.toml"

CHECK_IDS = (
    "python",
    "git",
    "tree",
    "cmake",
    "ninja",
    "compiler",
    "qt",
    "rust",
    "disk",
    "lock",
    "vm-key",
    "vm",
    "elevated",
)

TITLES = {
    "python": "Python interpreter and its pip",
    "git": "git and the checkout it names",
    "tree": "uncommitted or untracked paths",
    "cmake": "CMake",
    "ninja": "Ninja generator",
    "compiler": "C++ compiler (g++)",
    "qt": "Qt 6 modules linked by the prototype",
    "rust": "pinned Rust toolchain",
    "disk": "free disk space",
    "lock": "host build lock",
    "vm-key": "guest SSH key",
    "vm": "VirtualBox guest and its SSH port",
    "elevated": "shell elevation",
}

_CMAKE_VERSION = re.compile(r"version\s+(\d+)\.(\d+)(?:\.(\d+))?", re.IGNORECASE)
_PY_VERSION = re.compile(r"Python\s+(\d+)\.(\d+)\.(\d+)", re.IGNORECASE)
_PIP_INTERPRETER = re.compile(r"\(python\s+(\d+)\.(\d+)", re.IGNORECASE)
_RUSTC_VERSION = re.compile(r"rustc\s+(\d+\.\d+\.\d+)")
_RUST_CHANNEL = re.compile(r'^\s*channel\s*=\s*"([^"]+)"', re.MULTILINE)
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


def _ucrt64_note(exe: str) -> str:
    """Note when a tool resolves outside the configured MSYS2 UCRT64 prefix."""
    configured = os.environ.get("CANOPY_UCRT64_BIN")
    if not configured:
        return ""
    try:
        Path(exe).resolve().relative_to(Path(configured).expanduser().resolve())
    except ValueError:
        return "found outside CANOPY_UCRT64_BIN (%s)" % exe
    return ""


def check_python(version_info: Optional[Sequence] = None,
                 pip_probe: Optional[Probe] = None,
                 timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """Interpreter version the tests assume, and the pip bound to it."""
    command = (sys.executable, "--version")
    if version_info is not None:
        info = tuple(int(part) for part in version_info[:3])
    else:
        probe = run_probe(command, timeout)
        match = _PY_VERSION.search(probe.stdout or probe.stderr)
        if not probe.ran or match is None:
            return _result(
                "python", UNKNOWN,
                "could not read the interpreter version from %s: %s"
                % (sys.executable, probe.error or (probe.line() or "no version in output")),
                command)
        info = tuple(int(part) for part in match.groups())
        command = probe.argv

    if info < MIN_PYTHON:
        return _result(
            "python", FAIL,
            "Python %s is older than %d.%d; APIs used by the suite do not "
            "exist and tests fail at import instead of running"
            % (".".join(map(str, info)), MIN_PYTHON[0], MIN_PYTHON[1]),
            command)

    pip = pip_probe if pip_probe is not None else run_probe(
        [sys.executable, "-m", "pip", "--version"], timeout)
    notes = []
    if not pip.ran:
        notes.append("pip could not be queried (%s)" % pip.error)
    elif pip.returncode != 0:
        notes.append("no pip for this interpreter")
    else:
        found = _PIP_INTERPRETER.search(pip.stdout)
        if found and (int(found.group(1)), int(found.group(2))) != info[:2]:
            notes.append("pip belongs to python %s.%s" % found.groups())
    if info < CI_PYTHON:
        notes.append("below the %d.%d interpreter CI pins" % (CI_PYTHON[0], CI_PYTHON[1]))

    version = "Python %s (minimum %d.%d, CI %d.%d)" % (
        ".".join(map(str, info)), MIN_PYTHON[0], MIN_PYTHON[1], CI_PYTHON[0], CI_PYTHON[1])
    if notes:
        return _result("python", WARN, "%s; %s" % (version, "; ".join(notes)), command)
    return _result("python", OK, version, command)


def check_git(repo: Path, timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """git must exist and name this checkout as its worktree root."""
    exe = shutil.which("git")
    if exe is None:
        return _result(
            "git", FAIL,
            "git is not on PATH; no commit, tree or status can be read, so any "
            "SHA in the evidence would be unverifiable",
            ("git", "rev-parse", "--show-toplevel"))
    version_probe = run_probe([exe, "--version"], timeout)
    top = run_probe([exe, "rev-parse", "--show-toplevel"], timeout)
    if not top.ran:
        verdict = UNKNOWN if "timed out" in top.error else FAIL
        return _result("git", verdict, "git rev-parse failed: %s" % top.error, top.argv)
    if top.returncode != 0:
        return _result(
            "git", FAIL,
            "%s is not a git worktree: %s"
            % (repo, top.line() or "rev-parse exited %d" % top.returncode),
            top.argv)
    root = top.stdout.strip()
    if os.path.normcase(os.path.realpath(root)) != os.path.normcase(os.path.realpath(str(repo))):
        return _result(
            "git", WARN,
            "repository root is %s, not %s; every SHA recorded here describes "
            "another checkout" % (root, repo),
            top.argv)
    version = version_probe.line().replace("git version ", "") or "present"
    return _result("git", OK, "git %s; worktree root is %s" % (version, root), top.argv)


def check_tree(repo: Path, timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """A dirty tree means the run is not the commit it will name."""
    exe = shutil.which("git")
    if exe is None:
        return _result(
            "tree", UNKNOWN,
            "git is unavailable, so tracked/untracked state is undetermined",
            ("git", "status", "--porcelain"))
    probe = run_probe([exe, "status", "--porcelain"], timeout)
    if not probe.ran:
        return _result("tree", UNKNOWN, "git status could not be evaluated: %s" % probe.error, probe.argv)
    if probe.returncode != 0:
        return _result(
            "tree", UNKNOWN,
            "git status exited %d: %s" % (probe.returncode, probe.line() or "no output"),
            probe.argv)
    entries = [line for line in probe.stdout.splitlines() if line.strip()]
    if not entries:
        return _result("tree", OK, "worktree is clean", probe.argv)
    sample = ", ".join(entry[3:].strip() or entry.strip() for entry in entries[:3])
    more = "" if len(entries) <= 3 else " (+%d more)" % (len(entries) - 3)
    return _result(
        "tree", WARN,
        "%d uncommitted or untracked path(s): %s%s; the tree that runs is not "
        "the commit that will be named" % (len(entries), sample, more),
        probe.argv)


def check_compiler(timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """g++ must resolve and execute; otherwise C++ suites report a skip."""
    exe = shutil.which("g++")
    if exe is None:
        return _result(
            "compiler", FAIL,
            "g++ is not on PATH; the Qt/C++ suite cannot be configured and "
            "test runners report it as skipped, not failed",
            ("g++", "--version"))
    probe = run_probe([exe, "--version"], timeout)
    if not probe.ran:
        return _result("compiler", FAIL, "g++ resolves to %s but cannot run (%s)" % (exe, probe.error), probe.argv)
    if probe.returncode != 0:
        return _result(
            "compiler", FAIL,
            "g++ at %s exited %d: %s" % (exe, probe.returncode, probe.line() or "no output"),
            probe.argv)
    note = _ucrt64_note(exe)
    if note:
        return _result("compiler", WARN, "%s; %s" % (probe.line(), note), probe.argv)
    return _result("compiler", OK, probe.line() or "g++ --version succeeded", probe.argv)


def check_cmake(timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """cmake >= 3.21, the floor declared in prototype/classic/CMakeLists.txt."""
    exe = shutil.which("cmake")
    if exe is None:
        return _result(
            "cmake", FAIL,
            "cmake is not on PATH; prototype/classic/CMakeLists.txt cannot be "
            "configured and no target can be built",
            ("cmake", "--version"))
    probe = run_probe([exe, "--version"], timeout)
    if not probe.ran:
        return _result("cmake", FAIL, "cmake at %s cannot run (%s)" % (exe, probe.error), probe.argv)
    if probe.returncode != 0:
        return _result(
            "cmake", FAIL,
            "cmake --version exited %d: %s" % (probe.returncode, probe.line() or "no output"),
            probe.argv)
    match = _CMAKE_VERSION.search(probe.stdout)
    if match is None:
        return _result(
            "cmake", UNKNOWN,
            "cmake ran but its version is not parseable from %r; the 3.21 "
            "floor cannot be evaluated" % (probe.line() or "empty output",),
            probe.argv)
    found = (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))
    version = ".".join(str(part) for part in found)
    if found < MIN_CMAKE:
        return _result(
            "cmake", FAIL,
            "cmake %s is older than the %d.%d floor declared by "
            "prototype/classic/CMakeLists.txt" % (version, MIN_CMAKE[0], MIN_CMAKE[1]),
            probe.argv)
    note = _ucrt64_note(exe)
    detail = "cmake %s (floor %d.%d)" % (version, MIN_CMAKE[0], MIN_CMAKE[1])
    if note:
        return _result("cmake", WARN, "%s; %s" % (detail, note), probe.argv)
    return _result("cmake", OK, detail, probe.argv)


def check_ninja(timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """Ninja is the generator the build scripts ask for."""
    exe = shutil.which("ninja")
    if exe is None:
        return _result(
            "ninja", WARN,
            "ninja is not on PATH; CMake falls back to another generator and "
            "scripts that pass -G Ninja fail at configure time",
            ("ninja", "--version"))
    probe = run_probe([exe, "--version"], timeout)
    if not probe.ran:
        return _result("ninja", WARN, "ninja at %s cannot run (%s)" % (exe, probe.error), probe.argv)
    if probe.returncode != 0:
        return _result(
            "ninja", WARN,
            "ninja --version exited %d: %s" % (probe.returncode, probe.line() or "no output"),
            probe.argv)
    note = _ucrt64_note(exe)
    detail = "ninja %s" % (probe.line() or "present")
    if note:
        return _result("ninja", WARN, "%s; %s" % (detail, note), probe.argv)
    return _result("ninja", OK, detail, probe.argv)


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


def check_qt(repo: Path, timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """Qt modules the prototype links must be findable; host Qt is optional."""
    try:
        modules = required_qt_modules(repo)
    except OSError as exc:
        return _result(
            "qt", UNKNOWN,
            "cannot read %s, so the required Qt modules are undetermined: %s"
            % (QT_CMAKE_RELPATH.as_posix(), exc),
            None)
    if not modules:
        return _result(
            "qt", UNKNOWN,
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
        if key == "QT_INSTALL_LIBS":
            roots.insert(0, base)
        roots.extend([base, base / "lib", base / "lib64"])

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
            "qt", UNKNOWN,
            "no Qt probe available (qmake6, qmake and pkg-config are all "
            "absent); required modules %s are undetermined" % ", ".join(modules),
            None)
    if missing and qmake is not None and not answers and pkgconfig is None:
        return _result(
            "qt", UNKNOWN,
            "qmake exists but 'qmake -query' failed (%s), and pkg-config is "
            "absent; required modules %s are undetermined"
            % ((qmake_probe.error if qmake_probe and qmake_probe.error else "no output"), ", ".join(modules)),
            qmake_probe.argv if qmake_probe else None)

    version = answers.get("QT_VERSION")
    suffix = " (Qt %s)" % version if version else ""
    if missing:
        return _result(
            "qt", WARN,
            "no usable Qt for this prototype: missing Qt6 module(s) %s%s; "
            "CMake configure stops at find_package (host Qt work is blocked, "
            "a guest capture is not)" % (", ".join(missing), suffix),
            qmake_probe.argv if qmake_probe else None)
    return _result(
        "qt", OK,
        "Qt6 modules present: %s%s" % (", ".join(modules), suffix),
        qmake_probe.argv if qmake_probe else None)


def check_rust(repo: Path, timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """rustc must match the channel pinned by rust/rust-toolchain.toml."""
    toolchain = Path(repo) / RUST_TOOLCHAIN_RELPATH
    try:
        text = toolchain.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return _result(
            "rust", WARN,
            "no pinned toolchain at %s; cargo test would use whatever rustc "
            "is first on PATH" % RUST_TOOLCHAIN_RELPATH.as_posix(),
            ("rustc", "--version"))
    match = _RUST_CHANNEL.search(text)
    channel = match.group(1) if match else ""
    rustc = shutil.which("rustc")
    if rustc is None:
        return _result(
            "rust", WARN,
            "rustc is not on PATH; pinned channel %s cannot be satisfied and "
            "the Rust gate cannot run" % (channel or "(none parsed)"),
            ("rustc", "--version"))
    probe = run_probe([rustc, "--version"], timeout)
    if not probe.ran:
        return _result(
            "rust", UNKNOWN if "timed out" in probe.error else WARN,
            "rustc at %s could not be evaluated: %s" % (rustc, probe.error),
            probe.argv)
    if probe.returncode != 0:
        return _result(
            "rust", WARN,
            "rustc --version exited %d: %s" % (probe.returncode, probe.line() or "no output"),
            probe.argv)
    installed = _RUSTC_VERSION.search(probe.stdout)
    installed_text = installed.group(1) if installed else (probe.line() or "unknown")
    if not channel:
        return _result(
            "rust", WARN,
            "rustc %s is installed but %s pins no channel"
            % (installed_text, RUST_TOOLCHAIN_RELPATH.as_posix()),
            probe.argv)
    if not installed_text.startswith(channel):
        return _result(
            "rust", WARN,
            "rustc %s does not match pinned channel %s; cargo test would "
            "compile with a different toolchain" % (installed_text, channel),
            probe.argv)
    return _result("rust", OK, "rustc %s matches pinned %s" % (installed_text, channel), probe.argv)


def check_disk(repo: Path, free_bytes: Optional[int] = None) -> CheckResult:
    """Free space for a build; ENOSPC at link time wastes the whole compile."""
    if free_bytes is None:
        try:
            free_bytes = shutil.disk_usage(str(repo)).free
        except OSError as exc:
            return _result("disk", UNKNOWN, "cannot measure free space at %s: %s" % (repo, exc), None)
    free_gb = free_bytes / (1024 ** 3)
    detail = "%.1f GiB free at %s (fail below %.0f GiB, warn below %.0f GiB)" % (
        free_gb, repo, MIN_FREE_GB, WARN_FREE_GB)
    if free_gb < MIN_FREE_GB:
        return _result("disk", FAIL, detail, None)
    if free_gb < WARN_FREE_GB:
        return _result("disk", WARN, detail, None)
    return _result("disk", OK, detail, None)


def check_lock(now: Optional[float] = None) -> CheckResult:
    """A live or stale host build lock; never clear it by hand."""
    configured = os.environ.get("CANOPY_BUILD_LOCK")
    path = Path(os.path.expanduser(configured)) if configured else Path.home() / "scratch" / "build.lock"
    if not path.exists():
        return _result("lock", OK, "no build lock at %s" % path, None)
    try:
        stat = path.stat()
    except OSError as exc:
        return _result("lock", UNKNOWN, "cannot stat build lock %s: %s" % (path, exc), None)
    age = max(0.0, (now if now is not None else time.time()) - stat.st_mtime)
    hours = age / 3600.0
    if age > LOCK_STALE_SECONDS:
        return _result(
            "lock", WARN,
            "stale build lock %s (%.1fh old); clear it with the lock tool "
            "before building, never by hand" % (path, hours),
            None)
    return _result(
        "lock", WARN,
        "build lock %s is held (%.1fh old); a build owns this tree, wait for "
        "it" % (path, hours),
        None)


def check_vm_key() -> CheckResult:
    """The guest key must exist, be a regular file and be non-empty."""
    configured = os.environ.get("CANOPY_SSH_KEY")
    path = (Path(os.path.expanduser(configured)) if configured
            else Path.home() / ".ssh" / DEFAULT_SSH_KEY_NAME)
    if not path.exists():
        return _result(
            "vm-key", WARN,
            "no guest SSH key at %s; ssh/scp exit 255 before reaching the "
            "guest and gate 1 cannot run (set CANOPY_SSH_KEY to override)" % path,
            None)
    if not path.is_file():
        return _result("vm-key", WARN, "%s is not a regular file" % path, None)
    try:
        stat = path.stat()
    except OSError as exc:
        return _result("vm-key", UNKNOWN, "cannot stat %s: %s" % (path, exc), None)
    if stat.st_size == 0:
        return _result("vm-key", WARN, "guest SSH key %s is empty" % path, None)
    if os.name == "posix":
        mode = stat.st_mode & 0o777
        if mode & 0o077:
            return _result(
                "vm-key", WARN,
                "guest SSH key %s has mode %04o; OpenSSH refuses keys readable "
                "by group or other" % (path, mode),
                None)
    return _result("vm-key", OK, "guest SSH key present at %s (%d bytes)" % (path, stat.st_size), None)


def _port_probe(host: str, port: int):
    """(reachable, detail) for one local TCP connect; never raises."""
    try:
        with socket.create_connection((host, port), timeout=SSH_PROBE_TIMEOUT):
            pass
    except ConnectionRefusedError:
        return False, "port %d refused (guest powered off or forward missing)" % port
    except socket.timeout:
        return False, "port %d timed out after %gs (guest off, paused or unreachable)" % (port, SSH_PROBE_TIMEOUT)
    except OSError as exc:
        return False, "port %d unreachable (%s)" % (port, exc)
    return True, "port %d accepts connections" % port


def check_vm(timeout: float = DEFAULT_TIMEOUT, host: str = SSH_HOST,
             port: int = SSH_PORT) -> CheckResult:
    """VBoxManage, the registered guest and its forwarded SSH port."""
    vm_name = os.environ.get("CANOPY_VM_NAME", DEFAULT_VM_NAME)
    problems, positives = [], []
    command = ("VBoxManage", "--version")
    exe = None
    configured = os.environ.get("CANOPY_VBOXMANAGE")
    if configured:
        exe = Path(os.path.expanduser(configured))
        command = (str(exe), "--version")
    else:
        found = shutil.which("VBoxManage")
        if found:
            exe = Path(found)
            command = (found, "--version")
    if exe is None:
        problems.append("VBoxManage not on PATH and CANOPY_VBOXMANAGE unset")
    elif not exe.exists():
        problems.append("configured VBoxManage %s does not exist" % exe)
    else:
        version = run_probe([str(exe), "--version"], timeout)
        if not version.ran:
            if "timed out" in version.error:
                return _result(
                    "vm", UNKNOWN,
                    "VBoxManage --version %s; the VM cannot be evaluated" % version.error,
                    version.argv)
            problems.append("VBoxManage --version failed: %s" % version.error)
        elif version.returncode != 0:
            problems.append("VBoxManage --version exited %d" % version.returncode)
        else:
            positives.append("VirtualBox %s" % (version.line() or "present"))
            listing = run_probe([str(exe), "list", "vms"], timeout)
            command = listing.argv
            if not listing.ran:
                if "timed out" in listing.error:
                    return _result(
                        "vm", UNKNOWN,
                        "VBoxManage list vms %s; registration of %r is "
                        "undetermined" % (listing.error, vm_name),
                        listing.argv)
                problems.append("VBoxManage list vms failed: %s" % listing.error)
            elif listing.returncode != 0:
                return _result(
                    "vm", UNKNOWN,
                    "VBoxManage list vms exited %d: %s; registration of %r is "
                    "undetermined"
                    % (listing.returncode, listing.line() or "no output", vm_name),
                    listing.argv)
            else:
                names = re.findall(r'"([^"]+)"\s*\{', listing.stdout)
                if vm_name in names:
                    positives.append("guest %r registered" % vm_name)
                else:
                    problems.append(
                        "guest %r not registered (%d VM(s): %s)"
                        % (vm_name, len(names), ", ".join(names) if names else "none"))

    reachable, port_detail = _port_probe(host, port)
    if reachable:
        positives.append(port_detail)
    else:
        problems.append(port_detail)
    if problems:
        return _result("vm", WARN, "; ".join(problems), command)
    return _result("vm", OK, "; ".join(positives), command)


def check_elevated(timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """Elevation-only steps fail or hang without it; tolerable otherwise."""
    if os.name != "nt":
        geteuid = getattr(os, "geteuid", None)
        if geteuid is None:
            return _result(
                "elevated", UNKNOWN,
                "this platform has no elevation notion the doctor can test",
                None)
        if geteuid() == 0:
            return _result("elevated", OK, "running as root", None)
        return _result(
            "elevated", WARN,
            "not root; elevation-only steps are unavailable (tolerable for a "
            "guest capture)",
            None)

    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if powershell is None:
        return _result(
            "elevated", UNKNOWN,
            "no PowerShell on PATH, so whether the shell is elevated is "
            "undetermined",
            ("powershell", "-NoProfile", "-Command", "IsInRole(Administrator)"))
    probe = run_probe([
        powershell, "-NoProfile", "-NonInteractive", "-Command",
        "([Security.Principal.WindowsPrincipal]"
        "[Security.Principal.WindowsIdentity]::GetCurrent())"
        ".IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)",
    ], timeout)
    if not probe.ran:
        return _result(
            "elevated", UNKNOWN,
            "elevation probe could not run: %s" % probe.error,
            probe.argv)
    if probe.returncode != 0:
        return _result(
            "elevated", UNKNOWN,
            "elevation probe exited %d: %s" % (probe.returncode, probe.line() or "no output"),
            probe.argv)
    answer = probe.stdout.strip().lower()
    if answer == "true":
        return _result("elevated", OK, "shell is elevated", probe.argv)
    if answer == "false":
        return _result(
            "elevated", WARN,
            "shell is not elevated; powercfg/schtasks/WSL setup steps are "
            "unavailable (tolerable for a guest capture)",
            probe.argv)
    return _result(
        "elevated", UNKNOWN,
        "elevation probe returned %r, not a boolean" % (probe.stdout.strip()[:40],),
        probe.argv)


CHECKS = {
    "python": lambda repo, timeout: check_python(timeout=timeout),
    "git": lambda repo, timeout: check_git(repo, timeout),
    "tree": lambda repo, timeout: check_tree(repo, timeout),
    "cmake": lambda repo, timeout: check_cmake(timeout),
    "ninja": lambda repo, timeout: check_ninja(timeout),
    "compiler": lambda repo, timeout: check_compiler(timeout),
    "qt": lambda repo, timeout: check_qt(repo, timeout),
    "rust": lambda repo, timeout: check_rust(repo, timeout),
    "disk": lambda repo, timeout: check_disk(repo),
    "lock": lambda repo, timeout: check_lock(),
    "vm-key": lambda repo, timeout: check_vm_key(),
    "vm": lambda repo, timeout: check_vm(timeout),
    "elevated": lambda repo, timeout: check_elevated(timeout),
}


def run_checks(repo: Path, timeout: float = DEFAULT_TIMEOUT) -> list:
    """Run every declared check; a crashing check becomes unknown, never absent."""
    results = []
    for check_id in CHECK_IDS:
        try:
            result = CHECKS[check_id](Path(repo), timeout)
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
    return {
        "schema": SCHEMA,
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "host": {
            "platform": sys.platform,
            "python": "%d.%d.%d" % tuple(sys.version_info[:3]),
            "repo": str(repo),
        },
        "checks": [result.as_dict() for result in results],
        "summary": summarize(results),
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
    parser = _Parser(
        description="Check this host can run Canopy's build and guest gates "
                    "(docs/ACCEPTANCE_RUNBOOK.md step zero).")
    parser.add_argument("--json", action="store_true", help="emit %s on stdout" % SCHEMA)
    try:
        args = parser.parse_args(argv)
        repo = default_repo()
        if not repo.is_dir():
            raise DoctorError("repository root %s is not a directory" % repo)
        results = run_checks(repo)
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
