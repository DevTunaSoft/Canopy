"""CDX-IMPL-RED02: Modern ("Redmond") taskbar wiring at model/contract level.

The source contract lives in tools/shell_packs/modern/ui/Main.qml: pin, unpin,
reorder, app grouping, a capacity bound and a disclosed overflow, all fed by
the single host's shared window model rather than a second compositor, task
service or durable pin store.

This module reads that QML as text and exercises a Python oracle that mirrors
its documented model at 0/4/8/12/16/24/32/64 pins. No Qt instance, display,
native build or VM is involved. These are synthetic contract checks, not a
runtime or final-visual acceptance claim; final visual acceptance is
owner-only (#1380, AGENTS.md).
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests.qml_source_support import code_only, function_body_named, mutate_once

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "tools" / "shell_packs" / "modern" / "ui" / "Main.qml"
PIN_COUNTS = (0, 4, 8, 12, 16, 24, 32, 64)

BANNED_RUNTIME_HOOKS = (
    "Timer", "NetworkRequest", "createQmlObject", "Process", "DBus",
    "Qt.createComponent", "WebSocket",
)
DURABLE_STORE_TOKENS = (
    "localStorage", "FileSystem", "JSON.parse", "JSON.stringify", "QSettings",
)

# Each required function and the exact expression its QML body must contain.
# The oracle below is meaningful only while these parity checks hold: they tie
# the Python model to the algorithm actually written in Main.qml.
CONTRACT_TOKENS = {
    "taskbarEntries": (
        "for (const win of hostWindows)",
        "pinnedApps.indexOf(appId) < 0",
    ),
    "pin": (
        "pinnedApps.indexOf(appId) >= 0",
        "pinnedApps.length >= maxPins",
        "next.push(appId)",
    ),
    "unpin": ("pinnedApps.indexOf(appId)", "next.splice(at, 1)"),
    "reorder": ("next.splice(from, 1)[0]", "next.splice(to, 0, moved)"),
    "visibleEntries": ("taskbarEntries().slice(0, visibleCapacity)",),
    "hiddenEntries": ("taskbarEntries().slice(visibleCapacity)",),
    "overflowNeeded": ("taskbarEntries().length > visibleCapacity",),
    "overflowCount": (
        "Math.max(0, taskbarEntries().length - visibleCapacity)",
    ),
    "overflowEntries": ("overflowOpen ? hiddenEntries() : []",),
}


def _int_constant(source: str, name: str) -> int:
    match = re.search(
        r"readonly property int %s:\s*(\d+)" % re.escape(name), source
    )
    if match is None:
        raise AssertionError("missing QML contract constant " + name)
    return int(match.group(1))


class SharedHostContractTests(unittest.TestCase):
    """Structural checks over the one owned QML file, no Qt loaded."""

    @classmethod
    def setUpClass(cls):
        cls.source = MAIN.read_text(encoding="utf-8")
        cls.code = code_only(cls.source)

    def test_no_parallel_runtime_hook_or_pack_owned_durable_store(self):
        for token in BANNED_RUNTIME_HOOKS + DURABLE_STORE_TOKENS:
            with self.subTest(token=token):
                self.assertNotIn(token, self.code)

    def test_host_window_facility_and_bounds_are_declared(self):
        for declaration in (
            "property var hostWindows: []",
            "property var pinnedApps: []",
            "property bool overflowOpen: false",
            "property string activationRequest: \"\"",
            "readonly property int maxPins: 64",
            "readonly property int visibleCapacity: 12",
            "readonly property int groupBadgeThreshold: 2",
        ):
            with self.subTest(declaration=declaration):
                self.assertIn(declaration, self.code)
        # The pack consumes the host's shared window model and the existing
        # host-side document; it does not invent either one.
        self.assertIn("TasksModel", self.source)
        self.assertIn("taskbar_customisation_persistence", self.source)

    def test_each_wiring_function_carries_its_contract_expression(self):
        for name, tokens in CONTRACT_TOKENS.items():
            body = function_body_named(self.source, name)
            for token in tokens:
                with self.subTest(function=name, token=token):
                    self.assertIn(token, body)

    def test_overflow_and_grouping_controls_are_actually_wired(self):
        for token in (
            "objectName: \"canopyModernTaskbarOverflow\"",
            "overflowOpen = !modernPresentationRoot.overflowOpen",
            "model: modernPresentationRoot.visibleEntries()",
            "model: modernPresentationRoot.overflowEntries()",
            "groupBadge(modelData.appId)",
            "objectName: \"canopyModernOverflowEntry_\"",
        ):
            with self.subTest(token=token):
                self.assertIn(token, self.code)

    def test_compiled_modern_target_membership(self):
        from tests.cmake_target_membership import (
            MODERN_DIR, MODERN_TARGET, MODERN_QML_TARGET,
            REQUIRED_MODERN_SOURCES, REQUIRED_MODERN_MODULE_SOURCES,
            REQUIRED_MODERN_QML_FILES, modern_target_membership,
            qml_module_group_files,
        )
        members, commands = modern_target_membership()
        self.assertIn("qt_add_executable", commands)
        self.assertEqual(sorted(set(REQUIRED_MODERN_SOURCES) - members), [])
        module_members, _ = modern_target_membership(MODERN_DIR, MODERN_QML_TARGET)
        self.assertIn("qt_add_qml_module",
                      modern_target_membership(MODERN_DIR, MODERN_QML_TARGET)[1])
        self.assertEqual(sorted(set(REQUIRED_MODERN_MODULE_SOURCES) - module_members), [])
        qml_files = qml_module_group_files()
        self.assertEqual(sorted(set(REQUIRED_MODERN_QML_FILES) - set(qml_files)), [])
        for name in REQUIRED_MODERN_QML_FILES:
            with self.subTest(qml=name):
                self.assertTrue((MODERN_DIR / name).is_file(), name)
        with self.assertRaises(ValueError):
            modern_target_membership(MODERN_DIR, "no-such-modern-target")

    def test_negative_control_detects_a_changed_overflow_guard(self):
        mutated = mutate_once(
            self.source,
            "taskbarEntries().length > visibleCapacity",
            "taskbarEntries().length > 0",
        )
        self.assertNotIn(
            "taskbarEntries().length > visibleCapacity",
            function_body_named(mutated, "overflowNeeded"),
        )


class _TaskbarModel:
    """Python mirror of the QML contract (synthetic; no Qt, host or GUI)."""

    def __init__(self, max_pins, capacity, badge_threshold, windows=None,
                 pinned=None):
        self.max_pins = max_pins
        self.capacity = capacity
        self.badge_threshold = badge_threshold
        self.host_windows = list(windows or [])
        self.pinned = list(pinned or [])
        self.overflow_open = False

    def entries(self):
        by_app = {}
        for window in self.host_windows:
            app_id = window["appId"]
            entry = by_app.setdefault(
                app_id,
                {"appId": app_id, "label": window.get("label", app_id),
                 "running": 0, "pinned": False},
            )
            entry["running"] += 1
        for app_id in self.pinned:
            entry = by_app.setdefault(
                app_id,
                {"appId": app_id, "label": app_id, "running": 0,
                 "pinned": False},
            )
            entry["pinned"] = True
        result = [by_app[app_id] for app_id in self.pinned]
        result.extend(entry for app_id, entry in by_app.items()
                      if app_id not in self.pinned)
        return result

    def pin(self, app_id):
        if not app_id or app_id in self.pinned:
            return False
        if len(self.pinned) >= self.max_pins:
            return False
        self.pinned.append(app_id)
        return True

    def unpin(self, app_id):
        if app_id not in self.pinned:
            return False
        self.pinned.remove(app_id)
        return True

    def reorder(self, source, target):
        if source < 0 or target < 0:
            return False
        if source >= len(self.pinned) or target >= len(self.pinned):
            return False
        moved = self.pinned.pop(source)
        self.pinned.insert(target, moved)
        return True

    def visible(self):
        return self.entries()[:self.capacity]

    def hidden(self):
        return self.entries()[self.capacity:]

    def overflow_needed(self):
        return len(self.entries()) > self.capacity

    def overflow_count(self):
        return max(0, len(self.entries()) - self.capacity)

    def overflow_entries(self):
        return self.hidden() if self.overflow_open else []

    def badge(self, app_id):
        for entry in self.entries():
            if entry["appId"] == app_id:
                return (entry["running"] if entry["running"] >= self.badge_threshold
                        else 0)
        return 0


class PinCountMatrixTests(unittest.TestCase):
    """Exercise the mirrored model at every required pin count."""

    @classmethod
    def setUpClass(cls):
        source = MAIN.read_text(encoding="utf-8")
        cls.max_pins = _int_constant(source, "maxPins")
        cls.capacity = _int_constant(source, "visibleCapacity")
        cls.threshold = _int_constant(source, "groupBadgeThreshold")

    def _model(self, count):
        ids = ["app-%03d" % index for index in range(count)]
        windows = [{"appId": app_id, "label": app_id} for app_id in ids]
        model = _TaskbarModel(
            self.max_pins, self.capacity, self.threshold, windows, ids
        )
        return model, ids

    def test_contract_bounds_are_the_expected_values(self):
        self.assertEqual((self.max_pins, self.capacity, self.threshold),
                         (64, 12, 2))

    def test_every_pin_count_is_bounded_and_partitions_cleanly(self):
        for count in PIN_COUNTS:
            with self.subTest(count=count):
                model, ids = self._model(count)
                expected = ids[:count]
                self.assertEqual(len(model.pinned), min(count, self.max_pins))
                self.assertEqual([e["appId"] for e in model.entries()], expected)
                self.assertLessEqual(len(model.visible()), self.capacity)
                self.assertEqual(model.overflow_needed(),
                                 count > self.capacity)
                self.assertEqual(model.overflow_count(),
                                 max(0, count - self.capacity))
                visible_ids = [e["appId"] for e in model.visible()]
                hidden_ids = [e["appId"] for e in model.hidden()]
                self.assertEqual(len(visible_ids), min(count, self.capacity))
                self.assertEqual(len(visible_ids) + len(hidden_ids), count)
                self.assertEqual(set(visible_ids) & set(hidden_ids), set())
                self.assertEqual(set(visible_ids) | set(hidden_ids),
                                 set(expected))
                self.assertEqual(len(hidden_ids), model.overflow_count())

    def test_overflow_disclosure_reveals_hidden_entries(self):
        for count in PIN_COUNTS:
            with self.subTest(count=count):
                model, ids = self._model(count)
                self.assertEqual(model.overflow_entries(), [])
                model.overflow_open = True
                disclosed = [e["appId"] for e in model.overflow_entries()]
                self.assertEqual(disclosed, ids[:count][self.capacity:])
                self.assertEqual(len(disclosed), model.overflow_count())

    def test_pin_unpin_and_reorder_preserve_the_id_multiset(self):
        for count in PIN_COUNTS:
            with self.subTest(count=count):
                model, ids = self._model(count)
                before = sorted(model.pinned)
                if count > 1:
                    self.assertTrue(model.reorder(0, count - 1))
                    self.assertNotEqual(model.pinned, ids[:count])
                self.assertEqual(sorted(model.pinned), before)
                self.assertFalse(model.reorder(-1, 0))
                self.assertFalse(model.reorder(count, 0))
                if count:
                    self.assertFalse(model.pin(ids[0]),
                                     "duplicate pin must be a no-op")
                if count < self.max_pins:
                    self.assertTrue(model.pin("extra"))
                    self.assertEqual(sorted(model.pinned),
                                     sorted(before + ["extra"]))
                    self.assertTrue(model.unpin("extra"))
                if count:
                    self.assertTrue(model.unpin(ids[0]))
                    self.assertEqual(len(model.pinned), count - 1)
                    self.assertIn(ids[0],
                                  [e["appId"] for e in model.entries()])

    def test_grouping_collapses_windows_and_badges_only_at_threshold(self):
        model = _TaskbarModel(
            self.max_pins, self.capacity, self.threshold,
            [{"appId": "alpha", "label": "Alpha"},
             {"appId": "alpha", "label": "Alpha"},
             {"appId": "beta", "label": "Beta"}],
            ["alpha"],
        )
        entries = model.entries()
        self.assertEqual([e["appId"] for e in entries], ["alpha", "beta"])
        self.assertEqual(entries[0]["running"], 2)
        self.assertTrue(entries[0]["pinned"])
        self.assertFalse(entries[1]["pinned"])
        self.assertEqual(model.badge("alpha"), 2)
        self.assertEqual(model.badge("beta"), 0)
        self.assertTrue(model.unpin("alpha"))
        self.assertEqual([e["appId"] for e in model.entries()],
                         ["alpha", "beta"])

    def test_pin_cap_refuses_beyond_max_with_full_overflow(self):
        model = _TaskbarModel(self.max_pins, self.capacity, self.threshold)
        for index in range(self.max_pins):
            self.assertTrue(model.pin("pin-%03d" % index))
        self.assertFalse(model.pin("one-too-many"))
        self.assertEqual(len(model.pinned), self.max_pins)
        self.assertEqual(model.overflow_count(), self.max_pins - self.capacity)
        self.assertEqual(len(model.hidden()), self.max_pins - self.capacity)


if __name__ == "__main__":
    unittest.main()
