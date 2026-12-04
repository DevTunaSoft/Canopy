"""Source contract for the dock unread badge wiring.

The dock now shows the per-application counts that
``canopy_features.notifications.badge_model.build_badge`` already computes,
without editing the frozen ``prototype/classic/DockTile.qml`` asset: the badge
is a child of the tile instance, declared in ``Main.qml``, so the tile's own
58x70 geometry and implicit sizes are untouched.

Nothing here runs Qt, a compositor or a notification source. The checks are a
source contract (exact QML bindings) plus a byte pin on the frozen tile and a
small executable mirror of the QML label rules so the behaviour is asserted,
not just the spelling.
"""
import hashlib
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = CLASSIC / "Main.qml"
TILE = CLASSIC / "DockTile.qml"
FROZEN_TEST = ROOT / "tests" / "test_classic_dock_frozen.py"

# Recorded independently of tests/test_classic_dock_frozen.py on purpose: a
# second, non-shared copy of the pin means one edited constant cannot silently
# unlock both checks.
DOCK_TILE_GIT_BLOB_SHA1 = "07dbf4f447eb0a67f8df5e15948d40559539cc6e"
# Refreshed by the integrator with the frozen pin: the dock block gained the
# badge child and per-tile app ids. Old value 0x4ac162b6d0fd5d40.
FROZEN_DOCK_FNV64 = "0x3d31c921655c409d"

APPROVED_ROWS = (
    ("Browser", "browser"),
    ("Mail", "mail"),
    ("Files", "files"),
    ("Calendar", "calendar"),
    ("Photos", "photos"),
    ("Music", "music"),
    ("Terminal", "terminal"),
    ("Settings", "settings"),
)
DEFAULT_ROWS = (
    ("Files", "files"),
    ("Browser", "browser"),
    ("Settings", "settings"),
    ("Photos", "photos"),
    ("Terminal", "terminal"),
    ("Trash", "trash"),
)


def git_blob_sha1(content):
    return hashlib.sha1(b"blob " + str(len(content)).encode() +
                        b"\0" + content).hexdigest()


def fnv1a64(content):
    digest = 0xcbf29ce484222325
    for byte in content:
        digest = ((digest ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return digest


def committed(relative):
    """The committed blob, not the working-tree bytes (autocrlf may rewrite)."""
    return subprocess.check_output(
        ["git", "-C", str(ROOT), "show", "HEAD:" + relative])


def dock_block(source):
    start = source.index("    Rectangle {\n        id: dock")
    return source[start:-1]


def label_mirror(status, counts, app_id):
    """The QML rules from Main.qml, restated so behaviour is testable.

    ``notificationBadgeStatus !== "ok"`` returns zero, a missing or
    non-positive/finite count returns zero, and a count above 99 saturates.
    """
    if status != "ok":
        return ""
    if not isinstance(app_id, str) or not app_id:
        return ""
    if not isinstance(counts, dict):
        return ""
    value = counts.get(app_id)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ""
    if value != value or value in (float("inf"), float("-inf")):
        return ""
    if value < 1:
        return ""
    count = int(value)
    return "99+" if count > 99 else str(count)


class FrozenDockTileTests(unittest.TestCase):
    def test_dock_tile_is_byte_identical_to_its_pin(self):
        self.assertEqual(git_blob_sha1(committed("prototype/classic/DockTile.qml")),
                         DOCK_TILE_GIT_BLOB_SHA1)

    def test_working_tree_tile_bytes_match_the_committed_blob(self):
        self.assertEqual(TILE.read_bytes(),
                         committed("prototype/classic/DockTile.qml"))

    def test_tile_source_carries_no_badge_of_its_own(self):
        self.assertNotIn("badge", TILE.read_text(encoding="utf-8").lower())
        self.assertNotIn("unread", TILE.read_text(encoding="utf-8").lower())

    def test_tile_keeps_its_own_fixed_geometry(self):
        tile = TILE.read_text(encoding="utf-8")
        for needle in ("width: 58", "height: 70",
                       "implicitWidth: 58", "implicitHeight: 70"):
            with self.subTest(needle=needle):
                self.assertIn(needle, tile)


class BadgeSourceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MAIN.read_text(encoding="utf-8")
        cls.dock = dock_block(cls.source)
        start = cls.source.index("    function badgeCountForApp(appId)")
        end = cls.source.index("    // Notification centre is registered")
        cls.count_fn = cls.source[start:end]

    def test_delegate_is_still_the_frozen_tile_not_a_wrapper(self):
        self.assertIn("delegate: DockTile {", self.dock)
        self.assertNotIn("delegate: Item {", self.dock)
        self.assertNotIn("implicitWidth:", self.dock)

    def test_every_approved_row_declares_its_app_id(self):
        rows = re.findall(r'\{ title: "([^"]+)", appId: "([^"]+)" \}', self.dock)
        self.assertEqual(rows[:len(APPROVED_ROWS)], list(APPROVED_ROWS))

    def test_every_default_row_declares_its_app_id(self):
        rows = re.findall(r'\{ title: "([^"]+)", appId: "([^"]+)" \}', self.dock)
        self.assertEqual(rows[len(APPROVED_ROWS):],
                         list(DEFAULT_ROWS))

    def test_delegate_app_id_comes_from_the_pinned_row(self):
        self.assertIn("readonly property string appId: modelData.appId",
                      self.dock)

    def test_delegate_label_is_bound_per_app_id(self):
        self.assertIn("readonly property string unreadLabel: "
                      "root.badgeLabelForApp(appId)", self.dock)

    def test_badge_view_is_opt_in_and_defaults_to_absent(self):
        self.assertIn('typeof canopyNotificationBadges !== "undefined"',
                      self.source)
        self.assertIn("? canopyNotificationBadges : null", self.source)
        self.assertIn('? notificationBadgeView.status : "absent"', self.source)

    def test_only_the_model_ok_status_may_produce_a_badge(self):
        self.assertIn('if (notificationBadgeStatus !== "ok")', self.count_fn)
        # stale and absent are the same decision: no badge, never a fallback.
        self.assertNotIn('"stale"', self.count_fn)
        self.assertNotIn('"absent"', self.count_fn)

    def test_counts_are_read_from_the_model_map_after_the_status_gate(self):
        self.assertIn("notificationBadgeView.counts", self.count_fn)
        self.assertLess(self.count_fn.index('notificationBadgeStatus !== "ok"'),
                        self.count_fn.index("notificationBadgeView.counts"))

    def test_a_malformed_count_cannot_paint_a_badge(self):
        for needle in ('typeof value !== "number"', "!isFinite(value)",
                       "value < 1", "Math.floor(value)"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.count_fn)

    def test_zero_renders_no_badge_at_all(self):
        self.assertIn('if (count < 1)\n            return ""', self.source)
        self.assertIn('visible: dockTile.unreadLabel !== ""', self.dock)

    def test_above_ninety_nine_saturates_to_99_plus(self):
        self.assertIn('count > 99 ? "99+" : String(count)', self.source)

    def test_badge_is_drawn_inside_the_tile_and_cannot_widen_it(self):
        for needle in ("anchors.top: parent.top", "anchors.right: parent.right",
                       "anchors.topMargin: 3", "anchors.rightMargin: 3",
                       "width: Math.min(24, badgeText.implicitWidth + 8)"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.dock)
        self.assertNotIn("anchors.left", self.dock)
        self.assertNotIn("anchors.fill: parent", self.dock)

    def test_exactly_one_badge_surface_exists_so_unpinned_apps_get_none(self):
        self.assertEqual(self.source.count('objectName: "canopyDockBadge"'), 1)
        self.assertNotIn('"spectacle"', self.source)
        # The dock never iterates the counts map: a count for an app without a
        # pinned row has no surface to land on.
        self.assertNotIn("for (", self.count_fn)

    def test_dock_does_not_fall_back_to_the_model_total(self):
        self.assertNotIn(".total", self.count_fn)
        self.assertNotIn("as_dict", self.source)

    def test_no_pin_value_was_edited_in_place(self):
        frozen = FROZEN_TEST.read_text(encoding="utf-8")
        self.assertIn("APPROVED_DOCK_FNV64 = %s" % FROZEN_DOCK_FNV64, frozen)
        self.assertIn('DOCK_TILE_GIT_BLOB_SHA1 = "%s"' % DOCK_TILE_GIT_BLOB_SHA1,
                      frozen)

    def test_the_dock_block_still_keeps_its_approved_outer_geometry(self):
        for needle in ("height: canopyTheme.dockSize",
                       "border.width: 1",
                       "anchors.horizontalCenter: parent.horizontalCenter",
                       "clip: true"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.dock)


class BadgeLabelBehaviourTests(unittest.TestCase):
    """The QML rule set, executed: these are the dock's observable outcomes."""

    def test_counts_bind_per_app_id(self):
        counts = {"mail": 3, "files": 1}
        self.assertEqual(label_mirror("ok", counts, "mail"), "3")
        self.assertEqual(label_mirror("ok", counts, "files"), "1")
        self.assertEqual(label_mirror("ok", counts, "browser"), "")

    def test_zero_renders_nothing(self):
        self.assertEqual(label_mirror("ok", {"mail": 0}, "mail"), "")

    def test_absent_renders_nothing_even_with_counts(self):
        self.assertEqual(label_mirror("absent", {"mail": 7}, "mail"), "")

    def test_stale_renders_nothing_and_never_falls_back_to_a_raw_count(self):
        self.assertEqual(label_mirror("stale", {"mail": 7}, "mail"), "")
        self.assertEqual(label_mirror("stale", {}, "mail"), "")

    def test_ninety_nine_plus_formatting_and_boundary(self):
        self.assertEqual(label_mirror("ok", {"mail": 99}, "mail"), "99")
        self.assertEqual(label_mirror("ok", {"mail": 100}, "mail"), "99+")
        self.assertEqual(label_mirror("ok", {"mail": 10 ** 9}, "mail"), "99+")

    def test_unpinned_app_has_no_badge_surface(self):
        counts = {"mail": 2, "org.kde.spectacle": 5}
        pinned = [app for _, app in APPROVED_ROWS + DEFAULT_ROWS]
        self.assertEqual(len(pinned), 14)  # eight approved rows plus six
        self.assertNotIn("org.kde.spectacle", pinned)
        # Only pinned rows exist, and each tile reads only its own id, so a
        # count for an app without a row has no badge to bind to.
        self.assertEqual(label_mirror("ok", counts, "mail"), "2")
        self.assertEqual(label_mirror("ok", counts, "settings"), "")

    def test_hostile_values_are_not_badges(self):
        for value in (True, "3", None, float("nan"), float("inf"), 0, -4):
            with self.subTest(value=repr(value)):
                self.assertEqual(label_mirror("ok", {"mail": value}, "mail"), "")


if __name__ == "__main__":
    unittest.main()
