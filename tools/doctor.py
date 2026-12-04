#!/usr/bin/env python3
"""Read-only environment doctor for a Canopy worktree.

Run this first. It reports the traps that otherwise surface as mysterious
failures - a pip that belongs to another interpreter, a build lock held by an
unknown process, a pruned VM key, an absent Rust toolchain, an unelevated
shell - and exits 1 only when a FAIL row makes work impossible.

Read-only: no installs, no network, no VM start, no file writes. Every
subprocess is bounded by a timeout and its output is trimmed to one line per
check. ``--json`` prints the same result to stdout.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

PASS = "PASS"
WARN = "WARN"
FAIL = "FAIL"

TIMEOUT_SECONDS = 8.0
MIN_PYTHON = (3, 9)
DISK_FAIL_GB = 2.0
DISK_WARN_GB = 10.0
RUST_MANIFEST = "rust/rust-toolchain.toml"
LOCK_TOOL = "tools/qa/integrator_lock.py"
DEFAULT_VM_NAME = "Canopy-Test-Plasma6"
DEFAULT_UCRT64 = "C:/msys64/ucrt64/bin"
DEFAULT_VBOXMANAGE = "C:/Program Files/Oracle/VirtualBox/VBoxManage.exe"
MAX_DETAIL = 140


@dataclass(frozen=True)
class CommandResult:
    """Outcome of one bounded command; never raises for the usual failures."""

    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    missing: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.missing


def one_line(text: object, limit: int = MAX_DETAIL) -> str:
    """Collapse arbitrary command output to a single trimmed line.

    A long line is shortened in the middle, not the end: the head names the
    subject (interpreter, version, path) and the tail carries the reason
    (a foreign pip, a failed query). Cutting only the tail hid the reason.
    """
    for line in str(text or "").splitlines():
        line = " ".join(line.split())
        if line:
            if len(line) <= limit:
                return line
            head = max(1, limit // 2 - 2)
            tail = max(1, limit - head - 3)
            return line[:head].rstrip() + "..." + line[-tail:].lstrip()
    return ""


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str
    detail: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "detail", one_line(self.detail))


class HostFilesystem:
    """Every filesystem read the doctor performs goes through this adapter."""

    def is_file(self, path: object) -> bool:
        return Path(path).is_file()

    def is_dir(self, path: object) -> bool:
        return Path(path).is_dir()

    def exists(self, path: object) -> bool:
        return Path(path).exists()

    def read_text(self, path: object) -> Optional[str]:
        try:
            return Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    def mtime(self, path: object) -> Optional[float]:
        try:
            return Path(path).stat().st_mtime
        except OSError:
            return None

    def disk_free_gb(self, path: object) -> Optional[float]:
        try:
            return shutil.disk_usage(str(path)).free / float(1 << 30)
        except OSError:
            return None

    def which(self, name: str) -> Optional[str]:
        return shutil.which(name)


Runner = Callable[[Sequence[str], float], CommandResult]
LockReader = Callable[[Path], Tuple[str, str]]


@dataclass
class Context:
    """Everything the checks may touch, injected so tests need no host."""

    repo_root: Path
    home: Path
    fs: HostFilesystem
    run: Runner
    python_version: Tuple[int, int, int]
    executable: str
    elevated: bool
    now: float
    lock_path: Path
    vm_key: Path
    vm_name: str = DEFAULT_VM_NAME
    vboxmanage: str = DEFAULT_VBOXMANAGE
    ucrt64_bin: Path = Path(DEFAULT_UCRT64)
    timeout: float = TIMEOUT_SECONDS
    lock_reader: Optional[LockReader] = None


def run_command(argv: Sequence[str], timeout: float) -> CommandResult:
    """Bounded subprocess call; missing binaries and timeouts are data, not errors."""
    try:
        proc = subprocess.run(
            [str(arg) for arg in argv],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except FileNotFoundError:
        return CommandResult(127, "", "not found", missing=True)
    except subprocess.TimeoutExpired:
        return CommandResult(124, "", "timed out", timed_out=True)
    except OSError as exc:
        return CommandResult(126, "", str(exc))
    return CommandResult(proc.returncode, proc.stdout or "", proc.stderr or "")


def is_elevated() -> bool:
    """Read-only privilege probe; an unelevated shell is a warning, not a failure."""
    if os.name == "nt":
        try:
            import ctypes

            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    try:
        return os.geteuid() == 0
    except AttributeError:
        return False


def _norm(path: object) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _same_path(left: object, right: object) -> bool:
    return _norm(left) == _norm(right)


def _inside(path: object, directory: object) -> bool:
    prefix = _norm(directory).rstrip("\\/") + os.sep
    return _norm(path).startswith(prefix)


def _version(text: object) -> str:
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", str(text or ""))
    if not match:
        return ""
    parts = [match.group(1), match.group(2)]
    if match.group(3):
        parts.append(match.group(3))
    return ".".join(parts)


def _failure_detail(result: CommandResult, label: str) -> str:
    if result.missing:
        return "%s not found" % label
    if result.timed_out:
        return "%s timed out" % label
    reason = one_line(result.stderr) or one_line(result.stdout)
    detail = "%s failed (rc=%d)" % (label, result.returncode)
    return detail + (": " + reason if reason else "")


def _age(context: Context, path: Path) -> str:
    mtime = context.fs.mtime(path)
    if mtime is None:
        return "unknown age"
    seconds = max(0.0, context.now - float(mtime))
    if seconds < 90:
        return "%ds" % int(seconds)
    if seconds < 5400:
        return "%dm" % int(seconds // 60)
    return "%.1fh" % (seconds / 3600.0)


def _locate(context: Context, names: Sequence[str]) -> Tuple[Optional[str], bool]:
    """Prefer the MSYS2 UCRT64 bin directory, then PATH. Returns (path, in_ucrt64)."""
    for name in names:
        for candidate in (context.ucrt64_bin / name, context.ucrt64_bin / (name + ".exe")):
            if context.fs.is_file(candidate):
                return str(candidate), True
    for name in names:
        found = context.fs.which(name)
        if found:
            return found, _inside(found, context.ucrt64_bin)
    return None, False


# --------------------------------------------------------------------------- checks


def check_python(context: Context) -> CheckResult:
    version = ".".join(str(part) for part in context.python_version[:3])
    if tuple(context.python_version[:2]) < MIN_PYTHON:
        return CheckResult(
            "python", FAIL,
            "Python %s is older than %d.%d - repo tooling needs %d.%d+"
            % (version, MIN_PYTHON[0], MIN_PYTHON[1], MIN_PYTHON[0], MIN_PYTHON[1]),
        )
    notes: List[str] = []
    status = PASS
    pip = context.run(["pip", "-V"], context.timeout)
    module = context.run([context.executable, "-m", "pip", "-V"], context.timeout)
    if pip.timed_out:
        status = WARN
        notes.append("pip -V timed out")
    elif pip.missing:
        if module.ok and one_line(module.stdout):
            notes.append("pip not on PATH, -m pip works")
        else:
            status = WARN
            notes.append("no pip on PATH and no working pip module here")
    elif not pip.ok:
        status = WARN
        notes.append(_failure_detail(pip, "pip"))
    else:
        owner = re.search(r"\(python (\d+\.\d+)\)", pip.stdout or "")
        pip_version = re.match(r"\s*pip\s+(\S+)", pip.stdout or "")
        label = pip_version.group(1) if pip_version else "pip"
        if owner:
            expected = "%d.%d" % (context.python_version[0], context.python_version[1])
            if owner.group(1) != expected:
                status = WARN
                notes.append("pip %s -> Python %s (interpreter %s)"
                             % (label, owner.group(1), expected))
        if not module.ok and not module.timed_out:
            status = WARN
            notes.append("no pip module here")
    if module.timed_out and "timed out" not in " ".join(notes):
        notes.append("-m pip timed out")
    detail = "Python %s at %s" % (version, context.executable)
    if notes:
        detail += "; " + "; ".join(notes)
    return CheckResult("python", status, detail)


def check_git(context: Context) -> CheckResult:
    version = context.run(["git", "--version"], context.timeout)
    if not version.ok:
        return CheckResult(
            "git", FAIL,
            _failure_detail(version, "git") + " - no repository work possible",
        )
    toplevel = context.run(
        ["git", "-C", str(context.repo_root), "rev-parse", "--show-toplevel"], context.timeout
    )
    if not toplevel.ok:
        return CheckResult("git", FAIL, "not a git repository: %s" % context.repo_root)
    root = one_line(toplevel.stdout)
    if not _same_path(root, context.repo_root):
        return CheckResult(
            "git", WARN,
            "repository root %s differs from worktree %s" % (root, context.repo_root),
        )
    return CheckResult("git", PASS, "%s at %s" % (one_line(version.stdout), root))


def check_tree(context: Context) -> CheckResult:
    result = context.run(
        ["git", "-C", str(context.repo_root), "status", "--porcelain"], context.timeout
    )
    if not result.ok:
        return CheckResult("tree", WARN, _failure_detail(result, "git status"))
    lines = [line for line in (result.stdout or "").splitlines() if line.strip()]
    if not lines:
        return CheckResult("tree", PASS, "working tree clean")
    untracked = sum(1 for line in lines if line.startswith("??"))
    return CheckResult(
        "tree", WARN,
        "%d uncommitted path(s), %d untracked - commit or stash before a build"
        % (len(lines), untracked),
    )


def _check_build_tool(context: Context, label: str, names: Sequence[str],
                      version_args: Sequence[str]) -> CheckResult:
    exe, in_ucrt64 = _locate(context, names)
    if exe is None:
        return CheckResult(
            label, FAIL,
            "%s not found in %s or PATH - cannot configure/build"
            % ("/".join(names), context.ucrt64_bin),
        )
    result = context.run([exe] + list(version_args), context.timeout)
    if not result.ok:
        return CheckResult(label, FAIL, _failure_detail(result, label) + " at " + exe)
    line = one_line(result.stdout)
    if not line:
        return CheckResult(
            label, FAIL,
            "%s produced no version output at %s - it exists but cannot be used"
            % (label, exe),
        )
    if not in_ucrt64:
        return CheckResult(label, WARN, "%s at %s (not MSYS2 UCRT64)" % (line, exe))
    return CheckResult(label, PASS, "%s at %s" % (line, exe))


def check_cmake(context: Context) -> CheckResult:
    return _check_build_tool(context, "cmake", ("cmake",), ("--version",))


def check_ninja(context: Context) -> CheckResult:
    return _check_build_tool(context, "ninja", ("ninja",), ("--version",))


def check_compiler(context: Context) -> CheckResult:
    return _check_build_tool(context, "compiler", ("g++", "c++", "clang++"), ("--version",))


def check_qt(context: Context) -> CheckResult:
    for name in ("qmake6", "qmake"):
        exe, _ = _locate(context, (name,))
        if not exe:
            continue
        result = context.run([exe, "-query", "QT_VERSION"], context.timeout)
        version = one_line(result.stdout) if result.ok else ""
        if not version:
            result = context.run([exe, "-v"], context.timeout)
            match = re.search(r"Qt version ([\w.]+)", result.stdout or "")
            version = match.group(1) if match else ""
        if result.timed_out:
            return CheckResult("qt", WARN, "%s version query timed out" % name)
        if result.ok and version:
            return CheckResult("qt", PASS, "Qt %s via %s" % (version, Path(exe).name))
        return CheckResult("qt", WARN, "%s present but version query failed" % Path(exe).name)
    pkg_config = context.fs.which("pkg-config")
    if pkg_config:
        for module in ("Qt6Core", "Qt5Core"):
            result = context.run([pkg_config, "--modversion", module], context.timeout)
            if result.ok and one_line(result.stdout):
                return CheckResult(
                    "qt", PASS, "Qt %s via pkg-config %s" % (one_line(result.stdout), module)
                )
    return CheckResult("qt", WARN, "no usable Qt via qmake or pkg-config - Qt work blocked")


def check_rust(context: Context) -> CheckResult:
    manifest = Path(context.repo_root) / RUST_MANIFEST
    text = context.fs.read_text(manifest) if context.fs.is_file(manifest) else None
    if not text:
        return CheckResult("rust", WARN, "no %s - no pinned toolchain to verify" % RUST_MANIFEST)
    match = re.search(r'(?m)^\s*channel\s*=\s*"([^"]+)"', text)
    pin = match.group(1) if match else ""
    cargo = context.run(["cargo", "--version"], context.timeout)
    rustc = context.run(["rustc", "--version"], context.timeout)
    if cargo.missing or rustc.missing:
        missing = "cargo" if cargo.missing else "rustc"
        return CheckResult(
            "rust", WARN,
            "%s not found - Rust work blocked (pinned %s)" % (missing, pin or "unknown"),
        )
    if cargo.timed_out or rustc.timed_out:
        return CheckResult("rust", WARN, "cargo/rustc timed out")
    if not cargo.ok or not rustc.ok:
        broken = rustc if not rustc.ok else cargo
        return CheckResult("rust", WARN, _failure_detail(broken, "rust toolchain"))
    rustc_version = _version(rustc.stdout)
    detail = "rustc %s, cargo %s (pinned %s)" % (
        rustc_version or "?", _version(cargo.stdout) or "?", pin or "none")
    if not pin:
        return CheckResult("rust", WARN, detail + " - no channel in manifest")
    if re.fullmatch(r"\d+\.\d+\.\d+", pin) and rustc_version != pin:
        return CheckResult("rust", WARN, detail + " - rustup will switch toolchain on cd")
    return CheckResult("rust", PASS, detail)


def check_disk(context: Context) -> CheckResult:
    free = context.fs.disk_free_gb(context.repo_root)
    drive = Path(str(context.repo_root)).drive or "/"
    if free is None:
        return CheckResult("disk", WARN, "could not read free space for %s" % drive)
    if free < DISK_FAIL_GB:
        return CheckResult(
            "disk", FAIL,
            "%.1f GiB free on %s - below %.0f GiB, builds and checkouts will fail"
            % (free, drive, DISK_FAIL_GB),
        )
    if free < DISK_WARN_GB:
        return CheckResult(
            "disk", WARN,
            "%.1f GiB free on %s - below %.0f GiB, a clean build may exhaust it"
            % (free, drive, DISK_WARN_GB),
        )
    return CheckResult("disk", PASS, "%.1f GiB free on %s" % (free, drive))


def load_lock_module(repo_root: Path) -> Optional[Any]:
    """Load tools/qa/integrator_lock.py by path without changing sys.path."""
    path = Path(repo_root) / LOCK_TOOL
    if not path.is_file():
        return None
    name = "canopy_doctor_integrator_lock"
    cached = sys.modules.get(name)
    if cached is not None:
        return cached
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location(name, str(path))
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        # dataclasses resolves annotations through sys.modules; register first.
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(name, None)
            return None
        return module
    except Exception:
        sys.modules.pop(name, None)
        return None


def read_lock_default(context: Context, path: Path) -> Tuple[str, str]:
    """Classify the build lock with the repo lock tool, else by existence and age.

    A missing lock tool is a named failure, never a reason to pass: the fallback
    below cannot tell a live lock from an unreadable one. A tool that exists but
    fails to load is an explicit "unknown" too, so a broken module does not
    silently look like a free lock either.
    """
    module = load_lock_module(context.repo_root)
    tool_path = Path(context.repo_root) / LOCK_TOOL
    if module is None:
        if not context.fs.is_file(tool_path):
            return "missing", (
                "lock tool missing at %s - cannot classify the build lock" % tool_path
            )
        return "unknown", (
            "lock tool at %s did not load - build lock state unknown" % tool_path
        )
    if module is not None:
        try:
            state = module.lock_state(path)
        except Exception:
            state = None
        if state is not None:
            info = state.info or {}
            if state.status == "absent":
                return "absent", "no build lock at %s" % path
            if state.status == "live":
                owner = info.get("owner") or "unknown owner"
                return "live", "build lock held by %s pid %s (%s)" % (
                    owner, info.get("pid", "?"), state.reason)
            return "stale", "stale build lock at %s (%s), file age %s" % (
                path, state.reason, _age(context, path))
    if not context.fs.exists(path):
        return "absent", "no build lock at %s" % path
    return "unknown", "lock file present at %s, age %s (lock tool unavailable)" % (
        path, _age(context, path))


def check_lock(context: Context) -> CheckResult:
    reader = context.lock_reader or (lambda path: read_lock_default(context, path))
    try:
        status, detail = reader(context.lock_path)
    except Exception as exc:
        return CheckResult("lock", WARN, "lock check failed: %s" % exc)
    if status == "missing":
        return CheckResult("lock", FAIL, detail)
    if status == "absent":
        return CheckResult("lock", PASS, detail)
    if status == "live":
        return CheckResult("lock", WARN, detail + " - wait or verify the owner before building")
    if status == "stale":
        return CheckResult("lock", WARN, detail + " - safe to clear with the lock tool")
    return CheckResult("lock", WARN, detail)


def check_vm_key(context: Context) -> CheckResult:
    if context.fs.is_file(context.vm_key):
        return CheckResult("vm-key", PASS, "%s present" % context.vm_key.name)
    return CheckResult(
        "vm-key", WARN, "no VM key at %s - guest SSH and VM work blocked" % context.vm_key
    )


def check_vm(context: Context) -> CheckResult:
    result = context.run([context.vboxmanage, "list", "vms"], context.timeout)
    if result.missing:
        return CheckResult("vm", WARN, "VBoxManage not found - VM registration unknown")
    if result.timed_out:
        return CheckResult("vm", WARN, "VBoxManage list vms timed out")
    if not result.ok:
        return CheckResult("vm", WARN, _failure_detail(result, "VBoxManage list vms"))
    names = re.findall(r'^"([^"]+)"', result.stdout or "", re.MULTILINE)
    if context.vm_name in names:
        return CheckResult("vm", PASS, "%s registered (not started)" % context.vm_name)
    return CheckResult(
        "vm", WARN, "%s not registered (%d VM(s) defined)" % (context.vm_name, len(names))
    )


def check_elevated(context: Context) -> CheckResult:
    if context.elevated:
        return CheckResult("elevated", PASS, "process is elevated")
    return CheckResult(
        "elevated", WARN,
        "not elevated - powercfg, schtasks registration and WSL setup will fail",
    )


CHECKS = (
    check_python,
    check_git,
    check_tree,
    check_cmake,
    check_ninja,
    check_compiler,
    check_qt,
    check_rust,
    check_disk,
    check_lock,
    check_vm_key,
    check_vm,
    check_elevated,
)


def run_checks(context: Context) -> List[CheckResult]:
    """Run every check; a crashing check becomes a visible WARN, never a traceback."""
    results: List[CheckResult] = []
    for check in CHECKS:
        name = check.__name__.replace("check_", "").replace("_", "-")
        try:
            results.append(check(context))
        except Exception as exc:  # pragma: no cover - defensive
            results.append(CheckResult(name, WARN, "check error: %s" % exc))
    return results


def counts(checks: Sequence[CheckResult]) -> Dict[str, int]:
    result = {PASS: 0, WARN: 0, FAIL: 0}
    for check in checks:
        result[check.status] = result.get(check.status, 0) + 1
    return result


def verdict(checks: Sequence[CheckResult]) -> str:
    totals = counts(checks)
    if totals[FAIL]:
        return FAIL
    if totals[WARN]:
        return WARN
    return PASS


def verdict_message(checks: Sequence[CheckResult]) -> str:
    totals = counts(checks)
    if totals[FAIL]:
        return "FAIL (%d failed, %d warning(s)) - fix the FAIL rows first" % (
            totals[FAIL], totals[WARN])
    if totals[WARN]:
        return "WARN (%d warning(s), 0 failed) - work can start, read the WARN rows" % totals[WARN]
    return "PASS (%d checks, 0 warnings) - environment ready" % len(checks)


def exit_code(checks: Sequence[CheckResult]) -> int:
    return 1 if verdict(checks) == FAIL else 0


def render_table(context: Context, checks: Sequence[CheckResult]) -> str:
    width = max([len(check.name) for check in checks] + [5])
    lines = ["Canopy doctor - %d checks - %s" % (len(checks), context.repo_root)]
    lines.append("%-*s  %-4s  %s" % (width, "CHECK", "STAT", "DETAIL"))
    for check in checks:
        lines.append("%-*s  %-4s  %s" % (width, check.name, check.status, check.detail))
    lines.append("")
    lines.append("VERDICT: " + verdict_message(checks))
    return "\n".join(lines)


def to_json(context: Context, checks: Sequence[CheckResult]) -> Dict[str, Any]:
    return {
        "tool": "canopy-doctor",
        "repo_root": str(context.repo_root),
        "verdict": verdict(checks),
        "summary": verdict_message(checks),
        "counts": counts(checks),
        "checks": [
            {"check": check.name, "status": check.status, "detail": check.detail}
            for check in checks
        ],
    }


def build_context(repo_root: Optional[Path] = None,
                  env: Optional[Dict[str, str]] = None) -> Context:
    env = dict(os.environ if env is None else env)
    root = Path(repo_root or Path(__file__).resolve().parents[1])
    home = Path(env.get("HOME") or env.get("USERPROFILE") or str(Path.home()))
    lock_path = Path(env.get("CANOPY_BUILD_LOCK") or (home / "scratch" / "build.lock"))
    vm_key = Path(
        env.get("CANOPY_SSH_KEY") or (home / ".ssh" / "canopy_plasma6_ed25519")
    )
    return Context(
        repo_root=root,
        home=home,
        fs=HostFilesystem(),
        run=run_command,
        python_version=tuple(sys.version_info[:3]),  # type: ignore[arg-type]
        executable=sys.executable,
        elevated=is_elevated(),
        now=time.time(),
        lock_path=lock_path,
        vm_key=vm_key,
        vm_name=env.get("CANOPY_VM_NAME") or DEFAULT_VM_NAME,
        vboxmanage=env.get("CANOPY_VBOXMANAGE") or DEFAULT_VBOXMANAGE,
        ucrt64_bin=Path(env.get("CANOPY_UCRT64_BIN") or DEFAULT_UCRT64),
    )


def main(argv: Optional[Sequence[str]] = None, context: Optional[Context] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="doctor",
        description="Read-only Canopy environment preflight: PASS/WARN/FAIL table.",
    )
    parser.add_argument("--json", action="store_true",
                        help="print machine-readable JSON to stdout instead of the table")
    args = parser.parse_args(argv)
    active = context or build_context()
    checks = run_checks(active)
    if args.json:
        print(json.dumps(to_json(active, checks), indent=2, sort_keys=True))
    else:
        print(render_table(active, checks))
    return exit_code(checks)


if __name__ == "__main__":
    sys.exit(main())
