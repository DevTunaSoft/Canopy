"""Read-only composition test for the pure Classic shell layers.

The pure modules are each tested alone; this file proves the seams between
them still fit after a signature or contract change. It uses only the real
modules at this head, temporary directories and in-process fakes for host
boundaries. No compositor, VM, network, Qt build, process launch or visual
asset is involved, and no module under test is modified.

Seams (see ``SEAM_MODULES``):

* registry -> launcher catalogue          (ran)
* preferences store -> settings panel     (ran)
* notification rows -> panel model        (ran)
* dock pin order -> dock presentation     (ran)
* window contract -> dock active window   (skipped: no bridge at this head)
* window contract EWMH allowlist          (ran)
* shell pack inventory -> host status     (ran)
* notification rows -> centre badge       (ran; substitute for the panel model)
* desktop entry -> catalogue -> search    (ran; supplementary catalogue chain)

Every skipped seam records a concrete reason in the test output; the final
self-check fails if a seam neither ran nor is recorded as skipped.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from canopy_core.registry import scan_shell_packs
from canopy_core.shell_host import ShellHost
from canopy_features.dock import click_intents
from canopy_features.dock import dock_action_preview
from canopy_features.dock import dock_pin_persistence
from canopy_features.dock import dock_pinned_items
from canopy_features.dock import dock_presentation_intent
from canopy_features.dock import dock_running_indicators
from canopy_features.dock import keyboard_navigation
from canopy_features.dock import notification_badges
from canopy_features.launcher import catalog_search
from canopy_features.launcher import desktop_entry_parser
from canopy_features.launcher import launcher_catalog_ingest
from canopy_features.notifications import center_badge
from canopy_features.notifications import dismissal_store
from canopy_features.notifications import host_snapshot_producer
from canopy_features.notifications import panel_model
from canopy_features.settings import preferences_store
from canopy_features.settings import shell_pack_selection
from canopy_features.windows import native_window_management
from tests.fixture_files_support import write_metadata_pack as _write_pack

ALPHA, BETA, DUPLICATE, SEAM_REGISTRY, SEAM_PREFERENCES, SEAM_NOTIFICATION_PANEL = (
    "org.example.alpha",
    "org.example.beta",
    "org.example.duplicate",
    "registry->launcher-catalogue",
    "preferences-store->settings-panel",
    "notification-rows->panel-model",
)
SEAM_DOCK_PINS = "dock-pin-order->dock-presentation"
SEAM_WINDOW_BRIDGE = "window-contract->dock-active-window"
SEAM_WINDOW_EWMH, SEAM_PACK_STATUS, SEAM_NOTIFICATION_BADGE, SEAM_LAUNCHER_CHAIN = (
    "window-contract-ewmh-allowlist",
    "shell-pack-inventory->host-status",
    "notification-rows->centre-badge",
    "desktop-entry->launcher-catalogue->search",
)

# Every seam names the modules that must be importable for it to run.
SEAM_MODULES = {
    SEAM_REGISTRY: ("canopy_core.registry", "canopy_core.shell_host"),
    SEAM_PREFERENCES: ("canopy_features.settings.preferences_store",),
    SEAM_NOTIFICATION_PANEL: (
        "canopy_features.notifications.host_snapshot_producer",
        "canopy_features.notifications.panel_model",
        "canopy_features.notifications.dismissal_store",
    ),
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
    SEAM_NOTIFICATION_BADGE: (
        "canopy_features.notifications.host_snapshot_producer",
        "canopy_features.notifications.center_badge",
    ),
    SEAM_LAUNCHER_CHAIN: (
        "canopy_features.launcher.desktop_entry_parser",
        "canopy_features.launcher.launcher_catalog_ingest",
        "canopy_features.launcher.catalog_search",
    ),
}

# Both modules of the bridge exist, but no module at this head converts the
# manager's hex-string window ids into the int-keyed host payload that
# ``active_window_mapping`` consumes. The seam is recorded rather than faked
# with test-local glue.
FORCED_SKIPS = {
    SEAM_WINDOW_BRIDGE: (
        "no bridge at this head: canopy_features.windows.native_window_management "
        "carries hex-string window ids, while "
        "canopy_features.dock.active_window_mapping requires int window ids and "
        "a window.state.changed payload; composing them would need a module "
        "this test is not allowed to import or invent"
    ),
}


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


class ShellCompositionTests(unittest.TestCase):
    """One test per seam plus a self-check over the seam ledger."""

    seam_state, ran, skipped = {}, set(), {}

    @classmethod
    def setUpClass(cls):
        state = {}
        for seam, modules in SEAM_MODULES.items():
            if seam in FORCED_SKIPS:
                state[seam] = ("skipped", FORCED_SKIPS[seam])
                continue
            missing = [name for name in modules
                       if importlib.util.find_spec(name) is None]
            if missing:
                state[seam] = (
                    "skipped", "module absent at this head: " + ", ".join(missing))
            else:
                state[seam] = ("ran", "")
        cls.seam_state, cls.ran, cls.skipped = state, set(), {}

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
        """Create a catalog with two valid packs, one duplicate and one broken."""
        tmp = tempfile.TemporaryDirectory(prefix="canopy-c100-composition-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        _write_pack(root, "alpha", ALPHA, ("dock",))
        _write_pack(root, "beta", BETA, ("dock", "top-bar"))
        _write_pack(root, "dup-one", DUPLICATE)
        _write_pack(root, "dup-two", DUPLICATE)
        (root / "broken").mkdir()
        return root, scan_shell_packs(root)

    # -- seam 1 ---------------------------------------------------------
    def test_01_registry_to_launcher_catalogue(self):
        self._require(SEAM_REGISTRY)
        _root, catalog = self._catalog()

        self.assertEqual(
            catalog.get(ALPHA).pack_id, ALPHA,
            self._msg("canopy_core.registry",
                      "a registered pack id must be listable by PackScan.get"))
        self.assertEqual(
            catalog.get(BETA).pack_id, BETA,
            self._msg("canopy_core.registry",
                      "every accepted pack id must be listable, not only the first"))
        self.assertEqual(
            tuple(pack.pack_id for pack in catalog.packs), (ALPHA, BETA),
            self._msg("canopy_core.registry",
                      "the catalogue must list exactly the accepted pack ids"))
        self.assertIsNone(
            catalog.get(DUPLICATE),
            self._msg("canopy_core.registry",
                      "a duplicated pack id must not be listed under any winner"))
        duplicate_problems = [
            problem for problem in catalog.problems
            if problem.reason == "duplicate pack ID rejected"]
        self.assertEqual(
            len(duplicate_problems), 2,
            self._msg("canopy_core.registry",
                      "both duplicate directories must be reported, not one"))
        self.assertEqual(
            tuple(problem.location for problem in duplicate_problems),
            ("dup-one", "dup-two"),
            self._msg("canopy_core.registry",
                      "both duplicate locations must be named in the report"))
        self.assertIsNone(
            catalog.get("org.example.broken"),
            self._msg("canopy_core.registry",
                      "an invalid pack directory must not reach the catalogue"))
        self.assertEqual(
            tuple(pack.pack_id for pack in catalog.compatible(frozenset({"dock"}))),
            (ALPHA,),
            self._msg("canopy_core.registry",
                      "the launcher catalogue must filter by host capabilities"))
        self.assertEqual(
            tuple(pack.pack_id
                  for pack in catalog.compatible(frozenset({"dock", "top-bar"}))),
            (ALPHA, BETA),
            self._msg("canopy_core.registry",
                      "a pack whose capabilities are all granted must be listed"))
        self.assertEqual(
            tuple(pack.pack_id for pack in catalog.compatible(frozenset({"top-bar"}))),
            (),
            self._msg("canopy_core.registry",
                      "a pack needing an ungranted capability must not be listed"))
        self.assertIsNone(
            catalog.get("org.example.absent"),
            self._msg("canopy_core.registry",
                      "a name that was never registered must not be listable"))
        self.assertEqual(
            catalog.checked_directories, 5,
            self._msg("canopy_core.registry",
                      "the scan must inspect exactly the five pack directories"))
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
                      "the panel write must be accepted by the store"))
        self.assertEqual(
            store.get("reduced_motion"), "reduce",
            self._msg("canopy_features.settings.preferences_store",
                      "the value the panel wrote must be the value the store returns"))
        self.assertEqual(
            store.view("reduced_motion")["value"], "reduce",
            self._msg("canopy_features.settings.preferences_store",
                      "the panel view must render the stored value"))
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
                      "an unwritten preference must render its declared default"))
        self.assertEqual(
            store.setPreference("theme", "dark"), True,
            self._msg("canopy_features.settings.preferences_store",
                      "a second declared preference must be writable"))
        self.assertEqual(
            store.get("theme"), "dark",
            self._msg("canopy_features.settings.preferences_store",
                      "the second write must round-trip through the store"))
        self.assertEqual(
            store.setPreference("theme", "neon"), False,
            self._msg("canopy_features.settings.preferences_store",
                      "an out-of-domain value must be refused, not stored"))
        self.assertEqual(
            store.get("theme"), "dark",
            self._msg("canopy_features.settings.preferences_store",
                      "a refused write must leave the previous value intact"))
        self.assertLessEqual(
            len(store.lastError()), 96,
            self._msg("canopy_features.settings.preferences_store",
                      "the refusal reason shown to the panel must stay bounded"))
        self.assertEqual(
            store.view("network")["available"], False,
            self._msg("canopy_features.settings.preferences_store",
                      "a key with no persisted contract must render unavailable"))

        path.write_bytes(b"{not valid json")
        corrupt = preferences_store.PreferencesStore(path)
        self.assertEqual(
            corrupt.status, preferences_store.STATUS_CORRUPT,
            self._msg("canopy_features.settings.preferences_store",
                      "a corrupt document must be reported as corrupt"))
        self.assertEqual(
            corrupt.get("reduced_motion"), "unset",
            self._msg("canopy_features.settings.preferences_store",
                      "a corrupt document must fall back to defaults, not crash"))
        self.assertEqual(
            Path(str(path) + preferences_store.QUARANTINE_SUFFIX).exists(), True,
            self._msg("canopy_features.settings.preferences_store",
                      "rejected bytes must be quarantined before defaults are used"))
        self._done(SEAM_PREFERENCES)

    # -- seam 3 ---------------------------------------------------------
    def test_03_notification_rows_to_panel_model(self):
        self._require(SEAM_NOTIFICATION_PANEL)
        tmp = tempfile.TemporaryDirectory(prefix="canopy-c100-notifications-")
        self.addCleanup(tmp.cleanup)
        store_path = Path(tmp.name) / "dismissals.json"

        producer = host_snapshot_producer.HostSnapshotProducer()
        self.addCleanup(producer.close)
        producer.publish("app.catalog.changed", {"item_count": 3})
        producer.publish("session.state.changed", {"state": "active"})
        snapshot = producer.snapshot()
        producer.close()
        self.assertEqual(
            len(snapshot.records), 2,
            self._msg("canopy_features.notifications.host_snapshot_producer",
                      "each delivered host event must become exactly one row"))

        store = dismissal_store.DismissalStore(store_path)
        self.assertEqual(
            store.status, dismissal_store.STATUS_MISSING,
            self._msg("canopy_features.notifications.dismissal_store",
                      "a fresh durable store must start missing, not corrupt"))
        model = panel_model.NotificationPanelModel(store)
        view = model.render(snapshot)
        self.assertEqual(
            view.status, panel_model.STATUS_OK,
            self._msg("canopy_features.notifications.panel_model",
                      "a healthy durable store must yield an ok panel view"))
        self.assertEqual(
            view.degraded, False,
            self._msg("canopy_features.notifications.panel_model",
                      "a healthy durable store must not degrade the panel"))
        self.assertEqual(
            tuple(row.identity for row in view.rows),
            tuple(panel_model.panel_identity(record.id)
                  for record in snapshot.records),
            self._msg("canopy_features.notifications.panel_model",
                      "panel identities must be the canonical ids of the rows"))
        self.assertEqual(
            tuple(dismissal_store.notification_identity(record.id)
                  for record in snapshot.records),
            tuple(row.identity for row in view.rows),
            self._msg("canopy_features.notifications.dismissal_store",
                      "the store identity adapter must agree with the panel"))
        self.assertEqual(
            tuple(row.summary for row in view.rows),
            tuple(record.title for record in snapshot.records),
            self._msg("canopy_features.notifications.panel_model",
                      "panel summaries must render the produced row titles"))
        self.assertEqual(
            tuple(row.dismiss_available for row in view.rows), (True, True),
            self._msg("canopy_features.notifications.panel_model",
                      "every produced row must offer dismissal on a healthy store"))
        self.assertEqual(
            tuple(row.reason for row in view.rows),
            (panel_model.REASON_NONE, panel_model.REASON_NONE),
            self._msg("canopy_features.notifications.panel_model",
                      "no produced row may carry a dismissal refusal reason"))

        dismissed_identity = view.rows[0].identity
        self.assertEqual(
            model.dismiss(dismissed_identity), True,
            self._msg("canopy_features.notifications.panel_model",
                      "dismissing a rendered row must persist through the store"))
        self.assertEqual(
            store.is_dismissed(dismissed_identity), True,
            self._msg("canopy_features.notifications.dismissal_store",
                      "the durable store must remember the dismissal"))
        self.assertEqual(
            store.status, dismissal_store.STATUS_OK,
            self._msg("canopy_features.notifications.dismissal_store",
                      "the store must report ok after a persisted dismissal"))
        after = model.render(snapshot)
        self.assertEqual(
            tuple(row.identity for row in after.rows),
            (view.rows[1].identity,),
            self._msg("canopy_features.notifications.panel_model",
                      "the dismissed row must disappear on the next render"))
        self.assertEqual(
            store.unmatched_count(
                {row.identity for row in view.rows}), 0,
            self._msg("canopy_features.notifications.dismissal_store",
                      "every remembered dismissal must be claimed by a live row"))

        reopened = dismissal_store.DismissalStore(store_path)
        self.assertEqual(
            reopened.is_dismissed(dismissed_identity), True,
            self._msg("canopy_features.notifications.dismissal_store",
                      "a reopened store must remember the dismissal from disk"))
        reopened_view = panel_model.NotificationPanelModel(reopened).render(
            snapshot)
        self.assertEqual(
            tuple(row.identity for row in reopened_view.rows),
            (view.rows[1].identity,),
            self._msg("canopy_features.notifications.panel_model",
                      "a panel reopened from disk must keep the row dismissed"))
        self._done(SEAM_NOTIFICATION_PANEL)

    # -- seam 4 ---------------------------------------------------------
    def test_04_dock_pin_order_to_presentation(self):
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
                      "the persistence layer must return the pin order it accepted"))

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
                      "the presentation must approve a pinned, running, focused tile"))
        self.assertEqual(
            preview.pinned_index, 2,
            self._msg("canopy_features.dock.dock_action_preview",
                      "the presentation index must equal the persisted pin index"))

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
        self.assertEqual(
            store.snapshot(), ("Files", "Browser"),
            self._msg("canopy_features.dock.dock_pin_persistence",
                      "the store must return the order after the unpin"))

        missing_pins = dock_pinned_items.PinnedItems(items=store.snapshot())
        missing_focus = keyboard_navigation.DockFocusOrder(list(store.snapshot()))
        missing = dock_action_preview.compose_dock_action_preview(
            click_intents.ClickIntent(
                click_intents.IntentKind.LAUNCH, "Calendar", "installed"),
            missing_pins, indicators, missing_focus, "Calendar")
        self.assertEqual(
            missing.status, dock_action_preview.DENIED,
            self._msg("canopy_features.dock.dock_action_preview",
                      "an unpinned tile must be denied, not given an index"))
        self.assertEqual(
            missing.reason, dock_action_preview.REASON_NOT_PINNED,
            self._msg("canopy_features.dock.dock_action_preview",
                      "the denial reason must name the unpinned property"))

        badges = notification_badges.NotificationBadges(["Files", "Mail"])
        badges.set("Files", 2)
        presentation = dock_presentation_intent.compose_dock_presentation_intent(
            intent, indicators, badges)
        self.assertEqual(
            presentation.status, dock_presentation_intent.STATUS_READY,
            self._msg("canopy_features.dock.dock_presentation_intent",
                      "trusted running and badged tiles must produce a ready view"))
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
        self.skipTest(
            "window-management to dock active-window bridge was expected to run")
        self._done(SEAM_WINDOW_BRIDGE)

    # -- seam 6 ---------------------------------------------------------
    def test_06_window_contract_ewmh_allowlist(self):
        self._require(SEAM_WINDOW_EWMH)
        snapshot = native_window_management.parse_snapshot({
            "source": "test-host",
            "workspaces": [
                {"identifier": "main", "ordinal": 1, "name": "Main"},
            ],
            "windows": [
                {"window_id": "0x1a2b", "workspace": "main",
                 "title": "Browser"},
            ],
            "current_workspace": "main",
            "active_window": "0x1a2b",
        })
        manager = native_window_management.NativeWindowManager(snapshot)
        plan = manager.plan_activation("0x1a2b")
        self.assertEqual(
            plan.outcome, "planned",
            self._msg("canopy_features.windows.native_window_management",
                      "activating a visible snapshot window must produce a plan"))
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
                    "an unknown EWMH property must be refused, not defaulted")):
            native_window_management.NativeCommand(
                intent="activate",
                facility=native_window_management.FACILITY_EWMH,
                operation="_NET_UNKNOWN_PROPERTY",
                arguments=("0x1a2b",),
                verify_property=native_window_management.EWMH_ACTIVE_WINDOW,
            )
        with self.assertRaises(
                native_window_management.SnapshotError,
                msg=self._msg(
                    "canopy_features.windows.native_window_management",
                    "an EWMH command must not verify through a KWin property")):
            native_window_management.NativeCommand(
                intent="activate",
                facility=native_window_management.FACILITY_EWMH,
                operation=native_window_management.EWMH_ACTIVE_WINDOW,
                arguments=("0x1a2b",),
                verify_property="currentDesktop",
            )
        missing = manager.plan_activation("0xdead")
        self.assertEqual(
            missing.outcome, native_window_management.NO_COMMAND,
            self._msg("canopy_features.windows.native_window_management",
                      "an unknown window must yield no command, not a default"))
        self.assertEqual(
            missing.reason, "unknown_window",
            self._msg("canopy_features.windows.native_window_management",
                      "the refusal reason must name the unknown window"))
        self._done(SEAM_WINDOW_EWMH)

    # -- seam 7 ---------------------------------------------------------
    def test_07_shell_pack_inventory_to_host_status(self):
        self._require(SEAM_PACK_STATUS)
        inventory = shell_pack_selection.inventory_snapshot()
        self.assertEqual(
            len(inventory), 8,
            self._msg("canopy_features.settings.shell_pack_selection",
                      "the built-in inventory must contain the eight packs"))
        self.assertEqual(
            tuple(entry["pack_id"] for entry in inventory),
            shell_pack_selection.BUILTIN_IDS,
            self._msg("canopy_features.settings.shell_pack_selection",
                      "the inventory order must match the declared built-in order"))
        self.assertEqual(
            all(shell_pack_selection.is_builtin(entry["pack_id"])
                for entry in inventory), True,
            self._msg("canopy_features.settings.shell_pack_selection",
                      "every inventory entry must be a built-in identity"))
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
            committed.committed_id, "org.canopy.modern",
            self._msg("canopy_features.settings.shell_pack_selection",
                      "the selection status must name the committed pack"))
        self.assertEqual(
            committed.pending_id, None,
            self._msg("canopy_features.settings.shell_pack_selection",
                      "a committed switch must leave no pending target"))
        self.assertEqual(
            committed.history,
            ("org.canopy.classic->org.canopy.modern",),
            self._msg("canopy_features.settings.shell_pack_selection",
                      "the selection history must record the actual transition"))

        _root, catalog = self._catalog()
        host = ShellHost(
            catalog,
            {ALPHA: _DummyPresentation, BETA: _DummyPresentation},
            frozenset({"dock", "top-bar"}),
        )
        self.assertEqual(
            host.audit_snapshot().active_pack_id, None,
            self._msg("canopy_core.shell_host",
                      "the host status line must start with no active pack"))
        switched = host.switch(ALPHA)
        self.assertEqual(
            switched.status, "SWITCHED",
            self._msg("canopy_core.shell_host",
                      "a pack present in the validated inventory must switch"))
        self.assertEqual(
            host.audit_snapshot().active_pack_id, ALPHA,
            self._msg("canopy_core.shell_host",
                      "the host status line must name the pack just activated"))
        self.assertEqual(
            host.audit_snapshot().needs_recovery, False,
            self._msg("canopy_core.shell_host",
                      "a clean switch must not set the recovery flag"))
        duplicate_switch = host.switch(DUPLICATE)
        self.assertEqual(
            duplicate_switch.status, "REJECTED",
            self._msg("canopy_core.shell_host",
                      "a duplicated pack id must never be switched to"))
        self.assertEqual(
            host.audit_snapshot().active_pack_id, ALPHA,
            self._msg("canopy_core.shell_host",
                      "a refused switch must leave the status line unchanged"))
        self._done(SEAM_PACK_STATUS)

    # -- supplementary seam ---------------------------------------------
    def test_08_notification_rows_to_centre_badge(self):
        self._require(SEAM_NOTIFICATION_BADGE)
        producer = host_snapshot_producer.HostSnapshotProducer()
        self.addCleanup(producer.close)
        producer.publish("app.catalog.changed", {"item_count": 3})
        producer.publish("session.state.changed", {"state": "active"})
        rows = producer.snapshot().records
        self.assertEqual(
            len(rows), 2,
            self._msg("canopy_features.notifications.host_snapshot_producer",
                      "each delivered host event must become exactly one row"))
        badge = center_badge.NotificationCenterBadge(producer=producer)
        state = badge.state()
        self.assertEqual(
            state.status, center_badge.AVAILABLE,
            self._msg("canopy_features.notifications.center_badge",
                      "a connected trusted producer must yield an available badge"))
        self.assertEqual(
            state.count, len(rows),
            self._msg("canopy_features.notifications.center_badge",
                      "the badge count must equal the rendered row count"))
        self.assertEqual(
            state.label, "2",
            self._msg("canopy_features.notifications.center_badge",
                      "the badge label must render the row count"))
        producer.close()
        lost = badge.state()
        self.assertEqual(
            (lost.status, lost.count),
            (center_badge.UNAVAILABLE, 0),
            self._msg("canopy_features.notifications.center_badge",
                      "a lost source must show no positive badge"))
        self._done(SEAM_NOTIFICATION_BADGE)

    # -- supplementary seam ---------------------------------------------
    def test_09_desktop_entry_to_launcher_catalogue_and_search(self):
        self._require(SEAM_LAUNCHER_CHAIN)
        app_id = "org.example.editor.desktop"
        data = (b"[Desktop Entry]\nType=Application\nName=Text Editor\n"
                b"Exec=editor\nIcon=editor\nCategories=Utility;TextEditor;\n")
        record = desktop_entry_parser.parse(data)
        self.assertEqual(
            record.name, "Text Editor",
            self._msg("canopy_features.launcher.desktop_entry_parser",
                      "a parsed desktop entry must carry its display name"))

        snapshot = launcher_catalog_ingest.compose_launcher_catalog(
            ((app_id, record),))
        self.assertEqual(
            len(snapshot.rows), 1,
            self._msg("canopy_features.launcher.launcher_catalog_ingest",
                      "one parsed application must become one catalogue row"))
        self.assertEqual(
            (snapshot.rows[0].app_id, snapshot.rows[0].title),
            (app_id, "Text Editor"),
            self._msg("canopy_features.launcher.launcher_catalog_ingest",
                      "the catalogue row must preserve the parsed identity"))
        self.assertEqual(
            snapshot.to_pairs(), ((app_id, "Text Editor"),),
            self._msg("canopy_features.launcher.launcher_catalog_ingest",
                      "the host bridge pairs must match the catalogue rows"))

        results = catalog_search.search_catalog("editor", snapshot)
        self.assertEqual(
            len(results), 1,
            self._msg("canopy_features.launcher.catalog_search",
                      "a catalogued application must be findable by title"))
        self.assertEqual(
            (results[0].app_id, results[0].tier),
            (app_id, "substring"),
            self._msg("canopy_features.launcher.catalog_search",
                      "search must return the catalogued id and ranking tier"))

        hidden_data = (b"[Desktop Entry]\nType=Application\nName=Hidden Tool\n"
                       b"Exec=hidden\nIcon=hidden\nCategories=Utility;\n"
                       b"Hidden=true\n")
        hidden = desktop_entry_parser.parse(hidden_data)
        with_hidden = launcher_catalog_ingest.compose_launcher_catalog((
            (app_id, record), ("org.example.hidden.desktop", hidden)))
        self.assertEqual(
            tuple(row.app_id for row in with_hidden.rows), (app_id,),
            self._msg("canopy_features.launcher.launcher_catalog_ingest",
                      "a hidden entry must not be listable by the catalogue"))
        self.assertEqual(
            with_hidden.hidden_count, 1,
            self._msg("canopy_features.launcher.launcher_catalog_ingest",
                      "the hidden entry must be counted, not silently dropped"))

        duplicated = launcher_catalog_ingest.compose_launcher_catalog(
            ((app_id, record), (app_id, record)))
        self.assertEqual(
            len(duplicated.rows), 1,
            self._msg("canopy_features.launcher.launcher_catalog_ingest",
                      "a repeated catalog id must collapse to one row"))
        self.assertEqual(
            duplicated.duplicate_id_count, 1,
            self._msg("canopy_features.launcher.launcher_catalog_ingest",
                      "the duplicate must be reported in the diagnostics"))
        self._done(SEAM_LAUNCHER_CHAIN)

    # -- self-check -----------------------------------------------------
    def test_99_every_seam_ran_or_is_recorded_skipped(self):
        cls = type(self)
        self.assertEqual(
            set(SEAM_MODULES), set(cls.seam_state),
            self._msg("tests.test_c100_shell_composition",
                      "the seam ledger must cover every declared seam"))
        for seam in sorted(SEAM_MODULES):
            if seam in cls.skipped:
                reason = cls.skipped[seam]
                self.assertEqual(
                    bool(reason.strip()), True,
                    self._msg("tests.test_c100_shell_composition",
                              "a skipped seam must record a non-empty reason: "
                              + seam))
            else:
                self.assertEqual(
                    seam in cls.ran, True,
                    self._msg("tests.test_c100_shell_composition",
                              "a seam neither ran nor was recorded as skipped: "
                              + seam))
        self.assertGreaterEqual(
            len(cls.ran), 4,
            self._msg("tests.test_c100_shell_composition",
                      "at least four seams must exercise real modules"))


if __name__ == "__main__":
    unittest.main()
