"""Ask every dock and window intent where it actually arrives.

The defect behind #1018 and #1029 is the same: an intent that has an emitter,
a handler and no path between them -- or a path with no test. This file is the
single place that asks, for every intent the Classic dock and window can emit:

* where is it emitted (dock tile, menu, keyboard shortcut)?
* where is it handled?
* does the compiled source actually connect that emitter to that handler?
* does a test drive the whole path, and can that test run on this host?

It is a read-only inventory over ``prototype/classic`` and the pure dock
decision module. It compiles nothing, launches nothing, opens no window and
touches no guest.

Three failure classes are reported separately, never collapsed:

``declared-intent-with-no-handler``
    Something can emit the intent; nothing consumes it.
``handler-with-no-emitter``
    A handler exists, but no declared surface invokes it.
``emitter-with-no-click-test``
    Emitter and handler are connected, but no test drives emitter -> handler.

Two qualifiers are also reported because they change whether a path counts:

``guest-only``
    The path needs the compiled Qt/GIO guest. It is named, not counted whole.
``dock-intent-not-reachable-from-dock``
    A dock intent whose only emitters are a keyboard shortcut or a menu. A dock
    intent that requires the keyboard is not a dock intent.

"Whole" therefore means: emitter, handler, a real connection, a test that
drives that exact path, and a test that can run on the host. Guest-only
coverage is never counted as whole.
"""

from __future__ import annotations

import re
import unittest
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"

SOURCE_FILES = (
    "prototype/classic/Main.qml",
    "prototype/classic/DockTile.qml",
    "prototype/classic/LauncherOverlay.qml",
    "prototype/classic/QuickControlsOverlay.qml",
    "prototype/classic/SettingsPanel.qml",
    "prototype/classic/NotificationCenter.qml",
    "prototype/classic/PreviewWindow.qml",
    "prototype/classic/ShellMenuBar.qml",
    "prototype/classic/ShellMenuPopupSet.qml",
    "prototype/classic/main.cpp",
    "canopy_features/dock/click_intents.py",
)

SOURCES = {
    name: (ROOT / name).read_text(encoding="utf-8") for name in SOURCE_FILES
}

# Signals that are lifecycle, accessibility plumbing or error outcomes rather
# than a user-triggerable intent. Anything outside this set must be inventoried.
NON_INTENT_SIGNALS = frozenset({"closed", "overlayStackEvent"})

DOCK_TITLE_RE = re.compile(r'\{\s*title:\s*"([^"]+)"\s*\}')
SIGNAL_RE = re.compile(r"^\s*signal\s+([A-Za-z_]\w*)\s*\(", re.MULTILINE)
QML_SHORTCUT_RE = re.compile(r'^\s*sequence:\s*"([^"]+)"', re.MULTILINE)
CPP_SHORTCUT_RE = re.compile(r'QKeySequence\(QStringLiteral\("([^"]+)"\)\)')


class Surface(str, Enum):
    DOCK = "dock"
    MENU = "menu"
    KEYBOARD = "keyboard"
    PANEL = "panel"


class Failure(str, Enum):
    NO_HANDLER = "declared-intent-with-no-handler"
    NO_EMITTER = "handler-with-no-emitter"
    DISCONNECTED = "emitter-and-handler-disconnected"
    NO_CLICK_TEST = "emitter-with-no-click-test"
    DOCK_NOT_ON_DOCK = "dock-intent-not-reachable-from-dock"
    GUEST_ONLY = "guest-only"


class Disposition(str, Enum):
    """What was decided about one declared signal, recorded in ADR-0007."""

    IMPLEMENT = "implement"
    DELETE = "delete"
    OWNER_DECISION = "owner-decision"


# The single record every remaining unhandled signal must point at.
DECISIONS_DOC = "docs/decisions/ADR-0007-unhandled-intents.md"

# The four signals #1069 found declared with no handler. Three are deleted
# with their declarations; preference_change stays declared because no
# component in this tree owns post-save propagation for a non-C++ store
# adapter. That ownership question is the decision ADR-0007 records.
DISPOSITIONS = {
    "notification_select": Disposition.DELETE,
    "control_request": Disposition.DELETE,
    "settings_launch_failure": Disposition.DELETE,
    "preference_change": Disposition.OWNER_DECISION,
}


@dataclass(frozen=True)
class Emitter:
    surface: Surface
    source: str
    marker: str
    where: str


@dataclass(frozen=True)
class Intent:
    name: str
    emitters: tuple = ()
    handler: str | None = None
    connected: bool = False
    click_test: str | None = None
    click_test_marker: str | None = None
    handler_proof: tuple | None = None
    guest_only: bool = False
    dock_expected: bool = False
    covers: tuple = ()
    known_gap: str | None = None
    note: str = ""
    # Set only on a signal that is still declared with no handler. It names
    # the decision that explains why the row is allowed to stay open.
    disposition: Disposition | None = None
    decision: str | None = None


def dock_tile(name):
    return Emitter(Surface.DOCK, "prototype/classic/Main.qml",
                   '{ title: "%s" }' % name, "dock tile %s" % name)


def keyboard(source, marker, where):
    return Emitter(Surface.KEYBOARD, source, marker, where)


def menu(source, marker, where):
    return Emitter(Surface.MENU, source, marker, where)


# ---------------------------------------------------------------------------
# The inventory. One row per intent. ``covers`` names the source declaration
# token the row accounts for; the gate fails if any declared token is missing.
# ---------------------------------------------------------------------------

INVENTORY = (
    Intent(
        name="files",
        emitters=(
            dock_tile("Files"),
            keyboard("prototype/classic/Main.qml",
                     'sequence: "Ctrl+Shift+F"', "Ctrl+Shift+F"),
            keyboard("prototype/classic/Main.qml",
                     'sequence: "Ctrl+W"', "Ctrl+W closes the preview"),
            menu("prototype/classic/ShellMenuPopupSet.qml",
                 'text: "Open Files"', "File > Open Files"),
            menu("prototype/classic/Main.qml",
                 'text: "Show Files"', "Tux menu > Show Files"),
        ),
        handler="Main.qml toggles filesPreview; FilesDockLaunchBridge forwards the frozen label",
        handler_proof=("prototype/classic/main.cpp",
                       "class FilesDockLaunchBridge final : public QObject"),
        connected=True,
        click_test="tests/test_classic_desktop_integration.py",
        click_test_marker="--self-test-files-dock-fixture",
        guest_only=True,
        covers=("dock:Files", "signal:activated", "shortcut:Ctrl+Shift+F",
                "shortcut:Ctrl+W"),
        known_gap="guest-only: the compiled Qt/GIO click fixture runs only in "
                  "the classic-qt guest; no host-runnable click drives the tile",
    ),
    Intent(
        name="browser",
        emitters=(dock_tile("Browser"),),
        handler="BrowserDockLaunchBridge -> SystemAppLauncher",
        handler_proof=("prototype/classic/main.cpp",
                       "class BrowserDockLaunchBridge final : public QObject"),
        connected=True,
        click_test="tests/test_classic_browser_dock_integration.py",
        click_test_marker="--self-test-browser-dock-fixture",
        guest_only=True,
        covers=("dock:Browser",),
        known_gap="guest-only: compiled GIO dock fixture; not runnable here",
    ),
    Intent(
        name="mail",
        emitters=(dock_tile("Mail"),),
        handler="MailDockLaunchBridge -> SystemAppLauncher",
        handler_proof=("prototype/classic/main.cpp",
                       "class MailDockLaunchBridge final : public QObject"),
        connected=True,
        click_test="tests/test_classic_mail_dock_integration.py",
        click_test_marker="--self-test-mail-dock-fixture",
        guest_only=True,
        covers=("dock:Mail",),
        known_gap="guest-only: compiled GIO dock fixture; not runnable here",
    ),
    Intent(
        name="calendar",
        emitters=(dock_tile("Calendar"),),
        handler="RemainingDockLaunchBridge -> SystemAppLauncher",
        handler_proof=("prototype/classic/main.cpp",
                       "class RemainingDockLaunchBridge final : public QObject"),
        connected=True,
        click_test="tests/test_classic_remaining_dock_integration.py",
        click_test_marker='NAMES = ("Calendar", "Photos", "Terminal")',
        guest_only=True,
        covers=("dock:Calendar",),
        known_gap="guest-only: compiled GIO dock fixture; not runnable here",
    ),
    Intent(
        name="photos",
        emitters=(dock_tile("Photos"),),
        handler="RemainingDockLaunchBridge -> SystemAppLauncher",
        handler_proof=("prototype/classic/main.cpp",
                       "class RemainingDockLaunchBridge final : public QObject"),
        connected=True,
        click_test="tests/test_classic_remaining_dock_integration.py",
        click_test_marker='NAMES = ("Calendar", "Photos", "Terminal")',
        guest_only=True,
        covers=("dock:Photos",),
        known_gap="guest-only: compiled GIO dock fixture; not runnable here",
    ),
    Intent(
        name="music",
        emitters=(dock_tile("Music"),),
        handler="IntentDockBridge -> SystemAppLauncher",
        handler_proof=("prototype/classic/main.cpp",
                       "class IntentDockBridge final : public QObject"),
        connected=True,
        click_test=None,
        guest_only=True,
        covers=("dock:Music",),
        known_gap="emitter-with-no-click-test: no fixture or host test drives "
                  "the Music tile; only generic IntentDockBridge source tests exist",
        note="Music is the one gated dock label with no compiled fixture.",
    ),
    Intent(
        name="terminal",
        emitters=(dock_tile("Terminal"),),
        handler="TerminalDockLaunchBridge -> GIO or TerminalBackend probe",
        handler_proof=("prototype/classic/main.cpp",
                       "class TerminalDockLaunchBridge final : public QObject"),
        connected=True,
        click_test="tests/test_classic_settings_reachability.py",
        click_test_marker="TERMINAL_DOCK_STATUS_FIXTURE_PASS",
        guest_only=True,
        covers=("dock:Terminal",),
        known_gap="guest-only: compiled terminal/GIO fixtures; not runnable here",
    ),
    Intent(
        name="settings_dock",
        emitters=(dock_tile("Settings"),),
        handler="SettingsDockLaunchBridge -> SettingsPanel.openPanel()",
        handler_proof=("prototype/classic/main.cpp",
                       "class SettingsDockLaunchBridge final : public QObject"),
        connected=True,
        click_test="tests/test_classic_settings_reachability.py",
        click_test_marker="SETTINGS_DOCK_FIXTURE_PASS",
        guest_only=True,
        covers=("dock:Settings",),
        known_gap="guest-only: compiled Qt fixture; the dock->panel path is "
                  "guest-proven, not host-runnable",
    ),
    Intent(
        name="trash",
        emitters=(dock_tile("Trash"),),
        handler="direct SystemAppLauncher.launch connection",
        handler_proof=("prototype/classic/main.cpp",
                       "&systemLauncher, SLOT(launch(QString))"),
        connected=True,
        click_test=None,
        guest_only=True,
        covers=("dock:Trash",),
        known_gap="emitter-with-no-click-test: compact-dock-only tile with no "
                  "fixture or host test",
    ),
    Intent(
        name="launcher",
        emitters=(
            keyboard("prototype/classic/Main.qml",
                     "onActivated: appLauncher.toggleLauncher()",
                     "Ctrl+Space"),
            menu("prototype/classic/Main.qml",
                 'text: "Browse applications"', "Tux menu > Browse applications"),
            menu("prototype/classic/ShellMenuPopupSet.qml",
                 "onTriggered: shellMenus.showLauncherRequested()",
                 "Help > Browse Applications"),
        ),
        handler="LauncherOverlay.openLauncher()",
        handler_proof=("prototype/classic/LauncherOverlay.qml",
                       "function openLauncher()"),
        connected=True,
        click_test=None,
        guest_only=True,
        dock_expected=True,
        covers=("shortcut:Ctrl+Space", "signal:showLauncherRequested"),
        known_gap="#1018: the dock has no launcher tile; only Ctrl+Space, the "
                  "Tux menu and Help reach openLauncher(), and no test drives it",
    ),
    Intent(
        name="launcher_select",
        emitters=(
            Emitter(Surface.PANEL, "prototype/classic/LauncherOverlay.qml",
                    "onClicked: launcher.choose(modelData.title)",
                    "launcher result click"),
        ),
        handler="Main.qml onApplicationSelected (Files only); other names fall back to a message",
        handler_proof=("prototype/classic/Main.qml",
                       "onApplicationSelected: function(applicationName) {"),
        connected=True,
        click_test=None,
        guest_only=True,
        covers=("signal:applicationSelected",),
        known_gap="no click test drives applicationSelected; the native launch "
                  "fixture returns before the fallback signal, and only Files "
                  "has a handler",
    ),
    Intent(
        name="about",
        emitters=(
            menu("prototype/classic/Main.qml",
                 "onTriggered: aboutPopup.open()", "Tux menu > About"),
            menu("prototype/classic/ShellMenuPopupSet.qml",
                 "onTriggered: shellMenus.aboutRequested()", "Help > About"),
        ),
        handler="Main.qml onAboutRequested -> aboutPopup.open()",
        handler_proof=("prototype/classic/Main.qml",
                       "onAboutRequested: aboutPopup.open()"),
        connected=True,
        click_test=None,
        guest_only=True,
        covers=("signal:aboutRequested",),
        known_gap="emitter-with-no-click-test: no test drives either About menu item",
    ),
    Intent(
        name="settings_shortcut",
        emitters=(
            keyboard("prototype/classic/main.cpp",
                     'settingsOpener->setShortcut(QKeySequence(QStringLiteral("Ctrl+Alt+S")))',
                     "Ctrl+Alt+S"),
        ),
        handler="SettingsPanel.togglePanel()",
        handler_proof=("prototype/classic/SettingsPanel.qml",
                       "function togglePanel()"),
        connected=True,
        click_test="tests/test_classic_settings_reachability.py",
        click_test_marker="SETTINGS_SHORTCUT_FIXTURE_PASS",
        guest_only=True,
        covers=("shortcut:Ctrl+Alt+S",),
        known_gap="guest-only: the compiled fixture triggers the real QAction; "
                  "not runnable on the host",
    ),
    Intent(
        name="quick_controls",
        emitters=(
            keyboard("prototype/classic/main.cpp",
                     'QKeySequence(QStringLiteral("Ctrl+Alt+Q"))',
                     "Ctrl+Alt+Q host QShortcut"),
        ),
        handler="QuickControlsOverlay.openControls()",
        handler_proof=("prototype/classic/QuickControlsOverlay.qml",
                       "function openControls()"),
        connected=True,
        click_test=None,
        guest_only=True,
        covers=("shortcut:Ctrl+Alt+Q",),
        known_gap="keyboard-only and no click test: nothing invokes the "
                  "compiled --self-test-quick-controls fixture",
    ),
    Intent(
        name="notification_centre",
        emitters=(
            keyboard("prototype/classic/Main.qml",
                     "onActivated: notificationCenter.toggleCenter()",
                     "Ctrl+Alt+N"),
        ),
        handler="NotificationCenter.toggleCenter()",
        handler_proof=("prototype/classic/NotificationCenter.qml",
                       "function toggleCenter()"),
        connected=True,
        click_test=None,
        guest_only=True,
        covers=("shortcut:Ctrl+Alt+N",),
        known_gap="keyboard-only: the compiled fixture calls openCenter() "
                  "directly, not the shortcut; no dock or bar emitter",
    ),
    Intent(
        name="preference_change",
        emitters=(
            Emitter(Surface.PANEL, "prototype/classic/SettingsPanel.qml",
                    "preferenceChanged(key, value)",
                    "settings option button"),
        ),
        handler=None,
        connected=False,
        click_test=None,
        guest_only=True,
        covers=("signal:preferenceChanged",),
        known_gap="declared-intent-with-no-handler: persistence flows through "
                  "the controller; the QML signal itself has no consumer",
        disposition=Disposition.OWNER_DECISION,
        decision=DECISIONS_DOC + "#preference_change",
        note="Kept declared until an owner names the component responsible "
             "for propagating a QML-originated save to dependent policies.",
    ),
)

BY_NAME = {intent.name: intent for intent in INVENTORY}


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def source_complete(intent):
    """All three legs exist, regardless of where the click test runs."""
    return bool(intent.emitters) and bool(intent.handler) and \
        intent.connected and bool(intent.click_test)


def dock_intent_is_keyboard_only(intent):
    """A dock intent whose only emitters are keyboard or menu surfaces."""
    if not intent.dock_expected:
        return False
    if any(emitter.surface is Surface.DOCK for emitter in intent.emitters):
        return False
    return bool(intent.emitters) and all(
        emitter.surface in (Surface.KEYBOARD, Surface.MENU)
        for emitter in intent.emitters)


def is_whole(intent):
    """Emitter -> handler -> host-runnable test, on a dock surface if required."""
    return (source_complete(intent)
            and not intent.guest_only
            and not dock_intent_is_keyboard_only(intent))


def failures(intent):
    """Return every failure/qualifier that applies, never just the first."""
    found = set()
    if intent.handler and not intent.emitters:
        found.add(Failure.NO_EMITTER)
    if not intent.handler:
        found.add(Failure.NO_HANDLER)
    if intent.emitters and intent.handler and not intent.connected:
        found.add(Failure.DISCONNECTED)
    if intent.emitters and intent.connected and not intent.click_test:
        found.add(Failure.NO_CLICK_TEST)
    if dock_intent_is_keyboard_only(intent):
        found.add(Failure.DOCK_NOT_ON_DOCK)
    if intent.guest_only:
        found.add(Failure.GUEST_ONLY)
    return frozenset(found)


def statuses(intent):
    return tuple(sorted(failure.value for failure in failures(intent)))


def decision_path(intent):
    """The document a decision reference points at, without its anchor."""
    if not intent.decision:
        return None
    return intent.decision.split("#", 1)[0]


def unexplained(intent):
    """A declared signal with no handler and no recorded decision.

    This is the only shape #1069 may still fail on. A row that carries a
    decision reference is explained: the record says why it is open.
    """
    return Failure.NO_HANDLER in failures(intent) and not intent.decision


def unexplained_intents(inventory=INVENTORY):
    return [intent.name for intent in inventory if unexplained(intent)]


def label_for(intent):
    """A report label that carries the decision reference when one exists."""
    if not intent.decision:
        return intent.name
    return "%s [%s]" % (intent.name, intent.decision)


# ---------------------------------------------------------------------------
# Source declaration parsing and drift detection
# ---------------------------------------------------------------------------


def qml_texts():
    return {
        name: text for name, text in SOURCES.items() if name.endswith(".qml")
    }


def parse_dock_titles(main_qml_text):
    return sorted(set(DOCK_TITLE_RE.findall(main_qml_text)))


def parse_intent_signals(qml_sources):
    declared = set()
    for text in qml_sources.values():
        for match in SIGNAL_RE.finditer(text):
            name = match.group(1)
            if name not in NON_INTENT_SIGNALS:
                declared.add(name)
    return sorted(declared)


def parse_shortcuts(main_qml_text, main_cpp_text):
    sequences = set(QML_SHORTCUT_RE.findall(main_qml_text))
    sequences.update(CPP_SHORTCUT_RE.findall(main_cpp_text))
    return sorted(sequences)


def declared_tokens(main_qml_text=None, qml_sources=None, main_cpp_text=None):
    if main_qml_text is None:
        main_qml_text = SOURCES["prototype/classic/Main.qml"]
    if qml_sources is None:
        qml_sources = qml_texts()
    if main_cpp_text is None:
        main_cpp_text = SOURCES["prototype/classic/main.cpp"]
    tokens = set()
    tokens.update("dock:" + title for title in parse_dock_titles(main_qml_text))
    tokens.update("signal:" + name for name in parse_intent_signals(qml_sources))
    tokens.update("shortcut:" + sequence
                  for sequence in parse_shortcuts(main_qml_text, main_cpp_text))
    return tokens


def covered_tokens(inventory=INVENTORY):
    covered = set()
    for intent in inventory:
        covered.update(intent.covers)
    return covered


def unclassified_tokens(tokens, inventory=INVENTORY):
    return sorted(tokens - covered_tokens(inventory))


def unclassified_intents(inventory=INVENTORY, **sources):
    return unclassified_tokens(declared_tokens(**sources), inventory)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def build_report(inventory=INVENTORY):
    whole = [intent.name for intent in inventory if is_whole(intent)]
    guest_complete = [intent.name for intent in inventory
                      if source_complete(intent) and intent.guest_only]
    incomplete = [intent.name for intent in inventory
                  if not source_complete(intent)]
    by_failure = {}
    for failure in Failure:
        names = [intent.name for intent in inventory
                 if failure in failures(intent)]
        if names:
            by_failure[failure.value] = names
    keyboard_only = [intent.name for intent in inventory
                     if intent.emitters and all(
                         emitter.surface in (Surface.KEYBOARD, Surface.MENU)
                         for emitter in intent.emitters)]
    return {
        "total": len(inventory),
        "whole": whole,
        "guest_complete": guest_complete,
        "incomplete": incomplete,
        "by_failure": by_failure,
        "keyboard_or_menu_only": keyboard_only,
        "dock_keyboard_only": [intent.name for intent in inventory
                               if dock_intent_is_keyboard_only(intent)],
        "decisions": {intent.name: intent.decision for intent in inventory
                      if intent.decision},
        "unexplained": [intent.name for intent in inventory
                        if unexplained(intent)],
    }


def format_report(inventory=INVENTORY):
    report = build_report(inventory)
    by_name = {intent.name: intent for intent in inventory}
    lines = [
        "INTENTS: %d" % report["total"],
        "WHOLE (host-runnable): %d %s" % (
            len(report["whole"]), ", ".join(report["whole"]) or "-"),
        "SOURCE-COMPLETE BUT GUEST-ONLY: %d %s" % (
            len(report["guest_complete"]),
            ", ".join(report["guest_complete"]) or "-"),
        "INCOMPLETE: %d %s" % (
            len(report["incomplete"]), ", ".join(report["incomplete"]) or "-"),
    ]
    for failure in Failure:
        names = report["by_failure"].get(failure.value, [])
        labels = [label_for(by_name[name]) if name in by_name else name
                  for name in names]
        lines.append("%s: %d %s" % (
            failure.value, len(names), ", ".join(labels) or "-"))
    lines.append("UNEXPLAINED (no handler, no decision): %d %s" % (
        len(report["unexplained"]), ", ".join(report["unexplained"]) or "-"))
    lines.append("keyboard-or-menu-only paths: %s" % (
        ", ".join(report["keyboard_or_menu_only"]) or "-"))
    lines.append("dock intents not reachable from the dock: %s" % (
        ", ".join(report["dock_keyboard_only"]) or "-"))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Inventory integrity
# ---------------------------------------------------------------------------


class InventoryStructureTests(unittest.TestCase):
    def test_inventory_covers_the_required_intents(self):
        required = {
            "launcher", "settings_dock", "settings_shortcut", "quick_controls",
            "notification_centre", "terminal", "files",
        }
        self.assertTrue(required.issubset(BY_NAME), required - set(BY_NAME))

    def test_intent_names_are_unique(self):
        self.assertEqual(len(BY_NAME), len(INVENTORY))

    def test_every_dock_title_is_classified(self):
        titles = parse_dock_titles(SOURCES["prototype/classic/Main.qml"])
        self.assertTrue(titles)
        unclassified = unclassified_intents()
        for title in titles:
            with self.subTest(title=title):
                self.assertNotIn("dock:" + title, unclassified)

    def test_every_intent_signal_is_classified(self):
        unclassified = unclassified_intents()
        for signal in parse_intent_signals(qml_texts()):
            with self.subTest(signal=signal):
                self.assertNotIn("signal:" + signal, unclassified)

    def test_every_shortcut_is_classified(self):
        unclassified = unclassified_intents()
        for sequence in parse_shortcuts(
                SOURCES["prototype/classic/Main.qml"],
                SOURCES["prototype/classic/main.cpp"]):
            with self.subTest(sequence=sequence):
                self.assertNotIn("shortcut:" + sequence, unclassified)

    def test_no_record_claims_a_token_the_source_does_not_declare(self):
        declared = declared_tokens()
        for intent in INVENTORY:
            for token in intent.covers:
                with self.subTest(intent=intent.name, token=token):
                    self.assertIn(token, declared)

    def test_every_emitter_marker_exists_in_its_source(self):
        for intent in INVENTORY:
            for emitter in intent.emitters:
                with self.subTest(intent=intent.name, emitter=emitter.where):
                    self.assertIn(emitter.source, SOURCES)
                    self.assertIn(emitter.marker, SOURCES[emitter.source])

    def test_every_handler_proof_exists_in_its_source(self):
        for intent in INVENTORY:
            if intent.handler_proof is None:
                self.assertIsNone(intent.handler, intent.name)
                continue
            source, marker = intent.handler_proof
            with self.subTest(intent=intent.name):
                self.assertIn(source, SOURCES)
                self.assertIn(marker, SOURCES[source])

    def test_every_click_test_exists_and_names_its_fixture(self):
        for intent in INVENTORY:
            if intent.click_test is None:
                continue
            path = ROOT / intent.click_test
            with self.subTest(intent=intent.name):
                self.assertTrue(path.is_file(), intent.click_test)
                self.assertIsNotNone(intent.click_test_marker)
                self.assertIn(intent.click_test_marker,
                              path.read_text(encoding="utf-8"))

    def test_every_incomplete_intent_documents_its_gap(self):
        for intent in INVENTORY:
            if is_whole(intent):
                continue
            with self.subTest(intent=intent.name):
                self.assertTrue(intent.known_gap, intent.name)


class DriftTests(unittest.TestCase):
    """A new intent in the source but not in the table must fail the gate."""

    def test_new_dock_tile_in_source_is_unclassified(self):
        anchor = '{ title: "Music" },'
        self.assertIn(anchor, SOURCES["prototype/classic/Main.qml"])
        mutated = SOURCES["prototype/classic/Main.qml"].replace(
            anchor, anchor + '\n                        { title: "Widgets" },', 1)
        self.assertNotEqual(mutated, SOURCES["prototype/classic/Main.qml"])
        unclassified = unclassified_intents(main_qml_text=mutated)
        self.assertIn("dock:Widgets", unclassified)

    def test_new_intent_signal_in_source_is_unclassified(self):
        name = "prototype/classic/NotificationCenter.qml"
        mutated = SOURCES[name] + "\n    signal widgetsRequested()\n"
        qml = qml_texts()
        qml[name] = mutated
        unclassified = unclassified_intents(qml_sources=qml)
        self.assertIn("signal:widgetsRequested", unclassified)

    def test_new_shortcut_in_source_is_unclassified(self):
        anchor = 'sequence: "Ctrl+Alt+N"'
        self.assertIn(anchor, SOURCES["prototype/classic/Main.qml"])
        mutated = SOURCES["prototype/classic/Main.qml"].replace(
            anchor, anchor + '\n    }\n    Shortcut {\n        sequence: "Ctrl+Alt+X"', 1)
        unclassified = unclassified_intents(main_qml_text=mutated)
        self.assertIn("shortcut:Ctrl+Alt+X", unclassified)

    def test_current_source_has_no_unclassified_intents(self):
        self.assertEqual(unclassified_intents(), [])


# ---------------------------------------------------------------------------
# Classification behaviour
# ---------------------------------------------------------------------------


def fixture(*, emitters=None, handler: str | None = "fixture handler",
            connected=True, click_test: str | None =
            "tests/test_c100_dock_intent_wiring.py",
            guest_only=False) -> Intent:
    return Intent(
        name="fixture",
        emitters=(dock_tile("Files"),) if emitters is None else emitters,
        handler=handler,
        connected=connected,
        click_test=click_test,
        click_test_marker="class IntentTableTests",
        guest_only=guest_only,
        dock_expected=True,
    )


class ClassificationTests(unittest.TestCase):
    def test_intent_with_all_three_legs_is_whole(self):
        self.assertTrue(is_whole(fixture()))
        # A real row with all three legs is still not whole: guest-only.
        settings = BY_NAME["settings_dock"]
        self.assertTrue(source_complete(settings))
        self.assertFalse(is_whole(settings))
        self.assertIn(Failure.GUEST_ONLY, failures(settings))

    def test_intent_without_handler_is_reported(self):
        real = BY_NAME["preference_change"]
        self.assertIn(Failure.NO_HANDLER, failures(real))
        self.assertFalse(is_whole(real))
        self.assertIn(Failure.NO_HANDLER, failures(fixture(handler=None)))

    def test_handler_without_emitter_is_reported(self):
        # No real row carries a handler with no emitter any more:
        # ``dock_decision_mapper`` was deleted rather than wired, because the
        # compiled shell already resolves the click (see
        # tests/test_c100_dock_intent_wiring.py). The classifier must still
        # report the class, so it is proven on a synthetic record.
        self.assertNotIn("dock_decision_mapper", BY_NAME)
        self.assertEqual([intent.name for intent in INVENTORY
                          if Failure.NO_EMITTER in failures(intent)], [])
        self.assertIn(Failure.NO_EMITTER, failures(fixture(emitters=())))
        self.assertFalse(is_whole(fixture(emitters=())))

    def test_emitter_and_handler_without_a_path_is_reported(self):
        broken = fixture(connected=False)
        self.assertIn(Failure.DISCONNECTED, failures(broken))
        self.assertFalse(is_whole(broken))

    def test_emitter_without_click_test_is_reported(self):
        real = BY_NAME["music"]
        self.assertIn(Failure.NO_CLICK_TEST, failures(real))
        self.assertFalse(is_whole(real))
        self.assertIn(Failure.NO_CLICK_TEST,
                      failures(fixture(click_test=None)))

    def test_dock_intent_reached_only_by_keyboard_or_menu_is_flagged(self):
        real = BY_NAME["launcher"]
        self.assertTrue(real.dock_expected)
        self.assertNotIn(Surface.DOCK, [e.surface for e in real.emitters])
        self.assertIn(Failure.DOCK_NOT_ON_DOCK, failures(real))
        self.assertFalse(is_whole(real))
        keyboard_only = fixture(emitters=(
            keyboard("prototype/classic/Main.qml", 'sequence: "Ctrl+Space"',
                     "Ctrl+Space"),
        ))
        self.assertIn(Failure.DOCK_NOT_ON_DOCK, failures(keyboard_only))

    def test_guest_only_coverage_is_not_counted_whole(self):
        real = BY_NAME["terminal"]
        self.assertTrue(source_complete(real))
        self.assertTrue(real.guest_only)
        self.assertFalse(is_whole(real))
        self.assertIn(Failure.GUEST_ONLY, failures(real))

    def test_failure_classes_are_distinct_and_are_not_collapsed(self):
        self.assertEqual(
            {failure.value for failure in Failure},
            {
                "declared-intent-with-no-handler",
                "handler-with-no-emitter",
                "emitter-and-handler-disconnected",
                "emitter-with-no-click-test",
                "dock-intent-not-reachable-from-dock",
                "guest-only",
            },
        )
        self.assertNotEqual(failures(fixture(handler=None)),
                            failures(fixture(emitters=())))
        self.assertNotEqual(failures(fixture(click_test=None)),
                            failures(fixture(handler=None)))

    def test_whole_requires_a_host_runnable_click_test(self):
        self.assertFalse(is_whole(fixture(guest_only=True)))
        self.assertFalse(is_whole(fixture(click_test=None)))
        self.assertFalse(is_whole(fixture(connected=False)))


# ---------------------------------------------------------------------------
# Verdict
# ---------------------------------------------------------------------------


class VerdictTests(unittest.TestCase):
    def test_report_partitions_every_intent(self):
        report = build_report()
        partitions = (report["whole"], report["guest_complete"],
                      report["incomplete"])
        names = [name for group in partitions for name in group]
        self.assertEqual(len(names), report["total"])
        self.assertEqual(set(names), set(BY_NAME))
        self.assertEqual(sum(map(len, partitions)), report["total"])

    def test_report_lists_whole_and_broken_separately(self):
        report = build_report()
        self.assertTrue(set(report["whole"]).isdisjoint(report["guest_complete"]))
        self.assertTrue(set(report["whole"]).isdisjoint(report["incomplete"]))
        self.assertIn("launcher", report["dock_keyboard_only"])
        self.assertIn("music", report["by_failure"]["emitter-with-no-click-test"])
        self.assertNotIn("handler-with-no-emitter", report["by_failure"])
        self.assertIn("preference_change",
                      report["by_failure"]["declared-intent-with-no-handler"])
        self.assertIn("terminal", report["guest_complete"])

    def test_no_whole_intent_depends_on_the_guest(self):
        for intent in INVENTORY:
            if is_whole(intent):
                with self.subTest(intent=intent.name):
                    self.assertFalse(intent.guest_only)
                    self.assertTrue(intent.click_test)

    def test_format_report_is_stable_and_names_the_counts(self):
        report = build_report()
        text = format_report()
        self.assertIn("INTENTS: %d" % len(INVENTORY), text)
        self.assertIn("WHOLE (host-runnable): %d" % len(report["whole"]), text)
        self.assertIn("dock intents not reachable from the dock: launcher", text)


# ---------------------------------------------------------------------------
# Dispositions — the four signals #1069 found declared with no handler
# ---------------------------------------------------------------------------

# Deleted signals: their name, the file that declared them and the inventory
# row that used to account for them.  ``None`` means the signal never had an
# inventory row: preferenceSaveFailed was classified as a non-intent error
# outcome and emitted only, duplicating the selectionMessage the refusal branch
# already writes.
DELETED_SIGNALS = {
    "notificationSelected": (
        "prototype/classic/NotificationCenter.qml", "notification_select"),
    "controlRequested": (
        "prototype/classic/QuickControlsOverlay.qml", "control_request"),
    "settingsLaunchFailed": (
        "prototype/classic/SettingsPanel.qml", "settings_launch_failure"),
    "preferenceSaveFailed": (
        "prototype/classic/SettingsPanel.qml", None),
}

DELETED_TOKENS = ("signal:notificationSelected", "signal:controlRequested",
                  "signal:settingsLaunchFailed")


class DeletionTests(unittest.TestCase):
    def test_notification_select_is_deleted(self):
        self.assertIs(DISPOSITIONS["notification_select"], Disposition.DELETE)
        self.assertNotIn("notification_select", BY_NAME)
        self.assertNotIn(
            "signal notificationSelected",
            SOURCES["prototype/classic/NotificationCenter.qml"])

    def test_control_request_is_deleted(self):
        self.assertIs(DISPOSITIONS["control_request"], Disposition.DELETE)
        self.assertNotIn("control_request", BY_NAME)
        self.assertNotIn(
            "signal controlRequested",
            SOURCES["prototype/classic/QuickControlsOverlay.qml"])

    def test_settings_launch_failure_is_deleted_from_both_panels(self):
        self.assertIs(DISPOSITIONS["settings_launch_failure"],
                      Disposition.DELETE)
        self.assertNotIn("settings_launch_failure", BY_NAME)
        for name in ("prototype/classic/QuickControlsOverlay.qml",
                     "prototype/classic/SettingsPanel.qml"):
            with self.subTest(source=name):
                self.assertNotIn("signal settingsLaunchFailed", SOURCES[name])

    def test_deleted_signals_are_declared_nowhere_and_emitted_nowhere(self):
        for signal, (_, row) in DELETED_SIGNALS.items():
            self.assertNotIn(row, BY_NAME)
            for source, text in SOURCES.items():
                with self.subTest(signal=signal, source=source):
                    self.assertNotIn("signal " + signal, text)
                    self.assertNotIn(signal + "(", text)

    def test_deleted_tokens_are_no_longer_declared_in_the_source(self):
        declared = declared_tokens()
        for token in DELETED_TOKENS:
            self.assertNotIn(token, declared)

    def test_deleted_signals_reappearing_are_unclassified_again(self):
        name = "prototype/classic/NotificationCenter.qml"
        qml = qml_texts()
        qml[name] = SOURCES[name] + \
            "\n    signal notificationSelected(string identifier)\n"
        self.assertIn("signal:notificationSelected",
                      unclassified_intents(qml_sources=qml))


class DecisionRecordTests(unittest.TestCase):
    def test_each_of_the_four_signals_has_a_recorded_disposition(self):
        self.assertEqual(set(DISPOSITIONS), {
            "notification_select", "control_request",
            "settings_launch_failure", "preference_change"})
        for name, disposition in DISPOSITIONS.items():
            with self.subTest(signal=name):
                self.assertIsInstance(disposition, Disposition)
        doc = (ROOT / DECISIONS_DOC).read_text(encoding="utf-8")
        for name, disposition in DISPOSITIONS.items():
            with self.subTest(signal=name):
                self.assertIn("| `%s` | %s |" % (name, disposition.value),
                              doc)

    def test_preference_change_needs_an_owner_decision(self):
        self.assertIs(DISPOSITIONS["preference_change"],
                      Disposition.OWNER_DECISION)
        real = BY_NAME["preference_change"]
        self.assertIs(real.disposition, Disposition.OWNER_DECISION)
        self.assertIsNone(real.handler)
        self.assertEqual(real.decision,
                         DECISIONS_DOC + "#preference_change")
        source = SOURCES["prototype/classic/SettingsPanel.qml"]
        self.assertIn("signal preferenceChanged", source)
        self.assertIn("UNHANDLED-INTENT: preference_change", source)

    def test_the_marker_names_the_decision_before_the_declaration(self):
        source = SOURCES["prototype/classic/SettingsPanel.qml"]
        marker = source.index("UNHANDLED-INTENT: preference_change")
        declaration = source.index("signal preferenceChanged")
        self.assertLess(marker, declaration)
        self.assertIn(DECISIONS_DOC + "#preference_change",
                      source[marker:declaration])

    def test_every_remaining_unhandled_signal_carries_a_decision(self):
        for intent in INVENTORY:
            if Failure.NO_HANDLER in failures(intent):
                with self.subTest(intent=intent.name):
                    self.assertTrue(intent.decision, intent.name)
                    self.assertTrue(intent.disposition, intent.name)
        self.assertEqual(unexplained_intents(), [])

    def test_the_report_reports_zero_unexplained_rows(self):
        text = format_report()
        self.assertIn("UNEXPLAINED (no handler, no decision): 0 -", text)

    def test_the_report_names_the_decision_instead_of_a_bare_failure(self):
        lines = [line for line in format_report().splitlines()
                 if line.startswith(Failure.NO_HANDLER.value + ":")]
        self.assertEqual(len(lines), 1)
        self.assertIn("preference_change [%s#preference_change]"
                      % DECISIONS_DOC, lines[0])

    def test_decision_references_resolve_to_a_real_document_heading(self):
        for intent in INVENTORY:
            if not intent.decision:
                continue
            with self.subTest(intent=intent.name):
                path = ROOT / decision_path(intent)
                self.assertTrue(path.is_file(), intent.decision)
                anchor = intent.decision.split("#", 1)[1]
                self.assertIn("## " + anchor,
                              path.read_text(encoding="utf-8"))

    def test_negative_control_a_fifth_unhandled_signal_is_unexplained(self):
        fifth = Intent(
            name="widget_request",
            emitters=(dock_tile("Files"),),
            handler=None,
            connected=False,
            click_test=None,
            guest_only=True,
        )
        inventory = INVENTORY + (fifth,)
        self.assertIn("widget_request", unexplained_intents(inventory))
        self.assertIn("widget_request",
                      build_report(inventory)["unexplained"])
        text = format_report(inventory)
        self.assertIn(
            "UNEXPLAINED (no handler, no decision): 1 widget_request", text)
        self.assertNotIn("UNEXPLAINED (no handler, no decision): 0", text)

    def test_negative_control_is_falsifiable_by_the_decision_alone(self):
        decided = Intent(
            name="widget_request",
            emitters=(dock_tile("Files"),),
            handler=None,
            connected=False,
            click_test=None,
            guest_only=True,
            disposition=Disposition.OWNER_DECISION,
            decision=DECISIONS_DOC + "#widget_request",
        )
        self.assertEqual(unexplained_intents(INVENTORY + (decided,)), [])


if __name__ == "__main__":
    print(format_report())
    print()
    unittest.main(verbosity=2)
