"""Contract tests for tools/qa/guest_launch.sh.

Every test here reads the script as text: it parses functions, flags and the
order of the launch steps. None of them executes the script, so the suite
needs no guest, no SSH, no VM and no bash, and behaves the same on this
Windows host and on the Linux CI runner.

What is pinned here is the single allowed sequence: reachability, stale-lock
decision, home/xcb/detached start, deadline wait, log-tail timeout, one frame.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "qa" / "guest_launch.sh"

# (flag, variable, default) - the exact flag set this script accepts.
DEFAULTS = (
    ("--ssh-host", "SSH_HOST", "127.0.0.1"),
    ("--ssh-port", "SSH_PORT", "2223"),
    ("--ssh-key", "SSH_KEY", "$HOME/.ssh/canopy_plasma6_ed25519"),
    ("--ssh-user", "SSH_USER", "canopy"),
    ("--connect-timeout", "CONNECT_TIMEOUT", "5"),
    ("--guest-home", "GUEST_HOME", "/home/canopy"),
    ("--display", "GUEST_DISPLAY", ":0"),
    ("--binary", "BINARY",
     "/home/canopy/canopy-native/build/canopy-classic-spike"),
    ("--process-pattern", "PROCESS_PATTERN", "canopy-classic-spike"),
    ("--lock-path", "LOCK_PATH",
     "/home/canopy/.cache/canopy/canopy-classic.lock"),
    ("--log-path", "LOG_PATH", "/home/canopy/canopy-launch.log"),
    ("--ready-marker", "READY_MARKER", "CANOPY_CLASSIC_WINDOW_READY"),
    ("--ready-timeout", "READY_TIMEOUT", "45"),
    ("--screenshot-path", "SCREENSHOT_PATH",
     "/home/canopy/canopy-launch-frame.png"),
)

STEP_FUNCTIONS = (
    "require_guest_reachable",
    "clear_stale_lock",
    "start_app_detached",
    "wait_for_ready",
    "capture_frame",
)


def _source():
    return SCRIPT.read_text(encoding="utf-8")


def _code():
    """Source with whole-line comments removed.

    Prose must never satisfy a command-shape assertion, so every check that
    looks for a command runs against this view.
    """
    return "\n".join(
        line for line in _source().splitlines()
        if not line.lstrip().startswith("#"))


def _function(name):
    source = _source()
    start = source.index(f"{name}() {{")
    start = source.index("\n", start) + 1
    end = source.index("\n}\n", start)
    return source[start:end]


def _ordered(body, tokens):
    positions = [body.index(token) for token in tokens]
    return positions == sorted(positions)


class ScriptShapeTests(unittest.TestCase):
    def test_script_exists(self):
        self.assertTrue(SCRIPT.is_file(), f"missing {SCRIPT}")

    def test_shebang_uses_env_bash(self):
        self.assertEqual(_source().splitlines()[0], "#!/usr/bin/env bash")

    def test_runs_under_strict_mode(self):
        self.assertIn("set -euo pipefail", _code())

    def test_never_uses_sudo(self):
        self.assertNotRegex(_code().lower(), r"\bsudo\b")

    def test_never_shells_back_through_backticks_or_eval(self):
        code = _code()
        self.assertNotIn("`", code)
        self.assertNotRegex(code, r"\beval\b")

    def test_no_vm_tooling_is_invoked(self):
        self.assertNotRegex(
            _code(), r"(?m)^\s*(?:VBoxManage|VBoxHeadless)\s")

    def test_exactly_one_ssh_call_and_it_names_key_and_port(self):
        calls = re.findall(r"(?m)^\s*ssh\s.*$", _code())
        self.assertEqual(len(calls), 1, calls)
        self.assertIn('-i "$SSH_KEY"', calls[0])
        self.assertIn('-p "$SSH_PORT"', calls[0])

    def test_ssh_never_prompts_or_weakens_host_key_checking(self):
        text = _source()
        self.assertIn("BatchMode=yes", text)
        self.assertIn("StrictHostKeyChecking=accept-new", text)
        self.assertNotIn("StrictHostKeyChecking=no", text)
        self.assertNotIn("PasswordAuthentication=yes", text)

    def test_every_remote_step_goes_through_the_remote_wrapper(self):
        self.assertIn("remote() {", _source())
        body = _function("remote")
        self.assertIn('-i "$SSH_KEY"', body)
        self.assertIn('-p "$SSH_PORT"', body)
        for step in STEP_FUNCTIONS:
            self.assertRegex(
                _function(step), r"\bremote \S|\bprobe remote \S",
                f"{step} does not use the remote wrapper")


class SequenceTests(unittest.TestCase):
    def test_main_calls_the_steps_in_the_one_allowed_order(self):
        body = _function("main")
        self.assertTrue(
            _ordered(body, ("parse_args", "validate_settings",
                            *STEP_FUNCTIONS)),
            "main does not run the launch steps in order")
        self.assertLess(body.index("capture_frame"), body.index("LAUNCH_OK"))
        self.assertIn('\nmain "$@"', _source())

    def test_each_step_function_announces_its_number(self):
        for number, step in enumerate(STEP_FUNCTIONS, 1):
            with self.subTest(step=step):
                self.assertIn(f"STEP {number}/5", _function(step))

    def test_reachability_is_checked_before_any_lock_decision(self):
        body = _function("main")
        self.assertLess(body.index("require_guest_reachable"),
                        body.index("clear_stale_lock"))

    def test_unreachable_guest_is_a_refusal_not_a_retry(self):
        body = _function("require_guest_reachable")
        self.assertIn("remote true", body)
        self.assertIn("guest unreachable", body)
        self.assertIn("exit 3", body)
        self.assertNotIn("sleep", body)

    def test_start_enters_the_guest_home_before_launching(self):
        body = _function("start_app_detached")
        self.assertIn(
            'remote sh -s -- "$BINARY" "$LOG_PATH" "$GUEST_HOME" '
            '"$GUEST_DISPLAY" "$LOCK_PATH"', body)
        self.assertLess(body.index('cd "$3"'), body.index('setsid -f'))

    def test_start_tells_the_app_the_lock_path_the_script_clears(self):
        body = _function("start_app_detached")
        self.assertIn('export CANOPY_SINGLE_INSTANCE_LOCK="$5"', body)
        self.assertLess(body.index('CANOPY_SINGLE_INSTANCE_LOCK'),
                        body.index('setsid -f'),
                        "the app must be told the lock path before it starts")

    def test_start_forces_x11_xcb_and_drops_wayland(self):
        body = _function("start_app_detached")
        self.assertTrue(
            _ordered(body, ('export QT_QPA_PLATFORM=xcb',
                            'export XDG_SESSION_TYPE=x11',
                            'unset WAYLAND_DISPLAY',
                            'setsid -f')),
            "xcb must be forced before the binary starts")
        self.assertNotIn("QT_QPA_PLATFORM=wayland", _source())

    def test_start_detaches_with_its_log_in_a_named_file(self):
        body = _function("start_app_detached")
        self.assertIn('setsid -f "$1" >"$2" 2>&1 </dev/null', body)

    def test_start_truncates_the_log_before_the_binary_starts(self):
        body = _function("start_app_detached")
        self.assertIn(': > "$2"', body)
        self.assertLess(body.index(': > "$2"'), body.index('setsid -f'),
                        "a stale ready marker from an earlier run could win")

    def test_wait_uses_a_deadline_and_the_ready_marker(self):
        body = _function("wait_for_ready")
        self.assertIn("deadline=$((SECONDS + READY_TIMEOUT))", body)
        self.assertIn('while [ "$SECONDS" -lt "$deadline" ]', body)
        self.assertIn('grep -Fq -- "$READY_MARKER" "$LOG_PATH"', body)

    def test_wait_also_requires_a_mapped_window(self):
        body = _function("wait_for_ready")
        self.assertIn("window_is_mapped", body)
        self.assertIn("WINDOW_MAPPED", body)
        self.assertIn(
            'xdotool search --onlyvisible --pid "$APP_PID"',
            _function("window_is_mapped"))


class StaleLockTests(unittest.TestCase):
    def test_absent_lock_returns_without_removing_anything(self):
        body = _function("clear_stale_lock")
        self.assertIn('probe remote test -e "$LOCK_PATH"', body)
        self.assertIn("LOCK=absent", body)
        self.assertLess(body.index("LOCK=absent"), body.index("rm -f"))

    def test_lock_is_cleared_only_after_the_pid_check_says_gone(self):
        body = _function("clear_stale_lock")
        self.assertIn('probe remote test -d "/proc/$pid"', body)
        self.assertIn("refusing to clear it", body)
        self.assertLess(body.index('test -d "/proc/$pid"'),
                        body.index("rm -f"))

    def test_lock_is_cleared_only_after_the_name_check_says_gone(self):
        body = _function("clear_stale_lock")
        self.assertIn('probe remote pgrep -f -- "$PROCESS_PATTERN"', body)
        self.assertIn("refusing to clear the lock", body)
        self.assertLess(body.index("pgrep -f --"), body.index("rm -f"))

    def test_removal_is_guarded_and_confined_to_the_home_or_runtime_dir(self):
        body = _function("clear_stale_lock")
        self.assertIn('require_removable_lock "$LOCK_PATH"', body)
        self.assertLess(body.index('require_removable_lock "$LOCK_PATH"'),
                        body.index("rm -f"))
        guard = _function("require_removable_lock")
        self.assertIn('"$GUEST_HOME"/*', guard)
        self.assertIn("/run/user/*/canopy-classic-spike.lock", guard)
        self.assertIn("die ", guard)

    def test_there_is_one_removal_and_it_is_never_recursive(self):
        code = _code()
        removals = [line for line in code.splitlines()
                    if re.search(r"(?<![\w-])rm\s", line)]
        self.assertEqual(len(removals), 1, removals)
        self.assertNotIn("rm -rf", code)
        self.assertIn('"$LOCK_PATH"', removals[0])

    def test_a_dropped_connection_is_not_read_as_gone(self):
        body = _function("probe")
        self.assertIn('0|1) return "$rc"', body)
        self.assertIn('die "guest command failed', body)
        self.assertLess(body.index("0|1)"), body.index("die "))

    def test_lock_pid_is_parsed_inside_the_guest_not_on_a_host_pipe(self):
        body = _function("clear_stale_lock")
        self.assertIn('sh -s -- "$LOCK_PATH"', body)
        self.assertIn('"pid"', body)
        self.assertIn("<<'REMOTE'", body)


class TimeoutAndRefusalTests(unittest.TestCase):
    def test_timeout_prints_the_last_twenty_log_lines(self):
        body = _function("wait_for_ready")
        self.assertIn("TIMEOUT reason=ready_not_seen", body)
        self.assertIn("--- last 20 log lines:", body)
        self.assertIn('tail -n 20 -- "$LOG_PATH"', body)
        self.assertLess(body.index("TIMEOUT reason=ready_not_seen"),
                        body.index("tail -n 20"))

    def test_timeout_exits_non_zero_after_the_log_tail(self):
        body = _function("wait_for_ready")
        self.assertLess(body.index("tail -n 20"), body.index("exit 5"))
        self.assertIn("window_mapped=", body)

    def test_capture_refuses_a_frame_without_the_ready_marker(self):
        body = _function("capture_frame")
        gate = body.index('[ "$READY_MARKER_SEEN" -ne 1 ]')
        self.assertLess(gate, body.index("import -window root"),
                        "capture must not run before the ready gate")
        self.assertIn("reason=ready_marker_absent", body)
        self.assertIn("refusing to capture a frame", body)
        self.assertIn("exit 6", body)

    def test_capture_refusal_names_the_marker_and_the_log(self):
        body = _function("capture_frame")
        self.assertIn("the ready marker %s was never seen in %s", body)
        self.assertIn('"$READY_MARKER" "$LOG_PATH"', body)

    def test_capture_refuses_an_unmapped_window(self):
        body = _function("capture_frame")
        gate = body.index('[ "$WINDOW_MAPPED" -ne 1 ]')
        self.assertLess(gate, body.index("import -window root"))
        self.assertIn("reason=window_not_mapped", body)

    def test_exactly_one_frame_is_taken(self):
        self.assertEqual(_code().count("import -window root"), 1)

    def test_capture_reports_the_frame_digest(self):
        self.assertIn('FRAME path=%s sha256=%s', _function("capture_frame"))


class FlagContractTests(unittest.TestCase):
    def test_every_setting_has_the_exact_documented_default(self):
        text = _source()
        for flag, variable, default in DEFAULTS:
            with self.subTest(flag=flag):
                self.assertIn(f"{variable}={default}\n", text)

    def test_every_setting_is_parsed_from_its_flag(self):
        text = _source()
        for flag, variable, _default in DEFAULTS:
            with self.subTest(flag=flag):
                self.assertRegex(
                    text,
                    rf"(?m)^\s*{re.escape(flag)}\) "
                    rf"{variable}=\$\(arg_value")

    def test_usage_documents_every_flag(self):
        header = _source().split("set -euo pipefail", 1)[0]
        for flag, _variable, _default in DEFAULTS:
            with self.subTest(flag=flag):
                self.assertIn(flag, header)

    def test_help_exits_zero_before_any_guest_work(self):
        self.assertIn("--help|-h) usage; exit 0", _source())

    def test_unknown_flag_is_rejected_by_name(self):
        self.assertIn('*) die "unknown argument:', _source())

    def test_port_and_both_deadlines_are_validated(self):
        body = _function("validate_settings")
        self.assertIn('is_uint "$SSH_PORT"', body)
        self.assertIn('[ "$SSH_PORT" -le 65535 ]', body)
        self.assertIn('is_uint "$CONNECT_TIMEOUT"', body)
        self.assertIn('is_uint "$READY_TIMEOUT"', body)

    def test_every_guest_path_is_validated_under_the_home_directory(self):
        body = _function("validate_settings")
        self.assertIn('for path in "$BINARY" "$LOG_PATH" "$SCREENSHOT_PATH"; do',
                      body)
        self.assertIn('require_under_guest_home "$path"', body)
        self.assertIn('require_removable_lock "$LOCK_PATH"', body)

    def test_ssh_key_readability_is_checked_before_connecting(self):
        body = _function("validate_settings")
        self.assertIn('[ -r "$SSH_KEY" ]', body)

    def test_guest_home_must_be_absolute_and_is_normalised(self):
        body = _function("validate_settings")
        self.assertIn("GUEST_HOME=${GUEST_HOME%/}", body)
        self.assertIn("must be an absolute path", body)


if __name__ == "__main__":
    unittest.main()

class LiveLockExitCodeTests(unittest.TestCase):
    """The header advertises exit 4 for a live lock; both refusal paths must use it."""

    def setUp(self):
        self.text = SCRIPT.read_text(encoding="utf-8")

    def branch_after(self, needle):
        index = self.text.index(needle)
        return self.text[index:index + 600]

    def test_live_pid_refusal_exits_four(self):
        branch = self.branch_after("held by live pid")
        self.assertIn("exit 4", branch)
        self.assertNotIn("die ", branch.split("exit 4")[0])

    def test_process_match_refusal_exits_four(self):
        branch = self.branch_after("still matches")
        self.assertIn("exit 4", branch)
        self.assertNotIn("die ", branch.split("exit 4")[0])
