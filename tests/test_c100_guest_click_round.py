"""Contract and behaviour tests for tools/qa/guest_click_round.sh.

The script exists because a working Browser tile twice reported
``refused:unavailable`` inside an SSH shell with an empty ``XDG_DATA_DIRS``,
and the screenshot was read as a product defect. These tests hold the fix
down without a guest, an X server, xdotool or SSH:

* the default ``XDG_DATA_DIRS`` is parsed from the script and must remain the
  four-entry Plasma session value; an empty assignment fails the suite;
* the same for ``DISPLAY=:0``;
* the environment assertion must use both ``xdg-settings get
  default-web-browser`` and ``gio mime x-scheme-handler/http``, must run
  before the evidence directory and before any click, and a poisoned value
  must exit ``HARNESS_ENV_INVALID`` without leaving a run directory;
* stub probes prove a missing handler and an unresolvable handler abort;
* a stub guest (xdotool/import/pkill on PATH) drives one full round and
  proves six clicks at the measured pixels, six screenshots, one activation
  line per tile, and ``pkill -x`` cleanup;
* missing window, empty log, an unanswered tile and a misattributed line are
  HARNESS_*; only a duplicate line or an invalid outcome is a product
  failure.

Nothing here opens SSH or touches the Plasma VM.
"""

import functools
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "qa" / "guest_click_round.sh"
BASH = shutil.which("bash")

SESSION_XDG_DATA_DIRS = (
    "/usr/share/plasma",
    "/usr/local/share",
    "/usr/share",
    "/var/lib/snapd/desktop",
)
TILES = (
    ("Files", 787),
    ("Browser", 855),
    ("Settings", 923),
    ("Photos", 991),
    ("Terminal", 1059),
    ("Trash", 1127),
)
DOCK_Y = 817


def _source():
    return SCRIPT.read_text(encoding="utf-8")


def _code():
    """Source without whole-line comments, so prose cannot satisfy a rule."""
    return "\n".join(line for line in _source().splitlines()
                     if not line.lstrip().startswith("#"))


def _assignment(name):
    match = re.search(rf'^{re.escape(name)}="([^"]*)"$', _source(), re.M)
    if not match:
        raise AssertionError(f"assignment not found: {name}")
    return match.group(1)


def _tiles():
    rows = []
    for line in _source().splitlines():
        match = re.match(r'\s*"([A-Za-z]+)\|(\d+)",?\s*$', line)
        if match:
            rows.append((match.group(1), int(match.group(2))))
    return rows


def _msys(path):
    """C:/Users/... -> /c/Users/... so a ':' in the drive never splits XDG paths."""
    text = Path(path).as_posix()
    if re.match(r"^[A-Za-z]:/", text):
        text = "/" + text[0].lower() + text[2:]
    return text


def sh(text):
    return "'" + text.replace("'", "'\\''") + "'"


def _bash(snippet, extra_env=None):
    """Source the script and run pure decision functions; no guest, no X."""
    body = f"source {sh(str(SCRIPT))}\nset +e\n{snippet}"
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    return run_bounded([BASH, "-c", body], 120, label="bash -c <snippet>",
                       env=env)


STUB_XDG_SETTINGS = """#!/usr/bin/env bash
case "${STUB_XDG_MODE:-ok}" in
    empty) exit 0 ;;
    ghost) printf 'ghost.desktop\\n'; exit 0 ;;
    *) printf 'firefox.desktop\\n' ;;
esac
"""

STUB_GIO = """#!/usr/bin/env bash
case "${STUB_XDG_MODE:-ok}" in
    no_http) printf 'No default applications for "x-scheme-handler/http"\\n'; exit 0 ;;
    ghost) printf 'Default application for "x-scheme-handler/http": ghost.desktop\\n'; exit 0 ;;
    *) printf 'Default application for "x-scheme-handler/http": firefox.desktop\\n' ;;
esac
"""

STUB_XDOTOOL = r"""#!/usr/bin/env bash
set -u
mode=${STUB_MODE:-ok}
case "${1:-}" in
    getdisplaygeometry) printf '1200 750\n' ;;
    search)
        if [ "$mode" != "no_window" ]; then printf '4242\n'; fi ;;
    getwindowgeometry)
        printf 'WINDOW=4242\nX=360\nY=152\nWIDTH=1200\nHEIGHT=750\n' ;;
    mousemove)
        shift 2
        printf '%s %s\n' "$1" "$2" >"$STUB_STATE/xpos" ;;
    click)
        read -r x y <"$STUB_STATE/xpos"
        printf '%s\t%s\n' "$x" "$y" >>"$STUB_STATE/clicks.tsv"
        case "$x" in
            787) tile=Files ;;
            855) tile=Browser ;;
            923) tile=Settings ;;
            991) tile=Photos ;;
            1059) tile=Terminal ;;
            1127) tile=Trash ;;
            *) tile=Unknown ;;
        esac
        emit=1
        if [ "$mode" = "empty_log" ]; then emit=0; fi
        if [ "$tile" = "Browser" ]; then
            if [ "$mode" = "silent_browser" ] || [ "$mode" = "mixed" ]; then emit=0; fi
        fi
        if [ "$emit" -eq 1 ]; then
            case "$mode:$tile" in
                duplicate_files:Files|mixed:Files)
                    printf 'CANOPY_DOCK_ACTIVATED "Files" launched\n' >>"$STUB_STATE/log"
                    printf 'CANOPY_DOCK_ACTIVATED "Files" launched\n' >>"$STUB_STATE/log" ;;
                invalid_outcome:Files|mixed:Settings)
                    printf 'CANOPY_DOCK_ACTIVATED "%s" kaboom\n' "$tile" >>"$STUB_STATE/log" ;;
                misattributed:Browser|mixed:Photos)
                    printf 'CANOPY_DOCK_ACTIVATED "Files" launched\n' >>"$STUB_STATE/log" ;;
                *)
                    printf 'CANOPY_DOCK_ACTIVATED "%s" launched\n' "$tile" >>"$STUB_STATE/log" ;;
            esac
        fi ;;
esac
"""

STUB_IMPORT = """#!/usr/bin/env bash
last=""
for arg in "$@"; do last=$arg; done
: >"$last"
"""

STUB_PKILL = """#!/usr/bin/env bash
printf '%s\\n' "$*" >>"$STUB_STATE/pkill.args"
"""


def _write_exec(path, text):
    path.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))
    path.chmod(0o755)


class Harness:
    """One stub guest: probes, xdotool, import and pkill on PATH."""

    def __init__(self, mode="ok", xdg_mode="ok"):
        self.root = Path(tempfile.mkdtemp(prefix="gcr-"))
        self.bin = self.root / "bin"
        self.state = self.root / "state"
        self.data = self.root / "data"
        (self.data / "applications").mkdir(parents=True)
        (self.data / "applications" / "firefox.desktop").write_text(
            "[Desktop Entry]\nType=Application\n", encoding="utf-8")
        self.bin.mkdir()
        self.state.mkdir()
        _write_exec(self.bin / "xdg-settings", STUB_XDG_SETTINGS)
        _write_exec(self.bin / "gio", STUB_GIO)
        _write_exec(self.bin / "xdotool", STUB_XDOTOOL)
        _write_exec(self.bin / "import", STUB_IMPORT)
        _write_exec(self.bin / "pkill", STUB_PKILL)
        self.log = self.state / "log"
        self.log.write_text("", encoding="utf-8")
        self.evidence = self.root / "evidence"
        self.mode = mode
        self.xdg_mode = xdg_mode

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def run(self, *args, override=None, remove=()):
        env = dict(os.environ)
        env["PATH"] = str(self.bin) + os.pathsep + env.get("PATH", "")
        env["STUB_STATE"] = _msys(self.state)
        env["STUB_MODE"] = self.mode
        env["STUB_XDG_MODE"] = self.xdg_mode
        env["CANOPY_GUEST_LOG"] = _msys(self.log)
        # The default session value plus the stub data dir, so handler
        # resolution succeeds against a directory this test owns.
        env["CANOPY_XDG_DATA_DIRS"] = (
            ":".join(SESSION_XDG_DATA_DIRS) + ":" + _msys(self.data))
        for name in remove:
            env.pop(name, None)
        if override:
            env.update(override)
        return run_bounded([BASH, str(SCRIPT), *args], 120,
                           label="guest_click_round.sh", env=env)

    def pkill_args(self):
        path = self.state / "pkill.args"
        return path.read_text(encoding="utf-8").strip() if path.exists() else ""

    def screenshots(self):
        return sorted(path.name for path in self.evidence.glob("*.png"))

    def clicks(self):
        path = self.state / "clicks.tsv"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _harness(test, mode="ok", xdg_mode="ok"):
    harness = Harness(mode=mode, xdg_mode=xdg_mode)
    test.addCleanup(harness.close)
    return harness


class ScriptShapeTests(unittest.TestCase):
    def test_script_exists_with_env_bash_shebang(self):
        self.assertTrue(SCRIPT.is_file(), f"missing {SCRIPT}")
        self.assertEqual(_source().splitlines()[0], "#!/usr/bin/env bash")

    def test_runs_under_strict_mode(self):
        self.assertIn("set -euo pipefail", _code())

    def test_never_uses_sudo_or_vm_tooling(self):
        code = _code().lower()
        self.assertNotRegex(code, r"\bsudo\b")
        self.assertNotRegex(code, r"(?m)^\s*(?:vboxmanage|vboxheadless|virsh)\s")

    def test_vocabulary_is_the_products_closed_one(self):
        code = _code()
        for token in ("launched", "focused", "preview", "panel", "refused:"):
            self.assertIn(token, code)


class SessionEnvironmentTests(unittest.TestCase):
    """The anti-revert contract: an empty XDG_DATA_DIRS must fail the suite."""

    def test_default_xdg_data_dirs_is_the_four_entry_plasma_session_value(self):
        value = _assignment("SESSION_XDG_DATA_DIRS")
        self.assertNotEqual(value.strip(), "",
                            "the harness default must not be empty")
        self.assertEqual(tuple(value.split(":")), SESSION_XDG_DATA_DIRS)

    def test_default_display_is_the_session_display(self):
        self.assertEqual(_assignment("SESSION_DISPLAY"), ":0")
        self.assertRegex(_code(), r"(?m)^export XDG_DATA_DIRS DISPLAY$")

    def test_no_bare_assignment_can_set_xdg_data_dirs_to_empty(self):
        for line in _code().splitlines():
            match = re.match(r"\s*(?:export\s+)?XDG_DATA_DIRS=(.*)$", line)
            if match:
                value = match.group(1).strip()
                self.assertNotIn(value, ('""', "''"),
                                 f"XDG_DATA_DIRS reverted to empty: {line!r}")

    def test_the_default_is_used_when_the_caller_sets_nothing(self):
        code = _code()
        self.assertIn("${CANOPY_XDG_DATA_DIRS+x}", code,
                      "an ambient empty value must be replaced by the default, "
                      "not inherited")
        self.assertLess(code.index("SESSION_XDG_DATA_DIRS"),
                        code.index("probe_default_browser"))

    def test_the_environment_assertion_runs_before_evidence_and_clicks(self):
        main = _code()[_code().index("main() {"):]
        self.assertLess(main.index("assert_session_env"),
                        main.index("prepare_out_dir"))
        self.assertLess(main.index("assert_session_env"),
                        main.index("resolve_window"))
        self.assertLess(main.index("assert_session_env"),
                        main.index("run_round"))


class GeometryTests(unittest.TestCase):
    def test_the_measured_dock_geometry_is_pinned(self):
        self.assertEqual(int(re.search(r"^DOCK_Y=(\d+)$", _source(), re.M).group(1)), DOCK_Y)
        self.assertEqual(int(re.search(r"^WINDOW_X=(\d+)$", _source(), re.M).group(1)), 360)
        self.assertEqual(int(re.search(r"^WINDOW_Y=(\d+)$", _source(), re.M).group(1)), 152)
        self.assertEqual(int(re.search(r"^WINDOW_WIDTH=(\d+)$", _source(), re.M).group(1)), 1200)
        self.assertEqual(int(re.search(r"^WINDOW_HEIGHT=(\d+)$", _source(), re.M).group(1)), 750)

    def test_tiles_are_clicked_left_to_right_at_their_measured_pixels(self):
        self.assertEqual(tuple(_tiles()), TILES)

    def test_every_tile_x_lies_inside_the_window(self):
        for name, x in _tiles():
            self.assertGreater(x, 360)
            self.assertLess(x, 360 + 1200)


class HarnessDisciplineTests(unittest.TestCase):
    def test_cleanup_uses_pkill_x_and_never_pkill_f(self):
        code = _code()
        self.assertIn("pkill -x", code)
        self.assertNotRegex(code, r"pkill\s+-f",
                            "pkill -f also matches this SSH command line")
        self.assertIn("Exact comm only", _source())

    def test_a_screenshot_is_taken_once_after_each_click(self):
        code = _code()
        click = code.index("xdotool click 1")
        shot = code.index("import -window root")
        self.assertGreater(shot, click)
        self.assertEqual(code.count("import -window root"), 1)

    def test_harness_failures_have_their_own_prefixes(self):
        code = _code()
        self.assertIn("'HARNESS_%s: %s\\n'", code)
        for token in ("ENV_INVALID", "NO_WINDOW", "TIMEOUT", "EMPTY_LOG",
                      "MISATTRIBUTED", "SCREENSHOT_FAILED", "TOOL_MISSING"):
            self.assertIn(token, code, token)


@functools.lru_cache(maxsize=None)
def classification_matrix():
    """One bash call for every slice classification."""
    cases = (
        ("pass", "Files", 'CANOPY_DOCK_ACTIVATED "Files" launched'),
        ("duplicate", "Files",
         'CANOPY_DOCK_ACTIVATED "Files" launched\nCANOPY_DOCK_ACTIVATED "Files" launched'),
        ("invalid", "Files", 'CANOPY_DOCK_ACTIVATED "Files" kaboom'),
        ("misattributed", "Browser", 'CANOPY_DOCK_ACTIVATED "Files" launched'),
        ("empty", "Files", ""),
        ("wrong_shape", "Files", 'CANOPY_DOCK_ACTIVATED Files launched'),
    )
    snippet = ""
    for key, tile, slice_text in cases:
        snippet += (f"classify_slice {sh(tile)} {sh(slice_text)}\n"
                    f"printf '%s|%s|%s|%s\\n' {key} \"$SLICE_COUNT\" "
                    f"\"$SLICE_LINE\" \"$SLICE_OTHER\"\n")
    matrix = {}
    for line in _bash(snippet).stdout.splitlines():
        parts = line.split("|")
        if len(parts) == 4:
            matrix[parts[0]] = tuple(parts[1:])
    return matrix


def _row(tile, status, detail="detail"):
    return f"{tile}\t1\t1\t{status}\t{detail}"


@functools.lru_cache(maxsize=None)
def verdict_matrix():
    """One bash call for the four verdict outcomes and their exit codes."""
    tmp = Path(tempfile.mkdtemp(prefix="gcr-verdict-"))
    try:
        cases = (
            ("pass", "", [_row("Files", "PASS"), _row("Browser", "PASS")]),
            ("product", "", [_row("Files", "PRODUCT_DUPLICATE")]),
            ("harness", "", [_row("Files", "PASS"),
                             _row("Browser", "HARNESS_TIMEOUT")]),
            ("empty_log", "EMPTY_LOG", [_row("Files", "HARNESS_TIMEOUT")]),
        )
        snippet = "OUT_DIR=$TEST_OUT\n"
        for name, reason, rows in cases:
            if reason:
                snippet += f"HARNESS_REASON={sh(reason)}\n"
            else:
                snippet += "unset HARNESS_REASON\n"
            snippet += ("printf '%s\\n' " + " ".join(sh(row) for row in rows)
                        + ' >"$OUT_DIR/table.tsv"\n')
            snippet += ('write_verdict >"$OUT_DIR/out"; rc=$?\n'
                        'mapfile -t got <"$OUT_DIR/out"\n'
                        f"printf '%s|%s|%s\\n' {name} \"$rc\" \"${{got[0]}}\"\n")
        result = _bash(snippet, {"TEST_OUT": _msys(tmp)})
        matrix = {}
        for line in result.stdout.splitlines():
            name, _, rest = line.partition("|")
            rc, _, verdict_line = rest.partition("|")
            matrix[name] = (rc, verdict_line)
        return matrix
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(BASH, "bash is not installed")
class EnvironmentAbortTests(unittest.TestCase):
    def test_stripped_xdg_data_dirs_aborts_with_harness_env_invalid_and_no_evidence(self):
        harness = _harness(self)
        out = harness.root / "stripped-evidence"
        result = harness.run("--out-dir", _msys(out), "--wait-polls", "1",
                             "--poll-sleep", "0",
                             override={"CANOPY_XDG_DATA_DIRS": ""})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("HARNESS_ENV_INVALID: xdg_data_dirs_empty", result.stderr)
        self.assertNotIn("CLICK ", result.stdout)
        self.assertFalse(out.exists(), "a poisoned environment must leave no run directory")

    def test_a_missing_http_handler_aborts_before_evidence(self):
        harness = _harness(self, xdg_mode="no_http")
        out = harness.root / "no-http"
        result = harness.run("--out-dir", _msys(out), "--dry-run")
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("HARNESS_ENV_INVALID: no_http_handler", result.stderr)
        self.assertFalse(out.exists())

    def test_an_empty_default_web_browser_aborts(self):
        harness = _harness(self, xdg_mode="empty")
        result = harness.run("--dry-run")
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("HARNESS_ENV_INVALID: no_default_web_browser", result.stderr)

    def test_a_named_handler_with_no_desktop_file_is_invalid(self):
        harness = _harness(self, xdg_mode="ghost")
        result = harness.run("--dry-run")
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("HARNESS_ENV_INVALID: handler_unresolvable=ghost.desktop",
                      result.stderr)

    def test_an_ambient_empty_value_is_repaired_by_the_default(self):
        """The SSH shell may export XDG_DATA_DIRS=; the script must not inherit it."""
        harness = _harness(self)
        result = harness.run("--dry-run",
                             override={"XDG_DATA_DIRS": "",
                                       "XDG_DATA_HOME": _msys(harness.data)},
                             remove=("CANOPY_XDG_DATA_DIRS",))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PLAN: XDG_DATA_DIRS=" + ":".join(SESSION_XDG_DATA_DIRS),
                      result.stdout)


@unittest.skipUnless(BASH, "bash is not installed")
class DryRunTests(unittest.TestCase):
    def test_dry_run_asserts_the_environment_and_prints_the_click_plan(self):
        harness = _harness(self)
        result = harness.run("--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("default-web-browser=firefox.desktop", result.stdout)
        self.assertIn("http-handler=firefox.desktop", result.stdout)
        expected = "".join(
            f"CLICKTARGET {name} x={x} y={DOCK_Y}\n" for name, x in TILES)
        self.assertIn(expected, result.stdout)
        self.assertIn("DRY-RUN", result.stdout)

    def test_dry_run_does_not_require_an_evidence_directory(self):
        harness = _harness(self)
        result = harness.run("--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(harness.evidence.exists())

    def test_a_zero_poll_wait_is_a_usage_error(self):
        harness = _harness(self)
        result = harness.run("--dry-run", "--wait-polls", "0")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("wait polls must be at least 1", result.stderr)


@unittest.skipUnless(BASH, "bash is not installed")
class RoundTests(unittest.TestCase):
    def test_a_clean_round_clicks_every_tile_and_captures_one_screenshot_each(self):
        harness = _harness(self)
        result = harness.run("--out-dir", _msys(harness.evidence),
                             "--wait-polls", "1", "--poll-sleep", "0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        clicks = harness.clicks()
        self.assertEqual(len(clicks), 6)
        self.assertEqual([tuple(line.split("\t")) for line in clicks],
                         [(str(x), str(DOCK_Y)) for _, x in TILES])
        self.assertEqual(len(harness.screenshots()), 6, harness.screenshots())
        self.assertIn("VERDICT: PASS tiles=6 pass=6 harness=0 product=0",
                      result.stdout)
        self.assertEqual(harness.pkill_args(), "-x -- canopy-classic-")

    def test_a_missing_window_is_harness_not_product(self):
        harness = _harness(self, mode="no_window")
        result = harness.run("--out-dir", _msys(harness.evidence),
                             "--wait-polls", "1", "--poll-sleep", "0")
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("HARNESS_NO_WINDOW", result.stderr)
        self.assertNotIn("VERDICT", result.stdout)
        self.assertFalse((harness.evidence / "VERDICT").exists())

    def test_an_empty_log_is_harness_not_six_product_defects(self):
        harness = _harness(self, mode="empty_log")
        result = harness.run("--out-dir", _msys(harness.evidence),
                             "--wait-polls", "1", "--poll-sleep", "0")
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("VERDICT: HARNESS_EMPTY_LOG", result.stdout)
        self.assertIn("harness=6 product=0", result.stdout)

    def test_harness_and_product_outcomes_are_kept_apart(self):
        """One round carries all four classifications; only two are product."""
        harness = _harness(self, mode="mixed")
        result = harness.run("--out-dir", _msys(harness.evidence),
                             "--wait-polls", "1", "--poll-sleep", "0")
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        rows = {line.split()[1]: line for line in result.stdout.splitlines()
                if line.startswith("TILE ")}
        self.assertIn("status=PRODUCT_DUPLICATE", rows["Files"])
        self.assertIn("status=PRODUCT_INVALID_OUTCOME", rows["Settings"])
        self.assertIn("status=HARNESS_TIMEOUT", rows["Browser"])
        self.assertIn("status=HARNESS_MISATTRIBUTED", rows["Photos"])
        self.assertIn("line_belongs_to=Files", rows["Photos"])
        self.assertIn("status=PASS", rows["Terminal"])
        self.assertIn("VERDICT: HARNESS tiles=6 pass=2 harness=2 product=2",
                      result.stdout)

    def test_slice_classification_keeps_product_and_harness_apart(self):
        matrix = classification_matrix()
        self.assertEqual(matrix["pass"][0], "1")
        self.assertEqual(matrix["duplicate"][0], "2")
        self.assertEqual(matrix["invalid"][0], "1")
        self.assertEqual(matrix["misattributed"][0], "0")
        self.assertEqual(matrix["misattributed"][2], "Files")
        self.assertEqual(matrix["empty"][0], "0")
        self.assertEqual(matrix["empty"][2], "")
        self.assertEqual(matrix["wrong_shape"][0], "0")

    def test_verdict_precedence_and_exit_codes(self):
        matrix = verdict_matrix()
        self.assertEqual(matrix["pass"][0], "0")
        self.assertIn("VERDICT: PASS tiles=2 pass=2 harness=0 product=0",
                      matrix["pass"][1])
        self.assertEqual(matrix["product"][0], "1")
        self.assertIn("VERDICT: FAIL", matrix["product"][1])
        self.assertEqual(matrix["harness"][0], "3")
        self.assertIn("VERDICT: HARNESS", matrix["harness"][1])
        self.assertEqual(matrix["empty_log"][0], "3")
        self.assertIn("VERDICT: HARNESS_EMPTY_LOG", matrix["empty_log"][1])


if __name__ == "__main__":
    unittest.main()
