"""The one allowlisted argv path into a program, and the dock path it leaves alone.

``#1029`` proved the gap: ``settings_targets.py`` resolves a row to
``systemsettings <module>``, while the compiled launcher took one exact dock
label and called ``g_app_info_launch(info, nullptr, ...)`` -- no file list, no
argument. ``SystemAppLauncher::candidatesFor("Settings")`` holds no
``systemsettings.desktop`` either, so the resolver had no executor at all.

``prototype/classic/main.cpp`` now carries exactly one argv-shaped entry,
``SettingsTargetLaunch::launchProgram(program, arguments)``:

* the program must be the single entry in a source allowlist --
  ``systemsettings``. A second program is a source change, not a config entry:
  nothing in the guard reads an environment variable, config file, QML value or
  command-line option;
* at most one argument, which must match the resolver's own module id rule
  (``kcm_`` plus 1..60 lowercase/underscore/digit characters), with no space, no
  shell metacharacter and no path separator. Refused, never quoted or trimmed;
* the control centre home is the same program with zero arguments, reached
  through its own slot so no argument can be attached to it;
* the launch is ``g_spawn_async`` over an explicit NULL-terminated argv vector.
  A desktop file cannot express this argv: the only payload ``GAppInfo``
  accepts is a ``GFile`` list, and GIO renders each element as a path or URI
  (``expand_application_parameters`` in ``gio/gdesktopappinfo.c`` defaults to
  ``%f`` when ``Exec`` has no field code). ``systemsettings.desktop`` ships
  ``Exec=systemsettings``, so a file would arrive as a path, not as the bare
  module token. The dock-label path is untouched and still uses
  ``g_app_info_launch``.

What this file proves and what it does not
------------------------------------------

Two layers, deliberately:

* source contracts (always run): the allowlist is one program, the guard is
  reached before the spawn, ``main.cpp`` starts no process of its own beyond
  the one bounded probe reader, and the dock-label path is byte-for-byte the
  same shape as before;
* behaviour (runs when a C++17 compiler is present): the guard block between
  ``BEGIN/END CANOPY_SETTINGS_LAUNCH_ARGV_GUARD`` is extracted from the real
  ``main.cpp``, compiled on its own and executed. Those tests exercise the real
  ``decide()``, not a Python reimplementation of it.

Neither layer starts ``systemsettings``: the harness only compiles the decision
function. Nothing here proves a control centre window opened, and no test claims
it did. On a host without a compiler the behavioural class skips and says so.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    from tests.test_c100_subprocess_bounds import run_bounded
    from tests.compiled_probe_cache import cached_build
except ImportError:  # discovery with tests/ itself on the path
    from test_c100_subprocess_bounds import run_bounded
    from compiled_probe_cache import cached_build

from canopy_features.system import settings_targets

try:
    from tests.qt_toolchain_support import default_compiler
except ImportError:
    from qt_toolchain_support import default_compiler


ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "prototype" / "classic" / "main.cpp"
SYSTEM_LAUNCHER = ROOT / "prototype" / "classic" / "SystemAppLauncher.cpp"

GUARD_BEGIN = "// BEGIN CANOPY_SETTINGS_LAUNCH_ARGV_GUARD"
GUARD_END = "// END CANOPY_SETTINGS_LAUNCH_ARGV_GUARD"
CLASS_START = "class SettingsTargetLaunch final : public QObject"

# The Settings row in candidatesFor(), as shipped before this change.
SETTINGS_CANDIDATES = (
    "cinnamon-settings.desktop",
    "org.gnome.Settings.desktop",
    "xfce4-settings-manager.desktop",
)

# decide() results, mirrored here as names so a failure reads clearly.
ACCEPTED = 0
PROGRAM_NOT_ALLOWED = 1
TOO_MANY_ARGUMENTS = 2
ARGUMENT_EMPTY = 3
ARGUMENT_TOO_LONG = 4
SPACE_OR_PATH_SEPARATOR = 5
SHELL_METACHARACTER = 6
NOT_A_MODULE_ID = 7


def _source():
    return MAIN.read_text(encoding="utf-8")


def _strip_comment(line):
    """Drop a ``//`` comment that is not inside a string literal."""
    in_string = False
    index = 0
    while index < len(line):
        char = line[index]
        if in_string:
            if char == "\\":
                index += 2
                continue
            if char == '"':
                in_string = False
        else:
            if char == '"':
                in_string = True
            elif char == "/" and line[index + 1:index + 2] == "/":
                return line[:index]
        index += 1
    return line


def _code():
    """main.cpp with comments removed: prose may name what code must not do."""
    return "\n".join(
        stripped for stripped in (_strip_comment(line)
                                  for line in _source().splitlines())
        if stripped.strip()
    )


def _guard_block():
    text = _source()
    start = text.index(GUARD_BEGIN)
    end = text.index(GUARD_END)
    return text[start:end]


def _entry_class():
    text = _source()
    start = text.index(CLASS_START)
    end = text.index("\n};", start)
    return text[start:end]


def _function_body(code, signature):
    """The brace-matched body of one function, from its ``{`` to its ``}``."""
    start = code.index(signature)
    open_at = code.index("{", start)
    depth = 0
    for index in range(open_at, len(code)):
        char = code[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return code[open_at:index + 1]
    raise AssertionError("unbalanced block: " + signature)


def _compile_harness(directory, compiler):
    """Compile the real guard block with a tiny main(); return the executable."""
    harness = (
        "#include <cstring>\n"
        "#include <string>\n"
        "#include <vector>\n"
        "#include <cstdio>\n"
        + _guard_block()
        + "\n"
        "int main(int argc, char **argv) {\n"
        "    if (argc < 2) return 64;\n"
        "    std::vector<std::string> arguments;\n"
        "    for (int i = 2; i < argc; ++i) arguments.push_back(argv[i]);\n"
        '    std::printf("%d\\n", canopy_settings_argv::decide(argv[1],\n'
        "                                                    arguments));\n"
        "    return 0;\n"
        "}\n"
    )
    source = Path(directory) / "settings_argv_guard_harness.cpp"
    source.write_text(harness, encoding="utf-8", newline="\n")
    binary = Path(directory) / "settings_argv_guard_harness"
    completed = cached_build(
        [compiler, "-std=c++17", "-Wall", "-Wextra", "-O0",
         str(source), "-o", str(binary)],
        label="settings argv guard compile",
        run=lambda argv: run_bounded(
            argv, timeout=120, label="settings argv guard compile"))
    if completed.returncode != 0:
        raise AssertionError(
            "CANOPY_SETTINGS_ARGV_COMPILE_BLOCKED: the extracted guard block "
            "did not compile; stderr=" + (completed.stderr or "")[-2000:]
        )
    return binary


class AllowlistIsOneProgramBySourceTests(unittest.TestCase):
    """Source contracts: the allowlist, the entry count and its reach."""

    def test_guard_block_exists_and_is_free_of_qt(self):
        block = _guard_block()
        self.assertIn("namespace canopy_settings_argv", block)
        for forbidden in ("QString", "QStringList", "QObject", "QProcess",
                          "QVariant", "qWarning", "qInfo"):
            self.assertNotIn(forbidden, block,
                             "guard block must stay Qt-free so it can be "
                             "compiled and exercised on its own: " + forbidden)

    def test_allowlist_holds_exactly_one_program(self):
        block = _guard_block()
        table = re.search(r"kAllowedPrograms\[\]\s*=\s*\{([^}]*)\}", block)
        self.assertIsNotNone(table, "no kAllowedPrograms[] table in the guard")
        programs = re.findall(r'"([^"]*)"', table.group(1))
        self.assertEqual(programs, ["systemsettings"])
        count = re.search(r"kAllowedProgramCount\s*=\s*(\d+)", block)
        self.assertIsNotNone(count)
        self.assertEqual(int(count.group(1)), 1,
                         "one program: a second is a source change, not a count")

    def test_a_second_program_would_need_a_source_edit(self):
        block = _guard_block()
        # No configuration input can extend the allowlist.
        for forbidden in ("getenv", "qgetenv", "qEnvironmentVariable",
                          "QSettings", "qApp->arguments", "readAll",
                          "environmentVariable", "settings.value"):
            self.assertNotIn(forbidden, block,
                             "allowlist must not be configurable: " + forbidden)

    def test_one_argv_entry_and_one_argumentless_home_entry(self):
        entry = _entry_class()
        self.assertEqual(
            len(re.findall(r"bool\s+launchProgram\s*\(", entry)), 1,
            "exactly one argv-shaped entry")
        self.assertEqual(
            len(re.findall(r"bool\s+launchControlCentre\s*\(", entry)), 1,
            "exactly one control-centre home entry")

    def test_home_entry_passes_no_argument(self):
        entry = _entry_class()
        start = entry.index("launchControlCentre()")
        body = entry[start:entry.index("}", start)]
        self.assertIn('QStringLiteral("systemsettings")', body)
        self.assertIn("QStringList()", body)

    def test_entry_takes_no_dock_label(self):
        entry = _entry_class()
        self.assertNotIn("dockName", entry)
        self.assertNotIn("candidatesFor", entry)
        main = _source()
        self.assertNotIn("launchProgram(QStringLiteral(\"Settings\")", main)
        # No dock signal is wired to the argv entry.
        for connect in re.findall(r"QObject::connect\([^;]*;", main):
            self.assertNotIn("launchProgram", connect)
            self.assertNotIn("SettingsTargetLaunch", connect)

    def test_dock_label_launcher_is_unchanged(self):
        cpp = SYSTEM_LAUNCHER.read_text(encoding="utf-8")
        self.assertIn("bool SystemAppLauncher::launch(const QString &dockName) const",
                      cpp)
        self.assertIn("g_app_info_launch(\n            G_APP_INFO(info), nullptr, "
                      "nullptr, &error);", cpp)
        marker = cpp.index('QStringLiteral("Settings"), {')
        block = cpp[marker:cpp.index("}}", marker)]
        found = tuple(re.findall(r'QStringLiteral\("([^"]+\.desktop)"\)', block))
        self.assertEqual(found, SETTINGS_CANDIDATES,
                         "the Settings candidate list must not gain a desktop id")
        # No desktop id for the control centre is added anywhere in C++.
        self.assertNotIn('QStringLiteral("systemsettings.desktop")',
                         _code())

    def test_settings_dock_still_opens_the_in_process_panel(self):
        main = _source()
        self.assertIn(
            "SettingsDockLaunchBridge(\n"
            "                        settingsPanelProvider, settingsFallback,",
            main)
        self.assertIn("SLOT(activate(QString))", main)
        self.assertIn('SLOT(launch(QString))', main)

    def test_no_other_exec_surface_in_main(self):
        """The file holds one supervised child, and it may not grow another.

        Before #1104 this test said one word: no ``QProcess`` anywhere in
        ``main.cpp``, because the file started no process. #1104's subject is
        the opposite -- exactly one bounded ``canopy-status probe`` child,
        created, read under a byte cap and a hard deadline, and reaped inside
        ``readCanopyStatusDocument()``. The claim is restated at the same
        strength over the new shape rather than deleted or relaxed:

        * no detach, no shell-out and no external window tool anywhere;
        * exactly one ``QProcess`` object, the canonical stack child
          ``QProcess probe;`` (so a second child cannot be smuggled in as
          ``QProcess x;`` or ``new QProcess``);
        * every ``QProcess`` token outside that one reader is its ``#include``,
          which cannot start anything -- a second child anywhere still fails;
        * the one spawn is still the argv-vector ``g_spawn_async``; its full
          shape is pinned by ``test_the_only_spawn_is_an_argv_vector`` and by
          ``tests/test_c100_probe_consumption.py``.
        """
        code = _code()
        for forbidden in ("startDetached", "QProcess::execute", "std::system(",
                          "system(", "popen(", "_popen(", "execl(", "execv",
                          "fork(", "posix_spawn(", "xdotool ", "wmctrl ",
                          "g_spawn_command_line",
                          "g_desktop_app_info_new_from_keyfile",
                          "g_desktop_app_info_new_from_filename",
                          "ShellExecute"):
            self.assertNotIn(forbidden, code,
                             "unexpected exec surface in main.cpp: " + forbidden)
        self.assertNotIn("new QProcess", code)
        self.assertEqual(
            len(re.findall(r"\bQProcess\s+\w+\s*;", code)), 1,
            "main.cpp must declare exactly one QProcess object")
        self.assertIn("QProcess probe;", code)
        reader = _function_body(
            code, "static CanopyProbeOutcome readCanopyStatusDocument")
        self.assertIn("QProcess probe;", reader)
        outside = code.replace(reader, "")
        self.assertEqual(
            [line.strip() for line in outside.splitlines() if "QProcess" in line],
            ["#include <QProcess>"],
            "a QProcess token outside readCanopyStatusDocument(): the probe "
            "reader is the only child main.cpp may start")
        self.assertEqual(code.count("g_spawn_async("), 1,
                         "exactly one spawn call in main.cpp")
        # A shell interpreter appears only in the fixed QML script write that
        # predates this change; the new entry names none.
        entry = _entry_class() + _guard_block()
        for forbidden in ("/bin/sh", '"-c"', "sh -c"):
            self.assertNotIn(forbidden, entry)

    def test_the_only_spawn_is_an_argv_vector(self):
        code = _code()
        self.assertEqual(code.count("g_spawn_async("), 1,
                         "exactly one spawn call in main.cpp")
        spawn = code[code.index("g_spawn_async("):]
        spawn = spawn[:spawn.index("&error);") + len("&error);")]
        self.assertIn("argv.data()", spawn)
        self.assertIn("G_SPAWN_SEARCH_PATH", spawn)
        # No shell, and no command string for one to parse.
        self.assertNotIn("g_spawn_sync", code)
        self.assertNotIn("g_spawn_command_line", code)

    def test_the_guard_runs_before_the_spawn(self):
        main = _source()
        decide_at = main.index("canopy_settings_argv::decide(")
        spawn_at = main.index("g_spawn_async(")
        self.assertLess(decide_at, spawn_at,
                        "decide() must precede the spawn in the entry")
        between = main[decide_at:spawn_at]
        self.assertIn("CANOPY_SETTINGS_LAUNCH_REJECTED", between)
        self.assertIn("return false;", between)
        # The spawn is inside the same function body that decided.
        self.assertIn("const int decision = canopy_settings_argv::decide(",
                      main)
        self.assertIn("if (decision != canopy_settings_argv::kAccepted)", main)

    def test_refusal_codes_are_stable(self):
        block = _guard_block()
        for reason in ("program-not-allowlisted", "too-many-arguments",
                       "argument-empty", "argument-too-long",
                       "space-or-path-separator", "shell-metacharacter",
                       "not-a-module-id"):
            self.assertIn('"' + reason + '"', block)
        self.assertNotIn("sanitize", block)
        self.assertNotIn("sanitise", block)

    def test_guard_mirrors_the_resolver_rules(self):
        block = _guard_block()
        self.assertEqual(settings_targets.MODULE_ID_PATTERN,
                         r"^kcm_[a-z0-9_]{1,60}$")
        self.assertEqual(settings_targets.SETTINGS_PROGRAM, "systemsettings")
        self.assertIn('kModulePrefix[] = "kcm_"', block)
        self.assertIn("kMaxArguments = 1", block)
        self.assertIn("kMaxModuleChars = 60", block)

    def test_the_desktop_file_limit_is_documented_and_reasoned(self):
        main = _source()
        start = main.index("Why the dock-label GIO call is not reused")
        note = main[start:main.index(GUARD_BEGIN)]
        for marker in ("dock-label GIO call", "GFile", "field code",
                       "systemsettings.desktop", "g_spawn_async",
                       "expand_application_parameters"):
            self.assertIn(marker, note)

    def test_entry_is_reachable_and_declared_with_the_launcher(self):
        main = _source()
        self.assertIn("SettingsTargetLaunch settingsTargetLaunch(enableSystemApps);",
                      main)
        self.assertIn('QStringLiteral("canopySettingsTargetLauncher"), '
                      '&settingsTargetLaunch);', main)


@unittest.skipUnless(default_compiler(), "no C++17 compiler available on this host")
class CompiledGuardTests(unittest.TestCase):
    """Execute the real C++ decide(), extracted from main.cpp, not a mirror."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="canopy-settings-argv-")
        cls.binary = str(_compile_harness(cls.tmp.name, default_compiler()))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def decide(self, program, *arguments):
        completed = run_bounded(
            [self.binary, program, *arguments],
            timeout=10, label="settings argv decide",
        )
        self.assertEqual(completed.returncode, 0,
                         "harness failed: " + (completed.stderr or ""))
        return int(completed.stdout.strip().splitlines()[0])

    def test_allowlisted_program_opens_its_module(self):
        self.assertEqual(
            self.decide("systemsettings", "kcm_pulseaudio"), ACCEPTED)

    def test_every_resolver_module_is_accepted(self):
        for domain, entry in settings_targets.DOMAIN_TARGETS.items():
            with self.subTest(domain=domain, module=entry.module):
                self.assertEqual(
                    self.decide("systemsettings", entry.module), ACCEPTED)

    def test_control_centre_home_takes_no_argument(self):
        self.assertEqual(self.decide("systemsettings"), ACCEPTED)

    def test_control_centre_home_cannot_carry_an_empty_argument(self):
        # An empty token is still an argument: refused, not dropped.
        self.assertEqual(self.decide("systemsettings", ""), ARGUMENT_EMPTY)

    def test_second_program_is_refused(self):
        self.assertEqual(
            self.decide("kcmshell6", "kcm_pulseaudio"), PROGRAM_NOT_ALLOWED)
        self.assertEqual(
            self.decide("systemsettings6", "kcm_pulseaudio"),
            PROGRAM_NOT_ALLOWED)

    def test_a_shell_is_refused_as_a_program(self):
        self.assertEqual(
            self.decide("/bin/sh", "-c", "id"), PROGRAM_NOT_ALLOWED)
        self.assertEqual(
            self.decide("systemsettings;id", "kcm_pulseaudio"),
            PROGRAM_NOT_ALLOWED)

    def test_module_with_a_space_is_refused(self):
        self.assertEqual(
            self.decide("systemsettings", "kcm_pulse audio"),
            SPACE_OR_PATH_SEPARATOR)

    def test_shell_metacharacters_are_refused(self):
        for argument in ("kcm_pulseaudio;rm", "kcm_$(id)", "kcm_`id`",
                         "kcm_a&b", "kcm_a|b", "kcm_a>b", "kcm_a\nb"):
            with self.subTest(argument=argument):
                self.assertEqual(
                    self.decide("systemsettings", argument),
                    SHELL_METACHARACTER)

    def test_path_separators_are_refused(self):
        for argument in ("kcm_../../etc/passwd", "kcm_a/b", "kcm_a\\b"):
            with self.subTest(argument=argument):
                self.assertEqual(
                    self.decide("systemsettings", argument),
                    SPACE_OR_PATH_SEPARATOR)

    def test_three_arguments_are_refused(self):
        self.assertEqual(
            self.decide("systemsettings", "kcm_a", "kcm_b", "kcm_c"),
            TOO_MANY_ARGUMENTS)

    def test_two_arguments_are_refused_before_they_are_inspected(self):
        # Valid module ids, still refused: the count is the boundary.
        self.assertEqual(
            self.decide("systemsettings", "kcm_a", "kcm_b"),
            TOO_MANY_ARGUMENTS)

    def test_argument_without_the_kcm_prefix_is_refused(self):
        for argument in ("networkmanagement", "plasma-desktop", "kcm-", "Kcm_a"):
            with self.subTest(argument=argument):
                self.assertEqual(
                    self.decide("systemsettings", argument), NOT_A_MODULE_ID)

    def test_overlong_module_is_refused(self):
        self.assertEqual(
            self.decide("systemsettings", "kcm_" + "a" * 61),
            ARGUMENT_TOO_LONG)
        self.assertEqual(
            self.decide("systemsettings", "kcm_" + "a" * 60), ACCEPTED)

    def test_uppercase_module_is_refused(self):
        self.assertEqual(
            self.decide("systemsettings", "kcm_PulseAudio"), NOT_A_MODULE_ID)


if __name__ == "__main__":
    unittest.main()
