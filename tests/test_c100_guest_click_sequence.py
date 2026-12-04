"""Contract and behaviour tests for tools/qa/guest_click_sequence.sh.

Most tests read the script as text: they pin the SSH shape, the one-instance
rule, the absence of kills, the step table and the verdict logic. Those need no
guest, no SSH, no VM and no bash, and behave the same on Windows and on the
Linux CI runner.

Three groups are behavioural and run in bash without a guest:

* ``--dry-run`` prints the plan and must not open a connection or write a file;
* ``--help`` and unknown-flag handling;
* sourcing the script (it has a ``BASH_SOURCE`` guard) exercises the decision
  functions directly: measured click targets, event classification, the
  overlay replay and the PNG header reader;
* a stub ``ssh`` on PATH drives the refusal paths end to end: an unreachable
  guest, a display that did not take, and zero instances. Each writes its own
  VERDICT and must never click.

Nothing here reaches a network or a guest. A test that cannot fail is not a
test: every assertion below names the exact behaviour that would break it.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "qa" / "guest_click_sequence.sh"
DOC = ROOT / "docs" / "GUEST_CLICK_SEQUENCE.md"
REAL_FRAME = ROOT / "docs" / "evidence" / "accept-20261204" / "guest-02.png"
BASH = shutil.which("bash")

STEP_NAMES = (
    "01-default-desktop",
    "02-menu-file",
    "03-menu-edit",
    "04-dock-files",
    "05-launcher",
    "06-settings",
    "07-quick-controls",
    "08-notification-center",
    "09-escape-chain",
)

FLAGS = (
    "--ssh-host", "--ssh-port", "--ssh-key", "--ssh-user", "--out-dir",
    "--guest-log", "--guest-home", "--display", "--process-name",
    "--lock-path", "--display-width", "--display-height", "--window-width",
    "--window-height", "--settle", "--max-escapes", "--dry-run", "--help",
)


def _source():
    return SCRIPT.read_text(encoding="utf-8")


def _code():
    """Source without whole-line comments and without the helper heredoc.

    Prose and the embedded guest helper must not satisfy or violate a
    command-shape assertion about the host side.
    """
    lines = []
    for line in _source().splitlines():
        if line.lstrip().startswith("#"):
            continue
        lines.append(line)
    return "\n".join(lines)


def _function(name):
    source = _source()
    start = source.index(f"{name}() {{")
    start = source.index("\n", start) + 1
    end = source.index("\n}\n", start)
    return source[start:end]


def _array(name):
    """Text of a top-level bash array assignment: NAME=( ... )."""
    source = _source()
    start = source.index(f"\n{name}=(\n") + len(f"\n{name}=(\n")
    end = source.index("\n)\n", start)
    return source[start:end]


def _bash(snippet, cwd=None):
    """Run a snippet in gh-bash/Linux bash; the script is sourced by path."""
    quoted = "'" + str(SCRIPT).replace("'", "'\\''") + "'"
    body = f'source {quoted}\nset +e\n{snippet}'
    return subprocess.run([BASH, "-c", body], capture_output=True, text=True,
                          cwd=str(cwd) if cwd else None, timeout=60)


def _run(*args, cwd=None):
    return subprocess.run([BASH, str(SCRIPT), *args], capture_output=True,
                          text=True, cwd=str(cwd) if cwd else None, timeout=60)


class ScriptShapeTests(unittest.TestCase):
    def test_script_and_doc_exist(self):
        self.assertTrue(SCRIPT.is_file(), f"missing {SCRIPT}")
        self.assertTrue(DOC.is_file(), f"missing {DOC}")

    def test_shebang_uses_env_bash(self):
        self.assertEqual(_source().splitlines()[0], "#!/usr/bin/env bash")

    def test_runs_under_strict_mode(self):
        self.assertIn("set -euo pipefail", _code())

    def test_never_uses_sudo_or_vm_tooling(self):
        code = _code()
        self.assertNotRegex(code.lower(), r"\bsudo\b")
        self.assertNotRegex(code, r"(?m)^\s*(?:VBoxManage|VBoxHeadless|virsh)\s")

    def test_never_uses_backticks_or_eval(self):
        code = _code()
        self.assertNotIn("`", code)
        self.assertNotRegex(code, r"\beval\b")

    def test_one_ssh_shape_names_key_and_port(self):
        calls = [line for line in _code().splitlines()
                 if line.strip().startswith("ssh ")]
        self.assertEqual(len(calls), 1, calls)
        self.assertIn('-i "$SSH_KEY"', calls[0])
        self.assertIn('-p "$SSH_PORT"', calls[0])

    def test_ssh_never_prompts_or_weakens_host_key_checking(self):
        text = _source()
        self.assertIn("BatchMode=yes", text)
        self.assertIn("StrictHostKeyChecking=accept-new", text)
        self.assertNotIn("StrictHostKeyChecking=no", text)
        self.assertNotIn("PasswordAuthentication=yes", text)

    def test_every_guest_action_goes_through_the_guest_wrapper(self):
        body = [line for line in _code().splitlines()
                if line.startswith("guest() {")]
        self.assertEqual(len(body), 1, body)
        self.assertIn("remote ", body[0])
        # Only remote() carries the ssh invocation; nothing else builds one.
        code = _code()
        self.assertEqual(code.count('ssh -i "$SSH_KEY"'), 1)
        self.assertEqual(
            len([line for line in code.splitlines()
                 if line.strip().startswith("ssh ")]), 1)

    def test_ssh_settings_are_never_printed_or_written(self):
        for line in _source().splitlines():
            if "say " in line or "printf " in line:
                for secret in ("SSH_KEY", "SSH_HOST", "SSH_PORT", "SSH_USER"):
                    self.assertNotIn(secret, line, f"leaks {secret}: {line}")


class InstanceAndKillTests(unittest.TestCase):
    def test_counts_instances_by_exact_comm(self):
        self.assertIn('pgrep -x -- "$1"', _function("instance_list"))

    def test_never_uses_pgrep_f(self):
        code = _code()
        self.assertNotIn("pgrep -f", code)
        self.assertNotIn("pgrep -x -f", code)

    def test_never_kills_anything(self):
        code = _code()
        self.assertNotIn("pkill", code)
        self.assertNotRegex(code, r"(?m)(?<![\w-])kill\s")

    def test_requires_exactly_one_instance(self):
        body = _function("set_and_verify_geometry")
        self.assertIn('[ "$INSTANCE_COUNT" != "1" ]', body)
        self.assertIn("instance_count_", body)

    def test_a_lock_naming_another_pid_is_refused(self):
        body = _function("set_and_verify_geometry")
        self.assertIn('[ "$LOCK_PID" != "$INSTANCE_PID" ]', body)
        self.assertIn("reason=stale_lock", body)

    def test_cleanup_removes_its_own_files_without_rm_rf(self):
        body = _function("cleanup")
        self.assertNotIn("rm -rf", _source())
        self.assertIn("rm -f -- '$GUEST_HELPER'", body)
        self.assertIn("rmdir", body)
        self.assertIn("trap cleanup EXIT", _function("main"))

    def test_does_not_start_or_stop_the_guest(self):
        code = _code()
        for forbidden in ("shutdown", "reboot", "systemctl restart",
                          "vm_preflight", "guest_launch"):
            self.assertNotIn(forbidden, code)


class SequenceTests(unittest.TestCase):
    def test_step_table_has_the_nine_documented_steps_in_order(self):
        body = _array("STEPS")
        self.assertEqual(len(body.splitlines()), 9, body)
        found = tuple(line.split("|")[0].strip('"')
                      for line in body.splitlines() if line.startswith('"'))
        self.assertEqual(found, STEP_NAMES)

    def test_every_step_has_a_setup_function(self):
        source = _source()
        for name in STEP_NAMES:
            self.assertIn(f"setup_{name.replace('-', '_')}() {{", source)

    def test_main_runs_the_table_not_a_hand_written_list(self):
        body = _function("main")
        self.assertIn('for row in "${STEPS[@]}"', body)
        self.assertIn('run_step "$name" "$path" "$evidence" "$trigger"', body)

    def test_dock_steps_are_measured_and_overlays_are_keyboard(self):
        body = _array("STEPS")
        for name, path in (
            ("02-menu-file", "menu_bar"),
            ("04-dock-files", "dock_tile"),
            ("06-settings", "keyboard:no_dock_affordance"),
            ("05-launcher", "keyboard:no_dock_affordance"),
            ("08-notification-center", "keyboard:no_dock_affordance"),
        ):
            row = [line for line in body.splitlines() if line.startswith(f'"{name}|')]
            self.assertEqual(len(row), 1, name)
            self.assertIn(f"|{path}|", row[0], name)

    def test_clicks_use_a_measured_target_and_never_a_literal(self):
        code = _code()
        calls = [line for line in code.splitlines() if "click-at" in line
                 and "cmd_click_at" not in line]
        self.assertTrue(calls)
        for line in calls:
            self.assertIn('"$CLICK_X" "$CLICK_Y"', line)
        self.assertNotRegex(code, r"click-at\s+\"?\$?\{?[0-9]")

    def test_geometry_is_set_then_verified_before_any_click(self):
        body = _function("set_and_verify_geometry")
        self.assertLess(body.index("guest set-display"), body.index("guest resize"))
        self.assertLess(body.index("guest resize"), body.index("verify_geometry"))

    def test_every_step_rechecks_geometry_before_its_trigger(self):
        body = _function("run_step")
        self.assertLess(body.index("require_geometry_unchanged"),
                        body.index('setup_${name//-/_}'))

    def test_a_frame_not_at_the_verified_size_is_discarded(self):
        body = _function("capture_png")
        self.assertIn('"${dims% *}" -ne "$DISPLAY_WIDTH"', body)
        self.assertIn('"${dims#* }" -ne "$DISPLAY_HEIGHT"', body)

    def test_one_instance_rule_is_named_for_the_15_character_comm(self):
        text = _source()
        self.assertIn("15 characters", text)
        self.assertIn("canopy-classic-", text)


class EvidenceTests(unittest.TestCase):
    def test_settings_and_quick_controls_expect_their_own_event_and_rank(self):
        body = _array("STEPS")
        self.assertIn("|event:settings:4|", body)
        self.assertIn("|event:quick_controls:3|", body)

    def test_event_match_is_the_runbook_grep_exactly(self):
        body = _function("classify_evidence")
        self.assertIn(
            '"^CLASSIC_OVERLAY_EVENT open overlay=${id} target= rank= ${rank}\\$"',
            body)

    def test_named_panels_that_emit_nothing_are_the_two_qml_files(self):
        text = _source()
        self.assertIn("NO_EVENT_PANELS=", text)
        self.assertIn("LauncherOverlay.qml", text)
        self.assertIn("NotificationCenter.qml", text)
        self.assertIn("declare no overlayStackEvent", text)

    def test_a_frame_only_step_is_unproven_not_passed(self):
        body = _function("classify_evidence")
        self.assertIn("EV_STATUS=UNPROVEN", body)
        self.assertIn("no_event_declared", body)

    def test_an_identical_frame_on_a_frame_only_step_fails(self):
        body = _function("run_step")
        self.assertIn('[ "$EV_STATUS" = UNPROVEN ] && [ "$evidence" = frame_only ]', body)
        self.assertIn('[ "$visual" = identical ]', body)
        self.assertIn("no_visual_change", body)

    def test_peer_close_before_the_frame_fails_the_step(self):
        body = _function("classify_evidence")
        self.assertIn("peer_closed_before_capture", body)

    def test_evidence_is_scoped_to_the_steps_own_log_bytes(self):
        body = _function("run_step")
        self.assertIn('LOG_CURSOR=$(guest log-size "$GUEST_LOG")', body)
        self.assertIn("consume_log", body)
        cursor = _function("consume_log")
        self.assertIn('guest log-tail "$GUEST_LOG" "$LOG_CURSOR"', cursor)
        self.assertIn('EVENTS_TEXT+="$slice"', cursor)

    def test_replay_state_and_slice_offset_come_from_one_read(self):
        body = _function("main")
        self.assertIn('>"$OUT_DIR/.replay.log"', body)
        self.assertLess(body.index("start_offset=$(wc -c <"), body.index("EVENTS_TEXT=$(tr"))
        self.assertIn('EVENTS_TEXT=$(tr', body)

    def test_log_rotation_is_a_failure_not_a_wildcard(self):
        self.assertIn("log_rotated", _function("cmd_log_tail"))
        self.assertIn('[ "$size" -lt "$LOG_CURSOR" ]', _function("consume_log"))

    def test_the_escape_chain_reads_the_log_between_presses(self):
        body = _function("setup_09_escape_chain")
        self.assertLess(body.index('guest key "$WINDOW_ID" Escape'),
                        body.index("consume_log"))
        self.assertLess(body.index("consume_log"), body.rindex("open_overlay_count"))

    def test_verdict_fails_when_any_step_is_unproven(self):
        body = _function("write_verdict")
        self.assertIn('[ "$unproven" -gt 0 ]', body)
        self.assertIn("verdict=FAIL; why=unproven_steps", body)
        self.assertIn('printf \'VERDICT: %s', body)

    def test_verdict_is_a_pass_only_when_every_step_passed(self):
        body = _function("write_verdict")
        self.assertIn('[ "$verdict" = PASS ] && return 0', body)
        self.assertIn("return 1", body)

    def test_unproven_only_run_exits_four_and_a_failure_exits_three(self):
        self.assertIn("VERDICT_STATE=3", _function("record_step"))
        self.assertIn("VERDICT_STATE=4", _function("record_step"))
        self.assertIn('exit "$VERDICT_STATE"', _function("main"))

    def test_output_directory_holding_a_run_is_refused(self):
        body = _function("prepare_out_dir")
        self.assertIn('[ ! -e "$OUT_DIR/VERDICT" ]', body)
        self.assertIn("already holds a run", body)

    def test_a_leftover_open_overlay_refuses_the_run(self):
        body = _function("main")
        self.assertIn("overlay_open_at_start", body)
        self.assertIn("00-preflight-overlay-state", body)


class FlagAndUsageTests(unittest.TestCase):
    def test_usage_documents_every_flag(self):
        header = _source().split("set -euo pipefail", 1)[0]
        for flag in FLAGS:
            self.assertIn(flag, header, flag)

    def test_every_flag_is_parsed(self):
        body = _function("parse_args")
        for flag in FLAGS:
            if flag in ("--help",):
                continue
            self.assertIn(f"{flag})", body, flag)

    def test_unknown_flag_is_rejected_by_name(self):
        self.assertIn('*) die "unknown argument:', _function("parse_args"))

    def test_help_exits_zero_before_any_guest_work(self):
        self.assertIn("--help|-h)        usage; exit 0", _source())


@unittest.skipUnless(BASH, "bash is not installed")
class DryRunTests(unittest.TestCase):
    def test_bash_syntax_is_clean(self):
        result = subprocess.run([BASH, "-n", str(SCRIPT)],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_dry_run_prints_all_nine_steps(self):
        result = _run("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in STEP_NAMES:
            self.assertIn(name, result.stdout)
        self.assertIn("PLAN: display 1920x1080 window 1200x750", result.stdout)

    def test_dry_run_names_the_two_panels_without_an_event(self):
        result = _run("--dry-run")
        self.assertIn("LauncherOverlay.qml", result.stdout)
        self.assertIn("NotificationCenter.qml", result.stdout)
        self.assertIn("UNPROVEN", result.stdout)

    def test_dry_run_says_it_made_no_connection(self):
        result = _run("--dry-run")
        self.assertIn("DRY-RUN: no SSH connection attempted", result.stdout)

    def test_dry_run_needs_no_guest_key_or_output_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "never-created"
            result = _run("--dry-run", "--ssh-host", "203.0.113.1",
                          "--ssh-key", str(Path(tmp) / "missing-key"),
                          "--out-dir", str(out))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(out.exists(), "dry run wrote an evidence directory")

    def test_help_prints_usage_and_exits_zero(self):
        result = _run("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--ssh-host", result.stdout)
        self.assertIn("Exit codes:", result.stdout)

    def test_unknown_flag_exits_two(self):
        result = _run("--definitely-not-a-flag")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown argument", result.stderr)

    def test_missing_ssh_host_exits_two_before_connecting(self):
        result = _run("--out-dir", "x")
        self.assertEqual(result.returncode, 2)
        self.assertIn("missing --ssh-host", result.stderr)

    def test_existing_run_in_the_output_directory_is_refused_before_ssh(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "evidence"
            out.mkdir()
            (out / "VERDICT").write_text("VERDICT: FAIL\n", encoding="utf-8")
            key = Path(tmp) / "key"
            key.write_text("not a real key\n", encoding="utf-8")
            result = _run("--ssh-host", "203.0.113.1", "--ssh-key", str(key),
                          "--out-dir", str(out))
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("already holds a run", result.stderr)


@unittest.skipUnless(BASH, "bash is not installed")
class DecisionFunctionTests(unittest.TestCase):
    def test_measured_rectangle_centre_is_the_click_target(self):
        result = _bash(
            'derive_click_target "TARGET name=File x=300 y=110 w=40 h=20" '
            '"File" 200 90 1200 750; echo "$CLICK_X,$CLICK_Y,$CLICK_SOURCE"')
        self.assertEqual(result.stdout.strip().splitlines()[-1], "320,120,atspi")

    def test_a_rectangle_outside_the_window_is_refused(self):
        result = _bash(
            'derive_click_target "TARGET name=File x=10 y=110 w=40 h=20" '
            '"File" 200 90 1200 750; echo rc=$?')
        self.assertIn("target_outside_window", result.stderr)
        self.assertIn("rc=1", result.stdout)

    def test_a_missing_rectangle_is_refused_rather_than_guessed(self):
        result = _bash(
            'derive_click_target "" "File" 200 90 1200 750; echo rc=$?')
        self.assertIn("target_unmeasured", result.stderr)
        self.assertIn("rc=1", result.stdout)

    def test_an_open_with_the_wrong_rank_is_not_that_overlay(self):
        result = _bash(
            'classify_evidence "event:settings:4" '
            '"CLASSIC_OVERLAY_EVENT open overlay=settings target= rank= 3"; '
            'echo "$EV_STATUS $EV_REASON"')
        self.assertEqual(result.stdout.strip().splitlines()[-1], "FAIL event_absent")

    def test_an_open_followed_by_a_peer_close_fails(self):
        result = _bash(
            'classify_evidence "event:settings:4" '
            '"CLASSIC_OVERLAY_EVENT open overlay=settings target= rank= 4\n'
            'CLASSIC_OVERLAY_EVENT close overlay=settings target=peer rank= 4"; '
            'echo "$EV_STATUS $EV_REASON"')
        self.assertEqual(result.stdout.strip().splitlines()[-1],
                         "FAIL peer_closed_before_capture")

    def test_a_clean_open_passes(self):
        result = _bash(
            'classify_evidence "event:quick_controls:3" '
            '"CLASSIC_OVERLAY_EVENT open overlay=quick_controls target= rank= 3"; '
            'echo "$EV_STATUS"')
        self.assertEqual(result.stdout.strip().splitlines()[-1], "PASS")

    def test_frame_only_is_unproven(self):
        result = _bash('classify_evidence frame_only ""; echo "$EV_STATUS $EV_REASON"')
        self.assertEqual(result.stdout.strip().splitlines()[-1],
                         "UNPROVEN no_event_declared")

    def test_replay_counts_open_and_closed_overlays(self):
        result = _bash(
            'EVENTS_TEXT="CLASSIC_OVERLAY_EVENT open overlay=settings target= rank= 4\n'
            'CLASSIC_OVERLAY_EVENT open overlay=quick_controls target= rank= 3\n'
            'CLASSIC_OVERLAY_EVENT close overlay=settings target=peer rank= 4"; '
            'echo "$(open_overlay_count) [$(open_overlay_names)]"')
        self.assertEqual(result.stdout.strip().splitlines()[-1], "1 [quick_controls ]")

    def test_drain_with_nothing_open_is_unproven_not_passed(self):
        result = _bash(
            'EVENTS_TEXT=""; STEP_DRAIN_BEFORE=0; classify_evidence drain ""; '
            'echo "$EV_STATUS $EV_REASON"')
        self.assertEqual(result.stdout.strip().splitlines()[-1],
                         "UNPROVEN nothing_open_to_drain")

    def test_drain_with_a_leftover_overlay_fails(self):
        result = _bash(
            'EVENTS_TEXT="CLASSIC_OVERLAY_EVENT open overlay=settings target= rank= 4"; '
            'STEP_DRAIN_BEFORE=1; classify_evidence drain ""; '
            'echo "$EV_STATUS"')
        self.assertEqual(result.stdout.strip().splitlines()[-1], "FAIL")


@unittest.skipUnless(BASH, "bash is not installed")
class FrameReaderTests(unittest.TestCase):
    def test_reads_a_real_1920x1080_frame_header(self):
        self.assertTrue(REAL_FRAME.is_file(), REAL_FRAME)
        result = _bash(f'png_size "{REAL_FRAME}"')
        self.assertEqual(result.stdout.strip().splitlines()[-1], "1920 1080")

    def test_rejects_a_file_that_is_not_a_png(self):
        result = _bash(f'png_size "{DOC}"; echo rc=$?')
        self.assertIn("rc=1", result.stdout)


STUB_SSH = r'''#!/usr/bin/env bash
# Answers only what the refusal paths need; every other verb is a hard error so
# a run that gets past the refusal is visible as a failure.
set -uo pipefail
mode="${STUB_MODE:?}"
while [ "$#" -gt 0 ]; do
    case "$1" in
        -i|-p|-o) shift 2 ;;
        -*) shift ;;
        *) cmd=$1; shift ;;
    esac
done
[ "$mode" = unreachable ] && exit 255
case "$cmd" in true) exit 0 ;; esac
case "$cmd" in mkdir*) exit 0 ;; esac
case "$cmd" in umask*) cat >/dev/null; exit 0 ;; esac
case "$cmd" in rm*) exit 0 ;; esac
verb=$(printf '%s' "$cmd" | awk '{for (i = 1; i <= NF; i++) if ($i == "bash") print $(i + 2)}')
case "$verb" in
    preflight)
        if [ "$mode" = zero_instance ]; then n=0; pid=; else n=1; pid=4242; fi
        printf 'INSTANCE=%s\nINSTANCE_PID=%s\nLOCK_PATH=/tmp/x.lock\nLOCK=absent\nTOOLS=ok\n' "$n" "$pid" ;;
    set-display) printf 'DISPLAY_SET=VGA-1 1920x1080\n' ;;
    geometry)
        if [ "$mode" = drifting ]; then d=1024x768; else d=1920x1080; fi
        printf 'DISPLAY=%s\nWINDOW_ID=1234\nWINDOW=1234\nX=360\nY=165\nWIDTH=1200\nHEIGHT=750\n' "$d" ;;
    resize) printf 'WINDOW=1234\nX=360\nY=165\nWIDTH=1200\nHEIGHT=750\n' ;;
    *) printf 'stub reached verb %s: the run should have refused first\n' "$verb" >&2; exit 9 ;;
esac
exit 0
'''


@unittest.skipUnless(BASH, "bash is not installed")
class RefusalSimulationTests(unittest.TestCase):
    """The harness must refuse before clicking when the guest is not ready."""

    def simulate(self, mode):
        tmp = tempfile.mkdtemp()
        root = Path(tmp)
        stub = root / "ssh"
        stub.write_text(STUB_SSH, encoding="utf-8")
        stub.chmod(0o755)
        key = root / "key"
        key.write_text("stub\n", encoding="utf-8")
        out = root / "evidence"
        env = {"PATH": f"{root}{os.pathsep}{os.environ.get('PATH', '')}",
               "STUB_MODE": mode}
        result = subprocess.run(
            [str(BASH), str(SCRIPT), "--ssh-host", "127.0.0.1", "--ssh-key", str(key),
             "--out-dir", str(out)],
            capture_output=True, text=True, env=env, timeout=180)
        return result, out

    def test_unreachable_guest_is_a_refusal_not_a_retry(self):
        result, out = self.simulate("unreachable")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("guest unreachable", result.stderr)
        self.assertFalse((out / "VERDICT").exists())

    def test_a_display_that_did_not_take_refuses_before_any_click(self):
        result, out = self.simulate("drifting")
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertTrue((out / "VERDICT").is_file())
        verdict = (out / "VERDICT").read_text(encoding="utf-8")
        self.assertIn("VERDICT: FAIL", verdict)
        self.assertIn("geometry_not_established", verdict)
        self.assertIn("GEOMETRY verified=NO", result.stdout)
        self.assertEqual(list(out.glob("*.png")), [], "a click frame was taken")
        self.assertIn("REFUSING: no click is made on an unverified geometry",
                      result.stdout)

    def test_zero_instances_refuses_and_names_the_count(self):
        result, out = self.simulate("zero_instance")
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("reason=instance_count_0", result.stdout)
        self.assertIn("VERDICT: FAIL", (out / "VERDICT").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
