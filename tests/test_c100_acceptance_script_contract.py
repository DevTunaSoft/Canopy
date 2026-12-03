"""Contract tests for tools/qa/capture_classic_acceptance.sh.

These tests never touch a VM. They parse the script, run `bash -n`, invoke its
argument validation in a sanitised environment, and drive one full capture
against stub `ssh` and `VBoxManage` binaries that write real PNGs. The manifest
from that stub capture is then checked with the script's own `--verify` mode.
"""
import hashlib
import json
import os
import re
import shutil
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


def _script_text():
    return SCRIPT.read_text(encoding="utf-8")


def _states():
    block = re.search(r"^STATES=\(\n(.*?)^\)$", _script_text(), re.S | re.M)
    if block is None:
        raise AssertionError("STATES array not found")
    return re.findall(
        r'^"([0-9]{2}-[a-z0-9-]+)\|([^"|]+)"$', block.group(1), re.M)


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


class ScriptContractTests(unittest.TestCase):
    def test_bash_syntax_is_valid(self):
        if BASH is None:
            self.skipTest("bash is not available")
        result = subprocess.run(
            [BASH, "-n", SCRIPT.as_posix()],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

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


class FailClosedTests(unittest.TestCase):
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
            self.assertEqual(result.returncode, 2, result.stderr)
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
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--ssh-host", result.stdout)
        self.assertIn("--verify", result.stdout)


class StubCaptureTests(unittest.TestCase):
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
                f"stub capture failed rc={result.returncode}\n"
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

    def test_verify_passes_on_the_script_own_capture(self):
        log = Path(self.env["STUB_CALL_LOG"])
        if log.exists():
            log.unlink()
        result = _run_verify(self.out, self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("verify: OK", result.stdout)
        self.assertIn("states=8", result.stdout)
        self.assertFalse(log.exists(),
                         "--verify reached ssh or VBoxManage")

    def test_verify_accepts_an_explicit_manifest_path(self):
        result = _run_verify(self.out, self.env)
        explicit = _run_verify(self.out, self.env,
                               ["--manifest",
                                (self.out / "manifest.json").as_posix()])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(explicit.returncode, 0, explicit.stderr)

    def test_verify_rejects_a_wrong_hash(self):
        def mutate(data, _out):
            data["states"][2]["screenshot_sha256"] = "0" * 64
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("reason=screenshot_sha256_mismatch", result.stderr)
        self.assertIn("state=03-menu-second", result.stderr)

    def test_verify_rejects_a_wrong_size(self):
        def mutate(data, _out):
            data["states"][0]["screenshot_bytes"] += 1
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("reason=screenshot_size_mismatch", result.stderr)
        self.assertIn("state=01-default-desktop", result.stderr)

    def test_verify_rejects_a_missing_screenshot(self):
        def mutate(_data, out):
            (out / "04-launcher.png").unlink()
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("reason=screenshot_missing", result.stderr)
        self.assertIn("state=04-launcher", result.stderr)

    def test_verify_rejects_a_zero_byte_screenshot(self):
        def mutate(_data, out):
            (out / "05-settings.png").write_bytes(b"")
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assertEqual(result.returncode, 2, result.stderr)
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
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("reason=screenshot_dimension_mismatch", result.stderr)
        self.assertIn("state=06-quick-controls", result.stderr)

    def test_verify_rejects_a_missing_metadata_field(self):
        def mutate(data, _out):
            del data["states"][1]["screenshot_sha256"]
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("reason=manifest_state_incomplete", result.stderr)
        self.assertIn("state=02-menu-first", result.stderr)

    def test_verify_rejects_an_unsafe_screenshot_path(self):
        def mutate(data, _out):
            data["states"][0]["screenshot"] = "../evil.png"
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("reason=screenshot_path_unsafe", result.stderr)

    def test_verify_rejects_a_state_count_mismatch(self):
        def mutate(data, _out):
            data["state_count"] = EXPECTED_STATES + 1
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("reason=state_count_mismatch", result.stderr)

    def test_verify_reports_missing_manifest_without_vm(self):
        empty = Path(tempfile.mkdtemp(prefix="canopy-acceptance-empty-"))
        self.addCleanup(shutil.rmtree, empty, True)
        log = Path(self.env["STUB_CALL_LOG"])
        if log.exists():
            log.unlink()
        result = _run_verify(empty, self.env)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("reason=manifest_missing", result.stderr)
        self.assertNotIn("--ssh-host", result.stderr)
        self.assertFalse(log.exists(),
                         "--verify reached ssh or VBoxManage")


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
