"""Contracts for the compiled Classic preferences-store wiring.

PR #863 added ``canopy_features/settings/preferences_store.py`` and pointed
``prototype/classic/SettingsPanel.qml`` at a host adapter named
``canopyPreferencesStore``. These tests guard the compiled half of that wiring
in ``prototype/classic/main.cpp``: the context-property name, every adapter
method the panel already calls (with the same arity), the row shape the panel
validates, the schema and fixed disclosures shared with the Python store, the
read-once/reload-only I/O rule, the absence of a timer or thread, and the
refusal of a hostile or unusable config location.

They parse sources and exercise the shared Python store; they do not
instantiate Qt and make no claim about a compiled run. The compiled evidence is
the offscreen ``--self-test-size`` startup check recorded on the PR.
"""
from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from canopy_features.settings import preferences_store as store_module
from tests.cmake_target_membership import (
    REQUIRED_CLASSIC_SOURCES,
    classic_target_membership,
)
from tests.subtest_tables_support import assert_one_rows, assert_rows

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = CLASSIC / "main.cpp"
PANEL = CLASSIC / "SettingsPanel.qml"
CMAKE = CLASSIC / "CMakeLists.txt"

VIEW_FIELDS = ("key", "title", "value", "available", "disclosure", "source")

# The panel rejects adapter text outside these budgets; see viewFor().
MAX_TITLE = 64
MAX_VALUE = 16
MAX_DISCLOSURE = 128
MAX_SOURCE = 64
MAX_LAST_ERROR = 96


def _body(text: str, signature: str) -> str:
    """Return the indented body of the C++ member opening at ``signature``."""
    start = text.index(signature)
    end = text.index("\n    }", start)
    return text[start:end]


class ClassicPreferencesWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpp = MAIN.read_text(encoding='utf-8'); cls.panel = PANEL.read_text(encoding='utf-8'); cls.cmake = CMAKE.read_text(encoding='utf-8'); cls.schema = store_module.SCHEMA; start = cls.cpp.index('class PreferencesStoreAdapter final'); end = cls.cpp.index('\n};', start); cls.adapter = cls.cpp[start:end]

    # -- property name ---------------------------------------------------
    def test_panel_binds_the_context_property_this_host_registers(self):
        assert_rows(self, (
            ('assertIn', self.assertIn, lambda: 'typeof canopyPreferencesStore !== "undefined"', lambda: self.panel),
            ('assertIn', self.assertIn, lambda: 'return trustedController(canopyPreferencesStore)', lambda: self.panel),
            ('assertIn', self.assertIn, lambda: 'engine.rootContext()->setContextProperty(\n        QStringLiteral("canopyPreferencesStore"), &preferencesStore);', lambda: self.cpp),
            ('assertLess', self.assertLess, lambda: self.cpp.index('QStringLiteral("canopyPreferencesStore")'), lambda: self.cpp.index('qrc:/Canopy/Classic/SettingsPanel.qml')),
        ))

    def test_panel_receives_the_store_as_its_injected_controller(self):
        # The panel prefers an explicitly injected `controller` over the
        # context property, so injecting the legacy QSettings bridge would keep
        # the registered store unreachable no matter what else is wired.
        precedence = self.panel.index('var injected = trustedController(controller)'); store = self.panel.index('typeof canopyPreferencesStore !== "undefined"'); legacy = self.panel.index('typeof canopySettingsPreferences'); assert_rows(self, (('assertLess', self.assertLess, lambda: precedence, lambda: store), ('assertLess', self.assertLess, lambda: store, lambda: legacy), ('assertIn', self.assertIn, lambda: 'initial.insert(QStringLiteral("controller"),\n                       QVariant::fromValue<QObject *>(&preferencesStore));', lambda: self.cpp), ('assertNotIn', self.assertNotIn, lambda: 'QVariant::fromValue<QObject *>(&settingsPreferences)', lambda: self.cpp)))

    def test_registration_is_additive_and_keeps_the_legacy_fallback(self):
        assert_rows(self, (
            ('assertIn', self.assertIn, lambda: 'QStringLiteral("canopySettingsPreferences"), &settingsPreferences)', lambda: self.cpp),
            ('assertIn', self.assertIn, lambda: 'QStringLiteral("canopyPreferencesStore"), &preferencesStore)', lambda: self.cpp),
            ('assertEqual', self.assertEqual, lambda: self.cpp.count('QStringLiteral("canopyPreferencesStore")'), lambda: 1),
        ))

    # -- method names and arity ------------------------------------------
    def test_every_method_the_panel_calls_exists_with_the_same_arity(self):
        # Calls on the host-status adapter (hostStatusAdapter()) land on a
        # different object than the preferences controller, so their method
        # names are not part of the store contract. Line-scoped exclusion:
        # only adapter calls inside a function that binds its adapter from
        # preferencesController() count here (preferenceViewFor, refreshStore,
        # failureReason's parameter, setPreference's caller).
        lines = self.panel.splitlines(); store_bound = set(); admitting = False
        for index, line in enumerate(lines):
            # Reset before admitting: failureReason's own signature both
            # opens admission and contains "function ", so admitting first
            # would immediately close it again.
            if "function " in line and "preferencesController()" not in line \
                    and "function failureReason(adapter)" not in line:
                admitting = False
            if "var adapter = preferencesController()" in line or \
                    "function failureReason(adapter)" in line:
                admitting = True
            if admitting and "adapter." in line:
                store_bound.add(index)
        calls: dict[str, int] = {}
        for index, line in enumerate(lines):
            if index not in store_bound:
                continue
            for name, arguments in re.findall(r"\badapter\.(\w+)\(([^)]*)\)", line):
                calls[name] = len(
                    [part for part in arguments.split(",") if part.strip()])
        for name, arguments in re.findall(
                r"\bpreferencesController\(\)\.(\w+)\(([^)]*)\)",
                self.panel):
            calls[name] = len(
                [part for part in arguments.split(",") if part.strip()])
        # The panel's own trustedController() gate requires these two.
        assert_rows(self, (
            ('assertIn', self.assertIn, lambda: 'view', lambda: calls),
            ('assertIn', self.assertIn, lambda: 'setPreference', lambda: calls),
            ('assertEqual', self.assertEqual, lambda: calls['view'], lambda: 1),
            ('assertEqual', self.assertEqual, lambda: calls['setPreference'], lambda: 2),
            ('assertEqual', self.assertEqual, lambda: calls['reload'], lambda: 0),
            ('assertEqual', self.assertEqual, lambda: calls['lastError'], lambda: 0),
        ))

        declarations = {}
        for _return, name, parameters in re.findall(
                r"Q_INVOKABLE\s+([\w:<>&*\s]+?)\s+(\w+)\(([^)]*)\)",
                self.adapter):
            declarations[name] = len(
                [part for part in parameters.split(",") if part.strip()])
        for name, arity in calls.items():
            with self.subTest(method=name):
                self.assertIn(name, declarations, 'panel calls %s() but the adapter lacks it' % name); self.assertEqual(declarations[name], arity)

    def test_adapter_is_a_qobject_so_qml_can_call_it(self):
        assert_rows(self, (
            ('assertIn', self.assertIn, lambda: 'class PreferencesStoreAdapter final : public QObject', lambda: self.adapter),
            ('assertIn', self.assertIn, lambda: 'Q_OBJECT', lambda: self.adapter),
        ))

    # -- row shape -------------------------------------------------------
    def test_view_row_carries_every_field_the_panel_validates(self):
        view = _body(self.adapter, "Q_INVOKABLE QVariantMap view(")
        for field in VIEW_FIELDS:
            with self.subTest(field=field):
                self.assertIn('row.insert(QStringLiteral("%s")' % field, view)
        assert_rows(self, (
            ('assertIn', self.assertIn, lambda: 'QStringLiteral("preferences_store")', lambda: view),
            ('assertLessEqual', self.assertLessEqual, lambda: len('preferences_store'), lambda: MAX_SOURCE),
            ('assertRegex', self.assertRegex, lambda: 'preferences_store', lambda: '^[\\x20-\\x7e]+$'),
            ('assertLessEqual', self.assertLessEqual, lambda: max((len(text) for text in store_module.__dict__.values() if isinstance(text, str) and text.startswith('Unavailable'))), lambda: MAX_DISCLOSURE),
        ))

    def test_titles_match_the_panel_labels_for_the_same_keys(self):
        block = self.panel[self.panel.index('function titleFor(key) {'):]; block = block[:block.index('\n    }')]; titles = dict(re.findall('case "(\\w+)":\\s*\\n?\\s*return "([^"]+)"', block)); assert_rows(self, (('assertEqual', self.assertEqual, lambda: titles['reduced_motion'], lambda: 'Reduced motion'), ('assertEqual', self.assertEqual, lambda: titles['theme'], lambda: 'Appearance'))); title_for = _body(self.adapter, 'static QString titleFor(')
        for key, label in titles.items():
            with self.subTest(key=key):
                self.assertIn('key == QStringLiteral("%s"))\n            return QStringLiteral("%s");' % (key, label), title_for); self.assertLessEqual(len(label), MAX_TITLE)

    # -- schema parity ---------------------------------------------------
    def test_schema_keys_choices_and_defaults_match_the_shared_store(self):
        schema_block = _body(self.adapter, 'static QStringList schemaKeys('); declared = set(re.findall('QStringLiteral\\("(\\w+)"\\)', schema_block)); self.assertEqual(declared, set(self.schema))

        choices = {}
        for key, block in re.findall(
                r'if \(key == QStringLiteral\("(\w+)"\)\)\s*\n\s*'
                r'return \{([^}]*)\};', self.adapter):
            choices[key] = tuple(re.findall(r'QStringLiteral\("([^"]*)"\)',
                                            block))
        defaults_block = _body(self.adapter, 'static QVariantMap defaultValues('); defaults = dict(re.findall('values.insert\\(QStringLiteral\\("(\\w+)"\\),\\s*\\n?\\s*QStringLiteral\\("([^"]*)"\\)\\);', defaults_block))
        for key, field in self.schema.items():
            with self.subTest(key=key):
                self.assertEqual(choices.get(key), tuple(field.choices)); self.assertEqual(defaults.get(key), field.default)

    def test_panel_choices_are_the_declared_choices(self):
        panel_choices = dict(re.findall(
            r'if \(key === "(\w+)"\)\s*\n\s*return \[([^\]]*)\]', self.panel))
        for key, field in self.schema.items():
            with self.subTest(key=key):
                values = tuple(re.findall('"([^"]*)"', panel_choices.get(key, ''))); self.assertEqual(values, tuple(field.choices))

    def test_fixed_disclosures_are_the_shared_bounded_strings(self):
        shared = {
            "savedDisclosure": store_module.DISCLOSURE_SAVED,
            "noContractDisclosure": store_module.DISCLOSURE_NO_CONTRACT,
            "readOnlyDisclosure": store_module.DISCLOSURE_READ_ONLY,
            "unsupportedDisclosure": store_module.DISCLOSURE_UNSUPPORTED,
            "unreadableDisclosure": store_module.DISCLOSURE_UNREADABLE,
            "writeFailedDisclosure": store_module.DISCLOSURE_WRITE_FAILED,
            "oversizedDisclosure": store_module.DISCLOSURE_OVERSIZED,
        }
        for name, text in shared.items():
            with self.subTest(disclosure=name):
                body = _body(self.adapter, 'static QString %s()' % name); literal = ''.join(re.findall('"([^"]*)"', body)); self.assertEqual(literal, text); self.assertLessEqual(len(text), MAX_DISCLOSURE)

    # -- I/O discipline --------------------------------------------------
    def test_document_is_read_once_and_only_reload_rereads_it(self):
        constructor = _body(self.adapter, 'explicit PreferencesStoreAdapter(QObject *parent'); self.assertEqual(constructor.count('reload();'), 1); reload_body = _body(self.adapter, 'Q_INVOKABLE void reload()'); assert_rows(self, (('assertIn', self.assertIn, lambda: 'QFile file(m_path);', lambda: reload_body), ('assertIn', self.assertIn, lambda: 'file.open(QIODevice::ReadOnly)', lambda: reload_body)))
        # No property access may touch the disk: view() is a pure read of the
        # values already in memory.
        view = _body(self.adapter, 'Q_INVOKABLE QVariantMap view('); assert_rows(self, (('forbidden[0]', self.assertNotIn, lambda: 'QFile', lambda: view), ('forbidden[1]', self.assertNotIn, lambda: 'QSaveFile', lambda: view), ('forbidden[2]', self.assertNotIn, lambda: 'open(', lambda: view), ('forbidden[3]', self.assertNotIn, lambda: 'read(', lambda: view), ('forbidden[4]', self.assertNotIn, lambda: 'QDir', lambda: view)))

    def test_no_timer_thread_process_or_socket_drives_the_store(self):
        assert_rows(self, (
            ('forbidden[0]', self.assertNotIn, lambda: 'QTimer', lambda: self.adapter),
            ('forbidden[1]', self.assertNotIn, lambda: 'singleShot', lambda: self.adapter),
            ('forbidden[2]', self.assertNotIn, lambda: 'startTimer', lambda: self.adapter),
            ('forbidden[3]', self.assertNotIn, lambda: 'QThread', lambda: self.adapter),
            ('forbidden[4]', self.assertNotIn, lambda: 'QProcess', lambda: self.adapter),
            ('forbidden[5]', self.assertNotIn, lambda: 'QSocket', lambda: self.adapter),
            ('forbidden[6]', self.assertNotIn, lambda: 'QDBus', lambda: self.adapter),
            ('forbidden[7]', self.assertNotIn, lambda: 'std::thread', lambda: self.adapter),
            ('forbidden[8]', self.assertNotIn, lambda: 'sleep(', lambda: self.adapter),
            ('forbidden[9]', self.assertNotIn, lambda: 'poll(', lambda: self.adapter),
            ('assertNotIn', self.assertNotIn, lambda: 'Timer {', lambda: self.panel),
        ))

    def test_save_is_atomic_and_never_throws_into_qml(self):
        assert_rows(self, (('assertIn', self.assertIn, lambda: 'QSaveFile file(m_path);', lambda: self.adapter), ('assertIn', self.assertIn, lambda: 'file.commit()', lambda: self.adapter), ('assertNotIn', self.assertNotIn, lambda: 'throw ', lambda: self.adapter), ('assertNotIn', self.assertNotIn, lambda: 'std::system', lambda: self.adapter))); set_body = _body(self.adapter, 'Q_INVOKABLE bool setPreference('); assert_rows(self, (('assertIn', self.assertIn, lambda: 'm_values.insert(key, previousValue);', lambda: set_body), ('assertIn', self.assertIn, lambda: 'return false;', lambda: set_body)))

    # -- hostile and unusable locations ----------------------------------
    def test_hostile_config_path_is_refused_rather_than_returned(self):
        resolver = _body(self.adapter, 'static QString resolveStorePath('); assert_rows(self, (('assertIn', self.assertIn, lambda: '!candidate.contains(QChar(0))', lambda: resolver), ('assertIn', self.assertIn, lambda: 'QDir::isAbsolutePath(candidate)', lambda: resolver), ('assertIn', self.assertIn, lambda: '*refusal = unreadableDisclosure();', lambda: resolver), ('assertIn', self.assertIn, lambda: 'return QString();', lambda: resolver), ('assertIn', self.assertIn, lambda: 'home.exists() && !home.isDir()', lambda: resolver), ('assertIn', self.assertIn, lambda: 'appDir.exists() && !appDir.isDir()', lambda: resolver)))

    def test_relative_or_nul_bearing_xdg_value_is_not_used_as_a_path(self):
        for value in ("relative/config", "", "C:/tmp\x00escape"):
            with self.subTest(value=value):
                home = store_module.resolve_config_home(env={'XDG_CONFIG_HOME': value}, home='/home/tester'); self.assertEqual(Path(home), Path('/home/tester/.config'))
                if value:
                    self.assertNotIn(value, str(home))

    def test_unwritable_config_tree_refuses_the_write_with_a_bounded_reason(self):
        with tempfile.TemporaryDirectory() as root:
            hostile = Path(root) / 'xdg'; hostile.write_text('not a directory', encoding='utf-8'); store = store_module.PreferencesStore(path=hostile / 'canopy' / store_module.FILE_NAME)
            # Whatever the loader concludes about readability, the write must
            # be refused through the bounded reason, never raised into the
            # panel, and the hostile file must stay exactly as it was.
            self.assertFalse(store.setPreference('reduced_motion', 'reduce')); reason = store.lastError(); self.assertTrue(reason); self.assertLessEqual(len(reason), MAX_LAST_ERROR); self.assertTrue(all((32 <= ord(char) <= 126 for char in reason))); self.assertEqual(hostile.read_text(encoding='utf-8'), 'not a directory'); self.assertTrue(store.view('theme')['disclosure']); self.assertLessEqual(len(store.view('theme')['disclosure']), MAX_DISCLOSURE)

    def test_unreadable_document_is_read_only_and_keeps_its_bytes(self):
        with tempfile.TemporaryDirectory() as root:
            document = Path(root) / store_module.FILE_NAME; document.mkdir(); store = store_module.PreferencesStore(path=document); self.assertFalse(store.view('theme')['available']); self.assertFalse(store.setPreference('theme', 'dark')); self.assertTrue(document.is_dir())

    # -- build members ---------------------------------------------------
    def test_adapter_ships_inside_the_existing_classic_target(self):
        members, commands = classic_target_membership(); assert_rows(self, (('assertIn', self.assertIn, lambda: 'qt_add_executable', lambda: commands), ('assertEqual', self.assertEqual, lambda: sorted(set(REQUIRED_CLASSIC_SOURCES) - members), lambda: []), ('assertIn', self.assertIn, lambda: 'main.cpp', lambda: members))); sources = [path.name for path in CLASSIC.glob('*.cpp')]; assert_rows(self, (('assertEqual', self.assertEqual, lambda: [name for name in sources if 'PreferencesStoreAdapter' in (CLASSIC / name).read_text(encoding='utf-8')], lambda: ['main.cpp']), ('assertNotIn', self.assertNotIn, lambda: 'PreferencesStoreAdapter', lambda: self.cmake)))


if __name__ == "__main__":
    unittest.main()
