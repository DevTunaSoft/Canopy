"""Composition seams between the pure Classic shell layers, and one real bridge.

Each pure module already has its own unit tests. This file proves the *seams*
between them still fit: it feeds one module's real output into the next
module's real input, using trusted fixture data and in-process fakes for host
boundaries only. No compositor, X11/Wayland connection, VM, network, Qt build,
process launch or visual asset is involved, and no module under test is
modified.

Seams and their state at this head
----------------------------------
 1. registry->launcher-catalogue ................. proven end to end
 2. preferences-store->settings-panel ............ proven end to end
 3. notification-rows->notification-panel ........ skipped at this head (#915)
 4. dock-pin-order->dock-presentation ............ proven end to end
 5. window-contract->dock-active-window .......... proven end to end
 6. window-contract->ewmh-allowlist .............. proven end to end
 7. shell-pack-inventory->host-status ............ proven end to end

Six of the seven seams are proven end to end. One is skipped, and a skipped
seam is not coverage: the suite reports it as skipped and the reason names the
change that unblocks it. ``SEAM_DOC_PHRASES`` mirrors the table above and
``test_00`` fails if this docstring and the ledger disagree, so the count of
"proven" lines can never drift into a claim of total coverage.

The window seam had two contracts that did not meet: the window manager keys
windows on ``0x``-prefixed lowercase hex strings (its grammar allows one to
sixteen digits) while :mod:`canopy_features.dock.active_window_mapping` keys
focus on positive ints and validates them itself. ``hex_window_id_to_int``
below is the bridge. It lives in this test module on purpose: its job is to
prove the two contracts meet, not to become production surface. It pins the
canonical eight-digit EWMH form, is total on its input domain, and names every
refusal:

  ``not-text``         not a ``str`` at all
  ``empty``            ``""`` or the bare prefix ``"0x"``
  ``missing-prefix``   a hex-looking value without the lowercase ``0x`` prefix
  ``not-hex``          a prefix followed by anything but ``[0-9a-f]``
  ``wrong-length``     a value that fits 32 bits but is not eight digits wide
  ``exceeds-32-bits``  a value wider than ``0xffffffff``
  ``zero``             ``0x00000000``, which names no X11 window

The adapter accepts only the canonical eight-digit form: a short id is refused
rather than zero-extended, so the width of a published id is never guessed.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from canopy_core.registry import scan_shell_packs
from canopy_core.shell_host import ShellHost
from canopy_features.dock import active_window_mapping as dock
from canopy_features.dock import click_intents
from canopy_features.dock import dock_action_preview
from canopy_features.dock import dock_pin_persistence
from canopy_features.dock import dock_pinned_items
from canopy_features.dock import dock_presentation_intent
from canopy_features.dock import dock_running_indicators
from canopy_features.dock import keyboard_navigation
from canopy_features.dock import notification_badges
from canopy_features.settings import preferences_store
from canopy_features.settings import shell_pack_selection
from canopy_features.windows import native_window_management

ALPHA = "org.example.alpha"
BETA = "org.example.beta"
DUPLICATE = "org.example.duplicate"

SEAM_REGISTRY = "registry->launcher-catalogue"
SEAM_PREFERENCES = "preferences-store->settings-panel"
SEAM_NOTIFICATION_PANEL = "notification-rows->notification-panel"
SEAM_DOCK_PINS = "dock-pin-order->dock-presentation"
SEAM_WINDOW_BRIDGE = "window-contract->dock-active-window"
SEAM_WINDOW_EWMH = "window-contract->ewmh-allowlist"
SEAM_PACK_STATUS = "shell-pack-inventory->host-status"

SEAMS = (
    SEAM_REGISTRY,
    SEAM_PREFERENCES,
    SEAM_NOTIFICATION_PANEL,
    SEAM_DOCK_PINS,
    SEAM_WINDOW_BRIDGE,
    SEAM_WINDOW_EWMH,
    SEAM_PACK_STATUS,
)

# Modules that must be importable before a seam can run at all.
SEAM_MODULES = {
    SEAM_REGISTRY: ("canopy_core.registry", "canopy_core.shell_host"),
    SEAM_PREFERENCES: ("canopy_features.settings.preferences_store",),
    SEAM_NOTIFICATION_PANEL: ("canopy_features.notifications.panel_model",),
    SEAM_DOCK_PINS: (
        "canopy_features.dock.dock_pin_persistence",
        "canopy_features.dock.dock_pinned_items",
        "canopy_features.dock.dock_action_preview",
    ),
    SEAM_WINDOW_BRIDGE: (
        "canopy_features.windows.native_window_management",
        "canopy_features.dock.active_window_mapping",
    ),
    SEAM_WINDOW_EWMH: ("canopy_features.windows.native_window_management",),
    SEAM_PACK_STATUS: (
        "canopy_features.settings.shell_pack_selection",
        "canopy_core.shell_host",
    ),
}

# The exact phrase each seam must carry in this module's docstring. test_00
# compares this table with __doc__, so a rename or a stale claim fails.
SEAM_DOC_PHRASES = {
    SEAM_REGISTRY: "proven end to end",
    SEAM_PREFERENCES: "proven end to end",
    SEAM_NOTIFICATION_PANEL: "skipped at this head (#915)",
    SEAM_DOCK_PINS: "proven end to end",
    SEAM_WINDOW_BRIDGE: "proven end to end",
    SEAM_WINDOW_EWMH: "proven end to end",
    SEAM_PACK_STATUS: "proven end to end",
}

# Seams that cannot run at this head even though their modules exist, plus the
# seams whose module is missing. Every reason names the unblocking change.
SEAM_SKIP_REASONS = {
    SEAM_NOTIFICATION_PANEL: (
        "canopy_features.notifications.panel_model is absent at this head; "
        "the pure panel model that filters dismissed rows is carried by "
        "PR #915 (feat/notifications-panel-model-20261203), so rows -> panel "
        "model -> badge cannot be composed without inventing its API"),
}

# -- window seam fixtures -------------------------------------------------
# Canonical 32-bit XIDs, as the EWMH snapshot publishes them.
BROWSER_HEX = "0x03a00001"
FILES_HEX = "0x03a00002"
OFFSCREEN_HEX = "0x03a00003"
BROWSER_INT = 0x03A00001
FILES_INT = 0x03A00002

# Host-supplied owner binding. The window snapshot carries an id, workspace
# and title, not a desktop id; binding a window to the application that owns
# it is the host's job, and the dock allowlist still decides the tile.
WINDOW_OWNERS = {
    BROWSER_HEX: "firefox.desktop",
    FILES_HEX: "nemo.desktop",
    OFFSCREEN_HEX: "gnome-terminal.desktop",
}
EXPECTED_TILES = {
    BROWSER_HEX: "Browser",
    FILES_HEX: "Files",
    OFFSCREEN_HEX: "Terminal",
}

# -- the adapter ----------------------------------------------------------
REFUSAL_NOT_TEXT = "not-text"
REFUSAL_EMPTY = "empty"
REFUSAL_MISSING_PREFIX = "missing-prefix"
REFUSAL_NOT_HEX = "not-hex"
REFUSAL_WRONG_LENGTH = "wrong-length"
REFUSAL_EXCEEDS_32_BITS = "exceeds-32-bits"
REFUSAL_ZERO = "zero"

REFUSALS = frozenset({
    REFUSAL_NOT_TEXT, REFUSAL_EMPTY, REFUSAL_MISSING_PREFIX, REFUSAL_NOT_HEX,
    REFUSAL_WRONG_LENGTH, REFUSAL_EXCEEDS_32_BITS, REFUSAL_ZERO,
})

_HEX_DIGITS = frozenset("0123456789abcdef")
_HEX_ID_WIDTH = 8
_UINT32_MAX = 0xFFFFFFFF


class WindowIdRefusal(ValueError):
    """A contract window id that cannot become a dock window id.

    ``refusal`` is one of :data:`REFUSALS`; the message repeats it so a log
    reader sees the same name the test asserts on.
    """

    def __init__(self, refusal, value):
        if refusal not in REFUSALS:  # pragma: no cover - programming error
            raise AssertionError("unknown refusal: " + repr(refusal))
        super().__init__("%s: %r" % (refusal, value))
        self.refusal = refusal
        self.value = value


def hex_window_id_to_int(window_id):
    """Bridge a window-manager hex id to the int id the dock mapping keys on.

    The window contract publishes canonical ``0x`` + eight lowercase hex
    digits; the dock's ``FocusEvent`` accepts only an exact ``int`` in
    ``1..MAX_WINDOW_ID``. This function is pure, allocation-bounded and total:
    every input either returns the int or raises :class:`WindowIdRefusal` with
    one of the names below.

    Refusal order matters and is deliberate:

    1. a non-``str`` is ``not-text`` (``bool``/``int``/``bytes`` are not ids);
    2. ``""`` is ``empty``, and a bare ``"0x"`` is ``empty`` too - a prefix is
       not a value;
    3. a value without the lowercase ``0x`` prefix is ``missing-prefix``
       (the contract grammar is lowercase only, so ``0X`` is refused rather
       than case-folded);
    4. anything but ``[0-9a-f]`` after the prefix is ``not-hex``;
    5. a value above ``0xffffffff`` is ``exceeds-32-bits`` - checked before
       width so an overflowing id is named for the overflow, not the length;
    6. a 32-bit value that is not exactly eight digits wide is
       ``wrong-length``: zero-extending or truncating would be a guess about
       the published id;
    7. ``0x00000000`` is ``zero``: X11 uses it for "no window", and the dock
       would accept it as a focus target, so the adapter refuses it here.
    """
    if type(window_id) is not str:
        raise WindowIdRefusal(REFUSAL_NOT_TEXT, window_id)
    if not window_id:
        raise WindowIdRefusal(REFUSAL_EMPTY, window_id)
    if not window_id.startswith("0x"):
        raise WindowIdRefusal(REFUSAL_MISSING_PREFIX, window_id)
    body = window_id[2:]
    if not body:
        raise WindowIdRefusal(REFUSAL_EMPTY, window_id)
    if any(char not in _HEX_DIGITS for char in body):
        raise WindowIdRefusal(REFUSAL_NOT_HEX, window_id)
    value = int(body, 16)
    if value > _UINT32_MAX:
        raise WindowIdRefusal(REFUSAL_EXCEEDS_32_BITS, window_id)
    if len(body) != _HEX_ID_WIDTH:
        raise WindowIdRefusal(REFUSAL_WRONG_LENGTH, window_id)
    if value == 0:
        raise WindowIdRefusal(REFUSAL_ZERO, window_id)
    return value


# -- fixtures -------------------------------------------------------------
class _DummyPresentation:
    """Minimal trusted presentation adapter for the ShellHost lifecycle."""

    def prepare(self):
        return None

    def activate(self):
        return None

    def deactivate(self):
        return None

    def dispose(self):
        return None


def _write_pack(root, dirname, pack_id, capabilities=("dock",)):
    """Create one valid metadata-only Shell Pack fixture under ``root``."""
    directory = root / dirname
    (directory / "ui").mkdir(parents=True)
    (directory / "ui" / "Main.qml").write_text(
        "// composition fixture; never loaded\n", encoding="utf-8")
    manifest = {
        "manifest_version": 1,
        "id": pack_id,
        "name": pack_id.rsplit(".", 1)[-1].title(),
        "description": "Composition test fixture pack",
        "shell_api": 1,
        "kind": "presentation",
        "ui_engine": "qt-qml",
        "entrypoint": "ui/Main.qml",
        "capabilities": list(capabilities),
        "switch_strategy": "same-session",
        "permissions": [],
    }
    (directory / "manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8")
    return directory


def _snapshot(active_window=BROWSER_HEX):
    """One authoritative desktop snapshot: two visible windows, one elsewhere.

    Every window is on the current workspace except ``OFFSCREEN_HEX``, so the
    contract has a real reason to refuse activating it.
    """
    return native_window_management.parse_snapshot({
        "source": "composition-test",
        "workspaces": [
            {"identifier": "main", "ordinal": 1, "name": "Main"},
            {"identifier": "other", "ordinal": 2, "name": "Other"},
        ],
        "windows": [
            {"window_id": BROWSER_HEX, "workspace": "main", "title": "Browser"},
            {"window_id": FILES_HEX, "workspace": "main", "title": "Files"},
            {"window_id": OFFSCREEN_HEX, "workspace": "other",
             "title": "Terminal"},
        ],
        "current_workspace": "main",
        "active_window": active_window,
    })


def _lit_tiles(state):
    """The tiles the dock would highlight; one entry at most, by contract."""
    return tuple(tile for tile in sorted(dock.TRUSTED_TILES)
                 if tile == state.tile)


class CompositionSeamTests(unittest.TestCase):
    """One test per seam plus ledger self-checks over the whole file."""

    seam_state = {}
    ran = set()
    skipped = {}

    @classmethod
    def setUpClass(cls):
        state = {}
        for seam in SEAMS:
            if seam in SEAM_SKIP_REASONS:
                state[seam] = ("skipped", SEAM_SKIP_REASONS[seam])
                continue
            missing = [name for name in SEAM_MODULES[seam]
                       if importlib.util.find_spec(name) is None]
            if missing:
                state[seam] = (
                    "skipped", "module absent at this head: " + ", ".join(missing))
            else:
                state[seam] = ("ran", "")
        cls.seam_state = state
        cls.ran = set()
        cls.skipped = {}

    def _skip(self, seam, reason):
        type(self).skipped[seam] = reason
        self.skipTest(reason)

    def _require(self, seam):
        status, reason = type(self).seam_state[seam]
        if status == "skipped":
            self._skip(seam, reason)

    def _done(self, seam):
        type(self).ran.add(seam)

    @staticmethod
    def _msg(module, prop):
        return "%s: %s (unittest shows expected and actual)" % (module, prop)

    def _catalog(self):
        """Two valid packs, one duplicated id and one broken directory."""
        tmp = tempfile.TemporaryDirectory(prefix="canopy-c100-seams-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        _write_pack(root, "alpha", ALPHA, ("dock",))
        _write_pack(root, "beta", BETA, ("dock", "top-bar"))
        _write_pack(root, "dup-one", DUPLICATE)
        _write_pack(root, "dup-two", DUPLICATE)
        (root / "broken").mkdir()
        return root, scan_shell_packs(root)

    # -- ledger ---------------------------------------------------------
    def test_00_docstring_matches_the_seam_ledger(self):
        doc = globals()["__doc__"] or ""
        for seam in SEAMS:
            self.assertIn(
                seam, doc,
                self._msg("tests.test_c100_composition_seams",
                          "the docstring must name the seam: " + seam))
            self.assertIn(
                SEAM_DOC_PHRASES[seam], doc,
                self._msg("tests.test_c100_composition_seams",
                          "the docstring must state the seam's real state: "
                          + seam))
        proven = [seam for seam in SEAMS
                  if SEAM_DOC_PHRASES[seam] == "proven end to end"]
        self.assertEqual(
            len(proven), 6,
            self._msg("tests.test_c100_composition_seams",
                      "six seams are proven and one is skipped"))
        self.assertIn(
            "Six of the seven seams are proven end to end", doc,
            self._msg("tests.test_c100_composition_seams",
                      "the docstring must state the proven count in words"))
        self.assertIn(
            "is not coverage", doc,
            self._msg("tests.test_c100_composition_seams",
                      "the docstring must not let a skip read as coverage"))

    # -- seam 1 ---------------------------------------------------------
    def test_01_registry_to_launcher_catalogue(self):
        self._require(SEAM_REGISTRY)
        _root, catalog = self._catalog()

        self.assertEqual(
            catalog.get(ALPHA).pack_id, ALPHA,
            self._msg("canopy_core.registry",
                      "a registered pack id must be listable by PackScan.get"))
        self.assertEqual(
            tuple(pack.pack_id for pack in catalog.packs), (ALPHA, BETA),
            self._msg("canopy_core.registry",
                      "the catalogue must list exactly the accepted pack ids"))
        self.assertIsNone(
            catalog.get(DUPLICATE),
            self._msg("canopy_core.registry",
                      "a duplicated pack id must not be listed under a winner"))
        duplicate_problems = [
            problem for problem in catalog.problems
            if problem.reason == "duplicate pack ID rejected"]
        self.assertEqual(
            tuple(problem.location for problem in duplicate_problems),
            ("dup-one", "dup-two"),
            self._msg("canopy_core.registry",
                      "both duplicate locations must be reported and named"))
        self.assertIsNone(
            catalog.get("org.example.broken"),
            self._msg("canopy_core.registry",
                      "an invalid pack directory must not reach the catalogue"))
        self.assertEqual(
            tuple(pack.pack_id
                  for pack in catalog.compatible(frozenset({"dock"}))),
            (ALPHA,),
            self._msg("canopy_core.registry",
                      "the launcher must be able to filter by host capability"))
        self.assertEqual(
            tuple(pack.pack_id
                  for pack in catalog.compatible(frozenset({"top-bar"}))),
            (),
            self._msg("canopy_core.registry",
                      "a pack needing an ungranted capability must not list"))
        self.assertEqual(
            catalog.checked_directories, 5,
            self._msg("canopy_core.registry",
                      "the scan must inspect exactly the five directories"))
        self._done(SEAM_REGISTRY)

    # -- seam 2 ---------------------------------------------------------
    def test_02_preferences_store_to_settings_panel(self):
        self._require(SEAM_PREFERENCES)
        tmp = tempfile.TemporaryDirectory(prefix="canopy-c100-prefs-")
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "preferences.json"

        store = preferences_store.PreferencesStore(path)
        self.assertEqual(
            store.setPreference("reduced_motion", "reduce"), True,
            self._msg("canopy_features.settings.preferences_store",
                      "a panel write must be accepted by the store"))
        self.assertEqual(
            store.view("reduced_motion")["value"], "reduce",
            self._msg("canopy_features.settings.preferences_store",
                      "the panel view must render the value just stored"))
        self.assertEqual(
            store.snapshot()["reduced_motion"]["value"], "reduce",
            self._msg("canopy_features.settings.preferences_store",
                      "the panel snapshot must agree with the store"))
        reopened = preferences_store.PreferencesStore(path)
        self.assertEqual(
            reopened.get("reduced_motion"), "reduce",
            self._msg("canopy_features.settings.preferences_store",
                      "a panel reopened from disk must see the written value"))
        self.assertEqual(
            reopened.view("theme")["value"], "system",
            self._msg("canopy_features.settings.preferences_store",
                      "an unwritten preference must render its default"))
        self.assertEqual(
            store.setPreference("theme", "neon"), False,
            self._msg("canopy_features.settings.preferences_store",
                      "an out-of-domain value must be refused, not stored"))
        self.assertEqual(
            store.get("theme"), "system",
            self._msg("canopy_features.settings.preferences_store",
                      "a refused write must leave the previous value intact"))
        self.assertEqual(
            store.view("network")["available"], False,
            self._msg("canopy_features.settings.preferences_store",
                      "a key with no persisted contract must render unavailable"))
        self.assertLessEqual(
            len(store.lastError()), 96,
            self._msg("canopy_features.settings.preferences_store",
                      "the refusal shown to the panel must stay bounded"))

        path.write_bytes(b"{not valid json")
        corrupt = preferences_store.PreferencesStore(path)
        self.assertEqual(
            corrupt.status, preferences_store.STATUS_CORRUPT,
            self._msg("canopy_features.settings.preferences_store",
                      "a corrupt document must be reported as corrupt"))
        self.assertEqual(
            corrupt.get("reduced_motion"), "unset",
            self._msg("canopy_features.settings.preferences_store",
                      "a corrupt document must fall back to defaults"))
        self.assertEqual(
            Path(str(path) + preferences_store.QUARANTINE_SUFFIX).exists(), True,
            self._msg("canopy_features.settings.preferences_store",
                      "rejected bytes must be quarantined before defaults win"))
        self._done(SEAM_PREFERENCES)

    # -- seam 3 ---------------------------------------------------------
    def test_03_notification_rows_to_notification_panel(self):
        self._require(SEAM_NOTIFICATION_PANEL)
        # find_spec says the module is importable at this head, so the skip
        # reason above is stale. Say so instead of passing silently.
        self._skip(
            SEAM_NOTIFICATION_PANEL,
            "canopy_features.notifications.panel_model is importable at this "
            "head; extend this seam to compose rows -> panel model -> badge "
            "and assert a dismissed row never counts (PR #915)")

    # -- seam 4 ---------------------------------------------------------
    def test_04_dock_pin_order_to_dock_presentation(self):
        self._require(SEAM_DOCK_PINS)
        tmp = tempfile.TemporaryDirectory(prefix="canopy-c100-dock-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        store = dock_pin_persistence.DockPinStore.for_user(root, "alice")
        for app_id in ("Browser", "Mail", "Files"):
            self.assertEqual(
                store.pin(app_id), True,
                self._msg("canopy_features.dock.dock_pin_persistence",
                          "a fresh pin must be persisted"))
        self.assertEqual(
            store.snapshot(), ("Browser", "Mail", "Files"),
            self._msg("canopy_features.dock.dock_pin_persistence",
                      "persistence must return the pin order it accepted"))

        pinned = dock_pinned_items.PinnedItems(items=store.snapshot())
        indicators = dock_running_indicators.IndicatorState(
            sequence=5, owners=((101, "Files"),))
        focus = keyboard_navigation.DockFocusOrder(list(store.snapshot()))
        focus.focus("Files")
        intent = click_intents.ClickIntent(
            click_intents.IntentKind.FOCUS, "Files", "running")
        preview = dock_action_preview.compose_dock_action_preview(
            intent, pinned, indicators, focus, "Files")
        self.assertEqual(
            preview.status, dock_action_preview.APPROVED,
            self._msg("canopy_features.dock.dock_action_preview",
                      "presentation must approve a pinned, running, focused tile"))
        self.assertEqual(
            preview.pinned_index, 2,
            self._msg("canopy_features.dock.dock_action_preview",
                      "the presentation index must equal the persisted index"))

        store.move("Files", 0)
        self.assertEqual(
            store.snapshot(), ("Files", "Browser", "Mail"),
            self._msg("canopy_features.dock.dock_pin_persistence",
                      "a persisted reorder must be reflected by the store"))
        moved_pins = dock_pinned_items.PinnedItems(items=store.snapshot())
        moved_focus = keyboard_navigation.DockFocusOrder(list(store.snapshot()))
        moved_focus.focus("Files")
        moved = dock_action_preview.compose_dock_action_preview(
            intent, moved_pins, indicators, moved_focus, "Files")
        self.assertEqual(
            moved.pinned_index, 0,
            self._msg("canopy_features.dock.dock_action_preview",
                      "the new persisted order must drive the index unchanged"))

        reopened = dock_pin_persistence.DockPinStore.for_user(root, "alice")
        self.assertEqual(
            reopened.snapshot(), ("Files", "Browser", "Mail"),
            self._msg("canopy_features.dock.dock_pin_persistence",
                      "a restart must recover the same pin order"))
        self.assertEqual(
            store.pin("Files"), False,
            self._msg("canopy_features.dock.dock_pin_persistence",
                      "a duplicate pin must be an idempotent no-op"))
        self.assertEqual(
            store.snapshot(), ("Files", "Browser", "Mail"),
            self._msg("canopy_features.dock.dock_pin_persistence",
                      "a duplicate pin must not alter the persisted order"))
        self.assertEqual(
            store.unpin("Mail"), True,
            self._msg("canopy_features.dock.dock_pin_persistence",
                      "unpinning an existing tile must persist"))

        missing_pins = dock_pinned_items.PinnedItems(items=store.snapshot())
        missing_focus = keyboard_navigation.DockFocusOrder(list(store.snapshot()))
        missing = dock_action_preview.compose_dock_action_preview(
            click_intents.ClickIntent(
                click_intents.IntentKind.LAUNCH, "Calendar", "installed"),
            missing_pins, indicators, missing_focus, "Calendar")
        self.assertEqual(
            missing.reason, dock_action_preview.REASON_NOT_PINNED,
            self._msg("canopy_features.dock.dock_action_preview",
                      "an unpinned tile must be denied for the pinned property"))

        badges = notification_badges.NotificationBadges(["Files", "Mail"])
        badges.set("Files", 2)
        presentation = dock_presentation_intent.compose_dock_presentation_intent(
            intent, indicators, badges)
        self.assertEqual(
            presentation.status, dock_presentation_intent.STATUS_READY,
            self._msg("canopy_features.dock.dock_presentation_intent",
                      "trusted running and badged tiles must produce a view"))
        self.assertEqual(
            (presentation.running_tiles, presentation.badge_tiles,
             presentation.total_pids), (1, 1, 1),
            self._msg("canopy_features.dock.dock_presentation_intent",
                      "running, badge and PID counts must match the sources"))
        untrusted = notification_badges.NotificationBadges(["Files", "Evil"])
        untrusted.set("Evil", 1)
        denied = dock_presentation_intent.compose_dock_presentation_intent(
            intent, indicators, untrusted)
        self.assertEqual(
            denied.reason, dock_presentation_intent.REASON_UNTRUSTED_SURFACE,
            self._msg("canopy_features.dock.dock_presentation_intent",
                      "a badge outside the approved surface must be refused"))
        self._done(SEAM_DOCK_PINS)

    # -- seam 5 ---------------------------------------------------------
    def test_05_window_contract_to_dock_active_window(self):
        self._require(SEAM_WINDOW_BRIDGE)
        manager = native_window_management.NativeWindowManager(_snapshot())
        allowlist = dock.OwnerAllowlist()
        state = dock.FocusState()

        # Activation 1: the contract plans it, the adapter converts the id,
        # the dock maps the owner and lights exactly one tile.
        plan = manager.plan_activation(BROWSER_HEX)
        self.assertEqual(
            plan.outcome, "planned",
            self._msg("canopy_features.windows.native_window_management",
                      "activating the active snapshot window must plan"))
        self.assertEqual(
            plan.command.arguments, (BROWSER_HEX,),
            self._msg("canopy_features.windows.native_window_management",
                      "the plan must carry the contract's own hex window id"))
        browser_int = hex_window_id_to_int(plan.command.arguments[0])
        self.assertEqual(
            browser_int, BROWSER_INT,
            self._msg("tests.test_c100_composition_seams",
                      "the adapter must convert the planned hex id exactly"))
        manager.observe(active_window=BROWSER_HEX)
        state, result = dock.from_host_payload(
            state,
            {"window_id": browser_int, "owner": WINDOW_OWNERS[BROWSER_HEX],
             "sequence": 1},
            allowlist)
        self.assertEqual(
            result.status, dock.MAPPED,
            self._msg("canopy_features.dock.active_window_mapping",
                      "the activated window's owner must map to a tile"))
        self.assertEqual(
            state.tile, EXPECTED_TILES[BROWSER_HEX],
            self._msg("canopy_features.dock.active_window_mapping",
                      "the dock must highlight the tile of the activated window"))
        self.assertEqual(
            _lit_tiles(state), ("Browser",),
            self._msg("canopy_features.dock.active_window_mapping",
                      "no other tile may be highlighted"))

        # Activation 2: a second window takes focus; the first goes inactive.
        second = manager.plan_activation(FILES_HEX)
        self.assertEqual(
            second.outcome, "planned",
            self._msg("canopy_features.windows.native_window_management",
                      "a second on-workspace window must also be activatable"))
        files_int = hex_window_id_to_int(second.command.arguments[0])
        self.assertNotEqual(
            files_int, browser_int,
            self._msg("tests.test_c100_composition_seams",
                      "two windows must not collapse to one dock id"))
        manager.observe(active_window=FILES_HEX)
        self.assertEqual(
            manager.snapshot.active_window, FILES_HEX,
            self._msg("canopy_features.windows.native_window_management",
                      "the read-back must fold the activated window into state"))
        self.assertEqual(
            hex_window_id_to_int(manager.snapshot.active_window), files_int,
            self._msg("tests.test_c100_composition_seams",
                      "the adapter must agree on the plan and the read-back"))
        state, result = dock.from_host_payload(
            state,
            {"window_id": files_int, "owner": WINDOW_OWNERS[FILES_HEX],
             "sequence": 2},
            allowlist)
        self.assertEqual(
            (result.status, state.tile), (dock.MAPPED, "Files"),
            self._msg("canopy_features.dock.active_window_mapping",
                      "the dock must move to the newly activated window"))
        self.assertEqual(
            _lit_tiles(state), ("Files",),
            self._msg("canopy_features.dock.active_window_mapping",
                      "the previously active tile must not stay highlighted"))
        self.assertNotEqual(
            state.window_id, browser_int,
            self._msg("canopy_features.dock.active_window_mapping",
                      "the dock must forget the first window's id"))

        # An inactive event for the window that just lost focus is a no-op.
        before = state
        state, result = dock.from_host_payload(
            state,
            {"window_id": browser_int, "sequence": 3, "state": "inactive"},
            allowlist)
        self.assertEqual(
            result.status, dock.IGNORED,
            self._msg("canopy_features.dock.active_window_mapping",
                      "an inactive event must not be read as a focus change"))
        self.assertEqual(
            state, before,
            self._msg("canopy_features.dock.active_window_mapping",
                      "an inactive event must leave the highlighted tile alone"))

        # A window on another workspace cannot be activated, so nothing lights.
        refused = manager.plan_activation(OFFSCREEN_HEX)
        self.assertEqual(
            (refused.outcome, refused.reason),
            (native_window_management.NO_COMMAND, "off_workspace_window"),
            self._msg("canopy_features.windows.native_window_management",
                      "an off-workspace activation must be refused, not planned"))
        self.assertIsNone(
            refused.command,
            self._msg("canopy_features.windows.native_window_management",
                      "a refused activation must carry no command"))
        self.assertEqual(
            _lit_tiles(state), ("Files",),
            self._msg("canopy_features.dock.active_window_mapping",
                      "a refused activation must not move the highlight"))

        # The active window closes: the contract offers recovery, the dock
        # clears the closed window and follows the fallback.
        recovery = manager.plan_focus_recovery(FILES_HEX)
        self.assertEqual(
            recovery.outcome, "planned",
            self._msg("canopy_features.windows.native_window_management",
                      "closing the active window must offer a fallback"))
        state, result = dock.close_window(state, files_int, 4)
        self.assertEqual(
            (result.status, state.tile, state.window_id),
            (dock.WINDOW_CLOSED, None, None),
            self._msg("canopy_features.dock.active_window_mapping",
                      "closing the active window must clear the highlight"))
        self.assertEqual(
            _lit_tiles(state), (),
            self._msg("canopy_features.dock.active_window_mapping",
                      "no tile may stay highlighted after the close"))
        fallback_int = hex_window_id_to_int(recovery.command.arguments[0])
        self.assertEqual(
            fallback_int, browser_int,
            self._msg("tests.test_c100_composition_seams",
                      "the recovery target must be the surviving window"))
        state, result = dock.from_host_payload(
            state,
            {"window_id": fallback_int, "owner": WINDOW_OWNERS[BROWSER_HEX],
             "sequence": 5},
            allowlist)
        self.assertEqual(
            (result.status, _lit_tiles(state)), (dock.MAPPED, ("Browser",)),
            self._msg("canopy_features.dock.active_window_mapping",
                      "the dock must highlight the recovery fallback"))

        # Closing a window that is not active changes nothing.
        before = state
        state, result = dock.close_window(state, files_int, 6)
        self.assertEqual(
            (result.status, state), (dock.IGNORED, before),
            self._msg("canopy_features.dock.active_window_mapping",
                      "closing an inactive window must not clear the highlight"))

        # The adapter's output is always inside the dock's own id bound.
        self.assertEqual(
            dock.FocusState(fallback_int).window_id, browser_int,
            self._msg("canopy_features.dock.active_window_mapping",
                      "the bridged id must satisfy the dock's FocusState"))
        self.assertLess(
            fallback_int, dock.MAX_WINDOW_ID,
            self._msg("canopy_features.dock.active_window_mapping",
                      "a 32-bit XID must stay inside the dock's id bound"))
        self._done(SEAM_WINDOW_BRIDGE)

    # -- seam 6 ---------------------------------------------------------
    def test_06_window_contract_to_ewmh_allowlist(self):
        self._require(SEAM_WINDOW_EWMH)
        manager = native_window_management.NativeWindowManager(_snapshot())
        plan = manager.plan_activation(BROWSER_HEX)
        self.assertEqual(
            plan.command.operation,
            native_window_management.EWMH_ACTIVE_WINDOW,
            self._msg("canopy_features.windows.native_window_management",
                      "activation must use the allowlisted EWMH property"))
        self.assertEqual(
            plan.command.verify_property,
            native_window_management.EWMH_ACTIVE_WINDOW,
            self._msg("canopy_features.windows.native_window_management",
                      "activation must be verified through _NET_ACTIVE_WINDOW"))
        self.assertEqual(
            plan.command.to_dict()["executed"], False,
            self._msg("canopy_features.windows.native_window_management",
                      "a plan must remain a descriptor, never an execution"))
        with self.assertRaises(
                native_window_management.SnapshotError,
                msg=self._msg(
                    "canopy_features.windows.native_window_management",
                    "an unknown EWMH property must be refused")):
            native_window_management.NativeCommand(
                intent="activate",
                facility=native_window_management.FACILITY_EWMH,
                operation="_NET_UNKNOWN_PROPERTY",
                arguments=(BROWSER_HEX,),
                verify_property=native_window_management.EWMH_ACTIVE_WINDOW,
            )
        with self.assertRaises(
                native_window_management.SnapshotError,
                msg=self._msg(
                    "canopy_features.windows.native_window_management",
                    "EWMH activation must not verify through a KWin property")):
            native_window_management.NativeCommand(
                intent="activate",
                facility=native_window_management.FACILITY_EWMH,
                operation=native_window_management.EWMH_ACTIVE_WINDOW,
                arguments=(BROWSER_HEX,),
                verify_property="currentDesktop",
            )
        missing = manager.plan_activation("0xdeadbeef")
        self.assertEqual(
            (missing.outcome, missing.reason),
            (native_window_management.NO_COMMAND, "unknown_window"),
            self._msg("canopy_features.windows.native_window_management",
                      "an unknown window must yield no command"))
        self._done(SEAM_WINDOW_EWMH)

    # -- seam 7 ---------------------------------------------------------
    def test_07_shell_pack_inventory_to_host_status(self):
        self._require(SEAM_PACK_STATUS)
        inventory = shell_pack_selection.inventory_snapshot()
        self.assertEqual(
            tuple(entry["pack_id"] for entry in inventory),
            shell_pack_selection.BUILTIN_IDS,
            self._msg("canopy_features.settings.shell_pack_selection",
                      "the inventory order must match the declared order"))
        self.assertEqual(
            all(shell_pack_selection.validate_pack_id(entry["pack_id"])
                == entry["pack_id"] for entry in inventory), True,
            self._msg("canopy_features.settings.shell_pack_selection",
                      "every inventory identity must pass the same validator"))
        self.assertEqual(
            all(entry["tier"] == shell_pack_selection.INCLUDED_TIER
                for entry in inventory), True,
            self._msg("canopy_features.settings.shell_pack_selection",
                      "no inventory entry may acquire a paid tier"))

        ledger = shell_pack_selection.PackSwitchLedger("org.canopy.classic")
        token = ledger.prepare("org.canopy.modern")
        self.assertEqual(
            token, "selection-1",
            self._msg("canopy_features.settings.shell_pack_selection",
                      "a prepared switch must return its one-use token"))
        committed = ledger.commit(token)
        self.assertEqual(
            (committed.committed_id, committed.pending_id),
            ("org.canopy.modern", None),
            self._msg("canopy_features.settings.shell_pack_selection",
                      "a committed switch must name the pack and clear pending"))
        self.assertEqual(
            committed.history,
            ("org.canopy.classic->org.canopy.modern",),
            self._msg("canopy_features.settings.shell_pack_selection",
                      "the history must record the actual transition"))

        _root, catalog = self._catalog()
        host = ShellHost(
            catalog,
            {ALPHA: _DummyPresentation, BETA: _DummyPresentation},
            frozenset({"dock", "top-bar"}),
        )
        self.assertIsNone(
            host.audit_snapshot().active_pack_id,
            self._msg("canopy_core.shell_host",
                      "the host status line must start with no active pack"))
        self.assertEqual(
            host.switch(ALPHA).status, "SWITCHED",
            self._msg("canopy_core.shell_host",
                      "a pack in the validated inventory must switch"))
        self.assertEqual(
            host.audit_snapshot().active_pack_id, ALPHA,
            self._msg("canopy_core.shell_host",
                      "the status line must name the pack just activated"))
        self.assertEqual(
            host.audit_snapshot().needs_recovery, False,
            self._msg("canopy_core.shell_host",
                      "a clean switch must not set the recovery flag"))
        self.assertEqual(
            host.switch(DUPLICATE).status, "REJECTED",
            self._msg("canopy_core.shell_host",
                      "a duplicated pack id must never be switched to"))
        self.assertEqual(
            host.audit_snapshot().active_pack_id, ALPHA,
            self._msg("canopy_core.shell_host",
                      "a refused switch must leave the status line unchanged"))
        self._done(SEAM_PACK_STATUS)

    # -- ledger ---------------------------------------------------------
    def test_99_every_seam_is_proven_or_recorded_skipped(self):
        cls = type(self)
        self.assertEqual(
            set(SEAM_MODULES), set(cls.seam_state),
            self._msg("tests.test_c100_composition_seams",
                      "the ledger must cover every declared seam"))
        for seam in SEAMS:
            if seam in cls.skipped:
                reason = cls.skipped[seam]
                self.assertEqual(
                    bool(reason.strip()), True,
                    self._msg("tests.test_c100_composition_seams",
                              "a skipped seam must record a reason: " + seam))
            else:
                self.assertEqual(
                    seam in cls.ran, True,
                    self._msg("tests.test_c100_composition_seams",
                              "a seam neither ran nor was recorded: " + seam))
        self.assertIn(
            "#915", cls.skipped.get(SEAM_NOTIFICATION_PANEL, ""),
            self._msg("tests.test_c100_composition_seams",
                      "the skipped seam must name the PR that unblocks it"))
        self.assertEqual(
            len(cls.ran), 6,
            self._msg("tests.test_c100_composition_seams",
                      "six seams must exercise real modules end to end"))
        self.assertEqual(
            len(cls.skipped), 1,
            self._msg("tests.test_c100_composition_seams",
                      "exactly one seam is skipped, and it is not coverage"))


class WindowIdAdapterTests(unittest.TestCase):
    """The hex-to-int bridge alone: one named refusal per failure family.

    These are contract assertions, not coverage padding: each case pins the
    exact refusal name the dock seam depends on when a bad id arrives.
    """

    def assert_refusal(self, value, refusal):
        with self.assertRaises(WindowIdRefusal) as caught:
            hex_window_id_to_int(value)
        self.assertEqual(
            caught.exception.refusal, refusal,
            "hex_window_id_to_int(%r): expected refusal %r" % (value, refusal))
        self.assertIn(
            refusal, str(caught.exception),
            "the refusal name must appear in its message")

    def test_refusals_are_named_and_stable(self):
        self.assertEqual(
            REFUSALS,
            frozenset({"not-text", "empty", "missing-prefix", "not-hex",
                       "wrong-length", "exceeds-32-bits", "zero"}),
            "every adapter refusal must keep its documented name")
        self.assertEqual(
            issubclass(WindowIdRefusal, ValueError), True,
            "a bad id must raise a ValueError so host code can catch it")

    def test_non_text_is_refused(self):
        for value in (0x03A00001, b"0x03a00001", None, 0.5, ("0x03a00001",)):
            self.assert_refusal(value, REFUSAL_NOT_TEXT)

    def test_empty_is_refused(self):
        self.assert_refusal("", REFUSAL_EMPTY)
        self.assert_refusal("0x", REFUSAL_EMPTY)

    def test_missing_prefix_is_refused(self):
        self.assert_refusal("03a00001", REFUSAL_MISSING_PREFIX)
        self.assert_refusal("0X03a00001", REFUSAL_MISSING_PREFIX)
        self.assert_refusal(" 0x03a00001", REFUSAL_MISSING_PREFIX)

    def test_non_hex_is_refused(self):
        for value in ("0x03a0000g", "0x03a 0001", "0x03A00001",
                      "0x03a00001\n", "0x-3a00001"):
            self.assert_refusal(value, REFUSAL_NOT_HEX)

    def test_wrong_length_is_refused(self):
        self.assert_refusal("0x1", REFUSAL_WRONG_LENGTH)
        self.assert_refusal("0x03a0000", REFUSAL_WRONG_LENGTH)
        self.assert_refusal("0x003a00001", REFUSAL_WRONG_LENGTH)
        self.assert_refusal("0x0000000000003a01", REFUSAL_WRONG_LENGTH)

    def test_value_wider_than_32_bits_is_refused(self):
        for value in ("0x100000000", "0xfffffffff", "0xffffffffffffffff"):
            self.assert_refusal(value, REFUSAL_EXCEEDS_32_BITS)

    def test_zero_names_no_window(self):
        self.assert_refusal("0x00000000", REFUSAL_ZERO)

    def test_canonical_ids_convert_exactly(self):
        self.assertEqual(
            hex_window_id_to_int("0x03a00001"), 0x03A00001,
            "a canonical id must convert to its exact int")
        self.assertEqual(
            hex_window_id_to_int("0xffffffff"), 0xFFFFFFFF,
            "the largest 32-bit XID must convert, not be refused")
        self.assertEqual(
            type(hex_window_id_to_int("0x00000001")), int,
            "the bridge must return an exact int for the dock's validator")
        self.assertNotEqual(
            hex_window_id_to_int("0x03a00001"),
            hex_window_id_to_int("0x03a00002"),
            "adjacent ids must not collapse to one dock id")


if __name__ == "__main__":
    unittest.main()
