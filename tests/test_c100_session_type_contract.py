"""Source contract: ``tty`` is never a desktop session type.

These are static, deterministic assertions over the compiled reader's source
(``prototype/classic/main.cpp``) and the existing QML fallback. No Qt build, no
compositor, no guest and no runtime claim is made here.

The defect this pins: on an X11 desktop the classic Session row read
``Active · tty`` because ``XDG_SESSION_TYPE`` inherited from an SSH/console
login was accepted as a desktop session type. ``tty`` must be refused, an
unset type must keep a named reason, and the QML must render ``Active`` with
no invented suffix.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN_CPP = ROOT / "prototype" / "classic" / "main.cpp"
QUICK_CONTROLS_QML = ROOT / "prototype" / "classic" / "QuickControlsOverlay.qml"


def _block(source, signature):
    """Return the text between the first ``{`` after ``signature`` and its match."""
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening + 1:index]
    raise AssertionError("unbalanced braces after: " + signature)


class SessionTypeSourceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MAIN_CPP.read_text(encoding="utf-8")
        cls.session = _block(cls.source, "Reading probeSession() const {")

    def test_reads_only_the_two_xdg_environment_keys(self):
        # Precedence source: the compiled path has exactly two inputs, both
        # process environment. XDG_SESSION_TYPE is read before
        # XDG_CURRENT_DESKTOP; neither logind's Type= nor WT_SESSION is read.
        keys = re.findall(
            r'qEnvironmentVariable(?:IsSet)?\("([A-Z0-9_]+)"\)', self.session)
        self.assertEqual(set(keys), {"XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP"})
        type_read = self.session.index(
            'qEnvironmentVariableIsSet("XDG_SESSION_TYPE")')
        desktop_read = self.session.index(
            'qEnvironmentVariableIsSet("XDG_CURRENT_DESKTOP")')
        self.assertLess(type_read, desktop_read,
                        "XDG_SESSION_TYPE must be consulted first")
        for forbidden in ("logind", "WT_SESSION", "/run/systemd",
                          "loginctl", "systemctl"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.session)
        # The desktop name is only a detail, never a type assignment.
        self.assertIn("desktop = candidate;", self.session)
        self.assertNotRegex(self.session, r"sessionType\s*=\s*desktop")

    def test_tty_is_not_in_the_desktop_session_vocabulary(self):
        match = re.search(
            r"desktopSessionTypes\s*=\s*\{(.*?)\};", self.session, re.S)
        self.assertIsNotNone(match, "expected a desktop session type set")
        allowed = match.group(1)
        self.assertNotIn('"tty"', allowed,
                         "tty must not be an allowed desktop session type")
        for token in ("x11", "wayland", "mir", "unspecified"):
            with self.subTest(token=token):
                self.assertIn('"%s"' % token, allowed)

    def test_tty_is_refused_explicitly(self):
        # The literal survives only in the two rejection guards, never as an
        # accepted value or an assignment source.
        self.assertEqual(
            self.session.count('QStringLiteral("tty")'), 2,
            "tty may appear only in the acceptance guard and the reason guard")
        self.assertIn('candidate != QStringLiteral("tty")', self.session)
        self.assertNotRegex(
            self.session, r"\bsessionType\s*=\s*[^;]*tty")
        self.assertNotRegex(
            self.session, r"\bdetailValue\s*=\s*[^;]*tty")

    def test_unset_type_keeps_a_named_reason_instead_of_a_default(self):
        # The reason is seeded before any branch, so an absent, empty or
        # rejected type still carries a closed token.
        seed = 'QString reason = QStringLiteral("session-unset")'
        self.assertIn(seed, self.session)
        self.assertLess(self.session.index(seed),
                        self.session.index("if (haveType)"))
        self.assertIn("reading.reason = reason;", self.session)
        self.assertIn('reason = QStringLiteral("ok");', self.session)
        self.assertIn('reason = QStringLiteral("malformed-content");',
                      self.session)
        # No fallback assignment invents a type when the environment is empty.
        self.assertNotRegex(
            self.session, r"\bsessionType\s*=\s*QStringLiteral")
        self.assertNotIn('QStringLiteral("tty")', seed)

    def test_an_x11_session_is_accepted_and_reported_as_x11(self):
        self.assertIn('QStringLiteral("x11")', self.session)
        self.assertRegex(
            self.session, r"desktopSessionTypes\.contains\(candidate\)")
        self.assertIn("sessionType = candidate;", self.session)
        self.assertIn("reading.detailKind = QStringLiteral(\"session_type\");",
                      self.session)
        self.assertIn("reading.detailValue = sessionType;", self.session)
        # The detail is only attached for a non-empty type.
        self.assertIn("else if (!sessionType.isEmpty())", self.session)

    def test_an_unset_type_reports_active_without_a_detail(self):
        # No early "unavailable" return: the row still says Active, and with
        # no detail kind the QML renders the label alone.
        self.assertNotIn("return unavailable()", self.session)
        self.assertIn('reading.status = QStringLiteral("active");',
                      self.session)
        self.assertIn("reading.reason = reason;", self.session)

    def test_view_exposes_the_session_reason_additively(self):
        backend_start = self.source.index(
            "class QuickControlsHostStatusBackend")
        view = _block(self.source[backend_start:],
                      "Q_INVOKABLE QVariantMap view(const QString &domain) const {")
        self.assertIn('domain == QStringLiteral("session")', view)
        self.assertIn('result.insert(QStringLiteral("reason")', view)
        self.assertIn('QStringLiteral("session-unset")', view)
        self.assertIn('result.insert(QStringLiteral("detail_kind")', view)

    def test_qml_renders_the_label_when_no_type_detail_exists(self):
        qml = QUICK_CONTROLS_QML.read_text(encoding="utf-8")
        observed = _block(qml, "function observedSentence(domain, view) {")
        self.assertIn("return label", observed)
        self.assertNotIn('"tty"', observed,
                         "QML must never gain a tty branch of its own")


if __name__ == "__main__":
    unittest.main()
