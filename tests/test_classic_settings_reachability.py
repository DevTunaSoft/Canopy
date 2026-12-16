"""Source and compiled contracts for the two measured Classic reachability defects.

STATIC / SYNTHETIC unless a compiled binary is pointed at explicitly. No Qt
runtime, desktop session, terminal or Mint/Plasma guest claim is made here.

Why this file exists (measured in a native Plasma 6 run; evidence
``recovery/guest-acceptance/ACCEPTANCE_REPORT.md``, shots 05, 08, 09):

* D3 - ``Ctrl+Alt+S`` did nothing. A ``QAction`` was created with
  ``Qt::ApplicationShortcut`` and never added to any action list, so it was
  never dispatched and SettingsPanel.qml was unreachable by every route.
* D4 - clicking the dock Settings tile reported "Settings could not be launched"
  and popped the application launcher, because a local panel was routed through
  the GIO intent gate that answers REJECT for it.
* D4 - clicking Terminal opened the same launcher overlay carrying "Terminal
  could not be launched" while ``konsole`` was installed but had no usable
  desktop entry: an app browser appeared for an action nobody asked for.

These tests keep the fixes honest:

* the shortcut is registered on the window and nowhere else;
* the dock Settings intent opens the local panel, deterministically;
* Terminal resolves a real binary through the same ordered probe shape that
  FileManagerBackend uses, and when nothing resolves it reports the probe's own
  reason on its own status line - never the launcher, never a success.
"""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "prototype" / "classic"
MAIN = (SOURCE / "main.cpp").read_text(encoding="utf-8")
LAUNCHER_CPP = (SOURCE / "SystemAppLauncher.cpp").read_text(encoding="utf-8")
LAUNCHER_H = (SOURCE / "SystemAppLauncher.h").read_text(encoding="utf-8")
PANEL = (SOURCE / "SettingsPanel.qml").read_text(encoding="utf-8")
CMAKE = (SOURCE / "CMakeLists.txt").read_text(encoding="utf-8")
SAFE_URI = (SOURCE / "SafeUriOpen.cpp").read_text(encoding="utf-8")
FILE_MODEL = (SOURCE / "FileModel.cpp").read_text(encoding="utf-8")
FILE_MANAGER = (SOURCE / "FileManagerBackend.cpp").read_text(encoding="utf-8")
TERMINAL_CPP = (SOURCE / "TerminalBackend.cpp").read_text(encoding="utf-8")
TERMINAL_H = (SOURCE / "TerminalBackend.h").read_text(encoding="utf-8")

# Explicit, ordered terminal table. Plasma 6's default first, the Debian
# alternatives symlink last; never a caller-supplied name.
EXPECTED_TERMINALS = (
    "konsole",
    "gnome-terminal",
    "kgx",
    "xfce4-terminal",
    "mate-terminal",
    "lxterminal",
    "tilix",
    "kitty",
    "alacritty",
    "terminology",
    "xterm",
    "x-terminal-emulator",
)

# Invariants the terminal probe must share with the file-manager probe: same
# PATH sanitisation, same "a real executable or nothing" rule, same name-level
# (path-free) reporting.
SHARED_PROBE_FRAGMENTS = (
    'qEnvironmentVariable("PATH")',
    "trimmed.isEmpty()",
    "!QDir::isAbsolutePath(trimmed)",
    "canonicalPath()",
    "info.isFile()",
    "info.isExecutable()",
    "info.canonicalFilePath()",
    "presentButNotExecutable",
)


from tests.subtest_tables_support import assert_rows
def balanced_body(source: str, start: int) -> str:
    """Return the balanced ``{...}`` body whose opening brace follows ``start``."""
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        depth += {"{": 1, "}": -1}.get(source[index], 0)
        if depth == 0:
            return source[opening:index + 1]
    raise AssertionError("unbalanced body after offset %d" % start)


def function_body(source: str, signature: str) -> str:
    return balanced_body(source, source.index(signature))


def class_body(source: str, declaration: str) -> str:
    return balanced_body(source, source.index(declaration))


def probe_names_from_cpp(source: str = TERMINAL_CPP) -> list[str]:
    body = function_body(source, "QList<TerminalBackend::Candidate> "
                                 "TerminalBackend::candidates()")
    return re.findall(r'QStringLiteral\("([^"]+)"\)', body)


class ShortcutRegistrationTests(unittest.TestCase):
    """D3: the Ctrl+Alt+S action must actually be dispatched, window-scoped."""

    def test_the_approved_sequence_is_registered_once(self):
        # Registered on the action, and re-read (never re-typed) by the compiled
        # self-test that proves the dispatcher works.
        assert_rows(self, (
            ("line 117", self.assertEqual, lambda: len(re.findall('settingsOpener->setShortcut\\(QKeySequence\\(QStringLiteral\\("Ctrl\\+Alt\\+S"\\)\\)\\)', MAIN)), lambda: 1),
            ("line 120", self.assertEqual, lambda: MAIN.count('QStringLiteral("Ctrl+Alt+S")'), lambda: 2),
        ))

    def test_the_action_is_scoped_to_the_window_not_the_application(self):
        # The measured defect was exactly this context on an action no widget
        # ever owned: application-wide reach with no dispatcher.
        assert_rows(self, (
            ("line 123", self.assertIn, lambda: 'settingsOpener->setShortcutContext(Qt::WindowShortcut)', lambda: MAIN),
            ("line 126", self.assertNotIn, lambda: 'Qt::ApplicationShortcut', lambda: MAIN),
        ))

    def test_a_window_scoped_dispatcher_is_actually_registered(self):
        # QWindow/QQuickWindow expose no addAction, so the QAction cannot be
        # dispatched by an action list alone. The window-scoped QShortcut is the
        # dispatcher and the action stays the single registration point.
        # The dispatcher is reached through its pointer, never an object name:
        # every object name in main.cpp must correspond to a real QML object.
        # The absence of addAction is the documented reason for this shape.
        assert_rows(self, (
            ("line 132", self.assertIn, lambda: 'new QShortcut(settingsOpener->shortcut(), window)', lambda: MAIN),
            ("line 133", self.assertIn, lambda: 'settingsShortcut->setContext(Qt::WindowShortcut)', lambda: MAIN),
            ("line 134", self.assertIn, lambda: 'QObject::connect(settingsShortcut, SIGNAL(activated()),\n                         settingsOpener, SLOT(trigger()))', lambda: MAIN),
            ("line 136", self.assertIn, lambda: 'QShortcut *settingsShortcut = nullptr;', lambda: MAIN),
            ("line 139", self.assertNotIn, lambda: 'QStringLiteral("canopySettingsShortcut")', lambda: MAIN),
            ("line 140", self.assertNotIn, lambda: 'QStringLiteral("canopySettingsOpener")', lambda: MAIN),
            ("line 142", self.assertIn, lambda: 'addAction', lambda: MAIN),
        ))

    def test_no_global_grab_is_installed(self):
        for forbidden in ("QShortcut::setContext(Qt::ApplicationShortcut)",
                          "Qt::ApplicationShortcut", "Qt::WindowShortcut, window",
                          "KGlobalAccel", "XGrabKey"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, MAIN)


class SettingsReachabilityTests(unittest.TestCase):
    """D3/D4: both routes reach the same in-process panel."""

    def test_shortcut_and_dock_share_one_open_path(self):
        # Four call sites, all "open": the settings capture fixture, the
        # Ctrl+Alt+S action handler, the dock bridge and the per-entry-point
        # fixture. None toggles.
        opens = re.findall(r'invokeMethod\([^,]+,\s*"(openPanel|togglePanel)"',
                           MAIN)
        assert_rows(self, (
            ("line 161", self.assertEqual, lambda: opens, lambda: ['openPanel'] * 4),
            ("line 162", self.assertNotIn, lambda: '"togglePanel"', lambda: MAIN),
            ("line 163", self.assertEqual, lambda: MAIN.count('QMetaObject::invokeMethod(settingsOverlay, "openPanel"'), lambda: 3),
        ))

    def test_panel_is_registered_and_starts_hidden(self):
        assert_rows(self, (
            ("line 166", self.assertIn, lambda: 'QUrl(QStringLiteral("qrc:/Canopy/Classic/SettingsPanel.qml"))', lambda: MAIN),
            ("line 167", self.assertIn, lambda: 'QStringLiteral("canopySettingsPreferences")', lambda: MAIN),
            ("line 168", self.assertIn, lambda: 'CANOPY_SETTINGS_PANEL_REGISTERED: hidden until requested', lambda: MAIN),
            ("line 169", self.assertIn, lambda: 'property bool opened: false', lambda: PANEL),
            ("line 170", self.assertIn, lambda: 'visible: opened', lambda: PANEL),
        ))
        # T-CDX12 S3/S4: rowsViewport was a Flickable with no ScrollBar at
        # all, so the eight 40 px rows clipped with no affordance. The bar is
        # bound to the overflow condition; geometry and row art stay intact.
        self.assertIn("ScrollBar.vertical: ScrollBar {", PANEL)
        self.assertIn("contentHeight: rowsColumn.implicitHeight", PANEL)
        self.assertIn("clip: true", PANEL)
        self.assertIn(
            "active: rowsViewport.contentHeight > rowsViewport.height + 0.5",
            PANEL)

    def test_dock_settings_intent_opens_the_panel_deterministically(self):
        body = class_body(MAIN, "class SettingsDockLaunchBridge final : public QObject")
        assert_rows(self, (
            ("line 174", self.assertIn, lambda: 'name != QStringLiteral("Settings")', lambda: body),
            ("line 175", self.assertIn, lambda: 'QMetaObject::invokeMethod(m_panel, "openPanel"', lambda: body),
            ("line 176", self.assertIn, lambda: 'CANOPY_SETTINGS_DOCK_PANEL_OPENED', lambda: body),
        ))
        # Never the launcher footer, never a second launch path.
        for forbidden in ("openLauncher", "selectionMessage", "launch(",
                          "QProcess", "QUrl", "startDetached"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, body)

    def test_dock_settings_is_not_routed_through_the_gio_intent_gate(self):
        # Settings sat in gatedDockNames and the gate answered REJECT, because
        # no desktop entry exists for an in-process panel.
        loop = MAIN[MAIN.index("for (const QString &name : gatedDockNames)"):]
        loop = loop[:loop.index("CANOPY_INTENT_DOCK_CONNECTED")]
        branch = loop[:loop.index("QObject::connect(tile, SIGNAL(activated(QString)),\n"
                                  "                                 intentBridge")]
        assert_rows(self, (
            ("line 190", self.assertIn, lambda: 'name == QStringLiteral("Settings")', lambda: branch),
            ("line 191", self.assertIn, lambda: 'SettingsDockLaunchBridge', lambda: branch),
        ))
        wired = MAIN[MAIN.index("auto *settingsBridge = new SettingsDockLaunchBridge"):]
        self.assertIn("SLOT(activate(QString))", wired[:400])

    def test_the_panel_is_the_local_component_not_a_system_app(self):
        # The panel's own "Open system Settings" button stays GIO-gated and
        # fail-closed; opening the panel itself must not depend on GIO.
        bridge_body = PANEL[PANEL.index("function bridgeReady()"):]
        bridge_body = bridge_body[:bridge_body.index("function titleFor")]
        self.assertIn("canopySystemLauncher.canLaunch(settingsApp)", bridge_body)
        settings_bridge = class_body(MAIN, "class SettingsDockLaunchBridge final : public QObject")
        self.assertNotIn("canLaunch", settings_bridge)


class TerminalProbeTests(unittest.TestCase):
    """D4: Terminal resolves a real binary or says so honestly."""

    def test_probe_order_is_explicit_and_starts_with_konsole(self):
        assert_rows(self, (
            ("line 209", self.assertEqual, lambda: tuple(probe_names_from_cpp()), lambda: EXPECTED_TERMINALS),
            ("line 210", self.assertEqual, lambda: TERMINAL_CPP.count('QProcess::startDetached'), lambda: 1),
            ("line 211", self.assertIn, lambda: 'static QStringList orderedProgramNames();', lambda: TERMINAL_H),
        ))

    def test_probe_reuses_the_file_manager_probe_shape(self):
        for fragment in SHARED_PROBE_FRAGMENTS:
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, TERMINAL_CPP)
                self.assertIn(fragment, FILE_MANAGER,
                              "the terminal probe must keep the reviewed file-manager shape")

    def test_probe_is_read_only(self):
        probe = TERMINAL_CPP[TERMINAL_CPP.index("TerminalBackend::Probe TerminalBackend::probeFirst()"):
                             TERMINAL_CPP.index("bool TerminalBackend::available()")]
        for spawn in ("QProcess", "startDetached", "popen(", "std::system"):
            with self.subTest(spawn=spawn):
                self.assertNotIn(spawn, probe)

    def test_probe_never_searches_the_working_directory(self):
        search = function_body(TERMINAL_CPP,
                               "QStringList TerminalBackend::searchDirectories()")
        assert_rows(self, (
            ("line 230", self.assertIn, lambda: '!QDir::isAbsolutePath(trimmed)', lambda: search),
            ("line 231", self.assertIn, lambda: 'trimmed.isEmpty()', lambda: search),
            ("line 232", self.assertNotIn, lambda: 'QDir::current', lambda: search),
            ("line 233", self.assertNotIn, lambda: 'QStringLiteral(".")', lambda: search),
        ))

    def test_launch_uses_an_absolute_program_and_no_shell(self):
        body = function_body(TERMINAL_CPP, "LaunchOutcome TerminalBackend::open()")
        # The pid out-parameter is what makes the spawn observable; the program
        # is still the resolved absolute path and the argument list is empty.
        assert_rows(self, (
            ("line 239", self.assertIn, lambda: 'QProcess::startDetached(found.path, QStringList(),', lambda: body),
            ("line 240", self.assertIn, lambda: '&pid)', lambda: body),
            ("line 241", self.assertEqual, lambda: TERMINAL_CPP.count('QProcess::startDetached'), lambda: 1),
        ))
        for shell in ("/bin/sh", "sh -c", "cmd.exe", "std::system", "popen(", "system("):
            with self.subTest(shell=shell):
                self.assertNotIn(shell, TERMINAL_CPP)
        # No dock label, QML property or URI may become a command.
        assert_rows(self, (
            ("line 246", self.assertNotIn, lambda: 'dockName', lambda: body),
            ("line 247", self.assertNotIn, lambda: 'toUtf8()', lambda: body),
        ))

    def test_success_is_reported_only_after_the_os_accepts_the_spawn(self):
        body = function_body(TERMINAL_CPP, "LaunchOutcome TerminalBackend::open()")
        started = body.index("const bool started = QProcess::startDetached")
        failure = body.index("CANOPY_TERMINAL_LAUNCH_FAILED")
        success = body.index("CANOPY_TERMINAL_LAUNCH_REQUESTED")
        observed = body.index("CANOPY_TERMINAL_LAUNCH_OBSERVED")
        # Accepted is not started: the request is logged, then the child is
        # watched, and only the surviving child is reported as observed.
        # Three distinct answers, never one: no pid (nothing observed), a pid
        # that did not survive (observed ending), and a pid still alive.
        assert_rows(self, (
            ("line 255", self.assertLess, lambda: started, lambda: failure),
            ("line 256", self.assertLess, lambda: failure, lambda: success),
            ("line 257", self.assertIn, lambda: 'return LaunchOutcome::refusal(', lambda: body[failure:success]),
            ("line 260", self.assertLess, lambda: success, lambda: observed),
            ("line 261", self.assertIn, lambda: 'LaunchObservation::observeSurvival(pid)', lambda: body),
            ("line 264", self.assertIn, lambda: 'return LaunchOutcome::acceptedUnverified();', lambda: body[success:observed]),
            ("line 266", self.assertIn, lambda: 'return LaunchOutcome::observedEnd(pid);', lambda: body[success:observed]),
            ("line 268", self.assertIn, lambda: 'return LaunchOutcome::observedStart(pid);', lambda: body[observed:]),
        ))

    def test_the_launcher_keeps_its_gio_only_contract(self):
        # The GIO launcher is reviewed and pinned as "never spawns". The
        # terminal probe is a separate backend, so the launcher's file hash and
        # its two reviewed GIO launch sites stay untouched.
        # Terminal stays in the launcher's fixed candidate table, and the
        # terminal backend carries no GIO/URI surface of its own.
        assert_rows(self, (
            ("line 274", self.assertNotIn, lambda: 'QProcess', lambda: LAUNCHER_CPP),
            ("line 275", self.assertNotIn, lambda: 'QProcess', lambda: LAUNCHER_H),
            ("line 276", self.assertEqual, lambda: LAUNCHER_CPP.count('g_app_info_launch('), lambda: 1),
            ("line 279", self.assertIn, lambda: 'QStringLiteral("Terminal")', lambda: LAUNCHER_CPP),
        ))
        for forbidden in ("g_app_info", "QUrl", "launchUri", "SafeUriOpen"):
            self.assertNotIn(forbidden, TERMINAL_CPP)

    def test_main_cpp_spawns_only_the_status_probe(self):
        # The shell creates exactly one child, addressed by argv and never
        # detached: `canopy-status probe`, whose contract is pinned in
        # tests/test_c100_probe_consumption.py. Everything else in the host
        # stays in-process, and no launcher gains a spawn.
        assert_rows(self, (
            ("line 288", self.assertEqual, lambda: MAIN.count('QProcess probe;'), lambda: 1),
            ("line 289", self.assertNotIn, lambda: 'startDetached', lambda: MAIN),
        ))


class UnavailableReportingTests(unittest.TestCase):
    """D4: failure is reported as failure, on its own honest surface."""

    def test_missing_binary_is_refused_and_names_the_probe(self):
        body = function_body(TERMINAL_CPP, "LaunchOutcome TerminalBackend::open()")
        missing = body.index("CANOPY_TERMINAL_UNAVAILABLE")
        started = body.index("const bool started = QProcess::startDetached")
        assert_rows(self, (
            ("line 299", self.assertLess, lambda: missing, lambda: started),
            ("line 300", self.assertIn, lambda: 'found.path.isEmpty()', lambda: body[:missing]),
            ("line 301", self.assertIn, lambda: 'LaunchOutcome::refusal(QStringLiteral("unavailable"))', lambda: body[missing:started]),
        ))

    def test_reason_names_every_probed_program_without_a_path(self):
        # The probe's status sentence is its own function now: reason() answers
        # with the cause of the last failed attempt when there is one, so the
        # dock card can never say "Terminal unavailable - Terminal backend
        # ready". The vocabulary assertions live on the status composer.
        body = function_body(TERMINAL_CPP, "QString TerminalBackend::statusReason() const")
        # A name-level miss only: the resolved directory is never shown.
        assert_rows(self, (
            ("line 310", self.assertIn, lambda: '"No terminal program found; probed %1 on PATH"', lambda: body),
            ("line 311", self.assertIn, lambda: 'orderedProgramNames()', lambda: body),
            ("line 312", self.assertIn, lambda: '"Terminal backend ready: %1"', lambda: body),
            ("line 313", self.assertIn, lambda: 'present but not executable', lambda: body),
            ("line 315", self.assertNotIn, lambda: '.arg(resolved', lambda: body),
            ("line 316", self.assertNotIn, lambda: 'canonicalFilePath', lambda: body),
        ))
        # reason() prefers the failed attempt's own cause.
        reason = function_body(TERMINAL_CPP, "QString TerminalBackend::reason() const")
        assert_rows(self, (
            ("line 319", self.assertIn, lambda: 'm_lastFailure', lambda: reason),
            ("line 320", self.assertIn, lambda: 'return statusReason();', lambda: reason),
        ))

    def test_the_dock_bridge_never_uses_the_launcher_as_an_error_surface(self):
        body = class_body(MAIN, "class TerminalDockLaunchBridge final : public QObject")
        for forbidden in ("openLauncher", "selectionMessage", "showActivationStatus",
                          "could not be launched"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, body)
        assert_rows(self, (
            ("line 328", self.assertIn, lambda: 'CANOPY_TERMINAL_DOCK_UNAVAILABLE', lambda: body),
            ("line 329", self.assertIn, lambda: 'm_disclosure->show(', lambda: body),
        ))

    def test_the_observable_probe_wins_before_the_gio_handoff(self):
        # The order follows what each route can prove, not a taste in
        # terminals. TerminalBackend spawns the process itself and receives a
        # pid, so it can report an observed start; the GIO entry returns an
        # accepted request and no pid, so it is observed by the process name it
        # resolved from the same entry. On the guest at 4eaf1fba the GIO route
        # was tried first, was accepted, reached nothing, and the tile logged
        # `launched`. GIO stays the fallback and may claim `launched` only from
        # its own observation. An accepted request that matched no process is
        # `requested` with no card -- it is not evidence of a failure; only the
        # probe's own observed ending earns `refused:launch_unverified`.
        body = class_body(MAIN, "class TerminalDockLaunchBridge final : public QObject")
        probe = body.index("m_backend.open()")
        gio = body.index("m_launcher.launchOutcome(name)")
        surface = body.rindex("m_disclosure->show(")
        # One observed start per route, each gated by its own observation, and
        # each one still entering the window layer rather than stopping at the
        # launcher.
        assert_rows(self, (
            ("line 346", self.assertLess, lambda: probe, lambda: gio),
            ("line 347", self.assertLess, lambda: gio, lambda: surface),
            ("line 351", self.assertEqual, lambda: body.count('finishDockLaunch(name, m_raiser, m_windows, m_disclosure, before)'), lambda: 2),
            ("line 353", self.assertIn, lambda: 'probed.started()', lambda: body),
            ("line 354", self.assertIn, lambda: 'gio.started()', lambda: body),
            ("line 355", self.assertIn, lambda: 'refused:launch_unverified', lambda: body),
        ))

    def test_the_disclosure_message_is_honest_and_bounded(self):
        body = class_body(MAIN, "class TerminalDockLaunchBridge final : public QObject")
        assert_rows(self, (
            ("line 359", self.assertIn, lambda: 'QStringLiteral("Terminal unavailable — ") + reason', lambda: body),
            ("line 360", self.assertIn, lambda: 'm_backend.reason()', lambda: body),
        ))
        card = MAIN[MAIN.index("static const char *const kDockDisclosureQml"):]
        card = card[:card.index(')QML";')]
        # No QML object name is invented in main.cpp.
        self.assertNotIn("objectName", card)
        for forbidden in ("Image", "icon", ".png", ".svg", "MouseArea", "Behavior"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, card)
        assert_rows(self, (
            ("line 368", self.assertIn, lambda: 'Accessible.role: Accessible.AlertMessage', lambda: card),
            ("line 369", self.assertIn, lambda: 'Accessible.ignored: !card.opened', lambda: card),
        ))
        disclosure = class_body(MAIN, "class DockDisclosure final : public QObject")
        # Bounded, and the bound is still nine seconds: one message is owed one
        # dwell, and the timer is the card's own.
        assert_rows(self, (
            ("line 373", self.assertIn, lambda: 'kDefaultDwellMs = 9000', lambda: disclosure),
            ("line 374", self.assertIn, lambda: 'QTimer::singleShot(m_dwellMs, card', lambda: disclosure),
            ("line 375", self.assertIn, lambda: 'never covers the dock', lambda: MAIN),
        ))

    def test_terminal_is_wired_to_its_own_bridge(self):
        wired = MAIN[MAIN.index("for (const QString &name : remainingDockNames)"):]
        wired = wired[:wired.index("CANOPY_REMAINING_DOCK_NATIVE_LAUNCH_CONNECTED")]
        assert_rows(self, (
            ("line 380", self.assertIn, lambda: 'name == QStringLiteral("Terminal")', lambda: wired),
            ("line 381", self.assertIn, lambda: 'terminalDockBridge', lambda: wired),
            ("line 382", self.assertIn, lambda: 'CANOPY_TERMINAL_DOCK_NATIVE_LAUNCH_CONNECTED', lambda: MAIN),
        ))


class UnchangedSafetyBoundaryTests(unittest.TestCase):
    def test_safe_uri_open_scheme_gate_is_untouched(self):
        for scheme in ('QStringLiteral("http")', 'QStringLiteral("https")',
                       'QStringLiteral("mailto")'):
            with self.subTest(scheme=scheme):
                self.assertIn(scheme, SAFE_URI)
        # The terminal backend opens a program, never a URI: no new URI entry.
        assert_rows(self, (
            ("line 392", self.assertNotIn, lambda: 'launchUri', lambda: LAUNCHER_H.replace('Q_INVOKABLE bool launchUri(const QString &dockName, const QString &uri) const;', '')),
            ("line 394", self.assertEqual, lambda: LAUNCHER_H.count('SafeUriOpen::Decision'), lambda: 0),
        ))

    def test_path_jail_is_untouched(self):
        for fragment in ("resolveUnderHome(", "canonicalFilePath()",
                         "startsWith(prefix, kCase)"):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, FILE_MODEL)

    def test_build_membership_is_declared(self):
        assert_rows(self, (
            ("line 403", self.assertIn, lambda: 'SystemAppLauncher.cpp SystemAppLauncher.h', lambda: CMAKE),
            ("line 404", self.assertIn, lambda: 'canopy-safe-uri-open-test', lambda: CMAKE),
            ("line 405", self.assertIn, lambda: 'TerminalBackend.cpp', lambda: CMAKE),
            ("line 406", self.assertIn, lambda: 'TerminalBackend.h', lambda: CMAKE),
        ))

    def test_the_launch_site_inventory_still_covers_the_new_spawn(self):
        # The reviewed inventory lives in the safe-URI gate matrix, but its
        # subject is production code. Scan the same sources with the same
        # patterns and require the inventory to account for the terminal spawn
        # at the counts the source carries; quoting the other test's table
        # would certify a copy that can go stale without any code changing.
        import importlib.util

        matrix_path = ROOT / "tests" / "test_safe_uri_open_gate_matrix.py"
        spec = importlib.util.spec_from_file_location(
            "safe_uri_open_gate_matrix_under_reachability", matrix_path)
        matrix = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(matrix)

        found = {}
        for path in matrix._production_sources():
            code = matrix._strip_comments(
                path.read_text(encoding="utf-8", errors="replace"))
            for pattern in matrix.URI_LAUNCH_PATTERNS:
                for match in pattern.finditer(code):
                    key = (path.name, re.sub(r"\s+", "", match.group(0)))
                    found[key] = found.get(key, 0) + 1

        for token in ("QProcess", "startDetached("):
            key = ("TerminalBackend.cpp", token)
            self.assertIn(key, matrix.REVIEWED_LAUNCH_SITES)
            self.assertEqual(found.get(key), matrix.REVIEWED_LAUNCH_SITES[key])
        # The launcher keeps its reviewed GIO sites and gains no spawn.
        assert_rows(self, (
            ("line 436", self.assertNotIn, lambda: ('SystemAppLauncher.cpp', 'QProcess'), lambda: matrix.REVIEWED_LAUNCH_SITES),
            ("line 438", self.assertNotIn, lambda: ('SystemAppLauncher.cpp', 'QProcess'), lambda: found),
        ))


class CompiledFixtureTests(unittest.TestCase):
    """Runs the compiled self-test fixtures when a built binary is pointed at.

    The terminal-dock fixture isolates PATH itself, so the present and absent
    cases are properties of the compiled code rather than of the host's
    installed terminals.
    """

    def _run(self, binary: str, arguments: list[str]) -> str:
        with tempfile.TemporaryDirectory() as reports:
            report = Path(reports) / "run.log"
            environment = dict(os.environ)
            environment.setdefault("QT_QPA_PLATFORM", "offscreen")
            # qInfo()/qWarning() are only observable in a captured stream when
            # Qt is forced to stderr; a Windows GUI subsystem build otherwise
            # writes nothing.
            environment.setdefault("QT_FORCE_STDERR_LOGGING", "1")
            completed = run_required(
                [binary] + arguments, 180, env=environment,
                label="canopy-classic-spike " + " ".join(arguments),
                # Qt writes qInfo()/qWarning() through the host's 8-bit code
                # page on Windows; decoding as UTF-8 with replacement keeps a
                # non-ASCII dash from crashing the harness before any assertion
                # runs (the markers asserted below are ASCII).
                encoding="utf-8", errors="replace",
                )
            return ("rc=%d\n" % completed.returncode
                    + completed.stdout + completed.stderr
                    + (report.read_text(encoding="utf-8", errors="replace")
                       if report.exists() else ""))

    def test_compiled_settings_shortcut_and_dock_paths(self):
        binary = os.environ.get("CANOPY_CLASSIC_BINARY")
        if not binary or not Path(binary).is_file():
            self.skipTest("set CANOPY_CLASSIC_BINARY to the built canopy-classic-spike")
        output = self._run(binary, [
            "--enable-system-apps",
            "--approved-art-dir", str(SOURCE / "assets" / "approved"),
            "--self-test-settings",
        ])
        self.assertIn("rc=0", output)
        for marker in ("SETTINGS_SHORTCUT_FIXTURE_PASS",
                       "SETTINGS_DOCK_FIXTURE_PASS"):
            self.assertIn(marker, output)

    def test_compiled_terminal_present_absent_and_unavailable(self):
        binary = os.environ.get("CANOPY_CLASSIC_BINARY")
        if not binary or not Path(binary).is_file():
            self.skipTest("set CANOPY_CLASSIC_BINARY to the built canopy-classic-spike")
        output = self._run(binary, [
            "--enable-system-apps",
            "--approved-art-dir", str(SOURCE / "assets" / "approved"),
            "--self-test-terminal-dock-status",
        ])
        self.assertIn("rc=0", output)
        for marker in ("TERMINAL_DOCK_STATUS_FIXTURE_PASS",
                       "TERMINAL_DOCK_PROBE_FIXTURE_PASS"):
            self.assertIn(marker, output)
        self.assertNotIn("TERMINAL_DOCK_FIXTURE_FAIL", output)

    def test_compiled_terminal_launch_outcomes_are_told_apart(self):
        """A child that exits and one that survives must not share a token.

        Both cases drive the real Terminal tile through the real bridge; the
        only difference is whether the spawned child is still there when the
        bounded observation window closes.
        """
        binary = os.environ.get("CANOPY_CLASSIC_BINARY")
        if not binary or not Path(binary).is_file():
            self.skipTest("set CANOPY_CLASSIC_BINARY to the built canopy-classic-spike")
        cases = (
            ("--self-test-terminal-dock-exit",
             "TERMINAL_DOCK_OUTCOME_FIXTURE_PASS refused:launch_unverified",
             False),
            ("--self-test-terminal-dock-survive",
             "TERMINAL_DOCK_OUTCOME_FIXTURE_PASS launched",
             True),
        )
        for flag, marker, launched in cases:
            with self.subTest(flag=flag):
                output = self._run(binary, [
                    "--enable-system-apps",
                    "--approved-art-dir", str(SOURCE / "assets" / "approved"),
                    flag,
                ])
                self.assertIn("rc=0", output)
                self.assertIn(marker, output)
                self.assertNotIn("TERMINAL_DOCK_OUTCOME_FIXTURE_FAIL", output)
                if launched:
                    self.assertIn('CANOPY_DOCK_ACTIVATED "Terminal" launched', output)
                else:
                    self.assertNotIn('CANOPY_DOCK_ACTIVATED "Terminal" launched', output)


if __name__ == "__main__":
    unittest.main()
