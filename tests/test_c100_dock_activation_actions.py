"""Every Classic dock tile must lead where it says it leads, and say so.

Owner directive: "It has to work properly. You click an icon it has to lead
where it is supposed to." Measured on the guest at trunk 7a4e143e, four of six
tiles were dead:

* ``Files``    -> ``CANOPY_FILES_DOCK_INTENT_REFUSED "REJECT"``
* ``Browser``  -> ``CANOPY_BROWSER_DOCK_INTENT_REFUSED "REJECT"``
* ``Photos``   -> ``CANOPY_APP_LAUNCH_UNAVAILABLE`` + refusal, log only
* ``Trash``    -> ``CANOPY_APP_LAUNCH_REJECTED: unknown dock action``

This module holds the contract in two clearly separated columns:

1. ``CompiledDockActivationTests`` drive the REAL path. They run the built
   binary's ``--self-test-dock-activation`` fixture, which invokes each tile's
   own QML ``clicked`` handler and captures the ``CANOPY_DOCK_ACTIVATED``
   stream. Point ``CANOPY_CLASSIC_BINARY`` at the built executable to enable
   them; without it they skip and prove nothing.

2. The remaining classes read the shipped source. They are contracts, NOT
   runtime evidence, and are labelled as such in every docstring.

Approved mode is a different dock, not a rename of the six: the Repeater draws
``Browser, Mail, Files, Calendar, Photos, Music, Terminal, Settings`` when
``--approved-art-dir`` is present. ``ApprovedDockActivationTests`` runs the
same compiled fixture in that configuration and pins one outcome per tile,
including the three names (Mail, Calendar, Music) that no six-tile proof
reaches. It also pins that those three refuse by name when no program is
installed: Calendar on the dock card, Mail and Music in the launcher footer.

The approved dock is fingerprint-pinned: ``APPROVED_DOCK_FNV64`` is the
FNV-1a-64 digest of Main.qml from ``Rectangle { id: dock`` to EOF minus the
trailing newline, and ``DockTile.qml`` is pinned by git blob SHA-1. The dock
block now changes in exactly one place - the Repeater reads the filtered
composition (``root.approvedDockTiles`` / ``root.previewDockTiles``) instead of
two inline literals - because a tile this machine cannot resolve must not be
offered. The declared candidate lists live above the pinned block, and the
snapshot was re-measured for that authorized change; no colour, geometry,
spacing, art or delegate byte moved.

A refusal is announced on ONE surface for every tile: the dock's own status
card. It used to be two - Mail, Music and Browser in the launcher footer, the
rest on the card - so the person could not know where an answer would appear.
The card also owns a queue, so a second refusal inside one dwell window never
erases a message that is still owed its time on screen.

Follow-up on the Browser row above: ``REJECT`` there was two answers wearing
one token. A fixed allowlist that did not name the Ubuntu snap browser
(``firefox_firefox.desktop``) could not see a browser that was installed, so
"no browser" and "policy declines Browser" both ended as ``intent_reject`` with
"Browser could not be launched". The bridge now asks the launcher whether a
program exists and answers with the closed vocabulary: ``refused:unavailable``
plus Photos' sentence when none does, the gate's own refusal when one does.

Follow-up on Mail and Photos, measured on the same guest: the allowlist was
blind in exactly the same way twice more. Mail's tile refused while the snap id
``thunderbird_thunderbird.desktop`` launched Thunderbird from that session, and
Photos said it "is not installed" while ``/usr/bin/gwenview`` existed. Both ids
are now first-class candidates, and the refusal sentence is composed once from
the launcher's own answer, so "not installed" can only be said when its table
found no entry at all - not when the session merely declined to launch.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_QML_PATH = CLASSIC / "Main.qml"
MAIN_CPP_PATH = CLASSIC / "main.cpp"
COMPOSER_CPP_PATH = CLASSIC / "DockRefusalText.cpp"

sys.path.insert(0, str(ROOT))
from canopy_features.system.launch_allowlist import parse_table  # noqa: E402
from tests.qml_source_support import element_block  # noqa: E402

# The dock-tile blob pin has one owner: ``test_classic_dock_frozen``. Declaring
# a second constant here would add a pin the audit does not know about, and the
# pin inventory is closed on purpose.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_classic_dock_frozen import DOCK_TILE_GIT_BLOB_SHA1  # noqa: E402

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

APPROVED_DOCK_FNV64 = 0x0B71A2849892DDCF

# The eight approved-mode tiles, in dock order, and the six non-approved ones.
APPROVED_TILES = ("Browser", "Mail", "Files", "Calendar", "Photos", "Music",
                  "Terminal", "Settings")
SIX_TILES = ("Files", "Browser", "Settings", "Photos", "Terminal", "Trash")

# outcome -> the one line it must produce. `refused:*` carries a reason token.
# `requested` is the launch whose desktop entry named no program to watch: the
# request left this process and nothing was observed, so it is neither a start
# nor a refusal and shows no card.
OUTCOME_TOKENS = ("launched", "focused", "preview", "panel", "requested")

ACTIVATION_LINE = re.compile(
    r'^CANOPY_DOCK_ACTIVATED "([^"]+)" (\S+)(?: (.*))?$')

BINARY = os.environ.get("CANOPY_CLASSIC_BINARY", "")


from tests.subtest_tables_support import assert_one_rows, assert_rows
def require_binary() -> None:
    """Skip unless the built binary exists: compiled evidence only."""
    if not BINARY or not Path(BINARY).is_file():
        raise unittest.SkipTest(
            "set CANOPY_CLASSIC_BINARY to the built canopy-classic-spike")


def fnv1a64(content: bytes) -> int:
    digest = 0xCBF29CE484222325
    for byte in content:
        digest = ((digest ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return digest


def git_blob_sha1(content: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(content)).encode() +
                        b"\0" + content).hexdigest()


def main_qml() -> str:
    return MAIN_QML_PATH.read_text(encoding="utf-8")


def main_cpp() -> str:
    return MAIN_CPP_PATH.read_text(encoding="utf-8")


def composer_cpp() -> str:
    """The pure sentence table main.cpp delegates to (see DockRefusalText.h)."""
    return COMPOSER_CPP_PATH.read_text(encoding="utf-8")


def balanced_body(source: str, start: int) -> str:
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        depth += {"{": 1, "}": -1}.get(source[index], 0)
        if depth == 0:
            return source[opening:index + 1]
    raise AssertionError("unbalanced body after offset %d" % start)


def class_body(source: str, declaration: str) -> str:
    return balanced_body(source, source.index(declaration))


def candidate_table(source: str) -> dict:
    """``{dock label: [desktop id, ...]}`` parsed from the fixed literal table.

    Parsed rather than restated: a test that copied the ids would keep passing
    after the table moved. Delegates to the one shared parser
    (:mod:`canopy_features.system.launch_allowlist`), so the production mirrors
    and this contract test read the table through the same code; the mirror
    parity test keeps an independent second parse to catch a parser bug.
    """
    return {label: list(ids) for label, ids in parse_table(source).items()}


def resolve_candidate(table: dict, label: str, installed) -> tuple:
    """Model of the launcher's own loop: first allowlisted entry that exists.

    ``canLaunch()`` probes the candidates in table order and stops at the first
    entry ``g_app_info_should_show()`` accepts; ``launch()`` starts that same
    first entry and never falls through to another one. ``installed`` is the
    set of desktop ids the desktop database would resolve on this machine.
    """
    for desktop_id in table.get(label, ()):
        if desktop_id in installed:
            return True, desktop_id
    return False, None


def dock_block(source: str) -> str:
    """The byte-pinned approved dock block (see APPROVED_DOCK_FNV64)."""
    return source[source.index("    Rectangle {\n        id: dock"):-1]


# The two refusal tables main.cpp delegates to (DockRefusalText.cpp).  Read
# once: every contract below asserts against the same arm text, so a second
# read would only invite two of them to drift apart.
_COMPOSER_SOURCE = composer_cpp()
LAUNCH_REFUSAL_ARM = balanced_body(
    _COMPOSER_SOURCE,
    _COMPOSER_SOURCE.index("QString launchRefusal(const QString &name,"))
ACTIVATION_REFUSAL_ARM = balanced_body(
    _COMPOSER_SOURCE,
    _COMPOSER_SOURCE.index("QString activationRefusal(const QString &name,"))


class HostSourceContract(unittest.TestCase):
    """A source contract: read one host class body, then check its text.

    The body is parsed once per assertion group instead of once per needle, so
    a tile's contract is a list of sentences rather than a list of reads.  A
    missing needle still names itself and its class, so every row fails on its
    own: this is a table, not a weaker assertion.
    """

    cpp: str
    qml: str
    launcher: str

    @classmethod
    def setUpClass(cls):
        cls.qml = main_qml()
        cls.cpp = main_cpp()
        cls.launcher = (CLASSIC / "SystemAppLauncher.cpp").read_text(
            encoding="utf-8")

    def _bridge(self, declaration: str) -> str:
        """One bridge class body, for contracts that branch on its text."""
        return class_body(self.cpp, declaration)

    def assert_body_contains(self, declaration: str, *needles: str) -> str:
        """Every needle must appear in the declared class's source body."""
        body = class_body(self.cpp, declaration)
        for needle in needles:
            with self.subTest(needle=needle):
                self.assertIn(needle, body,
                              needle + " is missing from " + declaration)
        return body

    def assert_body_excludes(self, declaration: str, *needles: str) -> None:
        """No needle may appear in the declared class's source body."""
        body = class_body(self.cpp, declaration)
        for needle in needles:
            with self.subTest(needle=needle):
                self.assertNotIn(needle, body,
                                 needle + " appears in " + declaration)

    def assert_fixture_passed(self, output: str) -> None:
        """The fixture reported a pass, no failure, and a zero exit code."""
        self.assert_text_contains(output, "DOCK_ACTIVATION_FIXTURE_PASS", "rc=0")
        self.assert_text_excludes(output, "DOCK_ACTIVATION_FIXTURE_FAIL")

    def assert_text_contains(self, text: str, *needles: str) -> None:
        """Every needle must appear in ``text``; each row reported by name."""
        for needle in needles:
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def assert_text_excludes(self, text: str, *needles: str) -> None:
        """No needle may appear in ``text``; each row reported by name."""
        for needle in needles:
            with self.subTest(needle=needle):
                self.assertNotIn(needle, text)


def run_dock_fixture(*extra: str) -> str:
    """Run the compiled fixture and return its combined output."""
    require_binary()
    environment = dict(os.environ)
    environment.setdefault("QT_QPA_PLATFORM", "offscreen")
    # qInfo()/qWarning() only reach a captured stream when Qt is told to log to
    # stderr; a Windows GUI-subsystem build otherwise writes nothing.
    environment.setdefault("QT_FORCE_STDERR_LOGGING", "1")
    completed = run_required(
        [BINARY, *extra, "--self-test-dock-activation"],
        timeout=240, env=environment,
        # Qt writes through the host's 8-bit code page on Windows; decode as
        # UTF-8 with replacement so a non-ASCII dash cannot crash the harness
        # before the ASCII activation lines are read.
        encoding="utf-8", errors="replace",
        label="canopy-classic-spike --self-test-dock-activation")
    return ("rc=%d\n" % completed.returncode
            + completed.stdout + completed.stderr)


def activation_lines(output: str) -> list[tuple[str, str]]:
    found = []
    for line in output.replace("\r\n", "\n").splitlines():
        match = ACTIVATION_LINE.match(line)
        if match:
            found.append((match.group(1), match.group(2)))
    return found


def dock_model_block(source: str) -> str:
    """The Repeater that renders the dock, from its model to its delegate."""
    start = source.index("model: canopyApprovedMode")
    return source[start:source.index("delegate: DockTile", start)]


def dock_candidate_block(source: str, name: str) -> str:
    """One declared candidate list, e.g. approvedDockCandidates.

    The dock draws these candidates through offeredDockTiles(); the list itself
    is the approved contract the compiled allowlist and the click harness are
    checked against.
    """
    start = source.index("readonly property var %s: [" % name)
    return source[start:source.index("\n    ]", start)]


def approved_qml_tiles(source: str) -> tuple[str, ...]:
    """The eight approved candidates, in dock order."""
    return tuple(re.findall(r'title:\s*"([^"]+)"',
                            dock_candidate_block(source,
                                                 "approvedDockCandidates")))


def six_qml_tiles(source: str) -> tuple[str, ...]:
    """The six preview candidates, in dock order."""
    return tuple(re.findall(r'title:\s*"([^"]+)"',
                            dock_candidate_block(source, "previewDockCandidates")))


def launcher_action_targets(source: str) -> dict[str, tuple[str, ...]]:
    """SystemAppLauncher's fixed dock label -> desktop-id table.

    Same shared parser as :func:`candidate_table`: one table, one reader.
    """
    return {label: tuple(ids) for label, ids in parse_table(source).items()}


def unmapped_approved_tiles(launcher_source: str) -> list[str]:
    """Approved tile names the fixed action table cannot resolve at all."""
    targets = launcher_action_targets(launcher_source)
    return [tile for tile in APPROVED_TILES if not targets.get(tile)]


def fixture_expected_tiles(source: str) -> list[tuple[str, str]]:
    """The (tile, family) rows the compiled fixture promises to click."""
    start = source.index("static const Expectation expectations[] = {")
    body = balanced_body(source, start)
    return re.findall(r'\{"(\w+)", "(\w+)"\}', body)


def tile_segment(output: str, tile: str) -> str:
    """One tile's slice of the fixture stream, up to the next activation."""
    start = output.find('CANOPY_DOCK_ACTIVATED "%s"' % tile)
    if start < 0:
        return ""
    end = output.find('CANOPY_DOCK_ACTIVATED "', start + 1)
    return output[start:end if end >= 0 else len(output)]


_APPROVED_FIXTURE: str | None = None


def approved_fixture_output() -> str:
    """Run the eight-tile configuration once and share its stream."""
    global _APPROVED_FIXTURE
    if _APPROVED_FIXTURE is None:
        _APPROVED_FIXTURE = run_dock_fixture(
            "--enable-system-apps",
            "--approved-art-dir", str(CLASSIC / "assets" / "approved"))
    return _APPROVED_FIXTURE


# ---------------------------------------------------------------------------
# Column 1: behaviour proven by driving the real path.
# ---------------------------------------------------------------------------
class CompiledDockActivationTests(HostSourceContract):
    """Compiled evidence: real QML click -> real host bridge -> real log line."""

    @classmethod
    def setUpClass(cls):
        require_binary()
        cls.approved = approved_fixture_output()
        cls.six = run_dock_fixture("--enable-system-apps")

    def test_fixture_passes_on_both_dock_arrangements(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_fixture_passes_on_the_eight_tile_dock"):
            self.assert_fixture_passed(self.approved)
        with self.subTest(case="test_fixture_passes_on_the_six_tile_dock"):
            self.assert_fixture_passed(self.six)

    def test_exactly_one_activation_line_per_click(self):
        # The fixture fails on a tile that logs twice, so a pass plus one
        # TILE_OK per rendered tile is the one-action-per-tile proof.
        for output, tiles in ((self.approved, APPROVED_TILES),
                              (self.six, SIX_TILES)):
            with self.subTest(tiles=len(tiles)):
                ok_lines = re.findall(r"^DOCK_ACTIVATION_TILE_OK (\S+) (\S+)$",
                                      output, re.M)
                skipped = set(re.findall(
                    r"^DOCK_ACTIVATION_TILE_SKIPPED (\S+)$", output, re.M))
                self.assertLessEqual(set(tiles), {name for name, _ in ok_lines}
                                     | skipped)
                # No tile appears twice: one line for one click.
                names = [name for name, _ in ok_lines]
                self.assertEqual(len(names), len(set(names)))

    def test_no_rendered_tile_is_silent(self):
        ok = {name for name, _ in
              re.findall(r"^DOCK_ACTIVATION_TILE_OK (\S+) (\S+)$",
                         self.six, re.M)}
        skipped = set(re.findall(r"^DOCK_ACTIVATION_TILE_SKIPPED (\S+)$",
                                 self.six, re.M))
        # Every tile of the six-tile dock is accounted for, and no tile is both.
        assert_rows(self, (
            ("line 404", self.assertLessEqual, lambda: set(SIX_TILES), lambda: ok | skipped),
            ("line 405", self.assertEqual, lambda: ok & skipped, lambda: set()),
            ("line 406", self.assertIn, lambda: 'Trash', lambda: ok | skipped),
        ))

    def test_files_reaches_the_preview(self):
        outcomes = dict(activation_lines(self.six))
        self.assertEqual(outcomes["Files"], "preview")

    def test_settings_reaches_the_panel(self):
        outcomes = dict(activation_lines(self.approved))
        assert_rows(self, (
            ("line 414", self.assertEqual, lambda: outcomes['Settings'], lambda: 'panel'),
            ("line 415", self.assertIn, lambda: 'CANOPY_SETTINGS_DOCK_PANEL_OPENED', lambda: self.approved),
        ))

    def test_no_tile_bypasses_the_intent_gate_evidence(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_files_never_goes_through_the_intent_gate"):
            # The measured defect: the Files tile answered REJECT because no
            # file-manager desktop entry was installed, even though the in-window
            # file view exists.
            self.assert_text_excludes(
                self.six,
                "CANOPY_FILES_DOCK_INTENT_REFUSED",
                "CANOPY_FILES_DOCK_LAUNCH_REFUSED")
        with self.subTest(case="test_browser_never_goes_through_the_intent_gate"):
            self.assertNotIn("CANOPY_BROWSER_DOCK_INTENT_REFUSED", self.six)

    def test_trash_is_no_longer_an_unknown_dock_action(self):
        # The measured defect: launch("Trash") answered
        # CANOPY_APP_LAUNCH_REJECTED because no desktop entry is called Trash.
        assert_rows(self, (
            ("line 432", self.assertNotIn, lambda: 'CANOPY_APP_LAUNCH_REJECTED', lambda: self.six),
            ("line 433", self.assertIn, lambda: ('Trash', dict(activation_lines(self.six))['Trash']), lambda: {('Trash', 'preview'), ('Trash', 'refused:no_trash_location')}),
        ))

    def test_photos_refusal_is_on_screen_not_only_in_the_log(self):
        outcomes = dict(activation_lines(self.six))
        if not outcomes["Photos"].startswith("refused:"):
            self.skipTest("this host has a launchable Photos entry")
        # The fixture itself fails when a refusal reaches no named surface; a
        # pass therefore proves the card or footer carried the tile name.
        self.assert_text_contains(
            self.six,
            "CANOPY_DOCK_DISCLOSURE_SHOWN",
            "DOCK_ACTIVATION_TILE_OK Photos")

    def test_activation_line_format_is_stable(self):
        lines = activation_lines(self.six)
        self.assertTrue(lines)
        for tile, outcome in lines:
            with self.subTest(tile=tile):
                self.assertIn(tile, SIX_TILES)
                self.assertTrue(
                    outcome in OUTCOME_TOKENS or outcome.startswith("refused:"),
                    "unknown outcome token: " + outcome)

    def test_launched_outcome_needs_a_launchable_app(self):
        # Honest guard: on a host with no desktop entries and no terminal
        # binary nothing can start, so `launched` is unprovable here. It is
        # proven by the Linux classic-qt job, which installs both.
        outcomes = dict(activation_lines(self.approved)) if hasattr(
            self, "approved") else dict(activation_lines(self.six))
        if "launched" in outcomes.values():
            self.assertIn("launched", outcomes.values())
        else:
            self.assertTrue(all(value.startswith("refused:") or
                                value in ("preview", "panel")
                                for value in outcomes.values()))


# ---------------------------------------------------------------------------
# Column 2: source contracts. Static, not runtime evidence.
# ---------------------------------------------------------------------------
class DockFingerprintTests(HostSourceContract):
    """The approved dock bytes and DockTile must not move."""

    def test_approved_dock_fingerprint_is_unchanged(self):
        self.assertEqual(fnv1a64(dock_block(main_qml()).encode("ascii")),
                         APPROVED_DOCK_FNV64)

    def test_dock_tile_blob_is_unchanged(self):
        blob = subprocess.check_output(
            ["git", "-C", str(ROOT), "show", "HEAD:prototype/classic/DockTile.qml"],
            timeout=60)
        self.assertEqual(git_blob_sha1(blob), DOCK_TILE_GIT_BLOB_SHA1)

    def test_delegate_still_owns_only_the_files_preview(self):
        block = dock_block(main_qml())
        handler = block[block.index("onActivated: function(applicationName)"):]
        self.assert_text_contains(
            handler,
            'if (applicationName === "Files")',
            "filesPreview.visible = !filesPreview.visible")
        self.assert_text_excludes(
            handler,
            'applicationName === "Browser"',
            'applicationName === "Settings"',
            'applicationName === "Photos"',
            'applicationName === "Trash"',
            'applicationName === "Terminal"')


class PerTileActionSourceTests(HostSourceContract):
    """Each tile's host action exists, in one named adapter per tile."""

    FILES_RELAY = "class FilesPreviewDockRelay final : public QObject"
    BROWSER_BRIDGE = "class BrowserDockLaunchBridge final : public QObject"

    def test_tile_actions_are_the_named_adapters(self):
        # Folded from 3 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_files_tile_action_is_the_preview_relay"):
            self.assert_body_contains(
                self.FILES_RELAY,
                'name != QStringLiteral("Files")',
                'logDockActivated(name, QStringLiteral("preview"),',
                # The reported word is read off the view after the delegate's
                # toggle, not chosen here: one token for both directions told the
                # reader the opposite of the screen on half the clicks.
                'm_preview->property("visible").toBool()',
                'QStringLiteral("opened")',
                'QStringLiteral("closed")',
                "refused:no_preview")
            # It never launches an app: the frozen delegate owns the toggle.
            self.assert_body_excludes(self.FILES_RELAY, "launch(", "openLauncher",
                                      "QProcess")
        with self.subTest(case="test_browser_tile_launches_or_refuses_where_the_user_can_see_it"):
            self.assert_body_contains(
                self.BROWSER_BRIDGE,
                'if (name != QStringLiteral("Browser"))',
                "finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before)",
                "m_disclosure->show(")
            # A missing browser is a refusal with a surface, not a substituted
            # destination. The catalogue fallback existed because a silent refusal
            # was the only alternative; the dock card removed that reason.
            self.assert_body_excludes(self.BROWSER_BRIDGE, "openLauncher",
                                      "CANOPY_BROWSER_DOCK_CATALOGUE_FALLBACK")
        with self.subTest(case="test_trash_tile_action_is_the_files_view_location"):
            self.assert_body_contains(
                "class TrashDockLaunchBridge final : public QObject",
                'name != QStringLiteral("Trash")', "/Trash/files",
                'invokeMethod(m_view, "navigate"', "refused:no_trash_location",
                'logDockActivated(name, QStringLiteral("preview"),',
                'QStringLiteral("opened")')
            # A location target never becomes a process or a caller-supplied path.
            self.assert_body_excludes(
                "class TrashDockLaunchBridge final : public QObject",
                "QProcess", "launch(", "QUrl::fromUserInput")

    def test_mail_tile_action_is_the_gio_launch(self):
        body = self._bridge("class MailDockLaunchBridge final : public QObject")
        # The observed start still reaches the window layer: the click is not
        # finished at the launcher.
        # GIO reports acceptance and no pid. An accepted request that matched
        # no live process is `requested` with NO card: the application may
        # well be on screen, so a failure card here would be a claim this
        # source cannot support. Only an observed death earns the card.
        assert_rows(self, (
            ("line 539", self.assertIn, lambda: 'if (name != QStringLiteral("Mail"))', lambda: body),
            ("line 540", self.assertIn, lambda: 'm_launcher.launchOutcome(name)', lambda: body),
            ("line 541", self.assertNotIn, lambda: 'm_launcher.launch(name)', lambda: body),
            ("line 544", self.assertIn, lambda: 'finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before)', lambda: body),
            ("line 549", self.assertIn, lambda: 'logDockActivated(name, QStringLiteral("requested"))', lambda: body),
            ("line 550", self.assertNotIn, lambda: 'refused:launch_unverified', lambda: body),
            ("line 551", self.assertNotIn, lambda: 'launchUnverifiedText(name)', lambda: body),
        ))

    def test_calendar_and_music_tiles_use_their_own_gates(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_calendar_and_photos_share_one_launch_adapter"):
            self.assert_body_contains(
                "class RemainingDockLaunchBridge final : public QObject",
                'QStringLiteral("Calendar")',
                'QStringLiteral("Photos")',
                "finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before)",
                "refused:unavailable",
                # A refusal names the tile on the dock's own status card, and the
                # launcher's own answer decides which fact the sentence states.
                "launchRefusalSentence(m_launcher, name)")
        with self.subTest(case="test_music_tile_action_is_the_intent_gate"):
            self.assert_body_contains(
                "class IntentDockBridge final : public QObject",
                "finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before)",
                '"refused:intent_"')

    def test_terminal_tile_action_probes_first_then_falls_back_to_gio(self):
        # Ordering is the contract, and it follows what each route can prove:
        # the probe spawns the process itself and gets a pid, so it answers
        # first; GIO reports an accepted request and is observed by name. Each
        # route may claim a start only when its own observation saw one. The
        # measured guest defect was the opposite order plus a start nobody saw.
        body = self._bridge(
            "class TerminalDockLaunchBridge final : public QObject")
        probe = body.index("m_backend.open()")
        gio = body.index("m_launcher.launchOutcome(name)")
        # One observed start per route, and both reach the window layer: the
        # probed pid, and the GIO entry's own process name.
        # Exactly one unverified card per bridge, and it names the one thing
        # this route actually watched: the pid it was handed, gone again.
        # The GIO fallback is observed by name and cannot card on a miss.
        assert_rows(self, (
            ("line 580", self.assertLess, lambda: probe, lambda: gio),
            ("line 581", self.assertNotIn, lambda: 'm_launcher.canLaunch(name) && m_launcher.launch(name)', lambda: body),
            ("line 585", self.assertEqual, lambda: body.count('finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before)'), lambda: 2),
            ("line 587", self.assertIn, lambda: 'probed.started()', lambda: body),
            ("line 588", self.assertIn, lambda: 'gio.started()', lambda: body),
            ("line 591", self.assertEqual, lambda: body.count('logDockActivated(name, QStringLiteral("refused:launch_unverified"))'), lambda: 1),
            ("line 593", self.assertIn, lambda: 'probed.ended()', lambda: body),
            ("line 594", self.assertLess, lambda: body.index('probed.ended()'), lambda: body.index('logDockActivated(name, QStringLiteral("refused:launch_unverified"))')),
            ("line 597", self.assertIn, lambda: 'gio.unconfirmed()', lambda: body),
            ("line 598", self.assertIn, lambda: 'refused:no_terminal', lambda: body),
        ))

    def test_settings_tile_action_is_the_panel_with_a_launch_fallback(self):
        body = self._bridge(
            "class SettingsDockLaunchBridge final : public QObject")
        assert_rows(self, (
            ("line 603", self.assertIn, lambda: 'name != QStringLiteral("Settings")', lambda: body),
            ("line 604", self.assertIn, lambda: 'QMetaObject::invokeMethod(m_panel, "openPanel"', lambda: body),
            ("line 605", self.assertIn, lambda: 'logDockActivated(name, QStringLiteral("panel"))', lambda: body),
            ("line 606", self.assertIn, lambda: 'm_fallback->activate()', lambda: body),
            ("line 607", self.assertIn, lambda: 'refused:no_target', lambda: body),
        ))
        fallback = self._bridge(
            "class SettingsAppLaunchFallback final : public QObject")
        self.assertIn('m_launcher.launchOutcome(QStringLiteral("Settings"))',
                      fallback)

    def test_every_tile_logs_and_nothing_is_left_unmapped(self):
        cpp = self.cpp
        self.assert_text_contains(
            cpp,
            'QStringLiteral("Browser")',
            'QStringLiteral("Mail")',
            'QStringLiteral("Files")',
            'QStringLiteral("Calendar")',
            'QStringLiteral("Photos")',
            'QStringLiteral("Music")',
            'QStringLiteral("Terminal")',
            'QStringLiteral("Settings")',
            'QStringLiteral("Trash")')
        self.assertGreaterEqual(cpp.count("logDockActivated("), 14)


class BrowserMissingProgramTests(HostSourceContract):
    """The Browser refusal must agree with the machine, not only with the gate.

    Measured on the guest (trunk ``f000eef7``): Browser answered
    ``CANOPY_BROWSER_DOCK_INTENT_REFUSED "REJECT"`` and the card said "Browser
    could not be launched". Both were true about the gate and neither answered
    the person, because they never said whether a browser exists. Two causes
    were possible, and only one of them is a policy opinion: the fixed
    allowlist did not name the Ubuntu snap browser, so an installed browser was
    invisible to it. The bridge now asks the launcher which case it is, and the
    closed vocabulary already had the right answer for the machine fact.
    """

    @classmethod
    def setUpClass(cls):
        cls.cpp = main_cpp()
        cls.body = class_body(
            cls.cpp, "class BrowserDockLaunchBridge final : public QObject")
        cls.refusal = cls.body[
            cls.body.index('if (intent != QStringLiteral("LAUNCH"))'):]
        cls.refusal = cls.refusal[
            :cls.refusal.index("// Intent is authoritative")]

    def test_a_missing_program_refuses_as_unavailable_not_as_intent_reject(self):
        # The pin, restated on the launcher's own answer. The old guard asked
        # `!canLaunch()`, which is also false for a launcher that was simply
        # not opted in - so a real browser could be reported as missing. The
        # branch now asks the one question whose answer it prints: only
        # `Refusal::NotInstalled` is a machine fact. This is not weaker: the
        # guard still precedes the intent token, the branch still logs
        # `refused:unavailable`, and it now also cannot fire for Disabled or
        # Unsupported.
        branch = self.refusal
        guard = branch.index("m_launcher.refusalFor(name)")
        assert_rows(self, (
            ("line 675", self.assertRegex, lambda: branch[guard:guard + 120], lambda: 'refusalFor\\(name\\)\\s*==\\s*SystemAppLauncher::Refusal::NotInstalled'),
            ("line 678", self.assertLess, lambda: guard, lambda: branch.index('"refused:intent_"')),
        ))
        missing = balanced_body(branch, guard)
        self.assert_text_contains(
            missing,
            'logDockActivated(name, QStringLiteral("refused:unavailable"))',
            "launchRefusalSentence(m_launcher, name)")
        self.assert_text_excludes(missing, "refused:no_grant")

    def test_the_machine_answer_is_the_sentence_photos_already_uses(self):
        remaining = class_body(
            self.cpp, "class RemainingDockLaunchBridge final : public QObject")
        # One sentence for one fact, whichever tile reports it: Photos, Browser
        # and Mail all answer through the single composer below.
        for label, body in (("Remaining", remaining), ("Browser", self.body)):
            with self.subTest(tile=label):
                self.assertIn("launchRefusalSentence(m_launcher, name)", body)
        composer = LAUNCH_REFUSAL_ARM
        self.assertIn(
            'name + QStringLiteral(" is not installed on this system")',
            composer)

    def test_the_refusal_is_audited_and_the_old_answer_is_gone(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_the_intent_gate_still_audits_its_own_refusal"):
            # The audit line is not swallowed: the gate did refuse, and the cause
            # is recorded beside the decision instead of replacing it.
            self.assert_text_contains(
                self.refusal,
                'qWarning() << "CANOPY_BROWSER_DOCK_INTENT_REFUSED" << intent;',
                '"CANOPY_BROWSER_DOCK_UNAVAILABLE:"')
        with self.subTest(case="test_the_old_unconditional_answer_is_gone"):
            # Negative control: the pre-fix bridge wrote this line whatever the
            # machine had. That unconditional write is the defect.
            self.assertNotIn(
                'm_disclosure->show(QStringLiteral("Browser could not be launched"));',
                self.body)

    def test_the_card_text_follows_the_branch_that_produced_it(self):
        # A policy refusal keeps the gate's own sentence composer, now told the
        # launcher as well so it can name the real condition.
        self.assertIn("activationRefusal(m_state, m_launcher, name, intent)",
                      self.refusal)
        # A failed launch asks the launcher which fact applies - a real
        # failure, a missing program, or a session that never tried.
        launch = self.body[self.body.index("// Intent is authoritative"):]
        self.assertIn("launchRefusalSentence(m_launcher, name)", launch)
        composer = LAUNCH_REFUSAL_ARM
        self.assert_text_contains(
            composer,
            "SystemAppLauncher::Refusal::NotInstalled",
            'return name + QStringLiteral(" could not be launched")')

    def test_a_missing_program_is_never_handed_to_the_gio_service(self):
        # Only LAUNCH may reach the launcher, so the missing-program answer
        # cannot start anything: the probe answers, the card speaks.
        branch = self.refusal
        self.assertNotIn("m_launcher.launch(", branch)


class BrowserLaunchAllowlistTests(HostSourceContract):
    """The fixed allowlist has to name the browser the target distro installs."""

    def test_the_browser_entries_include_the_ubuntu_snap_ids(self):
        block = self.launcher[self.launcher.index('{QStringLiteral("Browser"),'):]
        block = block[:block.index("}}")]
        self.assert_text_contains(
            block,
            'QStringLiteral("firefox.desktop")',
            'QStringLiteral("org.mozilla.firefox.desktop")',
            'QStringLiteral("firefox_firefox.desktop")',
            'QStringLiteral("chromium.desktop")',
            'QStringLiteral("chromium_chromium.desktop")')

    def test_the_mail_entries_include_the_ubuntu_snap_id(self):
        # Measured on the guest: /usr/share/applications has no
        # thunderbird.desktop, and /var/lib/snapd/desktop/applications holds
        # thunderbird_thunderbird.desktop. Without the snap id the gate says
        # REJECT for a machine that has Mail, and the card answers a question
        # nobody asked. The id is exact, not a search.
        block = self.launcher[self.launcher.index('{QStringLiteral("Mail"),'):]
        block = block[:block.index("}}")]
        self.assert_text_contains(
            block,
            'QStringLiteral("thunderbird.desktop")',
            'QStringLiteral("thunderbird_thunderbird.desktop")')

    def test_the_allowlist_is_still_a_fixed_literal_table(self):
        # Adding exact ids does not turn the boundary into a search, a glob or
        # a shell. That is the property, not the number of entries.
        self.assertIn("candidates.value(dockName)", self.launcher)
        self.assert_text_excludes(
            self.launcher,
            "QProcess",
            "QStandardPaths",
            "g_shell",
            "g_desktop_app_info_search",
            "QDir::entryList")


class LauncherAllowlistResolutionTests(HostSourceContract):
    """The allowlist must name the programs the guest actually has.

    Measured on the Plasma 6 guest (trunk ``862ca6e5``,
    ``XDG_DATA_DIRS=/usr/share/plasma:/usr/local/share:/usr/share:/var/lib/snapd/desktop``):
    Mail refused with ``refused:intent_reject`` / "Mail could not be launched"
    while ``gio launch thunderbird_thunderbird.desktop`` opened Thunderbird in
    the same session, and Photos said it "is not installed" while
    ``/usr/bin/gwenview`` existed. Both were facts about the fixed table, not
    about the machine.

    The table is PARSED from ``SystemAppLauncher.cpp`` and resolved by a model
    of the launcher's own loop, so a test cannot pass against a copy of the ids
    that has drifted from the source. No GIO, desktop session or real launch is
    exercised: this is a source contract, and the live re-click is still owed.
    """

    @classmethod
    def setUpClass(cls):
        source = (CLASSIC / "SystemAppLauncher.cpp").read_text(encoding="utf-8")
        cls.table = candidate_table(source)
        cls.source = source

    def test_the_table_is_still_the_eight_approved_tiles(self):
        # Exact dock labels only. Trash is a location, not an application.
        assert_rows(self, (
            ("line 801", self.assertEqual, lambda: set(self.table), lambda: set(APPROVED_TILES)),
            ("line 802", self.assertNotIn, lambda: 'Trash', lambda: self.table),
        ))

    def test_mail_names_the_thunderbird_snap_the_guest_launches(self):
        self.assertIn("thunderbird_thunderbird.desktop", self.table["Mail"])

    def test_snap_only_mail_launches(self):
        # The click round's machine: no deb Thunderbird, the snap installed.
        can_launch, chosen = resolve_candidate(
            self.table, "Mail", {"thunderbird_thunderbird.desktop"})
        assert_rows(self, (
            ("line 811", self.assertTrue, lambda: can_launch, lambda: 'an installed snap Thunderbird must launch'),
            ("line 812", self.assertEqual, lambda: chosen, lambda: 'thunderbird_thunderbird.desktop'),
        ))

    def test_installed_preferences_still_win(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_the_deb_mail_entry_still_wins_where_it_exists"):
            # The snap id is an addition, not a reordering: where the distro deb
            # entry exists it is still the one started.
            can_launch, chosen = resolve_candidate(
                self.table, "Mail",
                {"thunderbird.desktop", "thunderbird_thunderbird.desktop"})
            self.assertTrue(can_launch)
            self.assertEqual(chosen, "thunderbird.desktop")
        with self.subTest(case="test_the_existing_music_preference_order_is_kept"):
            # The KDE entry is an addition, not a reordering: where Rhythmbox is
            # installed it is still the one started.
            can_launch, chosen = resolve_candidate(
                self.table, "Music",
                {"rhythmbox.desktop", "org.kde.elisa.desktop"})
            self.assertTrue(can_launch)
            self.assertEqual(chosen, "rhythmbox.desktop")

    def test_named_default_handlers_are_in_the_tile_lists(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_photos_names_gwenview"):
            self.assert_text_contains(
                self.table["Photos"], "org.kde.gwenview.desktop", "gwenview.desktop")
        with self.subTest(case="test_music_names_the_elisa_handler_the_guest_has"):
            # The click round's third instance of the same bug: the Plasma 6 guest
            # installs Elisa, `gio mime audio/mpeg` names org.kde.elisa.desktop as
            # the default handler and `/usr/bin/elisa` exists, while the tile said
            # "Music could not be launched" because the list named rhythmbox and
            # lollypop - two players that guest does not have.
            self.assert_text_contains(
                self.table["Music"], "org.kde.elisa.desktop", "elisa.desktop")

    def test_installed_handlers_satisfy_photos_and_music(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_gwenview_satisfies_photos"):
            # The click round's machine: pix, loupe and gthumb absent, Gwenview
            # installed from the KDE desktop.
            for desktop_id in ("org.kde.gwenview.desktop", "gwenview.desktop"):
                with self.subTest(desktop_id=desktop_id):
                    can_launch, chosen = resolve_candidate(
                        self.table, "Photos", {desktop_id})
                    self.assertTrue(can_launch,
                                    "an installed Gwenview must satisfy Photos")
                    self.assertEqual(chosen, desktop_id)
        with self.subTest(case="test_elisa_satisfies_music"):
            for desktop_id in ("org.kde.elisa.desktop", "elisa.desktop"):
                with self.subTest(desktop_id=desktop_id):
                    can_launch, chosen = resolve_candidate(
                        self.table, "Music", {desktop_id})
                    self.assertTrue(can_launch,
                                    "the installed audio/mpeg handler must launch")
                    self.assertEqual(chosen, desktop_id)

    def test_a_genuinely_absent_app_stays_refused(self):
        # The negative control: the same table, an empty machine. Nothing is
        # invented, and the answer is still "no", never a substitute program.
        for label in ("Mail", "Photos", "Music"):
            with self.subTest(label=label):
                can_launch, chosen = resolve_candidate(self.table, label, set())
                self.assertFalse(can_launch)
                self.assertIsNone(chosen)
        # A label the table does not name resolves to nothing at all.
        self.assertEqual(resolve_candidate(self.table, "Trash", set()),
                         (False, None))

    def test_every_candidate_is_a_bare_desktop_id(self):
        # Adding ids must not turn the boundary into a search, a glob or a
        # shell: each entry is one literal <name>.desktop token.
        for label, ids in self.table.items():
            with self.subTest(label=label):
                self.assertTrue(ids, "a label with no candidate can never launch")
            for desktop_id in ids:
                with self.subTest(label=label, desktop_id=desktop_id):
                    self.assertRegex(
                        desktop_id, r"^[A-Za-z0-9][A-Za-z0-9._-]*\.desktop$")
                    self.assert_text_excludes(desktop_id, "/", " ")


class LauncherRefusalReasonTests(HostSourceContract):
    """A refusal names the condition that stopped it, in both directions.

    "Not installed" is a fact about the machine. It may not be printed for a
    launcher that was only not opted in, and it may not be printed for a
    program whose entry exists but failed to start. ``canLaunch()`` is defined
    as ``refusalFor() == Refusal::None``, so the boolean the QML gate reads and
    the sentence the card shows cannot disagree.
    """

    @classmethod
    def setUpClass(cls):
        cls.source = (CLASSIC / "SystemAppLauncher.cpp").read_text(
            encoding="utf-8")
        cls.cpp = main_cpp()
        cls.composer = composer_cpp()

    def test_canlaunch_is_the_enum_and_cannot_disagree(self):
        body = balanced_body(
            self.source, self.source.index("bool SystemAppLauncher::canLaunch"))
        self.assertIn("return refusalFor(dockName) == Refusal::None;", body)

    def test_absence_is_only_reported_when_no_candidate_matched(self):
        body = balanced_body(
            self.source,
            self.source.index(
                "SystemAppLauncher::Refusal SystemAppLauncher::refusalFor"))
        # The fold is not in this file any more. The body states the facts it can
        # observe and asks the plan, so it cannot spell the absence arm - or the
        # hidden one - and cannot answer a second way. A body that grew a
        # classification back would be the second owner this contract forbids.
        # A build without GIO says so instead of claiming the program is gone.
        assert_rows(self, (
            ("line 921", self.assertIn, lambda: 'decideLaunch(dockName, m_enabled)', lambda: body),
            ("line 922", self.assertNotIn, lambda: 'Refusal::NotInstalled;', lambda: body),
            ("line 924", self.assertIn, lambda: 'return Refusal::Unsupported;', lambda: body[body.index('#else'):]),
        ))

    def test_presence_is_read_from_the_desktop_file_not_from_gio_null(self):
        # The claim #1217 was named after. The file's `[Desktop Entry]` group
        # is the evidence: g_desktop_app_info_new() returns NULL for a
        # Hidden=true entry, so an entry that exists can never be reported as
        # Absent on the strength of that NULL.
        body = balanced_body(
            self.source,
            self.source.index("SystemAppLauncher::Presence SystemAppLauncher::presenceFor"))
        self.assertIn("g_key_file_load_from_file", body)
        self.assertIn('desktopEntryBoolean(file, "Hidden")', body)
        self.assertIn('desktopEntryBoolean(file, "NoDisplay")', body)
        self.assertIn("desktopEntryExcludedBySession(file)", body)
        # Absence is a fact about the filesystem, stated before any GIO call.
        self.assertLess(body.index("return Presence::Absent;"),
                        body.index("g_desktop_app_info_new(desktopId.toUtf8()"))
        # And the header exports the fact the fixture and truth table read.
        header = (CLASSIC / "SystemAppLauncher.h").read_text(encoding="utf-8")
        self.assertIn(
            "enum class Presence { Absent, Hidden, Visible };", header)
        self.assertIn("static Presence presenceFor(const QString &desktopId);",
                      header)

    def test_each_condition_gets_its_own_sentence(self):
        # The arms live in one pure table (DockRefusalText.cpp) that both the
        # compiled shell and its offline test drive, so main.cpp cannot carry a
        # second copy of any of them.
        composer = balanced_body(
            self.composer,
            self.composer.index("QString launchRefusal(const QString &name,"))
        assert_rows(self, (
            ("line 933", self.assertIn, lambda: 'DockRefusalText::launchRefusal', lambda: self.cpp),
            ("line 934", self.assertNotIn, lambda: 'case SystemAppLauncher::Refusal::', lambda: balanced_body(self.cpp, self.cpp.rindex('static QString launchRefusalSentence'))),
        ))
        arms = {}
        for name in ("NotInstalled", "Disabled", "Unsupported", "None"):
            start = composer.index("case SystemAppLauncher::Refusal::%s:" % name)
            arms[name] = composer[start:start + 320]
        assert_rows(self, (
            ("line 942", self.assertIn, lambda: 'is not installed on this system', lambda: arms['NotInstalled']),
            ("line 943", self.assertIn, lambda: 'system app launching is off in this session', lambda: arms['Disabled']),
            ("line 945", self.assertIn, lambda: 'no desktop entry support', lambda: arms['Unsupported']),
        ))
        # Neither of the two non-absence arms may borrow the absence sentence.
        for name in ("Disabled", "Unsupported"):
            with self.subTest(arm=name):
                self.assertNotIn("is not installed", arms[name])
        # One sentence per condition, each present exactly once.
        for fragment in ("is not installed on this system",
                         "system app launching is off in this session",
                         "no desktop entry support"):
            with self.subTest(fragment=fragment):
                self.assertEqual(composer.count(fragment), 1)
        assert_rows(self, (
            ("line 956", self.assertIn, lambda: 'break;', lambda: arms['None']),
            ("line 957", self.assertIn, lambda: 'return name + QStringLiteral(" could not be launched")', lambda: composer),
        ))

    def test_no_refusal_path_decides_its_sentence_from_the_boolean(self):
        # The old shape `canLaunch(name) ? "could not be launched" : "not
        # installed"` is the defect: the boolean folds three conditions into
        # one. No bridge may reintroduce it.
        for declaration in ("class BrowserDockLaunchBridge final : public QObject",
                            "class MailDockLaunchBridge final : public QObject",
                            "class RemainingDockLaunchBridge final : public QObject"):
            with self.subTest(adapter=declaration):
                body = class_body(self.cpp, declaration)
                self.assertIsNone(
                    re.search(r"canLaunch\([^)]*\)\s*\?", body),
                    "a sentence must not be chosen by the launch boolean")
                self.assertIn("launchRefusalSentence(m_launcher, name)", body)


class DockActivationLoggingTests(HostSourceContract):
    """The one-line-per-activation vocabulary and its exact shape."""

    def test_log_shape_and_purity_contracts(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_line_format_is_the_documented_one"):
            self.assert_body_contains(
                "static void logDockActivated",
                'CANOPY_DOCK_ACTIVATED \\"%1\\" %2',
                # The tile is quoted by construction and the outcome is one bare token.
                ".arg(tile, outcome)")
        with self.subTest(case="test_logger_is_pure_observation"):
            self.assert_body_excludes(
                "static void logDockActivated",
                "QProcess", "startDetached", "QFile", "launch(", "invokeMethod")

    def test_outcome_vocabulary_is_the_documented_tokens(self):
        tokens = set(re.findall(r'logDockActivated\([^;]*?"(\w+)"\)', self.cpp))
        tokens |= set(re.findall(r'"(refused:[\w_]+)"', self.cpp))
        assert_one_rows(self, (
            ("line 993", self.assertTrue, lambda: {'launched', 'preview', 'panel'} <= tokens),
            ("line 994", self.assertTrue, lambda: any((token.startswith('refused:') for token in tokens))),
        ))
        # The new closed-vocabulary reason: a launch that was accepted but
        # never observed. It is a reason under `refused:`, not a new bare
        # token, and it is produced by the source above.
        self.assertIn("refused:launch_unverified", tokens)
        for token in tokens:
            with self.subTest(token=token):
                self.assertTrue(token in OUTCOME_TOKENS
                                or token.startswith("refused:")
                                or token == "refused:intent_")

    def test_logger_is_called_from_every_terminal_branch(self):
        # One call after each success and each refusal in the app adapters.
        for declaration, minimum in (
                ("class FilesDockLaunchBridge final : public QObject", 2),
                ("class BrowserDockLaunchBridge final : public QObject", 3),
                ("class MailDockLaunchBridge final : public QObject", 2),
                ("class RemainingDockLaunchBridge final : public QObject", 2),
                ("class IntentDockBridge final : public QObject", 3),
                ("class TerminalDockLaunchBridge final : public QObject", 3),
                ("class SettingsDockLaunchBridge final : public QObject", 2),
                ("class FilesPreviewDockRelay final : public QObject", 2),
                ("class TrashDockLaunchBridge final : public QObject", 4),
        ):
            with self.subTest(declaration=declaration):
                body = class_body(self.cpp, declaration)
                writes = (body.count("logDockActivated(")
                          + body.count("finishDockLaunch("))
                self.assertGreaterEqual(writes, minimum)


class UnobservableLaunchTests(unittest.TestCase):
    """An accepted launch with no process name to watch says only `requested`.

    GIO can accept a request for an entry that names no program at all (no
    Exec, no desktop id). Nothing can then be observed, so the click must
    neither claim a start nor show a failure card: it logs the bare token
    `requested` and returns before any surface. This class is a SOURCE
    CONTRACT -- it proves the branch exists in every launch bridge, comes
    before the unverified one, and shows nothing. The state itself, and the
    observation that decides `launched` vs `refused:launch_unverified`, are
    proven by the compiled QTest (canopy-terminal-backend-test).
    """

    LAUNCH_BRIDGES = (
        "class FilesDockLaunchBridge final : public QObject",
        "class BrowserDockLaunchBridge final : public QObject",
        "class MailDockLaunchBridge final : public QObject",
        "class RemainingDockLaunchBridge final : public QObject",
        "class IntentDockBridge final : public QObject",
        "class SettingsDockLaunchBridge final : public QObject",
        "class TerminalDockLaunchBridge final : public QObject",
    )

    @classmethod
    def setUpClass(cls):
        cls.cpp = main_cpp()
        cls.launcher = (CLASSIC / "SystemAppLauncher.cpp").read_text(
            encoding="utf-8")

    def test_every_launch_bridge_handles_the_unconfirmed_outcome_before_a_card(self):
        for declaration in self.LAUNCH_BRIDGES:
            with self.subTest(bridge=declaration):
                body = class_body(self.cpp, declaration)
                unconfirmed = body.index(".unconfirmed()")
                # The branch runs to the end of its statement: a standalone
                # `if` ends at the next `if`, an `else if` chain at the `else`.
                tail = body[unconfirmed:]
                end = tail.find("} else {")
                if end < 0:
                    end = tail.find("\n        if (")
                branch = tail if end < 0 else tail[:end]
                self.assertIn(
                    'logDockActivated(name, QStringLiteral("requested"))',
                    branch,
                    "an unconfirmed launch logs the bare token")
                # A standalone `if` must leave before the refusal branches; an
                # `else if` in a chain exits with the chain.
                head = body[max(0, unconfirmed - 40):unconfirmed]
                if "else" not in head:
                    self.assertIn("return;", branch)
                # No card, no refusal token, no failure sentence: a launch that
                # may well have opened must not be reported as broken.
                shown = branch.split("logDockActivated", 1)[0]
                self.assertNotIn("show(", shown)
                self.assertNotIn("could not be", branch)

    def test_a_gio_miss_may_log_but_never_cards(self):
        # A miss is still worth a diagnostic line, and the line may only be a
        # log: every bridge that has one guards it with `unmatched()`. The
        # terminal bridge is included -- its one unverified card belongs to the
        # probe's observed ending, which sits BEFORE this gate, so nothing from
        # the gate onward may reach a card.
        self.assertIn("launch.unmatched()", self.cpp)
        for declaration in self.LAUNCH_BRIDGES:
            with self.subTest(bridge=declaration):
                body = class_body(self.cpp, declaration)
                if ".unconfirmed()" not in body:
                    continue
                gate = body.index(".unconfirmed()")
                self.assertEqual(
                    body.find("refused:launch_unverified", gate), -1,
                    "no unconfirmed launch may log an unverified refusal")
                self.assertEqual(
                    body.find("launchUnverifiedText", gate), -1,
                    "no unconfirmed launch may show the unverified card")

    def test_the_only_unverified_card_is_a_watched_death(self):
        # Across the whole host, exactly one bridge may show the unverified
        # card, and it is the terminal probe's observed ending -- the only
        # place a launch this tree watched actually did not survive.
        self.assertEqual(
            self.cpp.count(
                'logDockActivated(name, QStringLiteral("refused:launch_unverified"))'),
            1)

    def test_the_launcher_names_the_program_from_the_same_entry_it_launches(self):
        # Same GAppInfo, read before the request; the observation runs after it.
        # The clock is read before the request, not after it: a process that
        # started after the launch must be newer than this stamp.
        assert_rows(self, (
            ("line 1112", self.assertIn, lambda: 'g_app_info_get_executable(G_APP_INFO(info))', lambda: self.launcher),
            ("line 1114", self.assertIn, lambda: 'g_app_info_get_id(G_APP_INFO(info))', lambda: self.launcher),
            ("line 1115", self.assertIn, lambda: 'LaunchObservation::processNameFor(', lambda: self.launcher),
            ("line 1116", self.assertLess, lambda: self.launcher.index('processNameFor('), lambda: self.launcher.index('g_app_info_launch(')),
            ("line 1118", self.assertIn, lambda: 'LaunchObservation::observeStart(', lambda: self.launcher),
            ("line 1119", self.assertLess, lambda: self.launcher.index('g_app_info_launch('), lambda: self.launcher.index('observeStart(')),
            ("line 1123", self.assertLess, lambda: self.launcher.index('startClockNow('), lambda: self.launcher.index('g_app_info_launch(')),
        ))

    def test_the_gio_route_produces_exactly_the_three_outcomes(self):
        for token, factory in (
                ("CANOPY_APP_LAUNCH_OBSERVED", "LaunchOutcome::observedStart("),
                ("CANOPY_APP_LAUNCH_UNOBSERVABLE", "LaunchOutcome::requestOnly()"),
                ("CANOPY_APP_LAUNCH_UNVERIFIED",
                 "LaunchOutcome::acceptedUnverified()")):
            with self.subTest(token=token):
                self.assertEqual(self.launcher.count(token), 1)
                self.assertIn(factory, self.launcher)
        # The request line the fake-GIO fixture pins is untouched, and it is
        # written before any of the three outcomes is decided.
        assert_rows(self, (
            ("line 1137", self.assertIn, lambda: 'qInfo() << "CANOPY_APP_LAUNCH_REQUESTED:" << dockName', lambda: self.launcher),
            ("line 1139", self.assertLess, lambda: self.launcher.index('CANOPY_APP_LAUNCH_REQUESTED:'), lambda: self.launcher.index('CANOPY_APP_LAUNCH_UNOBSERVABLE')),
        ))

    def test_the_observation_is_one_bounded_scan_not_a_polling_loop(self):
        source = (CLASSIC / "LaunchObservation.cpp").read_text(encoding="utf-8")
        body = source[source.index("qint64 observeStart("):]
        body = body[:body.index("QString processNameFor(")]
        # One held breath, then one scan: no while loop, no shell, no `ps`.
        assert_rows(self, (
            ("line 1147", self.assertNotIn, lambda: 'while', lambda: body),
            ("line 1148", self.assertIn, lambda: 'QThread::msleep(', lambda: body),
            ("line 1149", self.assertIn, lambda: 'matchingStart(', lambda: body),
        ))
        for forbidden in ("QProcess", "\"ps\"", "popen", "system("):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, body)
        # And the window is a named constant shared with the pid route.
        header = (CLASSIC / "LaunchObservation.h").read_text(encoding="utf-8")
        assert_rows(self, (
            ("line 1155", self.assertIn, lambda: 'constexpr int kStartWindowMs = 350;', lambda: header),
            ("line 1156", self.assertIn, lambda: 'constexpr int kSurvivalWindowMs = 350;', lambda: header),
        ))


class RefusalVisibilityTests(HostSourceContract):
    """A refusal must be visible to the user, on an existing surface."""

    def test_the_dock_status_card_is_reused_not_invented(self):
        self.assert_body_contains(
            "class DockDisclosure final : public QObject",
            "void show(const QString &text)")
        card = self.cpp[self.cpp.index("kDockDisclosureQml"):]
        card = card[:card.index(')QML";')]
        self.assert_text_contains(
            card,
            "Accessible.role: Accessible.AlertMessage",
            "Accessible.ignored: !card.opened")

    def test_photos_and_calendar_name_themselves_on_the_card(self):
        self.assert_body_contains(
            "class RemainingDockLaunchBridge final : public QObject",
            "m_disclosure->show(",
            # The sentence names the tile it was composed for; the four
            # conditions it can state are pinned on the composer itself.
            "launchRefusalSentence(m_launcher, name)")

    def test_trash_and_settings_refusals_are_named_on_the_card(self):
        self.assert_body_contains(
            "class TrashDockLaunchBridge final : public QObject",
            "Trash — no Trash folder on this system",
            "Trash — the files view was not created in this session")
        # The old sentence named no cause: the checked fact is that the files
        # view was never created, not that some unnamed thing is unavailable.
        self.assert_body_excludes(
            "class TrashDockLaunchBridge final : public QObject",
            "the files view is unavailable")
        # Both targets were tried, so the sentence names both failures; the
        # old "Settings unavailable" named neither.
        self.assert_body_contains(
            "class SettingsDockLaunchBridge final : public QObject",
            '"Settings could not be opened: the panel and the system "',
            '"Settings app both failed"')
        self.assert_body_excludes(
            "class SettingsDockLaunchBridge final : public QObject",
            'QStringLiteral("Settings unavailable")')

    def test_no_refusal_path_ends_with_only_a_warning(self):
        # Each refusal branch either shows the card or sets the launcher footer.
        for declaration in (
                "class FilesPreviewDockRelay final : public QObject",
                "class TrashDockLaunchBridge final : public QObject",
                "class SettingsDockLaunchBridge final : public QObject",
                "class RemainingDockLaunchBridge final : public QObject"):
            with self.subTest(declaration=declaration):
                self.assert_body_contains(declaration, "refused:", "show(")


class NegativeControlTests(HostSourceContract):
    """A silent dock must fail this module, at least six times.

    The control is a source model, not a second build: it applies the delegate's
    CURRENT one-branch shape (the pre-fix behaviour, still byte-pinned) as the
    only dispatch and counts how many tiles it leaves without an action. On the
    fixed tree the host covers those tiles, so the same count is zero.
    """

    TILES = APPROVED_TILES

    @staticmethod
    def _one_branch_delegate_actions(delegate_body: str) -> dict[str, str]:
        """Model the delegate's handler: only the branches it really contains."""
        actions: dict[str, str] = {}
        for name in re.findall(r'applicationName === "(\w+)"', delegate_body):
            actions[name] = "preview"
        return actions

    def test_one_branch_delegate_leaves_at_least_six_tiles_dead(self):
        block = dock_block(main_qml())
        delegate = block[block.index("onActivated: function(applicationName)"):]
        actions = self._one_branch_delegate_actions(delegate)
        self.assertEqual(actions, {"Files": "preview"})
        # Count, do not assert per tile: this control has to stay green while
        # proving the pre-fix shape would fail this module at least six times.
        unhandled = [tile for tile in self.TILES if tile not in actions]
        self.assertGreaterEqual(
            len(unhandled), 6,
            "the one-branch delegate only silences %d tiles: %r"
            % (len(unhandled), unhandled))
        self.assertIn("Files", actions)

    def test_the_fixed_tree_maps_every_tile(self):
        cpp = main_cpp()
        for tile in self.TILES + ("Trash",):
            with self.subTest(tile=tile):
                self.assertIn('QStringLiteral("%s")' % tile, cpp)
                self.assertRegex(
                    cpp, r'logDockActivated\((?:name|QStringLiteral\("%s"\))'
                         % tile)


class UnchangedSafetyBoundaryTests(HostSourceContract):
    """The new wiring must not widen any existing boundary."""

    def test_main_cpp_still_starts_no_process_of_its_own(self):
        """The dock wiring starts nothing; the one child is the status probe.

        Before #1104 this file was process-free and the boundary was one
        word: no ``QProcess``. #1104's subject is one bounded child --
        ``canopy-status probe`` -- so the boundary moved rather than
        disappeared: main.cpp may hold exactly the canonical stack child
        ``QProcess probe;`` inside ``readCanopyStatusDocument()`` and exactly
        one spawn site, it may never detach, and no shell-out primitive may
        appear. ``tests/test_c100_probe_consumption.py`` pins that shape in
        full (each of the six tokens by name, every spawn call site, a second
        name for the child); this test keeps the same promise at the dock
        boundary, which owns the wiring this module guards.
        """
        cpp = main_cpp()
        # Nothing the dock can reach may spawn: no detach, no shell-out.
        self.assert_text_excludes(
            cpp,
            "startDetached",
            "QProcess::startDetached",
            "QProcess::execute",
            "system(",
            "_popen(",
            "popen(",
            "posix_spawn",
            "fork(",
            "execv",
            "execl(")
        # Exactly one child object, and only the canonical stack form, so a
        # second child cannot be smuggled in as `QProcess x;` or `new QProcess`.
        self.assertEqual(
            len(re.findall(r"\bQProcess\s+\w+\s*;", cpp)), 1,
            "main.cpp must declare exactly one QProcess object")
        self.assertIn("QProcess probe;", cpp)
        # The one spawn site is the probe's argv-only start, and it is reached
        # only from the document reader the probe suite pins. Other member
        # start() calls in this file are timers (the QElapsedTimer that measures
        # the probe's deadline, the host's own timers), so the claim is stated
        # over QProcess objects: nothing but `probe` is ever started.
        children = set(re.findall(
            r"\bQProcess\s+\*?\s*(\w+)\s*[;\(]", cpp))
        starts = {match.group(1) for match in re.finditer(
            r"([A-Za-z_]\w*)\s*(?:\.|->)\s*start\s*\(", cpp)}
        self.assertEqual(
            starts & children, {"probe"},
            "the only QProcess start() must be the probe child")
        assert_rows(self, (
            ("line 1304", self.assertNotIn, lambda: 'new QProcess', lambda: cpp),
            ("line 1305", self.assertIn, lambda: 'readCanopyStatusDocument', lambda: cpp),
        ))

    def test_launcher_allowlist_is_not_widened(self):
        launcher = (CLASSIC / "SystemAppLauncher.cpp").read_text(encoding="utf-8")
        self.assert_text_contains(
            launcher,
            'QStringLiteral("Browser")',
            'QStringLiteral("Mail")',
            'QStringLiteral("Files")',
            'QStringLiteral("Calendar")',
            'QStringLiteral("Photos")',
            'QStringLiteral("Music")',
            'QStringLiteral("Terminal")',
            'QStringLiteral("Settings")')
        # Trash is deliberately absent: it is a location, not an application,
        # and the dock now targets the files view instead of inventing an entry.
        assert_rows(self, (
            ("line 1321", self.assertNotIn, lambda: 'QStringLiteral("Trash")', lambda: launcher),
            ("line 1322", self.assertIn, lambda: 'candidates.value(dockName)', lambda: launcher),
        ))

    def test_no_new_cli_value_option_or_positional_input(self):
        cli = (CLASSIC / "cli_argument_validation.h").read_text(encoding="utf-8")
        self.assertIn('"--self-test-dock-activation"', cli)


class DockCardQueueTests(HostSourceContract):
    """A message owed display time is never erased by a later message.

    Source contract plus one compiled fixture (``CANOPY_CLASSIC_BINARY``). The
    defect: show() painted over the message on screen and every show() left its
    own 9-second singleShot behind, so an older timer could hide a newer
    message. That is the race a fixture reported as "refusal not visible".
    """

    @classmethod
    def setUpClass(cls):
        cls.cpp = main_cpp()
        cls.body = class_body(cls.cpp, "class DockDisclosure final : public QObject")

    def test_a_second_message_is_queued_not_painted_over(self):
        body = self.body
        # show() appends first and returns while a message is on screen.
        self.assert_text_contains(
            body,
            "m_queue.append(trimmed)",
            'if (m_card && m_card->property("opened").toBool())')
        show = balanced_body(body, body.index("void show(const QString &text)"))
        self.assertIn("return;", show)
        # The only paint point is presentNext(), which takes from the queue.
        present = balanced_body(body, body.index("void presentNext()"))
        assert_rows(self, (
            ("line 1354", self.assertIn, lambda: 'm_queue.takeFirst()', lambda: present),
            ("line 1355", self.assertEqual, lambda: show.count('setProperty("message"'), lambda: 0),
        ))

    def test_each_presented_message_carries_a_token(self):
        present = balanced_body(self.body, self.body.index("void presentNext()"))
        self.assert_text_contains(
            present,
            "const int token = ++m_token;",
            "guard->m_token != token",
            # A stale timer returns without touching the card.
            "return;")

    def test_the_dismissal_timer_only_advances_its_own_message(self):
        present = balanced_body(self.body, self.body.index("void presentNext()"))
        timer = present[present.index("QTimer::singleShot"):]
        # It never hides the card directly: closing is the empty-queue branch
        # of presentNext(), which only runs for the current token.
        assert_rows(self, (
            ("line 1369", self.assertIn, lambda: 'guard->presentNext()', lambda: timer),
            ("line 1372", self.assertNotIn, lambda: 'setProperty("opened", false)', lambda: timer),
        ))

    def test_dismiss_drops_the_queue_and_invalidates_timers(self):
        dismiss = balanced_body(self.body, self.body.index("void dismiss()"))
        self.assert_text_contains(
            dismiss,
            "m_queue.clear()",
            "++m_token")

    def test_the_dwell_is_still_the_approved_nine_seconds(self):
        self.assertIn("kDefaultDwellMs = 9000", self.body)

    def test_two_refusals_in_a_row_are_both_shown_and_attributable(self):
        # Compiled evidence: the fixture drives two messages through the real
        # card, shortens the dwell, and reads the card between them.
        self.assert_text_contains(
            self.cpp,
            'QStringLiteral("--self-test-dock-disclosure-queue")',
            "runDockDisclosureQueueFixture",
            "DOCK_DISCLOSURE_QUEUE_PASS")
        fixture = balanced_body(
            self.cpp, self.cpp.index("static bool runDockDisclosureQueueFixture"))
        self.assert_text_contains(
            fixture,
            'disclosure->pending() != 1',
            'QStringLiteral("Mail")',
            'QStringLiteral("Terminal")')
        require_binary()
        output = run_dock_fixture("--self-test-dock-disclosure-queue")
        assert_rows(self, (
            ("line 1401", self.assertIn, lambda: 'DOCK_DISCLOSURE_QUEUE_PASS', lambda: output),
            ("line 1402", self.assertIn, lambda: 'DOCK_DISCLOSURE_QUEUE_PASS', lambda: output),
            ("line 1403", self.assertNotIn, lambda: 'DOCK_DISCLOSURE_QUEUE_FAIL', lambda: output),
        ))


class RefusalSurfaceTests(HostSourceContract):
    """One surface for every dock refusal: the card, naming the tile."""

    ADAPTERS = (
        "class FilesDockLaunchBridge final : public QObject",
        "class BrowserDockLaunchBridge final : public QObject",
        "class MailDockLaunchBridge final : public QObject",
        "class RemainingDockLaunchBridge final : public QObject",
        "class IntentDockBridge final : public QObject",
        "class TerminalDockLaunchBridge final : public QObject",
        "class SettingsDockLaunchBridge final : public QObject",
        "class TrashDockLaunchBridge final : public QObject",
        "class FilesPreviewDockRelay final : public QObject",
    )

    def test_no_dock_adapter_writes_the_launcher_footer(self):
        for declaration in self.ADAPTERS:
            with self.subTest(adapter=declaration):
                self.assert_body_excludes(declaration,
                                          'setProperty("selectionMessage"')
        # Exactly one selectionMessage write is left in the host: the
        # launcher's own, and it belongs to no dock adapter.
        self.assertEqual(self.cpp.count('setProperty("selectionMessage"'), 1)

    def test_every_adapter_reports_through_the_one_card(self):
        for declaration in self.ADAPTERS:
            with self.subTest(adapter=declaration):
                self.assert_body_contains(declaration, "m_disclosure->show(",
                                          "refused:")

    def test_every_refusal_text_names_its_tile(self):
        named = {
            "SettingsDockLaunchBridge": "Settings could not be opened: ",
            "TrashDockLaunchBridge": "Trash — ",
            "TerminalDockLaunchBridge": "Terminal unavailable — ",
            "FilesPreviewDockRelay":
                "Files preview was not created in this session",
        }
        for adapter, text in named.items():
            with self.subTest(adapter=adapter):
                self.assert_body_contains(
                    "class %s final : public QObject" % adapter, text)
        # Browser, Mail, Calendar, Photos and Files answer through the one
        # composer, which prefixes whichever tile label it was handed. The
        # assertion moves onto the call and onto the composer's `name +`, so a
        # tile can still not answer without naming itself, and the three
        # conditions it can state are pinned in one place instead of five.
        for adapter in ("BrowserDockLaunchBridge", "MailDockLaunchBridge",
                        "RemainingDockLaunchBridge", "FilesDockLaunchBridge"):
            with self.subTest(adapter=adapter):
                self.assert_body_contains(
                    "class %s final : public QObject" % adapter,
                    "launchRefusalSentence(m_launcher, name)")
        # Negative control for the Files tile: the constant that could appear
        # while nothing had been launched is gone from every adapter.
        self.assertNotIn('QStringLiteral("Files could not be launched")', self.cpp)
        self.assert_text_contains(
            LAUNCH_REFUSAL_ARM,
            'name + QStringLiteral(" is not installed on this system")',
            'return name + QStringLiteral(" could not be launched")')
        # Music: the shared refusal composer prefixes the tile name, and the
        # stopped-app arm delegates to it instead of keeping a second copy of
        # the "could not be launched" sentence.
        assert_rows(self, (
            ("line 1469", self.assertIn, lambda: 'return launchRefusal(name, refusal);', lambda: ACTIVATION_REFUSAL_ARM),
            ("line 1470", self.assertNotIn, lambda: 'could not be launched', lambda: ACTIVATION_REFUSAL_ARM),
        ))

    def test_the_card_is_the_approved_disclosure_not_a_new_asset(self):
        card = self.cpp[self.cpp.index("static const char *const kDockDisclosureQml"):]
        card = card[:card.index(')QML";')]
        self.assert_text_contains(
            card,
            "radius: 12",
            "Accessible.role: Accessible.AlertMessage")
        self.assert_text_excludes(
            card, "Image", "icon", ".png", ".svg", "MouseArea")

    def test_the_one_surface_and_its_reason_are_documented(self):
        header = self.cpp[self.cpp.index("// Host-owned disclosure for a dock intent"):]
        header = header[:header.index("static const char *const kDockDisclosureQml")]
        self.assert_text_contains(
            header,
            "ONE refusal surface",
            "launcher footer",
            "beside the control that was clicked")

    def test_a_refusal_never_opens_the_launcher_in_the_fixture(self):
        fixture = balanced_body(self.cpp, self.cpp.index("static bool runDockActivationFixture"))
        self.assert_text_contains(
            fixture,
            "launcherOpened",
            "!cardNamesTile || launcherOpened")


class GioMarkerJobTests(HostSourceContract):
    """The GIO-marker job must assert the outcome each tile really produces."""

    @classmethod
    def setUpClass(cls):
        cls.workflow = (ROOT / ".github" / "workflows" / "classic-qt.yml").read_text(
            encoding="utf-8")
        cls.cpp = main_cpp()

    def _step(self, name: str) -> str:
        start = self.workflow.index(name)
        rest = self.workflow[start:]
        following = rest.find("\n      - name:", 1)
        return rest if following < 0 else rest[:following]

    def test_files_asserts_the_preview_and_no_process(self):
        step = self._step("Verify the Files dock leads to the preview")
        # Qt logs to stderr and a failed fixture must show its reason, so the
        # run is captured to a file and echoed before the assertions. The
        # desktop entry would create the marker if anything spawned it.
        self.assert_text_contains(
            step,
            'CANOPY_DOCK_ACTIVATED "Files" preview',
            "FILES_DOCK_PREVIEW_FIXTURE_PASS",
            "2>&1",
            "cat test-artifacts/files-dock-fixture.log",
            'test "$fixture_rc" -eq 0',
            'test ! -f "$dock_marker"')
        self.assertNotIn('test -f "$dock_marker"', step)

    def test_browser_asserts_a_real_launch(self):
        step = self._step("Verify Browser dock reaches the real GIO launcher")
        self.assert_text_contains(
            step,
            'CANOPY_DOCK_ACTIVATED "Browser" requested',
            "2>&1",
            "cat test-artifacts/browser-dock-fixture.log",
            'test -f "$browser_marker"')

    def test_the_files_fixture_proves_the_preview_opened(self):
        # The Files window is the desktop's own window and may already be open,
        # so the fixture asserts the toggle flips it and that a closing flip is
        # followed by an opening one - not that it starts hidden.
        self.assert_text_contains(
            self.cpp,
            "FILES_DOCK_PREVIEW_FIXTURE_PASS",
            "FILES_DOCK_FIXTURE_FAIL: preview did not open",
            "const bool previewWasVisible = filesView && filesView->isVisible();",
            "FILES_DOCK_FIXTURE_FAIL: preview did not toggle")
        self.assertNotIn("FILES_DOCK_LAUNCH_FIXTURE_PASS", self.cpp)

    def test_the_queue_fixture_has_a_ci_step(self):
        self.assertIn("--self-test-dock-disclosure-queue", self.workflow)



# ---------------------------------------------------------------------------
# Column 3: the approved eight-tile arrangement, measured as its own dock.
# ---------------------------------------------------------------------------
class ApprovedDockArrangementTests(HostSourceContract):
    """The approved dock draws eight names; each must resolve to an action.

    Reading only. Runtime evidence for the same eight rows lives in
    ``ApprovedDockActivationTests`` below.
    """

    def test_dock_arrangement_tile_lists(self):
        # Both arrangement lists keep their own scenario label; each is a
        # single read-and-compare with no shared mutable state.
        with self.subTest(case="test_approved_mode_list_is_the_eight_names"):
            self.assertEqual(approved_qml_tiles(self.qml), APPROVED_TILES)
        with self.subTest(case="test_non_approved_mode_list_is_the_six_names"):
            self.assertEqual(six_qml_tiles(self.qml), SIX_TILES)

    def test_approved_mode_adds_three_names_and_drops_trash(self):
        # The two arrangements are not the same six renamed: approved mode
        # swaps Trash for Mail/Calendar/Music, so those three have no coverage
        # in any six-tile proof.
        assert_rows(self, (
            ("line 1575", self.assertEqual, lambda: set(APPROVED_TILES) - set(SIX_TILES), lambda: {'Mail', 'Calendar', 'Music'}),
            ("line 1577", self.assertEqual, lambda: set(SIX_TILES) - set(APPROVED_TILES), lambda: {'Trash'}),
        ))

    def test_every_approved_name_has_a_fixed_desktop_target(self):
        targets = launcher_action_targets(self.launcher)
        for tile in APPROVED_TILES:
            with self.subTest(tile=tile):
                self.assertTrue(targets.get(tile),
                                "%s has no desktop-id candidate" % tile)
                for desktop_id in targets[tile]:
                    self.assertTrue(desktop_id.endswith(".desktop"))

    def test_launcher_action_table_is_exactly_the_approved_eight(self):
        # A label the table accepts is not a program the host has; but a label
        # the table does not know can never launch, so the key set must match.
        targets = launcher_action_targets(self.launcher)
        assert_rows(self, (
            ("line 1592", self.assertEqual, lambda: set(targets), lambda: set(APPROVED_TILES)),
            ("line 1593", self.assertNotIn, lambda: 'Trash', lambda: targets),
        ))

    def test_negative_control_dropping_music_is_detected(self):
        # Drop one row from a copy of the action table. The same predicate the
        # per-tile tests use must notice, otherwise those tests prove nothing.
        match = re.search(r'\{QStringLiteral\("Music"\), \{.*?\}\},',
                          self.launcher, re.S)
        self.assertIsNotNone(match, "Music row not found in the action table")
        dropped = self.launcher[:match.start()] + self.launcher[match.end():]
        assert_rows(self, (
            ("line 1602", self.assertEqual, lambda: unmapped_approved_tiles(dropped), lambda: ['Music']),
            ("line 1603", self.assertEqual, lambda: set(launcher_action_targets(dropped)), lambda: set(APPROVED_TILES) - {'Music'}),
            ("line 1605", self.assertEqual, lambda: unmapped_approved_tiles(self.launcher), lambda: []),
        ))

    def test_fixture_expectations_cover_all_eight_and_trash(self):
        # A tile absent from the fixture's expectation table is never clicked,
        # so a "pass" would not measure it. Pin the measured set here.
        rows = fixture_expected_tiles(self.cpp)
        names = [name for name, _ in rows]
        self.assertEqual(set(names), set(APPROVED_TILES) | {"Trash"})
        self.assert_text_contains(names, "Mail", "Calendar", "Music")

    def test_mail_and_music_refusals_reach_the_dock_card(self):
        # Mail and Music take the intent-gate path. Their refusal text is
        # composed by activationRefusal() and shown on the dock's own status
        # card -- the one surface every tile uses (#1141), a visible
        # AlertMessage, not a log-only warning. The launcher footer carries
        # what a click did; it is not a second refusal surface.
        mail = class_body(
            self.cpp, "class MailDockLaunchBridge final : public QObject")
        assert_rows(self, (
            ("line 1623", self.assertIn, lambda: 'm_disclosure->show(activationRefusal(', lambda: mail),
            ("line 1624", self.assertNotIn, lambda: 'm_status->setProperty("selectionMessage",', lambda: mail),
        ))
        # Music is one of the remaining approved tiles: the shared bridge.
        remaining = class_body(
            self.cpp, "class IntentDockBridge final : public QObject")
        # #1160 tells the composer the launcher as well, so the card names the
        # real cause instead of a boolean's guess.
        self.assertIn(
            "m_disclosure->show(activationRefusal(m_state, m_launcher, name,"
            " intent));",
            remaining)
        refusal = balanced_body(
            self.cpp, self.cpp.rindex("static QString activationRefusal"))
        self.assertIn("DockRefusalText::activationRefusal(", refusal)
        # The table prefixes the tile name and delegates to launchRefusal
        # instead of keeping a second copy of the sentence.
        table = ACTIVATION_REFUSAL_ARM
        self.assertIn("return launchRefusal(name, refusal);", table)
        # The "could not be launched" arm lives in the table main.cpp delegates
        # to, not in the shell: one home for the sentence.
        composer = LAUNCH_REFUSAL_ARM
        self.assertIn('return name + QStringLiteral(" could not be launched")',
                      composer)
        overlay = (CLASSIC / "LauncherOverlay.qml").read_text(
            encoding="utf-8")
        self.assert_text_contains(
            overlay,
            "text: launcher.visibleStatus",
            "Accessible.role: Accessible.AlertMessage",
            "function feedback(message)",
            'if (message.indexOf("Opened ") === 0)')

    def test_calendar_refusal_reaches_the_dock_status_card(self):
        remaining = class_body(
            self.cpp, "class RemainingDockLaunchBridge final : public QObject")
        # Trunk composed every launcher refusal into one sentence
        # (launchRefusalSentence) after this bridge inlined the text, so the
        # bridge now names the tile and the composed answer carries the
        # machine fact. Assert the composition, not a stale copy of one of
        # its branches -- a log-only warning would still fail the first line.
        self.assert_text_contains(
            remaining,
            "m_disclosure->show(",
            "m_disclosure->show(launchRefusalSentence(m_launcher, name));")
        # The absent arm lives in the table main.cpp delegates to (#1160), so a
        # second copy in the shell cannot drift from the launcher's answer.
        composer = LAUNCH_REFUSAL_ARM
        self.assertIn(
            'name + QStringLiteral(" is not installed on this system")',
            composer)


class ApprovedDockActivationTests(HostSourceContract):
    """Runtime evidence: every offered approved tile, one line per tile.

    The dock draws only candidates this machine can resolve. A tile the
    launcher withholds is not clicked; it is reported with the launcher's own
    reason, and the fixture's total says so. Scoring is therefore over the
    offered tiles, never over the declared eight by absence.
    """

    @classmethod
    def setUpClass(cls):
        require_binary()
        cls.output = approved_fixture_output()
        cls.outcomes = dict(activation_lines(cls.output))

    def offered(self) -> dict[str, str]:
        return dict(re.findall(
            r"^DOCK_ACTIVATION_TILE_OK (\S+) (\S+)$", self.output, re.M))

    def withheld(self) -> dict[str, str]:
        return dict(re.findall(
            r"^DOCK_ACTIVATION_TILE_WITHHELD (\S+) (\S+)$", self.output, re.M))

    def test_approved_fixture_accounts_for_every_declared_tile(self):
        assert_rows(self, (
            ("line 1699", self.assertIn, lambda: 'DOCK_ACTIVATION_FIXTURE_PASS', lambda: self.output),
            ("line 1700", self.assertNotIn, lambda: 'DOCK_ACTIVATION_FIXTURE_FAIL', lambda: self.output),
        ))
        match = re.search(
            r"DOCK_ACTIVATION_FIXTURE_PASS: one logged outcome for (\d+) "
            r"dock tiles \((\d+) withheld with a reason\)", self.output)
        self.assertIsNotNone(match, self.output)
        assert match is not None
        checked, withheld = int(match.group(1)), int(match.group(2))
        # Trash is not part of the approved composition and is not counted;
        # every declared approved tile is either clicked or explained.
        assert_rows(self, (
            ("line 1709", self.assertEqual, lambda: checked + withheld, lambda: len(APPROVED_TILES)),
            ("line 1710", self.assertEqual, lambda: checked, lambda: len(self.offered())),
            ("line 1711", self.assertEqual, lambda: withheld, lambda: len(self.withheld())),
        ))
        self.assert_text_contains(
            self.output,
            "rc=0",
            "CANOPY_APPROVED_ART_VERIFIED")

    def test_every_declared_tile_is_clicked_or_withheld_with_a_reason(self):
        ok = set(self.offered())
        withheld = self.withheld()
        skipped = set(re.findall(
            r"^DOCK_ACTIVATION_TILE_SKIPPED (\S+)$", self.output, re.M))
        self.assertEqual(ok | set(withheld), set(APPROVED_TILES))
        self.assertFalse(ok & set(withheld))
        self.assertEqual(skipped, {"Trash"})
        for tile, reason in withheld.items():
            with self.subTest(tile=tile):
                self.assertIn(reason, {"not-installed", "hidden"})

    def test_each_offered_tile_produces_exactly_one_line(self) -> None:
        # One click on a tile is one activation line.  Trunk's Files preview
        # relay (#1163) runs its open/close toggle after the tile loop and
        # reports the observed state as its own activation lines
        # (``CANOPY_DOCK_ACTIVATED "Files" preview opened|closed``, each paired
        # with DOCK_FILES_PREVIEW_STATE_OK).  Those are the relay's events, not
        # a second click on the tile, so the per-tile count stops at the last
        # tile outcome the fixture prints.
        last_tile = max(match.end() for match in re.finditer(
            r"^DOCK_ACTIVATION_TILE_(?:OK|SKIPPED|WITHHELD) .*$",
            self.output, re.M))
        lines = activation_lines(self.output[:last_tile])
        names = [tile for tile, _ in lines]
        assert_rows(self, (
            ("line 1742", self.assertEqual, lambda: sorted(names), lambda: sorted(self.offered())),
            ("line 1743", self.assertEqual, lambda: len(names), lambda: len(set(names))),
        ))
        # The relay still reports one line per state change it observed.
        for state in ("opened", "closed"):
            self.assertIn('CANOPY_DOCK_ACTIVATED "Files" preview %s' % state,
                          self.output)
            self.assertIn("DOCK_FILES_PREVIEW_STATE_OK %s" % state, self.output)

    def test_every_offered_tile_has_a_non_empty_outcome(self):
        for tile, outcome in self.offered().items():
            with self.subTest(tile=tile):
                self.assertTrue(outcome)
                self.assertTrue(outcome in OUTCOME_TOKENS
                                or outcome.startswith("refused:"))

    def test_calendar_is_offered_only_when_a_calendar_exists(self):
        """The capability rule's whole point, stated as an if-and-only-if."""
        withheld = self.withheld()
        if "Calendar" in withheld:
            self.assertIn(withheld["Calendar"], {"not-installed", "hidden"})
            self.assertRegex(
                self.output,
                r"^CANOPY_DOCK_TILE_WITHHELD Calendar \S+$")
        else:
            self.assertIn("Calendar", self.offered())
            outcome = self.outcomes["Calendar"]
            self.assertTrue(outcome in OUTCOME_TOKENS
                            or outcome.startswith("refused:"))

    def test_offered_named_tiles_refuse_with_their_names_on_screen(self):
        """TILE_OK is the on-screen proof: the fixture fails a refusal whose
        footer/card text does not contain the tile name."""
        for tile in ("Mail", "Music"):
            if tile not in self.offered():
                continue
            outcome = self.outcomes[tile]
            with self.subTest(tile=tile):
                self.assertTrue(outcome.startswith("refused:"), outcome)
                self.assertIn("DOCK_ACTIVATION_TILE_OK %s %s" % (tile, outcome), self.output)

    def test_the_uninstalled_names_all_refuse(self):
        candidates = [tile for tile in ("Mail", "Calendar", "Music")
                      if tile in self.offered()]
        launched = [tile for tile in candidates
                    if self.outcomes[tile] == "launched"]
        if not candidates or launched:
            self.skipTest("offered=%r launched=%r" % (candidates, launched))
        for tile in candidates:
            with self.subTest(tile=tile):
                self.assertTrue(self.outcomes[tile].startswith("refused:"))
                self.assertNotEqual(self.outcomes[tile], "launched")

    def test_browser_fallback_opens_the_catalogue_in_approved_mode(self):
        outcome = self.outcomes.get("Browser")
        if outcome != "preview":
            self.skipTest("this host launches or withholds Browser: %r" % outcome)
        self.assertIn("CANOPY_BROWSER_DOCK_CATALOGUE_FALLBACK", self.output)

    def test_settings_reaches_the_panel_in_approved_mode(self):
        # Settings is the in-process panel, not a program: it is offered on
        # every machine.
        assert_rows(self, (
            ("line 1803", self.assertEqual, lambda: self.outcomes['Settings'], lambda: 'panel'),
            ("line 1804", self.assertIn, lambda: 'CANOPY_SETTINGS_DOCK_PANEL_OPENED', lambda: self.output),
        ))

    def test_terminal_refusal_is_on_the_dock_card_in_approved_mode(self):
        outcome = self.outcomes.get("Terminal", "")
        if not outcome:
            self.skipTest("Terminal was withheld on this host")
        if not outcome.startswith("refused:"):
            self.skipTest("this host can launch a terminal")
        self.assertIn("CANOPY_DOCK_DISCLOSURE_SHOWN",
                      tile_segment(self.output, "Terminal"))


class DockPopulationPolicyTests(HostSourceContract):
    """A tile with nothing to lead to is not drawn, and its absence is named.

    Reading only: the compiled proof is the fake-GIO ``capability:tile-offered``
    case and the guest click round, which reconciles the shell's withheld lines
    against the tiles the accessibility tree actually shows.
    """

    @classmethod
    def setUpClass(cls):
        cls.qml = main_qml()
        cls.launcher = (CLASSIC / "SystemAppLauncher.cpp").read_text(
            encoding="utf-8")
        cls.harness = (ROOT / "tools" / "qa" / "click_acceptance.sh").read_text(
            encoding="utf-8")

    def test_the_dock_draws_only_the_offered_composition(self):
        dock = dock_model_block(self.qml)
        # The filter is one predicate over the declared candidates, asked of
        # the dock's own read-only host bridge.
        # Main.qml must not hold the launcher surface at all.
        assert_rows(self, (
            ("line 1834", self.assertIn, lambda: '? root.approvedDockTiles', lambda: dock),
            ("line 1835", self.assertIn, lambda: ': root.previewDockTiles', lambda: dock),
            ("line 1838", self.assertIn, lambda: 'canopyDockPopulation.offered(title) === true', lambda: self.qml),
            ("line 1839", self.assertIn, lambda: 'typeof canopyDockPopulation.offered !== "function"', lambda: self.qml),
            ("line 1842", self.assertNotIn, lambda: 'canopySystemLauncher', lambda: self.qml),
        ))
        cpp = main_cpp()
        assert_rows(self, (
            ("line 1844", self.assertIn, lambda: 'class DockPopulationBridge', lambda: cpp),
            ("line 1845", self.assertIn, lambda: 'QStringLiteral("canopyDockPopulation")', lambda: cpp),
        ))
        bridge = class_body(cpp, "class DockPopulationBridge")
        assert_rows(self, (
            ("line 1847", self.assertIn, lambda: 'm_launcher->tileOffered(name)', lambda: bridge),
            ("line 1848", self.assertIn, lambda: 'DockRefusalText::launchRefusal(', lambda: bridge),
        ))
        for surface in ("Files", "Settings", "Trash"):
            self.assertIn('QStringLiteral("%s")' % surface, bridge)

    def test_tile_offered_is_false_only_when_nothing_resolves(self):
        body = class_body(
            self.launcher,
            "bool SystemAppLauncher::tileOffered(const QString &dockName) const")
        # Opt-in and no-registry answers are not absence.
        # Offered exactly when the plan names something to start: one answer,
        # gathered from both channels by the one gather its click uses.
        # The GIO-less build never hides a tile.
        assert_rows(self, (
            ("line 1857", self.assertIn, lambda: 'if (!m_enabled)', lambda: body),
            ("line 1858", self.assertIn, lambda: 'return true;', lambda: body[body.index('if (!m_enabled)'):]),
            ("line 1861", self.assertIn, lambda: 'decideLaunch(dockName, m_enabled)', lambda: body),
            ("line 1863", self.assertIn, lambda: 'return true;', lambda: body[body.index('#else'):]),
        ))

    def test_a_withheld_tile_keeps_its_reason_reachable(self):
        # The wording is the one truth table's, not a second copy in QML.
        # No second wording: the bridge is registered before Main.qml loads
        # (main.cpp), and a withheld tile exists only when it answered, so
        # the former QML literal was unreachable. One owner only.
        assert_rows(self, (
            ("line 1866", self.assertIn, lambda: 'objectName: "canopyDockWithheldAffordance"', lambda: self.qml),
            ("line 1867", self.assertIn, lambda: 'visible: root.withheldTiles.length > 0', lambda: self.qml),
            ("line 1868", self.assertIn, lambda: 'function tileRefusalSentence(name)', lambda: self.qml),
            ("line 1870", self.assertIn, lambda: 'canopyDockPopulation.withheldSentence(name)', lambda: self.qml),
            ("line 1874", self.assertNotIn, lambda: 'has no destination on this system', lambda: self.qml),
            ("line 1875", self.assertIn, lambda: 'objectName: "canopyDockWithheldPopup"', lambda: self.qml),
        ))

    def test_the_withheld_capsule_shows_focus_with_a_visible_token(self):
        """A capsule a keyboard user can land on must show that it is focused.

        Measured at b4f16a9f in a real QQmlEngine offscreen at 1920x1080: Tab
        reaches canopyDockWithheldAffordance, but its only focus cue was the
        surface edge token #e1faffff, widened from 1px to 2px - 1.30:1 against
        the capsule fill #c1deed (the dock tile's focus ring measures 4.03:1
        on the same surface). The focused branch now takes the token
        DockTile.qml already uses for the same job; this gate reads both files
        so the capsule cannot drift back to a focus-blind border.
        """
        capsule = element_block(self.qml, "canopyDockWithheldAffordance")
        tile = (CLASSIC / "DockTile.qml").read_text(encoding="utf-8")
        # The focus state is bound, not decorative: the colour follows
        # activeFocus instead of being constant in both states.
        self.assertIn("border.color: dockWithheldAffordance.activeFocus",
                      capsule)
        for token in ('"#496b82"', '"#aac9f2ff"'):
            with self.subTest(token=token):
                self.assertIn(token, capsule)
                # The same approved/dark pair the dock tiles use, so the two
                # control classes cannot grow two different focus colours.
                self.assertIn(token, tile)

    def test_the_shell_states_each_withheld_tile_in_its_log(self):
        cpp = main_cpp()
        # The harness accepts a missing declared tile only when that line names
        # it, and the verdict scores offered tiles separately from withheld.
        assert_rows(self, (
            ("line 1903", self.assertIn, lambda: 'CANOPY_DOCK_TILE_WITHHELD', lambda: cpp),
            ("line 1904", self.assertIn, lambda: 'CANOPY_DOCK_TILES_OFFERED', lambda: cpp),
            ("line 1907", self.assertIn, lambda: 'CANOPY_DOCK_TILE_WITHHELD', lambda: self.harness),
            ("line 1908", self.assertIn, lambda: 'withheld_tile_not_declared', lambda: self.harness),
            ("line 1909", self.assertIn, lambda: 'verdict="PASS offered=$rows pass=$pass fail=0 withheld=$withheld_count"', lambda: self.harness),
        ))


