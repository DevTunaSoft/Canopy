#!/usr/bin/env python3
"""Read-only environment doctor for a Canopy worktree.

Run this first. It reports the traps that otherwise surface as mysterious
failures - a pip that belongs to another interpreter, a build lock held by an
unknown process, a pruned VM key, an absent Rust toolchain, an unelevated
shell - and exits 1 only when a FAIL row makes work impossible.

Read-only: no installs, no network, no VM start, no file writes. Every
subprocess is bounded by a timeout and its output is trimmed to one line per
check. ``--json`` prints the same result to stdout. ``--gates`` lists every
gate under ``tools/`` and the file that calls it: a gate no check, workflow,
tool or test runs is a FAIL, because a gate nobody calls is a comment.
"""
from __future__ import annotations

import argparse
import ast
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
DEFAULT_VM_NAME = "Canopy-Test-Plasma6"
DEFAULT_UCRT64 = "C:/msys64/ucrt64/bin"
DEFAULT_VBOXMANAGE = "C:/Program Files/Oracle/VirtualBox/VBoxManage.exe"
MAX_DETAIL = 140

# A file under tools/ is treated as a gate when its name says so, or when its
# own text declares a failing exit code (``Exit codes:`` or ``--fail-on``).
# Measurement and reporting helpers are deliberately not gates: nothing in the
# repository presents them as something that can fail a change.
GATE_NAME = re.compile(r"(gate|check|verify|validate|guard|audit)", re.IGNORECASE)
GATE_EXIT_CODES = re.compile(r"(?im)^\s*exit codes?\s*:")
GATE_FAIL_FLAG = "--fail-on"
GATE_SUFFIXES = (".py", ".sh")
GATE_SKIP_DIRS = frozenset({".git", "__pycache__", ".mypy_cache", "node_modules"})
GATE_SKIP_TOOL_DIRS = frozenset({"tests"})

# Three gates that are enforced on paper but reached by nothing that gates a
# change. The detail is the exact edge a CI job would have to add; it is only
# used while the gate has no check_foundation or workflow caller, so wiring one
# clears the row.
AUDITED_GATES = {
    "tools/qa/pr_claim_check.py":
        "no workflow step runs `python tools/qa/pr_claim_check.py <PR>`; "
        "only a unit test does",
    "tools/qa/state_matrix.py":
        "no job runs `python tools/qa/state_matrix.py --fail-on missing`; "
        "only a unit test does",
    "tools/qa/acceptance_bundle.py":
        "tools/qa/acceptance_run.sh calls it, but no workflow runs "
        "acceptance_run.sh",
}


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
    """Collapse arbitrary command output to a single trimmed line."""
    for line in str(text or "").splitlines():
        line = " ".join(line.split())
        if line:
            if len(line) <= limit:
                return line
            cut = line[:limit - 3].rsplit(" ", 1)[0]
            return (cut or line[:limit - 3]) + "..."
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

    def walk(self, root: object, suffixes: Sequence[str]) -> List[Path]:
        """Every regular file under *root* with one of *suffixes*, sorted."""
        base = Path(root)
        if not base.is_dir():
            return []
        found: List[Path] = []
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in GATE_SKIP_DIRS)
            for name in sorted(filenames):
                if name.endswith(tuple(suffixes)):
                    found.append(Path(dirpath) / name)
        return found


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
        if module.ok:
            notes.append("pip not on PATH, -m pip works")
        else:
            status = WARN
            notes.append("no pip on PATH and no pip module here")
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


def _is_gate(path: object, text: str) -> bool:
    """A gate names itself or declares a failing exit code in its own text."""
    return bool(
        GATE_NAME.search(Path(path).stem)
        or GATE_EXIT_CODES.search(text)
        or GATE_FAIL_FLAG in text
    )


CALL_TOKEN = re.compile(r"[A-Za-z0-9_./\\-]+\.(?:py|sh)")


def _called_names_from_text(text: str) -> "set[str]":
    """Script names a non-Python file runs, ignoring comments."""
    names: "set[str]" = set()
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        for token in CALL_TOKEN.findall(line):
            if "/" in token or "\\" in token:
                names.add(Path(token).name)
    return names


class _CallCollector(ast.NodeVisitor):
    """One-pass import and command-string collector for a Python file."""

    def __init__(self) -> None:
        self.docstrings: "set[int]" = set()
        self.names: "set[str]" = set()

    def _scoped(self, node: ast.AST) -> None:
        body = getattr(node, "body", None)
        if body:
            first = body[0]
            if (isinstance(first, ast.Expr)
                    and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                self.docstrings.add(id(first.value))
        self.generic_visit(node)

    visit_Module = _scoped
    visit_FunctionDef = _scoped
    visit_AsyncFunctionDef = _scoped
    visit_ClassDef = _scoped

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.names.add(alias.name.split(".")[-1])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module:
            self.names.add(node.module.split(".")[-1])
        for alias in node.names:
            self.names.add(alias.name.split(".")[-1])

    def visit_Constant(self, node: ast.Constant) -> None:
        if not isinstance(node.value, str) or id(node) in self.docstrings:
            return
        value = node.value.strip()
        for token in CALL_TOKEN.findall(node.value):
            if "/" in token or "\\" in token or token == value:
                self.names.add(Path(token).name)


def _called_names(path: object, text: str) -> "set[str]":
    """Names this file imports or runs: basenames and imported module stems.

    Python docstrings are skipped: a docstring that mentions another gate is
    documentation, not a call. String constants count only when they look like
    a path (``tools/qa/x.py``) or are exactly a script name (``x.sh``), so an
    error message that happens to name a tool does not look like a caller.
    """
    if Path(path).suffix != ".py":
        return _called_names_from_text(text)
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return _called_names_from_text(text)
    collector = _CallCollector()
    collector.visit(tree)
    return collector.names


def _names(path: object) -> "set[str]":
    return {Path(path).name, Path(path).stem}


def _hits(target: object, calls: Dict[Path, "set[str]"]) -> List[Path]:
    wanted = _names(target)
    return [caller for caller, called in calls.items()
            if caller != target and wanted & called]


def _walk(context: Context, root: Path, suffixes: Sequence[str]) -> List[Path]:
    walk = getattr(context.fs, "walk", None)
    if walk is None:  # injected filesystems predating the gate check
        return []
    return list(walk(root, suffixes))


def _texts(context: Context, paths: Sequence[Path]) -> Dict[Path, str]:
    texts: Dict[Path, str] = {}
    for path in paths:
        text = context.fs.read_text(path)
        if text is not None:
            texts[Path(path)] = text
    return texts


def _relative(context: Context, path: object) -> str:
    try:
        return Path(path).relative_to(context.repo_root).as_posix()
    except ValueError:
        return Path(path).as_posix()


@dataclass(frozen=True)
class GateEntry:
    """One gate and the four places that can call it."""

    path: str
    foundation: Tuple[str, ...] = ()
    workflow: Tuple[str, ...] = ()
    tools: Tuple[str, ...] = ()
    tests: Tuple[str, ...] = ()
    status: str = PASS
    detail: str = ""

    @property
    def called(self) -> bool:
        return bool(self.foundation or self.workflow or self.tools or self.tests)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "gate": self.path,
            "status": self.status,
            "foundation": list(self.foundation),
            "workflow": list(self.workflow),
            "tools": list(self.tools),
            "tests": list(self.tests),
            "detail": self.detail,
        }


def gate_inventory(context: Context) -> List[GateEntry]:
    """Every gate under tools/ and who calls it.

    Callers are read from four places: ``tools/check_foundation.py``, every
    workflow, every other file under ``tools/``, and every file under
    ``tests/``. A reference from a test counts as called: a test that invokes
    a gate enforces it. A doc mention does not count - docs cannot run it.
    """
    root = Path(context.repo_root)
    tools_dir = root / "tools"
    tool_paths = [
        path for path in _walk(context, tools_dir, GATE_SUFFIXES)
        if not GATE_SKIP_TOOL_DIRS.intersection(
            Path(path).relative_to(tools_dir).parts)
    ]
    tool_text = _texts(context, tool_paths)
    # The doctor names gates in this audit; naming one is not running it, so
    # the doctor never counts as its own gate's caller.
    caller_text = {
        path: text for path, text in tool_text.items()
        if Path(path).name != "doctor.py"
    }
    gate_paths = [
        path for path, text in caller_text.items()
        if _is_gate(path, text)
    ]
    if not gate_paths:
        return []

    foundation_path = tools_dir / "check_foundation.py"
    foundation = (
        _texts(context, [foundation_path])
        if context.fs.is_file(foundation_path) else {}
    )
    workflows = _texts(
        context, _walk(context, root / ".github" / "workflows", (".yml", ".yaml"))
    )
    tests = _texts(context, _walk(context, root / "tests", (".py", ".sh")))

    gate_names: "set[str]" = set()
    for path in gate_paths:
        gate_names |= _names(path)

    def calls_for(texts: Dict[Path, str]) -> Dict[Path, "set[str]"]:
        # A file that never names a gate cannot call one; skip AST parsing it.
        return {
            path: (_called_names(path, text)
                   if any(name in text for name in gate_names) else set())
            for path, text in texts.items()
        }

    tool_calls = calls_for(caller_text)
    test_calls = calls_for(tests)
    workflow_calls = calls_for(workflows)
    foundation_calls = calls_for(foundation)

    # Tool files a workflow or check_foundation.py itself runs, then the tools
    # those tools run, and so on: a gate reached through that chain is as
    # reachable as the tool at its root.
    ci_called: "set[str]" = set()
    for calls in list(workflow_calls.values()) + list(foundation_calls.values()):
        ci_called |= calls
    reachable = {path for path in caller_text if _names(path) & ci_called}
    changed = True
    while changed:
        changed = False
        for path in caller_text:
            if path in reachable:
                continue
            if any(_names(path) & tool_calls[caller] for caller in reachable):
                reachable.add(path)
                changed = True

    entries: List[GateEntry] = []
    for path in gate_paths:
        relative = _relative(context, path)
        foundation_hits = sorted(
            _relative(context, q) for q in _hits(path, foundation_calls))
        workflow_hits = sorted(
            _relative(context, q) for q in _hits(path, workflow_calls))
        tool_hits = sorted(_hits(path, tool_calls), key=str)
        test_hits = sorted(
            _relative(context, q) for q in _hits(path, test_calls))

        ci_caller = next((q for q in tool_hits if q in reachable), None)
        status = PASS
        detail = ""
        if foundation_hits:
            detail = "called by %s" % foundation_hits[0]
        elif workflow_hits:
            detail = "called by %s" % workflow_hits[0]
        elif ci_caller is not None:
            detail = "called by %s, which CI runs" % _relative(context, ci_caller)
        elif test_hits:
            status = WARN
            detail = AUDITED_GATES.get(relative) or (
                "called only from %s - tests enforce it, no workflow does"
                % test_hits[0])
        elif tool_hits:
            status = WARN
            test_chain = next(
                (q for q in tool_hits
                 if any(_names(q) & test_calls[test] for test in test_calls)),
                None,
            )
            if relative in AUDITED_GATES:
                detail = AUDITED_GATES[relative]
            elif test_chain is not None:
                detail = "called by %s, which only a test runs" % (
                    _relative(context, test_chain))
            else:
                detail = "called by %s, which nothing runs" % (
                    _relative(context, tool_hits[0]))
        else:
            status = FAIL
            detail = (
                "no caller in tools/check_foundation.py, .github/workflows/, "
                "tools/** or tests/** - a gate nothing runs is a comment"
            )

        entries.append(GateEntry(
            path=relative,
            foundation=tuple(foundation_hits),
            workflow=tuple(workflow_hits),
            tools=tuple(_relative(context, q) for q in tool_hits),
            tests=tuple(test_hits),
            status=status,
            detail=detail,
        ))
    return entries


def check_gates(context: Context) -> List[CheckResult]:
    """One summary row plus one row per orphan and per audited dormant gate."""
    entries = gate_inventory(context)
    if not entries:
        return [CheckResult("gates", PASS, "no gate files under tools/ - nothing to run")]

    failures = [entry for entry in entries if entry.status == FAIL]
    audited = [
        entry for entry in entries
        if entry.status == WARN and entry.path in AUDITED_GATES
    ]
    if failures:
        status = FAIL
        detail = "%d of %d gates have no caller - see gate:* rows" % (
            len(failures), len(entries))
    elif audited:
        status = WARN
        detail = "%d gates; %d audited gates reach only tests or a dead tool" % (
            len(entries), len(audited))
    elif any(entry.status == WARN for entry in entries):
        status = WARN
        detail = "%d gates; %d only reachable from tests or a tool no CI runs" % (
            len(entries), sum(1 for entry in entries if entry.status == WARN))
    else:
        status = PASS
        detail = "%d gates, each reachable from check_foundation or a workflow" % len(entries)

    rows = [CheckResult("gates", status, detail)]
    for entry in failures:
        rows.append(CheckResult("gate:" + entry.path[len("tools/"):], FAIL, entry.detail))
    for entry in audited:
        rows.append(CheckResult("gate:" + entry.path[len("tools/"):], WARN, entry.detail))
    return rows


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
    path = Path(repo_root) / "tools" / "qa" / "integrator_lock.py"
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
    """Classify the build lock with the repo lock tool, else by existence and age."""
    module = load_lock_module(context.repo_root)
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
    check_gates,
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
    """Run every check; a crashing check becomes a visible WARN, never a traceback.

    A check may return one row or a list of rows (the gate checks emit one row
    per orphan), so the table stays readable instead of truncating a list of
    names into one line.
    """
    results: List[CheckResult] = []
    for check in CHECKS:
        name = check.__name__.replace("check_", "").replace("_", "-")
        try:
            outcome = check(context)
        except Exception as exc:  # pragma: no cover - defensive
            results.append(CheckResult(name, WARN, "check error: %s" % exc))
            continue
        if isinstance(outcome, (list, tuple)):
            results.extend(outcome)
        else:
            results.append(outcome)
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


def render_gates(context: Context, entries: Optional[Sequence[GateEntry]] = None) -> str:
    """Every gate, its caller, and the edge it is missing, worst first."""
    rows = list(gate_inventory(context) if entries is None else entries)
    if not rows:
        return "Canopy doctor - gate reachability - no gates under %s/tools" % context.repo_root
    width = max(len(entry.path) for entry in rows)
    lines = ["Canopy doctor - gate reachability - %d gates - %s" % (
        len(rows), context.repo_root)]
    lines.append("%-*s  %-4s  %s" % (width, "GATE", "STAT", "CALLED FROM / MISSING EDGE"))
    order = {FAIL: 0, WARN: 1, PASS: 2}
    for entry in sorted(rows, key=lambda row: (order.get(row.status, 3), row.path)):
        callers: List[str] = []
        if entry.foundation:
            callers.append("foundation:" + entry.foundation[0])
        if entry.workflow:
            callers.append("workflow:" + entry.workflow[0])
        if entry.tools:
            callers.append("tool:" + entry.tools[0])
        if entry.tests:
            callers.append("test:" + entry.tests[0])
        detail = ", ".join(callers) or "nothing"
        if entry.detail:
            detail += " - " + entry.detail
        lines.append("%-*s  %-4s  %s" % (
            width, entry.path, entry.status, one_line(detail, limit=220)))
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
    parser.add_argument("--gates", action="store_true",
                        help="list every gate under tools/ and the files that call it")
    args = parser.parse_args(argv)
    active = context or build_context()
    if args.gates:
        entries = gate_inventory(active)
        if args.json:
            payload = {
                "tool": "canopy-doctor",
                "repo_root": str(active.repo_root),
                "gates": [entry.as_dict() for entry in entries],
                "counts": {
                    PASS: sum(1 for entry in entries if entry.status == PASS),
                    WARN: sum(1 for entry in entries if entry.status == WARN),
                    FAIL: sum(1 for entry in entries if entry.status == FAIL),
                },
            }
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(render_gates(active, entries))
        return 1 if any(entry.status == FAIL for entry in entries) else 0
    checks = run_checks(active)
    if args.json:
        print(json.dumps(to_json(active, checks), indent=2, sort_keys=True))
    else:
        print(render_table(active, checks))
    return exit_code(checks)


if __name__ == "__main__":
    sys.exit(main())
