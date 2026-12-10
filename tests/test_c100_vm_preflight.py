"""Read-only VM preflight tests.

Nothing here touches a VM, SSH or VirtualBox: every subprocess is an injected
fake runner and every key is a temporary file.  The tests assert the printed
PASS/WARN/FAIL/SKIPPED lines, not just internal dictionaries.
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.qa.vm_preflight import (  # noqa: E402
    DETAIL_LIMIT, CommandResult, Config, ConfigError, format_report,
    inspect_environment, main, parse_df_available_kb, parse_forwardings,
    parse_sessions,
)
from tests.subtest_tables_support import assert_rows

GOOD_INFO = "\n".join((
    'Name="Canopy-Test-Plasma6"',
    'VMState="running"',
    'nic1="nat"',
    'Forwarding(0)="ssh,tcp,127.0.0.1,2223,,22"',
))

SESSIONS = " 2  1000  canopy  seat0  tty2"
SESSION_PROPS = "\n".join((
    "Id=2", "Type=x11", "Active=yes", "LockedHint=no", "Leader=4242",
))
ENV_X11 = "XDG_SESSION_TYPE=x11\nXDG_CURRENT_DESKTOP=KDE"
DF = "\n".join((
    "Filesystem     1024-blocks     Used Available Capacity Mounted on",
    "/dev/sda2         41000000 10000000  30000000      25% /",
))

_UNSET = object()


class FakeRunner:
    """Records every call and replays canned bounded-command results."""

    def __init__(self):
        self.calls: list[tuple[list[str], float]] = []
        self.rules: list[tuple[object, CommandResult]] = []

    def on(self, needle: str = "", *, stdout: str = "", rc: int = 0,
           stderr: str = "", timed_out: bool = False, exact_last: str | None = None):
        def predicate(argv: list[str]) -> bool:
            if exact_last is not None:
                return bool(argv) and argv[-1] == exact_last
            return needle in " ".join(argv)

        self.rules.append((predicate, CommandResult(rc, stdout, stderr, timed_out)))
        return self

    def __call__(self, argv, timeout):
        argv = [str(part) for part in argv]
        self.calls.append((argv, timeout))
        for predicate, result in self.rules:
            if predicate(argv):
                return result
        return CommandResult(0, "", "", False)

    def joined(self) -> str:
        return "\n".join(" ".join(argv) for argv, _ in self.calls)


class VmPreflightTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.key = self.tmp / "canopy_plasma6_ed25519"
        self.key.write_bytes(b"k" * 32)
        os.chmod(self.key, 0o600)

    # -- helpers --------------------------------------------------------
    def key_stat(self, mode: int = 0o100600, size: int = 32):
        def stat_result(_path):
            return os.stat_result((mode, 0, 0, 1, 0, 0, size, 0, 0, 0))
        return stat_result

    def config(self, **overrides) -> Config:
        values = dict(
            vboxmanage=sys.executable, vm_name="Canopy-Test-Plasma6",
            ssh_host="127.0.0.1", ssh_port=2223, ssh_user="canopy",
            key_path=str(self.key), ssh_timeout=5.0, command_timeout=5.0,
            host_disk_path=str(self.tmp), host_min_free_gb=10.0,
            guest_min_free_gb=3.0, enforce_key_permissions=True,
        )
        values.update(overrides)
        return Config(**values)

    def make(self, **overrides) -> FakeRunner:
        values = dict(
            version="7.0.14r161095\n", version_rc=0, version_timed_out=False,
            info=GOOD_INFO, info_rc=0, info_err="",
            sessions=SESSIONS, session_rc=0, session_err="",
            props=SESSION_PROPS, props_rc=0,
            env=ENV_X11, env_rc=0,
            locks="", locks_rc=0, procs="", procs_rc=1,
            df=DF, df_rc=0,
            ssh_rc=0, ssh_err="", ssh_stdout="", ssh_timeout=False,
        )
        values.update(overrides)
        runner = FakeRunner()
        runner.on("--version", stdout=values["version"],
                  rc=values["version_rc"], timed_out=values["version_timed_out"])
        runner.on("showvminfo", stdout=values["info"], rc=values["info_rc"],
                  stderr=values["info_err"])
        runner.on("loginctl list-sessions", stdout=values["sessions"],
                  rc=values["session_rc"], stderr=values["session_err"])
        runner.on("loginctl show-session", stdout=values["props"],
                  rc=values["props_rc"])
        runner.on("-x plasmashell", stdout=values["env"], rc=values["env_rc"])
        runner.on("find /run/user", stdout=values["locks"], rc=values["locks_rc"])
        runner.on("-x canopy-classic-", stdout=values["procs"], rc=values["procs_rc"])
        runner.on("df -Pk", stdout=values["df"], rc=values["df_rc"])
        runner.on(exact_last="true", stdout=values["ssh_stdout"],
                  rc=values["ssh_rc"], stderr=values["ssh_err"],
                  timed_out=values["ssh_timeout"])
        return runner

    def inspect(self, runner=None, free_gb=50.0, key_stat=_UNSET, **overrides):
        runner = runner if runner is not None else self.make()
        usage = SimpleNamespace(free=int(free_gb * 1024 ** 3), total=0, used=0)
        if key_stat is _UNSET:
            key_stat = self.key_stat()
        kwargs = dict(runner=runner, disk_usage=lambda path: usage,
                      which=lambda name: None, key_stat=key_stat)
        report = inspect_environment(self.config(**overrides), **kwargs)
        return report, runner

    def line(self, report, name: str, status: str | None = None) -> str:
        for text in format_report(report):
            fields = text.split()
            if len(fields) >= 2 and fields[1] == name:
                if status is None:
                    return text
                if fields[0] == status:
                    return text
                self.fail(f"{name} reported {fields[0]}, expected {status}: {text}")
        self.fail(f"no line for {name!r} in report: {format_report(report)}")

    def statuses(self, report):
        return {check.name: check.status for check in report.checks}

    # -- VirtualBox tooling --------------------------------------------
    def test_vboxmanage_missing_fails_and_guest_skipped(self):
        report, _ = self.inspect(vboxmanage=str(self.tmp / "absent-VBoxManage"))
        self.assertTrue(self.line(report, "vboxmanage", "FAIL").startswith("FAIL"))
        assert_rows(self, (
            ("not found", self.assertIn, lambda: "not found", lambda: self.line(report, "vboxmanage")),
            ("VBoxManage unavailable", self.assertIn, lambda: "VBoxManage unavailable", lambda: self.line(report, "vm", "SKIPPED")),
            ("VBoxManage unavailable #2", self.assertIn, lambda: "VBoxManage unavailable", lambda: self.line(report, "ssh", "SKIPPED")),
            ("report.exit_code", self.assertEqual, lambda: report.exit_code, lambda: 1),
        ))

    def test_vboxmanage_version_reported(self):
        report, _ = self.inspect()
        text = self.line(report, "vboxmanage", "PASS")
        self.assertIn("7.0.14r161095", text)

    def test_vboxmanage_version_timeout_fails(self):
        report, _ = self.inspect(runner=self.make(version_timed_out=True))
        self.assertIn("timed out", self.line(report, "vboxmanage", "FAIL"))

    # -- VM registration and state -------------------------------------
    def test_vm_not_registered_fails(self):
        runner = self.make(
            info_rc=1,
            info_err='VBoxManage: error: Could not find a registered machine named '
                     "'Canopy-Test-Plasma6'")
        report, _ = self.inspect(runner)
        self.assertIn("not registered", self.line(report, "vm", "FAIL"))
        self.assertTrue(self.line(report, "nat", "SKIPPED"))
        self.assertTrue(self.line(report, "session", "SKIPPED"))
        self.assertEqual(report.exit_code, 1)

    def test_vm_powered_off_warns(self):
        runner = self.make(info=GOOD_INFO.replace('VMState="running"',
                                                 'VMState="poweroff"'))
        report, _ = self.inspect(runner)
        text = self.line(report, "vm", "WARN")
        self.assertIn("state=poweroff", text)
        self.assertIn("start", text)

    def test_vm_powered_off_guest_checks_skipped_not_failed(self):
        runner = self.make(info=GOOD_INFO.replace('VMState="running"',
                                                 'VMState="poweroff"'))
        report, _ = self.inspect(runner)
        for name in ("ssh", "session", "screen", "session_type", "lock", "disk_guest"):
            text = self.line(report, name, "SKIPPED")
            self.assertIn("poweroff", text)
        assert_rows(self, (
            ("FAIL", self.assertNotIn, lambda: "FAIL", lambda: [check.status for check in report.checks]),
            ("report.exit_code", self.assertEqual, lambda: report.exit_code, lambda: 0),
            ("report.verdict", self.assertEqual, lambda: report.verdict, lambda: "WARNINGS"),
        ))

    def test_vm_saved_warns(self):
        runner = self.make(info=GOOD_INFO.replace('VMState="running"', 'VMState="saved"'))
        report, _ = self.inspect(runner)
        self.assertIn("state=saved", self.line(report, "vm", "WARN"))

    def test_vm_aborted_fails(self):
        runner = self.make(info=GOOD_INFO.replace('VMState="running"', 'VMState="aborted"'))
        report, _ = self.inspect(runner)
        self.assertIn("state=aborted", self.line(report, "vm", "FAIL"))

    def test_running_vm_is_ready(self):
        report, _ = self.inspect()
        self.assertEqual(report.verdict, "READY")
        self.assertEqual(report.exit_code, 0)
        self.assertTrue(all(check.status == "PASS" for check in report.checks))
        self.assertIn("VERDICT READY", " ".join(format_report(report)))

    # -- NAT forward ----------------------------------------------------
    def test_port_forward_absent_fails(self):
        info = "\n".join(line for line in GOOD_INFO.splitlines()
                        if not line.startswith("Forwarding("))
        report, _ = self.inspect(self.make(info=info))
        text = self.line(report, "nat", "FAIL")
        self.assertIn("no tcp host port forward for 2223", text)
        self.assertEqual(report.exit_code, 1)

    def test_port_forward_wrong_port_fails(self):
        runner = self.make(info=GOOD_INFO.replace("127.0.0.1,2223", "127.0.0.1,2222"))
        report, _ = self.inspect(runner)
        self.assertIn("2223", self.line(report, "nat", "FAIL"))

    def test_port_forward_reported(self):
        report, _ = self.inspect()
        text = self.line(report, "nat", "PASS")
        self.assertIn("127.0.0.1:2223", text)
        self.assertIn("22", text)

    # -- SSH key --------------------------------------------------------
    def test_key_missing_fails_and_ssh_skipped(self):
        missing = self.tmp / "no-such-key"
        report, _ = self.inspect(key_path=str(missing), key_stat=None)
        assert_rows(self, (
            ("SSH key missing", self.assertIn, lambda: "SSH key missing", lambda: self.line(report, "key", "FAIL")),
            ("key check failed", self.assertIn, lambda: "key check failed", lambda: self.line(report, "ssh", "SKIPPED")),
            ("SSH key check failed", self.assertIn, lambda: "SSH key check failed", lambda: self.line(report, "session", "SKIPPED")),
        ))

    def test_key_wrong_permissions_fail(self):
        report, _ = self.inspect(key_stat=self.key_stat(0o100644))
        text = self.line(report, "key", "FAIL")
        assert_rows(self, (
            ("group/others", self.assertIn, lambda: "group/others", lambda: text),
            ("0644", self.assertIn, lambda: "0644", lambda: text),
            ("report.exit_code", self.assertEqual, lambda: report.exit_code, lambda: 1),
        ))

    def test_key_group_read_permission_fails(self):
        report, _ = self.inspect(key_stat=self.key_stat(0o100640))
        self.assertIn("0640", self.line(report, "key", "FAIL"))

    def test_key_empty_fails(self):
        report, _ = self.inspect(key_stat=self.key_stat(0o100600, size=0))
        self.assertIn("empty", self.line(report, "key", "FAIL"))

    def test_key_permissions_pass(self):
        report, _ = self.inspect(key_stat=self.key_stat(0o100600))
        self.assertIn("0600", self.line(report, "key", "PASS"))

    def test_key_permissions_not_enforced_when_configured(self):
        report, _ = self.inspect(key_stat=self.key_stat(0o100644),
                                 enforce_key_permissions=False)
        self.assertTrue(self.line(report, "key", "PASS"))

    # -- SSH connection -------------------------------------------------
    def test_ssh_timeout_fails(self):
        report, runner = self.inspect(runner=self.make(ssh_timeout=True))
        text = self.line(report, "ssh", "FAIL")
        self.assertIn("timed out after 5s", text)
        ssh_calls = [argv for argv, _ in runner.calls if argv and argv[0] == "ssh"]
        self.assertTrue(ssh_calls)
        assert_rows(self, (
            ("ssh_calls[0][-1]", self.assertEqual, lambda: ssh_calls[0][-1], lambda: "true"),
            ("ConnectTimeout=5", self.assertIn, lambda: "ConnectTimeout=5", lambda: ssh_calls[0]),
            ("UserKnownHostsFile=/dev/null", self.assertIn, lambda: "UserKnownHostsFile=/dev/null", lambda: ssh_calls[0]),
            ("UserKnownHostsFile=nul", self.assertNotIn, lambda: "UserKnownHostsFile=nul", lambda: ssh_calls[0]),
            ("self.line(report, \"session\", \"SKIPPED\").split()[0]", self.assertEqual, lambda: self.line(report, "session", "SKIPPED").split()[0], lambda: "SKIPPED"),
        ))

    def test_ssh_nonzero_fails(self):
        runner = self.make(ssh_rc=255, ssh_err="Permission denied (publickey).")
        report, _ = self.inspect(runner)
        text = self.line(report, "ssh", "FAIL")
        self.assertIn("Permission denied", text)
        self.assertIn("rc=255", text)

    def test_ssh_failure_skips_session_checks(self):
        runner = self.make(ssh_rc=255, ssh_err="Connection refused")
        report, _ = self.inspect(runner)
        for name in ("session", "screen", "session_type", "lock", "disk_guest"):
            self.assertIn("no SSH connection", self.line(report, name, "SKIPPED"))
        self.assertEqual(self.statuses(report)["disk_host"], "PASS")

    # -- guest session --------------------------------------------------
    def test_no_graphical_session_fails(self):
        report, _ = self.inspect(self.make(sessions=""))
        self.assertIn("no graphical logind session",
                      self.line(report, "session", "FAIL"))
        self.assertIn("no graphical session", self.line(report, "screen", "SKIPPED"))
        self.assertEqual(self.statuses(report)["lock"], "PASS")

    def test_ssh_only_session_is_not_graphical(self):
        report, _ = self.inspect(self.make(sessions="12 1000 canopy - -"))
        self.assertIn("no graphical logind session",
                      self.line(report, "session", "FAIL"))

    def test_locked_screen_fails(self):
        props = SESSION_PROPS.replace("LockedHint=no", "LockedHint=yes")
        report, _ = self.inspect(self.make(props=props))
        text = self.line(report, "screen", "FAIL")
        self.assertIn("screen locked", text)
        self.assertEqual(report.exit_code, 1)

    def test_inactive_session_warns(self):
        props = SESSION_PROPS.replace("Active=yes", "Active=no")
        report, _ = self.inspect(self.make(props=props))
        self.assertIn("inactive", self.line(report, "screen", "WARN"))

    def test_wayland_session_warns(self):
        props = SESSION_PROPS.replace("Type=x11", "Type=wayland")
        env = "XDG_SESSION_TYPE=wayland\nXDG_CURRENT_DESKTOP=KDE"
        report, _ = self.inspect(self.make(props=props, env=env))
        text = self.line(report, "session_type", "WARN")
        self.assertIn("wayland", text)
        self.assertIn("X11", text)

    def test_missing_plasmashell_environment_warns(self):
        report, _ = self.inspect(self.make(env=""))
        text = self.line(report, "session_type", "WARN")
        self.assertIn("XDG_SESSION_TYPE not found", text)
        self.assertIn("logind type=x11", text)

    # -- stale lock -----------------------------------------------------
    def test_stale_lock_warns(self):
        lock = "/run/user/1000/canopy-classic-spike.lock"
        report, _ = self.inspect(self.make(locks=lock + "\n", procs_rc=1))
        text = self.line(report, "lock", "WARN")
        assert_rows(self, (
            ("stale lock", self.assertIn, lambda: "stale lock", lambda: text),
            ("lock", self.assertIn, lambda: lock, lambda: text),
            ("report.exit_code", self.assertEqual, lambda: report.exit_code, lambda: 0),
        ))

    def test_live_canopy_lock_fails(self):
        lock = "/run/user/1000/canopy-classic-spike.lock"
        procs = "4242 /home/canopy/canopy-build-src/build/canopy-classic-spike"
        report, _ = self.inspect(self.make(locks=lock + "\n", procs=procs, procs_rc=0))
        text = self.line(report, "lock", "FAIL")
        self.assertIn("live canopy process", text)
        self.assertIn("4242", text)

    def test_no_lock_passes(self):
        report, _ = self.inspect()
        self.assertEqual(self.line(report, "lock", "PASS").split()[0], "PASS")

    # -- disk -----------------------------------------------------------
    def test_low_host_disk_fails(self):
        report, _ = self.inspect(free_gb=2.0)
        text = self.line(report, "disk_host", "FAIL")
        assert_rows(self, (
            ("2.0 GiB free", self.assertIn, lambda: "2.0 GiB free", lambda: text),
            ("min 10.0 GiB", self.assertIn, lambda: "min 10.0 GiB", lambda: text),
            ("report.exit_code", self.assertEqual, lambda: report.exit_code, lambda: 1),
        ))

    def test_low_guest_disk_fails(self):
        df = DF.splitlines()[0] + "\n/dev/sda2 41000000 40999000 1000 100% /"
        report, _ = self.inspect(self.make(df=df))
        text = self.line(report, "disk_guest", "FAIL")
        self.assertIn("min 3.0 GiB", text)
        self.assertEqual(report.exit_code, 1)

    def test_guest_disk_ok(self):
        report, _ = self.inspect()
        text = self.line(report, "disk_guest", "PASS")
        self.assertIn("28.6 GiB free", text)

    def test_host_disk_unavailable_warns(self):
        cfg = self.config()
        report = inspect_environment(
            cfg, runner=self.make(), which=lambda name: None,
            key_stat=self.key_stat(),
            disk_usage=lambda path: (_ for _ in ()).throw(OSError("denied")))
        self.assertIn("unavailable", self.line(report, "disk_host", "WARN"))

    # -- bounds and safety ---------------------------------------------
    def test_every_subprocess_bounded(self):
        _, runner = self.inspect(self.make(ssh_timeout=True))
        self.assertTrue(runner.calls)
        for argv, timeout in runner.calls:
            with self.subTest(argv=argv[:2]):
                assert_rows(self, (
                    ("timeout", self.assertIsInstance, lambda: timeout, lambda: float),
                    ("timeout #2", self.assertGreater, lambda: timeout, lambda: 0),
                    ("timeout #3", self.assertLessEqual, lambda: timeout, lambda: 60.0),
                ))

    def test_never_changes_vm_state_or_writes(self):
        _, runner = self.inspect()
        joined = runner.joined().lower()
        for forbidden in ("startvm", "controlvm", "screenshot", "snapshot",
                          "poweroff", "unregistervm", "chvt", "systemctl",
                          "pkill", "rm -", "shutdown", "reboot"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, joined)

    def test_remote_commands_single_line_read_only(self):
        _, runner = self.inspect()
        remote = [argv[-1] for argv, _ in runner.calls if argv[0] == "ssh"]
        self.assertGreaterEqual(len(remote), 4)
        for command in remote:
            with self.subTest(command=command):
                self.assertNotIn("\n", command)
                self.assertNotIn("\r", command)
                self.assertNotIn(">", command)
                self.assertTrue(command.strip())

    def test_long_diagnostic_is_trimmed(self):
        runner = self.make(ssh_rc=255, ssh_err="x" * 500)
        report, _ = self.inspect(runner)
        detail = next(check.detail for check in report.checks if check.name == "ssh")
        self.assertLessEqual(len(detail), DETAIL_LIMIT)
        self.assertLessEqual(len(self.line(report, "ssh")), DETAIL_LIMIT + 40)

    # -- JSON, exit codes, CLI -----------------------------------------
    def test_json_mode_reports_checks(self):
        buffer = io.StringIO()
        code = main(
            ["--json", "--vboxmanage", sys.executable,
             "--key", str(self.key), "--vm-name", "Canopy-Test-Plasma6"],
            runner=self.make(), which=lambda name: None,
            key_stat=self.key_stat(),
            disk_usage=lambda path: SimpleNamespace(free=50 * 1024 ** 3),
            stream=buffer)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(code, 0)
        self.assertTrue(payload["read_only"])
        self.assertEqual(payload["verdict"], "READY")
        self.assertEqual(payload["counts"]["pass"], 11)
        self.assertEqual(len(payload["checks"]), 11)
        names = [check["name"] for check in payload["checks"]]
        self.assertEqual(names[0], "vboxmanage")
        self.assertIn("disk_guest", names)

    def test_exit_zero_for_warnings(self):
        runner = self.make(info=GOOD_INFO.replace('VMState="running"',
                                                 'VMState="poweroff"'))
        buffer = io.StringIO()
        code = main(["--key", str(self.key), "--vboxmanage", sys.executable],
                    runner=runner, which=lambda name: None,
                    key_stat=self.key_stat(),
                    disk_usage=lambda path: SimpleNamespace(free=50 * 1024 ** 3),
                    stream=buffer)
        assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 0),
            ("VERDICT", self.assertIn, lambda: "VERDICT", lambda: buffer.getvalue()),
            ("WARNINGS", self.assertIn, lambda: "WARNINGS", lambda: buffer.getvalue()),
        ))

    def test_exit_one_for_fail(self):
        buffer = io.StringIO()
        code = main(["--key", str(self.key),
                     "--vboxmanage", str(self.tmp / "absent-VBoxManage")],
                    runner=self.make(), which=lambda name: None,
                    key_stat=self.key_stat(),
                    disk_usage=lambda path: SimpleNamespace(free=50 * 1024 ** 3),
                    stream=buffer)
        self.assertEqual(code, 1)
        self.assertIn("BLOCKED", buffer.getvalue())

    def test_config_rejects_out_of_range_values(self):
        for overrides in ({"ssh_port": 0}, {"ssh_port": 70000},
                          {"ssh_timeout": 0}, {"command_timeout": 120},
                          {"ssh_port": "2223"}, {"vm_name": ""}):
            with self.subTest(overrides=overrides):
                with self.assertRaises(ConfigError):
                    self.config(**overrides)


class ParsingTests(unittest.TestCase):
    def test_machinereadable_forwardings(self):
        rules = parse_forwardings(
            'Forwarding(0)="ssh,tcp,127.0.0.1,2223,,22"\n'
            'Forwarding(1)="http,tcp,127.0.0.1,8080,,80"')
        assert_rows(self, (
            ("len(rules)", self.assertEqual, lambda: len(rules), lambda: 2),
            ("rules[0][\"host_port\"]", self.assertEqual, lambda: rules[0]["host_port"], lambda: "2223"),
            ("rules[1][\"protocol\"]", self.assertEqual, lambda: rules[1]["protocol"], lambda: "tcp"),
        ))

    def test_session_rows(self):
        sessions = parse_sessions(" 2  1000  canopy  seat0  tty2\nc1 1000 canopy - -")
        assert_rows(self, (
            ("sessions[0][\"seat\"]", self.assertEqual, lambda: sessions[0]["seat"], lambda: "seat0"),
            ("sessions[0][\"tty\"]", self.assertEqual, lambda: sessions[0]["tty"], lambda: "tty2"),
            ("sessions[1][\"seat\"]", self.assertEqual, lambda: sessions[1]["seat"], lambda: "-"),
        ))

    def test_session_rows_with_leader_and_class_columns(self):
        rows = ("33 1000 canopy - 3838 manager - no -\n"
                "35 1000 canopy seat0 4030 user tty2 no -")
        sessions = parse_sessions(rows)
        assert_rows(self, (
            ("[row[\"id\"] for row in sessions]", self.assertEqual, lambda: [row["id"] for row in sessions], lambda: ["33", "35"]),
            ("sessions[1][\"seat\"]", self.assertEqual, lambda: sessions[1]["seat"], lambda: "seat0"),
            ("sessions[1][\"leader\"]", self.assertEqual, lambda: sessions[1]["leader"], lambda: "4030"),
            ("sessions[1][\"tty\"]", self.assertEqual, lambda: sessions[1]["tty"], lambda: "tty2"),
            ("sessions[0][\"seat\"]", self.assertEqual, lambda: sessions[0]["seat"], lambda: "-"),
        ))

    def test_df_available_kb(self):
        self.assertEqual(parse_df_available_kb(DF), 30000000)
        self.assertIsNone(parse_df_available_kb("garbage"))
        self.assertIsNone(parse_df_available_kb(""))


if __name__ == "__main__":
    unittest.main()
