"""C-100: durable, versioned, atomic Classic preferences and its panel wiring.

Store tests exercise the pure decisions (decode/encode/apply/path resolution)
and the thin I/O layer against real temporary directories: first run, round
trip, an unversioned file migrated in memory, a future version left untouched,
unknown keys preserved and reported, corrupt/truncated/unreadable files turned
into defaults plus one status record naming the path, the single last-good
backup, an interrupted replace that keeps the previous document, and every
bound (document bytes, key count, key bytes, value types).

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
    BACKUP_SUFFIX,
    MAX_DOCUMENT_BYTES,
    MAX_EXTRA_KEYS,
    MAX_KEY_BYTES,
    MAX_QUARANTINE_COPIES,
    QUARANTINE_SUFFIX,
    RECORD_BACKUP_FAILED,
    RECORD_UNKNOWN_KEYS,
    RECORD_WRITE_FAILED,
    SCHEMA,
    SCHEMA_VERSION,
    STATUS_CORRUPT,
    STATUS_MIGRATED,
    STATUS_MISSING,
    STATUS_OK,
    STATUS_OVERSIZED,
    STATUS_UNREADABLE,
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
from tests.subtest_tables_support import assert_rows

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

    def seeded(self, document):
        """Write ``document`` (a dict is encoded) and return the store reading it."""
        self.write_raw(json.dumps(document) if isinstance(document, dict) else document)
        return PreferencesStore(self.path)

    def backup_path(self):
        return self.path.with_name(self.path.name + BACKUP_SUFFIX)

    def temp_files(self):
        if not self.path.parent.exists():
            return []
        return [p.name for p in self.path.parent.iterdir()
                if p.name.startswith(TEMP_PREFIX)]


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


class FirstRunAndRoundTripTests(StoreTestCase):
    def test_first_run_is_defaults_and_writes_nothing(self):
        store = PreferencesStore(self.path)
        assert_rows(self, (
            ('store.status', self.assertEqual, lambda: store.status, lambda: STATUS_MISSING),
            ("store.get('reduced_motion')", self.assertEqual, lambda: store.get('reduced_motion'), lambda: 'unset'),
            ("store.get('theme')", self.assertEqual, lambda: store.get('theme'), lambda: 'system'),
            ('store.status_records()', self.assertEqual, lambda: store.status_records(), lambda: ()),
        ))
        self.assertFalse(self.path.exists())
        self.assertFalse(self.path.parent.exists())
        self.assertEqual(store.report()["preserved_keys"], ())

    def test_first_save_creates_directories_and_writes_the_version(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        self.assertTrue(self.path.exists())
        self.assertEqual(store.status, STATUS_OK)
        self.assertEqual(self.read_document()["version"], SCHEMA_VERSION)

    def test_round_trip_survives_a_new_instance(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("reduced_motion", "reduce"))
        self.assertTrue(store.set("theme", "light"))
        reloaded = PreferencesStore(self.path)
        assert_rows(self, (
            ("reloaded.get('reduced_motion')", self.assertEqual, lambda: reloaded.get('reduced_motion'), lambda: 'reduce'),
            ("reloaded.get('theme')", self.assertEqual, lambda: reloaded.get('theme'), lambda: 'light'),
            ('reloaded.status', self.assertEqual, lambda: reloaded.status, lambda: STATUS_OK),
            ("self.read_document()['version']", self.assertEqual, lambda: self.read_document()['version'], lambda: SCHEMA_VERSION),
        ))

    def test_every_save_keeps_the_version_after_a_migration(self):
        store = self.seeded({"theme": "dark"})
        for value in ("light", "system", "dark"):
            with self.subTest(value=value):
                self.assertTrue(store.set("theme", value))
                self.assertEqual(self.read_document()["version"],
                                 SCHEMA_VERSION)

    def test_fresh_save_never_invents_a_key(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        document = self.read_document()
        self.assertEqual(set(document), {"version", "values"})
        self.assertEqual(set(document["values"]), {"theme"})
        self.assertNotIn("reduced_motion", document["values"])
        # The absent key still reads back as its documented default.
        self.assertEqual(store.get("reduced_motion"), "unset")

    def test_saved_document_is_versioned_and_sorted(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        self.assertTrue(store.set("reduced_motion", "full"))
        document = self.read_document()
        self.assertEqual(document["version"], SCHEMA_VERSION)
        self.assertEqual(list(document["values"]),
                         ["reduced_motion", "theme"])


class MigrationTests(StoreTestCase):
    def test_unversioned_flat_document_is_read_as_version_one(self):
        store = self.seeded({"theme": "dark", "reduced_motion": "full"})
        assert_rows(self, (
            ('store.status', self.assertEqual, lambda: store.status, lambda: STATUS_MIGRATED),
            ("store.get('theme')", self.assertEqual, lambda: store.get('theme'), lambda: 'dark'),
            ("store.get('reduced_motion')", self.assertEqual, lambda: store.get('reduced_motion'), lambda: 'full'),
            ("store.report()['path']", self.assertEqual, lambda: store.report()['path'], lambda: str(self.path)),
        ))
        codes = [record.code for record in store.status_records()]
        self.assertIn(STATUS_MIGRATED, codes)

    def test_migration_does_not_rewrite_the_file_on_load(self):
        payload = json.dumps({"theme": "dark"}).encode("utf-8")
        self.seeded(payload)
        self.assertEqual(self.path.read_bytes(), payload)
        self.assertFalse(self.backup_path().exists())

    def test_migrated_values_survive_the_next_save_with_a_version(self):
        store = self.seeded({"theme": "dark", "reduced_motion": "full"})
        self.assertTrue(store.set("reduced_motion", "reduce"))
        document = self.read_document()
        self.assertEqual(document["version"], SCHEMA_VERSION)
        self.assertEqual(document["values"]["theme"], "dark")
        self.assertEqual(document["values"]["reduced_motion"], "reduce")

    def test_unversioned_wrapper_without_a_version_is_migrated(self):
        store = self.seeded({"values": {"theme": "light"}})
        self.assertEqual(store.status, STATUS_MIGRATED)
        self.assertEqual(store.get("theme"), "light")

    def test_migration_keeps_unknown_keys_from_the_legacy_document(self):
        store = self.seeded({"theme": "dark", "future_accent": "amber"})
        self.assertEqual(store.preserved_keys(), ("future_accent",))
        self.assertTrue(store.set("theme", "light"))
        document = self.read_document()
        self.assertEqual(document["values"]["future_accent"], "amber")

    def test_empty_unversioned_object_migrates_to_an_empty_document(self):
        store = self.seeded("{}")
        self.assertEqual(store.status, STATUS_MIGRATED)
        self.assertEqual(store.get("theme"), "system")
        self.assertTrue(store.set("theme", "dark"))
        self.assertEqual(set(self.read_document()["values"]), {"theme"})

    def test_migration_keeps_the_original_file_as_a_backup_after_save(self):
        legacy = json.dumps({"theme": "dark"}).encode("utf-8")
        store = self.seeded(legacy)
        self.assertTrue(store.set("theme", "light"))
        self.assertEqual(self.backup_path().read_bytes(), legacy)

    def test_version_zero_is_rejected_rather_than_migrated(self):
        store = self.seeded({"version": 0, "values": {"theme": "dark"}})
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.get("theme"), "system")
        self.assertEqual(store.report()["reason"], "invalid_version")


class FutureVersionTests(StoreTestCase):
    def test_future_version_is_read_only_untouched_and_reported(self):
        payload = json.dumps({"version": 99, "values": {"theme": "dark"}})
        self.write_raw(payload)
        before = self.path.read_bytes()
        store = PreferencesStore(self.path)
        self.assertEqual(store.status, STATUS_UNSUPPORTED_VERSION)
        self.assertEqual(store.get("theme"), "system")
        self.assertFalse(store.set("theme", "light"))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.path.with_name(
            self.path.name + QUARANTINE_SUFFIX).exists())
        records = store.status_records()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].code, STATUS_UNSUPPORTED_VERSION)
        self.assertEqual(records[0].path, str(self.path))
        row = store.view("theme")
        self.assertFalse(row["available"])
        self.assertIn("unsupported schema version", row["disclosure"])

    def test_future_version_never_overwrites_the_last_good_backup(self):
        store = self.seeded({"version": 1, "values": {"theme": "dark"}})
        self.assertTrue(store.set("theme", "light"))
        backup_bytes = self.backup_path().read_bytes()
        self.write_raw(json.dumps({
            "version": 99, "values": {"theme": "dark", "future": True},
        }))
        reloaded = PreferencesStore(self.path)
        self.assertFalse(reloaded.set("theme", "dark"))
        self.assertEqual(self.backup_path().read_bytes(), backup_bytes)
        self.assertEqual(reloaded.status, STATUS_UNSUPPORTED_VERSION)

    def test_non_integer_version_is_corrupt(self):
        store = self.seeded('{"version":"1","values":{"theme":"dark"}}')
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.get("theme"), "system")

    def test_future_version_does_not_expose_its_unknown_keys(self):
        store = self.seeded({"version": 99, "values": {"future_accent": "amber"}})
        self.assertEqual(store.preserved_keys(), ())
        self.assertEqual(store.get("theme"), "system")


class UnknownKeyTests(StoreTestCase):
    def test_unknown_keys_are_preserved_across_a_write(self):
        store = self.seeded({
            "version": 1,
            "values": {
                "reduced_motion": "full",
                "future_accent": "amber",
                "future_nested": {"rows": 3, "labels": ["a", "b"]},
            },
        })
        self.assertEqual(store.extras()["future_accent"], "amber")
        self.assertTrue(store.set("theme", "dark"))
        document = self.read_document()
        assert_rows(self, (
            ("document['values']['future_accent']", self.assertEqual, lambda: document['values']['future_accent'], lambda: 'amber'),
            ("document['values']['future_nested']", self.assertEqual, lambda: document['values']['future_nested'], lambda: {'rows': 3, 'labels': ['a', 'b']}),
            ("document['values']['reduced_motion']", self.assertEqual, lambda: document['values']['reduced_motion'], lambda: 'full'),
            ("document['values']['theme']", self.assertEqual, lambda: document['values']['theme'], lambda: 'dark'),
        ))

    def test_preserved_unknown_keys_are_reported(self):
        store = self.seeded({
            "version": 1,
            "values": {"theme": "dark", "zeta": 1, "alpha": 2},
        })
        self.assertEqual(store.preserved_keys(), ("alpha", "zeta"))
        record = [r for r in store.status_records()
                  if r.code == RECORD_UNKNOWN_KEYS]
        assert_rows(self, (
            ('len(record)', self.assertEqual, lambda: len(record), lambda: 1),
            ('record[0].keys', self.assertEqual, lambda: record[0].keys, lambda: ('alpha', 'zeta')),
            ('record[0].path', self.assertEqual, lambda: record[0].path, lambda: str(self.path)),
            ("store.report()['preserved_keys']", self.assertEqual, lambda: store.report()['preserved_keys'], lambda: ('alpha', 'zeta')),
        ))

    def test_unknown_keys_survive_a_downgrade_write_byte_for_byte(self):
        newer = {
            "version": 1,
            "values": {
                "theme": "dark",
                "future_palette": {"name": "amber", "accent": [1, 2, 3]},
                "future_flag": False,
                "future_count": 7,
            },
        }
        store = self.seeded(newer)
        self.assertTrue(store.set("reduced_motion", "reduce"))
        values = self.read_document()["values"]
        for key in ("future_palette", "future_flag", "future_count"):
            self.assertEqual(values[key], newer["values"][key])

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


class CorruptionTests(StoreTestCase):
    def test_corrupt_json_is_quarantined_not_raised(self):
        store = self.seeded("{not json")
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.get("theme"), "system")
        quarantined = self.path.with_name(
            self.path.name + QUARANTINE_SUFFIX)
        self.assertEqual(quarantined.read_bytes(), b"{not json")
        self.assertFalse(self.path.exists())
        self.assertTrue(store.set("theme", "dark"))
        self.assertEqual(self.read_document()["values"]["theme"], "dark")

    def test_corrupt_file_reports_one_record_naming_the_failure_and_path(self):
        store = self.seeded("{not json")
        records = store.status_records()
        assert_rows(self, (
            ('len(records)', self.assertEqual, lambda: len(records), lambda: 1),
            ('records[0].code', self.assertEqual, lambda: records[0].code, lambda: STATUS_CORRUPT),
            ('records[0].path', self.assertEqual, lambda: records[0].path, lambda: str(self.path)),
            ("'corrupt preferences document (invalid_json)'", self.assertIn, lambda: 'corrupt preferences document (invalid_json)', lambda: records[0].detail),
        ))
        self.assertTrue(records[0].detail.isascii())
        self.assertEqual(store.report()["reason"], "invalid_json")

    def test_truncated_document_is_corrupt_and_recoverable(self):
        truncated = b'{"version":1,"values":{"theme":"da'
        store = self.seeded(truncated)
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.get("theme"), "system")
        quarantined = self.path.with_name(
            self.path.name + QUARANTINE_SUFFIX)
        self.assertEqual(quarantined.read_bytes(), truncated)
        self.assertTrue(store.set("theme", "dark"))
        self.assertEqual(PreferencesStore(self.path).get("theme"), "dark")

    def test_duplicate_json_keys_are_treated_as_corrupt(self):
        store = self.seeded('{"version":1,"values":{"theme":"dark","theme":"light"}}')
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.get("theme"), "system")
        self.assertEqual(store.report()["reason"], "duplicate_key")
        self.assertTrue(self.path.with_name(
            self.path.name + QUARANTINE_SUFFIX).exists())

    def test_non_object_root_and_unknown_wrapper_fields_are_corrupt(self):
        for raw, reason in (
            (b"[]", "not_an_object"),
            (b'{"version":1,"values":{},"extra":1}', "unknown_wrapper_key"),
            (b'{"version":1,"values":[]}', "invalid_values"),
            (b"\xff\xfe", "invalid_utf8"),
        ):
            with self.subTest(raw=raw):
                result = decode_document(raw)
                self.assertEqual(result.status, STATUS_CORRUPT)
                self.assertEqual(result.reason, reason)

    def test_unreadable_file_returns_defaults_and_refuses_to_write(self):
        # A directory at the store path is readable-as-a-name but not as a
        # document on every host, without relying on POSIX mode bits.
        self.path.mkdir(parents=True)
        store = PreferencesStore(self.path)
        self.assertEqual(store.status, STATUS_UNREADABLE)
        self.assertEqual(store.get("theme"), "system")
        self.assertFalse(store.set("theme", "dark"))
        self.assertEqual(store.get("theme"), "system")
        self.assertTrue(self.path.is_dir())
        records = store.status_records()
        assert_rows(self, (
            ('len(records)', self.assertEqual, lambda: len(records), lambda: 1),
            ('records[0].code', self.assertEqual, lambda: records[0].code, lambda: STATUS_UNREADABLE),
            ('records[0].path', self.assertEqual, lambda: records[0].path, lambda: str(self.path)),
            ("'could not be read'", self.assertIn, lambda: 'could not be read', lambda: records[0].detail),
        ))
        self.assertTrue(store.view("theme")["disclosure"].startswith(
            "Unavailable"))

    def test_oversized_file_is_quarantined(self):
        store = self.seeded('{"version":1,"values":{"theme":"dark"}}'
                            + " " * (MAX_DOCUMENT_BYTES + 16))
        self.assertEqual(store.status, STATUS_OVERSIZED)
        self.assertEqual(store.get("theme"), "system")
        self.assertTrue(self.path.with_name(
            self.path.name + QUARANTINE_SUFFIX).exists())
        self.assertEqual(store.status_records()[0].code, STATUS_OVERSIZED)
        self.assertEqual(store.status_records()[0].path, str(self.path))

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
        assert_rows(self, (
            ('len(quarantines)', self.assertEqual, lambda: len(quarantines), lambda: MAX_QUARANTINE_COPIES),
            ("self.path.name + QUARANTINE_SUFFIX + '.3'", self.assertNotIn, lambda: self.path.name + QUARANTINE_SUFFIX + '.3', lambda: names),
            ("self.path.with_name('%s%s.1' % (self.path.n...", self.assertEqual, lambda: self.path.with_name('%s%s.1' % (self.path.name, QUARANTINE_SUFFIX)).read_bytes(), lambda: b'newest-old'),
            ("self.path.with_name('%s%s.2' % (self.path.n...", self.assertEqual, lambda: self.path.with_name('%s%s.2' % (self.path.name, QUARANTINE_SUFFIX)).read_bytes(), lambda: b'older'),
        ))

    def test_quarantine_failure_blocks_overwrite(self):
        marker = self.path.with_name(
            "%s%s.%d" % (self.path.name, QUARANTINE_SUFFIX,
                         MAX_QUARANTINE_COPIES - 1))
        marker.mkdir(parents=True)
        store = self.seeded("{bad")
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertFalse(store.set("theme", "dark"))
        self.assertEqual(self.path.read_bytes(), b"{bad")
        self.assertFalse(store.view("theme")["available"])


class BackupTests(StoreTestCase):
    def test_first_save_keeps_no_backup(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        self.assertFalse(self.backup_path().exists())
        self.assertFalse(store.has_backup())

    def test_second_save_keeps_the_previous_document_as_one_backup(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        first = self.path.read_bytes()
        self.assertTrue(store.set("theme", "light"))
        self.assertEqual(self.backup_path().read_bytes(), first)
        self.assertTrue(store.has_backup())
        self.assertEqual(store.backup_path,
                         self.path.with_name(self.path.name + BACKUP_SUFFIX))

    def test_backup_stays_single_and_always_holds_the_previous_document(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        self.assertTrue(store.set("theme", "light"))
        second = self.path.read_bytes()
        self.assertTrue(store.set("theme", "system"))
        self.assertEqual(self.backup_path().read_bytes(), second)
        backups = [p for p in self.path.parent.iterdir()
                   if p.name.endswith(BACKUP_SUFFIX)]
        self.assertEqual(len(backups), 1)

    def test_corrupt_file_never_overwrites_the_last_good_backup(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        self.assertTrue(store.set("theme", "light"))
        good_backup = self.backup_path().read_bytes()
        reloaded = self.seeded("{corrupt")
        self.assertEqual(reloaded.status, STATUS_CORRUPT)
        self.assertEqual(self.backup_path().read_bytes(), good_backup)
        self.assertTrue(reloaded.set("theme", "system"))
        self.assertEqual(self.backup_path().read_bytes(), good_backup)

    def test_backup_failure_is_reported_but_the_save_lands(self):
        def writer_without_backup(payload, target):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            return False

        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        store = PreferencesStore(self.path, writer=writer_without_backup)
        self.assertTrue(store.set("theme", "light"))
        self.assertEqual(self.read_document()["values"]["theme"], "light")
        codes = [record.code for record in store.status_records()]
        self.assertIn(RECORD_BACKUP_FAILED, codes)


class AtomicWriteTests(StoreTestCase):
    def test_interrupted_replace_keeps_the_previous_document(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        before = self.path.read_bytes()
        original = store_module._atomic_replace
        staged = []

        def interrupt(source, target):
            if Path(target) == self.path:
                # The new document was fully written and fsynced to a temp
                # file before the replace was interrupted.
                staged.append(Path(source).read_bytes())
                raise OSError(errno.EIO, "simulated interruption")
            return original(source, target)

        store_module._atomic_replace = interrupt
        self.addCleanup(setattr, store_module, "_atomic_replace", original)
        self.assertFalse(store.set("theme", "light"))
        assert_rows(self, (
            ('self.path.read_bytes()', self.assertEqual, lambda: self.path.read_bytes(), lambda: before),
            ("store.get('theme')", self.assertEqual, lambda: store.get('theme'), lambda: 'dark'),
            ('store.last_error', self.assertEqual, lambda: store.last_error, lambda: 'Unavailable — could not save preference'),
            ('store.status_records()[-1].code', self.assertEqual, lambda: store.status_records()[-1].code, lambda: RECORD_WRITE_FAILED),
            ('len(staged)', self.assertEqual, lambda: len(staged), lambda: 1),
            ("b''theme':'light''", self.assertIn, lambda: b'"theme":"light"', lambda: staged[0]),
        ))

    def test_interrupted_replace_leaves_no_temporary_file(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        original = store_module._atomic_replace

        def interrupt(source, target):
            if Path(target) == self.path:
                raise OSError(errno.EIO, "simulated interruption")
            return original(source, target)

        store_module._atomic_replace = interrupt
        self.addCleanup(setattr, store_module, "_atomic_replace", original)
        self.assertFalse(store.set("reduced_motion", "reduce"))
        self.assertEqual(self.temp_files(), [])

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
        self.assertEqual(self.temp_files(), [])
        mode = self.path.stat().st_mode & 0o777
        if os.name != "nt":
            self.assertEqual(mode, 0o600)

    def test_writer_receives_encoded_bytes_for_the_target_path(self):
        seen = []

        def capture(payload, target):
            seen.append((payload, target))
            return store_module._write_and_replace(payload, target)

        store = PreferencesStore(self.path, writer=capture)
        self.assertTrue(store.set("theme", "dark"))
        self.assertEqual(len(seen), 1)
        payload, target = seen[0]
        self.assertEqual(target, self.path)
        document = json.loads(payload.decode("utf-8"))
        self.assertEqual(document["version"], SCHEMA_VERSION)
        self.assertEqual(document["values"]["theme"], "dark")


class BoundsTests(StoreTestCase):
    def test_document_size_bound_on_read(self):
        store = self.seeded(b"{" + b" " * MAX_DOCUMENT_BYTES)
        self.assertEqual(store.status, STATUS_OVERSIZED)
        self.assertEqual(len(store.status_records()), 1)

    def test_document_size_bound_on_write_refuses_and_keeps_the_file(self):
        store = PreferencesStore(self.path)
        self.assertTrue(store.set("theme", "dark"))
        before = self.path.read_bytes()
        original = store_module.MAX_DOCUMENT_BYTES
        store_module.MAX_DOCUMENT_BYTES = 64
        self.addCleanup(setattr, store_module, "MAX_DOCUMENT_BYTES", original)
        self.assertFalse(store.set("reduced_motion", "reduce"))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(store.get("reduced_motion"), "unset")
        self.assertEqual(store.status_records()[0].code, RECORD_WRITE_FAILED)

    def test_key_count_bound_on_read(self):
        too_many = {"k%02d" % index: index for index in range(
            MAX_EXTRA_KEYS + 1)}
        store = self.seeded({"version": 1, "values": too_many})
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.report()["reason"], "too_many_keys")
        self.assertEqual(store.preserved_keys(), ())

    def test_key_count_bound_at_the_limit_is_accepted(self):
        at_limit = {"k%02d" % index: index for index in range(MAX_EXTRA_KEYS)}
        store = self.seeded({"version": 1, "values": at_limit})
        self.assertEqual(store.status, STATUS_OK)
        self.assertEqual(len(store.preserved_keys()), MAX_EXTRA_KEYS)

    def test_key_count_bound_on_encode(self):
        values = {key: field.default for key, field in SCHEMA.items()}
        extras = {"k%02d" % index: index for index in range(
            MAX_EXTRA_KEYS + 1)}
        with self.assertRaises(PreferenceError):
            encode_document(values, extras)

    def test_key_length_bound_on_read(self):
        store = self.seeded({
            "version": 1, "values": {"t" * (MAX_KEY_BYTES + 1): 1},
        })
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.report()["reason"], "key_too_long")

    def test_key_length_bound_accepts_exactly_the_limit(self):
        key = "t" * MAX_KEY_BYTES
        store = self.seeded({"version": 1, "values": {key: 1}})
        self.assertEqual(store.status, STATUS_OK)
        self.assertEqual(store.preserved_keys(), (key,))

    def test_key_length_bound_counts_utf8_bytes_not_characters(self):
        key = "é" * (MAX_KEY_BYTES // 2 + 1)
        self.assertEqual(len(key), MAX_KEY_BYTES // 2 + 1)
        self.assertGreater(len(key.encode("utf-8")), MAX_KEY_BYTES)
        store = self.seeded({"version": 1, "values": {key: 1}})
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.report()["reason"], "key_too_long")

    def test_unencodable_key_is_corrupt(self):
        store = self.seeded(b'{"version":1,"values":{"\\ud800":1}}')
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.report()["reason"], "invalid_key")

    def test_key_length_bound_on_encode(self):
        values = {key: field.default for key, field in SCHEMA.items()}
        for key in ("t" * (MAX_KEY_BYTES + 1), "\ud800"):
            with self.subTest(key=repr(key)):
                with self.assertRaises(PreferenceError):
                    encode_document(values, {key: 1})

    def test_value_type_bound_repairs_each_declared_field(self):
        for hostile in (True, 7, None, ["dark"], {"theme": "dark"}, 1.5):
            with self.subTest(hostile=hostile):
                store = self.seeded({
                    "version": 1,
                    "values": {"theme": hostile, "reduced_motion": "full"},
                })
                self.assertEqual(store.status, STATUS_OK)
                self.assertEqual(store.get("theme"), "system")
                self.assertEqual(store.get("reduced_motion"), "full")
                self.assertFalse(self.path.with_name(
                    self.path.name + QUARANTINE_SUFFIX).exists())

    def test_repaired_value_is_not_written_back_as_the_hostile_value(self):
        store = self.seeded({
            "version": 1, "values": {"theme": 7, "reduced_motion": "full"},
        })
        self.assertTrue(store.set("theme", "dark"))
        values = self.read_document()["values"]
        self.assertEqual(values["theme"], "dark")
        self.assertEqual(values["reduced_motion"], "full")

    def test_encode_rejects_wrong_typed_value(self):
        values = {key: field.default for key, field in SCHEMA.items()}
        with self.assertRaises(PreferenceError):
            encode_document(dict(values, theme=True))
        with self.assertRaises(PreferenceError):
            encode_document(dict(values, theme="neon"))


class EncodingTests(StoreTestCase):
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
                self.assertTrue(result.reason)
                self.assertTrue(result.reason.isascii())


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
                       "function setValue"):
            with self.subTest(marker=marker):
                self.assertLess(self.source.index(marker), boundary)


if __name__ == "__main__":
    unittest.main()
