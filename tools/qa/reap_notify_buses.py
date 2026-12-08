#!/usr/bin/env python3
"""Reap private ``dbus-daemon`` processes left behind by the notification harness.

``tools/qa/notification_source.py`` starts a private bus per test.  When a test
process dies before its teardown runs (a timeout kill, a crashed worker, an
interpreter that never reached ``stop()``), that daemon is orphaned: its parent
is gone, its temporary config directory is gone, and nothing on the host will
ever collect it.  One full-suite run leaves a dozen or more, each holding a
socket, a pipe pair and a few MB of resident memory.

This is a host-hygiene tool, not a fix: the fix is the teardown in the harness.
Run it after an interrupted run, and let it decide what is safe to kill.

Safety rule: a daemon is only a candidate when its command line names a
``canopy-notify-bus-`` config file *and* its parent process no longer exists.
A daemon whose parent is still alive may belong to a test that is running right
now, so it is never touched.

    python tools/qa/reap_notify_buses.py            # report only
    python tools/qa/reap_notify_buses.py --apply    # terminate the orphans

Exit status: 0 when nothing is left, 1 when orphans survive ``--apply``, 2 on a
usage or environment error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time

MARKER = "canopy-notify-bus-"
NAME = "dbus-daemon"


def _age_text(created):
    if not created:
        return "?"
    seconds = max(0, int(time.time() - created))
    if seconds < 3600:
        return "%dm" % (seconds // 60)
    if seconds < 86400:
        return "%dh" % (seconds // 3600)
    return "%dd" % (seconds // 86400)


# ---------------------------------------------------------------------------
# enumeration
# ---------------------------------------------------------------------------
def _windows_processes():
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='%s.exe'\" | "
        "Select-Object ProcessId,ParentProcessId,CommandLine,WorkingSetSize,"
        "CreationDate | ConvertTo-Json -Compress" % NAME
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, check=False)
    text = result.stdout.decode("utf-8", "replace").strip()
    if result.returncode != 0 or not text:
        if result.returncode != 0:
            raise RuntimeError("process enumeration failed: "
                               + result.stderr.decode("utf-8", "replace")[-800:])
        return []
    data = json.loads(text)
    if isinstance(data, dict):
        data = [data]
    rows = []
    for entry in data:
        created = entry.get("CreationDate") or ""
        epoch = None
        if isinstance(created, str):
            # CIM serialises to "/Date(1765...)/" (epoch milliseconds); the
            # plain "20261208 05:12:31" form appears on older hosts.
            match = re.match(r"/Date\((\d+)\)/", created)
            if match:
                epoch = int(match.group(1)) / 1000.0
            else:
                try:
                    epoch = time.mktime(time.strptime(created.split(".")[0][:19],
                                                      "%Y%m%d %H:%M:%S"))
                except ValueError:
                    epoch = None
        rows.append({
            "pid": int(entry["ProcessId"]),
            "ppid": int(entry.get("ParentProcessId") or 0),
            "cmdline": entry.get("CommandLine") or "",
            "rss_kb": int(entry.get("WorkingSetSize") or 0) // 1024,
            "created": epoch,
        })
    return rows


def _posix_processes():
    rows = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as fh:
                cmdline = fh.read().replace(b"\0", b" ").decode("utf-8", "replace")
            if NAME not in os.readlink("/proc/%d/exe" % pid):
                continue
            ppid = 0
            rss_kb = 0
            with open("/proc/%d/status" % pid, "r", encoding="utf-8",
                      errors="replace") as fh:
                for line in fh:
                    if line.startswith("PPid:"):
                        ppid = int(line.split()[1])
                    elif line.startswith("VmRSS:"):
                        rss_kb = int(line.split()[1])
        except (OSError, ValueError):
            continue
        rows.append({"pid": pid, "ppid": ppid, "cmdline": cmdline,
                     "rss_kb": rss_kb, "created": None})
    return rows


def processes():
    if os.name == "nt":
        return _windows_processes()
    return _posix_processes()


def _alive_pids():
    """Every live process id on the host, in one call."""
    if os.name == "nt":
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "(Get-Process).Id -join ','"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
        text = result.stdout.decode("utf-8", "replace").strip()
        return {int(part) for part in text.split(",") if part.strip().isdigit()}
    pids = set()
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            pids.add(int(entry))
    return pids


def candidates(rows):
    """Daemons of this harness whose parent is gone."""
    live = _alive_pids()
    out = []
    for row in rows:
        if MARKER not in row["cmdline"]:
            continue
        if row["ppid"] in live:
            continue
        out.append(row)
    return out


def kill(pid):
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true",
                        help="terminate the orphaned daemons (default: report)")
    parser.add_argument("--wait", type=float, default=5.0,
                        help="seconds to wait for each process to exit")
    args = parser.parse_args(argv)

    try:
        rows = processes()
    except (OSError, RuntimeError, ValueError) as exc:
        print("reap: cannot enumerate processes: %s" % exc, file=sys.stderr)
        return 2

    found = candidates(rows)
    total_kb = sum(row["rss_kb"] for row in found)
    print("reap: %d private bus daemon(s) alive, %d orphaned (%d MB resident)"
          % (len(rows), len(found), total_kb // 1024))
    for row in sorted(found, key=lambda r: r["pid"]):
        print("  pid=%-7d ppid=%-7d age=%-4s rss=%dMB  %s"
              % (row["pid"], row["ppid"], _age_text(row["created"]),
                 row["rss_kb"] // 1024, row["cmdline"][:100]))
    if not found or not args.apply:
        if found and not args.apply:
            print("reap: dry run; pass --apply to terminate")
        return 0

    for row in found:
        kill(row["pid"])
    deadline = time.monotonic() + args.wait
    survivors = []
    while time.monotonic() < deadline:
        live = _alive_pids()
        survivors = [row["pid"] for row in found if row["pid"] in live]
        if not survivors:
            break
        time.sleep(0.2)

    for pid in survivors:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=60, check=False)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    time.sleep(0.5)
    live = _alive_pids()
    survivors = [row["pid"] for row in found if row["pid"] in live]
    print("reap: terminated %d, survivors %d%s"
          % (len(found) - len(survivors), len(survivors),
             (" " + ",".join(map(str, survivors))) if survivors else ""))
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main())
