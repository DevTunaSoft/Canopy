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
* the activation parser is driven by the exact stdout lines recorded in
  ``tests/fixtures/dock_round_20261205_activation_lines.tsv``: a detail suffix
  after the outcome token is evidence, not a misattribution;
* the click order puts the Settings panel last, and the default waits cover a
  cold snap launch instead of polling for three seconds;
* a ``launched`` line is verified against a new managed window, so a launch
  with no window is a product failure and a window that appears despite the
  product's own ``launch_window=late ...`` is still a pass;
* a refusal keeps its reason and is checked against the session: a refusal the
  session contradicts is a product failure, an uncheckable one is reported
  ``REFUSED check=unverified`` rather than counted as a pass;
* a stub guest (xdotool/import/wmctrl/pkill on PATH) drives full rounds for
  pass, refusal, contradicted refusal, launch without a window, missing
  window, empty log and mixed harness/product outcomes.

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
FIXTURE = (ROOT / "tests" / "fixtures"
           / "dock_round_20261205_activation_lines.tsv")
BASH = shutil.which("bash")

SESSION_XDG_DATA_DIRS = (
    "/usr/share/plasma",
    "/usr/local/share",
    "/usr/share",
    "/var/lib/snapd/desktop",
)
# The measured six-tile dock, in the order the round clicks it. Settings is
# last because its in-window panel consumes the next dock click.
TILES = (
    ("Files", 787),
    ("Browser", 855),
    ("Photos", 991),
    ("Terminal", 1059),
    ("Trash", 1127),
    ("Settings", 923),
)
DOCK_Y = 817
PANEL_TILE = "Settings"
# The approved eight-tile composition, measured from the live frame. It is a
# different dock at a different y, and the round must be able to address it
# instead of clicking neighbours with the six-tile table.
APPROVED_TILES = (
    ("Browser", 731),
    ("Mail", 796),
    ("Files", 861),
    ("Calendar", 926),
    ("Photos", 991),
    ("Music", 1056),
    ("Terminal", 1121),
    ("Settings", 1186),
)
APPROVED_DOCK_Y = 832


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


def _scalar(name):
    match = re.search(rf"^{re.escape(name)}=([^\s#]+)$", _source(), re.M)
    if not match:
        raise AssertionError(f"scalar not found: {name}")
    return match.group(1)


def _tile_rows(text):
    rows = []
    for line in text.splitlines():
        match = re.match(r'\s*"([A-Za-z]+)\|(\d+)(?:\|[^"]*)?"\s*,?\s*$', line)
        if match:
            rows.append((match.group(1), int(match.group(2))))
    return rows


def _tiles():
    """The default (unapproved six-tile) table, up to the approved block."""
    return _tile_rows(_source().split("APPROVED_DOCK_TILES", 1)[0])


def _approved_tiles():
    """The approved eight-tile table declared after ``APPROVED_DOCK_TILES``."""
    head, sep, tail = _source().partition("APPROVED_DOCK_TILES")
    if not sep:
        raise AssertionError("APPROVED_DOCK_TILES not found")
    return _tile_rows(tail)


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


def fixture_rows():
    """(source, line number, exact activation line) from the recorded round."""
    rows = []
    for raw in FIXTURE.read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        source, lineno, line = raw.split("\t", 2)
        rows.append((source, int(lineno), line))
    return rows


def expected_fields(line):
    match = re.match(r'^CANOPY_DOCK_ACTIVATED "([^"]*)" ([^ ]+)(?: (.*))?$',
                     line)
    if not match:
        raise AssertionError(f"not an activation line: {line}")
    return match.group(1), match.group(2), match.group(3) or ""


STUB_XDG_SETTINGS = """#!/usr/bin/env bash
case "${STUB_XDG_MODE:-ok}" in
    empty) exit 0 ;;
    ghost) printf 'ghost.desktop\\n'; exit 0 ;;
    *) printf 'firefox.desktop\\n' ;;
esac
"""

# One stub answers both probes: `mime x-scheme-handler/http` for the session
# assertion and any role mime a refusal check asks about.
STUB_GIO = """#!/usr/bin/env bash
if [ "${1:-}" = mime ]; then
    mime=${2:-}
    case "$mime" in
        x-scheme-handler/http)
            case "${STUB_XDG_MODE:-ok}" in
                no_http) printf 'No default applications for "%s"\\n' "$mime"; exit 0 ;;
                ghost) printf 'Default application for "%s": ghost.desktop\\n' "$mime"; exit 0 ;;
                *) printf 'Default application for "%s": firefox.desktop\\n' "$mime"; exit 0 ;;
            esac ;;
        image/jpeg)
            case "${STUB_GIO_MIME_MODE:-none}" in
                gwenview) printf 'Default application for "%s": gwenview.desktop\\n' "$mime" ;;
                ghost) printf 'Default application for "%s": ghost.desktop\\n' "$mime" ;;
                *) printf 'No default applications for "%s"\\n' "$mime" ;;
            esac
            exit 0 ;;
        x-scheme-handler/mailto)
            case "${STUB_GIO_MIME_MODE:-none}" in
                thunderbird) printf 'Default application for "%s": thunderbird_thunderbird.desktop\\n' "$mime" ;;
                *) printf 'No default applications for "%s"\\n' "$mime" ;;
            esac
            exit 0 ;;
        text/calendar)
            case "${STUB_GIO_MIME_MODE:-none}" in
                calendar)
                    printf 'Default application for "%s": thunderbird_thunderbird.desktop\\n' "$mime" ;;
                calendar_app)
                    printf 'Default application for "%s": org.gnome.Calendar.desktop\\n' "$mime" ;;
                *) printf 'No default applications for "%s"\\n' "$mime" ;;
            esac
            exit 0 ;;
        *) printf 'No default applications for "%s"\\n' "$mime"; exit 0 ;;
    esac
fi
exit 0
"""

# The applications the stub guest "installs", with the one key the refusal
# check reads. Categories are freedesktop's own vocabulary, so the stub world
# means what a real session means: Gwenview is a Graphics program, and
# Thunderbird is an Email client that also registers text/calendar to write
# .ics files without being a calendar.
STUB_APPS = {
    "firefox.desktop": "Network;WebBrowser;",
    "gwenview.desktop": "Qt;KDE;Graphics;",
    "thunderbird_thunderbird.desktop": "Application;Network;Email;",
    "org.gnome.Calendar.desktop": "Office;Calendar;",
}


def write_stub_apps(apps, names):
    """Write the named entries into an applications dir, with Categories."""
    for name in names:
        (apps / name).write_text(
            "[Desktop Entry]\nType=Application\nCategories=%s\n"
            % STUB_APPS[name], encoding="utf-8")


STUB_XDOTOOL = r"""#!/usr/bin/env bash
set -u
mode=${STUB_MODE:-ok}
state=$STUB_STATE
add_window() { # tile
    local tile=$1 n id class title
    n=$(wc -l <"$state/windows")
    id=$(printf '0x%08x' $((5000 + n)))
    case "$tile" in
        Browser) class=firefox.Firefox; title='Mozilla Firefox' ;;
        Terminal) class=konsole.Konsole; title='Canopy : bash - Konsole' ;;
        *) class="app.${tile}"; title="${tile} window" ;;
    esac
    printf '%s  0  %s  host  %s\n' "$id" "$class" "$title" >>"$state/windows"
}
case "${1:-}" in
    getdisplaygeometry) printf '1200 750\n' ;;
    search)
        if [ "$mode" != "no_window" ]; then printf '1092\n'; fi ;;
    getwindowgeometry)
        printf 'WINDOW=1092\nX=360\nY=152\nWIDTH=1200\nHEIGHT=750\n' ;;
    getactivewindow)
        if [ "${2:-}" = getwindowname ]; then printf 'Canopy Classic\n'; else printf '1092\n'; fi ;;
    windowactivate) : ;;
    mousemove)
        shift 2
        printf '%s %s\n' "$1" "$2" >"$state/xpos" ;;
    click)
        read -r x y <"$state/xpos"
        printf '%s\t%s\n' "$x" "$y" >>"$state/clicks.tsv"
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
        if [ "$tile" = "Browser" ] && { [ "$mode" = "silent_browser" ] || [ "$mode" = "mixed" ]; }; then
            emit=0
        fi
        [ "$emit" -eq 1 ] || exit 0
        case "$mode:$tile" in
            duplicate_files:Files|mixed:Files)
                printf 'CANOPY_DOCK_ACTIVATED "Files" launched launch_window=late window=54525965 raise=accepted latency_ms=12000\n' >>"$state/log"
                printf 'CANOPY_DOCK_ACTIVATED "Files" launched launch_window=late window=54525965 raise=accepted latency_ms=12000\n' >>"$state/log" ;;
            invalid_outcome:Files|mixed:Settings)
                printf 'CANOPY_DOCK_ACTIVATED "%s" kaboom\n' "$tile" >>"$state/log" ;;
            misattributed:Browser|mixed:Photos)
                printf 'CANOPY_DOCK_ACTIVATED "Files" launched launch_window=late window=54525965 raise=accepted latency_ms=12000\n' >>"$state/log" ;;
            refusal_contradicted:Photos|refusal_honest:Photos)
                printf 'CANOPY_DOCK_ACTIVATED "Photos" refused:unavailable\n' >>"$state/log" ;;
            *)
                case "$tile" in
                    Files)
                        if [ "$mode" = "files_closed" ]; then line='preview closed'; else line=preview; fi ;;
                    Settings) line=panel ;;
                    *) line='launched launch_window=late window=54525965 raise=accepted latency_ms=12000' ;;
                esac
                printf 'CANOPY_DOCK_ACTIVATED "%s" %s\n' "$tile" "$line" >>"$state/log"
                case "$line" in
                    launched*)
                        if [ "$mode" = "launch_no_window" ] && [ "$tile" = "Browser" ]; then
                            :
                        else
                            add_window "$tile"
                        fi ;;
                esac ;;
        esac ;;
esac
"""

STUB_WMCTRL = """#!/usr/bin/env bash
cat "$STUB_STATE/windows"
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


from tests.subtest_tables_support import require_each, require_values

_STUB_FN_SOURCES = (
    ("xdg-settings", "STUB_XDG_SETTINGS"),
    ("gio", "STUB_GIO"),
    ("xdotool", "STUB_XDOTOOL"),
    ("wmctrl", "STUB_WMCTRL"),
    ("import", "STUB_IMPORT"),
    ("pkill", "STUB_PKILL"),
)


def _stub_function(name, body):
    """One PATH stub body as a bash function in a guarded subshell.

    The body is the executed stub minus its shebang, with ``exit N``
    rewritten to ``return N`` (a function cannot exit the round shell).
    The subshell restores the isolation an exec gave: a fresh shell state,
    no ``-e``/``-u`` leakage into the round, no variable leakage back, and
    the same argv (``$1``... is the function's first argument). State that
    must survive a call -- windows, clicks, log, screenshots -- is files
    under ``$STUB_STATE`` either way, exactly as with the executables.
    """
    lines = body.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    if lines and lines[0].startswith("#!"):
        lines = lines[1:]
    source = "\n".join(re.sub(r"\bexit\b", "return", line)
                         for line in lines)
    return (f"{name}() {{ (\n"
            f"    set +e\n"
            f"    set +u\n"
            f"{source}\n"
            f"); }}\n")


def _exported_stub_env():
    """BASH_FUNC_* env entries exporting every stub as a function.

    bash imports ``BASH_FUNC_<name>%%`` variables on startup, so the child
    ``bash guest_click_round.sh`` finds the functions before PATH. On a
    host whose bash does not import them the PATH executables in
    ``Harness.bin`` still answer, with identical output.
    """
    env = {}
    for name, const in _STUB_FN_SOURCES:
        env[f"BASH_FUNC_{name}%%"] = _stub_function(
            name, globals()[const])
    return env


class Harness:
    """One stub guest: probes, xdotool, wmctrl, import and pkill on PATH."""

    def __init__(self, mode="ok", xdg_mode="ok", gio_mime_mode="none"):
        self.root = Path(tempfile.mkdtemp(prefix="gcr-"))
        self.bin = self.root / "bin"
        self.state = self.root / "state"
        self.data = self.root / "data"
        apps = self.data / "applications"
        apps.mkdir(parents=True)
        write_stub_apps(apps, ("firefox.desktop", "gwenview.desktop",
                               "thunderbird_thunderbird.desktop"))
        self.bin.mkdir()
        self.state.mkdir()
        _write_exec(self.bin / "xdg-settings", STUB_XDG_SETTINGS)
        _write_exec(self.bin / "gio", STUB_GIO)
        _write_exec(self.bin / "xdotool", STUB_XDOTOOL)
        _write_exec(self.bin / "wmctrl", STUB_WMCTRL)
        _write_exec(self.bin / "import", STUB_IMPORT)
        _write_exec(self.bin / "pkill", STUB_PKILL)
        self.windows = self.state / "windows"
        self.windows.write_text(
            "0x00001092  0  canopy-classic-  host  Canopy Classic\n",
            encoding="utf-8")
        self.log = self.state / "log"
        self.log.write_text("", encoding="utf-8")
        self.evidence = self.root / "evidence"
        self.mode = mode
        self.xdg_mode = xdg_mode
        self.gio_mime_mode = gio_mime_mode

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def run(self, *args, override=None, remove=()):
        args = tuple(args)
        if "--window-polls" not in args and "--dry-run" not in args:
            args += ("--window-polls", "2")
        env = dict(os.environ)
        env["PATH"] = str(self.bin) + os.pathsep + env.get("PATH", "")
        # Exported stub functions (see _stub_function below) shadow the
        # executables in self.bin for the child bash; the files stay as the
        # PATH fallback if the child cannot import functions. Importing a
        # function costs no spawn, so a six-tile round no longer pays an
        # exec per probe, click, window poll and screenshot; the call site
        # in the script is unchanged either way.
        env.update(_exported_stub_env())
        env["STUB_STATE"] = _msys(self.state)
        env["STUB_MODE"] = self.mode
        env["STUB_XDG_MODE"] = self.xdg_mode
        env["STUB_GIO_MIME_MODE"] = self.gio_mime_mode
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

    def table(self):
        path = self.evidence / "table.tsv"
        if not path.exists():
            return {}
        rows = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                fields = line.split("\t")
                rows[fields[0]] = fields
        return rows

    def activation_lines(self):
        path = self.evidence / "activation.log"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _harness(test, mode="ok", xdg_mode="ok", gio_mime_mode="none"):
    harness = Harness(mode=mode, xdg_mode=xdg_mode, gio_mime_mode=gio_mime_mode)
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

    def test_the_parser_accepts_a_detail_suffix_and_keeps_it(self):
        require_each(self, _code(), ('ACTIVATION_RE=', "SLICE_DETAIL"))
        self.assertIn('( (.*))?$', _source())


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

    def test_tiles_are_clicked_at_their_measured_pixels_with_the_panel_last(self):
        self.assertEqual(tuple(_tiles()), TILES)
        self.assertEqual(_tiles()[-1][0], PANEL_TILE,
                         "the Settings panel must not precede another click")

    def test_the_approved_dock_table_is_the_measured_eight_tile_one(self):
        # The shipped approved composition is a different dock: eight tiles at
        # y=832, measured icon bands 731..1186 pitch 65. Without this table the
        # round cannot address the dock the product actually draws.
        self.assertEqual(tuple(_approved_tiles()), APPROVED_TILES)
        self.assertEqual(
            int(re.search(r"^APPROVED_DOCK_Y=(\d+)$", _source(), re.M).group(1)),
            APPROVED_DOCK_Y)
        self.assertEqual(_approved_tiles()[-1][0], PANEL_TILE)

    def test_every_tile_x_lies_inside_the_window(self):
        for name, x in _tiles() + _approved_tiles():
            self.assertGreater(x, 360)
            self.assertLess(x, 360 + 1200)

    def test_the_default_waits_cover_a_cold_snap_launch(self):
        snap_polls = int(_scalar("SNAP_POLLS"))
        window_polls = int(_scalar("WINDOW_POLLS"))
        sleep = float(_scalar("POLL_SLEEP"))
        self.assertGreaterEqual(snap_polls * sleep, 120,
                                "the activation wait must outlast a ~40 s snap start")
        self.assertGreaterEqual(window_polls * sleep, 60,
                                "the launch window needs its own cold-start bound")
        self.assertLessEqual(sleep, 1.0,
                             "a six-tile round should not spend minutes asleep")

    def test_the_panel_tile_last_invariant_is_asserted_before_any_click(self):
        code = _code()
        self.assertIn("panel_tile_is_last", code)
        main = code[code.index("main() {"):]
        self.assertLess(main.index("validate_settings"),
                        main.index("assert_session_env"))


class HarnessDisciplineTests(unittest.TestCase):
    def test_cleanup_uses_pkill_x_and_never_pkill_f(self):
        code = _code()
        self.assertIn("pkill -x", code)
        self.assertNotRegex(code, r"pkill\s+-f",
                            "pkill -f also matches this SSH command line")
        self.assertIn("Exact comm only", _source())

    def test_a_screenshot_is_taken_once_after_the_destination_bound(self):
        code = _code()
        self.assertEqual(code.count("import -window root"), 1)
        self.assertGreater(code.index("import -window root"),
                           code.index("wait_new_window"))
        self.assertGreater(code.index("import -window root"),
                           code.index("xdotool click 1"))

    def test_every_click_is_preceded_by_a_verified_foreground_activation(self):
        code = _code()
        run = code[code.index("run_round() {"):]
        self.assertLess(run.index("activate_canopy"), run.index("xdotool click 1"))
        require_each(self, code, ("NOT_FOREGROUND", "xdotool getactivewindow"))

    def test_harness_failures_have_their_own_prefixes(self):
        code = _code()
        self.assertIn("'HARNESS_%s: %s\\n'", code)
        for token in ("ENV_INVALID", "NO_WINDOW", "TIMEOUT", "EMPTY_LOG",
                      "MISATTRIBUTED", "SCREENSHOT_FAILED", "TOOL_MISSING",
                      "LOG_ROTATED", "NOT_FOREGROUND"):
            self.assertIn(token, code, token)


@functools.lru_cache(maxsize=None)
def parser_matrix():
    """One bash call for the parser over every recorded activation line."""
    snippet = ""
    for source, lineno, line in fixture_rows():
        key = f"{source}:{lineno}"
        snippet += (f"parse_activation_line {sh(line)}; rc=$?\n"
                    f"printf '%s|%s|%s|%s|%s\\n' {sh(key)} \"$rc\" "
                    "\"$AL_TILE\" \"$AL_OUTCOME\" \"$AL_DETAIL\"\n")
    malformed = "CANOPY_DOCK_ACTIVATED Files launched"
    snippet += (f"parse_activation_line {sh(malformed)}; rc=$?\n"
                "printf '%s|%s|%s|%s|%s\\n' malformed \"$rc\" "
                "\"$AL_TILE\" \"$AL_OUTCOME\" \"$AL_DETAIL\"\n")
    matrix = {}
    for line in _bash(snippet).stdout.splitlines():
        key, _, rest = line.partition("|")
        rc, _, rest = rest.partition("|")
        tile, _, rest = rest.partition("|")
        outcome, _, detail = rest.partition("|")
        matrix[key] = (rc, tile, outcome, detail)
    return matrix


class RecordedLogParserTests(unittest.TestCase):
    def test_the_fixture_is_the_recorded_stdout(self):
        evidence = Path.home() / "canopy-work" / "evidence" / "dock-round-20261205"
        if not evidence.is_dir():
            self.skipTest("recorded dock-round evidence is not on this host")
        for source, name in (("default", "guest-default.log"),
                             ("approved", "guest-approved.log")):
            lines = (evidence / name).read_text(encoding="utf-8").splitlines()
            rows = [row for row in fixture_rows() if row[0] == source]
            self.assertTrue(rows, source)
            for _, lineno, line in rows:
                self.assertEqual(lines[lineno - 1], line,
                                 f"{name}:{lineno} drifted from the fixture")

    def test_every_recorded_line_parses_to_its_own_tile_and_full_detail(self):
        matrix = parser_matrix()
        for source, lineno, line in fixture_rows():
            key = f"{source}:{lineno}"
            tile, outcome, detail = expected_fields(line)
            self.assertEqual(matrix[key], ("0", tile, outcome, detail),
                             f"{key}: {line}")

    def test_a_launch_with_a_detail_suffix_is_not_a_misattribution(self):
        matrix = parser_matrix()
        # The fixture is a recorded log; its bytes predate the poll's word.
        self.assertEqual(matrix["default:37"],
                         ("0", "Browser", "launched", "launch_window=not_found"))
        self.assertEqual(
            matrix["default:46"],
            ("0", "Terminal", "launched",
             "launch_window=found window=54525965 raise=accepted"))

    def test_a_refusal_keeps_its_reason_token_and_no_detail(self):
        matrix = parser_matrix()
        self.assertEqual(matrix["default:41"],
                         ("0", "Photos", "refused:unavailable", ""))
        self.assertEqual(matrix["approved:107"],
                         ("0", "Mail", "refused:intent_reject", ""))
        self.assertEqual(matrix["default:48"],
                         ("0", "Trash", "refused:no_trash_location", ""))

    def test_a_line_without_the_quoted_tile_does_not_parse(self):
        self.assertEqual(parser_matrix()["malformed"],
                         ("1", "", "", ""))


@functools.lru_cache(maxsize=None)
def classification_matrix():
    """One bash call for every slice classification."""
    default_lines = "\n".join(line for source, _, line in fixture_rows()
                              if source == "default")
    cases = (
        ("recorded_default_browser", "Browser", default_lines),
        ("full_detail", "Terminal",
         'CANOPY_DOCK_ACTIVATED "Terminal" launched '
         'launch_window=found window=54525965 raise=accepted'),
        ("preview", "Files", 'CANOPY_DOCK_ACTIVATED "Files" preview'),
        ("refusal", "Photos", 'CANOPY_DOCK_ACTIVATED "Photos" refused:unavailable'),
        ("duplicate", "Files",
         'CANOPY_DOCK_ACTIVATED "Files" launched launch_window=late window=54525965 raise=accepted latency_ms=12000\n'
         'CANOPY_DOCK_ACTIVATED "Files" launched launch_window=late window=54525965 raise=accepted latency_ms=12000'),
        ("invalid", "Files", 'CANOPY_DOCK_ACTIVATED "Files" kaboom'),
        ("misattributed", "Browser", 'CANOPY_DOCK_ACTIVATED "Files" launched'),
        ("empty", "Files", ""),
        ("wrong_shape", "Files", "CANOPY_DOCK_ACTIVATED Files launched"),
    )
    snippet = ""
    for key, tile, slice_text in cases:
        snippet += (f"classify_slice {sh(tile)} {sh(slice_text)}\n"
                    f"printf '%s|%s|%s|%s|%s|%s\\n' {key} \"$SLICE_COUNT\" "
                    f"\"$SLICE_OUTCOME\" \"$SLICE_DETAIL\" \"$SLICE_OTHER\" "
                    "\"$SLICE_LINE\"\n")
    matrix = {}
    for line in _bash(snippet).stdout.splitlines():
        fields = line.split("|")
        if len(fields) >= 6:
            matrix[fields[0]] = tuple(fields[1:6])
    return matrix


class SliceClassificationTests(unittest.TestCase):
    def test_the_recorded_default_log_attributes_browser_to_itself(self):
        row = classification_matrix()["recorded_default_browser"]
        require_values(self, row, ((0, "1"), (1, "launched"), (2, "launch_window=not_found")))

    def test_the_full_detail_line_is_kept_verbatim(self):
        row = classification_matrix()["full_detail"]
        require_values(self, row, ((1, "launched"), (2, "launch_window=found window=54525965 raise=accepted")))

    def test_preview_and_refusal_are_single_lines(self):
        self.assertEqual(classification_matrix()["preview"][:3],
                         ("1", "preview", ""))
        self.assertEqual(classification_matrix()["refusal"][:3],
                         ("1", "refused:unavailable", ""))

    def test_duplicate_invalid_and_misattributed_keep_their_shape(self):
        duplicate = classification_matrix()["duplicate"]
        require_values(self, duplicate, ((0, "2"), (1, "launched")))
        self.assertEqual(classification_matrix()["invalid"][:2], ("1", "kaboom"))
        misattributed = classification_matrix()["misattributed"]
        require_values(self, misattributed, ((0, "0"), (3, "Files")))
        self.assertEqual(classification_matrix()["empty"][:2], ("0", ""))
        self.assertEqual(classification_matrix()["wrong_shape"][:2], ("0", ""))


@functools.lru_cache(maxsize=None)
def refusal_matrix():
    """One bash call for the refusal checks, against a stub gio and data dir."""
    tmp = Path(tempfile.mkdtemp(prefix="gcr-refusal-"))
    try:
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        _write_exec(bin_dir / "gio", STUB_GIO)
        data = tmp / "data"
        apps = data / "applications"
        apps.mkdir(parents=True)
        write_stub_apps(apps, ("gwenview.desktop",
                               "thunderbird_thunderbird.desktop",
                               "org.gnome.Calendar.desktop"))
        empty_home = tmp / "empty-home"
        empty_home.mkdir()
        trash_home = tmp / "trash-home"
        (trash_home / "Trash" / "files").mkdir(parents=True)
        # A Trash folder with no `files/` is not the directory the product
        # checks, so a refusal against it is honest.
        trash_bare_home = tmp / "trash-bare-home"
        (trash_bare_home / "Trash").mkdir(parents=True)
        snippet = (
            f"export XDG_DATA_DIRS={sh(':'.join(SESSION_XDG_DATA_DIRS) + ':'
                                        + _msys(data))}\n"
            f"export XDG_DATA_HOME={sh(_msys(empty_home))}\n"
        )
        cases = (
            ("photos_gwenview", "Photos", "image/jpeg", "Graphics", "unavailable", "gwenview"),
            ("photos_none", "Photos", "image/jpeg", "Graphics", "unavailable", "none"),
            ("photos_ghost", "Photos", "image/jpeg", "Graphics", "unavailable", "ghost"),
            ("mail_thunderbird", "Mail", "x-scheme-handler/mailto", "Email",
             "intent_reject", "thunderbird"),
            ("mail_none", "Mail", "x-scheme-handler/mailto", "Email",
             "intent_reject", "none"),
            # The measured false alarm: the session names a handler for
            # text/calendar, but that handler is a mail client and does not
            # declare Calendar, so the refusal is true.
            ("calendar_thunderbird", "Calendar", "text/calendar", "Calendar",
             "unavailable", "calendar"),
            ("calendar_app", "Calendar", "text/calendar", "Calendar",
             "unavailable", "calendar_app"),
            ("calendar_none", "Calendar", "text/calendar", "Calendar",
             "unavailable", "none"),
            ("trash_absent", "Trash", "", "", "no_trash_location", "none"),
            ("no_grant", "Browser", "x-scheme-handler/http", "WebBrowser",
             "no_grant", "none"),
        )
        for key, tile, mime, category, reason, mode in cases:
            if key in ("trash_absent", "no_grant"):
                snippet += f"export XDG_DATA_HOME={sh(_msys(empty_home))}\n"
            snippet += (f"export STUB_GIO_MIME_MODE={sh(mode)}; "
                        f"check_refusal {sh(tile)} {sh(mime)} {sh(category)} "
                        f"{sh(reason)}; "
                        f"printf '%s|%s|%s\\n' {key} \"$REF_CHECK\" "
                        "\"$REF_EVIDENCE\"\n")
        # Trash present contradicts a no_trash_location refusal.
        snippet += (f"export XDG_DATA_HOME={sh(_msys(trash_home))}; "
                    "export STUB_GIO_MIME_MODE=none; "
                    "check_refusal Trash '' '' no_trash_location; "
                    "printf '%s|%s|%s\\n' trash_present \"$REF_CHECK\" "
                    "\"$REF_EVIDENCE\"\n")
        snippet += (f"export XDG_DATA_HOME={sh(_msys(trash_bare_home))}; "
                    "export STUB_GIO_MIME_MODE=none; "
                    "check_refusal Trash '' '' no_trash_location; "
                    "printf '%s|%s|%s\\n' trash_no_files \"$REF_CHECK\" "
                    "\"$REF_EVIDENCE\"\n")
        env = dict(os.environ)
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        env["STUB_STATE"] = _msys(tmp)
        result = _bash(snippet, env)
        matrix = {}
        for line in result.stdout.splitlines():
            key, _, rest = line.partition("|")
            check, _, evidence = rest.partition("|")
            matrix[key] = (check, evidence)
        return matrix
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class RefusalReasonTests(unittest.TestCase):
    def test_a_refusal_contradicted_by_the_session_is_a_failure(self):
        check, evidence = refusal_matrix()["photos_gwenview"]
        self.assertEqual(check, "contradicted")
        self.assertIn("handler=gwenview.desktop", evidence)
        check, evidence = refusal_matrix()["mail_thunderbird"]
        self.assertEqual(check, "contradicted")
        self.assertIn("handler=thunderbird_thunderbird.desktop", evidence)

    def test_a_registration_that_is_not_the_intent_does_not_contradict(self):
        # The measured false alarm. `gio mime text/calendar` names Thunderbird,
        # which registers the type to write .ics files; its Categories are
        # Network and Email. A Calendar tile that refuses is telling the truth,
        # and the harness must not score that as PRODUCT_REFUSAL_CONTRADICTION.
        check, evidence = refusal_matrix()["calendar_thunderbird"]
        self.assertEqual(check, "consistent")
        require_each(self, evidence, (
            "category=Calendar", "no_handler_declares_intent",
            "thunderbird_thunderbird.desktop(", "Network;Email;",
        ))

    def test_a_real_calendar_app_does_contradict(self):
        # Negative control for the check itself: when a program that declares
        # Calendar is installed, the same refusal is a contradiction. The
        # category test is not a blanket "always consistent".
        check, evidence = refusal_matrix()["calendar_app"]
        self.assertEqual(check, "contradicted")
        require_each(self, evidence, ("handler=org.gnome.Calendar.desktop", "declares_intent"))

    def test_an_honest_absence_is_consistent_not_contradicted(self):
        self.assertEqual(refusal_matrix()["photos_none"][0], "consistent")
        self.assertEqual(refusal_matrix()["mail_none"][0], "consistent")
        self.assertEqual(refusal_matrix()["calendar_none"][0], "consistent")
        self.assertEqual(refusal_matrix()["trash_absent"][0], "consistent")

    def test_a_named_handler_that_does_not_resolve_does_not_contradict(self):
        self.assertEqual(refusal_matrix()["photos_ghost"][0], "consistent")

    def test_a_refusal_the_harness_cannot_check_is_unverified(self):
        check, evidence = refusal_matrix()["no_grant"]
        self.assertEqual(check, "unverified")
        self.assertIn("not_checkable", evidence)

    def test_a_trash_directory_contradicts_no_trash_location(self):
        check, evidence = refusal_matrix()["trash_present"]
        self.assertEqual(check, "contradicted")
        self.assertIn("trash_files_dir=", evidence)

    def test_a_trash_folder_without_files_does_not_contradict(self):
        """The product's condition is `Trash/files`, not `Trash`.

        A data dir with `Trash/` but no `files/` is an honest refusal, so the
        harness must not report a product contradiction for it.
        """
        check, evidence = refusal_matrix()["trash_no_files"]
        self.assertEqual(check, "consistent")
        self.assertIn("no_trash_files_dir=", evidence)


def _row(tile, status, detail="detail"):
    return f"{tile}\t1\t1\t{status}\t{detail}"


@functools.lru_cache(maxsize=None)
def verdict_matrix():
    """One bash call for the five verdict outcomes and their exit codes."""
    tmp = Path(tempfile.mkdtemp(prefix="gcr-verdict-"))
    try:
        cases = (
            ("pass", "", [_row("Files", "PASS"), _row("Browser", "PASS")]),
            ("refused", "", [_row("Files", "PASS"),
                             _row("Photos", "REFUSED", "outcome=refused:unavailable")]),
            ("product", "", [_row("Files", "PASS"),
                             _row("Browser", "PRODUCT_NO_WINDOW", "no_new_window")]),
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
        require_each(self, result.stdout, (
            "default-web-browser=firefox.desktop", "http-handler=firefox.desktop",
            "DRY-RUN",
        ))
        expected = "".join(
            f"CLICKTARGET {name} x={x} y={DOCK_Y}\n" for name, x in TILES)
        self.assertIn(expected, result.stdout)
        self.assertIn("PLAN: activation_polls=360 window_polls=240 sleep=0.5",
                      result.stdout)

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

    def test_a_zero_window_poll_is_a_usage_error(self):
        harness = _harness(self)
        result = harness.run("--dry-run", "--window-polls", "0")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("window polls must be at least 1", result.stderr)


@unittest.skipUnless(BASH, "bash is not installed")
class RoundTests(unittest.TestCase):
    def test_a_clean_round_clicks_every_tile_and_captures_one_screenshot_each(self):
        harness = _harness(self)
        result = harness.run("--out-dir", _msys(harness.evidence),
                             "--wait-polls", "2", "--poll-sleep", "0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        clicks = harness.clicks()
        self.assertEqual(len(clicks), 6)
        self.assertEqual([tuple(line.split("\t")) for line in clicks],
                         [(str(x), str(DOCK_Y)) for _, x in TILES])
        self.assertEqual(len(harness.screenshots()), 6, harness.screenshots())
        self.assertIn("VERDICT: PASS tiles=6 pass=6 harness=0 product=0 refused=0",
                      result.stdout)
        self.assertEqual(harness.pkill_args(), "-x -- canopy-classic-")

        # One click, one activation line, in the product log and in evidence.
        lines = harness.activation_lines()
        self.assertEqual(len(lines), 6)
        self.assertTrue(all(line.startswith("CANOPY_DOCK_ACTIVATED ") for line in lines))
        self.assertEqual(len(harness.log.read_text(encoding="utf-8").splitlines()), 6)

        # A launch is verified against the window that actually appeared, not
        # against the product's own line: on a cold start the product now says
        # `late` at the latency it observed, and the window is the destination.
        browser = harness.table()["Browser"]
        self.assertEqual(browser[3], "PASS")
        require_each(self, browser[4], (
            "outcome=launched", "window=0x", "title=Mozilla Firefox",
            "product_claim=late",
        ))

    def test_a_preview_row_keeps_the_direction_the_product_reported(self):
        # Files is a toggle, so the line names the state it produced. A table
        # row that dropped the suffix (`outcome=preview`) could not be compared
        # with the screenshot it sits next to.
        harness = _harness(self, mode="files_closed")
        result = harness.run("--out-dir", _msys(harness.evidence),
                             "--wait-polls", "2", "--poll-sleep", "0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        files = harness.table()["Files"]
        self.assertEqual(files[3], "PASS")
        self.assertIn("outcome=preview closed", files[4])
        self.assertIn('CANOPY_DOCK_ACTIVATED "Files" preview closed',
                      harness.activation_lines())

    def test_a_launch_with_no_window_is_a_product_failure(self):
        harness = _harness(self, mode="launch_no_window")
        result = harness.run("--out-dir", _msys(harness.evidence),
                             "--wait-polls", "2", "--poll-sleep", "0")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        browser = harness.table()["Browser"]
        self.assertEqual(browser[3], "PRODUCT_NO_WINDOW")
        require_each(self, browser[4], ("no_new_window", "product_claim=late"))
        # Same product claim as the passing row above, opposite verdict: that
        # pair is the only place "really nothing" is decided.
        self.assertIn("VERDICT: FAIL tiles=6 pass=5 harness=0 product=1 refused=0",
                      result.stdout)

    def test_a_contradicted_refusal_is_a_product_failure(self):
        harness = _harness(self, mode="refusal_contradicted",
                           gio_mime_mode="gwenview")
        result = harness.run("--out-dir", _msys(harness.evidence),
                             "--wait-polls", "2", "--poll-sleep", "0")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        photos = harness.table()["Photos"]
        self.assertEqual(photos[3], "PRODUCT_REFUSAL_CONTRADICTION")
        require_each(self, photos[4], (
            "outcome=refused:unavailable", "check=contradicted",
            "handler=gwenview.desktop",
        ))
        self.assertIn("VERDICT: FAIL tiles=6 pass=5 harness=0 product=1",
                      result.stdout)

    def test_an_honest_refusal_is_reported_with_its_reason_and_not_a_pass(self):
        harness = _harness(self, mode="refusal_honest",
                           gio_mime_mode="none")
        result = harness.run("--out-dir", _msys(harness.evidence),
                             "--wait-polls", "2", "--poll-sleep", "0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        photos = harness.table()["Photos"]
        self.assertEqual(photos[3], "REFUSED")
        require_each(self, photos[4], ("outcome=refused:unavailable", "check=consistent"))
        self.assertIn("VERDICT: REFUSED tiles=6 pass=5 harness=0 product=0 refused=1",
                      result.stdout)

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
        require_each(self, result.stdout, ("VERDICT: HARNESS_EMPTY_LOG", "harness=6 product=0"))

    def test_harness_and_product_outcomes_are_kept_apart(self):
        """One round carries all four classifications; only two are product."""
        harness = _harness(self, mode="mixed")
        result = harness.run("--out-dir", _msys(harness.evidence),
                             "--wait-polls", "2", "--poll-sleep", "0")
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        rows = {line.split()[1]: line for line in result.stdout.splitlines()
                if line.startswith("TILE ")}
        self.assertIn("status=PRODUCT_DUPLICATE", rows["Files"])
        self.assertIn("status=PRODUCT_INVALID_OUTCOME", rows["Settings"])
        self.assertIn("status=HARNESS_TIMEOUT", rows["Browser"])
        require_each(self, rows["Photos"], ("status=HARNESS_MISATTRIBUTED", "line_belongs_to=Files"))
        self.assertIn("status=PASS", rows["Terminal"])
        self.assertIn("VERDICT: HARNESS tiles=6 pass=2 harness=2 product=2",
                      result.stdout)

    def test_verdict_precedence_and_exit_codes(self):
        matrix = verdict_matrix()
        self.assertEqual(matrix["pass"][0], "0")
        self.assertIn("VERDICT: PASS tiles=2 pass=2 harness=0 product=0 refused=0",
                      matrix["pass"][1])
        self.assertEqual(matrix["refused"][0], "0")
        self.assertIn("VERDICT: REFUSED tiles=2 pass=1 harness=0 product=0 refused=1",
                      matrix["refused"][1])
        self.assertEqual(matrix["product"][0], "1")
        require_each(self, matrix["product"][1], ("VERDICT: FAIL", "first=PRODUCT_NO_WINDOW"))
        self.assertEqual(matrix["harness"][0], "3")
        self.assertIn("VERDICT: HARNESS", matrix["harness"][1])
        self.assertEqual(matrix["empty_log"][0], "3")
        self.assertIn("VERDICT: HARNESS_EMPTY_LOG", matrix["empty_log"][1])


if __name__ == "__main__":
    unittest.main()
