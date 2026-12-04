"""Contract tests for tools/qa/capture_classic_acceptance.sh.

These tests never touch a VM. They parse the script, run `bash -n`, invoke its
argument validation in a sanitised environment, and drive one full capture
from stub `ssh` and `VBoxManage` binaries that write real PNGs. The manifest
from that stub capture is then checked with the script's own `--verify` mode.

Exit statuses, and why 3840 appears on Windows
----------------------------------------------
An assertion in this module says what the script *did* -- "refused with its
configuration error", "died from SIGTERM" -- never which number it printed.
The same event is spelled differently by each host:

  event                            POSIX (subprocess)   Windows
  script `exit N`, 0 <= N <= 255          N                N
  script dies from signal S              -S              S << 8
  hard kill from outside                 -S        killer's code, e.g. 1

Windows has no POSIX signals, so a Cygwin/MSYS `bash.exe` that dies from a
signal raised inside its own runtime is reaped with the *raw POSIX wait
status*, which packs the signal number into bits 8..15:

    15 << 8 = 3840 = 0x0F00        SIGTERM
     2 << 8 =  512 = 0x0200        SIGINT

3840 is therefore not another spelling of "exit 2". A script-level status
crosses the Win32 boundary unchanged and the runtime masks it to 0..255, so
no refusal can produce it: a value above 255 whose low byte is zero always
means "killed by that signal". 3840 in a failure message means a watchdog, a
deadline or a hard kill stopped the shell before it could refuse -- an
environment fault, not a contract violation.

Measured on Windows 11 with Cygwin bash 5.3, per the arithmetic above:
`bash -c 'exit 2'` reports 2 and `bash -c 'kill -TERM $$'` reports 3840. The
one thing Windows cannot separate is an *external* TerminateProcess: the
killer chooses the exit code and Python passes 1, so a hard kill is
indistinguishable from `exit 1`. That case is skipped there with the reason
instead of being asserted loosely.

`acceptable_exit_codes` and `decode_exit` below are the only place those
encodings appear. Pass `platform="posix"` or `"windows"` to check both.
"""
import hashlib
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "qa" / "capture_classic_acceptance.sh"
HOWTO = ROOT / "docs" / "evidence" / "ACCEPTANCE_HOWTO.md"
BASH = shutil.which("bash")

REQUIRED = (
    ("--ssh-host", "CANOPY_SSH_HOST", "127.0.0.1"),
    ("--ssh-port", "CANOPY_SSH_PORT", "2223"),
    ("--ssh-key", "CANOPY_SSH_KEY", "/home/canopy/.ssh/id_ed25519"),
    ("--vboxmanage", "CANOPY_VBOXMANAGE", "VBoxManage"),
    ("--vm-name", "CANOPY_VM_NAME", "Canopy-Test-Plasma6"),
    ("--out-dir", "CANOPY_OUT_DIR", "/tmp/canopy-acceptance-out"),
    ("--workdir", "CANOPY_GUEST_WORKDIR", "/home/canopy/canopy-native"),
)
EXPECTED_STATES = 8
HARNESS_VERSION = "canopy.classic.acceptance.capture/2"
HELPER_OPEN = 'cat > "$1" <<\'GUEST_HELPER\'\n'
HELPER_CLOSE = "\nGUEST_HELPER\n"

# ---------------------------------------------------------------------------
# Exit statuses across the Win32 boundary (see the module docstring).
# ---------------------------------------------------------------------------
PLATFORM_POSIX = "posix"
PLATFORM_WINDOWS = "windows"
THIS_PLATFORM = PLATFORM_WINDOWS if os.name == "nt" else PLATFORM_POSIX
SIGNAL_BITS = 8
EXIT_CODE_MAX = 255
LOW_BYTE = 0xFF
HARD_KILL_SKIP_REASON = (
    "Windows TerminateProcess records the exit code its killer chose, and "
    "Python passes 1, so a hard-killed script cannot be told apart from one "
    "that exited 1; POSIX reports -SIGKILL and only there does this mean "
    "anything")


def platform_name(platform=None):
    """The platform under test: the real host unless a caller simulates one."""
    if platform is None:
        return THIS_PLATFORM
    if platform not in (PLATFORM_POSIX, PLATFORM_WINDOWS):
        raise ValueError(f"unknown platform: {platform!r}")
    return platform


def signal_number(name):
    """The number behind a signal name, e.g. ``"SIGTERM"`` -> 15."""
    try:
        return int(signal.Signals[name])
    except KeyError:
        raise ValueError(f"unknown signal: {name!r}") from None


def signal_exit_code(signo, platform=None):
    """The code an observer reports for a process that died from `signo`."""
    if platform_name(platform) == PLATFORM_WINDOWS:
        return int(signo) << SIGNAL_BITS
    return -int(signo)


def acceptable_exit_codes(expected, platform=None):
    """Every observed code that satisfies `expected` on `platform`.

    `expected` is a script-level exit status (0..255) or a signal name such
    as ``"SIGTERM"``. A code outside the returned set is a different event
    and must not be tolerated. A script-level status needs no translation:
    the Win32 runtime masks it to 8 bits, so it can never collide with the
    signal status of the same value, which always has bit 8 set.
    """
    platform = platform_name(platform)
    if isinstance(expected, str):
        return frozenset({signal_exit_code(signal_number(expected), platform)})
    code = int(expected)
    if not 0 <= code <= EXIT_CODE_MAX:
        raise ValueError(
            f"a script-level exit status is 0..{EXIT_CODE_MAX}, not {code}; "
            "name the signal when that is what is expected")
    return frozenset({code})


def decode_exit(code, platform=None):
    """What an observed return code means, as ``(kind, value)``.

    kind is ``"exit"`` with the script-level status as value, or ``"signal"``
    with the signal number. This decodes what `subprocess` reports on each
    host. It is scoped to the Cygwin/MSYS shell, the only kind of child this
    module spawns: a native Win32 program may legitimately exit with 0x0F00.
    """
    platform = platform_name(platform)
    code = int(code)
    if platform == PLATFORM_WINDOWS:
        if code > EXIT_CODE_MAX and code & LOW_BYTE == 0:
            return ("signal", code >> SIGNAL_BITS)
        return ("exit", code)
    if code < 0:
        return ("signal", -code)
    return ("exit", code)


def describe_exit(code, platform=None):
    """Name the event behind `code`, for an assertion message."""
    kind, value = decode_exit(code, platform)
    if kind == "signal":
        try:
            name = signal.Signals(value).name
        except ValueError:
            name = f"signal {value}"
        return f"was killed by {name} ({value}), rc={code}"
    return f"exited {value}, rc={code}"


def _expected_phrase(expected):
    if isinstance(expected, str):
        return f"die from {expected}"
    return f"exit {int(expected)}"


class ExitContractAssertions:
    """Assertions that name the event, not the number it happened to print.

    Every observed code goes through `acceptable_exit_codes`, so a signal
    death is reported as a signal death instead of as a wrong exit status,
    and the same assertion means the same thing on Windows and on POSIX.
    """

    def assert_exit_status(self, result, expected, message=""):
        codes = acceptable_exit_codes(expected)
        if result.returncode in codes:
            return
        detail = [f"expected the script to {_expected_phrase(expected)} "
                  f"(acceptable codes: {sorted(codes)}), but it "
                  f"{describe_exit(result.returncode)}"]
        if message:
            detail.append(message)
        if result.stderr:
            detail.append(f"stderr:\n{result.stderr.rstrip()}")
        self.fail("\n".join(detail))

    def assert_succeeded(self, result):
        self.assert_exit_status(result, 0)

    def assert_refused(self, result):
        """The script refused: its own configuration error, exit 2."""
        self.assert_exit_status(result, 2)

    def assert_failed(self, result):
        """The script or helper failed rather than reporting success."""
        self.assertNotEqual(result.returncode, 0,
                            f"expected a failure, but it "
                            f"{describe_exit(result.returncode)}")


def _script_text():
    return SCRIPT.read_text(encoding="utf-8")


def _states():
    block = re.search(r"^STATES=\(\n(.*?)^\)$", _script_text(), re.S | re.M)
    if block is None:
        raise AssertionError("STATES array not found")
    return re.findall(
        r'^"([0-9]{2}-[a-z0-9-]+)\|([^"|]+)"$', block.group(1), re.M)


def _function_body(name):
    text = _script_text()
    start = text.index(f"{name}() {{")
    start = text.index("\n", start) + 1
    end = text.index("\n}\n", start)
    return text[start:end]


def _guest_helper_text():
    """The helper exactly as the script uploads it (no dispatcher, no guest)."""
    text = _script_text()
    if HELPER_OPEN not in text:
        raise AssertionError("embedded guest helper not found")
    start = text.index(HELPER_OPEN) + len(HELPER_OPEN)
    end = text.index(HELPER_CLOSE, start)
    return text[start:end] + "\n"


def _helper_cmd_names():
    return re.findall(r"^cmd_([a-z_]+)\(\)", _guest_helper_text(), re.M)


def _png(width, height, rgb=(40, 80, 120)):
    """A real, decodable PNG with the requested IHDR dimensions."""
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))

    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


def _write_tool(path, body):
    path.write_text(body, encoding="utf-8", newline="\n")
    path.chmod(0o755)


SSH_STUB = r"""#!/bin/sh
printf 'ssh\n' >> "$STUB_CALL_LOG" 2>/dev/null || true
host_seen=0
cmd=""
for arg in "$@"; do
    if [ "$host_seen" = 1 ]; then
        if [ -z "$cmd" ]; then cmd=$arg; else cmd="$cmd $arg"; fi
    fi
    case "$arg" in *@*) host_seen=1 ;; esac
done
case "$cmd" in
    true) exit 0 ;;
    *"cat > "*) cat >/dev/null; exit 0 ;;
    *"chmod 700"*) exit 0 ;;
    "id -u") printf '1000\n'; exit 0 ;;
    *xauth*) printf '/tmp/.Xauthority\n'; exit 0 ;;
    *inspect*)
        printf 'WORKDIR=/home/canopy/canopy-native\n'
        printf 'BIN=/home/canopy/canopy-native/build/canopy-classic-spike\n'
        printf 'BIN_SHA256=%s\n' "$STUB_BIN_SHA"
        printf 'GIT_SHA=%s\n' "$STUB_GIT_SHA"
        exit 0 ;;
    *preflight*) printf 'PREFLIGHT_OK\n'; exit 0 ;;
    *unlock*) printf 'UNLOCKED vt=1 session=2\n'; exit 0 ;;
    *inhibit-start*) printf 'INHIBIT=none\n'; exit 0 ;;
    *inhibit-stop*) exit 0 ;;
    *clear-lock*) printf 'LOCK=absent\n'; exit 0 ;;
    *launch*) printf 'PID=4242\n'; exit 0 ;;
    *wait-window*) printf 'WIN=123 X=10 Y=20 WIDTH=800 HEIGHT=600\n'; exit 0 ;;
    *windows) printf '0x03 0 0 800 600 Canopy Classic\n'; exit 0 ;;
    *alive*) printf 'ALIVE=4242\n'; exit 0 ;;
    # The two menu states click a measured rectangle, so the stub window has a
    # top bar whose buttons lie inside X=10 Y=20 800x600 and its top quarter.
    *measure-menu*)
        printf 'MENU_BUTTON name=File x=46 y=30 w=31 h=21\n'
        printf 'MENU_BUTTON name=Edit x=95 y=30 w=36 h=21\n'
        exit 0 ;;
    *click-at*) printf 'CLICKED=61,40 source=measured\n'; exit 0 ;;
    # Verbs that only acknowledge an action must still print something: the
    # host rejects a successful verb with no output.
    *activate*) printf 'ACTIVATED=123\n'; exit 0 ;;
    *" key "*) printf 'KEY=sent\n'; exit 0 ;;
    *" move "*) printf 'MOVED=0,0\n'; exit 0 ;;
    *read-log*) printf 'stub run log\n'; exit 0 ;;
    *kill*) printf 'KILLED=4242\n'; exit 0 ;;
    *"rm -f "*) exit 0 ;;
esac
exit 0
"""

VBOX_STUB = r"""#!/bin/sh
printf 'vbox\n' >> "$STUB_CALL_LOG" 2>/dev/null || true
case "$1" in
    --version) printf '7.0.0\n'; exit 0 ;;
    showvminfo) exit 0 ;;
    controlvm)
        if [ "$3" = "screenshotpng" ]; then
            name=$(basename "$4")
            cp "$STUB_PNG_DIR/$name" "$4" || exit 1
            exit 0
        fi ;;
esac
exit 1
"""


def _stub_env(tmp, bin_dir, png_dir):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("CANOPY_")}
    env["HOME"] = str(tmp)
    env["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
    env["TMPDIR"] = str(tmp / "tmp")
    (tmp / "tmp").mkdir(exist_ok=True)
    env["STUB_PNG_DIR"] = str(png_dir)
    env["STUB_CALL_LOG"] = str(tmp / "stub-calls.log")
    env["STUB_BIN_SHA"] = "b" * 64
    env["STUB_GIT_SHA"] = "a" * 40
    return env


def _prepare(tmp):
    tmp = Path(tmp)
    bin_dir = tmp / "bin"
    png_dir = tmp / "pngs"
    bin_dir.mkdir()
    png_dir.mkdir()
    _write_tool(bin_dir / "ssh", SSH_STUB)
    _write_tool(bin_dir / "VBoxManage", VBOX_STUB)
    for index, (name, _trigger) in enumerate(_states()):
        (png_dir / f"{name}.png").write_bytes(_png(320 + index, 200 + index))
    key = tmp / "id_ed25519"
    key.write_text("stub key\n", encoding="utf-8", newline="\n")
    key.chmod(0o600)
    env = _stub_env(tmp, bin_dir, png_dir)
    return bin_dir, png_dir, key, env


def _capture_argv(out_dir, key, vbox):
    argv = [BASH, SCRIPT.as_posix()]
    for flag, _env, value in REQUIRED:
        if flag == "--out-dir":
            value = Path(out_dir).as_posix()
        elif flag == "--ssh-key":
            value = Path(key).as_posix()
        elif flag == "--vboxmanage":
            value = Path(vbox).as_posix()
        argv += [flag, value]
    argv += ["--settle", "0"]
    return argv


def _run_capture(tmp):
    tmp = Path(tmp)
    bin_dir, _png_dir, key, env = _prepare(tmp)
    out = tmp / "out"
    result = subprocess.run(
        _capture_argv(out, key, bin_dir / "VBoxManage"),
        capture_output=True, text=True, timeout=180, env=env)
    return result, out, env


def _run_verify(out_dir, env, extra=()):
    argv = [BASH, SCRIPT.as_posix(), "--verify", "--out-dir",
            Path(out_dir).as_posix()]
    argv.extend(extra)
    return subprocess.run(argv, capture_output=True, text=True,
                          timeout=60, env=env)


def _write_manifest(path, data):
    """Serialize in the script's one-state-per-line style."""
    parts = []
    for key, value in data.items():
        if key == "states":
            if value:
                body = ",\n".join(
                    "    " + json.dumps(entry, sort_keys=False)
                    for entry in value)
                parts.append(f'  "states": [\n{body}\n  ]')
            else:
                parts.append('  "states": []')
        else:
            rendered = json.dumps(value, indent=2, sort_keys=False)
            rendered = rendered.replace("\n", "\n  ")
            parts.append(f'  "{key}": {rendered}')
    path.write_text("{\n" + ",\n".join(parts) + "\n}\n",
                    encoding="utf-8", newline="\n")


class ScriptContractTests(ExitContractAssertions, unittest.TestCase):
    def test_bash_syntax_is_valid(self):
        if BASH is None:
            self.skipTest("bash is not available")
        result = subprocess.run(
            [BASH, "-n", SCRIPT.as_posix()],
            capture_output=True, text=True, timeout=30)
        self.assert_succeeded(result)

    def test_each_required_setting_has_flag_and_environment_variable(self):
        text = _script_text()
        for flag, env, _ in REQUIRED:
            with self.subTest(flag=flag):
                self.assertIn(f"{flag})", text)
                self.assertIn(f"{env}:-", text)
                self.assertIn(flag, text.split("usage()", 1)[1])

    def test_script_has_no_executable_pkill_f_with_a_path(self):
        for number, raw in enumerate(_script_text().splitlines(), 1):
            line = raw.split("#", 1)[0]
            if not re.search(r"\bpkill\b[^|;&]*\s-f\b", line):
                continue
            with self.subTest(line=number):
                self.assertNotIn("/", line, "pkill -f shares a line with a path")
                self.assertNotRegex(line, r"\$(\{)?(BIN|WORKDIR|BIN_ABS)")
                self.assertNotIn("`", line)

    def test_acceptance_set_is_named_and_every_state_has_a_trigger(self):
        states = _states()
        self.assertEqual(len(states), EXPECTED_STATES)
        names = [name for name, _ in states]
        self.assertEqual(len(set(names)), len(names))
        for name, trigger in states:
            with self.subTest(state=name):
                self.assertTrue(trigger.strip(), f"{name} has no trigger")
                self.assertGreater(len(trigger.split()), 3)

    def test_every_state_has_a_trigger_implementation(self):
        text = _script_text()
        for name, _ in _states():
            function = "setup_" + name.replace("-", "_")
            with self.subTest(state=name):
                self.assertIn(f"{function}()", text)

    def test_manifest_records_sha_trigger_and_window_list(self):
        text = _script_text()
        for key in ('"git_sha"', '"binary_sha256"', '"trigger"',
                    '"window_list"', '"states"', '"screenshot"'):
            with self.subTest(key=key):
                self.assertIn(key, text)

    def test_manifest_records_per_state_image_digest_fields(self):
        text = _script_text()
        for key in ('"screenshot_sha256"', '"screenshot_bytes"',
                    '"screenshot_width"', '"screenshot_height"'):
            with self.subTest(key=key):
                self.assertIn(key, text)
        # The existing "screenshot" key stays the relative path; no rename.
        self.assertRegex(
            text, r'"screenshot": "%s".*"screenshot_sha256": "%s"')

    def test_manifest_records_harness_identity(self):
        text = _script_text()
        self.assertIn('HARNESS_VERSION="', text)
        self.assertIn('"harness_version"', text)
        self.assertIn('"capture_script_sha256"', text)
        self.assertIn('SCRIPT_SHA256=$(sha256_file "$0")', text)

    def test_screenshot_metadata_is_read_after_fsync(self):
        body = _script_text().split('for row in "${STATES[@]}"', 1)[1]
        order = ['fsync_file "$shot"', 'file_bytes "$shot"',
                 'sha256_file "$shot"', 'png_dimensions "$shot"',
                 '"screenshot_sha256"']
        positions = [body.index(token) for token in order]
        self.assertEqual(positions, sorted(positions),
                         "image metadata must be computed after fsync")

    def test_verify_mode_is_documented_and_parsed(self):
        text = _script_text()
        self.assertIn("--verify) VERIFY=1", text)
        self.assertIn("--manifest) MANIFEST=", text)
        usage = text.split("usage()", 1)[0]
        self.assertIn("--verify", usage)
        self.assertIn("--manifest", usage)
        self.assertIn("no guest, no VM, no SSH", usage)

    def test_verify_runs_before_capture_settings_are_required(self):
        text = _script_text()
        self.assertLess(text.index('if [ "$VERIFY" = 1 ]'),
                        text.index('[ -n "$SSH_HOST" ] || die'))

    def test_verify_names_every_failure_reason(self):
        text = _script_text()
        for reason in ("manifest_missing", "screenshot_missing",
                       "screenshot_sha256_mismatch",
                       "screenshot_size_mismatch",
                       "screenshot_dimension_mismatch"):
            with self.subTest(reason=reason):
                self.assertIn(f"reason={reason}", text)

    def test_png_dimension_reader_checks_signature_and_ihdr(self):
        text = _script_text()
        self.assertIn("89504e470d0a1a0a", text)
        self.assertIn("49484452", text)
        self.assertIn("-N24", text)

    def test_opt_in_flag_is_wired_through(self):
        text = _script_text()
        self.assertIn("--enable-system-apps)", text)
        self.assertIn('--enable-system-apps', text)
        self.assertIn("ENABLE_SYSTEM_APPS=1", text)

    def test_cleanup_kills_app_and_releases_guest_and_build_lock(self):
        text = _script_text()
        self.assertRegex(text, r"trap finalize EXIT INT TERM")
        finalize = text.split("finalize() {", 1)[1].split("\ntrap finalize", 1)[0]
        self.assertIn("guest kill", finalize)
        self.assertIn("inhibit-stop", finalize)
        self.assertIn("guest unlock", finalize)
        self.assertIn("release_build_lock", finalize)
        self.assertIn("rm -f \"$BUILD_LOCK\"", text)

    def test_window_is_selected_by_geometry_and_pid_not_first_match(self):
        text = _script_text()
        self.assertIn("xdotool getwindowgeometry --shell", text)
        self.assertIn("xdotool getwindowpid", text)
        self.assertRegex(text, r'WIDTH:-0}" -gt 100')
        self.assertRegex(text, r'HEIGHT:-0}" -gt 100')

    def test_howto_documents_the_three_failure_modes_with_one_line_fixes(self):
        text = HOWTO.read_text(encoding="utf-8")
        for phrase in ("session re-locked", "wrong virtual terminal",
                       "single-instance lock"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text.lower())
        self.assertEqual(text.count("**One line"), 3)
        self.assertIn("sudo loginctl unlock-sessions", text)
        self.assertIn("sudo chvt 1", text)
        self.assertIn("canopy-classic-spike.lock", text)

    def test_howto_stays_under_eighty_lines(self):
        self.assertLess(len(HOWTO.read_text(encoding="utf-8").splitlines()), 80)


class FailClosedTests(ExitContractAssertions, unittest.TestCase):
    def _run_with_missing(self, omitted_flag):
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = Path(tmp) / "bin"
            sandbox.mkdir()
            marker = Path(tmp) / "external-tool-called"
            for tool in ("ssh", "VBoxManage"):
                stub = sandbox / tool
                stub.write_text(
                    "#!/bin/sh\nprintf '%s\\n' \"$0\" >> '" + marker.as_posix()
                    + "'\nexit 99\n", encoding="utf-8", newline="\n")
                stub.chmod(0o755)
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith("CANOPY_")}
            env["HOME"] = tmp
            env["PATH"] = str(sandbox)
            argv = [BASH, SCRIPT.as_posix()]
            for flag, _env, value in REQUIRED:
                if flag != omitted_flag:
                    argv += [flag, value]
            result = subprocess.run(
                argv, capture_output=True, text=True, timeout=30, env=env)
            self.assert_refused(result)
            self.assertIn("missing", result.stderr.lower())
            self.assertIn(omitted_flag, result.stderr)
            self.assertFalse(marker.exists(),
                             "external tool ran before validation finished")

    def test_help_exits_zero_without_any_settings(self):
        if BASH is None:
            self.skipTest("bash is not available")
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("CANOPY_")}
        result = subprocess.run(
            [BASH, SCRIPT.as_posix(), "--help"],
            capture_output=True, text=True, timeout=30, env=env)
        self.assert_succeeded(result)
        self.assertIn("--ssh-host", result.stdout)
        self.assertIn("--verify", result.stdout)


class StubCaptureTests(ExitContractAssertions, unittest.TestCase):
    """One full capture against stub binaries, then manifest mutations."""

    @classmethod
    def setUpClass(cls):
        if BASH is None:
            raise unittest.SkipTest("bash is not available")
        cls.tmp = tempfile.mkdtemp(prefix="canopy-acceptance-contract-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        result, out, env = _run_capture(cls.tmp)
        if result.returncode != 0:
            raise AssertionError(
                f"stub capture failed: it "
                f"{describe_exit(result.returncode)}\n"
                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}")
        cls.out = out
        cls.env = env
        cls.manifest = json.loads(
            (out / "manifest.json").read_text(encoding="utf-8"))

    def _copy_out(self):
        holder = tempfile.mkdtemp(prefix="canopy-acceptance-mut-")
        self.addCleanup(shutil.rmtree, holder, True)
        out = Path(holder) / "out"
        shutil.copytree(self.out, out)
        return out

    def _mutated(self, mutate):
        out = self._copy_out()
        data = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        mutate(data, out)
        _write_manifest(out / "manifest.json", data)
        return out

    def test_stub_capture_is_complete_and_has_eight_states(self):
        self.assertTrue(self.manifest["complete"])
        self.assertEqual(self.manifest["state_count"], EXPECTED_STATES)
        self.assertEqual([entry["name"] for entry in self.manifest["states"]],
                         [name for name, _ in _states()])
        for entry in self.manifest["states"]:
            with self.subTest(state=entry["name"]):
                self.assertEqual(entry["screenshot"], entry["name"] + ".png")

    def test_stub_capture_records_valid_image_metadata(self):
        for entry in self.manifest["states"]:
            path = self.out / entry["screenshot"]
            raw = path.read_bytes()
            with self.subTest(state=entry["name"]):
                self.assertRegex(entry["screenshot_sha256"], r"^[0-9a-f]{64}$")
                self.assertEqual(entry["screenshot_sha256"],
                                 hashlib.sha256(raw).hexdigest())
                self.assertEqual(entry["screenshot_bytes"], len(raw))
                self.assertGreater(entry["screenshot_bytes"], 0)
                self.assertGreater(entry["screenshot_width"], 0)
                self.assertGreater(entry["screenshot_height"], 0)
                self.assertEqual((entry["screenshot_width"],
                                  entry["screenshot_height"]),
                                 tuple(struct.unpack(">II", raw[16:24])))

    def test_stub_capture_names_the_script_and_harness_version(self):
        self.assertEqual(self.manifest["harness_version"], HARNESS_VERSION)
        self.assertEqual(self.manifest["capture_script_sha256"],
                         hashlib.sha256(SCRIPT.read_bytes()).hexdigest())

    def test_stub_capture_records_measured_menu_click(self):
        entry = self.manifest["states"][1]
        self.assertEqual(entry["name"], "02-menu-first")
        self.assertEqual(entry["click_button"], "File")
        self.assertEqual(entry["click_source"], "atspi")
        # Centre of the stub rect x=46 y=30 w=31 h=21.
        self.assertEqual((entry["click_x"], entry["click_y"]), (61, 40))

    def test_verify_passes_on_the_script_own_capture(self):
        log = Path(self.env["STUB_CALL_LOG"])
        if log.exists():
            log.unlink()
        result = _run_verify(self.out, self.env)
        self.assert_succeeded(result)
        self.assertIn("verify: OK", result.stdout)
        self.assertIn("states=8", result.stdout)
        self.assertFalse(log.exists(),
                         "--verify reached ssh or VBoxManage")

    def test_verify_accepts_an_explicit_manifest_path(self):
        result = _run_verify(self.out, self.env)
        explicit = _run_verify(self.out, self.env,
                               ["--manifest",
                                (self.out / "manifest.json").as_posix()])
        self.assert_succeeded(result)
        self.assert_succeeded(explicit)

    def test_verify_rejects_a_wrong_hash(self):
        def mutate(data, _out):
            data["states"][2]["screenshot_sha256"] = "0" * 64
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=screenshot_sha256_mismatch", result.stderr)
        self.assertIn("state=03-menu-second", result.stderr)

    def test_verify_rejects_a_wrong_size(self):
        def mutate(data, _out):
            data["states"][0]["screenshot_bytes"] += 1
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=screenshot_size_mismatch", result.stderr)
        self.assertIn("state=01-default-desktop", result.stderr)

    def test_verify_rejects_a_missing_screenshot(self):
        def mutate(_data, out):
            (out / "04-launcher.png").unlink()
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=screenshot_missing", result.stderr)
        self.assertIn("state=04-launcher", result.stderr)

    def test_verify_rejects_a_zero_byte_screenshot(self):
        def mutate(_data, out):
            (out / "05-settings.png").write_bytes(b"")
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=screenshot_size_mismatch", result.stderr)
        self.assertIn("state=05-settings", result.stderr)

    def test_verify_rejects_a_dimension_mismatch(self):
        def mutate(data, out):
            entry = data["states"][5]
            replacement = _png(entry["screenshot_width"] + 7,
                               entry["screenshot_height"] + 3,
                               (200, 10, 30))
            (out / entry["screenshot"]).write_bytes(replacement)
            entry["screenshot_sha256"] = hashlib.sha256(
                replacement).hexdigest()
            entry["screenshot_bytes"] = len(replacement)
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=screenshot_dimension_mismatch", result.stderr)
        self.assertIn("state=06-quick-controls", result.stderr)

    def test_verify_rejects_a_missing_metadata_field(self):
        def mutate(data, _out):
            del data["states"][1]["screenshot_sha256"]
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=manifest_state_incomplete", result.stderr)
        self.assertIn("state=02-menu-first", result.stderr)

    def test_verify_rejects_an_unsafe_screenshot_path(self):
        def mutate(data, _out):
            data["states"][0]["screenshot"] = "../evil.png"
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=screenshot_path_unsafe", result.stderr)

    def test_verify_rejects_a_state_count_mismatch(self):
        def mutate(data, _out):
            data["state_count"] = EXPECTED_STATES + 1
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=state_count_mismatch", result.stderr)

    def test_verify_reports_missing_manifest_without_vm(self):
        empty = Path(tempfile.mkdtemp(prefix="canopy-acceptance-empty-"))
        self.addCleanup(shutil.rmtree, empty, True)
        log = Path(self.env["STUB_CALL_LOG"])
        if log.exists():
            log.unlink()
        result = _run_verify(empty, self.env)
        self.assert_refused(result)
        self.assertIn("reason=manifest_missing", result.stderr)
        self.assertNotIn("--ssh-host", result.stderr)
        self.assertFalse(log.exists(),
                         "--verify reached ssh or VBoxManage")


class ExitStatusMappingTests(unittest.TestCase):
    """The exit-status algebra, checked on both platforms without spawning."""

    def test_a_script_level_exit_keeps_its_number_on_both_platforms(self):
        for platform in (PLATFORM_POSIX, PLATFORM_WINDOWS):
            with self.subTest(platform=platform):
                for code in (0, 1, 2, 15, 143, EXIT_CODE_MAX):
                    self.assertEqual(
                        acceptable_exit_codes(code, platform), {code})

    def test_a_signal_death_is_encoded_per_platform(self):
        self.assertEqual(acceptable_exit_codes("SIGTERM", PLATFORM_POSIX),
                         {-15})
        self.assertEqual(acceptable_exit_codes("SIGTERM", PLATFORM_WINDOWS),
                         {3840})
        self.assertEqual(acceptable_exit_codes("SIGINT", PLATFORM_WINDOWS),
                         {512})
        self.assertEqual(
            signal_exit_code(signal.SIGTERM, PLATFORM_WINDOWS), 15 << 8)
        self.assertEqual(
            signal_exit_code(signal.SIGTERM, PLATFORM_POSIX), -15)

    def test_3840_is_sigterm_shifted_not_another_spelling_of_two(self):
        self.assertEqual(15 << SIGNAL_BITS, 3840)
        self.assertEqual(3840 >> SIGNAL_BITS, 15)
        self.assertEqual(3840 & LOW_BYTE, 0)
        for platform in (PLATFORM_POSIX, PLATFORM_WINDOWS):
            with self.subTest(platform=platform):
                self.assertNotIn(3840, acceptable_exit_codes(2, platform))
                self.assertNotIn(512, acceptable_exit_codes(2, platform))
                self.assertNotIn(signal_exit_code(15, platform),
                                 acceptable_exit_codes(2, platform))

    def test_decode_names_what_each_status_means(self):
        self.assertEqual(decode_exit(2, PLATFORM_WINDOWS), ("exit", 2))
        self.assertEqual(decode_exit(3840, PLATFORM_WINDOWS), ("signal", 15))
        self.assertEqual(decode_exit(2, PLATFORM_POSIX), ("exit", 2))
        self.assertEqual(decode_exit(-15, PLATFORM_POSIX), ("signal", 15))
        self.assertIn("SIGTERM", describe_exit(3840, PLATFORM_WINDOWS))
        self.assertIn("3840", describe_exit(3840, PLATFORM_WINDOWS))

    def test_the_host_maps_to_one_named_platform(self):
        self.assertIn(THIS_PLATFORM, (PLATFORM_POSIX, PLATFORM_WINDOWS))
        self.assertEqual(platform_name(), THIS_PLATFORM)
        self.assertEqual(platform_name(PLATFORM_POSIX), PLATFORM_POSIX)

    def test_an_impossible_exit_status_is_a_programming_error(self):
        for bad in (-1, EXIT_CODE_MAX + 1, 3840):
            with self.subTest(exit=bad):
                with self.assertRaises(ValueError):
                    acceptable_exit_codes(bad, PLATFORM_WINDOWS)
        with self.assertRaises(ValueError):
            acceptable_exit_codes("SIGNOTREAL", PLATFORM_POSIX)
        with self.assertRaises(ValueError):
            acceptable_exit_codes(2, "linux")


class ExitStatusObservationTests(ExitContractAssertions, unittest.TestCase):
    """Real processes: a success, a refusal, a signal death and a hard kill."""

    @classmethod
    def setUpClass(cls):
        if BASH is None:
            raise unittest.SkipTest("bash is not available")
        cls._tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _env(self):
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("CANOPY_")}
        env["HOME"] = self._tmp.name
        return env

    def _probe(self, body):
        path = Path(self._tmp.name) / "probe.sh"
        path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8",
                        newline="\n")
        return path

    def _run(self, *argv):
        return subprocess.run(
            [BASH, *argv], capture_output=True, text=True, timeout=120,
            env=self._env())

    def test_a_genuine_success_is_exit_zero(self):
        result = self._run(SCRIPT.as_posix(), "--help")
        self.assert_succeeded(result)
        self.assertEqual(decode_exit(result.returncode), ("exit", 0))

    def test_a_genuine_configuration_failure_refuses_with_two(self):
        result = self._run(SCRIPT.as_posix())
        self.assert_refused(result)
        self.assertEqual(decode_exit(result.returncode), ("exit", 2))
        self.assertIn("error:", result.stderr)
        self.assertIn("--ssh-host", result.stderr)

    def test_a_signal_terminated_script_is_a_signal_not_a_refusal(self):
        path = self._probe("kill -TERM $$\nsleep 5")
        result = self._run(path.as_posix())
        expected = acceptable_exit_codes("SIGTERM")
        self.assertIn(result.returncode, expected,
                      f"expected a SIGTERM death {sorted(expected)}, "
                      f"observed rc={result.returncode}")
        self.assertEqual(decode_exit(result.returncode),
                         ("signal", signal.SIGTERM))
        # The refusal assertion must never absorb a signal death.
        self.assertNotIn(result.returncode, acceptable_exit_codes(2))

    def test_a_hard_killed_script_is_a_signal_not_an_exit(self):
        if THIS_PLATFORM == PLATFORM_WINDOWS:
            self.skipTest(HARD_KILL_SKIP_REASON)
        path = self._probe("printf 'READY\\n'\nexec sleep 30")
        proc = subprocess.Popen([BASH, path.as_posix()],
                                stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=self._env())
        try:
            self.assertEqual(proc.stdout.readline().strip(), b"READY")
            proc.kill()
            code = proc.wait(timeout=60)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=60)
            proc.stdout.close()
            proc.stderr.close()
        self.assertEqual(code, -signal.SIGKILL)
        self.assertEqual(decode_exit(code), ("signal", signal.SIGKILL))


class GuestDispatchTests(ExitContractAssertions, unittest.TestCase):
    """Runs the embedded guest helper exactly as the script uploads it."""

    @classmethod
    def setUpClass(cls):
        if BASH is None:
            raise unittest.SkipTest("bash is not available")
        cls._tmp = tempfile.TemporaryDirectory()
        cls.helper = Path(cls._tmp.name) / "helper.sh"
        cls.helper.write_text(_guest_helper_text(), encoding="utf-8",
                              newline="\n")
        cls.env = {key: value for key, value in os.environ.items()
                   if not key.startswith("CANOPY_")}
        cls.env["DISPLAY"] = ":0"
        cls.env["XDG_RUNTIME_DIR"] = cls._tmp.name

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _run(self, *args, extra_env=None):
        env = dict(self.env)
        env.update(extra_env or {})
        return subprocess.run(
            [BASH, self.helper.as_posix(), *args],
            capture_output=True, text=True, timeout=30, env=env)

    def test_helper_defines_and_calls_a_dispatcher(self):
        text = _guest_helper_text()
        self.assertIn("dispatch() {", text)
        self.assertIn('dispatch "$@"', text)
        self.assertNotRegex(text.rstrip().splitlines()[-1], r"^cmd_",
                            "helper must end by dispatching, not by defining only")

    def test_dispatch_table_covers_every_cmd_function(self):
        result = self._run("--verbs")
        self.assert_succeeded(result)
        listed = set(result.stdout.split())
        expected = {name.replace("_", "-") for name in _helper_cmd_names()}
        self.assertTrue(expected, "no cmd_* functions found in the helper")
        self.assertEqual(sorted(expected - listed), [],
                         "cmd_* functions missing from the dispatch table")

    def test_unknown_verb_exits_non_zero(self):
        result = self._run("no-such-verb")
        self.assert_failed(result)
        self.assertNotEqual(result.returncode, 99)

    def test_unknown_verb_error_names_the_verb(self):
        result = self._run("no-such-verb")
        self.assertIn("unknown verb: no-such-verb", result.stderr)

    def test_unknown_verb_lists_the_known_verbs(self):
        result = self._run("no-such-verb")
        self.assertIn("known verbs:", result.stderr)
        self.assertIn("inspect", result.stderr)

    def test_verb_that_exits_zero_without_output_is_a_failure(self):
        result = self._run("selftest-empty",
                           extra_env={"CANOPY_HELPER_SELFTEST": "1"})
        self.assert_failed(result)
        self.assertIn("returned success with empty output", result.stderr)

    def test_known_verb_still_succeeds_and_prints(self):
        result = self._run("selftest-ok",
                           extra_env={"CANOPY_HELPER_SELFTEST": "1"})
        self.assert_succeeded(result)
        self.assertEqual(result.stdout.strip(), "SELFTEST_OK")

    def test_selftest_verbs_are_gated_out_of_production(self):
        result = self._run("selftest-ok")
        self.assert_failed(result)
        self.assertIn("unknown verb: selftest-ok", result.stderr)

    def test_dispatch_forwards_arguments_to_the_named_command(self):
        missing = Path(self._tmp.name) / "definitely-not-a-checkout"
        result = self._run("inspect", missing.as_posix(), "build/app")
        self.assert_failed(result)
        self.assertIn("working directory not found", result.stderr)

    def test_empty_verb_prints_usage_and_fails(self):
        result = self._run()
        self.assert_failed(result)
        self.assertIn("usage:", result.stderr)

    def test_measurement_reads_the_window_accessibility_tree(self):
        text = _guest_helper_text()
        self.assertIn("MENU_BUTTON name=", text)
        self.assertIn("Atspi", text)
        self.assertIn("no_atspi_client", text)
        self.assertIn("atspi_unavailable", text)
        self.assertIn("cmd_measure_menu", text)


class MeasurementAndSelfCheckTests(ExitContractAssertions, unittest.TestCase):
    """No VM: the stub window is a synthetic MENU_BUTTON table."""

    @classmethod
    def setUpClass(cls):
        if BASH is None:
            raise unittest.SkipTest("bash is not available")
        cls._tmp = tempfile.TemporaryDirectory()
        cls.env = {key: value for key, value in os.environ.items()
                   if not key.startswith("CANOPY_")}
        cls.env["HOME"] = cls._tmp.name
        cls.result = subprocess.run(
            [BASH, SCRIPT.as_posix(), "--self-check"],
            capture_output=True, text=True, timeout=120, env=cls.env)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_self_check_exits_zero(self):
        self.assert_succeeded(self.result)

    def test_self_check_is_documented_in_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith("CANOPY_")}
            env["HOME"] = tmp
            result = subprocess.run(
                [BASH, SCRIPT.as_posix(), "--help"],
                capture_output=True, text=True, timeout=30, env=env)
        self.assert_succeeded(result)
        self.assertIn("--self-check", result.stdout)
        self.assertIn("stub window", result.stdout)

    def test_self_check_reports_all_nine_checks(self):
        self.assertEqual(self.result.stdout.count("self-check: PASS"), 9,
                         self.result.stdout)

    def test_self_check_proves_unknown_verb_fails(self):
        self.assertIn("PASS unknown_verb_fails", self.result.stdout)

    def test_self_check_proves_empty_output_fails(self):
        self.assertIn("PASS empty_output_fails", self.result.stdout)

    def test_self_check_proves_the_dispatch_table_is_complete(self):
        self.assertIn("PASS dispatch_covers_every_verb", self.result.stdout)

    def test_self_check_derives_button_centres_from_the_stub_window(self):
        self.assertIn("PASS derive_centre_file=287,116", self.result.stdout)
        self.assertIn("PASS derive_centre_edit=339,116", self.result.stdout)

    def test_self_check_fails_a_missing_button_by_name(self):
        self.assertIn("PASS missing_button_fails reason=button_unmeasured",
                      self.result.stdout)

    def test_self_check_fails_the_state_with_exit_two_when_unmeasured(self):
        self.assertIn("PASS state_fails_by_name rc=2 reason=button_unmeasured",
                      self.result.stdout)

    def test_self_check_rejects_a_rectangle_outside_the_menu_bar(self):
        self.assertIn("PASS offbar_button_fails reason=button_outside_menu_bar",
                      self.result.stdout)

    def test_self_check_needs_no_external_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = Path(tmp) / "bin"
            sandbox.mkdir()
            marker = Path(tmp) / "external-tool-called"
            for tool in ("ssh", "VBoxManage"):
                _write_tool(sandbox / tool,
                            "#!/bin/sh\nprintf '%s\\n' \"$0\" >> '"
                            + marker.as_posix() + "'\nexit 99\n")
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith("CANOPY_")}
            env["HOME"] = tmp
            env["PATH"] = str(sandbox) + os.pathsep + os.environ.get("PATH", "")
            result = subprocess.run(
                [BASH, SCRIPT.as_posix(), "--self-check"],
                capture_output=True, text=True, timeout=120, env=env)
            self.assert_succeeded(result)
            self.assertFalse(marker.exists(),
                             "self-check called ssh or VBoxManage")


class MenuGeometryTests(unittest.TestCase):
    """The menu states must measure, never carry a pixel offset."""

    def test_menu_states_measure_before_clicking(self):
        first = _function_body("setup_02_menu_first")
        second = _function_body("setup_03_menu_second")
        self.assertIn("measure_menu_required 02-menu-first File", first)
        self.assertIn("measure_menu_required 03-menu-second Edit", second)
        for body in (first, second):
            self.assertIn('guest click-at "$CLICK_X" "$CLICK_Y"', body)

    def test_no_hardcoded_menu_offsets_remain(self):
        text = _script_text()
        self.assertNotIn("46 12", text)
        self.assertNotIn("120 12", text)
        self.assertNotRegex(text, r'guest click "\$WINDOW" \d')

    def test_trigger_text_does_not_claim_a_pixel_offset(self):
        for name, trigger in _states():
            if name.startswith(("02-", "03-")):
                with self.subTest(state=name):
                    self.assertNotRegex(trigger, r"\+?\d+\s*,\s*\+?\d+")
                    self.assertIn("measured", trigger)

    def test_a_missing_button_fails_the_state_by_name(self):
        text = _script_text()
        self.assertIn("reason=button_unmeasured", text)
        self.assertIn('die "state $state failed: $DERIVE_REASON"', text)

    def test_measurement_is_required_before_any_click_at(self):
        measure = _function_body("measure_menu_required")
        self.assertIn("derive_button_target", measure)
        self.assertIn("reason=measure_unavailable", measure)
        first = _function_body("setup_02_menu_first")
        self.assertLess(first.index("measure_menu_required"),
                        first.index("guest click-at"))

    def test_geometry_derivation_validates_the_measured_rectangle(self):
        derive = _function_body("derive_button_target")
        for reason in ("button_ambiguous", "button_geometry_implausible",
                       "button_outside_window", "button_outside_menu_bar"):
            with self.subTest(reason=reason):
                self.assertIn(reason, derive)

    def test_manifest_records_the_measured_click_evidence(self):
        text = _script_text()
        for key in ('"click_button"', '"click_x"', '"click_y"',
                    '"click_source"'):
            with self.subTest(key=key):
                self.assertIn(key, text)

    def test_host_guest_wrapper_rejects_empty_output(self):
        self.assertIn("exited 0 with empty output", _script_text())


def _missing_test(flag):
    def test(self):
        if BASH is None:
            self.skipTest("bash is not available")
        self._run_with_missing(flag)
    return test


for _flag in [row[0] for row in REQUIRED]:
    setattr(FailClosedTests,
            "test_missing_" + _flag.lstrip("-").replace("-", "_"),
            _missing_test(_flag))


if __name__ == "__main__":
    unittest.main()
