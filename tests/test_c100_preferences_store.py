"""C-100: durable, atomic Classic preferences plus the panel wiring that uses it.

Store tests exercise the pure decisions (decode/encode/apply/path resolution)
and the thin I/O layer against real temporary directories, including corrupt
JSON, a foreign schema version, unknown keys, wrong-typed values, a read-only
directory (injected and, on POSIX, real), a leftover temp file from an
interrupted replace, bounded quarantine and non-ASCII text.

QML tests parse ``prototype/classic/SettingsPanel.qml`` and require every
persisted control to read through the store adapter, save immediately, revert
when the adapter refuses, and never fail silently.

SYNTHETIC / NOT_RUN: no Qt session, desktop interaction or Mint acceptance is
claimed here. The compiled build and qmllint are reported separately.
"""
from __future__ import annotations

import errno
import json
import os
import re
import unittest
from pathlib import Path

from canopy_features.settings import preferences_store as store_module
from canopy_features.settings.preferences_store import (
    MAX_DOCUMENT_BYTES,
    MAX_QUARANTINE_COPIES,
    QUARANTINE_SUFFIX,
    SCHEMA,
    SCHEMA_VERSION,
    STATUS_CORRUPT,
    STATUS_MISSING,
    STATUS_OK,
    STATUS_OVERSIZED,
    STATUS_UNSUPPORTED_VERSION,
    TEMP_PREFIX,
    TEMP_SUFFIX,
    PreferenceError,
    PreferencesStore,
    apply_change,
    decode_document,
    default_store_path,
    encode_document,
    resolve_config_home,
)

ROOT = Path(__file__).resolve().parents[1]
SETTINGS_QML = ROOT / "prototype" / "classic" / "SettingsPanel.qml"

# A real, unprivileged POSIX directory mode denies writes; Windows mode bits do
# not, so that one case is scoped to hosts where the precondition exists.
POSIX_DIRECTORY_MODES = (
    os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() != 0)


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.path = self.root / "xdg" / "canopy" / "preferences.json"

    def write_raw(self, payload):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        self.path.write_bytes(payload)

    def read_document(self):
        return json.loads(self.path.read_text(encoding="utf-8"))


class SchemaAndPathTests(StoreTestCase):
    def test_schema_declares_the_panel_controls_with_string_defaults(self):
        self.assertEqual(set(SCHEMA), {"reduced_motion", "theme"})
        for key, field in SCHEMA.items():
            with self.subTest(key=key):
                self.assertIs(field.kind, str)
                self.assertIn(field.default, field.choices)
                self.assertLessEqual(len(field.default), 16)

    def test_default_store_path_uses_xdg_config_home(self):
        env = {"XDG_CONFIG_HOME": str(self.root / "xdg")}
        self.assertEqual(default_store_path(env=env, home=self.root),
                         self.root / "xdg" / "canopy" / "preferences.json")
        self.assertEqual(resolve_config_home(env=env, home=self.root),
                         self.root / "xdg")

    def test_default_store_path_falls_back_when_xdg_is_relative_or_empty(self):
        for env in ({"XDG_CONFIG_HOME": "relative/config"},
                    {"XDG_CONFIG_HOME": ""},
                    {"XDG_CONFIG_HOME": None}):
            with self.subTest(env=env):
                self.assertEqual(
                    default_store_path(env=env, home=self.root),
                    self.root / ".config" / "canopy" / "preferences.json")

    def test_apply_change_is_pure_and_validated(self):
        original = {key: field.default for key, field in SCHEMA.items()}
        changed = apply_change(original, "theme", "dark")
        self.assertEqual(changed["theme"], "dark")
        self.assertEqual(original["theme"], "system")
        with self.assertRaises(PreferenceError):
            apply_change(original, "theme", "neon")
        with self.assertRaises(PreferenceError):
            apply_change(original, "theme", 7)
        with self.assertRaises(PreferenceError):
            apply_change(original, "unknown_key", "x")


class ReadAndDecodeTests(StoreTestCase):
    def test_missing_file_yields_defaults_and_first_save_creates_directories(self):
        store = PreferencesStore(self.path)
        self.assertEqual(store.status, STATUS_MISSING)
        self.assertEqual(store.get("reduced_motion"), "unset")
        self.assertEqual(store.get("theme"), "system")
        self.assertTrue(store.set("theme", "dark"))
        self.assertTrue(self.path.exists())
        self.assertEqual(store.status, STATUS_OK)

    def test_round_trip_survives_a_new_instance(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("reduced_motion", "reduce"))
        self.assertTrue(store.set("theme", "light"))
        reloaded = PreferencesStore(self.path)
        self.assertEqual(reloaded.get("reduced_motion"), "reduce")
        self.assertEqual(reloaded.get("theme"), "light")
        document = self.read_document()
        self.assertEqual(document["version"], SCHEMA_VERSION)

    def test_unknown_keys_are_preserved_across_a_write(self):
        self.write_raw(json.dumps({
            "version": 1,
            "values": {
                "reduced_motion": "full",
                "future_accent": "amber",
                "future_nested": {"rows": 3, "labels": ["a", "b"]},
            },
        }))
        store = PreferencesStore(self.path)
        self.assertEqual(store.extras()["future_accent"], "amber")
        self.assertTrue(store.set("theme", "dark"))
        document = self.read_document()
        self.assertEqual(document["values"]["future_accent"], "amber")
        self.assertEqual(document["values"]["future_nested"],
                         {"rows": 3, "labels": ["a", "b"]})
        self.assertEqual(document["values"]["reduced_motion"], "full")
        self.assertEqual(document["values"]["theme"], "dark")

    def test_fresh_save_never_invents_a_key(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        document = self.read_document()
        self.assertEqual(set(document), {"version", "values"})
        self.assertEqual(set(document["values"]), {"theme"})
        self.assertNotIn("reduced_motion", document["values"])

    def test_wrong_typed_value_falls_back_to_its_default_and_keeps_siblings(self):
        self.write_raw(json.dumps({
            "version": 1,
            "values": {"reduced_motion": 7, "theme": "dark"},
        }))
        store = PreferencesStore(self.path)
        self.assertEqual(store.get("reduced_motion"), "unset")
        self.assertEqual(store.get("theme"), "dark")
        self.assertEqual(store.status, STATUS_OK)
        self.assertFalse(self.path.with_name(
            self.path.name + QUARANTINE_SUFFIX).exists())

    def test_bool_is_not_accepted_for_a_string_field(self):
        self.write_raw(json.dumps({
            "version": 1, "values": {"reduced_motion": True},
        }))
        store = PreferencesStore(self.path)
        self.assertEqual(store.get("reduced_motion"), "unset")
        with self.assertRaises(PreferenceError):
            store.set("reduced_motion", True)

    def test_reload_picks_up_an_external_change(self):
        store = PreferencesStore(self.path)
        self.write_raw(json.dumps({
            "version": 1, "values": {"theme": "light"},
        }))
        self.assertEqual(store.get("theme"), "system")
        store.reload()
        self.assertEqual(store.get("theme"), "light")

    def test_saved_document_is_versioned_and_sorted(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        self.assertTrue(store.set("reduced_motion", "full"))
        document = self.read_document()
        self.assertEqual(document["version"], SCHEMA_VERSION)
        self.assertEqual(list(document["values"]),
                         ["reduced_motion", "theme"])


class RecoveryTests(StoreTestCase):
    def test_corrupt_json_is_quarantined_not_raised(self):
        self.write_raw("{not json")
        store = PreferencesStore(self.path)
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.get("theme"), "system")
        quarantined = self.path.with_name(
            self.path.name + QUARANTINE_SUFFIX)
        self.assertEqual(quarantined.read_bytes(), b"{not json")
        self.assertFalse(self.path.exists())
        self.assertTrue(store.set("theme", "dark"))
        self.assertEqual(self.read_document()["values"]["theme"], "dark")

    def test_duplicate_json_keys_are_treated_as_corrupt(self):
        self.write_raw(
            '{"version":1,"values":{"theme":"dark","theme":"light"}}')
        store = PreferencesStore(self.path)
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.get("theme"), "system")
        self.assertTrue(self.path.with_name(
            self.path.name + QUARANTINE_SUFFIX).exists())

    def test_future_schema_version_is_read_only_and_untouched(self):
        payload = {"version": 99, "values": {"theme": "dark"}}
        self.write_raw(json.dumps(payload))
        before = self.path.read_bytes()
        store = PreferencesStore(self.path)
        self.assertEqual(store.status, STATUS_UNSUPPORTED_VERSION)
        self.assertEqual(store.get("theme"), "system")
        self.assertFalse(store.set("theme", "light"))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.path.with_name(
            self.path.name + QUARANTINE_SUFFIX).exists())
        row = store.view("theme")
        self.assertFalse(row["available"])
        self.assertIn("unsupported schema version", row["disclosure"])

    def test_non_integer_version_is_corrupt(self):
        self.write_raw('{"version":"1","values":{"theme":"dark"}}')
        store = PreferencesStore(self.path)
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.get("theme"), "system")

    def test_oversized_file_is_quarantined(self):
        self.write_raw('{"version":1,"values":{"theme":"dark"}}'
                       + " " * (MAX_DOCUMENT_BYTES + 16))
        store = PreferencesStore(self.path)
        self.assertEqual(store.status, STATUS_OVERSIZED)
        self.assertEqual(store.get("theme"), "system")
        self.assertTrue(self.path.with_name(
            self.path.name + QUARANTINE_SUFFIX).exists())

    def test_quarantine_is_bounded_to_three_copies(self):
        self.write_raw("{bad")
        self.path.with_name(
            self.path.name + QUARANTINE_SUFFIX).write_bytes(b"newest-old")
        for index, payload in ((1, b"older"), (2, b"oldest")):
            self.path.with_name(
                "%s%s.%d" % (self.path.name, QUARANTINE_SUFFIX, index)
            ).write_bytes(payload)
        PreferencesStore(self.path)
        names = sorted(p.name for p in self.path.parent.iterdir())
        quarantines = [name for name in names if QUARANTINE_SUFFIX in name]
        self.assertEqual(len(quarantines), MAX_QUARANTINE_COPIES)
        self.assertNotIn(
            self.path.name + QUARANTINE_SUFFIX + ".3", names)
        self.assertEqual(
            self.path.with_name(
                "%s%s.1" % (self.path.name, QUARANTINE_SUFFIX)).read_bytes(),
            b"newest-old")
        self.assertEqual(
            self.path.with_name(
                "%s%s.2" % (self.path.name, QUARANTINE_SUFFIX)).read_bytes(),
            b"older")

    def test_quarantine_failure_blocks_overwrite(self):
        marker = self.path.with_name(
            "%s%s.%d" % (self.path.name, QUARANTINE_SUFFIX,
                         MAX_QUARANTINE_COPIES - 1))
        marker.mkdir(parents=True)
        self.write_raw("{bad")
        store = PreferencesStore(self.path)
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertFalse(store.set("theme", "dark"))
        self.assertEqual(self.path.read_bytes(), b"{bad")
        self.assertFalse(store.view("theme")["available"])


class AtomicWriteTests(StoreTestCase):
    def test_read_only_directory_refuses_write_and_reverts(self):
        def denied(payload, target):
            raise PermissionError(errno.EACCES, "read-only directory")

        store = PreferencesStore(self.path, writer=denied)
        self.assertEqual(store.get("reduced_motion"), "unset")
        self.assertFalse(store.set("reduced_motion", "reduce"))
        self.assertEqual(store.get("reduced_motion"), "unset")
        self.assertEqual(store.last_error,
                         "Unavailable — could not save preference")
        self.assertTrue(store.lastError().isascii())
        self.assertLessEqual(len(store.lastError()), 96)
        self.assertFalse(self.path.exists())

    @unittest.skipUnless(
        POSIX_DIRECTORY_MODES,
        "directory mode bits deny writes only on unprivileged POSIX hosts")
    def test_real_read_only_directory_refuses_write(self):
        self.path.parent.mkdir(parents=True)
        os.chmod(self.path.parent, 0o500)
        self.addCleanup(os.chmod, self.path.parent, 0o700)
        store = PreferencesStore(self.path)
        self.assertFalse(store.set("theme", "dark"))
        self.assertEqual(store.get("theme"), "system")
        self.assertFalse(self.path.exists())

    def test_leftover_temp_file_does_not_affect_read_or_save(self):
        self.write_raw(json.dumps({
            "version": 1, "values": {"reduced_motion": "full"},
        }))
        leftover = self.path.parent / (TEMP_PREFIX + "interrupted" + TEMP_SUFFIX)
        leftover.write_bytes(b'{"version":1,"values":{"reduced_motion":"reduce"}}')
        store = PreferencesStore(self.path)
        self.assertEqual(store.get("reduced_motion"), "full")
        self.assertTrue(store.set("theme", "dark"))
        self.assertEqual(self.read_document()["values"]["reduced_motion"], "full")
        self.assertTrue(leftover.exists())
        leftovers = [p for p in self.path.parent.iterdir()
                     if p.name.startswith(TEMP_PREFIX)
                     and p.name.endswith(TEMP_SUFFIX)
                     and p.name != leftover.name]
        self.assertEqual(leftovers, [])

    def test_atomic_write_leaves_no_temporary_file(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        leftovers = [p.name for p in self.path.parent.iterdir()
                     if p.name.startswith(TEMP_PREFIX)]
        self.assertEqual(leftovers, [])
        mode = self.path.stat().st_mode & 0o777
        if os.name != "nt":
            self.assertEqual(mode, 0o600)

    def test_writer_receives_encoded_bytes_for_the_target_path(self):
        seen = []

        def capture(payload, target):
            seen.append((payload, target))
            store_module._write_and_replace(payload, target)

        store = PreferencesStore(self.path, writer=capture)
        self.assertTrue(store.set("theme", "dark"))
        self.assertEqual(len(seen), 1)
        payload, target = seen[0]
        self.assertEqual(target, self.path)
        document = json.loads(payload.decode("utf-8"))
        self.assertEqual(document["values"]["theme"], "dark")


class EncodingTests(StoreTestCase):
    def test_non_ascii_unknown_keys_and_values_round_trip(self):
        self.write_raw(json.dumps({
            "version": 1,
            "values": {
                "theme": "dark",
                "naïve_ключ": {"label": "café ☕", "tags": ["日本語"]},
            },
        }, ensure_ascii=False))
        store = PreferencesStore(self.path)
        self.assertEqual(store.extras()["naïve_ключ"]["label"], "café ☕")
        self.assertTrue(store.set("reduced_motion", "reduce"))
        raw = self.path.read_bytes()
        self.assertIn("café ☕".encode("utf-8"), raw)
        self.assertIn("naïve_ключ".encode("utf-8"), raw)
        document = json.loads(raw.decode("utf-8"))
        self.assertEqual(document["values"]["naïve_ключ"]["tags"], ["日本語"])

    def test_encode_document_rejects_undeclared_schema_keys(self):
        values = {key: field.default for key, field in SCHEMA.items()}
        with self.assertRaises(PreferenceError):
            encode_document(dict(values, invented="x"))
        with self.assertRaises(PreferenceError):
            encode_document({"theme": "dark"})

    def test_decode_document_is_pure_and_never_raises_on_content(self):
        for raw in (b"", b"null", b"[]", b"{", b'{"version":1,"other":1}',
                    b'{"version":1,"values":[]}', b'{"version":1,"values":'
                    b'{"theme":"dark"},"extra":1}'):
            with self.subTest(raw=raw):
                result = decode_document(raw)
                self.assertEqual(set(result.values), set(SCHEMA))
                self.assertEqual(result.status, STATUS_CORRUPT)
                self.assertEqual(result.values["theme"], "system")


class AdapterTests(StoreTestCase):
    def test_view_contract_is_bounded_and_printable(self):
        store = PreferencesStore(self.path)
        for key in SCHEMA:
            with self.subTest(key=key):
                row = store.view(key)
                self.assertEqual(row["key"], key)
                self.assertLessEqual(len(row["title"]), 64)
                self.assertLessEqual(len(row["value"]), 16)
                self.assertTrue(row["available"])
                self.assertLessEqual(len(row["disclosure"]), 128)
                self.assertRegex(row["source"], r"^[\x20-\x7e]{1,64}$")

    def test_undeclared_panel_key_is_unavailable(self):
        store = PreferencesStore(self.path)
        row = store.view("network")
        self.assertFalse(row["available"])
        self.assertEqual(row["value"], "")
        self.assertIn("no persisted preference contract", row["disclosure"])

    def test_setPreference_returns_false_with_a_bounded_reason(self):
        store = PreferencesStore(self.path)
        self.assertFalse(store.setPreference("theme", "neon"))
        self.assertIn("unsupported preference value", store.last_error)
        self.assertFalse(store.setPreference("not_a_key", "x"))
        self.assertIn("unknown preference key", store.last_error)
        self.assertFalse(store.setPreference("theme", 7))
        self.assertTrue(store.lastError().startswith("Unavailable - "))
        self.assertTrue(store.lastError().isascii())
        self.assertLessEqual(len(store.lastError()), 96)

    def test_snapshot_is_immutable_and_complete(self):
        store = PreferencesStore(self.path)
        snapshot = store.snapshot()
        self.assertEqual(set(snapshot), set(SCHEMA))
        with self.assertRaises(TypeError):
            snapshot["theme"] = "dark"
        values = store.values()
        with self.assertRaises(TypeError):
            values["theme"] = "dark"

    def test_invalid_write_input_raises_without_touching_disk(self):
        store = PreferencesStore(self.path)
        with self.assertRaises(PreferenceError):
            store.set("unknown_key", "x")
        with self.assertRaises(PreferenceError):
            store.set("theme", None)
        with self.assertRaises(PreferenceError):
            store.set("theme", "neon")
        self.assertFalse(self.path.exists())


class PanelWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SETTINGS_QML.read_text(encoding="utf-8").replace(
            "\r\n", "\n")

    def function(self, name):
        lines = self.source.split("\n")
        starts = [index for index, line in enumerate(lines)
                  if line.strip().startswith("function " + name + "(")]
        self.assertEqual(len(starts), 1, "%s must be defined once" % name)
        depth = 0
        for index in range(starts[0], len(lines)):
            depth += lines[index].count("{") - lines[index].count("}")
            if depth == 0 and index > starts[0]:
                return "\n".join(lines[starts[0]:index + 1])
        raise AssertionError("unbalanced function " + name)

    def allowed_values(self):
        block = self.function("allowedValues")
        pairs = re.findall(
            r'if \(key === "([a-z_]+)"\)\s*\n\s*return \[([^\]]*)\]', block)
        return {key: re.findall(r'"([^"]*)"', values) for key, values in pairs}

    def test_every_persisted_control_reads_and_saves_through_the_store(self):
        allowed = self.allowed_values()
        self.assertEqual(set(allowed), set(SCHEMA))
        for key, values in allowed.items():
            with self.subTest(key=key):
                self.assertEqual(values, list(SCHEMA[key].choices))
        # The shared delegate binds the check mark to the stored value and
        # saves on click, so every persisted row uses the same path.
        self.assertIn("checked: enabled && settingsPanel.viewFor(",
                      self.source)
        self.assertIn("onClicked: settingsPanel.setValue(", self.source)
        self.assertIn("enabled: settingsPanel.canSet(settingRow.modelData,",
                      self.source)

    def test_set_value_reverts_and_reports_on_a_refused_save(self):
        block = self.function("setValue")
        for required in (
            "preferencesController().setPreference(key, value) === true",
            "storeRevision = storeRevision + 1",
            "accepted && viewFor(key).value === value",
            "failureReason(preferencesController())",
            "preferenceSaveFailed(key, value)",
            "return false",
        ):
            with self.subTest(required=required):
                self.assertIn(required, block)
        # No optimistic assignment: the revision bump re-reads the adapter and
        # the failed branch only reports. Every exit path sets a message.
        self.assertNotIn("checked =", block)
        self.assertGreaterEqual(block.count("selectionMessage ="), 2)
        # The failure branch sits after the unconditional revision bump.
        self.assertLess(block.index("storeRevision = storeRevision + 1"),
                        block.index("failureReason(preferencesController())"))

    def test_panel_reloads_the_store_when_it_opens(self):
        self.assertIn("refreshStore()", self.function("openPanel"))
        refresh = self.function("refreshStore")
        self.assertIn("adapter.reload()", refresh)
        self.assertIn("storeRevision = storeRevision + 1", refresh)
        self.assertIn("storeRevision", self.function("viewFor"))

    def test_failure_reason_is_bounded_and_adapter_text_is_not_trusted(self):
        block = self.function("failureReason")
        for required in (
            'var fallback = "Unavailable — could not save preference"',
            'typeof adapter.lastError !== "function"',
            "reason.length > 96",
            r"/^[\x20-\x7e]+$/.test(reason)",
            "return fallback",
        ):
            with self.subTest(required=required):
                self.assertIn(required, block)

    def test_no_silent_optimistic_state_or_forbidden_io(self):
        for forbidden in ("LocalStorage", "XMLHttpRequest", "Timer {",
                          "Qt.createQmlObject", "FileIO", "QProcess"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.source)
        self.assertNotIn("checked =", self.source)

    def test_store_adapter_precedes_the_legacy_host_bridge(self):
        injected = self.source.index("var injected = trustedController(controller)")
        store = self.source.index('typeof canopyPreferencesStore !== "undefined"')
        bridge = self.source.index('typeof canopySettingsPreferences')
        self.assertLess(injected, store)
        self.assertLess(store, bridge)

    def test_behavioural_wiring_stays_above_the_visual_boundary(self):
        boundary = self.source.index("visible: opened")
        for marker in ("property int storeRevision",
                       "function refreshStore",
                       "function failureReason",
                       "function setValue",
                       "signal preferenceSaveFailed"):
            with self.subTest(marker=marker):
                self.assertLess(self.source.index(marker), boundary)


if __name__ == "__main__":
    unittest.main()
