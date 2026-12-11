"""The settings target is published before QML, from the module's own table.

#1098 connected the Settings tile to the panel and proved the whole route, but
nothing *produced* ``canopySettingsTarget``, so QML received no value and the
panel could only mean the control-centre home. A route with no producer keeps
the product where it was. This file pins the producer:

* ``main.cpp`` registers ``canopySettingsTarget`` as a context property at the
  same point in the startup sequence as the other host-injected properties,
  before ``engine.load()`` and therefore before the panel component is created
  (#1098 measured load-before-create at lines 325-330);
* the value for a known row is the resolver's page decision
  (``systemsettings kcm_...``), for an alias the canonical row's decision, for
  a missing module the home decision, and for an *unknown or unreadable* row a
  ``refused`` decision whose argv is empty and whose module is null -- the
  panel's ``invalid`` state, which launches nothing (#1098);
* the table in ``main.cpp`` is compared field for field with
  ``canopy_features.system.settings_targets.DOMAIN_TARGETS``. C++ cannot run
  the module, and the module reads no file at all, so its fixed table is the
  only source there is; this test is what keeps the copy honest;
* the ``MERGED_SHA256`` pin for ``main.cpp`` equals the file's bytes;
* publishing opens nothing: the existing ``SettingsDockLaunchBridge`` remains
  the single opener, and the panel's own ``openPanel()`` guard means two
  openers still open once.

Behaviour is executed, not modelled: the C++ resolver is extracted from
``main.cpp`` between its markers and compiled by a small harness (skipped when
no C++ compiler is present), and the QML refusal/idempotence paths are the
shipped functions run in Node. Source contracts always run.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    from tests.test_c100_subprocess_bounds import run_bounded
    from tests.qml_source_support import CLASSIC, ROOT, function_block, normalized
    from tests.compiled_probe_cache import cached_build
except ImportError:  # discovery with tests/ itself on the path
    from test_c100_subprocess_bounds import run_bounded
    from qml_source_support import CLASSIC, ROOT, function_block, normalized
    from compiled_probe_cache import cached_build

from canopy_features.system import settings_targets
from tests.subtest_tables_support import forbid_each, require_each, require_values

try:
    from tests.qt_toolchain_support import default_compiler
except ImportError:
    from qt_toolchain_support import default_compiler


MAIN_CPP = CLASSIC / "main.cpp"
PANEL = CLASSIC / "SettingsPanel.qml"
PIN_FILE = ROOT / "tests" / "test_native_display_response.py"

PUBLISH_BEGIN = "// BEGIN CANOPY_SETTINGS_TARGET_PUBLISH"
PUBLISH_END = "// END CANOPY_SETTINGS_TARGET_PUBLISH"
GUARD_BEGIN = "// BEGIN CANOPY_SETTINGS_LAUNCH_ARGV_GUARD"
GUARD_END = "// END CANOPY_SETTINGS_LAUNCH_ARGV_GUARD"

REGISTRATION = (
    'QStringLiteral("canopySettingsTarget"), resolvedSettingsTarget);'
)
NODE = shutil.which("node")


def main_source() -> str:
    return normalized(MAIN_CPP.read_text(encoding="utf-8"))


def marked_block(source: str, begin: str, end: str) -> str:
    start = source.index(begin)
    stop = source.index(end, start) + len(end)
    return source[start:stop]


def publish_block() -> str:
    return marked_block(main_source(), PUBLISH_BEGIN, PUBLISH_END)


def adapter_source() -> str:
    """The Qt map adapter, between the pure block and the dock bridge."""
    source = main_source()
    start = source.index("// Host-side publication of the decision above.")
    end = source.index("// Host-side adapter for the Settings dock tile.")
    return source[start:end]


def find_registration(source: str) -> int:
    """Index of the one setContextProperty line for canopySettingsTarget."""
    if source.count(REGISTRATION) != 1:
        raise AssertionError(
            "canopySettingsTarget registration found %d times"
            % source.count(REGISTRATION))
    return source.index(REGISTRATION)


def find_load(source: str) -> int:
    return source.index(
        'engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")))')


def find_panel_creation(source: str) -> int:
    panel = source.index(
        'QUrl(QStringLiteral("qrc:/Canopy/Classic/SettingsPanel.qml"))')
    return source.index("createWithInitialProperties", panel)


def python_rows():
    return [(entry.domain, entry.title, entry.module, entry.listed_as,
             entry.package)
            for entry in settings_targets.DOMAIN_TARGETS.values()]


def cpp_rows():
    block = publish_block()
    table = block[block.index("kRows[]"):
                  block.index("static const int kRowCount")]
    pattern = re.compile(
        r'\{\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,'
        r'\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\}')
    return [tuple(match.groups()) for match in pattern.finditer(table)]


def cpp_string(name: str) -> str:
    match = re.search(r'static const char %s\[\] = "([^"]*)";' % name,
                      publish_block())
    if not match:
        raise AssertionError("%s not found in the publish block" % name)
    return match.group(1)


def _toolchain_env():
    """Windows toolchains need their own bin dir on PATH for cc1plus/DLLs."""
    env = os.environ.copy()
    compiler = default_compiler()
    if compiler:
        env["PATH"] = str(Path(compiler).parent) + os.pathsep + env.get("PATH", "")
    return env


def _harness_source() -> str:
    source = main_source()
    return (
        "#include <cstdio>\n"
        "#include <cstring>\n"
        "#include <string>\n"
        "#include <vector>\n"
        + marked_block(source, GUARD_BEGIN, GUARD_END) + "\n"
        + marked_block(source, PUBLISH_BEGIN, PUBLISH_END) + "\n"
        r'''
static std::string field(bool has, const std::string &value)
{
    return has ? value : std::string("<null>");
}

int main(int argc, char **argv)
{
    if (argc < 4)
        return 64;
    const bool present = std::string(argv[1]) == "present";
    const std::string requested = argv[2];
    const bool listSupplied = std::string(argv[3]) == "list";
    std::vector<std::string> reported;
    for (int i = 4; i < argc; ++i)
        reported.push_back(argv[i]);

    const canopy_settings_target::Decision decision =
        canopy_settings_target::resolve(present, requested, listSupplied,
                                        reported);
    std::printf("%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%d\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\n",
                decision.status.c_str(),
                decision.reason.c_str(),
                field(decision.hasDomain, decision.domain).c_str(),
                field(decision.hasTitle, decision.title).c_str(),
                field(decision.hasModule, decision.module).c_str(),
                decision.hasArgument ? 2 : 1,
                decision.hasArgument ? decision.module.c_str() : "",
                field(!decision.desktopId.empty(), decision.desktopId).c_str(),
                field(decision.hasRequested, decision.requested).c_str(),
                decision.disclosure.c_str(),
                field(decision.hasProvenance, decision.provenance).c_str());
    return 0;
}
''').replace("\x1f", "\\x1f")


# The four Qt value types the adapter names, as the smallest stand-ins that
# compile it unchanged. Nothing here re-states the adapter's arithmetic: the
# mapper's own `argv` expression is the code under test, which is why the
# harness includes `adapter_source()` verbatim rather than a copy of its rule.
_PUBLISH_STUBS = r'''
#include <map>

struct QString {
    std::string s;
    static QString fromUtf8(const char *text) { return QString{text}; }
    static QString fromStdString(const std::string &text) { return QString{text}; }
    std::string toStdString() const { return s; }
};
struct QVariantList {
    std::vector<QString> entries;
    QVariantList &operator<<(const QString &item) {
        entries.push_back(item);
        return *this;
    }
};
struct QVariant {
    enum Kind { Null, Text, List } kind = Null;
    QString text;
    QVariantList list;
    QVariant() = default;
    QVariant(const QString &value) : kind(Text), text(value) {}
    QVariant(const QVariantList &value) : kind(List), list(value) {}
};
struct QVariantMap {
    std::map<std::string, QVariant> members;
    void insert(const QString &key, const QVariant &value) {
        members[key.s] = value;
    }
    const QVariant &value(const char *key) const {
        static const QVariant missing;
        const auto found = members.find(key);
        return found == members.end() ? missing : found->second;
    }
};
#define QStringLiteral(text) QString::fromUtf8(text)
inline QString qEnvironmentVariable(const char *)
{
    return QString{};
}
inline bool qEnvironmentVariableIsSet(const char *)
{
    return false;
}
'''


def _publish_harness_source() -> str:
    """The resolver plus the Qt adapter, compiled and run together.

    The adapter is where `argv` is shaped for the panel, and it sits outside
    the marked publish block, so a test that stops at the `Decision` cannot see
    it. A refused decision must publish no argv: the panel reads one element as
    the control-centre home, which would open a different page than the row
    asked for.
    """
    source = main_source()
    return (
        "#include <cstdio>\n"
        "#include <cstring>\n"
        "#include <string>\n"
        "#include <vector>\n"
        + _PUBLISH_STUBS + "\n"
        + marked_block(source, GUARD_BEGIN, GUARD_END) + "\n"
        + marked_block(source, PUBLISH_BEGIN, PUBLISH_END) + "\n"
        + adapter_source() + "\n"
        r'''
int main(int argc, char **argv)
{
    if (argc < 4)
        return 64;
    const bool present = std::string(argv[1]) == "present";
    const std::string requested = argv[2];
    const bool listSupplied = std::string(argv[3]) == "list";
    std::vector<std::string> reported;
    for (int i = 4; i < argc; ++i)
        reported.push_back(argv[i]);

    const canopy_settings_target::Decision decision =
        canopy_settings_target::resolve(present, requested, listSupplied,
                                        reported);
    const QVariantMap published = canopy_settings_target::toVariantMap(decision);
    const QVariant &argvValue = published.value("argv");
    std::printf("%s\n%d\n", published.value("status").text.s.c_str(),
                static_cast<int>(argvValue.list.entries.size()));
    for (const QString &entry : argvValue.list.entries)
        std::printf("%s\n", entry.s.c_str());
    return 0;
}
''')


@unittest.skipIf(default_compiler() is None, "no C++ compiler available on this host")


class CompiledResolverTests(unittest.TestCase):
    """The shipped C++ resolver, compiled from main.cpp and executed."""

    @classmethod
    def setUpClass(cls):
        compiler = default_compiler()
        assert compiler is not None
        cls.tmp = tempfile.TemporaryDirectory(prefix="canopy-settings-target-")
        source = Path(cls.tmp.name) / "settings_target_harness.cpp"
        source.write_text(_harness_source(), encoding="utf-8", newline="\n")
        cls.binary = Path(cls.tmp.name) / "settings_target_harness"
        completed = cached_build(
            [compiler, "-std=c++17", "-O0", str(source), "-o",
             str(cls.binary)],
            env=_toolchain_env(),
            label="settings target harness compile",
            run=lambda argv: run_bounded(
                argv, timeout=120, env=_toolchain_env(),
                label="settings target harness compile"))
        if completed.returncode != 0:
            raise AssertionError("harness did not compile:\n"
                                 + completed.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def resolve(self, present=True, requested="audio", reported=None,
                list_supplied=True):
        argv = [str(self.binary),
                "present" if present else "absent",
                requested,
                "list" if list_supplied else "nolist"]
        if reported:
            argv.extend(reported)
        completed = run_bounded(argv, timeout=20, env=_toolchain_env(),
                                label="settings target harness")
        self.assertEqual(completed.returncode, 0,
                         "harness failed: " + (completed.stderr or ""))
        keys = ("status", "reason", "domain", "title", "module", "argv_count",
                "argv_module", "desktop_id", "requested", "disclosure",
                "provenance")
        values = completed.stdout.rstrip("\n").split("\x1f")
        self.assertEqual(len(values), len(keys), completed.stdout)
        return dict(zip(keys, values))

    def test_known_row_is_the_page_decision(self):
        result = self.resolve(requested="audio",
                              reported=["kcm_pulseaudio"])
        require_values(self, result, (
            ("status", "module"),
            ("reason", "module-targeted"),
            ("domain", "audio"),
            ("title", "Sound"),
            ("module", "kcm_pulseaudio"),
            ("argv_count", "2"),
            ("argv_module", "kcm_pulseaudio"),
            ("desktop_id", "systemsettings.desktop"),
        ))
        self.assertEqual(result["disclosure"],
                         "System Settings opened on the Sound page.")

    def test_every_table_row_resolves_with_its_own_module(self):
        for domain, title, module, _listed, _package in python_rows():
            with self.subTest(domain=domain):
                result = self.resolve(requested=domain, reported=[module])
                self.assertEqual(result["status"], "module")
                self.assertEqual(result["argv_module"], module)
                self.assertEqual(result["title"], title)

    def test_sound_alias_resolves_the_canonical_audio_row(self):
        result = self.resolve(requested="sound", reported=["kcm_pulseaudio"])
        require_values(self, result, (("status", "module"), ("domain", "audio"), ("module", "kcm_pulseaudio")))

    def test_unknown_row_is_refused_not_home(self):
        result = self.resolve(requested="printer", reported=["kcm_pulseaudio"])
        require_values(self, result, (
            ("status", "refused"),
            ("reason", "unknown-domain"),
            ("module", "<null>"),
            ("domain", "<null>"),
            ("title", "<null>"),
            ("argv_count", "1"),
            ("argv_module", ""),
        ))
        self.assertIn("nothing was opened", result["disclosure"])

    def test_empty_token_is_refused(self):
        result = self.resolve(requested="", reported=["kcm_pulseaudio"])
        require_values(self, result, (("status", "refused"), ("argv_count", "1"), ("module", "<null>")))

    def test_padded_token_is_refused_not_repaired(self):
        for requested in (" audio", "audio ", "\taudio"):
            with self.subTest(requested=requested):
                result = self.resolve(requested=requested,
                                      reported=["kcm_pulseaudio"])
                self.assertEqual(result["status"], "refused")

    def test_no_request_is_home_not_refusal(self):
        result = self.resolve(present=False, requested="",
                              reported=["kcm_pulseaudio"])
        require_values(self, result, (
            ("status", "control-centre"),
            ("reason", "no-row-requested"),
            ("argv_count", "1"),
            ("module", "<null>"),
        ))

    def test_missing_module_list_falls_back_to_home(self):
        result = self.resolve(requested="audio", list_supplied=False)
        require_values(self, result, (
            ("status", "control-centre"),
            ("reason", "module-list-unavailable"),
            ("argv_count", "1"),
        ))

    def test_empty_module_report_falls_back_to_home(self):
        result = self.resolve(requested="audio", reported=[])
        require_values(self, result, (("status", "control-centre"), ("reason", "module-list-unavailable")))

    def test_absent_module_is_named_not_guessed(self):
        result = self.resolve(requested="power", reported=["kcm_pulseaudio"])
        require_values(self, result, (("status", "control-centre"), ("reason", "module-not-installed")))
        self.assertIn("does not provide the Power settings page",
                      result["disclosure"])

    def test_malformed_report_entries_are_filtered_before_matching(self):
        result = self.resolve(
            requested="audio",
            reported=["not_a_module", "kcm_PulseAudio", "kcm_pulseaudio"])
        require_values(self, result, (("status", "module"), ("argv_module", "kcm_pulseaudio")))


class PublicationOrderTests(unittest.TestCase):
    """The property exists, once, before anything that could read it."""

    @classmethod
    def setUpClass(cls):
        cls.source = main_source()

    def test_property_is_registered_exactly_once(self):
        self.assertEqual(self.source.count(REGISTRATION), 1)

    def test_property_is_registered_before_the_qml_root_loads(self):
        # The panel document is created after the root loads and reads the
        # map as an initial property, so registration must precede both.
        self.assertLess(find_registration(self.source), find_load(self.source))

    def test_property_is_registered_before_the_panel_is_created(self):
        self.assertLess(find_registration(self.source),
                        find_panel_creation(self.source))

    def test_registration_sits_beside_the_other_host_properties(self):
        block = marked_block(
            self.source,
            'QStringLiteral("canopySettingsTargetLauncher"), '
            '&settingsTargetLaunch);',
            'QStringLiteral("canopyFileManagerBackend"), &fileManagerBackend);')
        require_each(self, block, ("canopySettingsTarget", "resolvedSettingsTarget"))

    def test_registration_is_plain_data_not_an_instruction(self):
        block = publish_block()
        for forbidden in ("openPanel", "launchProgram", "launchControlCentre",
                          "g_spawn", "QProcess", "system(", "popen"):
            self.assertNotIn(forbidden, block)

    def test_the_value_is_a_map_with_the_resolver_shape(self):
        for key in ('"requested"', '"domain"', '"title"', '"status"',
                    '"module"', '"desktop_id"', '"argv"', '"reason"',
                    '"disclosure"', '"provenance"'):
            self.assertIn(key, adapter_source())

    def test_no_python_is_run_from_cpp(self):
        block = publish_block() + self.source[
            find_registration(self.source):find_load(self.source)]
        for forbidden in ("python", "Py_", "QProcess", "system("):
            self.assertNotIn(forbidden, block)

    def test_the_two_inputs_are_read_once_before_load(self):
        for name in ("CANOPY_SETTINGS_TARGET", "CANOPY_SETTINGS_MODULES"):
            self.assertEqual(
                len(re.findall(r'qEnvironmentVariableIsSet\(\s*"%s"\)' % name,
                               self.source)), 1)
            self.assertEqual(
                len(re.findall(r'qEnvironmentVariable\(\s*"%s"\)' % name,
                               self.source)), 1)
        self.assertLess(self.source.index("qEnvironmentVariableIsSet"),
                        find_load(self.source))


class TableParityTests(unittest.TestCase):
    """The native table is the module's table, field for field."""

    def test_row_count_matches(self):
        self.assertEqual(len(cpp_rows()), len(python_rows()))
        self.assertEqual(len(cpp_rows()), 4)

    def test_every_row_matches_the_python_table(self):
        self.assertEqual(cpp_rows(), python_rows())

    def test_constants_match_the_module(self):
        self.assertEqual(cpp_string("kProgram"),
                         settings_targets.SETTINGS_PROGRAM)
        self.assertEqual(cpp_string("kDesktopId"),
                         settings_targets.SETTINGS_DESKTOP_ID)
        self.assertEqual(cpp_string("kModuleListSource"),
                         settings_targets.MODULE_LIST_SOURCE)

    def test_status_and_reason_vocabulary_matches(self):
        source = publish_block()
        for value in (settings_targets.STATUS_MODULE,
                      settings_targets.STATUS_CONTROL_CENTRE,
                      settings_targets.STATUS_REFUSED,
                      settings_targets.REASON_MODULE_TARGETED,
                      settings_targets.REASON_MODULE_NOT_INSTALLED,
                      settings_targets.REASON_MODULE_LIST_UNAVAILABLE,
                      settings_targets.REASON_UNKNOWN_DOMAIN,
                      settings_targets.REASON_INVALID_MODULE_ID):
            self.assertIn('"%s"' % value, source)

    def test_refused_decision_never_sets_a_module_or_argument(self):
        block = publish_block()
        body = block[block.index("static inline Decision refused("):
                     block.index("static inline Decision home(")]
        forbid_each(self, body, ("hasModule", "hasArgument", "kProgram"))

    def test_table_parity_is_not_self_referential(self):
        # The Python side is read from the module, never restated in this test.
        tree = ast.parse(
            Path(settings_targets.__file__).read_text(encoding="utf-8"))
        assignment = [
            node for node in tree.body
            if isinstance(node, (ast.Assign, ast.AnnAssign))
            and any(getattr(target, "id", "") == "DOMAIN_TARGETS"
                    for target in (
                        node.targets if isinstance(node, ast.Assign)
                        else [node.target]))
        ]
        self.assertEqual(len(assignment), 1)
        value = assignment[0].value
        if isinstance(value, ast.Call) and value.args:
            value = value.args[0]
        keys = [key.value for key in value.keys]
        self.assertEqual(keys, [row[0] for row in cpp_rows()])


class PinTests(unittest.TestCase):
    """main.cpp's raw pin is the file's bytes, not a copied claim."""

    def test_pin_matches_main_cpp_byte_for_byte(self):
        source = normalized(PIN_FILE.read_text(encoding="utf-8"))
        start = source.index('"prototype/classic/main.cpp":')
        # Bound the search at the next table key, not a fixed character
        # window: the pin's comment block grows with every honest refresh and
        # a byte window would start reading past the digest it is looking for.
        next_key = re.search(r'\n    "[^"]+":', source[start + 1:])
        end = start + 1 + next_key.start() if next_key else len(source)
        digest = re.search(r'"([0-9a-f]{64})"', source[start:end])
        self.assertIsNotNone(digest, "no main.cpp digest in MERGED_SHA256")
        actual = hashlib.sha256(MAIN_CPP.read_bytes()).hexdigest()
        self.assertEqual(actual, digest.group(1))

    def test_pin_test_is_the_one_that_reads_the_whole_file(self):
        source = normalized(PIN_FILE.read_text(encoding="utf-8"))
        require_each(self, source, ("read_bytes()", "MERGED_SHA256"))


class NegativeControlTests(unittest.TestCase):
    """Remove the producer and these gates must fail, not pass vacuously."""

    def test_removing_the_registration_is_detected(self):
        source = main_source().replace(REGISTRATION, "/* removed */")
        with self.assertRaises(AssertionError):
            find_registration(source)

    def test_removing_the_registration_moves_it_past_the_panel(self):
        # Behavioural control: rename the published name and the detector no
        # longer finds the registration the panel's binding reads.
        source = main_source().replace(
            'QStringLiteral("canopySettingsTarget"), resolvedSettingsTarget);',
            'QStringLiteral("canopySettingsTargetMoved"), '
            'resolvedSettingsTarget);')
        with self.assertRaises(AssertionError):
            find_registration(source)

    def test_a_mutated_table_row_fails_parity(self):
        mutated = publish_block().replace('"kcm_pulseaudio"', '"kcm_audio"', 1)
        with self.assertRaises(AssertionError):
            cpp_rows_from(mutated)


def cpp_rows_from(block: str):
    table = block[block.index("kRows[]"):
                  block.index("static const int kRowCount")]
    pattern = re.compile(
        r'\{\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,'
        r'\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\}')
    rows = [tuple(match.groups()) for match in pattern.finditer(table)]
    if rows != python_rows():
        raise AssertionError("table diverged from settings_targets")
    return rows


def run_node(script: str):
    if NODE is None:
        raise unittest.SkipTest("node is not installed")
    scratch = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    handle = tempfile.NamedTemporaryFile(
        mode="w", suffix=".js", prefix="canopy_settings_publish_",
        dir=str(scratch), delete=False, encoding="utf-8")
    try:
        handle.write('"use strict";\nvar out;\n' + script
                     + "\nprocess.stdout.write(JSON.stringify(out));\n")
        handle.close()
        completed = run_bounded([NODE, handle.name], timeout=120,
                                 cwd=str(ROOT), label="settings publish")
    finally:
        Path(handle.name).unlink(missing_ok=True)
    if completed.returncode != 0:
        raise AssertionError("node harness failed: " + completed.stderr)
    return json.loads(completed.stdout)


@unittest.skipIf(NODE is None, "node is not installed: behaviour not run")
class PanelBehaviourTests(unittest.TestCase):
    """The value the publisher emits is read by the shipped panel functions."""

    @classmethod
    def setUpClass(cls):
        source = normalized(PANEL.read_text(encoding="utf-8"))
        cls.entry = function_block(source, "settingsEntryAvailable")
        cls.state = function_block(source, "settingsTargetState")
        cls.label = function_block(source, "settingsPageLabel")
        cls.open = function_block(source, "openSystemSettings")

    def run_panel(self, target):
        script = """
var settingsTarget = %s;
var settingsProgram = "systemsettings";
var settingsModuleMaxChars = 60;
var selectionMessage = "";
var calls = [];
var failures = [];
// Tripwire: ADR-0007 deleted the unemitted signal; a recorded entry fails.
function settingsLaunchFailed(key) { failures.push(key); }
var canopySettingsTargetLauncher = {
    launchProgram: function (program, args) {
        calls.push({slot: "launchProgram", program: program, arguments: args});
        return true;
    },
    launchControlCentre: function () {
        calls.push({slot: "launchControlCentre"});
        return true;
    }
};
%s

%s

%s

%s

openSystemSettings();
out = {calls: calls, failures: failures, message: selectionMessage,
       state: settingsTargetState()};
""" % (json.dumps(target), self.entry, self.state, self.label, self.open)
        return run_node(script)

    def test_refused_value_is_invalid_and_launches_nothing(self):
        result = self.run_panel({
            "status": "refused", "reason": "unknown-domain",
            "argv": [], "module": None, "title": None, "domain": None,
        })
        self.assertEqual(result["state"], "invalid")
        self.assertEqual(result["calls"], [])
        self.assertEqual(result["failures"], [])
        self.assertIn("nothing was opened", result["message"])

    def test_page_value_launches_the_module(self):
        result = self.run_panel({
            "status": "module", "reason": "module-targeted",
            "argv": ["systemsettings", "kcm_pulseaudio"],
            "module": "kcm_pulseaudio", "title": "Sound", "domain": "audio",
        })
        self.assertEqual(result["state"], "page")
        self.assertEqual(result["calls"], [{
            "slot": "launchProgram", "program": "systemsettings",
            "arguments": ["kcm_pulseaudio"]}])

    def test_home_value_launches_the_control_centre_only(self):
        result = self.run_panel({
            "status": "control-centre", "reason": "module-not-installed",
            "argv": ["systemsettings"], "module": None, "title": "Sound",
            "domain": "audio",
        })
        self.assertEqual(result["state"], "home")
        self.assertEqual(result["calls"], [{"slot": "launchControlCentre"}])


def settings_target_state(argv):
    """The shipped `settingsTargetState`, given an argv the producer emitted."""
    source = normalized(PANEL.read_text(encoding="utf-8"))
    script = """
var settingsTarget = {argv: %s, status: "refused"};
var settingsProgram = "systemsettings";
var settingsModuleMaxChars = 60;
%s
out = {state: settingsTargetState()};
""" % (json.dumps(argv), function_block(source, "settingsTargetState"))
    return run_node(script)["state"]


@unittest.skipIf(default_compiler() is None, "no C++ compiler available on this host")
class PublishedArgvTests(unittest.TestCase):
    """The argv the panel reads, taken from the shipped mapper, not a copy of it.

    `toVariantMap` is the only place this `argv` is shaped, and the panel's
    routing reads that one field: two elements mean a page, one means the
    control-centre home, none means "this target could not be read, launch
    nothing". A refused row that published the program alone was therefore
    read as a home request -- the panel opened System Settings at its home page
    and said so, for a row whose page does not exist.
    """

    @classmethod
    def setUpClass(cls):
        compiler = default_compiler()
        assert compiler is not None
        cls.tmp = tempfile.TemporaryDirectory(prefix="canopy-settings-argv-")
        source = Path(cls.tmp.name) / "settings_argv_harness.cpp"
        source.write_text(_publish_harness_source(), encoding="utf-8",
                          newline="\n")
        cls.binary = Path(cls.tmp.name) / "settings_argv_harness"
        completed = cached_build(
            [compiler, "-std=c++17", "-O0", str(source), "-o",
             str(cls.binary)],
            env=_toolchain_env(),
            label="settings argv harness compile",
            run=lambda argv: run_bounded(
                argv, timeout=120, env=_toolchain_env(),
                label="settings argv harness compile"))
        if completed.returncode != 0:
            raise AssertionError("harness did not compile:\n"
                                 + completed.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def published(self, present=True, requested="audio", reported=None,
                  list_supplied=True):
        """(status, argv) as the mapper emits them for one resolution."""
        argv = [str(self.binary),
                "present" if present else "absent",
                requested,
                "list" if list_supplied else "nolist"]
        if reported:
            argv.extend(reported)
        completed = run_bounded(argv, timeout=20, env=_toolchain_env(),
                                label="settings argv harness")
        self.assertEqual(completed.returncode, 0,
                         "harness failed: " + (completed.stderr or ""))
        values = completed.stdout.split("\n")
        return values[0], [entry for entry in values[2:] if entry]

    def test_a_refused_row_publishes_no_argv(self):
        # Empty, padded and unknown tokens are all refusals in the resolver;
        # Python's refused target carries `argv=()`, and only an empty list
        # reaches the panel as `invalid`.
        for requested in ("printer", "", " audio", "sound "):
            with self.subTest(requested=requested):
                status, argv = self.published(
                    requested=requested, reported=["kcm_pulseaudio"])
                self.assertEqual(status, "refused")
                self.assertEqual(argv, [],
                                 "a refused row published an argv the panel "
                                 "reads as a launch request")
                if NODE is not None:
                    self.assertEqual(settings_target_state(argv), "invalid")

    def test_a_home_row_still_publishes_the_program_alone(self):
        status, argv = self.published(requested="audio", reported=["kcm_other"])
        self.assertEqual(status, "control-centre")
        self.assertEqual(argv, ["systemsettings"])
        if NODE is not None:
            self.assertEqual(settings_target_state(argv), "home")

    def test_a_page_row_still_publishes_program_and_module(self):
        status, argv = self.published(requested="audio",
                                      reported=["kcm_pulseaudio"])
        self.assertEqual(status, "module")
        self.assertEqual(argv, ["systemsettings", "kcm_pulseaudio"])
        if NODE is not None:
            self.assertEqual(settings_target_state(argv), "page")


@unittest.skipIf(NODE is None, "node is not installed: behaviour not run")
class DoubleOpenTests(unittest.TestCase):
    """Publishing adds no opener; two existing openers still open once."""

    @classmethod
    def setUpClass(cls):
        source = normalized(PANEL.read_text(encoding="utf-8"))
        cls.open_panel = function_block(source, "openPanel")

    def test_open_panel_is_idempotent(self):
        # `opened` is set by claimOverlayFocus() (SettingsPanel.qml:565); the
        # stub reproduces exactly that documented effect so the shipped guard
        # in openPanel() is what decides the second call.
        script = """
var opened = false;
var claims = 0;
var refreshes = 0;
var hostRefreshes = 0;
var selectionMessage = "";
function refreshStore() { refreshes += 1; }
function refreshHostStatus() { hostRefreshes += 1; }
var settingsPanel = {
    claimOverlayFocus: function () { claims += 1; opened = true; }
};
%s
openPanel();
openPanel();
out = {claims: claims, refreshes: refreshes, hostRefreshes: hostRefreshes,
       opened: opened};
""" % self.open_panel
        result = run_node(script)
        require_values(self, result,
                       (("claims", 1), ("refreshes", 1),
                        ("hostRefreshes", 1)))
        self.assertTrue(result["opened"])

    def test_the_bridge_still_has_exactly_one_open_call(self):
        source = main_source()
        start = source.index("class SettingsDockLaunchBridge")
        end = source.index("class TerminalDockLaunchBridge")
        bridge = source[start:end]
        self.assertEqual(bridge.count('"openPanel"'), 1)
        self.assertEqual(bridge.count("openPanel()"), 0)

    def test_publishing_registers_no_second_opener(self):
        block = publish_block()
        forbid_each(self, block, ("SettingsDockLaunchBridge", "openPanel"))


if __name__ == "__main__":
    unittest.main()
