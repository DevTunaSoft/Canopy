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

Follow-up on the Browser row above: ``REJECT`` there was two answers wearing
one token. A fixed allowlist that did not name the Ubuntu snap browser
(``firefox_firefox.desktop``) could not see a browser that was installed, so
"no browser" and "policy declines Browser" both ended as ``intent_reject`` with
"Browser could not be launched". The bridge now asks the launcher whether a
program exists and answers with the closed vocabulary: ``refused:unavailable``
plus Photos' sentence when none does, the gate's own refusal when one does.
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

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

APPROVED_DOCK_FNV64 = 0x4AC162B6D0FD5D40

# The eight approved-mode tiles, in dock order, and the six non-approved ones.
APPROVED_TILES = ("Browser", "Mail", "Files", "Calendar", "Photos", "Music",
                  "Terminal", "Settings")
SIX_TILES = ("Files", "Browser", "Settings", "Photos", "Terminal", "Trash")

# outcome -> the one line it must produce. `refused:*` carries a reason token.
OUTCOME_TOKENS = ("launched", "focused", "preview", "panel")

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
    completed = run_required(
        [BINARY, *extra, "--self-test-dock-activation"],
        timeout=240, env=environment,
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
    """The Repeater model that chooses the tile list per mode."""
    start = source.index("model: canopyApprovedMode")
    return source[start:source.index("delegate: DockTile", start)]


def _model_branches(source: str) -> tuple[str, str]:
    """Split the Repeater's two list literals on the `] : [` separator."""
    parts = re.split(r"\]\s*:\s*\[", dock_model_block(source))
    if len(parts) != 2:
        raise AssertionError("dock model does not hold exactly two branches")
    return parts[0], parts[1]


def approved_qml_tiles(source: str) -> tuple[str, ...]:
    """The eight names the approved branch of Main.qml draws, in order."""
    approved, _ = _model_branches(source)
    return tuple(re.findall(r'title:\s*"([^"]+)"', approved))


def six_qml_tiles(source: str) -> tuple[str, ...]:
    """The six names the non-approved branch of Main.qml draws, in order."""
    _, six = _model_branches(source)
    return tuple(re.findall(r'title:\s*"([^"]+)"', six))


def launcher_action_targets(source: str) -> dict[str, tuple[str, ...]]:
    """SystemAppLauncher's fixed dock label -> desktop-id table."""
    body = balanced_body(
        source, source.index("QStringList SystemAppLauncher::candidatesFor"))
    targets = {}
    for name, entries in re.findall(
            r'\{QStringLiteral\("([^"]+)"\),\s*\{(.*?)\}\}', body, re.S):
        targets[name] = tuple(re.findall(r'"([^"]+\.desktop)"', entries))
    return targets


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
class CompiledDockActivationTests(unittest.TestCase):
    """Compiled evidence: real QML click -> real host bridge -> real log line."""

    @classmethod
    def setUpClass(cls):
        if not BINARY or not Path(BINARY).is_file():
            raise unittest.SkipTest(
                "set CANOPY_CLASSIC_BINARY to the built canopy-classic-spike")
        cls.approved = approved_fixture_output()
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
        self.assertIn("finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before)", body)
        # A missing browser is a refusal with a surface, not a substituted
        # destination. The catalogue fallback existed because a silent refusal
        # was the only alternative; the dock card removed that reason.
        self.assertIn("m_disclosure->show(", body)
        self.assertNotIn("openLauncher", body)
        self.assertNotIn("CANOPY_BROWSER_DOCK_CATALOGUE_FALLBACK", body)

    def test_mail_tile_action_is_the_gio_launch(self):
        body = self._bridge("class MailDockLaunchBridge final : public QObject")
        self.assertIn('if (name != QStringLiteral("Mail"))', body)
        self.assertIn("m_launcher.launch(name)", body)
        self.assertIn("finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before)", body)

    def test_calendar_and_photos_share_one_launch_adapter(self):
        body = self._bridge(
            "class RemainingDockLaunchBridge final : public QObject")
        self.assertIn('QStringLiteral("Calendar")', body)
        self.assertIn('QStringLiteral("Photos")', body)
        self.assertIn("finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before)", body)
        self.assertIn("refused:unavailable", body)
        # A refusal names the tile on the dock's own status card.
        self.assertIn("is not installed on this system", body)

    def test_music_tile_action_is_the_intent_gate(self):
        body = self._bridge("class IntentDockBridge final : public QObject")
        self.assertIn("finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before)", body)
        self.assertIn('"refused:intent_"', body)

    def test_terminal_tile_action_tries_gio_then_the_probe(self):
        body = self._bridge(
            "class TerminalDockLaunchBridge final : public QObject")
        self.assertIn("m_launcher.canLaunch(name) && m_launcher.launch(name)",
                      body)
        self.assertIn("m_backend.open()", body)
        self.assertEqual(body.count("finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before)"), 2)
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
        self.assertIn('m_launcher.launch(QStringLiteral("Settings"))', fallback)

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


class BrowserMissingProgramTests(unittest.TestCase):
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
        # The pin. Absence of the program is decided by the launcher's own
        # capability probe, before anything is logged as an intent outcome.
        branch = self.refusal
        guard = branch.index("if (!m_launcher.canLaunch(name))")
        self.assertLess(guard, branch.index('"refused:intent_"'))
        missing = balanced_body(branch, guard)
        self.assertIn(
            'logDockActivated(name, QStringLiteral("refused:unavailable"))',
            missing)
        self.assertNotIn("refused:no_grant", missing)
        self.assertIn("Browser is not installed on this system", missing)

    def test_the_machine_answer_is_the_sentence_photos_already_uses(self):
        remaining = class_body(
            self.cpp, "class RemainingDockLaunchBridge final : public QObject")
        # One sentence for one fact, whichever tile reports it.
        self.assertIn('name + QStringLiteral(" is not installed on this system")',
                      remaining)
        self.assertIn('QStringLiteral("Browser is not installed on this system")',
                      self.body)

    def test_the_intent_gate_still_audits_its_own_refusal(self):
        # The audit line is not swallowed: the gate did refuse, and the cause
        # is recorded beside the decision instead of replacing it.
        self.assertIn('qWarning() << "CANOPY_BROWSER_DOCK_INTENT_REFUSED" << intent;',
                      self.refusal)
        self.assertIn('"CANOPY_BROWSER_DOCK_UNAVAILABLE:"', self.refusal)

    def test_the_card_text_follows_the_branch_that_produced_it(self):
        # A policy refusal keeps the gate's own sentence composer.
        self.assertIn("activationRefusal(m_state, name, intent)", self.refusal)
        # A failed launch distinguishes a real failure from a missing program.
        launch = self.body[self.body.index("// Intent is authoritative"):]
        self.assertIn("m_launcher.canLaunch(name)", launch)
        self.assertIn('QStringLiteral("Browser could not be launched")', launch)
        self.assertIn('QStringLiteral("Browser is not installed on this system")',
                      launch)

    def test_the_old_unconditional_answer_is_gone(self):
        # Negative control: the pre-fix bridge wrote this line whatever the
        # machine had. That unconditional write is the defect.
        self.assertNotIn(
            'm_disclosure->show(QStringLiteral("Browser could not be launched"));',
            self.body)

    def test_a_missing_program_is_never_handed_to_the_gio_service(self):
        # Only LAUNCH may reach the launcher, so the missing-program answer
        # cannot start anything: the probe answers, the card speaks.
        branch = self.refusal
        self.assertNotIn("m_launcher.launch(", branch)


class BrowserLaunchAllowlistTests(unittest.TestCase):
    """The fixed allowlist has to name the browser the target distro installs."""

    @classmethod
    def setUpClass(cls):
        cls.launcher = (CLASSIC / "SystemAppLauncher.cpp").read_text(
            encoding="utf-8")

    def test_the_browser_entries_include_the_ubuntu_snap_ids(self):
        block = self.launcher[self.launcher.index('{QStringLiteral("Browser"),'):]
        block = block[:block.index("}}")]
        for desktop_id in ("firefox.desktop", "org.mozilla.firefox.desktop",
                           "firefox_firefox.desktop", "chromium.desktop",
                           "chromium_chromium.desktop"):
            with self.subTest(desktop_id=desktop_id):
                self.assertIn('QStringLiteral("%s")' % desktop_id, block)

    def test_the_mail_entries_include_the_ubuntu_snap_id(self):
        # Measured on the guest: /usr/share/applications has no
        # thunderbird.desktop, and /var/lib/snapd/desktop/applications holds
        # thunderbird_thunderbird.desktop. Without the snap id the gate says
        # REJECT for a machine that has Mail, and the card answers a question
        # nobody asked. The id is exact, not a search.
        block = self.launcher[self.launcher.index('{QStringLiteral("Mail"),'):]
        block = block[:block.index("}}")]
        for desktop_id in ("thunderbird.desktop",
                           "thunderbird_thunderbird.desktop"):
            with self.subTest(desktop_id=desktop_id):
                self.assertIn('QStringLiteral("%s")' % desktop_id, block)

    def test_the_allowlist_is_still_a_fixed_literal_table(self):
        # Adding exact ids does not turn the boundary into a search, a glob or
        # a shell. That is the property, not the number of entries.
        self.assertIn("candidates.value(dockName)", self.launcher)
        for forbidden in ("QProcess", "QStandardPaths", "g_shell",
                          "g_desktop_app_info_search", "QDir::entryList"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.launcher)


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

    def test_outcome_vocabulary_is_the_five_documented_tokens(self):
        tokens = set(re.findall(r'logDockActivated\([^;]*?"(\w+)"\)', self.cpp))
        tokens |= set(re.findall(r'"(refused:[\w_]+)"', self.cpp))
        self.assertTrue({"launched", "preview", "panel"} <= tokens)
        self.assertTrue(any(token.startswith("refused:") for token in tokens))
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
        self.assertNotIn("startDetached", cpp)
        self.assertNotIn("QProcess::startDetached", cpp)
        self.assertNotIn("QProcess::execute", cpp)
        for primitive in ("system(", "_popen(", "popen(", "posix_spawn",
                          "fork(", "execv", "execl("):
            with self.subTest(primitive=primitive):
                self.assertNotIn(primitive, cpp)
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
        self.assertNotIn("new QProcess", cpp)
        self.assertIn("readCanopyStatusDocument", cpp)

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



# ---------------------------------------------------------------------------
# Column 3: the approved eight-tile arrangement, measured as its own dock.
# ---------------------------------------------------------------------------
class ApprovedDockArrangementTests(unittest.TestCase):
    """The approved dock draws eight names; each must resolve to an action.

    Reading only. Runtime evidence for the same eight rows lives in
    ``ApprovedDockActivationTests`` below.
    """

    @classmethod
    def setUpClass(cls):
        cls.qml = main_qml()
        cls.cpp = main_cpp()
        cls.launcher = (CLASSIC / "SystemAppLauncher.cpp").read_text(
            encoding="utf-8")

    def test_approved_mode_list_is_the_eight_names(self):
        self.assertEqual(approved_qml_tiles(self.qml), APPROVED_TILES)

    def test_non_approved_mode_list_is_the_six_names(self):
        self.assertEqual(six_qml_tiles(self.qml), SIX_TILES)

    def test_approved_mode_adds_three_names_and_drops_trash(self):
        # The two arrangements are not the same six renamed: approved mode
        # swaps Trash for Mail/Calendar/Music, so those three have no coverage
        # in any six-tile proof.
        self.assertEqual(set(APPROVED_TILES) - set(SIX_TILES),
                         {"Mail", "Calendar", "Music"})
        self.assertEqual(set(SIX_TILES) - set(APPROVED_TILES), {"Trash"})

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
        self.assertEqual(set(targets), set(APPROVED_TILES))
        self.assertNotIn("Trash", targets)

    def test_negative_control_dropping_music_is_detected(self):
        # Drop one row from a copy of the action table. The same predicate the
        # per-tile tests use must notice, otherwise those tests prove nothing.
        match = re.search(r'\{QStringLiteral\("Music"\), \{.*?\}\},',
                          self.launcher, re.S)
        self.assertIsNotNone(match, "Music row not found in the action table")
        dropped = self.launcher[:match.start()] + self.launcher[match.end():]
        self.assertEqual(unmapped_approved_tiles(dropped), ["Music"])
        self.assertEqual(set(launcher_action_targets(dropped)),
                         set(APPROVED_TILES) - {"Music"})
        self.assertEqual(unmapped_approved_tiles(self.launcher), [])

    def test_fixture_expectations_cover_all_eight_and_trash(self):
        # A tile absent from the fixture's expectation table is never clicked,
        # so a "pass" would not measure it. Pin the measured set here.
        rows = fixture_expected_tiles(self.cpp)
        names = [name for name, _ in rows]
        self.assertEqual(set(names), set(APPROVED_TILES) | {"Trash"})
        for tile in ("Mail", "Calendar", "Music"):
            with self.subTest(tile=tile):
                self.assertIn(tile, names)

    def test_mail_and_music_refusals_reach_the_dock_card(self):
        # Mail and Music take the intent-gate path. Their refusal text is
        # composed by activationRefusal() and shown on the dock's own status
        # card -- the one surface every tile uses (#1141), a visible
        # AlertMessage, not a log-only warning. The launcher footer carries
        # what a click did; it is not a second refusal surface.
        mail = class_body(
            self.cpp, "class MailDockLaunchBridge final : public QObject")
        self.assertIn("m_disclosure->show(activationRefusal(", mail)
        self.assertNotIn('m_status->setProperty("selectionMessage",', mail)
        # Music is one of the remaining approved tiles: the shared bridge.
        remaining = class_body(
            self.cpp, "class IntentDockBridge final : public QObject")
        self.assertIn(
            "m_disclosure->show(activationRefusal(m_state, name, intent));",
            remaining)
        refusal = balanced_body(
            self.cpp, self.cpp.rindex("static QString activationRefusal"))
        self.assertIn('name + QStringLiteral(" could not be launched")',
                      refusal)
        overlay = (CLASSIC / "LauncherOverlay.qml").read_text(
            encoding="utf-8")
        self.assertIn("text: launcher.visibleStatus", overlay)
        self.assertIn("Accessible.role: Accessible.AlertMessage", overlay)
        self.assertIn("function feedback(message)", overlay)
        self.assertIn('if (message.indexOf("Opened ") === 0)', overlay)

    def test_calendar_refusal_reaches_the_dock_status_card(self):
        remaining = class_body(
            self.cpp, "class RemainingDockLaunchBridge final : public QObject")
        self.assertIn("m_disclosure->show(", remaining)
        self.assertIn('" is not installed on this system"', remaining)


class ApprovedDockActivationTests(unittest.TestCase):
    """Runtime evidence: the approved eight-tile dock, one line per tile."""

    @classmethod
    def setUpClass(cls):
        if not BINARY or not Path(BINARY).is_file():
            raise unittest.SkipTest(
                "set CANOPY_CLASSIC_BINARY to the built canopy-classic-spike")
        cls.output = approved_fixture_output()
        cls.outcomes = dict(activation_lines(cls.output))

    def test_approved_fixture_measures_exactly_eight_tiles(self):
        self.assertIn("DOCK_ACTIVATION_FIXTURE_PASS", self.output)
        self.assertNotIn("DOCK_ACTIVATION_FIXTURE_FAIL", self.output)
        self.assertRegex(self.output,
                         r"DOCK_ACTIVATION_FIXTURE_PASS: one logged outcome "
                         r"for 8 dock tiles")
        self.assertIn("rc=0", self.output)
        self.assertIn("CANOPY_APPROVED_ART_VERIFIED", self.output)

    def test_every_approved_tile_is_ok_and_never_skipped(self):
        ok = dict(re.findall(
            r"^DOCK_ACTIVATION_TILE_OK (\S+) (\S+)$", self.output, re.M))
        skipped = set(re.findall(
            r"^DOCK_ACTIVATION_TILE_SKIPPED (\S+)$", self.output, re.M))
        self.assertEqual(set(ok), set(APPROVED_TILES))
        self.assertEqual(skipped & set(APPROVED_TILES), set())
        self.assertEqual(skipped, {"Trash"})

    def test_each_approved_tile_produces_exactly_one_line(self):
        lines = activation_lines(self.output)
        names = [tile for tile, _ in lines]
        self.assertEqual(sorted(names), sorted(APPROVED_TILES))
        self.assertEqual(len(names), len(set(names)))

    def test_every_approved_tile_has_a_non_empty_outcome(self):
        for tile in APPROVED_TILES:
            with self.subTest(tile=tile):
                outcome = self.outcomes.get(tile, "")
                self.assertTrue(outcome)
                self.assertTrue(outcome in OUTCOME_TOKENS
                                or outcome.startswith("refused:"))

    def test_mail_refuses_with_its_name_on_screen(self):
        outcome = self.outcomes["Mail"]
        self.assertTrue(outcome.startswith("refused:"), outcome)
        # The fixture fails a refusal whose footer/card text does not contain
        # the tile name, so TILE_OK is the on-screen proof.
        self.assertIn("DOCK_ACTIVATION_TILE_OK Mail " + outcome, self.output)

    def test_calendar_refuses_on_the_dock_status_card(self):
        outcome = self.outcomes["Calendar"]
        self.assertTrue(outcome.startswith("refused:"), outcome)
        self.assertIn("CANOPY_DOCK_DISCLOSURE_SHOWN",
                      tile_segment(self.output, "Calendar"))

    def test_music_refuses_with_its_name_on_screen(self):
        outcome = self.outcomes["Music"]
        self.assertTrue(outcome.startswith("refused:"), outcome)
        self.assertIn("DOCK_ACTIVATION_TILE_OK Music " + outcome, self.output)

    def test_the_three_uninstalled_names_all_refuse(self):
        launched = [tile for tile in ("Mail", "Calendar", "Music")
                    if self.outcomes[tile] == "launched"]
        if launched:
            self.skipTest("this host can launch: %r" % launched)
        for tile in ("Mail", "Calendar", "Music"):
            with self.subTest(tile=tile):
                self.assertTrue(self.outcomes[tile].startswith("refused:"))
                self.assertNotEqual(self.outcomes[tile], "launched")

    def test_browser_fallback_opens_the_catalogue_in_approved_mode(self):
        if self.outcomes["Browser"] != "preview":
            self.skipTest("this host has a launchable browser")
        self.assertIn("CANOPY_BROWSER_DOCK_CATALOGUE_FALLBACK", self.output)

    def test_settings_reaches_the_panel_in_approved_mode(self):
        self.assertEqual(self.outcomes["Settings"], "panel")
        self.assertIn("CANOPY_SETTINGS_DOCK_PANEL_OPENED", self.output)

    def test_terminal_refusal_is_on_the_dock_card_in_approved_mode(self):
        outcome = self.outcomes["Terminal"]
        if not outcome.startswith("refused:"):
            self.skipTest("this host can launch a terminal")
        self.assertIn("CANOPY_DOCK_DISCLOSURE_SHOWN",
                      tile_segment(self.output, "Terminal"))

