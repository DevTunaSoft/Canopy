"""Contract and behaviour tests for tools/qa/guest_click_sequence.sh.

The script turns tonight's measured dock table into an acceptance check whose
pass condition is a log line attributable to the tile that was clicked. These
tests hold that promise down without a display, a guest, SSH or a VM:

* source contracts: the SSH shape, the no-kill/no-VM rules, the tile table and
  the closed vocabulary;
* geometry: the constants are read out of Theme.qml, DockTile.qml and Main.qml
  and compared with the script's own, and the computed centres are compared
  with an independent model of the QML layout;
* classification: log slices are fed to ``classify_tile`` for every measured
  outcome, plus silence, misattribution and a wrong category;
* verdict: a table of rows is aggregated directly, so PASS only survives when
  every tile answered;
* end to end: a stub ``ssh`` on PATH simulates the guest, records every click
  and grows a log per click. The happy run must pass, and a tile that answers
  with nothing or with another tile's line must fail.

The bash calls are batched into a handful of matrices: process creation is
cheap on the CI runner but not free, and one call per assertion would make this
module slower than the behaviour it guards.

Every assertion names a behaviour that would break it. Nothing here needs a
session bus, Qt, xdotool or an X server.
"""
import functools
import math
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "qa" / "guest_click_sequence.sh"
DOC = ROOT / "docs" / "GUEST_CLICK_SEQUENCE.md"
CLASSIC = ROOT / "prototype" / "classic"
BASH = shutil.which("bash")

TILE_NAMES = ("Files", "Browser", "Settings", "Photos", "Terminal", "Trash")
#: The product's own vocabulary (prototype/classic/main.cpp, logDockActivated),
#: plus the `refused:<reason>` family.
BASE_VOCABULARY = ("launched", "focused", "preview", "panel")

# The six measured lines, one per tile: one `CANOPY_DOCK_ACTIVATED` line per
# click, naming its tile. Terminal's row is the exact trunk line from
# `tests/fixtures/dock_round_20261205_activation_lines.tsv` (trunk d329855d):
# since #1185 a launch appends a `launch_window=` detail on the same line, so a
# parser that requires the line to end after the outcome can only fail it for
# the wrong reason.
MEASURED = {
    "Files": 'CANOPY_DOCK_ACTIVATED "Files" preview',
    "Browser": 'CANOPY_DOCK_ACTIVATED "Browser" refused:unavailable',
    "Settings": 'CANOPY_DOCK_ACTIVATED "Settings" panel',
    "Photos": 'CANOPY_DOCK_ACTIVATED "Photos" refused:unavailable',
    "Terminal": ('CANOPY_DOCK_ACTIVATED "Terminal" launched '
                 'launch_window=found window=54525965 raise=accepted'),
    "Trash": 'CANOPY_DOCK_ACTIVATED "Trash" refused:no_trash_location',
}

EXPECTED = {
    "Files": "preview",
    "Browser": "refused:unavailable",
    "Settings": "panel",
    "Photos": "refused:unavailable",
    "Terminal": "launched",
    "Trash": "refused:no_trash_location",
}


def _source():
    return SCRIPT.read_text(encoding="utf-8")


def _code():
    """Source without whole-line comments, so prose cannot satisfy a rule."""
    return "\n".join(line for line in _source().splitlines()
                     if not line.lstrip().startswith("#"))


def _function(name):
    source = _source()
    match = re.search(rf"^{re.escape(name)}\(\) \{{", source, re.M)
    if not match:
        raise AssertionError(f"function not found: {name}")
    start = match.end() - 1
    depth = 0
    for index in range(start, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    raise AssertionError(f"unbalanced function: {name}")


def _array(name):
    match = re.search(rf"^{re.escape(name)}=\(\n(.*?)\n\)$", _source(), re.M | re.S)
    if not match:
        raise AssertionError(f"array not found: {name}")
    return match.group(1)


def sh(text):
    return "'" + text.replace("'", "'\\''") + "'"


def _bash(snippet, cwd=None):
    quoted = sh(str(SCRIPT))
    body = f"source {quoted}\nset +e\n{snippet}"
    # run_bounded, not subprocess.run(timeout=): tests/test_c100_load_sensitivity
    # forbids bounding an interpreter child by wall clock, and a bash child
    # that leaves a grandchild cannot be reaped by subprocess.run at all.
    return run_bounded([BASH, "-c", body], 120, label="bash -c <snippet>",
                       cwd=str(cwd) if cwd else None)


def _run(*args, cwd=None, env=None, timeout=180):
    return run_bounded([BASH, str(SCRIPT), *args], timeout,
                       label="bash the click-sequence script",
                       cwd=str(cwd) if cwd else None, env=env)


# ---------------------------------------------------------------------------
# Independent geometry model. The script's numbers are checked against the QML
# files, not against a second copy of the same constants.
# ---------------------------------------------------------------------------
def _first_int(text, pattern):
    match = re.search(pattern, text)
    if not match:
        raise AssertionError(f"pattern not found: {pattern}")
    return int(match.group(1))


def qml_geometry(theme_text=None, dock_text=None, main_text=None):
    theme = theme_text if theme_text is not None else (CLASSIC / "Theme.qml").read_text(encoding="utf-8")
    dock = dock_text if dock_text is not None else (CLASSIC / "DockTile.qml").read_text(encoding="utf-8")
    main = main_text if main_text is not None else (CLASSIC / "Main.qml").read_text(encoding="utf-8")
    return {
        "DOCK_SIZE": _first_int(theme, r"readonly property int dockSize:\s*(\d+)"),
        "DOCK_PADDING": _first_int(theme, r"readonly property int dockPadding:\s*(\d+)"),
        "DOCK_SPACING": _first_int(theme, r"readonly property int dockSpacing:\s*(\d+)"),
        "DOCK_TILE_WIDTH": _first_int(dock, r"\n    width: (\d+)"),
        "DOCK_TILE_HEIGHT": _first_int(dock, r"\n    height: (\d+)"),
        "DOCK_BOTTOM_MARGIN": _first_int(main, r"anchors\.bottomMargin: (\d+)"),
        "DOCK_EDGE_INSET": _first_int(main, r"width: Math\.min\(root\.width - (\d+), dockRow"),
    }


def script_constants(text=None):
    body = text if text is not None else _source()
    return {name: int(value) for name, value in
            re.findall(r"^(DOCK_[A-Z_]+)=(\d+)$", body, re.M)}


def geometry_mismatches(script_text, qml):
    got = script_constants(script_text)
    problems = []
    for key in sorted(qml):
        if got.get(key) != qml[key]:
            problems.append(f"{key}={got.get(key)} qml={qml[key]}")
    return problems


def model_centres(width, height, qml=None):
    qml = qml or qml_geometry()
    count = len(TILE_NAMES)
    row = count * qml["DOCK_TILE_WIDTH"] + (count - 1) * qml["DOCK_SPACING"]
    y = height - qml["DOCK_BOTTOM_MARGIN"] - qml["DOCK_SIZE"] // 2
    xs = []
    for index in range(count):
        exact = ((width - row) / 2 + qml["DOCK_TILE_WIDTH"] / 2
                 + index * (qml["DOCK_TILE_WIDTH"] + qml["DOCK_SPACING"]))
        xs.append(math.floor(exact + 0.5))
    return {name: (xs[index], y) for index, name in enumerate(TILE_NAMES)}


def centres_from_output(text):
    found = {}
    for line in text.splitlines():
        match = re.match(r"CLICKTARGET (\w+) index=(\d+) centre=(\d+),(\d+) expected=(\S+)",
                         line)
        if match:
            found[match.group(1)] = (int(match.group(3)), int(match.group(4)))
    return found


@functools.lru_cache(maxsize=None)
def dry_run(*args):
    return _run("--dry-run", *args)


@functools.lru_cache(maxsize=None)
def classify_matrix():
    """One bash call for every classification case."""
    cases = (
        ("files_refusal", "Files", MEASURED["Files"]),
        ("empty", "Files", ""),
        ("browser_line_as_files", "Files", MEASURED["Browser"]),
        ("settings", "Settings", MEASURED["Settings"]),
        ("photos", "Photos", MEASURED["Photos"]),
        ("terminal", "Terminal", MEASURED["Terminal"]),
        ("files_preview_opened", "Files",
         'CANOPY_DOCK_ACTIVATED "Files" preview opened'),
        ("trash", "Trash", MEASURED["Trash"]),
        ("unexpected", "Files", 'CANOPY_DOCK_ACTIVATED "Files" launched'),
        ("foreign", "Photos", "CLASSIC_OVERLAY_EVENT open overlay=launcher target= rank= 1"),
        ("near_miss", "Photos", 'CANOPY_DOCK_ACTIVATED "Mail" refused:unavailable'),
        ("not_a_vocabulary_token", "Files", 'CANOPY_DOCK_ACTIVATED "Files" refused:'),
        ("wrong_shape", "Files", 'CANOPY_DOCK_ACTIVATED Files preview'),
    )
    snippet = ""
    for key, tile, slice_text in cases:
        snippet += (f"classify_tile {tile} {sh(slice_text)}\n"
                    f"printf '%s|%s|%s|%s\\n' {key} \"$TILE_STATUS\" "
                    f"\"$TILE_ACTUAL\" \"$TILE_REASON\"\n")
    result = _bash(snippet)
    matrix = {}
    for line in result.stdout.splitlines():
        parts = line.split("|")
        if len(parts) == 4:
            matrix[parts[0]] = tuple(parts[1:])
    return matrix


@functools.lru_cache(maxsize=None)
def attribution_matrix():
    """Every measured line, and which tiles claim it, in one call."""
    snippet = ("hits() { owner=$1; line=$2; found=''; "
               "for t in Files Browser Settings Photos Terminal Trash; do "
               "activation_for \"$t\" \"$line\" >/dev/null && found=\"$found,$t\"; done; "
               "printf '%s|%s\\n' \"$owner\" \"${found#,}\"; }\n")
    for owner, line in MEASURED.items():
        snippet += f"hits {owner} {sh(line)}\n"
    matrix = {}
    for line in _bash(snippet).stdout.splitlines():
        owner, _, hits = line.partition("|")
        matrix[owner] = [hit for hit in hits.split(",") if hit]
    return matrix


@functools.lru_cache(maxsize=None)
def vocabulary_verdicts():
    """Every token the table can name, plus hostile ones, judged by is_outcome."""
    tokens = list(EXPECTED.values()) + [
        "launched", "focused", "preview", "panel",
        "refused:intent_reject", "refused:no_grant", "refused:no_window",
        "refused:", "refused:two words", "refused:Upper", "launch", "focus",
        "", "preview ", "PREVIEW", "refused:ok!",
    ]
    snippet = ""
    for token in tokens:
        snippet += (f"is_outcome {sh(token)}; printf '%s|%s\\n' {sh(token)} "
                    f"\"$?\"\n")
    out = {}
    for line in _bash(snippet).stdout.splitlines():
        token, _, rc = line.rpartition("|")
        out[token] = rc.strip() == "0"
    return out


# ---------------------------------------------------------------------------
# Guest simulator. It answers only the verbs the script uses; any other verb is
# a hard error so a run that wanders outside the contract is visible.
# ---------------------------------------------------------------------------
STUB_SSH = r'''#!/usr/bin/env bash
set -uo pipefail
root=${STUB_ROOT:?}
mode=${STUB_MODE:-ok}
[ "$mode" = unreachable ] && exit 255
cmd=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        -i|-p|-o) shift 2 ;;
        -*) shift ;;
        *) cmd=$1; shift ;;
    esac
done
case "$cmd" in
    true) exit 0 ;;
    mkdir*) cat >/dev/null; exit 0 ;;
    rm*) exit 0 ;;
esac
verb=$(printf '%s' "$cmd" | awk '{for (i = 1; i <= NF; i++) if ($i == "bash") { print $(i + 2); exit }}')
[ -n "$verb" ] || { printf 'stub: no verb in %s\n' "$cmd" >&2; exit 9; }
size() { wc -c <"$root/log" | tr -d '[:space:]'; }
case "$verb" in
    preflight)
        printf 'INSTANCE=1\nINSTANCE_PID=4242\nWINDOW_ID=1234\nLOG_SIZE=%s\n' "$(size)" ;;
    geometry)
        if [ "$mode" = no_window ]; then
            printf 'GUEST_ERROR: no_window_owned_by\n' >&2
            exit 1
        fi
        display=1920x1080
        height=750
        [ "$mode" = drifted_display ] && display=1024x768
        [ "$mode" = drifted_window ] && height=800
        printf 'DISPLAY=%s\nWINDOW_ID=1234\nWINDOW=1234\nX=360\nY=165\nWIDTH=1200\nHEIGHT=%s\n' \
            "$display" "$height" ;;
    tap)
        x=""
        y=""
        for kv in $cmd; do
            case "$kv" in
                x=*) x=${kv#x=} ;;
                y=*) y=${kv#y=} ;;
            esac
        done
        before=$(size)
        n=$(cat "$root/clicks.count" 2>/dev/null || printf '0')
        printf '%s\t%s\t%s\n' 1234 "$x" "$y" >>"$root/clicks.tsv"
        printf '%s' "$((n + 1))" >"$root/clicks.count"
        emit=1
        if [ "$mode" = silent_photos ] && [ "$n" = 3 ]; then emit=0; fi
        if [ "$emit" = 1 ]; then
            case "$n" in
                0)
                    if [ "$mode" = misattributed ]; then
                        printf '%s\n' 'CANOPY_DOCK_ACTIVATED "Browser" refused:unavailable' >>"$root/log"
                    elif [ "$mode" = wrong_category ]; then
                        printf '%s\n' 'CANOPY_DOCK_ACTIVATED "Files" launched' >>"$root/log"
                    else
                        printf '%s\n' 'CANOPY_DOCK_ACTIVATED "Files" preview' >>"$root/log"
                    fi ;;
                1) printf '%s\n' 'CANOPY_DOCK_ACTIVATED "Browser" refused:unavailable' >>"$root/log" ;;
                2) printf '%s\n' 'CANOPY_DOCK_ACTIVATED "Settings" panel' >>"$root/log" ;;
                3) printf '%s\n' 'CANOPY_DOCK_ACTIVATED "Photos" refused:unavailable' >>"$root/log" ;;
                4) printf '%s\n' 'CANOPY_DOCK_ACTIVATED "Terminal" launched' >>"$root/log" ;;
                *) printf '%s\n' 'CANOPY_DOCK_ACTIVATED "Trash" refused:no_trash_location' >>"$root/log" ;;
            esac
        fi
        printf 'CLICKED=%s,%s window=1234\n' "$x" "$y"
        printf 'LOG_OFFSET=%s\n' "$(size)"
        tail -c +"$((before + 1))" -- "$root/log" ;;
    log-tail)
        off=$(printf '%s' "$cmd" | awk '{print $NF}')
        tail -c +"$((off + 1))" -- "$root/log" ;;
    *) printf 'stub: unknown verb %s\n' "$verb" >&2; exit 9 ;;
esac
exit 0
'''


class GuestSimulation:
    def __init__(self, mode, extra=()):
        self.tmp = Path(tempfile.mkdtemp())
        self.guest = self.tmp / "guest"
        self.guest.mkdir()
        (self.guest / "log").write_text("", encoding="utf-8")
        stub = self.tmp / "ssh"
        stub.write_text(STUB_SSH, encoding="utf-8")
        stub.chmod(0o755)
        self.key = self.tmp / "key"
        self.key.write_text("stub key\n", encoding="utf-8")
        self.out = self.tmp / "evidence"
        env = dict(os.environ)
        env["PATH"] = str(self.tmp) + os.pathsep + env.get("PATH", "")
        env["STUB_ROOT"] = self.guest.as_posix()
        env["STUB_MODE"] = mode
        # A full run is eleven stub-ssh round trips; on a loaded Windows host
        # that is minutes, not seconds, so this cap is generous on purpose. It
        # guards against a hang, it does not time the harness.
        self.result = _run("--ssh-host", "127.0.0.1", "--ssh-key", self.key.as_posix(),
                           "--out-dir", self.out.as_posix(),
                           "--wait-polls", "2", "--poll-sleep", "0", *extra,
                           env=env, timeout=900)

    def clicks(self):
        path = self.guest / "clicks.tsv"
        if not path.exists():
            return []
        return [tuple(line.split("\t")) for line in
                path.read_text(encoding="utf-8").splitlines() if line]

    def verdict(self):
        path = self.out / "VERDICT"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def table(self):
        path = self.out / "table.tsv"
        return path.read_text(encoding="utf-8") if path.exists() else ""


@functools.lru_cache(maxsize=None)
def simulation(mode):
    """One stub-guest run per mode, shared by the tests that read it."""
    return GuestSimulation(mode)


# ---------------------------------------------------------------------------
# Source shape.
# ---------------------------------------------------------------------------
class ScriptShapeTests(unittest.TestCase):
    def test_script_and_doc_exist(self):
        self.assertTrue(SCRIPT.is_file(), f"missing {SCRIPT}")
        self.assertTrue(DOC.is_file(), f"missing {DOC}")

    def test_shebang_uses_env_bash(self):
        self.assertEqual(_source().splitlines()[0], "#!/usr/bin/env bash")

    def test_runs_under_strict_mode(self):
        self.assertIn("set -euo pipefail", _code())

    def test_never_uses_sudo_or_vm_tooling(self):
        code = _code().lower()
        self.assertNotRegex(code, r"\bsudo\b")
        self.assertNotRegex(code, r"(?m)^\s*(?:vboxmanage|vboxheadless|virsh)\s")

    def test_never_kills_anything(self):
        code = _code()
        self.assertNotIn("pkill", code)
        self.assertNotRegex(code, r"(?<![\w-])kill\s")

    def test_never_uses_backticks_or_eval(self):
        code = _code()
        self.assertNotIn("`", code)
        self.assertNotRegex(code, r"\beval\b")

    def test_one_ssh_shape_names_key_and_port(self):
        calls = [line for line in _code().splitlines() if line.strip().startswith("ssh ")]
        self.assertEqual(len(calls), 1, calls)
        self.assertIn('-i "$SSH_KEY"', calls[0])
        self.assertIn('-p "$SSH_PORT"', calls[0])
        self.assertEqual(_code().count('ssh -i "$SSH_KEY"'), 1)

    def test_ssh_never_prompts_or_weakens_host_key_checking(self):
        text = _source()
        self.assertIn("BatchMode=yes", text)
        self.assertIn("StrictHostKeyChecking=accept-new", text)
        self.assertNotIn("StrictHostKeyChecking=no", text)

    def test_every_guest_action_goes_through_the_guest_wrapper(self):
        body = _function("guest")
        self.assertIn("remote ", body)
        self.assertIn("bash '$GUEST_HELPER'", body)

    def test_ssh_settings_are_never_printed_or_written(self):
        for line in _source().splitlines():
            if "say " in line or "printf " in line:
                for secret in ("SSH_KEY", "SSH_HOST", "SSH_PORT", "SSH_USER"):
                    self.assertNotIn(secret, line, f"leaks {secret}: {line}")

    def test_the_pointer_must_be_over_the_app_window_before_the_click(self):
        helper = _function("write_guest_helper")
        self.assertIn("getmouselocation", helper)
        self.assertIn("pointer_over_other_window", helper)
        tap = helper[helper.index("cmd_tap()"):]
        self.assertLess(tap.index("getmouselocation"), tap.index("xdotool click 1"))

    def test_the_click_is_translated_from_window_to_screen_coordinates(self):
        """The centres are window-relative; the pointer is not.

        The first real run of this harness clicked six window-relative points
        as if they were screen points. Every click landed inside the app
        window, 360px up and to the left of its tile, so the window-under-
        pointer guard passed and all six tiles reported SILENT. A guard that
        checks "over the app" cannot see this; only the translation can.
        """
        tap = _function("write_guest_helper")
        tap = tap[tap.index("cmd_tap()"):]
        self.assertIn("screen_x=$((got_x + x))", tap)
        self.assertIn("screen_y=$((got_y + y))", tap)
        moves = [line for line in tap.splitlines() if "mousemove" in line]
        self.assertEqual(len(moves), 1, moves)
        self.assertIn('"$screen_x" "$screen_y"', moves[0],
                      "the pointer is moved in the wrong coordinate space: %s" % moves[0])
        self.assertNotIn('mousemove --sync "$x" "$y"', tap)

    def test_the_pointer_must_land_on_the_pixel_that_was_asked_for(self):
        tap = _function("write_guest_helper")
        tap = tap[tap.index("cmd_tap()"):]
        self.assertIn("pointer_did_not_land", tap,
                      "being over the app is not the same as being on the tile")
        self.assertLess(tap.index("pointer_did_not_land"), tap.index("xdotool click 1"))

    def test_the_window_origin_is_read_rather_than_assumed(self):
        tap = _function("write_guest_helper")
        tap = tap[tap.index("cmd_tap()"):]
        for field in ("s/^X=//p", "s/^Y=//p"):
            self.assertIn(field, tap)
        self.assertNotIn("screen_x=$x", tap)
        self.assertIn("window_origin_unreadable", tap)

    def test_the_guest_rechecks_the_window_size_before_the_click(self):
        tap = _function("write_guest_helper")
        tap = tap[tap.index("cmd_tap()"):]
        self.assertIn("window_changed", tap)
        self.assertLess(tap.index("window_changed"), tap.index("xdotool click 1"))
        self.assertLess(tap.index("display_changed"), tap.index("xdotool click 1"))


class TileTableTests(unittest.TestCase):
    def table(self):
        rows = []
        for line in _array("TILES").splitlines():
            match = re.match(r'\s*"([^|"]+)\|([^"]+)",?\s*$', line)
            if match:
                rows.append((match.group(1), match.group(2)))
        return rows

    def test_the_six_tiles_are_in_on_screen_order(self):
        self.assertEqual(tuple(name for name, _ in self.table()), TILE_NAMES)

    def test_the_table_is_the_dock_main_qml_renders(self):
        """The clicked order is read from Main.qml, not remembered here."""
        derived = [line for line in _bash(
            "dock_tiles_from_main \"$MAIN_QML\"").stdout.splitlines() if line]
        self.assertEqual(tuple(derived), TILE_NAMES)

    def test_a_table_that_disagrees_with_main_qml_is_refused(self):
        """A reordered dock must refuse the run, not click the wrong pixels."""
        original = (CLASSIC / "Main.qml").read_text(encoding="utf-8")
        swapped = original.replace(
            '                        { title: "Files" },\n'
            '                        { title: "Browser" },',
            '                        { title: "Browser" },\n'
            '                        { title: "Files" },')
        self.assertNotEqual(swapped, original, "the six-tile block moved")
        with tempfile.TemporaryDirectory() as root:
            doctored = Path(root) / "Main.qml"
            doctored.write_text(swapped, encoding="utf-8")
            env = dict(os.environ)
            env["CANOPY_MAIN_QML"] = doctored.as_posix()
            result = _run("--dry-run", env=env)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("tile_table_mismatch", result.stderr)

    def test_each_tile_carries_todays_expected_category(self):
        self.assertEqual(dict(self.table()), EXPECTED)

    def test_every_expected_category_is_in_the_closed_vocabulary(self):
        allowed = BASE_VOCABULARY + ("refused",)
        for name in TILE_NAMES:
            category = EXPECTED[name].split(":")[0]
            self.assertIn(category, allowed, name)

    def test_the_vocabulary_is_the_products_own_and_stays_closed(self):
        verdicts = vocabulary_verdicts()
        for name in TILE_NAMES:
            self.assertTrue(verdicts[EXPECTED[name]], EXPECTED[name])
        for token in ("launched", "focused", "preview", "panel",
                      "refused:intent_reject", "refused:no_grant"):
            self.assertTrue(verdicts[token], token)
        for token in ("launch", "focus", "refused:", "refused:two words",
                      "refused:Upper", "PREVIEW", "refused:ok!"):
            self.assertFalse(verdicts[token], token)

    def test_the_script_matches_the_one_activation_line_and_no_legacy_bridge(self):
        code = _code()
        self.assertIn("CANOPY_DOCK_ACTIVATED", code)
        self.assertEqual(code.count("CANOPY_DOCK_ACTIVATED"), 1,
                         "the line format must live in exactly one place")
        for legacy in ("CANOPY_FILES_DOCK", "CANOPY_BROWSER_DOCK",
                       "CANOPY_SETTINGS_DOCK", "CANOPY_TERMINAL_DOCK",
                       "CANOPY_REMAINING_DOCK", "CANOPY_APP_LAUNCH_UNAVAILABLE",
                       "CLASSIC_OVERLAY_EVENT"):
            self.assertNotIn(legacy, code,
                             "a per-bridge marker cannot be evidence for a tile "
                             "now that the activation line names its tile")

    def test_each_measured_line_attributes_to_exactly_one_tile(self):
        hits = attribution_matrix()
        for owner in TILE_NAMES:
            self.assertEqual(hits.get(owner), [owner],
                             f"{MEASURED[owner]!r} attributed to {hits.get(owner)}")


# ---------------------------------------------------------------------------
# Geometry: constants and computed centres.
# ---------------------------------------------------------------------------
class GeometryTests(unittest.TestCase):
    def test_script_constants_match_the_qml_files(self):
        self.assertEqual(geometry_mismatches(_source(), qml_geometry()), [])

    def test_theme_constants_are_the_ones_the_script_names(self):
        qml = qml_geometry()
        self.assertEqual(qml["DOCK_SIZE"], 96)
        self.assertEqual(qml["DOCK_PADDING"], 14)
        self.assertEqual(qml["DOCK_SPACING"], 7)

    def test_tile_size_comes_from_docktile_qml(self):
        qml = qml_geometry()
        self.assertEqual((qml["DOCK_TILE_WIDTH"], qml["DOCK_TILE_HEIGHT"]), (58, 70))

    def test_bottom_margin_and_edge_inset_come_from_main_qml(self):
        qml = qml_geometry()
        self.assertEqual(qml["DOCK_BOTTOM_MARGIN"], 22)
        self.assertEqual(qml["DOCK_EDGE_INSET"], 32)

    def test_dry_run_centres_match_the_independent_model(self):
        result = dry_run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(centres_from_output(result.stdout),
                         model_centres(1200, 750))

    def test_dry_run_centres_match_for_a_narrower_window(self):
        result = dry_run("--window-width", "900")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(centres_from_output(result.stdout),
                         model_centres(900, 750))

    def test_dry_run_prints_the_dock_rectangle_it_used(self):
        result = dry_run()
        qml = qml_geometry()
        row = 6 * qml["DOCK_TILE_WIDTH"] + 5 * qml["DOCK_SPACING"]
        self.assertIn(f"DOCK x={(1200 - row - 2 * qml['DOCK_PADDING']) // 2} "
                      f"y={750 - qml['DOCK_BOTTOM_MARGIN'] - qml['DOCK_SIZE']} "
                      f"w={row + 2 * qml['DOCK_PADDING']} h={qml['DOCK_SIZE']} "
                      f"row={row}", result.stdout)

    def test_impossible_windows_are_refused(self):
        result = _bash("geometry_fits 400 750; echo rc=$?; "
                       "geometry_fits 1200 100; echo rc=$?")
        self.assertIn("dock_tiles_clipped", result.stdout)
        self.assertIn("dock_below_window", result.stdout)
        self.assertEqual(result.stdout.strip().splitlines()[-1], "rc=1")

    def test_a_script_constant_changed_without_the_qml_is_a_mismatch(self):
        drifted = _source().replace("DOCK_SIZE=96", "DOCK_SIZE=104")
        self.assertEqual(geometry_mismatches(drifted, qml_geometry()),
                         ["DOCK_SIZE=104 qml=96"])

    def test_a_theme_change_without_the_script_is_a_mismatch(self):
        theme = (CLASSIC / "Theme.qml").read_text(encoding="utf-8")
        qml = qml_geometry(theme_text=theme.replace("dockSize: 96", "dockSize: 104"))
        self.assertEqual(geometry_mismatches(_source(), qml),
                         ["DOCK_SIZE=96 qml=104"])

    def test_a_tile_size_change_without_the_script_is_a_mismatch(self):
        dock = (CLASSIC / "DockTile.qml").read_text(encoding="utf-8")
        qml = qml_geometry(dock_text=dock.replace("\n    width: 58\n", "\n    width: 60\n", 1))
        self.assertIn("DOCK_TILE_WIDTH=58 qml=60", geometry_mismatches(_source(), qml))

    def test_a_bottom_margin_change_without_the_script_is_a_mismatch(self):
        main = (CLASSIC / "Main.qml").read_text(encoding="utf-8")
        qml = qml_geometry(main_text=main.replace("anchors.bottomMargin: 22",
                                                 "anchors.bottomMargin: 26"))
        self.assertIn("DOCK_BOTTOM_MARGIN=22 qml=26",
                      geometry_mismatches(_source(), qml))


# ---------------------------------------------------------------------------
# Classification of a log slice, exercised by sourcing the script.
# ---------------------------------------------------------------------------
class ClassifyTests(unittest.TestCase):
    def test_files_preview_passes(self):
        self.assertEqual(classify_matrix()["files_refusal"],
                         ("PASS", "preview", "none"))

    def test_no_line_is_silent_and_never_a_pass(self):
        self.assertEqual(classify_matrix()["empty"], ("SILENT", "-", "no_line_for_tile"))

    def test_another_tiles_line_is_misattributed(self):
        self.assertEqual(classify_matrix()["browser_line_as_files"],
                         ("MISATTRIBUTED", "Browser", "line_belongs_to_Browser"))

    def test_settings_activation_line_is_a_panel(self):
        self.assertEqual(classify_matrix()["settings"], ("PASS", "panel", "none"))

    def test_photos_refusal_passes(self):
        self.assertEqual(classify_matrix()["photos"],
                         ("PASS", "refused:unavailable", "none"))

    def test_terminal_launch_passes(self):
        self.assertEqual(classify_matrix()["terminal"], ("PASS", "launched", "none"))

    def test_a_detail_suffix_does_not_change_the_outcome(self):
        # The product writes the detail on the same line (#1185), so the
        # outcome must be read from its own field, never from the last token.
        self.assertEqual(classify_matrix()["files_preview_opened"],
                         ("PASS", "preview", "none"))

    def test_trash_location_refusal_passes(self):
        self.assertEqual(classify_matrix()["trash"],
                         ("PASS", "refused:no_trash_location", "none"))

    def test_a_valid_but_unexpected_outcome_is_wrong_not_passed(self):
        self.assertEqual(classify_matrix()["unexpected"],
                         ("WRONG", "launched", "category_mismatch"))

    def test_a_foreign_line_does_not_become_evidence(self):
        self.assertEqual(classify_matrix()["foreign"],
                         ("SILENT", "-", "no_line_for_tile"))

    def test_a_lookalike_tile_name_never_becomes_this_tiles_evidence(self):
        self.assertEqual(classify_matrix()["near_miss"],
                         ("MISATTRIBUTED", "Mail", "line_belongs_to_Mail"))

    def test_an_outcome_outside_the_vocabulary_is_wrong_not_a_pass(self):
        self.assertEqual(classify_matrix()["not_a_vocabulary_token"],
                         ("WRONG", "refused:", "outcome_not_in_vocabulary"))

    def test_a_malformed_activation_line_is_not_evidence(self):
        self.assertEqual(classify_matrix()["wrong_shape"],
                         ("SILENT", "-", "no_line_for_tile"))


class VerdictTests(unittest.TestCase):
    def verdict(self, rows):
        snippet = "OUT_DIR=$(mktemp -d)\nROWS=("
        snippet += " ".join(sh(row) for row in rows)
        snippet += (")\nwrite_verdict >/dev/null; echo rc=$?; head -1 \"$OUT_DIR/VERDICT\"; "
                    "grep '^TABLE ' \"$OUT_DIR/VERDICT\"\n")
        return _bash(snippet).stdout

    def test_six_passing_rows_are_a_pass(self):
        rows = [f"{index}|{name}|1,1|{EXPECTED[name]}|{EXPECTED[name]}|none|PASS|LINE"
                for index, name in enumerate(TILE_NAMES)]
        out = self.verdict(rows)
        self.assertIn("rc=0", out)
        self.assertIn("VERDICT: PASS tiles=6 pass=6 silent=0", out)

    def test_one_silent_row_fails_the_verdict(self):
        rows = [f"{index}|{name}|1,1|{EXPECTED[name]}|{EXPECTED[name]}|none|PASS|LINE"
                for index, name in enumerate(TILE_NAMES)]
        rows[3] = "3|Photos|1,1|refused:unavailable|-|no_line_for_tile|SILENT|-"
        out = self.verdict(rows)
        self.assertIn("rc=1", out)
        self.assertIn("VERDICT: FAIL tiles=6 pass=5 silent=1", out)
        self.assertIn("TABLE Photos", out)
        self.assertIn("| SILENT", out)

    def test_an_incomplete_table_can_never_pass(self):
        out = self.verdict(["0|Files|1,1|preview|preview|none|PASS|LINE"])
        self.assertIn("rc=1", out)
        self.assertIn("reason=incomplete_run", out)


# ---------------------------------------------------------------------------
# End to end through the stub guest.
# ---------------------------------------------------------------------------
@unittest.skipUnless(BASH, "bash is not installed")
class SimulatedRunTests(unittest.TestCase):
    def test_a_full_run_clicks_each_tile_at_its_computed_centre(self):
        sim = simulation("ok")
        self.assertEqual(sim.result.returncode, 0, sim.result.stdout + sim.result.stderr)
        centres = model_centres(1200, 750)
        clicks = sim.clicks()
        self.assertEqual(len(clicks), 6, clicks)
        self.assertEqual([(c[1], c[2]) for c in clicks],
                         [(str(centres[name][0]), str(centres[name][1])) for name in TILE_NAMES])
        for name in TILE_NAMES:
            self.assertIn(f"TILE {name} index=", sim.result.stdout)
        self.assertIn("VERDICT: PASS tiles=6 pass=6 silent=0", sim.result.stdout)

    def test_a_passing_run_writes_the_table_with_both_columns(self):
        sim = simulation("ok")
        table = sim.table()
        self.assertIn("expected", table.splitlines()[0])
        self.assertIn("actual", table.splitlines()[0])
        self.assertEqual(len(table.splitlines()), 7, table)
        for name in TILE_NAMES:
            row = [line for line in table.splitlines() if line.startswith(name + "\t")]
            self.assertEqual(len(row), 1, name)
            self.assertIn(EXPECTED[name], row[0])
            self.assertIn("PASS", row[0])

    def test_one_silent_tile_fails_the_whole_run(self):
        sim = simulation("silent_photos")
        self.assertEqual(sim.result.returncode, 1, sim.result.stdout + sim.result.stderr)
        photos = [line for line in sim.result.stdout.splitlines()
                  if line.startswith("TILE Photos ")]
        self.assertEqual(len(photos), 1, sim.result.stdout)
        self.assertIn("status=SILENT", photos[0])
        self.assertIn("VERDICT: FAIL tiles=6 pass=5 silent=1", sim.result.stdout)

    def test_a_silent_tile_is_named_in_the_verdict_file(self):
        sim = simulation("silent_photos")
        self.assertIn("TABLE Photos", sim.verdict())
        self.assertIn("| SILENT", sim.verdict())

    def test_another_tiles_line_fails_attribution(self):
        sim = simulation("misattributed")
        self.assertEqual(sim.result.returncode, 1, sim.result.stdout)
        files = [line for line in sim.result.stdout.splitlines()
                 if line.startswith("TILE Files ")]
        self.assertIn("status=MISATTRIBUTED", files[0])
        self.assertIn("actual=Browser", files[0])
        self.assertIn("VERDICT: FAIL tiles=6 pass=5", sim.result.stdout)

    def test_no_window_refuses_before_any_click(self):
        sim = simulation("no_window")
        self.assertEqual(sim.result.returncode, 2, sim.result.stdout + sim.result.stderr)
        self.assertIn("REFUSED:", sim.result.stdout)
        self.assertIn("no click was made", sim.result.stdout)
        self.assertEqual(sim.clicks(), [])
        self.assertTrue((sim.out / "REFUSAL").is_file())

    def test_a_window_at_the_wrong_height_refuses_before_any_click(self):
        sim = simulation("drifted_window")
        self.assertEqual(sim.result.returncode, 2, sim.result.stdout)
        self.assertIn("window_geometry_not_expected", sim.result.stdout)
        self.assertIn("got=1200x800 want=1200x750", sim.result.stdout)
        self.assertEqual(sim.clicks(), [])

    def test_a_display_that_came_back_small_refuses_before_any_click(self):
        sim = simulation("drifted_display")
        self.assertEqual(sim.result.returncode, 2, sim.result.stdout)
        self.assertIn("got=1024x768 want=1920x1080", sim.result.stdout)
        self.assertEqual(sim.clicks(), [])

    def test_an_unreachable_guest_is_a_refusal(self):
        sim = simulation("unreachable")
        self.assertEqual(sim.result.returncode, 2, sim.result.stderr)
        self.assertIn("guest_unreachable", sim.result.stderr + sim.result.stdout)
        self.assertEqual(sim.clicks(), [])


@unittest.skipUnless(BASH, "bash is not installed")
class UsageTests(unittest.TestCase):
    def test_bash_syntax_is_clean(self):
        result = run_bounded([BASH, "-n", str(SCRIPT)], 60, label="bash -n")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_help_documents_every_flag(self):
        header = _source().split("set -euo pipefail", 1)[0]
        for flag in ("--ssh-host", "--ssh-port", "--ssh-key", "--ssh-user", "--out-dir",
                     "--guest-log", "--guest-home", "--display", "--process-name",
                     "--display-width", "--display-height", "--window-width",
                     "--window-height", "--wait-polls", "--poll-sleep", "--dry-run",
                     "--help"):
            self.assertIn(flag, header, flag)

    def test_help_prints_the_usage_and_exits_zero(self):
        result = _run("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--ssh-host", result.stdout)
        self.assertIn("Exit codes:", result.stdout)

    def test_dry_run_needs_no_guest_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "never-created"
            result = _run("--dry-run", "--ssh-host", "203.0.113.1",
                          "--ssh-key", str(Path(tmp) / "missing-key"),
                          "--out-dir", str(out))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(out.exists(), "dry run wrote an evidence directory")
            self.assertIn("DRY-RUN: no SSH connection attempted", result.stdout)

    def test_missing_ssh_host_exits_two_before_connecting(self):
        result = _run("--out-dir", "x")
        self.assertEqual(result.returncode, 2)
        self.assertIn("missing --ssh-host", result.stderr)

    def test_unknown_flag_exits_two(self):
        result = _run("--definitely-not-a-flag")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown argument", result.stderr)

    def test_an_output_directory_holding_a_run_is_refused(self):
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


if __name__ == "__main__":
    unittest.main()
