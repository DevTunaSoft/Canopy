#!/usr/bin/env python3
"""Read-only preflight for the VirtualBox guest acceptance run.

Checks, without driving anything, that the host-side VirtualBox install, the
registered VM, its NAT forwarding, the SSH key and connection, the guest
session, the guest lock file and the free disk on both sides are fit for an
acceptance run.  Each check reports PASS, WARN, FAIL or SKIPPED; the process
exits 1 only when a check reports FAIL.

Safety properties:
  * every subprocess is bounded by a timeout;
  * every remote command is one harmless, read-only line;
  * nothing is written: no VM start, no screenshot, no lock removal, no
    known_hosts update (``UserKnownHostsFile`` points at the null device).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

DEFAULT_VBOXMANAGE = "C:/Program Files/Oracle/VirtualBox/VBoxManage.exe"
DEFAULT_VM = "Canopy-Test-Plasma6"
DEFAULT_SSH_HOST = "127.0.0.1"
DEFAULT_SSH_PORT = 2223
DEFAULT_SSH_USER = "canopy"
DEFAULT_KEY = Path.home() / ".ssh" / "canopy_plasma6_ed25519"
DEFAULT_SSH_TIMEOUT = 12.0
DEFAULT_COMMAND_TIMEOUT = 10.0
DEFAULT_HOST_MIN_FREE_GB = 10.0
DEFAULT_GUEST_MIN_FREE_GB = 3.0
MAX_TIMEOUT = 60.0
DETAIL_LIMIT = 200
LOCK_PATTERN = "canopy-classic-spike.lock*"
# The kernel truncates a process comm to 15 characters, so the acceptance
# binary shows up as "canopy-classic-"; pgrep -x must use that name.
LOCK_PROCESS = "canopy-classic-"

STATUS_ORDER = ("PASS", "WARN", "FAIL", "SKIPPED")

REMOTE_TRUE = "true"
REMOTE_SESSIONS = "loginctl list-sessions --no-legend"
REMOTE_SESSION_PROPS = (
    "loginctl show-session {sid} -p Id -p Type -p Active -p LockedHint -p Leader"
)
REMOTE_ENV = (
    "p=$(pgrep -u {user} -x plasmashell | head -n 1); "
    "if [ -n \"$p\" ]; then "
    "tr '\\0' '\\n' < \"/proc/$p/environ\" | "
    "grep -E '^(XDG_SESSION_TYPE|XDG_CURRENT_DESKTOP|WAYLAND_DISPLAY|DISPLAY)='; "
    "fi"
)
REMOTE_LOCKS = (
    "find /run/user/$(id -u) -maxdepth 1 -name '" + LOCK_PATTERN + "' -print"
)
REMOTE_PROCS = "pgrep -a -x " + LOCK_PROCESS
REMOTE_DISK = "df -Pk /home/{user}"


class ConfigError(ValueError):
    """Caller supplied an out-of-range or wrong-type preflight option."""


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str


@dataclass(frozen=True)
class Report:
    vm: str
    target: str
    vm_state: str
    checks: tuple[Check, ...]
    verdict: str
    exit_code: int


@dataclass(frozen=True)
class Config:
    vboxmanage: str = DEFAULT_VBOXMANAGE
    vm_name: str = DEFAULT_VM
    ssh_host: str = DEFAULT_SSH_HOST
    ssh_port: int = DEFAULT_SSH_PORT
    ssh_user: str = DEFAULT_SSH_USER
    key_path: str = str(DEFAULT_KEY)
    ssh_timeout: float = DEFAULT_SSH_TIMEOUT
    command_timeout: float = DEFAULT_COMMAND_TIMEOUT
    host_disk_path: str = str(Path.home())
    host_min_free_gb: float = DEFAULT_HOST_MIN_FREE_GB
    guest_min_free_gb: float = DEFAULT_GUEST_MIN_FREE_GB
    # Windows OpenSSH does not enforce private-key modes; only enforce the
    # 0600 rule where the SSH client actually reads POSIX permission bits.
    enforce_key_permissions: bool = os.name != "nt"

    def __post_init__(self):
        _validate_config(self)

    @property
    def target(self) -> str:
        return f"{self.ssh_user}@{self.ssh_host}:{self.ssh_port}"


def _validate_config(config: Config) -> None:
    for name in ("vboxmanage", "vm_name", "ssh_host", "ssh_user", "key_path",
                 "host_disk_path"):
        if not isinstance(getattr(config, name), str) or not getattr(config, name).strip():
            raise ConfigError(f"{name} must be a non-empty string")
    if isinstance(config.ssh_port, bool) or not isinstance(config.ssh_port, int):
        raise ConfigError("ssh_port must be an integer")
    if not 1 <= config.ssh_port <= 65535:
        raise ConfigError("ssh_port must be between 1 and 65535")
    for name in ("ssh_timeout", "command_timeout"):
        value = getattr(config, name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{name} must be a number")
        if not 1.0 <= float(value) <= MAX_TIMEOUT:
            raise ConfigError(f"{name} must be between 1 and {MAX_TIMEOUT:g} seconds")
    for name in ("host_min_free_gb", "guest_min_free_gb"):
        value = getattr(config, name)
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value < 0):
            raise ConfigError(f"{name} must be a finite, non-negative number")


def _clip(text: object, limit: int = DETAIL_LIMIT) -> str:
    """Collapse control characters and bound one line of detail."""
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 3].rstrip() + "..."
    return cleaned


def _as_text(value: object) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value or ""


def run_bounded(argv: Sequence[str], timeout: float) -> CommandResult:
    """Run one bounded, non-interactive command; never use a shell."""
    bounded = max(1.0, min(float(timeout), MAX_TIMEOUT))
    kwargs: dict[str, object] = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [str(part) for part in argv],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=bounded, check=False, **kwargs)
    except subprocess.TimeoutExpired as exc:
        return CommandResult(124, _as_text(exc.stdout), _as_text(exc.stderr), True)
    except OSError as exc:
        return CommandResult(127, "", str(exc), False)
    return CommandResult(proc.returncode, proc.stdout or "", proc.stderr or "", False)


def _resolve_vboxmanage(configured: str, which: Callable[[str], str | None]) -> str | None:
    path = Path(configured)
    if path.is_file():
        return str(path)
    found = which("VBoxManage") or which("VBoxManage.exe") or which(configured)
    return found or None


def parse_machinereadable(text: str) -> dict[str, str]:
    """Parse the flat key="value" output of ``showvminfo --machinereadable``."""
    props: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]
        props[key] = value
    return props


def parse_forwardings(text: str) -> list[dict[str, str]]:
    """Return NAT port-forward rules from machine-readable VM info."""
    rules = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("Forwarding(") or "=" not in line:
            continue
        _, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]
        fields = value.split(",")
        if len(fields) < 4:
            continue
        rule = {
            "name": fields[0], "protocol": fields[1].lower(),
            "host_ip": fields[2], "host_port": fields[3],
            "guest_ip": fields[4] if len(fields) > 4 else "",
            "guest_port": fields[5] if len(fields) > 5 else "",
        }
        rules.append(rule)
    return rules


def parse_sessions(text: str) -> list[dict[str, str]]:
    """Parse ``loginctl list-sessions --no-legend`` rows.

    Older logind prints ``ID UID USER SEAT TTY``; newer versions insert
    LEADER and CLASS before the TTY column.  Both layouts are accepted.
    """
    sessions = []
    for line in text.splitlines():
        fields = line.split()
        if (len(fields) < 3 or not fields[0].isalnum()
                or len(fields[0]) > 16):
            continue
        rest = fields[3:]
        seat = rest[0] if rest else ""
        if len(rest) >= 4 and rest[1].isdigit():
            leader, session_class, tty = rest[1], rest[2], rest[3]
        else:
            leader, session_class = "", ""
            tty = rest[1] if len(rest) > 1 else ""
        sessions.append({
            "id": fields[0], "uid": fields[1], "user": fields[2],
            "seat": seat, "leader": leader, "class": session_class, "tty": tty,
        })
    return sessions


def parse_key_values(text: str) -> dict[str, str]:
    values = {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip():
            values[key.strip()] = value.strip()
    return values


def parse_df_available_kb(text: str) -> int | None:
    """Return the available 1K blocks from ``df -Pk`` output."""
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    fields = lines[-1].split()
    if len(fields) < 4 or not fields[3].isdigit():
        return None
    return int(fields[3])


def key_problem(mode: int, size: int, enforce_permissions: bool) -> str | None:
    """Return a human-readable key defect, or None when the key is usable."""
    if not stat.S_ISREG(mode):
        return "not a regular file"
    if size <= 0:
        return "file is empty"
    if enforce_permissions and mode & 0o077:
        return (f"mode {mode & 0o777:04o} is accessible to group/others "
                "(want 0600)")
    return None


def _ssh_argv(config: Config, command: str) -> list[str]:
    connect_timeout = max(1, int(min(config.ssh_timeout, 10.0)))
    argv = ["ssh"]
    if os.name != "nt":
        # Ignore user ssh_config on POSIX; Windows OpenSSH cannot open the
        # null device as a config file, so it uses the default config there.
        argv += ["-F", os.devnull]
    return argv + [
        "-p", str(config.ssh_port),
        "-i", config.key_path,
        "-o", "BatchMode=yes",
        "-o", "IdentitiesOnly=yes",
        "-o", "PasswordAuthentication=no",
        "-o", "KbdInteractiveAuthentication=no",
        "-o", f"ConnectTimeout={connect_timeout}",
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null",
        "-o", "LogLevel=ERROR",
        f"{config.ssh_user}@{config.ssh_host}",
        command,
    ]


def _remote_command_ok(command: str) -> bool:
    return "\n" not in command and "\r" not in command


def _remote(config: Config, runner: Callable[[Sequence[str], float], CommandResult],
            command: str) -> CommandResult:
    if not _remote_command_ok(command):
        raise ConfigError("remote command must be a single line")
    timeout = max(config.command_timeout, config.ssh_timeout)
    return runner(_ssh_argv(config, command), timeout)


def _gb(kilobytes: float) -> float:
    return kilobytes / (1024.0 * 1024.0)


def inspect_environment(
    config: Config | None = None,
    *,
    runner: Callable[[Sequence[str], float], CommandResult] = run_bounded,
    disk_usage: Callable[[str], object] = shutil.disk_usage,
    which: Callable[[str], str | None] = shutil.which,
    key_stat: Callable[[Path], os.stat_result] | None = None,
) -> Report:
    """Collect every check without changing host or guest state."""
    config = config or Config()
    key_stat = key_stat or (lambda path: path.stat())
    remote_timeout = max(config.command_timeout, config.ssh_timeout)
    checks: list[Check] = []

    def add(name: str, status: str, detail: object) -> None:
        checks.append(Check(name, status, _clip(detail)))

    # 1. Host tooling ---------------------------------------------------
    vbox = _resolve_vboxmanage(config.vboxmanage, which)
    if vbox is None:
        add("vboxmanage", "FAIL",
            f"VBoxManage not found at {config.vboxmanage} or on PATH")
    else:
        version = runner([vbox, "--version"], config.command_timeout)
        first = next((line.strip() for line in version.stdout.splitlines() if line.strip()), "")
        if version.timed_out:
            add("vboxmanage", "FAIL",
                f"VBoxManage --version timed out after {config.command_timeout:g}s")
        elif version.returncode != 0:
            add("vboxmanage", "FAIL",
                f"VBoxManage --version failed (rc={version.returncode}): "
                f"{version.stderr or first}")
        else:
            add("vboxmanage", "PASS", f"VirtualBox {first or 'version printed no text'}")

    # 2. VM registration and state --------------------------------------
    vm_state = "unknown"
    info_ok = False
    if vbox is None:
        add("vm", "SKIPPED", "VBoxManage unavailable")
    else:
        info = runner([vbox, "showvminfo", config.vm_name, "--machinereadable"],
                      config.command_timeout)
        haystack = f"{info.stdout}\n{info.stderr}".lower()
        if info.timed_out:
            add("vm", "FAIL",
                f"showvminfo timed out after {config.command_timeout:g}s")
        elif info.returncode != 0:
            if ("could not find a registered machine" in haystack
                    or "vbox_e_object_not_found" in haystack):
                add("vm", "FAIL", f"VM '{config.vm_name}' is not registered")
            else:
                add("vm", "FAIL",
                    f"showvminfo failed (rc={info.returncode}): "
                    f"{info.stderr or info.stdout}")
        else:
            state = parse_machinereadable(info.stdout).get("VMState", "unknown")
            vm_state = state
            info_ok = True
            if state == "running":
                add("vm", "PASS", f"registered, state={state}")
            elif state in ("poweroff", "saved"):
                add("vm", "WARN",
                    f"registered, state={state}; start or restore it before acceptance")
            elif state in ("aborted", "gurumeditation"):
                add("vm", "FAIL", f"registered, state={state}; the VM needs repair")
            else:
                add("vm", "WARN", f"registered, state={state}")

    # 3. NAT port forward ----------------------------------------------
    if not info_ok:
        add("nat", "SKIPPED",
            "VM state unavailable" if vbox else "VBoxManage unavailable")
    else:
        rules = parse_forwardings(info.stdout)
        match = next((rule for rule in rules
                      if rule["protocol"] == "tcp"
                      and rule["host_port"] == str(config.ssh_port)), None)
        if match is None:
            seen = ", ".join(f"{r['protocol']}/{r['host_port']}" for r in rules[:4])
            add("nat", "FAIL",
                f"no tcp host port forward for {config.ssh_port}"
                + (f"; forwards seen: {seen}" if seen else "; no forwards configured"))
        else:
            host_ip = match["host_ip"] or "0.0.0.0"
            add("nat", "PASS",
                f"tcp {host_ip}:{match['host_port']} -> guest "
                f"{match['guest_ip'] or '127.0.0.1'}:{match['guest_port'] or '22'} "
                f"({match['name'] or 'unnamed'})")

    # 4. SSH key --------------------------------------------------------
    key_path = Path(config.key_path)
    key_ok = False
    key_mode = 0
    try:
        key_info = key_stat(key_path)
    except OSError:
        add("key", "FAIL", f"SSH key missing: {key_path}")
    else:
        key_mode = key_info.st_mode
        problem = key_problem(key_mode, key_info.st_size,
                              config.enforce_key_permissions)
        if problem:
            add("key", "FAIL", f"{key_path}: {problem}")
        else:
            key_ok = True
            note = ("; Windows mode not enforced"
                    if os.name == "nt" and not config.enforce_key_permissions else "")
            add("key", "PASS",
                f"{key_path} mode {key_mode & 0o777:04o} "
                f"({key_info.st_size} bytes{note})")

    # 5. SSH connection -------------------------------------------------
    ssh_ok = False
    if vbox is None:
        add("ssh", "SKIPPED", "VBoxManage unavailable")
    elif not info_ok:
        add("ssh", "SKIPPED", "VM state unavailable")
    elif vm_state != "running":
        add("ssh", "SKIPPED", f"VM state={vm_state}")
    elif not key_ok:
        add("ssh", "SKIPPED", "SSH key check failed")
    else:
        result = runner(_ssh_argv(config, REMOTE_TRUE), config.ssh_timeout)
        if result.timed_out:
            add("ssh", "FAIL",
                f"SSH timed out after {config.ssh_timeout:g}s to {config.target}")
        elif result.returncode != 0:
            add("ssh", "FAIL",
                f"SSH failed (rc={result.returncode}) to {config.target}: "
                f"{result.stderr or result.stdout or 'no diagnostic'}")
        else:
            ssh_ok = True
            add("ssh", "PASS", f"{config.target} answered 'true'")

    if ssh_ok:
        guest_reason = None
    elif vbox is None:
        guest_reason = "VBoxManage unavailable"
    elif not info_ok:
        guest_reason = "VM state unavailable"
    elif vm_state != "running":
        guest_reason = f"VM state={vm_state}"
    elif not key_ok:
        guest_reason = "SSH key check failed"
    else:
        guest_reason = "no SSH connection"

    # 6. Guest graphical session ---------------------------------------
    session: dict[str, str] | None = None
    if not ssh_ok:
        add("session", "SKIPPED", guest_reason)
    else:
        listing = _remote(config, runner, REMOTE_SESSIONS)
        if listing.timed_out:
            add("session", "FAIL",
                f"loginctl list-sessions timed out after {remote_timeout:g}s")
        elif listing.returncode != 0:
            add("session", "FAIL",
                f"loginctl list-sessions failed (rc={listing.returncode}): "
                f"{listing.stderr or listing.stdout}")
        else:
            sessions = parse_sessions(listing.stdout)
            session = next((item for item in sessions
                            if item["user"] == config.ssh_user
                            and item["seat"] not in ("", "-")), None)
            if session is None:
                add("session", "FAIL",
                    f"no graphical logind session for '{config.ssh_user}' "
                    f"({len(sessions)} session(s), none with a seat)")
            else:
                add("session", "PASS",
                    f"session {session['id']} on {session['seat']} "
                    f"({session['tty'] or 'no tty'})")

    # 7. Session properties: screen lock state --------------------------
    session_type = "unknown"
    props_session: dict[str, str] = {}
    if not ssh_ok:
        add("screen", "SKIPPED", guest_reason)
    elif session is None:
        add("screen", "SKIPPED", "no graphical session")
    else:
        shown = _remote(config, runner, REMOTE_SESSION_PROPS.format(sid=session["id"]))
        if shown.timed_out:
            add("screen", "WARN",
                f"loginctl show-session timed out after {remote_timeout:g}s")
        elif shown.returncode != 0:
            add("screen", "WARN",
                f"loginctl show-session failed (rc={shown.returncode})")
        else:
            props_session = parse_key_values(shown.stdout)
            session_type = props_session.get("Type", "unknown")
            locked = props_session.get("LockedHint", "").lower()
            active = props_session.get("Active", "").lower()
            if locked == "yes":
                add("screen", "FAIL",
                    "screen locked (LockedHint=yes); unlock before acceptance")
            elif locked == "no" and active == "no":
                add("screen", "WARN",
                    "unlocked but session inactive (Active=no)")
            elif locked == "no":
                add("screen", "PASS", "unlocked, active")
            else:
                add("screen", "WARN", "LockedHint unavailable")

    # 8. Session type from the graphical environment --------------------
    if not ssh_ok:
        add("session_type", "SKIPPED", guest_reason)
    elif session is None:
        add("session_type", "SKIPPED", "no graphical session")
    else:
        env_result = _remote(config, runner, REMOTE_ENV.format(user=config.ssh_user))
        env_values = parse_key_values(env_result.stdout)
        env_type = env_values.get("XDG_SESSION_TYPE", "")
        desktop = env_values.get("XDG_CURRENT_DESKTOP", "")
        detail_tail = f" (logind type={session_type})" if session_type != "unknown" else ""
        if env_result.timed_out:
            add("session_type", "WARN",
                f"guest environment read timed out after {remote_timeout:g}s")
        elif env_type == "x11":
            add("session_type", "PASS",
                f"XDG_SESSION_TYPE=x11"
                + (f" desktop={desktop}" if desktop else "") + detail_tail)
        elif env_type == "wayland":
            add("session_type", "WARN",
                "XDG_SESSION_TYPE=wayland; the Plasma guest acceptance requires X11"
                + detail_tail)
        elif env_type:
            add("session_type", "WARN",
                f"XDG_SESSION_TYPE={env_type}; no supported graphical session"
                + detail_tail)
        else:
            add("session_type", "WARN",
                "XDG_SESSION_TYPE not found in the plasmashell environment"
                + detail_tail)

    # 9. Stale canopy lock ----------------------------------------------
    if not ssh_ok:
        add("lock", "SKIPPED", guest_reason)
    else:
        locks_result = _remote(config, runner, REMOTE_LOCKS)
        procs_result = _remote(config, runner, REMOTE_PROCS)
        locks = [line.strip() for line in locks_result.stdout.splitlines() if line.strip()]
        procs = [line.strip() for line in procs_result.stdout.splitlines() if line.strip()]
        if locks_result.timed_out:
            add("lock", "WARN",
                f"lock probe timed out after {remote_timeout:g}s")
        elif locks and procs:
            add("lock", "FAIL",
                f"live canopy process holds {locks[0]}: {procs[0]}")
        elif locks:
            add("lock", "WARN",
                f"stale lock {locks[0]} (no canopy process); remove before launch")
        elif procs:
            add("lock", "WARN",
                f"canopy process running without a lock file: {procs[0]}")
        else:
            add("lock", "PASS", "no canopy lock file")

    # 10. Guest free disk ----------------------------------------------
    if not ssh_ok:
        add("disk_guest", "SKIPPED", guest_reason)
    else:
        df_result = _remote(config, runner, REMOTE_DISK.format(user=config.ssh_user))
        available_kb = parse_df_available_kb(df_result.stdout)
        if df_result.timed_out:
            add("disk_guest", "WARN",
                f"df timed out after {remote_timeout:g}s")
        elif df_result.returncode != 0 or available_kb is None:
            add("disk_guest", "WARN",
                f"guest disk unreadable (rc={df_result.returncode}): "
                f"{df_result.stderr or df_result.stdout}")
        else:
            available_gb = _gb(available_kb)
            detail = (f"{available_gb:.1f} GiB free on /home/{config.ssh_user} "
                      f"(min {config.guest_min_free_gb:.1f} GiB)")
            status = "PASS" if available_gb >= config.guest_min_free_gb else "FAIL"
            add("disk_guest", status, detail)

    # 11. Host free disk ------------------------------------------------
    try:
        usage = disk_usage(config.host_disk_path)
        free_gb = float(usage.free) / (1024.0 ** 3)
    except (OSError, AttributeError, TypeError, ValueError):
        add("disk_host", "WARN",
            f"host disk usage unavailable for {config.host_disk_path}")
    else:
        status = "PASS" if free_gb >= config.host_min_free_gb else "FAIL"
        add("disk_host", status,
            f"{free_gb:.1f} GiB free on {config.host_disk_path} "
            f"(min {config.host_min_free_gb:.1f} GiB)")

    counts = {status: sum(1 for check in checks if check.status == status)
              for status in STATUS_ORDER}
    if counts["FAIL"]:
        verdict = "BLOCKED"
    elif counts["WARN"] or counts["SKIPPED"]:
        verdict = "WARNINGS"
    else:
        verdict = "READY"
    return Report(
        vm=config.vm_name, target=config.target, vm_state=vm_state,
        checks=tuple(checks), verdict=verdict,
        exit_code=1 if verdict == "BLOCKED" else 0,
    )


def report_as_dict(report: Report) -> dict[str, object]:
    counts = {status.lower(): sum(1 for check in report.checks
                                  if check.status == status)
              for status in STATUS_ORDER}
    return {
        "schema_version": 1,
        "read_only": True,
        "vm": report.vm,
        "target": report.target,
        "vm_state": report.vm_state,
        "verdict": report.verdict,
        "exit_code": report.exit_code,
        "counts": counts,
        "checks": [{"name": check.name, "status": check.status,
                    "detail": check.detail} for check in report.checks],
    }


def format_report(report: Report) -> list[str]:
    lines = [f"VM PREFLIGHT (read-only)  VM={report.vm}  target={report.target}"]
    for check in report.checks:
        lines.append(f"{check.status:<8}{check.name:<14}{check.detail}")
    counts = {status: sum(1 for check in report.checks if check.status == status)
              for status in STATUS_ORDER}
    counts_line = " ".join(f"{status.lower()}={counts[status]}" for status in STATUS_ORDER)
    lines.append(f"{'VERDICT':<8}{report.verdict:<14}{counts_line}")
    return lines


def _positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not 1.0 <= value <= MAX_TIMEOUT:
        raise argparse.ArgumentTypeError(f"must be between 1 and {MAX_TIMEOUT:g}")
    return value


def _non_negative_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("must be a finite, non-negative number")
    return value


def _port(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {text!r}") from None
    if not 1 <= value <= 65535:
        raise argparse.ArgumentTypeError("must be between 1 and 65535")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only preflight for a VirtualBox guest acceptance run.")
    parser.add_argument("--json", action="store_true", help="print JSON evidence")
    parser.add_argument("--vm-name", default=DEFAULT_VM)
    parser.add_argument("--vboxmanage", default=DEFAULT_VBOXMANAGE)
    parser.add_argument("--ssh-host", default=DEFAULT_SSH_HOST)
    parser.add_argument("--ssh-port", type=_port, default=DEFAULT_SSH_PORT)
    parser.add_argument("--ssh-user", default=DEFAULT_SSH_USER)
    parser.add_argument("--key", default=str(DEFAULT_KEY), help="SSH private key path")
    parser.add_argument("--ssh-timeout", type=_positive_float,
                        default=DEFAULT_SSH_TIMEOUT)
    parser.add_argument("--command-timeout", type=_positive_float,
                        default=DEFAULT_COMMAND_TIMEOUT)
    parser.add_argument("--host-disk-path", default=str(Path.home()))
    parser.add_argument("--min-free-gb", type=_non_negative_float,
                        default=DEFAULT_HOST_MIN_FREE_GB)
    parser.add_argument("--guest-min-free-gb", type=_non_negative_float,
                        default=DEFAULT_GUEST_MIN_FREE_GB)
    parser.add_argument("--no-enforce-key-permissions", action="store_true",
                        help="skip the POSIX 0600 key-mode rule (Windows clients)")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Callable[[Sequence[str], float], CommandResult] = run_bounded,
    disk_usage: Callable[[str], object] = shutil.disk_usage,
    which: Callable[[str], str | None] = shutil.which,
    key_stat: Callable[[Path], os.stat_result] | None = None,
    stream=None,
) -> int:
    args = build_parser().parse_args(argv)
    config = Config(
        vboxmanage=args.vboxmanage, vm_name=args.vm_name,
        ssh_host=args.ssh_host, ssh_port=args.ssh_port, ssh_user=args.ssh_user,
        key_path=args.key, ssh_timeout=args.ssh_timeout,
        command_timeout=args.command_timeout, host_disk_path=args.host_disk_path,
        host_min_free_gb=args.min_free_gb,
        guest_min_free_gb=args.guest_min_free_gb,
        enforce_key_permissions=(os.name != "nt"
                                 and not args.no_enforce_key_permissions),
    )
    report = inspect_environment(
        config, runner=runner, disk_usage=disk_usage, which=which, key_stat=key_stat)
    output = stream or sys.stdout
    if args.json:
        print(json.dumps(report_as_dict(report), indent=2, sort_keys=True), file=output)
    else:
        print("\n".join(format_report(report)), file=output)
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
