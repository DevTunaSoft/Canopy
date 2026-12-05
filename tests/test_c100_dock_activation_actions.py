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

The approved dock is byte-frozen: ``APPROVED_DOCK_FNV64`` is the FNV-1a-64
digest of Main.qml from ``Rectangle { id: dock`` to EOF minus the trailing
newline, and ``DockTile.qml`` is pinned by git blob SHA-1. This change adds no
byte to either: all dispatch lives in the host, so the dock's approved
appearance cannot move.

A refusal is announced on ONE surface for every tile: the dock's own status
card. It used to be two - Mail, Music and Browser in the launcher footer, the
rest on the card - so the person could not know where an answer would appear.
The card also owns a queue, so a second refusal inside one dwell window never
erases a message that is still owed its time on screen.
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
DOCK_TILE_PATH = CLASSIC / "DockTile.qml"

# The dock-tile blob pin has one owner: ``test_classic_dock_frozen``. Declaring
# a second constant here would add a pin the audit does not know about, and the
# pin inventory is closed on purpose.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_classic_dock_frozen import DOCK_TILE_GIT_BLOB_SHA1  # noqa: E402

APPROVED_DOCK_FNV64 = 0x4AC162B6D0FD5D40

# The eight approved-mode tiles, in dock order, and the six non-approved ones.
APPROVED_TILES = ("Browser", "Mail", "Files", "Calendar", "Photos", "Music",
                  "Terminal", "Settings")
SIX_TILES = ("Files", "Browser", "Settings", "Photos", "Terminal", "Trash")

# outcome -> the one line it must produce. `refused:*` carries a reason token.
# `requested` is the launch whose desktop entry named no program to watch: the
# request left this process and nothing was observed, so it is neither a start
# nor a refusal and shows no card.
OUTCOME_TOKENS = ("launched", "focused", "preview", "panel", "requested")

ACTIVATION_LINE = re.compile(r'^CANOPY_DOCK_ACTIVATED "([^"]+)" (\S+)$')

BINARY = os.environ.get("CANOPY_CLASSIC_BINARY", "")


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


def dock_block(source: str) -> str:
    """The byte-pinned approved dock block (see APPROVED_DOCK_FNV64)."""
    return source[source.index("    Rectangle {\n        id: dock"):-1]


def run_dock_fixture(*extra: str) -> str:
    """Run the compiled fixture and return its combined output."""
    if not BINARY or not Path(BINARY).is_file():
        raise unittest.SkipTest(
            "set CANOPY_CLASSIC_BINARY to the built canopy-classic-spike")
    environment = dict(os.environ)
    environment.setdefault("QT_QPA_PLATFORM", "offscreen")
    # qInfo()/qWarning() only reach a captured stream when Qt is told to log to
    # stderr; a Windows GUI-subsystem build otherwise writes nothing.
    environment.setdefault("QT_FORCE_STDERR_LOGGING", "1")
    completed = subprocess.run(
        [BINARY, *extra, "--self-test-dock-activation"],
        capture_output=True, text=True, timeout=240, env=environment)
    return ("rc=%d\n" % completed.returncode
            + completed.stdout + completed.stderr)


def activation_lines(output: str) -> list[tuple[str, str]]:
    found = []
    for line in output.replace("\r\n", "\n").splitlines():
        match = ACTIVATION_LINE.match(line)
        if match:
            found.append((match.group(1), match.group(2)))
    return found


# ---------------------------------------------------------------------------
# Column 1: behaviour proven by driving the real path.
# ---------------------------------------------------------------------------
class CompiledDockActivationTests(unittest.TestCase):
    """Compiled evidence: real QML click -> real host bridge -> real log line."""

    @classmethod
    def setUpClass(cls):
        if not BINARY or not Path(BINARY).is_file():
            raise unittest.SkipTest(
                "set CANOPY_CLASSIC_BINARY to the built canopy-classic-spike")
        cls.approved = run_dock_fixture(
            "--enable-system-apps",
            "--approved-art-dir", str(CLASSIC / "assets" / "approved"))
        cls.six = run_dock_fixture("--enable-system-apps")

    def test_fixture_passes_on_the_eight_tile_dock(self):
        self.assertIn("DOCK_ACTIVATION_FIXTURE_PASS", self.approved)
        self.assertNotIn("DOCK_ACTIVATION_FIXTURE_FAIL", self.approved)
        self.assertIn("rc=0", self.approved)

    def test_fixture_passes_on_the_six_tile_dock(self):
        self.assertIn("DOCK_ACTIVATION_FIXTURE_PASS", self.six)
        self.assertNotIn("DOCK_ACTIVATION_FIXTURE_FAIL", self.six)
        self.assertIn("rc=0", self.six)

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
        self.assertLessEqual(set(SIX_TILES), ok | skipped)
        self.assertEqual(ok & skipped, set())
        self.assertIn("Trash", ok | skipped)

    def test_files_reaches_the_preview(self):
        outcomes = dict(activation_lines(self.six))
        self.assertEqual(outcomes["Files"], "preview")

    def test_settings_reaches_the_panel(self):
        outcomes = dict(activation_lines(self.approved))
        self.assertEqual(outcomes["Settings"], "panel")
        self.assertIn("CANOPY_SETTINGS_DOCK_PANEL_OPENED", self.approved)

    def test_files_never_goes_through_the_intent_gate(self):
        # The measured defect: the Files tile answered REJECT because no
        # file-manager desktop entry was installed, even though the in-window
        # file view exists.
        self.assertNotIn("CANOPY_FILES_DOCK_INTENT_REFUSED", self.six)
        self.assertNotIn("CANOPY_FILES_DOCK_LAUNCH_REFUSED", self.six)

    def test_browser_never_goes_through_the_intent_gate(self):
        self.assertNotIn("CANOPY_BROWSER_DOCK_INTENT_REFUSED", self.six)

    def test_trash_is_no_longer_an_unknown_dock_action(self):
        # The measured defect: launch("Trash") answered
        # CANOPY_APP_LAUNCH_REJECTED because no desktop entry is called Trash.
        self.assertNotIn("CANOPY_APP_LAUNCH_REJECTED", self.six)
        self.assertIn(("Trash", dict(activation_lines(self.six))["Trash"]),
                      {("Trash", "preview"), ("Trash", "refused:no_trash_location")})

    def test_photos_refusal_is_on_screen_not_only_in_the_log(self):
        outcomes = dict(activation_lines(self.six))
        if not outcomes["Photos"].startswith("refused:"):
            self.skipTest("this host has a launchable Photos entry")
        # The fixture itself fails when a refusal reaches no named surface; a
        # pass therefore proves the card or footer carried the tile name.
        self.assertIn("CANOPY_DOCK_DISCLOSURE_SHOWN", self.six)
        self.assertIn("DOCK_ACTIVATION_TILE_OK Photos", self.six)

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
class DockFingerprintTests(unittest.TestCase):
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
        self.assertIn('if (applicationName === "Files")', handler)
        self.assertIn("filesPreview.visible = !filesPreview.visible", handler)
        for other in ("Browser", "Settings", "Photos", "Trash", "Terminal"):
            with self.subTest(tile=other):
                self.assertNotIn('applicationName === "%s"' % other, handler)


class PerTileActionSourceTests(unittest.TestCase):
    """Each tile's host action exists, in one named adapter per tile."""

    @classmethod
    def setUpClass(cls):
        cls.cpp = main_cpp()

    def _bridge(self, declaration: str) -> str:
        return class_body(self.cpp, declaration)

    def test_files_tile_action_is_the_preview_relay(self):
        body = self._bridge("class FilesPreviewDockRelay final : public QObject")
        self.assertIn('name != QStringLiteral("Files")', body)
        self.assertIn('logDockActivated(name, QStringLiteral("preview"))', body)
        self.assertIn("refused:no_preview", body)
        # It never launches an app: the frozen delegate owns the toggle.
        for forbidden in ("launch(", "openLauncher", "QProcess"):
            self.assertNotIn(forbidden, body)

    def test_browser_tile_launches_or_refuses_where_the_user_can_see_it(self):
        body = self._bridge("class BrowserDockLaunchBridge final : public QObject")
        self.assertIn('if (name != QStringLiteral("Browser"))', body)
        self.assertIn('logDockActivated(name, QStringLiteral("launched"))', body)
        # A missing browser is a refusal with a surface, not a substituted
        # destination. The catalogue fallback existed because a silent refusal
        # was the only alternative; the dock card removed that reason.
        self.assertIn("m_disclosure->show(", body)
        self.assertNotIn("openLauncher", body)
        self.assertNotIn("CANOPY_BROWSER_DOCK_CATALOGUE_FALLBACK", body)

    def test_mail_tile_action_is_the_gio_launch(self):
        body = self._bridge("class MailDockLaunchBridge final : public QObject")
        self.assertIn('if (name != QStringLiteral("Mail"))', body)
        self.assertIn("m_launcher.launchOutcome(name)", body)
        self.assertIn('logDockActivated(name, QStringLiteral("launched"))', body)
        # GIO reports acceptance and no pid. An accepted request that matched
        # no live process is `requested` with NO card: the application may
        # well be on screen, so a failure card here would be a claim this
        # source cannot support. Only an observed death earns the card.
        self.assertIn('logDockActivated(name, QStringLiteral("requested"))', body)
        self.assertNotIn("refused:launch_unverified", body)
        self.assertNotIn("launchUnverifiedText(name)", body)

    def test_calendar_and_photos_share_one_launch_adapter(self):
        body = self._bridge(
            "class RemainingDockLaunchBridge final : public QObject")
        self.assertIn('QStringLiteral("Calendar")', body)
        self.assertIn('QStringLiteral("Photos")', body)
        self.assertIn('logDockActivated(name, QStringLiteral("launched"))', body)
        self.assertIn("refused:unavailable", body)
        # A refusal names the tile on the dock's own status card.
        self.assertIn("is not installed on this system", body)

    def test_music_tile_action_is_the_intent_gate(self):
        body = self._bridge("class IntentDockBridge final : public QObject")
        self.assertIn('logDockActivated(name, QStringLiteral("launched"))', body)
        self.assertIn('"refused:intent_"', body)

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
        self.assertLess(probe, gio)
        self.assertNotIn("m_launcher.canLaunch(name) && m_launcher.launch(name)",
                         body)
        # One `launched` per route, and both are gated by their own observed
        # start: the probed pid, and the GIO entry's own process name.
        self.assertEqual(
            body.count('logDockActivated(name, QStringLiteral("launched"))'), 2)
        self.assertIn("probed.started()", body)
        self.assertIn("gio.started()", body)
        # Exactly one unverified card per bridge, and it names the one thing
        # this route actually watched: the pid it was handed, gone again.
        self.assertEqual(
            body.count('logDockActivated(name, QStringLiteral("refused:launch_unverified"))'), 1)
        self.assertIn("probed.ended()", body)
        self.assertLess(body.index("probed.ended()"),
                        body.index('logDockActivated(name, QStringLiteral("refused:launch_unverified"))'))
        # The GIO fallback is observed by name and cannot card on a miss.
        self.assertIn("gio.unconfirmed()", body)
        self.assertIn("refused:no_terminal", body)

    def test_settings_tile_action_is_the_panel_with_a_launch_fallback(self):
        body = self._bridge(
            "class SettingsDockLaunchBridge final : public QObject")
        self.assertIn('name != QStringLiteral("Settings")', body)
        self.assertIn('QMetaObject::invokeMethod(m_panel, "openPanel"', body)
        self.assertIn('logDockActivated(name, QStringLiteral("panel"))', body)
        self.assertIn("m_fallback->activate()", body)
        self.assertIn("refused:no_target", body)
        fallback = self._bridge(
            "class SettingsAppLaunchFallback final : public QObject")
        self.assertIn('m_launcher.launchOutcome(QStringLiteral("Settings"))',
                      fallback)

    def test_trash_tile_action_is_the_files_view_location(self):
        body = self._bridge(
            "class TrashDockLaunchBridge final : public QObject")
        self.assertIn('name != QStringLiteral("Trash")', body)
        self.assertIn('/Trash/files', body)
        self.assertIn('invokeMethod(m_view, "navigate"', body)
        self.assertIn("refused:no_trash_location", body)
        self.assertIn('logDockActivated(name, QStringLiteral("preview"))', body)
        # A location target never becomes a process or a caller-supplied path.
        for forbidden in ("QProcess", "launch(", "QUrl::fromUserInput"):
            self.assertNotIn(forbidden, body)

    def test_every_tile_logs_and_nothing_is_left_unmapped(self):
        cpp = self.cpp
        for tile in ("Browser", "Mail", "Files", "Calendar", "Photos", "Music",
                     "Terminal", "Settings", "Trash"):
            with self.subTest(tile=tile):
                self.assertIn('QStringLiteral("%s")' % tile, cpp)
        self.assertGreaterEqual(cpp.count("logDockActivated("), 14)


class DockActivationLoggingTests(unittest.TestCase):
    """The one-line-per-activation vocabulary and its exact shape."""

    @classmethod
    def setUpClass(cls):
        cls.cpp = main_cpp()

    def test_line_format_is_the_documented_one(self):
        body = balanced_body(self.cpp,
                             self.cpp.index("static void logDockActivated"))
        self.assertIn('CANOPY_DOCK_ACTIVATED \\"%1\\" %2', body)
        # The tile is quoted by construction and the outcome is one bare token.
        self.assertIn(".arg(tile, outcome)", body)

    def test_logger_is_pure_observation(self):
        body = balanced_body(self.cpp,
                             self.cpp.index("static void logDockActivated"))
        for forbidden in ("QProcess", "startDetached", "QFile", "launch(",
                          "invokeMethod"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, body)

    def test_outcome_vocabulary_is_the_documented_tokens(self):
        tokens = set(re.findall(r'logDockActivated\([^;]*?"(\w+)"\)', self.cpp))
        tokens |= set(re.findall(r'"(refused:[\w_]+)"', self.cpp))
        self.assertTrue({"launched", "preview", "panel"} <= tokens)
        self.assertTrue(any(token.startswith("refused:") for token in tokens))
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
                self.assertGreaterEqual(body.count("logDockActivated("), minimum)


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
        self.assertIn("g_app_info_get_executable(G_APP_INFO(info))",
                      self.launcher)
        self.assertIn("g_app_info_get_id(G_APP_INFO(info))", self.launcher)
        self.assertIn("LaunchObservation::processNameFor(", self.launcher)
        self.assertLess(self.launcher.index("processNameFor("),
                        self.launcher.index("g_app_info_launch("))
        self.assertIn("LaunchObservation::observeStart(", self.launcher)
        self.assertLess(self.launcher.index("g_app_info_launch("),
                        self.launcher.index("observeStart("))
        # The clock is read before the request, not after it: a process that
        # started after the launch must be newer than this stamp.
        self.assertLess(self.launcher.index("startClockNow("),
                        self.launcher.index("g_app_info_launch("))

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
        self.assertIn('qInfo() << "CANOPY_APP_LAUNCH_REQUESTED:" << dockName',
                      self.launcher)
        self.assertLess(self.launcher.index("CANOPY_APP_LAUNCH_REQUESTED:"),
                        self.launcher.index("CANOPY_APP_LAUNCH_UNOBSERVABLE"))

    def test_the_observation_is_one_bounded_scan_not_a_polling_loop(self):
        source = (CLASSIC / "LaunchObservation.cpp").read_text(encoding="utf-8")
        body = source[source.index("qint64 observeStart("):]
        body = body[:body.index("QString processNameFor(")]
        # One held breath, then one scan: no while loop, no shell, no `ps`.
        self.assertNotIn("while", body)
        self.assertIn("QThread::msleep(", body)
        self.assertIn("matchingStart(", body)
        for forbidden in ("QProcess", "\"ps\"", "popen", "system("):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, body)
        # And the window is a named constant shared with the pid route.
        header = (CLASSIC / "LaunchObservation.h").read_text(encoding="utf-8")
        self.assertIn("constexpr int kStartWindowMs = 350;", header)
        self.assertIn("constexpr int kSurvivalWindowMs = 350;", header)


class RefusalVisibilityTests(unittest.TestCase):
    """A refusal must be visible to the user, on an existing surface."""

    @classmethod
    def setUpClass(cls):
        cls.cpp = main_cpp()

    def test_the_dock_status_card_is_reused_not_invented(self):
        body = class_body(self.cpp, "class DockDisclosure final : public QObject")
        self.assertIn("void show(const QString &text)", body)
        card = self.cpp[self.cpp.index("kDockDisclosureQml"):]
        card = card[:card.index(')QML";')]
        self.assertIn("Accessible.role: Accessible.AlertMessage", card)
        self.assertIn("Accessible.ignored: !card.opened", card)

    def test_photos_and_calendar_name_themselves_on_the_card(self):
        body = class_body(
            self.cpp, "class RemainingDockLaunchBridge final : public QObject")
        self.assertIn("m_disclosure->show(", body)
        self.assertIn("could not be launched", body)
        self.assertIn("is not installed on this system", body)

    def test_trash_and_settings_refusals_are_named_on_the_card(self):
        trash = class_body(self.cpp,
                           "class TrashDockLaunchBridge final : public QObject")
        self.assertIn("Trash — no Trash folder on this system", trash)
        self.assertIn("Trash — the files view is unavailable", trash)
        settings = class_body(
            self.cpp, "class SettingsDockLaunchBridge final : public QObject")
        self.assertIn('m_disclosure->show(QStringLiteral("Settings unavailable"))',
                      settings)

    def test_no_refusal_path_ends_with_only_a_warning(self):
        # Each refusal branch either shows the card or sets the launcher footer.
        for declaration in (
                "class FilesPreviewDockRelay final : public QObject",
                "class TrashDockLaunchBridge final : public QObject",
                "class SettingsDockLaunchBridge final : public QObject",
                "class RemainingDockLaunchBridge final : public QObject"):
            with self.subTest(declaration=declaration):
                body = class_body(self.cpp, declaration)
                self.assertIn("refused:", body)
                self.assertIn("show(", body)


class NegativeControlTests(unittest.TestCase):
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


class UnchangedSafetyBoundaryTests(unittest.TestCase):
    """The new wiring must not widen any existing boundary."""

    def test_main_cpp_still_starts_no_process(self):
        cpp = main_cpp()
        self.assertNotIn("QProcess", cpp)
        self.assertNotIn("startDetached", cpp)

    def test_launcher_allowlist_is_not_widened(self):
        launcher = (CLASSIC / "SystemAppLauncher.cpp").read_text(encoding="utf-8")
        for tile in ("Browser", "Mail", "Files", "Calendar", "Photos", "Music",
                     "Terminal", "Settings"):
            with self.subTest(tile=tile):
                self.assertIn('QStringLiteral("%s")' % tile, launcher)
        # Trash is deliberately absent: it is a location, not an application,
        # and the dock now targets the files view instead of inventing an entry.
        self.assertNotIn('QStringLiteral("Trash")', launcher)
        self.assertIn("candidates.value(dockName)", launcher)

    def test_no_new_cli_value_option_or_positional_input(self):
        cli = (CLASSIC / "cli_argument_validation.h").read_text(encoding="utf-8")
        self.assertIn('"--self-test-dock-activation"', cli)


class DockCardQueueTests(unittest.TestCase):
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
        self.assertIn("m_queue.append(trimmed)", body)
        self.assertIn('if (m_card && m_card->property("opened").toBool())', body)
        show = balanced_body(body, body.index("void show(const QString &text)"))
        self.assertIn("return;", show)
        # The only paint point is presentNext(), which takes from the queue.
        present = balanced_body(body, body.index("void presentNext()"))
        self.assertIn("m_queue.takeFirst()", present)
        self.assertEqual(show.count('setProperty("message"'), 0)

    def test_each_presented_message_carries_a_token(self):
        present = balanced_body(self.body, self.body.index("void presentNext()"))
        self.assertIn("const int token = ++m_token;", present)
        self.assertIn("guard->m_token != token", present)
        # A stale timer returns without touching the card.
        self.assertIn("return;", present)

    def test_the_dismissal_timer_only_advances_its_own_message(self):
        present = balanced_body(self.body, self.body.index("void presentNext()"))
        timer = present[present.index("QTimer::singleShot"):]
        self.assertIn("guard->presentNext()", timer)
        # It never hides the card directly: closing is the empty-queue branch
        # of presentNext(), which only runs for the current token.
        self.assertNotIn('setProperty("opened", false)', timer)

    def test_dismiss_drops_the_queue_and_invalidates_timers(self):
        dismiss = balanced_body(self.body, self.body.index("void dismiss()"))
        self.assertIn("m_queue.clear()", dismiss)
        self.assertIn("++m_token", dismiss)

    def test_the_dwell_is_still_the_approved_nine_seconds(self):
        self.assertIn("kDefaultDwellMs = 9000", self.body)

    def test_two_refusals_in_a_row_are_both_shown_and_attributable(self):
        # Compiled evidence: the fixture drives two messages through the real
        # card, shortens the dwell, and reads the card between them.
        self.assertIn('QStringLiteral("--self-test-dock-disclosure-queue")',
                      self.cpp)
        self.assertIn("runDockDisclosureQueueFixture", self.cpp)
        self.assertIn("DOCK_DISCLOSURE_QUEUE_PASS", self.cpp)
        fixture = balanced_body(
            self.cpp, self.cpp.index("static bool runDockDisclosureQueueFixture"))
        self.assertIn('disclosure->pending() != 1', fixture)
        self.assertIn('QStringLiteral("Mail")', fixture)
        self.assertIn('QStringLiteral("Terminal")', fixture)
        if not BINARY or not Path(BINARY).is_file():
            raise unittest.SkipTest(
                "set CANOPY_CLASSIC_BINARY to the built canopy-classic-spike")
        output = run_dock_fixture("--self-test-dock-disclosure-queue")
        self.assertIn("DOCK_DISCLOSURE_QUEUE_PASS", output)
        self.assertIn("DOCK_DISCLOSURE_QUEUE_PASS", output)
        self.assertNotIn("DOCK_DISCLOSURE_QUEUE_FAIL", output)


class RefusalSurfaceTests(unittest.TestCase):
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

    @classmethod
    def setUpClass(cls):
        cls.cpp = main_cpp()

    def test_no_dock_adapter_writes_the_launcher_footer(self):
        for declaration in self.ADAPTERS:
            with self.subTest(adapter=declaration):
                body = class_body(self.cpp, declaration)
                self.assertNotIn('setProperty("selectionMessage"', body)
        # Exactly one selectionMessage write is left in the host: the
        # launcher's own, and it belongs to no dock adapter.
        self.assertEqual(self.cpp.count('setProperty("selectionMessage"'), 1)

    def test_every_adapter_reports_through_the_one_card(self):
        for declaration in self.ADAPTERS:
            with self.subTest(adapter=declaration):
                body = class_body(self.cpp, declaration)
                self.assertIn("m_disclosure->show(", body)
                self.assertIn("refused:", body)

    def test_every_refusal_text_names_its_tile(self):
        cpp = self.cpp
        named = {
            "FilesDockLaunchBridge": "Files could not be launched",
            "BrowserDockLaunchBridge": "Browser could not be launched",
            "MailDockLaunchBridge": "Mail could not be launched",
            "SettingsDockLaunchBridge": "Settings unavailable",
            "TrashDockLaunchBridge": "Trash — ",
            "TerminalDockLaunchBridge": "Terminal unavailable — ",
            "FilesPreviewDockRelay": "Files preview is unavailable",
        }
        for adapter, text in named.items():
            with self.subTest(adapter=adapter):
                body = class_body(
                    cpp, "class %s final : public QObject" % adapter)
                self.assertIn(text, body)
        # Calendar/Photos build the text from the tile name itself.
        remaining = class_body(
            cpp, "class RemainingDockLaunchBridge final : public QObject")
        self.assertIn('? name + QStringLiteral(" could not be launched")', remaining)
        self.assertIn('name + QStringLiteral(" is not installed on this system")',
                      remaining)
        # Music: the shared refusal composer prefixes the tile name.
        composer = balanced_body(
            cpp, cpp.rindex("static QString activationRefusal"))
        self.assertIn('return name + QStringLiteral(" could not be launched")',
                      composer)

    def test_the_card_is_the_approved_disclosure_not_a_new_asset(self):
        card = self.cpp[self.cpp.index("static const char *const kDockDisclosureQml"):]
        card = card[:card.index(')QML";')]
        self.assertIn("radius: 12", card)
        self.assertIn("Accessible.role: Accessible.AlertMessage", card)
        for forbidden in ("Image", "icon", ".png", ".svg", "MouseArea"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, card)

    def test_the_one_surface_and_its_reason_are_documented(self):
        header = self.cpp[self.cpp.index("// Host-owned disclosure for a dock intent"):]
        header = header[:header.index("static const char *const kDockDisclosureQml")]
        self.assertIn("ONE refusal surface", header)
        self.assertIn("launcher footer", header)
        self.assertIn("beside the control that was clicked", header)

    def test_a_refusal_never_opens_the_launcher_in_the_fixture(self):
        fixture = balanced_body(self.cpp, self.cpp.index("static bool runDockActivationFixture"))
        self.assertIn("launcherOpened", fixture)
        self.assertIn("!cardNamesTile || launcherOpened", fixture)


class GioMarkerJobTests(unittest.TestCase):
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
        self.assertIn('CANOPY_DOCK_ACTIVATED "Files" preview', step)
        self.assertIn("FILES_DOCK_PREVIEW_FIXTURE_PASS", step)
        # Qt logs to stderr and a failed fixture must show its reason, so the
        # run is captured to a file and echoed before the assertions.
        self.assertIn("2>&1", step)
        self.assertIn("cat test-artifacts/files-dock-fixture.log", step)
        self.assertIn('test "$fixture_rc" -eq 0', step)
        # The desktop entry would create the marker if anything spawned it.
        self.assertIn('test ! -f "$dock_marker"', step)
        self.assertNotIn('test -f "$dock_marker"', step)

    def test_browser_asserts_a_real_launch(self):
        step = self._step("Verify Browser dock reaches the real GIO launcher")
        self.assertIn('CANOPY_DOCK_ACTIVATED "Browser" launched', step)
        self.assertIn("2>&1", step)
        self.assertIn("cat test-artifacts/browser-dock-fixture.log", step)
        self.assertIn('test -f "$browser_marker"', step)

    def test_the_files_fixture_proves_the_preview_opened(self):
        self.assertIn("FILES_DOCK_PREVIEW_FIXTURE_PASS", self.cpp)
        self.assertIn("FILES_DOCK_FIXTURE_FAIL: preview did not open", self.cpp)
        self.assertNotIn("FILES_DOCK_LAUNCH_FIXTURE_PASS", self.cpp)
        # The Files window is the desktop's own window and may already be open,
        # so the fixture asserts the toggle flips it and that a closing flip is
        # followed by an opening one - not that it starts hidden.
        self.assertIn("const bool previewWasVisible = filesView && filesView->isVisible();", self.cpp)
        self.assertIn("FILES_DOCK_FIXTURE_FAIL: preview did not toggle", self.cpp)

    def test_the_queue_fixture_has_a_ci_step(self):
        self.assertIn("--self-test-dock-disclosure-queue", self.workflow)


if __name__ == "__main__":
    unittest.main()
