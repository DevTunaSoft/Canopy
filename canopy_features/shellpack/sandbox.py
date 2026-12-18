"""Fail-closed runtime sandbox wrapper for untrusted Shell Packs.

OD-5 (2026-12-18) authorises a real isolation sandbox before community code is
executed. This module builds and runs that sandbox on the reference Linux
guest with bubblewrap (``bwrap``): Linux user/IPC/PID/net/UTS/cgroup
namespaces, all capabilities dropped, a cleared environment and a read-only
host view with only explicitly granted writable paths.

Security contract
-----------------
* Command construction is a pure function of a validated :class:`SandboxPolicy`
  and the caller's argv. Tests assert the exact argv without executing it.
* The **only** execution path prefixes the caller's argv with the resolved
  bwrap argv. There is no unsandboxed fallback: if the tool is unavailable or
  any setup value is invalid, the call raises before a process is started.
* The bounded runner uses ``Popen`` + ``communicate(timeout=)`` with a process
  group kill on expiry (never a bare ``subprocess.run(timeout=)``).
* Native sandbox execution is **NOT_RUN** here. This is CI-SCOPED evidence:
  command construction and fail-closed behaviour are deterministic on any
  host; no VM, guest login or real pack execution is implied.

The module deliberately does not buy, mount or verify provenance. That is the
separate provenance/signing gate. It refuses to run anything until a caller
supplies a validated policy; it never interprets a manifest itself.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import signal
import subprocess
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

__all__ = [
    "SandboxPolicy",
    "SandboxResult",
    "SandboxError",
    "SandboxUnavailable",
    "SandboxSetupError",
    "SANDBOX_TOOL",
    "MECHANISM",
    "SCOPE",
    "NATIVE_EXECUTION",
    "UNSHARE_FLAGS",
    "FORBIDDEN_ENV_KEYS",
    "FORBIDDEN_WRITE_ROOTS",
    "resolve_tool",
    "validate_policy",
    "build_command",
    "describe_policy",
    "run_sandboxed",
]

#: The upstream sandbox binary expected on the reference Linux guest.
SANDBOX_TOOL = "bwrap"

#: Honest scope labels. A construction test is not a native execution proof.
MECHANISM = "BUBBLEWRAP_LINUX_NAMESPACES"
SCOPE = "CI-SCOPED"
NATIVE_EXECUTION = "NOT_RUN"

#: Actual namespace isolation, expressed as explicit, auditable flags.
UNSHARE_FLAGS: Tuple[str, ...] = (
    "--unshare-user",
    "--unshare-ipc",
    "--unshare-pid",
    "--unshare-net",
    "--unshare-uts",
    "--unshare-cgroup",
)

#: Capability restriction: drop every capability in the new user namespace.
CAP_DROP_FLAGS: Tuple[str, ...] = ("--cap-drop", "ALL")

#: Environment lockdown and lifecycle flags.
HARDENING_FLAGS: Tuple[str, ...] = (
    "--clearenv",
    "--die-with-parent",
)

#: Minimal pseudo-filesystems mounted inside the sandbox.
BASE_MOUNTS: Tuple[Tuple[str, ...], ...] = (
    ("--ro-bind", "/", "/"),
    ("--dev", "/dev"),
    ("--proc", "/proc"),
    ("--tmpfs", "/tmp"),
)

#: Environment keys that could re-introduce library/code injection or escape.
FORBIDDEN_ENV_KEYS = frozenset({
    "LD_PRELOAD", "LD_LIBRARY_PATH", "LD_AUDIT", "LD_DEBUG", "LD_ORIGIN_PATH",
    "DYLD_INSERT_LIBRARIES", "DYLD_LIBRARY_PATH", "PYTHONPATH", "PYTHONHOME",
    "PYTHONSTARTUP", "PYTHONINSPECT", "BASH_ENV", "ENV", "IFS", "GLOBIGNORE",
    "SHELLOPTS", "PS4", "CDPATH", "PATH", "HOME", "NODE_OPTIONS",
    "JAVA_TOOL_OPTIONS", "PERL5OPT", "RUBYOPT", "TMPDIR",
})

#: Host roots that must never be granted writable inside the sandbox.
FORBIDDEN_WRITE_ROOTS = frozenset({
    "/", "/bin", "/boot", "/dev", "/etc", "/lib", "/lib32", "/lib64",
    "/proc", "/root", "/sbin", "/sys", "/usr", "/var", "/pack",
})

_ENV_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z", re.ASCII)
_MAX_PATH_CHARS = 4096
_MAX_ENV_VALUE_CHARS = 1024
_MAX_ENV_ENTRIES = 16
_MAX_GRANTS = 16
_MAX_ARGV_ITEMS = 64
_MAX_ARGV_ITEM_CHARS = 1024
_MIN_TIMEOUT = 1
_MAX_TIMEOUT = 3600
_REAP_TIMEOUT = 15


class SandboxError(RuntimeError):
    """Base class for every fail-closed sandbox refusal."""


class SandboxUnavailable(SandboxError):
    """The sandbox tool is missing or cannot be resolved: never run raw."""


class SandboxSetupError(SandboxError):
    """A policy or command value failed validation: never run raw."""


@dataclass(frozen=True)
class SandboxPolicy:
    """The complete, validated description of one sandboxed execution.

    Every path is a POSIX absolute path as seen on the Linux host that runs
    bwrap. Strings are validated without host filesystem calls so command
    construction stays deterministic and testable on any platform.
    """

    pack_root: str
    mount_point: str = "/pack"
    writable_paths: Tuple[str, ...] = ()
    read_only_paths: Tuple[str, ...] = ()
    environment: Tuple[Tuple[str, str], ...] = ()
    timeout_seconds: int = 60


@dataclass(frozen=True)
class SandboxResult:
    """Outcome of one sandboxed run, carrying the exact argv that was used."""

    argv: Tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    scope: str = SCOPE
    native_execution: str = NATIVE_EXECUTION


def _is_clean_posix_abs(value: Any) -> bool:
    """True only for a printable, canonical, POSIX-absolute path string."""
    if not isinstance(value, str) or not value or len(value) > _MAX_PATH_CHARS:
        return False
    if not value.startswith("/") or value.startswith("//"):
        return False
    if any(ch in value for ch in ("\\", "\x00", "\n", "\r", "\t")):
        return False
    if any(not ch.isprintable() or ch.isspace() for ch in value):
        return False
    parts = value.strip("/").split("/")
    return bool(parts) and all(part not in ("", ".", "..") for part in parts)


def _check_paths(paths: Any, label: str, *, writable: bool) -> Tuple[str, ...]:
    if not isinstance(paths, (tuple, list)) or len(paths) > _MAX_GRANTS:
        raise SandboxSetupError("%s must be a bounded sequence" % label)
    result: list = []
    for path in paths:
        if not _is_clean_posix_abs(path):
            raise SandboxSetupError("%s contains an invalid path" % label)
        if writable and path in FORBIDDEN_WRITE_ROOTS:
            raise SandboxSetupError("%s may not grant a protected root" % label)
        if writable and len(path.strip("/").split("/")) < 2:
            raise SandboxSetupError("%s may not grant a top-level path" % label)
        result.append(path)
    if len(set(result)) != len(result):
        raise SandboxSetupError("%s repeats a path" % label)
    return tuple(result)


def validate_policy(policy: Any) -> None:
    """Fail closed on any policy value that could weaken the isolation."""
    if not isinstance(policy, SandboxPolicy):
        raise SandboxSetupError("policy must be a SandboxPolicy")
    if not _is_clean_posix_abs(policy.pack_root):
        raise SandboxSetupError("pack_root must be a clean absolute path")
    if not _is_clean_posix_abs(policy.mount_point):
        raise SandboxSetupError("mount_point must be a clean absolute path")
    if policy.mount_point in ("/", "/proc", "/dev", "/tmp"):
        raise SandboxSetupError("mount_point collides with a sandbox mount")
    if type(policy.timeout_seconds) is not int or not (
        _MIN_TIMEOUT <= policy.timeout_seconds <= _MAX_TIMEOUT
    ):
        raise SandboxSetupError("timeout_seconds is out of bounds")
    writable = _check_paths(policy.writable_paths, "writable_paths", writable=True)
    readonly = _check_paths(policy.read_only_paths, "read_only_paths", writable=False)
    if policy.pack_root in writable or policy.pack_root in readonly:
        raise SandboxSetupError("pack_root may not be bound by a grant")
    if set(writable) & set(readonly):
        raise SandboxSetupError("a path may not be both writable and read-only")

    env = policy.environment
    if not isinstance(env, (tuple, list)) or len(env) > _MAX_ENV_ENTRIES:
        raise SandboxSetupError("environment must be a bounded sequence")
    seen = set()
    for item in env:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise SandboxSetupError("environment entries are key/value pairs")
        key, value = item
        if (not isinstance(key, str) or not _ENV_KEY.fullmatch(key)
                or key in FORBIDDEN_ENV_KEYS or key.startswith("BASH_FUNC_")):
            raise SandboxSetupError("environment key is not permitted")
        if (not isinstance(value, str) or len(value) > _MAX_ENV_VALUE_CHARS
                or any(ch in value for ch in ("\x00", "\n", "\r"))
                or not all(ch.isprintable() for ch in value)):
            raise SandboxSetupError("environment value is not permitted")
        if key in seen:
            raise SandboxSetupError("environment repeats a key")
        seen.add(key)


def validate_command(command: Any) -> Tuple[str, ...]:
    """Return the caller argv as a bounded tuple of clean strings."""
    if not isinstance(command, (tuple, list)) or not command:
        raise SandboxSetupError("command must be a non-empty argv sequence")
    if len(command) > _MAX_ARGV_ITEMS:
        raise SandboxSetupError("command exceeds the argv item bound")
    result: list = []
    for item in command:
        if (not isinstance(item, str) or not item
                or len(item) > _MAX_ARGV_ITEM_CHARS
                or any(ch in item for ch in ("\x00", "\n", "\r"))
                or not all(ch.isprintable() for ch in item)):
            raise SandboxSetupError("command contains an invalid argument")
        result.append(item)
    if not _is_clean_posix_abs(result[0]):
        raise SandboxSetupError("command[0] must be an absolute loader path")
    return tuple(result)


def resolve_tool(resolver: Optional[Callable[[str], Any]] = None) -> str:
    """Resolve bwrap, failing closed when it is missing or malformed.

    A caller may inject ``resolver`` for deterministic tests; the production
    resolver is ``shutil.which`` and returns ``None`` when the binary is
    absent. No code path proceeds with an unresolved tool.
    """
    finder = resolver or shutil.which
    try:
        found = finder(SANDBOX_TOOL)
    except (OSError, TypeError, ValueError) as exc:
        raise SandboxUnavailable("sandbox tool lookup failed: %s" % type(exc).__name__)
    if not isinstance(found, str) or not _is_clean_posix_abs(found):
        raise SandboxUnavailable("sandbox tool is unavailable: %s" % SANDBOX_TOOL)
    return found


def build_command(
    policy: SandboxPolicy,
    command: Sequence[str],
    tool_path: str,
) -> Tuple[str, ...]:
    """Build the exact, deterministic bwrap argv. Pure: no I/O, no execution."""
    validate_policy(policy)
    argv = validate_command(command)
    if not _is_clean_posix_abs(tool_path):
        raise SandboxSetupError("tool_path must be a clean absolute path")
    parts: list = [tool_path]
    parts.extend(UNSHARE_FLAGS)
    parts.extend(CAP_DROP_FLAGS)
    parts.extend(HARDENING_FLAGS)
    for mount in BASE_MOUNTS:
        parts.extend(mount)
    for key, value in policy.environment:
        parts.extend(("--setenv", "%s=%s" % (key, value)))
    parts.extend(("--ro-bind", policy.pack_root, policy.mount_point))
    for path in policy.read_only_paths:
        parts.extend(("--ro-bind", path, path))
    for path in policy.writable_paths:
        parts.extend(("--bind", path, path))
    parts.append("--")
    parts.extend(argv)
    return tuple(parts)


def describe_policy(policy: SandboxPolicy) -> Dict[str, Any]:
    """Honest, bounded description of what a policy would enforce."""
    validate_policy(policy)
    return {
        "scope": SCOPE,
        "native_execution": NATIVE_EXECUTION,
        "mechanism": MECHANISM,
        "tool": SANDBOX_TOOL,
        "namespace_flags": len(UNSHARE_FLAGS),
        "capability_flags": len(CAP_DROP_FLAGS),
        "read_only_grants": len(policy.read_only_paths),
        "writable_grants": len(policy.writable_paths),
        "environment_entries": len(policy.environment),
        "timeout_seconds": policy.timeout_seconds,
    }


def _kill_process_group(proc: "subprocess.Popen[str]") -> None:
    """Kill the sandbox and anything it spawned, without waiting on pipes."""
    if os.name != "nt":
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _bounded_execute(argv: Tuple[str, ...], timeout: int) -> SandboxResult:
    """Run the *already wrapped* argv under a hard, tree-killing bound."""
    try:
        proc = subprocess.Popen(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=(os.name != "nt"),
        )
    except (OSError, ValueError) as exc:
        raise SandboxSetupError("sandbox could not be started: %s" % type(exc).__name__)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_process_group(proc)
        try:
            out, err = proc.communicate(timeout=_REAP_TIMEOUT)
        except subprocess.TimeoutExpired:
            out, err = "", ""
            for pipe in (proc.stdout, proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass
        raise SandboxSetupError(
            "sandbox exceeded its %ds bound (%s)" % (timeout, shlex.join(argv[:1]))
        )
    return SandboxResult(argv=tuple(argv), returncode=proc.returncode,
                         stdout=out or "", stderr=err or "")


def run_sandboxed(
    policy: SandboxPolicy,
    command: Sequence[str],
    *,
    resolver: Optional[Callable[[str], Any]] = None,
    executor: Optional[Callable[[Tuple[str, ...], int], SandboxResult]] = None,
) -> SandboxResult:
    """Resolve, wrap and execute one command. Fail closed at every step.

    ``executor`` is injectable for deterministic tests and always receives the
    full bwrap argv; there is deliberately no parameter or branch that can
    hand it the raw caller command.
    """
    tool = resolve_tool(resolver)
    argv = build_command(policy, command, tool)
    runner = executor or _bounded_execute
    return runner(argv, policy.timeout_seconds)
