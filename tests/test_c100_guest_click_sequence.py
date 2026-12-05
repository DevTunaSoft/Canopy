"""Contract and behaviour tests for tools/qa/guest_click_sequence.sh.

The script turns the dock into an acceptance check whose pass condition is a
log line attributable to the tile that was clicked. These tests hold that
promise down without a display, a guest, SSH or a VM:

* source contracts: the SSH shape, the no-kill/no-VM rules, the closed
  vocabulary and the surface each evidence line is drawn on;
* modes: the approved eight-tile dock and the six-tile dock are both read out
  of Main.qml, compared with the script's own copies, and a disagreement must
  refuse the run before a click;
* geometry: the constants are read out of Theme.qml, DockTile.qml and Main.qml,
  and the computed centres for both docks are compared with an independent
  model of the QML layout;
* classification: two claims per row. ``expected`` is the table's contract,
  ``measured`` is what the product logged. A mismatch is DIFF and carries both
  values; silence is SILENT; another tile's line is MISATTRIBUTED; a line two
  tiles both claim is AMBIGUOUS;
* verdict: rows are aggregated directly, so PASS only survives when every tile
  measured its expected category;
* end to end: a stub ``ssh`` on PATH simulates the guest, records every click
  and grows a log per click. Approved mode is the shipping configuration and
  is covered with a fixed product, a stale table row and a silent tile.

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

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "qa" / "guest_click_sequence.sh"
DOC = ROOT / "docs" / "GUEST_CLICK_SEQUENCE.md"
CLASSIC = ROOT / "prototype" / "classic"
BASH = shutil.which("bash") or "bash"
HAS_BASH = shutil.which("bash") is not None

# The two docks, in the order Main.qml draws them.
APPROVED_TILES = ("Browser", "Mail", "Files", "Calendar", "Photos", "Music",
                  "Terminal", "Settings")
SIX_TILES = ("Files", "Browser", "Settings", "Photos", "Terminal", "Trash")

BASE_VOCABULARY = ("panel", "launch", "focus", "preview")
SURFACES = ("footer", "dock_card", "dock", "overlay", "preview", "gio")

# The contract: what each tile owes, independent of which dock it is drawn in.
# A refusal appears here only where it is the honest answer - Mail, Calendar,
# Photos and Music have no installed app on the shipping guest, and Trash is
# the six-tile demo's backendless tile.
CONTRACT = {
    "Browser": "launch",
    "Mail": "refused:no_app",
    "Files": "preview",
    "Calendar": "refused:no_app",
    "Photos": "refused:no_app",
    "Music": "refused:no_app",
    "Terminal": "launch",
    "Settings": "panel",
    "Trash": "refused:unknown_action",
}

# What this trunk's bridges actually write, one line per tile, as measured on
# the guest before the approved dock grew its own table. These are witnesses
# for attribution and the "today" stub - not the contract.
MEASURED = {
    "Files": 'CANOPY_FILES_DOCK_INTENT_REFUSED "REJECT"',
    "Browser": 'CANOPY_BROWSER_DOCK_INTENT_REFUSED "REJECT"',
    "Mail": 'CANOPY_MAIL_DOCK_INTENT_REFUSED "REJECT"',
    "Calendar": 'CANOPY_APP_LAUNCH_UNAVAILABLE: "Calendar"',
    "Photos": 'CANOPY_APP_LAUNCH_UNAVAILABLE: "Photos"',
    "Music": 'CANOPY_INTENT_DOCK_REFUSED "Music" REJECT',
    "Terminal": "CANOPY_TERMINAL_DOCK_LAUNCH_REQUESTED",
    "Settings": "CANOPY_SETTINGS_DOCK_PANEL_OPENED",
    "Trash": "CANOPY_APP_LAUNCH_REJECTED: unknown dock action",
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


def _simple_array(name):
    """A one-line array: NAME=(a b c)."""
    match = re.search(rf"^{re.escape(name)}=\(([^)\n]*)\)$", _source(), re.M)
    if not match:
        raise AssertionError(f"array not found: {name}")
    return tuple(match.group(1).split())


def table_rows(text):
    rows = []
    for line in text.splitlines():
        match = re.match(r'\s*"([^|"]+)\|([^"]+)",?\s*$', line)
        if match:
            rows.append((match.group(1), match.group(2)))
    return rows


def sh(text):
    return "'" + text.replace("'", "'\\''") + "'"


def _bash(snippet, cwd=None):
    quoted = sh(str(SCRIPT))
    body = f"source {quoted}\nset +e\n{snippet}"
    return subprocess.run([BASH, "-c", body], capture_output=True, text=True,
                          cwd=str(cwd) if cwd else None, timeout=120)


def _run(*args, cwd=None, env=None, timeout=180):
    return subprocess.run([BASH, str(SCRIPT), *args], capture_output=True,
                          text=True, cwd=str(cwd) if cwd else None,
                          timeout=timeout, env=env)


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


def model_centres(width, height, tiles=SIX_TILES, qml=None):
    qml = qml or qml_geometry()
    count = len(tiles)
    row = count * qml["DOCK_TILE_WIDTH"] + (count - 1) * qml["DOCK_SPACING"]
    y = height - qml["DOCK_BOTTOM_MARGIN"] - qml["DOCK_SIZE"] // 2
    xs = []
    for index in range(count):
        exact = ((width - row) / 2 + qml["DOCK_TILE_WIDTH"] / 2
                 + index * (qml["DOCK_TILE_WIDTH"] + qml["DOCK_SPACING"]))
        xs.append(math.floor(exact + 0.5))
    return {name: (xs[index], y) for index, name in enumerate(tiles)}


def model_dock(width, tiles=SIX_TILES, height=750, qml=None):
    qml = qml or qml_geometry()
    count = len(tiles)
    row = count * qml["DOCK_TILE_WIDTH"] + (count - 1) * qml["DOCK_SPACING"]
    dock = min(width - qml["DOCK_EDGE_INSET"], row + 2 * qml["DOCK_PADDING"])
    return {"x": (width - dock) // 2,
            "y": height - qml["DOCK_BOTTOM_MARGIN"] - qml["DOCK_SIZE"],
            "w": dock,
            "row": row}


def qml_dock_tiles(mode, main_text=None):
    """The same derivation the script does, independently, from Main.qml."""
    text = main_text if main_text is not None else (CLASSIC / "Main.qml").read_text(encoding="utf-8")
    start = text.index("model: canopyApprovedMode")
    block = text[start:text.index("delegate: DockTile", start)]
    approved, _, six = block.partition("\n                    : [")
    chosen = approved if mode == "approved" else six
    return tuple(re.findall(r'title: "([A-Za-z]+)"', chosen))


def centres_from_output(text):
    found = {}
    for line in text.splitlines():
        match = re.match(r"CLICKTARGET (\w+) index=(\d+) centre=(\d+),(\d+) expected=(\S+)",
                         line)
        if match:
            found[match.group(1)] = (int(match.group(3)), int(match.group(4)))
    return found


def expectations_from_output(text):
    found = {}
    for line in text.splitlines():
        match = re.match(r"CLICKTARGET (\w+) index=\d+ centre=\d+,\d+ expected=(\S+)",
                         line)
        if match:
            found[match.group(1)] = match.group(2)
    return found


@functools.lru_cache(maxsize=None)
def dry_run(*args):
    return _run("--dry-run", *args)


@functools.lru_cache(maxsize=None)
def classify_matrix(mode="approved"):
    """One bash call for every classification case."""
    cases = (
        ("files_today", "Files", MEASURED["Files"]),
        ("files_preview", "Files", "CANOPY_FILES_DOCK_PREVIEW_TOGGLED"),
        ("empty", "Files", ""),
        ("browser_line_as_files", "Files", MEASURED["Browser"]),
        ("mail_ok", "Mail", MEASURED["Mail"]),
        ("mail_line_as_music", "Music", MEASURED["Mail"]),
        ("music_line_as_mail", "Mail", MEASURED["Music"]),
        ("mail_launch", "Mail", "CANOPY_MAIL_DOCK_LAUNCH_REQUESTED"),
        ("settings", "Settings",
         "CLASSIC_OVERLAY_EVENT open overlay=settings target= rank= 4\n"
         "CANOPY_SETTINGS_DOCK_PANEL_OPENED"),
        ("calendar", "Calendar",
         'CANOPY_APP_LAUNCH_UNAVAILABLE: "Calendar"\n'
         'CANOPY_REMAINING_DOCK_LAUNCH_REFUSED "Calendar"'),
        ("photos", "Photos",
         'CANOPY_APP_LAUNCH_UNAVAILABLE: "Photos"\n'
         'CANOPY_REMAINING_DOCK_LAUNCH_REFUSED "Photos"'),
        ("music", "Music", MEASURED["Music"]),
        ("terminal", "Terminal", MEASURED["Terminal"]),
        ("terminal_unavailable", "Terminal",
         "CANOPY_TERMINAL_DOCK_UNAVAILABLE: no terminal binary in the fixed table"),
        ("trash", "Trash", "CANOPY_APP_LAUNCH_REJECTED: unknown dock action"),
        ("shared_line_as_settings", "Settings",
         "CANOPY_REMAINING_DOCK_REJECTED: unknown action"),
        ("foreign", "Photos", "CLASSIC_OVERLAY_EVENT open overlay=launcher target= rank= 1"),
        ("near_miss", "Photos", 'CANOPY_APP_LAUNCH_UNAVAILABLE: "Mail"'),
    )
    six_only = {"trash"}
    snippet = "use_mode approved\n"
    for key, tile, slice_text in cases:
        if key in six_only:
            continue
        snippet += (f"classify_tile {tile} {sh(slice_text)}\n"
                    f"printf '%s|%s|%s|%s|%s\\n' {key} \"$TILE_STATUS\" "
                    f"\"$TILE_MEASURED\" \"$TILE_SURFACE\" \"$TILE_REASON\"\n")
    snippet += "use_mode six\n"
    for key, tile, slice_text in cases:
        if key not in six_only:
            continue
        snippet += (f"classify_tile {tile} {sh(slice_text)}\n"
                    f"printf '%s|%s|%s|%s|%s\\n' {key} \"$TILE_STATUS\" "
                    f"\"$TILE_MEASURED\" \"$TILE_SURFACE\" \"$TILE_REASON\"\n")
    result = _bash(snippet)
    matrix = {}
    for line in result.stdout.splitlines():
        parts = line.split("|")
        if len(parts) == 5:
            matrix[parts[0]] = tuple(parts[1:])
    return matrix


@functools.lru_cache(maxsize=None)
def attribution_matrix(mode="approved"):
    """Every measured line, and which tiles claim it, in one call."""
    tiles = APPROVED_TILES if mode == "approved" else SIX_TILES
    snippet = f"use_mode {mode}\n"
    snippet += ("hits() { owner=$1; line=$2; found=''; "
                "for t in " + " ".join(tiles) + "; do "
                "tile_category_matches \"$t\" \"$line\" && found=\"$found,$t\"; done; "
                "printf '%s|%s\\n' \"$owner\" \"${found#,}\"; }\n")
    for owner, line in MEASURED.items():
        if owner in tiles:
            snippet += f"hits {owner} {sh(line)}\n"
    matrix = {}
    for line in _bash(snippet).stdout.splitlines():
        owner, _, hits = line.partition("|")
        matrix[owner] = [hit for hit in hits.split(",") if hit]
    return matrix


@functools.lru_cache(maxsize=None)
def marker_rows(mode="approved"):
    tiles = APPROVED_TILES if mode == "approved" else SIX_TILES
    snippet = f"use_mode {mode}\n"
    snippet += ("for t in " + " ".join(tiles) + "; do "
                "markers_for \"$t\" | while IFS='|' read -r c s p; do "
                "printf '%s|%s|%s\\n' \"$t\" \"$c\" \"$s\"; done; done\n")
    rows = []
    for line in _bash(snippet).stdout.splitlines():
        tile, _, rest = line.partition("|")
        category, _, surface = rest.partition("|")
        if tile and category:
            rows.append((tile, category, surface))
    return rows


# ---------------------------------------------------------------------------
# Guest simulator. It answers only the verbs the script uses; any other verb is
# a hard error so a run that wanders outside the contract is visible. The tile
# it answers for is the Nth name in STUB_TILES, i.e. the click order the script
# actually used, so a wrong centre or a wrong order answers for the wrong tile.
# ---------------------------------------------------------------------------
STUB_SSH = r'''#!/usr/bin/env bash
set -uo pipefail
root=${STUB_ROOT:?}
mode=${STUB_MODE:-fixed}
tiles=${STUB_TILES:?}
silent=${STUB_SILENT:-}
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

line_for() { # tile
    case "$1" in
        Files)
            if [ "$mode" = today ]; then
                printf '%s\n' 'CANOPY_FILES_DOCK_INTENT_REFUSED "REJECT"'
            else
                printf '%s\n' 'CANOPY_FILES_DOCK_PREVIEW_TOGGLED'
            fi ;;
        Browser)
            if [ "$mode" = today ]; then
                printf '%s\n' 'CANOPY_BROWSER_DOCK_INTENT_REFUSED "REJECT"'
            else
                printf '%s\n' 'CANOPY_BROWSER_DOCK_LAUNCH_REQUESTED'
            fi ;;
        Mail)
            if [ "$mode" = misattributed ]; then
                printf '%s\n' 'CANOPY_INTENT_DOCK_REFUSED "Music" REJECT'
            elif [ "$mode" = stale ]; then
                printf '%s\n' 'CANOPY_MAIL_DOCK_LAUNCH_REQUESTED'
            else
                printf '%s\n' 'CANOPY_MAIL_DOCK_INTENT_REFUSED "REJECT"'
            fi ;;
        Calendar)
            printf '%s\n' 'CANOPY_APP_LAUNCH_UNAVAILABLE: "Calendar"'
            printf '%s\n' 'CANOPY_REMAINING_DOCK_LAUNCH_REFUSED "Calendar"' ;;
        Photos)
            printf '%s\n' 'CANOPY_APP_LAUNCH_UNAVAILABLE: "Photos"'
            printf '%s\n' 'CANOPY_REMAINING_DOCK_LAUNCH_REFUSED "Photos"' ;;
        Music)
            printf '%s\n' 'CANOPY_INTENT_DOCK_REFUSED "Music" REJECT' ;;
        Terminal)
            printf '%s\n' 'CANOPY_APP_LAUNCH_REQUESTED: "Terminal"'
            printf '%s\n' 'CANOPY_TERMINAL_DOCK_LAUNCH_REQUESTED' ;;
        Settings)
            printf '%s\n' 'CLASSIC_OVERLAY_EVENT open overlay=settings target= rank= 4'
            printf '%s\n' 'CANOPY_SETTINGS_DOCK_PANEL_OPENED' ;;
        Trash)
            printf '%s\n' 'CANOPY_APP_LAUNCH_REJECTED: unknown dock action' ;;
        *) printf 'stub: unknown tile %s\n' "$1" >&2; return 9 ;;
    esac
}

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
        tile=$(printf '%s\n' "$tiles" | awk -v i="$((n + 1))" '{ print $i }')
        emit=1
        [ "$mode" = silent ] && [ "$tile" = "$silent" ] && emit=0
        if [ "$emit" = 1 ]; then
            line_for "$tile" >>"$root/log" || exit 9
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
    def __init__(self, mode, dock="approved", silent=None):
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
        env["STUB_TILES"] = " ".join(APPROVED_TILES if dock == "approved" else SIX_TILES)
        if silent:
            env["STUB_SILENT"] = silent
        # A full run is fourteen stub-ssh round trips; on a loaded Windows host
        # that is minutes, not seconds, so this cap is generous on purpose. It
        # guards against a hang, it does not time the harness.
        self.result = _run("--ssh-host", "127.0.0.1", "--ssh-key", self.key.as_posix(),
                           "--out-dir", self.out.as_posix(), "--mode", dock,
                           "--wait-polls", "2", "--poll-sleep", "0",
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
def simulation(mode, dock="approved", silent=None):
    """One stub-guest run per mode, shared by the tests that read it."""
    return GuestSimulation(mode, dock, silent)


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
        self.assertNotRegex(code, r"(?<![-\w])kill\s")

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

    def test_the_two_claims_are_separate_columns(self):
        """A row must carry the table's claim and the product's answer."""
        verdict = _function("write_verdict")
        self.assertIn("expected=%s measured=%s", verdict)
        self.assertIn("expected\\tmeasured", _function("write_table"))

    def test_the_table_is_never_rewritten_from_the_measurement(self):
        """DIFF is a status; the expected column never becomes the measurement."""
        classify = _function("classify_tile")
        self.assertIn("TILE_STATUS=DIFF", classify)
        self.assertIn('expected_of "$tile"', classify,
                      "the verdict must be taken against the table, not the measurement")
        self.assertNotRegex(classify, r"CONTRACTS\[[0-9]+\]=")
        self.assertNotRegex(classify, r"EXPECTED=\$TILE_MEASURED|TILE_MEASURED=\$EXPECTED")

    def test_the_run_derives_and_cross_checks_the_tile_list_exactly_once(self):
        body = _function("load_tile_table")
        self.assertIn("tiles_in_repeater", body)
        self.assertIn("tile_table_mismatch", body)
        self.assertIn("die ", body)
        self.assertEqual(_code().count('load_tile_table "$MODE"'), 1)

    def test_the_derivation_runs_before_the_first_click(self):
        main = _function("main")
        self.assertLess(main.index('load_tile_table "$MODE"'),
                        main.index("run_tile "))
        self.assertLess(main.index('load_tile_table "$MODE"'),
                        main.index("remote true"))


class TileTableTests(unittest.TestCase):
    def test_the_six_tile_constant_is_the_on_screen_order(self):
        self.assertEqual(_simple_array("SIX_TILE_ORDER"), SIX_TILES)

    def test_the_approved_constant_is_the_on_screen_order(self):
        self.assertEqual(_simple_array("APPROVED_TILE_ORDER"), APPROVED_TILES)

    def test_the_derivation_reads_the_approved_branch(self):
        result = _bash('use_mode approved; tiles_in_repeater approved "$MAIN_QML"')
        self.assertEqual(tuple(result.stdout.split()), APPROVED_TILES)

    def test_the_derivation_reads_the_six_branch(self):
        result = _bash('use_mode six; tiles_in_repeater six "$MAIN_QML"')
        self.assertEqual(tuple(result.stdout.split()), SIX_TILES)

    def test_the_derivation_matches_an_independent_read_of_main_qml(self):
        self.assertEqual(qml_dock_tiles("approved"), APPROVED_TILES)
        self.assertEqual(qml_dock_tiles("six"), SIX_TILES)

    def test_approved_adds_three_names_and_drops_trash(self):
        self.assertEqual(set(APPROVED_TILES) - set(SIX_TILES),
                         {"Mail", "Calendar", "Music"})
        self.assertEqual(set(SIX_TILES) - set(APPROVED_TILES), {"Trash"})

    def test_the_contract_table_is_the_one_the_script_uses(self):
        self.assertEqual(dict(table_rows(_array("CONTRACTS"))), CONTRACT)

    def test_every_tile_in_both_docks_has_a_contract(self):
        for tile in set(APPROVED_TILES) | set(SIX_TILES):
            self.assertIn(tile, CONTRACT, f"{tile} has no expected outcome")

    def test_every_expected_category_is_in_the_closed_vocabulary(self):
        allowed = BASE_VOCABULARY + ("refused",)
        for tile, category in CONTRACT.items():
            self.assertIn(category.split(":")[0], allowed, tile)
            if ":" in category:
                self.assertTrue(category.startswith("refused:"), f"{tile}: {category}")

    def test_marker_categories_never_leave_the_vocabulary(self):
        rows = marker_rows()
        self.assertGreaterEqual(len(rows), len(APPROVED_TILES))
        allowed = BASE_VOCABULARY + ("refused",)
        for tile, category, _surface in rows:
            self.assertIn(category.split(":")[0], allowed, f"{tile}: {category}")
            if ":" in category:
                self.assertTrue(category.startswith("refused:"), f"{tile}: {category}")
                self.assertRegex(category.split(":", 1)[1], r"^[a-z_]+$", category)

    def test_every_marker_names_the_surface_its_line_is_drawn_on(self):
        rows = marker_rows()
        self.assertTrue(rows)
        for tile, _category, surface in rows:
            self.assertIn(surface, SURFACES, f"{tile}: {surface}")
            self.assertNotEqual(surface, "-", f"{tile} has a marker with no surface")

    def test_each_measured_line_attributes_to_exactly_one_tile(self):
        hits = attribution_matrix()
        for owner in APPROVED_TILES:
            self.assertEqual(hits.get(owner), [owner],
                             f"{MEASURED[owner]!r} attributed to {hits.get(owner)}")

    def test_a_mail_footer_line_attributes_to_mail_and_not_music(self):
        """The inconsistency the approved-mode measurement called out."""
        hits = attribution_matrix()
        self.assertEqual(hits["Mail"], ["Mail"])
        self.assertEqual(hits["Music"], ["Music"])
        self.assertNotIn("Mail", hits["Music"])
        self.assertNotIn("Music", hits["Mail"])

    def test_the_same_class_on_two_surfaces_is_still_per_tile(self):
        matrix = classify_matrix()
        self.assertEqual(matrix["mail_ok"][1], "refused:no_app")
        self.assertEqual(matrix["mail_ok"][2], "footer")
        self.assertEqual(matrix["calendar"][1], "refused:no_app")
        self.assertEqual(matrix["terminal_unavailable"][2], "dock_card")

    def test_a_dock_where_the_mail_row_moved_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = (CLASSIC / "Main.qml").read_text(encoding="utf-8")
            drifted = text.replace('{ title: "Mail" },', '{ title: "Podcasts" },')
            self.assertNotEqual(text, drifted)
            (Path(tmp) / "Main.qml").write_text(drifted, encoding="utf-8")
            result = _run("--dry-run", "--mode", "approved", "--qml-dir", tmp)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("tile_table_mismatch", result.stderr)
        self.assertIn("Podcasts", result.stderr)
        self.assertIn("Mail", result.stderr)

    def test_a_constant_that_disagrees_with_the_product_is_reported(self):
        result = _bash("tile_table_mismatch approved Browser Mail Files; echo rc=$?")
        self.assertIn("derived=[Browser Mail Files]", result.stdout)
        self.assertIn("constants=[", result.stdout)
        self.assertIn("rc=1", result.stdout)

    def test_matching_lists_are_reported_as_matching(self):
        result = _bash("tile_table_mismatch six " + " ".join(SIX_TILES) + "; echo rc=$?")
        self.assertEqual(result.stdout.strip(), "rc=0")

    def test_an_empty_derivation_is_a_mismatch(self):
        result = _bash("tile_table_mismatch approved; echo rc=$?")
        self.assertIn("derived=[]", result.stdout)
        self.assertIn("rc=1", result.stdout)

    def test_an_unknown_mode_is_refused_before_anything_is_read(self):
        result = _run("--dry-run", "--mode", "eight")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown mode", result.stderr)


# ---------------------------------------------------------------------------
# Geometry: constants and computed centres, for both docks.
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
                         model_centres(1200, 750, SIX_TILES))

    def test_dry_run_centres_match_for_a_narrower_window(self):
        result = dry_run("--window-width", "900")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(centres_from_output(result.stdout),
                         model_centres(900, 750, SIX_TILES))

    def test_approved_centres_match_the_independent_eight_tile_model(self):
        result = dry_run("--mode", "approved")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(centres_from_output(result.stdout),
                         model_centres(1200, 750, APPROVED_TILES))

    def test_approved_centres_match_for_a_narrower_window(self):
        result = dry_run("--mode", "approved", "--window-width", "900")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(centres_from_output(result.stdout),
                         model_centres(900, 750, APPROVED_TILES))

    def test_the_eight_tile_dock_is_wider_and_its_first_centre_moves_left(self):
        six = model_dock(1200, SIX_TILES)
        eight = model_dock(1200, APPROVED_TILES)
        self.assertEqual(six["row"], 383)
        self.assertEqual(eight["row"], 513)
        self.assertEqual(eight["w"] - six["w"], 130)
        self.assertEqual(six["x"] - eight["x"], 65)
        result = dry_run("--mode", "approved")
        self.assertIn(f"DOCK x={eight['x']} y={eight['y']} w={eight['w']} "
                      f"h={qml_geometry()['DOCK_SIZE']} row={eight['row']}",
                      result.stdout)

    def test_dry_run_prints_the_dock_rectangle_it_used(self):
        result = dry_run()
        rect = model_dock(1200, SIX_TILES)
        qml = qml_geometry()
        self.assertIn(f"DOCK x={rect['x']} y={rect['y']} w={rect['w']} "
                      f"h={qml['DOCK_SIZE']} row={rect['row']}", result.stdout)

    def test_dry_run_names_the_mode_and_the_tile_count(self):
        self.assertIn("mode=approved tiles=8", dry_run("--mode", "approved").stdout)
        self.assertIn("mode=six tiles=6", dry_run().stdout)

    def test_dry_run_prints_the_contract_not_a_measurement(self):
        found = expectations_from_output(dry_run("--mode", "approved").stdout)
        self.assertEqual(found, {tile: CONTRACT[tile] for tile in APPROVED_TILES})
        found_six = expectations_from_output(dry_run().stdout)
        self.assertEqual(found_six, {tile: CONTRACT[tile] for tile in SIX_TILES})

    def test_the_approved_dock_is_clipped_by_a_narrow_window(self):
        rect = model_dock(500, APPROVED_TILES)
        self.assertLess(rect["w"], rect["row"])
        result = _bash("use_mode approved; geometry_fits 500 750; echo rc=$?")
        self.assertIn("dock_tiles_clipped", result.stdout)
        self.assertIn("rc=1", result.stdout)

    def test_the_six_tile_dock_still_fits_the_same_narrow_window(self):
        result = _bash("use_mode six; geometry_fits 500 750; echo rc=$?")
        self.assertIn("rc=0", result.stdout)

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
    def test_a_files_refusal_against_the_preview_contract_is_a_diff(self):
        self.assertEqual(classify_matrix()["files_today"],
                         ("DIFF", "refused:no_app", "footer", "measured_ne_expected"))

    def test_a_files_preview_passes(self):
        self.assertEqual(classify_matrix()["files_preview"],
                         ("PASS", "preview", "preview", "none"))

    def test_no_line_is_silent_and_never_a_pass(self):
        self.assertEqual(classify_matrix()["empty"],
                         ("SILENT", "-", "-", "no_line_for_tile"))

    def test_another_tiles_line_is_misattributed(self):
        self.assertEqual(classify_matrix()["browser_line_as_files"],
                         ("MISATTRIBUTED", "Browser", "footer", "line_belongs_to_Browser"))

    def test_a_mail_footer_line_seen_on_the_music_tile_is_mail_s(self):
        self.assertEqual(classify_matrix()["mail_line_as_music"],
                         ("MISATTRIBUTED", "Mail", "footer", "line_belongs_to_Mail"))

    def test_a_music_footer_line_seen_on_the_mail_tile_is_misattributed(self):
        self.assertEqual(classify_matrix()["music_line_as_mail"],
                         ("MISATTRIBUTED", "Music", "footer", "line_belongs_to_Music"))

    def test_mail_refusing_by_name_passes_at_its_contract(self):
        self.assertEqual(classify_matrix()["mail_ok"],
                         ("PASS", "refused:no_app", "footer", "none"))

    def test_mail_launching_against_a_refusal_contract_is_a_diff(self):
        self.assertEqual(classify_matrix()["mail_launch"],
                         ("DIFF", "launch", "gio", "measured_ne_expected"))

    def test_settings_overlay_line_is_a_panel(self):
        self.assertEqual(classify_matrix()["settings"],
                         ("PASS", "panel", "overlay", "none"))

    def test_calendar_refusal_is_a_no_app_refusal(self):
        self.assertEqual(classify_matrix()["calendar"],
                         ("PASS", "refused:no_app", "footer", "none"))

    def test_photos_prefers_the_unavailable_reason_over_the_bridge_refusal(self):
        self.assertEqual(classify_matrix()["photos"],
                         ("PASS", "refused:no_app", "footer", "none"))

    def test_music_refusal_passes(self):
        self.assertEqual(classify_matrix()["music"],
                         ("PASS", "refused:no_app", "footer", "none"))

    def test_terminal_request_is_a_launch(self):
        self.assertEqual(classify_matrix()["terminal"], ("PASS", "launch", "gio", "none"))

    def test_a_terminal_that_cannot_start_is_a_dock_card_refusal(self):
        self.assertEqual(classify_matrix()["terminal_unavailable"],
                         ("DIFF", "refused:no_app", "dock_card", "measured_ne_expected"))

    def test_trash_unknown_action_is_a_refusal(self):
        self.assertEqual(classify_matrix()["trash"],
                         ("PASS", "refused:unknown_action", "dock", "none"))

    def test_a_line_two_tiles_claim_is_ambiguous_not_guessed(self):
        self.assertEqual(classify_matrix()["shared_line_as_settings"],
                         ("AMBIGUOUS", "Calendar,Photos", "dock",
                          "line_claimed_by_more_than_one_tile"))

    def test_a_foreign_line_does_not_become_evidence(self):
        self.assertEqual(classify_matrix()["foreign"],
                         ("SILENT", "-", "-", "no_line_for_tile"))

    def test_a_near_miss_does_not_match(self):
        """A line for another app is never evidence for the tile clicked.

        Photos is not credited with Mail's unavailability line: it is reported
        as belonging to Mail, which is the tile that would have to answer for
        it.
        """
        self.assertEqual(classify_matrix()["near_miss"],
                         ("MISATTRIBUTED", "Mail", "footer", "line_belongs_to_Mail"))


class VerdictTests(unittest.TestCase):
    def verdict(self, rows, mode="approved"):
        snippet = "OUT_DIR=$(mktemp -d)\n"
        snippet += f"use_mode {mode}\nROWS=("
        snippet += " ".join(sh(row) for row in rows)
        snippet += ")\nwrite_verdict >/dev/null 2>&1; echo rc=$?\ncat \"$OUT_DIR/VERDICT\"\n"
        return _bash(snippet).stdout

    def rows(self, tiles, status="PASS"):
        return [f"{index}|{name}|1,1|{CONTRACT[name]}|{CONTRACT[name]}|footer|none|{status}|LINE"
                for index, name in enumerate(tiles)]

    def test_eight_passing_rows_are_a_pass(self):
        out = self.verdict(self.rows(APPROVED_TILES))
        self.assertIn("rc=0", out)
        self.assertIn("VERDICT: PASS tiles=8 pass=8 diff=0", out)
        self.assertIn("mode=approved", out)

    def test_one_diff_row_fails_and_carries_both_claims(self):
        rows = self.rows(APPROVED_TILES)
        rows[2] = "2|Files|503,680|preview|refused:no_app|footer|measured_ne_expected|DIFF|LINE"
        out = self.verdict(rows)
        self.assertIn("rc=1", out)
        self.assertIn("VERDICT: FAIL tiles=8 pass=7 diff=1", out)
        self.assertIn("DIFF tile=Files expected=preview measured=refused:no_app", out)
        self.assertIn("TABLE Files | 503,680 | preview | refused:no_app | footer | DIFF", out)

    def test_one_silent_row_fails_the_verdict(self):
        rows = self.rows(APPROVED_TILES)
        rows[7] = "7|Settings|828,680|panel|-|-|no_line_for_tile|SILENT|-"
        out = self.verdict(rows)
        self.assertIn("rc=1", out)
        self.assertIn("VERDICT: FAIL tiles=8 pass=7", out)
        self.assertIn("silent=1", out)
        self.assertIn("TABLE Settings", out)
        self.assertIn("| SILENT |", out)

    def test_an_ambiguous_row_is_counted_and_fails(self):
        rows = self.rows(APPROVED_TILES)
        rows[7] = ("7|Settings|828,680|panel|Calendar,Photos|dock|"
                   "line_claimed_by_more_than_one_tile|AMBIGUOUS|LINE")
        out = self.verdict(rows)
        self.assertIn("rc=1", out)
        self.assertIn("ambiguous=1", out)

    def test_an_incomplete_table_can_never_pass(self):
        out = self.verdict(["0|Browser|1,1|launch|launch|gio|none|PASS|LINE"])
        self.assertIn("rc=1", out)
        self.assertIn("reason=incomplete_run", out)

    def test_the_same_rows_aggregate_against_each_mode_s_own_count(self):
        out = self.verdict(self.rows(SIX_TILES), mode="six")
        self.assertIn("VERDICT: PASS tiles=6 pass=6", out)
        self.assertIn("mode=six", out)

    def test_a_six_row_table_is_incomplete_in_approved_mode(self):
        out = self.verdict(self.rows(SIX_TILES), mode="approved")
        self.assertIn("rc=1", out)
        self.assertIn("reason=incomplete_run", out)


# ---------------------------------------------------------------------------
# End to end through the stub guest.
# ---------------------------------------------------------------------------
@unittest.skipUnless(HAS_BASH, "bash is not installed")
class SimulatedRunTests(unittest.TestCase):
    def test_an_approved_run_clicks_all_eight_at_their_computed_centres(self):
        sim = simulation("fixed", "approved")
        self.assertEqual(sim.result.returncode, 0, sim.result.stdout + sim.result.stderr)
        centres = model_centres(1200, 750, APPROVED_TILES)
        clicks = sim.clicks()
        self.assertEqual(len(clicks), 8, clicks)
        self.assertEqual([(c[1], c[2]) for c in clicks],
                         [(str(centres[name][0]), str(centres[name][1]))
                          for name in APPROVED_TILES])
        for name in APPROVED_TILES:
            self.assertIn(f"TILE {name} index=", sim.result.stdout)
        self.assertIn("VERDICT: PASS tiles=8 pass=8", sim.result.stdout)

    def test_an_approved_run_writes_both_claims_for_every_tile(self):
        sim = simulation("fixed", "approved")
        table = sim.table()
        header = table.splitlines()[0].split("\t")
        self.assertIn("expected", header)
        self.assertIn("measured", header)
        self.assertEqual(len(table.splitlines()), 9, table)
        for name in APPROVED_TILES:
            row = [line for line in table.splitlines() if line.startswith(name + "\t")]
            self.assertEqual(len(row), 1, name)
            fields = row[0].split("\t")
            self.assertEqual(fields[2], CONTRACT[name], name)
            self.assertEqual(fields[3], CONTRACT[name], name)
            self.assertIn("PASS", fields)

    def test_a_stale_approved_row_is_reported_as_a_diff_not_rewritten(self):
        """Mail launches now; the table still says no_app. Both survive."""
        sim = simulation("stale", "approved")
        self.assertEqual(sim.result.returncode, 1, sim.result.stdout)
        mail = [line for line in sim.result.stdout.splitlines()
                if line.startswith("TILE Mail ")]
        self.assertEqual(len(mail), 1, sim.result.stdout)
        self.assertIn("expected=refused:no_app", mail[0])
        self.assertIn("measured=launch", mail[0])
        self.assertIn("status=DIFF", mail[0])
        self.assertIn("DIFF tile=Mail expected=refused:no_app measured=launch",
                      sim.verdict())
        self.assertIn("VERDICT: FAIL tiles=8 pass=7 diff=1", sim.result.stdout)

    def test_a_silent_approved_tile_fails_and_is_named(self):
        sim = simulation("silent", "approved", silent="Settings")
        self.assertEqual(sim.result.returncode, 1, sim.result.stdout)
        settings = [line for line in sim.result.stdout.splitlines()
                    if line.startswith("TILE Settings ")]
        self.assertEqual(len(settings), 1, sim.result.stdout)
        self.assertIn("status=SILENT", settings[0])
        self.assertIn("VERDICT: FAIL tiles=8 pass=7 diff=0 silent=1", sim.result.stdout)
        self.assertIn("TABLE Settings", sim.verdict())

    def test_an_approved_mail_line_claimed_by_music_is_misattributed(self):
        """Requirement: attribution stays per tile in the eight-tile dock."""
        sim = simulation("misattributed", "approved")
        self.assertEqual(sim.result.returncode, 1, sim.result.stdout)
        mail = [line for line in sim.result.stdout.splitlines()
                if line.startswith("TILE Mail ")]
        self.assertEqual(len(mail), 1, sim.result.stdout)
        self.assertIn("status=MISATTRIBUTED", mail[0])
        self.assertIn("measured=Music", mail[0])
        self.assertIn("VERDICT: FAIL tiles=8 pass=7", sim.result.stdout)

    def test_todays_six_tile_product_diffs_where_the_contract_moved(self):
        """The six-tile table is not today's outcomes: where they differ, DIFF."""
        sim = simulation("today", "six")
        self.assertEqual(sim.result.returncode, 1, sim.result.stdout)
        files = [line for line in sim.result.stdout.splitlines()
                 if line.startswith("TILE Files ")]
        browser = [line for line in sim.result.stdout.splitlines()
                   if line.startswith("TILE Browser ")]
        for tile in (files[0], browser[0]):
            self.assertIn("measured=refused:no_app", tile)
            self.assertIn("status=DIFF", tile)
        self.assertIn("expected=preview", files[0])
        self.assertIn("expected=launch", browser[0])
        self.assertIn("VERDICT: FAIL tiles=6 pass=4 diff=2", sim.result.stdout)

    def test_the_six_tile_dock_still_passes_when_the_product_matches(self):
        sim = simulation("fixed", "six")
        self.assertEqual(sim.result.returncode, 0, sim.result.stdout + sim.result.stderr)
        centres = model_centres(1200, 750, SIX_TILES)
        self.assertEqual([(c[1], c[2]) for c in sim.clicks()],
                         [(str(centres[name][0]), str(centres[name][1]))
                          for name in SIX_TILES])
        self.assertIn("VERDICT: PASS tiles=6 pass=6", sim.result.stdout)

    def test_no_window_refuses_before_any_click(self):
        sim = simulation("no_window", "approved")
        self.assertEqual(sim.result.returncode, 2, sim.result.stdout + sim.result.stderr)
        self.assertIn("REFUSED:", sim.result.stdout)
        self.assertIn("no click was made", sim.result.stdout)
        self.assertEqual(sim.clicks(), [])
        self.assertTrue((sim.out / "REFUSAL").is_file())

    def test_a_window_at_the_wrong_height_refuses_before_any_click(self):
        sim = simulation("drifted_window", "approved")
        self.assertEqual(sim.result.returncode, 2, sim.result.stdout)
        self.assertIn("window_geometry_not_expected", sim.result.stdout)
        self.assertIn("got=1200x800 want=1200x750", sim.result.stdout)
        self.assertEqual(sim.clicks(), [])

    def test_a_display_that_came_back_small_refuses_before_any_click(self):
        sim = simulation("drifted_display", "approved")
        self.assertEqual(sim.result.returncode, 2, sim.result.stdout)
        self.assertIn("got=1024x768 want=1920x1080", sim.result.stdout)
        self.assertEqual(sim.clicks(), [])

    def test_an_unreachable_guest_is_a_refusal(self):
        sim = simulation("unreachable", "approved")
        self.assertEqual(sim.result.returncode, 2, sim.result.stderr)
        self.assertIn("guest_unreachable", sim.result.stderr + sim.result.stdout)
        self.assertEqual(sim.clicks(), [])


@unittest.skipUnless(HAS_BASH, "bash is not installed")
class UsageTests(unittest.TestCase):
    def test_bash_syntax_is_clean(self):
        result = subprocess.run([BASH, "-n", str(SCRIPT)], capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_help_documents_every_flag(self):
        header = _source().split("set -euo pipefail", 1)[0]
        for flag in ("--ssh-host", "--ssh-port", "--ssh-key", "--ssh-user", "--out-dir",
                     "--guest-log", "--guest-home", "--display", "--process-name",
                     "--display-width", "--display-height", "--window-width",
                     "--window-height", "--wait-polls", "--poll-sleep", "--dry-run",
                     "--mode", "--qml-dir", "--help"):
            self.assertIn(flag, header, flag)

    def test_help_prints_the_flags_and_exits_zero(self):
        result = _run("--help")
        self.assertEqual(result.returncode, 0)
        for flag in ("--ssh-host", "--mode", "--qml-dir", "--dry-run"):
            self.assertIn(flag, result.stdout, flag)
        self.assertIn("Exit codes:", result.stdout)

    def test_dry_run_needs_no_guest_and_writes_nothing(self):
        for mode in ("six", "approved"):
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "never-created"
                result = _run("--dry-run", "--mode", mode,
                              "--ssh-host", "203.0.113.1",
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

    def test_a_mode_without_a_value_exits_two(self):
        result = _run("--dry-run", "--mode")
        self.assertEqual(result.returncode, 2)
        self.assertIn("needs a value", result.stderr)

    def test_an_output_directory_holding_a_run_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "evidence"
            out.mkdir()
            (out / "VERDICT").write_text("VERDICT: FAIL\n", encoding="utf-8")
            key = Path(tmp) / "key"
            key.write_text("not a real key\n", encoding="utf-8")
            result = _run("--ssh-host", "203.0.113.1", "--ssh-key", str(key),
                          "--out-dir", str(out), "--mode", "approved")
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("already holds a run", result.stderr)


if __name__ == "__main__":
    unittest.main()
