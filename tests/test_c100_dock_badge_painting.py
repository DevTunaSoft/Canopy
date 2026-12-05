"""Contract and behaviour tests for the dock's painted unread badge.

The badge chain ended one link short: the host publishes a watched badge
document (``status`` plus ``counts`` keyed by dock app id), the dock has a
frozen tile that knows nothing about badges, and nothing verified that a count
reaches a pixel. ``Main.qml`` now carries that last link as a sibling overlay
above the dock, projected by three pure JavaScript functions.

Two groups of assertions:

* **Source contracts.** The frozen dock block and ``DockTile.qml`` keep their
  pinned digests, the overlay is declared before the dock, reads only the
  watched document, derives its geometry from the dock, and exposes an
  accessible, non-focusable badge.
* **Behaviour.** The shipped projection functions are extracted verbatim from
  ``Main.qml`` and evaluated with a JavaScript engine, the same way
  ``test_classic_menu_click_path.py`` evaluates ``menuPopupSize()``. Without an
  engine those tests skip; the source contracts above still run.

Neither group compiles Qt or opens a window: they cannot prove what a screen
reader says or that the shell paints a given pixel. They prove the projection
the dock binds to is the one described here.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest child took 0.84 s, the median child
# 0.71 s.  The bound is six times the median, never less than twice the
# slowest observation, rounded up to a 30 s multiple; the per-site table is
# pinned in tests/test_c100_subprocess_bounds.py (MEASUREMENTS).
CHILD_TIMEOUT_SECONDS = 30

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_QML = (CLASSIC / "Main.qml").read_text(encoding="utf-8")
DOCK_TILE = CLASSIC / "DockTile.qml"
MANIFEST = CLASSIC / "assets" / "approved" / "manifest.json"

def frozen_pins():
    """The frozen-asset pins, read from the test that owns them.

    Single-sourced on purpose: this file must not declare a second pin table,
    and the pin inventory (tests/test_c100_pin_audit_live.py) fails closed on a
    digest constant that no owner recomputes.
    """
    spec = importlib.util.spec_from_file_location(
        "_canopy_dock_frozen_pins",
        Path(__file__).with_name("test_classic_dock_frozen.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


DOCUMENT = "canopyNotificationBadges"
GUARD = 'typeof canopyNotificationBadges !== "undefined"'
JS_BEGIN = "// CANOPY_DOCK_BADGE_JS_BEGIN"
JS_END = "// CANOPY_DOCK_BADGE_JS_END"
LAYER_START = "    Item {\n        id: dockBadgeLayer"
DOCK_START = "    Rectangle {\n        id: dock"


def dock_block(source=MAIN_QML):
    """The frozen dock slice, exactly as test_classic_dock_frozen.py reads it."""
    return source[source.index(DOCK_START):-1]


def badge_source():
    """The overlay block from its declaration to the frozen dock block."""
    return MAIN_QML[MAIN_QML.index(LAYER_START):MAIN_QML.index(DOCK_START)]


def badge_js():
    """The pure projection functions, verbatim, without the markers."""
    body = MAIN_QML.split(JS_BEGIN, 1)[1].split(JS_END, 1)[0]
    for name in ("dockBadgeLabel", "dockBadgeProjection", "dockBadgeReduce"):
        assert "function %s(" % name in body, name
    return body


def fnv1a64(content):
    digest = 0xcbf29ce484222325
    for byte in content:
        digest = ((digest ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return digest


def git_blob_sha1(content):
    return hashlib.sha1(b"blob " + str(len(content)).encode() +
                        b"\0" + content).hexdigest()


HARNESS = r"""
const chunks = [];
process.stdin.on("data", (chunk) => chunks.push(chunk));
process.stdin.on("end", () => {
  const payload = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  const api = new Function(
    payload.rule +
    "\nreturn { label: dockBadgeLabel, project: dockBadgeProjection, " +
    "reduce: dockBadgeReduce };")();
  const sequences = payload.sequences.map((sequence) => {
    let painted = [];
    return sequence.map((item) => {
      const doc = item.undefined_present ? undefined : item.value;
      const projection = api.project(doc);
      painted = api.reduce(painted, doc);
      return {
        state: projection.state,
        valid: projection.valid,
        painted: painted.map((entry) => [entry.appId, entry.label]),
      };
    });
  });
  process.stdout.write(JSON.stringify({
    sequences: sequences,
    labels: payload.counts.map(api.label),
  }));
});
"""


def engine_path():
    for name in ("node", "nodejs"):
        found = shutil.which(name)
        if found:
            return found
    return None


def run_engine(sequences, counts=()):
    """Fold each document sequence through the shipped functions."""
    engine = engine_path()
    if engine is None:
        raise unittest.SkipTest("no JavaScript engine (node) available")
    payload = {
        "rule": badge_js(),
        "sequences": [[encode(item) for item in sequence] for sequence in sequences],
        "counts": list(counts),
    }
    with tempfile.TemporaryDirectory() as scratch:
        harness = Path(scratch) / "dock_badge_harness.js"
        harness.write_text(HARNESS, encoding="utf-8")
        result = subprocess.run([engine, str(harness)], input=json.dumps(payload),
                                capture_output=True, text=True, timeout=60,
                                check=False)
    if result.returncode != 0:
        raise AssertionError("JS engine failed: " + result.stderr.strip()[:400])
    return json.loads(result.stdout)


MISSING = object()


def encode(item):
    if item is MISSING:
        return {"undefined_present": True}
    return {"value": item}


def ok(counts):
    return {"status": "ok", "counts": counts}


class FrozenAssetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins = frozen_pins()

    def test_dock_block_fingerprint_unchanged(self):
        self.assertTrue(MAIN_QML.endswith("\n}\n"))
        self.assertEqual(fnv1a64(dock_block().encode("ascii")),
                         self.pins.APPROVED_DOCK_FNV64)

    def test_frozen_tile_digest_unchanged(self):
        committed = run_required(
            ["git", "-C", str(ROOT), "show", "HEAD:prototype/classic/DockTile.qml"],
            CHILD_TIMEOUT_SECONDS, label="git show DockTile.qml", text=False).stdout
        self.assertEqual(git_blob_sha1(committed),
                         self.pins.DOCK_TILE_GIT_BLOB_SHA1)
        status = run_required(
            ["git", "-C", str(ROOT), "status", "--porcelain", "--",
             "prototype/classic/DockTile.qml"],
            CHILD_TIMEOUT_SECONDS, label="git status DockTile.qml")
        self.assertEqual(status.returncode, 0, status.stderr)
        changed = status.stdout.strip()
        self.assertEqual(changed, "", "the frozen tile must not change")
        self.assertNotIn("badge", DOCK_TILE.read_text(encoding="utf-8").lower())

    def test_approved_manifest_digest_unchanged(self):
        committed = run_required(
            ["git", "-C", str(ROOT), "show",
             "HEAD:prototype/classic/assets/approved/manifest.json"],
            CHILD_TIMEOUT_SECONDS, label="git show approved manifest",
            text=False).stdout
        self.assertEqual(git_blob_sha1(committed),
                         self.pins.APPROVED_MANIFEST_GIT_BLOB_SHA1)

    def test_dock_five_icon_composition_is_untouched(self):
        # The dock still declares exactly the approved catalogue; the badge
        # layer adds no tile, no title and no repeater inside the dock block.
        block = dock_block()
        self.assertEqual(block.count("DockTile {"), 1)
        self.assertEqual(block.count("Repeater {"), 1)
        self.assertEqual(block.count("model:"), 1)
        self.assertNotIn("badge", block.lower())


class PlacementTests(unittest.TestCase):
    def test_layer_is_declared_before_the_frozen_dock_block(self):
        # Declaring first is what keeps the frozen dock digest byte-identical.
        self.assertLess(MAIN_QML.index(LAYER_START), MAIN_QML.index(DOCK_START))
        self.assertEqual(MAIN_QML.count("id: dockBadgeLayer"), 1)

    def test_layer_paints_above_the_dock_and_below_overlays(self):
        layer = badge_source()
        z = re.search(r"^\s*z:\s*(?P<z>\d+)\s*$", layer, re.MULTILINE)
        self.assertIsNotNone(z, "the overlay must set its own stacking order")
        self.assertEqual(int(z.group("z")), 10)
        self.assertLess(int(z.group("z")), 20)    # LauncherOverlay
        self.assertLess(int(z.group("z")), 101)   # NotificationCenter

    def test_layer_does_not_swallow_pointer_input(self):
        self.assertNotIn("MouseArea", badge_source())
        self.assertNotIn("TapHandler", badge_source())
        self.assertNotIn("DragHandler", badge_source())

    def test_position_is_derived_from_dock_geometry(self):
        layer = badge_source()
        # Dock origin + dock row offset + the dock's own tile offset.
        self.assertIn("dock.x + dockRow.x", layer)
        self.assertIn("dock.y + dockRow.y", layer)
        self.assertIn("badgePill.tile.x", layer)
        self.assertIn("badgePill.tile.y", layer)
        self.assertIn("badgePill.tile.width", layer)
        # And the badge itself is placed only from those derived values.
        self.assertRegex(layer, r"x: badgePill\.tileLeft \+ badgePill\.tileWidth")
        self.assertRegex(layer, r"y: badgePill\.tileTop - height")
        for absolute in (r"^\s*x:\s*\d+\s*$", r"^\s*y:\s*\d+\s*$"):
            self.assertNotRegex(layer, absolute)

    def test_tile_lookup_uses_the_dock_delegates_only(self):
        layer = badge_source()
        self.assertIn("dockRow.children", layer)
        self.assertIn("tile.iconName.toLowerCase() === appId", layer)
        # An app the dock does not draw has no geometry, so it paints nothing.
        self.assertIn("visible: badgePill.tile !== null", layer)
        # No duplicated application list or geometry table.
        self.assertNotIn('"Files"', layer)
        self.assertNotIn('"Browser"', layer)
        self.assertNotIn("58", layer)
        self.assertNotIn("70", layer)


class SingleSourceTests(unittest.TestCase):
    def test_badge_reads_only_the_watched_document(self):
        self.assertEqual(MAIN_QML.count(GUARD), 1)
        self.assertIn("readonly property var badgeDocument: " + GUARD, MAIN_QML)
        layer = badge_source()
        for forbidden in ("canopyNotificationSource", "panelRows",
                          "deliveredCount", "rendered_rows", "notificationModel"):
            self.assertNotIn(forbidden, layer)

    def test_badge_entries_have_exactly_one_writer(self):
        self.assertEqual(MAIN_QML.count("badgeEntries ="), 1)
        self.assertIn("badgeEntries = dockBadgeReduce(badgeEntries, badgeDocument)",
                      MAIN_QML)

    def test_projection_is_pure_javascript(self):
        body = badge_js()
        for forbidden in ("dockRow", "root.", "Qt.", "console", "Date",
                          "Math.random", "Math.round", "setTimeout", "Timer"):
            self.assertNotIn(forbidden, body)

    def test_qml_never_writes_the_host_document(self):
        for name in CLASSIC.glob("*.qml"):
            text = name.read_text(encoding="utf-8")
            with self.subTest(qml=name.name):
                self.assertNotIn("%s =" % DOCUMENT, text)
                self.assertNotIn("setContextProperty", text)


class AccessibilityTests(unittest.TestCase):
    def test_badge_is_announced_with_app_and_count(self):
        layer = badge_source()
        self.assertIn("Accessible.role: Accessible.Notification", layer)
        self.assertRegex(
            layer, r"Accessible\.name: badgePill\.appName \+ \", \"\s*\n\s*\+ badgePill\.modelData\.label \+ \" unread\"")
        self.assertIn("badgePill.tile.iconName", layer)
        self.assertIn('"More than 99 unread notifications"', layer)

    def test_badge_is_never_a_focus_stop(self):
        layer = badge_source()
        self.assertIn("activeFocusOnTab: false", layer)
        for forbidden in ("FocusScope", "Keys.on", "focus: true",
                          "KeyNavigation", "Shortcut"):
            self.assertNotIn(forbidden, layer)

    def test_badge_text_is_hidden_from_the_accessibility_tree(self):
        self.assertIn("Accessible.ignored: true", badge_source())

    def test_no_timer_or_poll_drives_the_badge(self):
        layer = badge_source()
        self.assertNotIn("Timer {", layer)
        self.assertNotIn("while (", layer)
        self.assertNotIn("setInterval", layer)


def steps(*documents):
    """Fold a document sequence; one record per document, painted state included."""
    return run_engine([list(documents)])["sequences"][0]


def step(*documents):
    """The painted record after the last document in the sequence."""
    return steps(*documents)[-1]


class BadgeBehaviourTests(unittest.TestCase):
    """The shipped projection functions, evaluated in a JavaScript engine."""

    def test_ok_document_paints_one_entry_per_nonzero_app(self):
        fold = step(ok({"files": 3, "browser": 1}))
        self.assertEqual(fold["state"], "ok")
        self.assertTrue(fold["valid"])
        self.assertEqual(fold["painted"], [["browser", "1"], ["files", "3"]])

    def test_zero_count_is_hidden_and_never_rendered_as_zero(self):
        fold = step(ok({"files": 0}))
        self.assertEqual(fold["painted"], [])
        self.assertEqual(fold["state"], "ok")

    def test_count_over_99_renders_99_plus(self):
        self.assertEqual(step(ok({"files": 1234}))["painted"], [["files", "99+"]])
        labels = run_engine([], counts=[1, 99, 100, 101, 1000])["labels"]
        self.assertEqual(labels, ["1", "99", "99+", "99+", "99+"])

    def test_badge_label_is_empty_at_zero_and_for_bad_counts(self):
        labels = run_engine([], counts=[0, -1, 1.5, None, "3", True])["labels"]
        self.assertEqual(labels, ["", "", "", "", "", ""])

    def test_absent_document_paints_nothing(self):
        fold = step({"status": "absent", "counts": {}})
        self.assertEqual((fold["state"], fold["valid"], fold["painted"]),
                         ("absent", True, []))

    def test_missing_document_paints_nothing(self):
        for fold in (step(MISSING), step(None)):
            self.assertEqual((fold["state"], fold["valid"], fold["painted"]),
                             ("absent", True, []))

    def test_malformed_document_keeps_the_previous_valid_count(self):
        sequences = [
            steps(ok({"files": 2}), {"status": "ok", "counts": "three"}),
            steps(ok({"files": 2}), {"status": "ok"}),
            steps(ok({"files": 2}), "not a document"),
            steps(ok({"files": 2}), {"status": "weird", "counts": {}}),
        ]
        for fold in sequences:
            self.assertEqual(fold[0]["painted"], [["files", "2"]])
            self.assertEqual(fold[1]["state"], "malformed")
            self.assertFalse(fold[1]["valid"])
            self.assertEqual(fold[1]["painted"], [["files", "2"]])

    def test_absent_document_clears_a_previous_count(self):
        fold = steps(ok({"files": 2}), {"status": "absent", "counts": {}})
        self.assertEqual(fold[0]["painted"], [["files", "2"]])
        self.assertEqual(fold[1]["painted"], [])

    def test_valid_zero_document_removes_that_app(self):
        fold = steps(ok({"files": 2, "browser": 1}),
                     ok({"files": 0, "browser": 4}))
        self.assertEqual(fold[1]["painted"], [["browser", "4"]])

    def test_stale_document_paints_nothing(self):
        fold = step({"status": "stale", "counts": {}})
        self.assertEqual((fold["state"], fold["valid"], fold["painted"]),
                         ("stale", True, []))

    def test_negative_and_fractional_counts_are_malformed(self):
        sequences = [
            steps(ok({"files": 3}), ok({"files": -1})),
            steps(ok({"files": 3}), ok({"files": 2.5})),
            steps(ok({"files": 3}), ok({"files": True})),
        ]
        for fold in sequences:
            self.assertEqual(fold[1]["state"], "malformed")
            self.assertEqual(fold[1]["painted"], [["files", "3"]])

    def test_invalid_application_id_is_malformed(self):
        sequences = [
            steps(ok({"files": 1}), ok({"bad id": 1})),
            steps(ok({"files": 1}), ok({"": 1})),
            steps(ok({"files": 1}), ok({"../escape": 1})),
        ]
        for fold in sequences:
            self.assertEqual(fold[1]["state"], "malformed")
            self.assertEqual(fold[1]["painted"], [["files", "1"]])

    def test_document_counts_are_the_only_counts(self):
        # The projection never adds an application the document did not name,
        # and never invents a number for one it did not list.
        self.assertEqual(step(ok({"terminal": 7}))["painted"], [["terminal", "7"]])

    def test_startup_with_a_malformed_document_paints_nothing(self):
        fold = step({"status": "ok", "counts": [1, 2, 3]})
        self.assertEqual((fold["state"], fold["valid"], fold["painted"]),
                         ("malformed", False, []))


if __name__ == "__main__":
    unittest.main()
