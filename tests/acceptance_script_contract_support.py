"""Shared fixtures and the exit-status contract for the acceptance tests.

The contract tests for tools/qa/capture_classic_acceptance.sh are split by test
class over three modules that share this one. It holds what more than one of
them needs: the paths, the required settings, the script-text readers, the stub
`ssh`/`VBoxManage` binaries and PNG writer that drive a full capture, the
manifest serialiser, and the exit-status algebra that lets an assertion name
the event instead of the number the host printed.
"""
import json
import os
import re
import shutil
import signal
import struct
import zlib
from pathlib import Path

from tests.load_safety import run_guarded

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
    # Name the stub outright: on Git-for-Windows a PATH-prepended shim is
    # reordered after /usr/bin and the real ssh would fail host-key checks.
    env["CANOPY_SSH_BIN"] = (bin_dir / "ssh").as_posix()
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


def _capture_argv(out_dir, key, vbox, settle="0"):
    argv = [BASH, SCRIPT.as_posix()]
    for flag, _env, value in REQUIRED:
        if flag == "--out-dir":
            value = Path(out_dir).as_posix()
        elif flag == "--ssh-key":
            value = Path(key).as_posix()
        elif flag == "--vboxmanage":
            value = Path(vbox).as_posix()
        argv += [flag, value]
    argv += ["--settle", settle]
    return argv


class CaptureFixture:
    """One stub capture environment, owned by exactly one test class.

    The stub `ssh` and `VBoxManage` binaries, the eight PNGs, the key, the
    output directory and the call log all live under the root this fixture was
    given. Nothing is module-global and nothing is shared, so a class that
    closes its fixture can never delete a path another class is still reading,
    and the capture is run once, by the class that asked for it.
    """

    def __init__(self, root):
        self.root = Path(root)
        self.bin_dir, self.png_dir, self.key, self.env = _prepare(self.root)
        self.out = self.root / "out"
        self._closed = False

    @property
    def vboxmanage(self):
        return self.bin_dir / "VBoxManage"

    @property
    def call_log(self):
        return Path(self.env["STUB_CALL_LOG"])

    def reset_call_log(self):
        """Clear this fixture's log only; the path belongs to it alone."""
        if self.call_log.exists():
            self.call_log.unlink()

    def run(self):
        """Run the real capture script against this fixture's stubs.

        The child's exit is the signal: a loaded host makes the script's
        several hundred process spawns slower, not different.
        """
        return run_guarded(_capture_argv(self.out, self.key, self.vboxmanage),
                           env=self.env)

    def close(self):
        if self._closed:
            return
        self._closed = True
        shutil.rmtree(self.root, ignore_errors=True)


def _run_verify(out_dir, env, extra=()):
    argv = [BASH, SCRIPT.as_posix(), "--verify", "--out-dir",
            Path(out_dir).as_posix()]
    argv.extend(extra)
    return run_guarded(argv, env=env)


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
