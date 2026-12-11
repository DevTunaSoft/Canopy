"""Contract test: the compiled shell publishes the dock's badge view.

PR #971 wires the Classic dock to a host-injected ``canopyNotificationBadges``
view: one ``status`` plus ``counts`` keyed by dock app id, built by the
Python/Rust badge projection (``canopy_features.notifications.badge_model``).
Nothing registered that context property, so the dock's ``typeof`` guard fell
through to ``"absent"`` in every compiled run and no badge could ever paint.

These are source-contract assertions only. They do not compile C++, start a QML
engine, open a window or read a notification. In particular they cannot prove
that Qt converts the seeded ``QVariantMap`` into the JS object the dock reads;
that needs a compiled run on a host with Qt.
"""
import re
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest child took 0.50 s, the median child
# 0.22 s.  The bound is six times the median, never less than twice the
# slowest observation, rounded up to a 30 s multiple; the per-site table is
# pinned in tests/test_c100_subprocess_bounds.py (MEASUREMENTS).
CHILD_TIMEOUT_SECONDS = 30

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_CPP = (CLASSIC / "main.cpp").read_text(encoding="utf-8")
MAIN_QML = (CLASSIC / "Main.qml").read_text(encoding="utf-8")

PROPERTY = "canopyNotificationBadges"
# The dock's own read guard (prototype/classic/Main.qml, PR #971), verbatim.
CONSUMER_GUARD, FRAMING_REVIEW = (
    'typeof canopyNotificationBadges !== "undefined"',
    "canopyIconFramingReview",
)

REGISTRATION = re.compile(
    r'engine\.rootContext\(\)->setContextProperty\(\s*'
    r'QStringLiteral\("canopyNotificationBadges"\),\s*'
    r'(?P<value>[^;]+)\);')


def _offset(source, needle, start=0):
    """Character offset of ``needle``, failing loudly instead of -1 creeping."""
    found = source.find(needle, start)
    if found < 0:
        raise AssertionError("missing from main.cpp: %r" % needle)
    return found


def _line(source, needle):
    return source.count("\n", 0, _offset(source, needle)) + 1


class BadgeContextPropertyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.match = REGISTRATION.search(MAIN_CPP)

    def test_property_is_registered_exactly_once(self):
        self.assertEqual(MAIN_CPP.count("canopyNotificationBadges"), 1)
        self.assertEqual(len(REGISTRATION.findall(MAIN_CPP)), 1)
        self.assertIsNotNone(
            self.match,
            "canopyNotificationBadges must be registered on the root context "
            "with its QVariantMap value inline")

    def test_initial_view_is_absent_with_an_empty_counts_map(self):
        declaration, registration = (
            _offset(MAIN_CPP, "QVariantMap notificationBadges;"),
            _offset(MAIN_CPP, "canopyNotificationBadges"),
        )
        block = MAIN_CPP[declaration:registration]
        self.assertLess(declaration, registration)
        # Exactly two keys, in order: status, then counts.
        self.assertEqual(
            re.findall(r'notificationBadges\.insert\(QStringLiteral\("([a-z_]+)"\)',
                       block),
            ["status", "counts"])
        self.assertIn(
            'notificationBadges.insert(QStringLiteral("status"), '
            'QStringLiteral("absent"));',
            block)
        # Absent means absent: an empty map, never a guessed or defaulted count.
        self.assertIn(
            'notificationBadges.insert(QStringLiteral("counts"), QVariantMap());',
            block)
        self.assertNotRegex(block, r'"counts"\)\s*,\s*[0-9]')
        self.assertNotIn("insert(QStringLiteral(\"count\")", block)

    def test_registration_hands_the_seeded_view_to_the_engine(self):
        self.assertIsNotNone(self.match)
        self.assertIn("QVariant::fromValue(notificationBadges)",
                      self.match.group("value").replace("\n", " "))
        # Published before the QML root loads, so the first binding sees it.
        registration, load = (
            _offset(MAIN_CPP, "canopyNotificationBadges"),
            _offset(MAIN_CPP, "engine.load(QUrl("),
        )
        self.assertLess(registration, load)
        self.assertIn('qrc:/Canopy/Classic/Main.qml', MAIN_CPP[load:load + 200])

    def test_name_matches_the_one_the_dock_reads_exactly(self):
        self.assertEqual(
            re.search(r"typeof (\w+)", CONSUMER_GUARD).group(1), PROPERTY)
        self.assertIn(PROPERTY, CONSUMER_GUARD)
        # Any canopy-prefixed badge identifier in QML must be this exact
        # spelling; a typo in either file would land here once PR #971's QML is
        # present, and today it catches a near-miss in the trunk QML.
        qml_names = set(re.findall(r"\bcanopy[A-Za-z]*[Bb]adge[A-Za-z]*\b",
                                   MAIN_QML))
        self.assertTrue(qml_names <= {PROPERTY}, qml_names)
        if PROPERTY in MAIN_QML:
            self.assertEqual(MAIN_QML.count(CONSUMER_GUARD), 1)
        else:
            # The dock consumer is still in open PR #971; the C++ side must
            # already use the name that guard will read.
            self.assertNotIn("canopyNotificationBadgeView", MAIN_QML)

    def test_registration_shares_the_setup_path_with_framing_review(self):
        main_start, framing, badge = (
            _offset(MAIN_CPP, "\nint main("),
            _offset(MAIN_CPP, 'QStringLiteral("canopyIconFramingReview")'),
            _offset(MAIN_CPP, "canopyNotificationBadges"),
        )
        self.assertGreater(framing, main_start)
        self.assertGreater(badge, main_start)
        # No top-level function boundary between them: both live in main().
        self.assertNotIn("\n}\n", MAIN_CPP[main_start:badge])
        # Same engine, same root context, a few lines apart in the same block.
        self.assertLessEqual(_line(MAIN_CPP, "canopyNotificationBadges")
                             - _line(MAIN_CPP, FRAMING_REVIEW), 80)
        # Same receiver, root context, as the framing-review property.
        self.assertIn(
            'engine.rootContext()->setContextProperty(\n        '
            'QStringLiteral("canopyIconFramingReview")', MAIN_CPP)

    def test_cpp_counts_nothing_and_reads_no_notification_state(self):
        registration = _offset(MAIN_CPP, "canopyNotificationBadges")
        block = MAIN_CPP[registration:registration + 200]
        for forbidden in ("for (", "while (", "QTimer", "notificationSource.",
                          "snapshot(", "counts[", "++"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, block)


class QmlUntouchedTests(unittest.TestCase):
    def test_no_qml_file_defines_or_mutates_the_view(self):
        qml_files = sorted(CLASSIC.glob("*.qml"))
        self.assertTrue(qml_files)
        for path in qml_files:
            text = path.read_text(encoding="utf-8")
            with self.subTest(qml=path.name):
                self.assertNotIn("property var %s" % PROPERTY, text)
                self.assertNotIn("%s =" % PROPERTY, text)
                self.assertNotIn("setContextProperty", text)

    def test_working_tree_has_no_qml_changes(self):
        try:
            probe = run_required(
                ["git", "-C", str(ROOT), "rev-parse", "--is-inside-work-tree"],
                CHILD_TIMEOUT_SECONDS, label="git rev-parse --is-inside-work-tree")
        except OSError:
            self.skipTest("no git metadata in this checkout")
        if probe.returncode != 0:
            self.skipTest("no git metadata in this checkout")
        self.assertEqual(probe.stdout.strip(), "true")
        status = run_required(
            ["git", "-C", str(ROOT), "status", "--porcelain", "--", "*.qml"],
            CHILD_TIMEOUT_SECONDS, label="git status --porcelain -- *.qml")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertEqual(status.stdout.strip(), "",
                         "this change must not touch any QML file")


if __name__ == "__main__":
    unittest.main()
