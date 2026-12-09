"""Source and behaviour contracts for the Classic "Open in file manager" intent.

STATIC / SYNTHETIC unless the compiled QTest is pointed at explicitly. No Qt
runtime, desktop session, file manager or Mint guest claim is made here.

Why this file exists: the Files footer used to derive availability from one
fixed GIO desktop-entry allowlist, so a Plasma 6 session with Dolphin installed
still drew "File manager unavailable" and a disabled action. These tests keep
the replacement honest:

* the probe is explicit, ordered and read-only, and names what it checked;
* the action is enabled only when a backend that can actually be started exists;
* no caller string, path, URI or shell ever reaches the launch call;
* the existing path jail and SafeUriOpen scheme gate are unchanged.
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
BACKEND_H, BACKEND_CPP, WINDOW, MAIN, CMAKE, MODEL, SAFE_URI = (
    (SOURCE / "FileManagerBackend.h").read_text(encoding="utf-8"),
    (SOURCE / "FileManagerBackend.cpp").read_text(encoding="utf-8"),
    (SOURCE / "PreviewWindow.qml").read_text(encoding="utf-8"),
    (SOURCE / "main.cpp").read_text(encoding="utf-8"),
    (SOURCE / "CMakeLists.txt").read_text(encoding="utf-8"),
    (SOURCE / "FileModel.cpp").read_text(encoding="utf-8"),
    (SOURCE / "SafeUriOpen.cpp").read_text(encoding="utf-8"),
)

# Explicit, ordered probe. Dolphin is first because it is the Plasma 6 default
# and the backend the old GIO allowlist never named; xdg-open is the generic
# last resort because it needs a directory argument.
EXPECTED_ORDER = (
    "dolphin",
    "nautilus",
    "nemo",
    "thunar",
    "caja",
    "pcmanfm-qt",
    "pcmanfm",
    "spacefm",
    "xdg-open",
)


def qml_function_body(name: str) -> str:
    """Return the balanced body of one QML function from PreviewWindow.qml."""
    start = WINDOW.index("function %s(" % name)
    opening, depth = WINDOW.index("{", start), 0
    for index in range(opening, len(WINDOW)):
        depth += {"{": 1, "}": -1}.get(WINDOW[index], 0)
        if depth == 0:
            return WINDOW[opening:index + 1]
    raise AssertionError("unbalanced body for %s" % name)


def probe_order_from_cpp(source: str = BACKEND_CPP) -> list[str]:
    """Parse the ordered candidate table out of the C++ probe."""
    table = source[source.index("static const QList<Candidate> table"):
                   source.index("return table;")]
    return re.findall(r'\{\s*QStringLiteral\("([^"]+)"\)', table)


def require_each(case, container, needles):
    """Assert every needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertIn(needle, container)


def forbid_each(case, container, needles):
    """Assert no needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertNotIn(needle, container)


class OrderedProbeTests(unittest.TestCase):
    def test_probe_order_is_explicit_and_starts_with_dolphin(self):
        self.assertEqual(tuple(probe_order_from_cpp()), EXPECTED_ORDER)
        self.assertIn("Q_OS_WIN", BACKEND_CPP)  # declared suffix handling, not guessing

    def test_probe_names_every_candidate_in_its_reason(self):
        # The reason string is the whole point of the change: it must name what
        # was checked instead of asserting an unexplained dead end.
        require_each(self, BACKEND_CPP, (
            '"No file manager backend found; probed %1 on PATH"',
            '"; %1 is present but not executable"', '"File manager backend ready: %1"',
        ))
        reason_body = BACKEND_CPP[BACKEND_CPP.index("QString FileManagerBackend::reason"):
                                  BACKEND_CPP.index("bool FileManagerBackend::open")]
        self.assertIn("orderedProgramNames()", reason_body)
        # A name-level miss only: the resolved path is never echoed back.
        forbid_each(self, reason_body, (".arg(entry.path", "canonicalFilePath"))

    def test_probe_is_read_only_and_never_searches_the_working_directory(self):
        probe_body = BACKEND_CPP[BACKEND_CPP.index("FileManagerBackend::probe()"):
                                 BACKEND_CPP.index("QString FileManagerBackend::reason")]
        for spawn in ("QProcess", "startDetached", "std::system", "popen("):
            with self.subTest(spawn=spawn):
                self.assertNotIn(spawn, probe_body)
        search = BACKEND_CPP[BACKEND_CPP.index("QStringList FileManagerBackend::searchDirectories"):
                             BACKEND_CPP.index("QStringList FileManagerBackend::fileNamesFor")]
        require_each(self, search, (
            'qEnvironmentVariable("PATH")', "!QDir::isAbsolutePath(trimmed)",
            "trimmed.isEmpty()",
        ))
        # Relative and empty PATH entries are refused, so "./dolphin" in the
        # process working directory can never be picked up.


class ExecutableRequirementTests(unittest.TestCase):
    def test_only_real_executables_count(self):
        resolve = BACKEND_CPP[BACKEND_CPP.index("QString FileManagerBackend::resolveProgram"):
                              BACKEND_CPP.index("QList<FileManagerBackend::Probe>")]
        require_each(self, resolve, (
            "info.isExecutable()", "info.isFile()", "info.isDir()",
            "*presentButNotExecutable = true", "return QString();",
        ))
        # A name that exists but cannot run is reported, never returned.


class LaunchSafetyTests(unittest.TestCase):
    def test_open_takes_no_caller_input(self):
        # The QML side may only ask the host to open; it never passes text.
        self.assertRegex(BACKEND_H, r"Q_INVOKABLE bool open\(\);")
        forbid_each(self, BACKEND_H, ("open(const QString", "open(const QUrl"))
        self.assertEqual(re.findall(r"canopyFileManagerBackend\.open\(([^)]*)\)", WINDOW), [""])

    def test_launch_uses_an_absolute_resolved_program_and_no_shell(self):
        open_body = BACKEND_CPP[BACKEND_CPP.index("bool FileManagerBackend::open()"):]
        require_each(self, open_body, (
            "QProcess::startDetached(program, arguments)",
            "resolveProgram(searchDirectories()", 'QDir::homePath()',
            "arguments.append(home.canonicalFilePath())",
        ))
        for shell in ("/bin/sh", "sh -c", "cmd.exe", "std::system", "popen(", "system("):
            with self.subTest(shell=shell):
                self.assertNotIn(shell, BACKEND_CPP)
        # Only the process's own home may be passed, and only as an argv item.
        self.assertEqual(open_body.count("arguments.append("), 1)

    def test_success_is_reported_only_after_the_os_accepts_the_spawn(self):
        open_body = BACKEND_CPP[BACKEND_CPP.index("bool FileManagerBackend::open()"):]
        started, failure, success = (
            open_body.index("const bool started = QProcess::startDetached"),
            open_body.index("CANOPY_FILE_MANAGER_LAUNCH_FAILED"),
            open_body.index("CANOPY_FILE_MANAGER_LAUNCH_REQUESTED"),
        )
        self.assertLess(started, failure)
        self.assertLess(failure, success)
        self.assertIn("return false;", open_body[failure:success])

    def test_backend_is_opt_in_with_the_existing_flag(self):
        require_each(self, MAIN, (
            "FileManagerBackend fileManagerBackend(enableSystemApps);",
            'QStringLiteral("canopyFileManagerBackend")',
        ))
        declared, used = (
            MAIN.index("FileManagerBackend fileManagerBackend(enableSystemApps);"),
            MAIN.index('QStringLiteral("canopyFileManagerBackend"), &fileManagerBackend'),
        )
        self.assertLess(declared, used)
        disabled = BACKEND_CPP[BACKEND_CPP.index("if (!m_enabled)"):]
        self.assertIn("CANOPY_FILE_MANAGER_DISABLED", disabled)


class AffordanceHonestyTests(unittest.TestCase):
    def test_action_is_enabled_by_either_real_backend(self):
        body = qml_function_body("canOpenInFileManager")
        require_each(self, body, (
            "preview.fileManagerBridgeReady === true",
            "preview.fileManagerBackendAvailable === true", "||",
        ))
        self.assertNotIn("&&", body)
        self.assertIn("enabled: preview.canOpenInFileManager()", WINDOW)

    def test_action_is_disabled_only_when_neither_backend_exists(self):
        body = qml_function_body("canOpenInFileManager")
        # Model the boolean: false only when both sources are false.
        terms = [term.strip() for term in re.findall(
            r"(preview\.fileManagerBridgeReady === true|"
            r"preview\.fileManagerBackendAvailable === true)", body)]
        self.assertEqual(terms, ["preview.fileManagerBridgeReady === true",
                                "preview.fileManagerBackendAvailable === true"])
        hostile = body.replace("||", "&&", 1)
        self.assertNotEqual(hostile, body)
        self.assertIn("&&", hostile)  # a conjunction would re-create the dead end

    def test_every_qml_call_exists_as_a_host_invokable(self):
        # A typo would only surface at runtime in a real session; pin it here.
        used = set(re.findall(r"canopyFileManagerBackend\.(\w+)\(", WINDOW))
        self.assertEqual(used, {"available", "open", "reason", "backendLabel"})
        for name in sorted(used):
            with self.subTest(method=name):
                self.assertRegex(BACKEND_H, r"Q_INVOKABLE [\w:<>]+ %s\(" % name)
        require_each(self, MAIN, ('QStringLiteral("canopyFileManagerBackend")', "FileManagerBackend.h"))

    def test_backend_availability_is_type_guarded_in_qml(self):
        for guard in ('typeof canopyFileManagerBackend !== "undefined"',
                      "canopyFileManagerBackend !== null",
                      'typeof canopyFileManagerBackend.available === "function"',
                      'typeof canopyFileManagerBackend.open === "function"',
                      'typeof canopyFileManagerBackend.reason === "function"',
                      'typeof canopyFileManagerBackend.backendLabel === "function"'):
            with self.subTest(guard=guard):
                self.assertIn(guard, WINDOW)

    def test_reason_reaches_assistive_tech_without_widening_the_footer(self):
        require_each(self, WINDOW, (
            "readonly property string fileManagerUnavailableReason:",
            "Accessible.description: preview.canOpenInFileManager()",
            '? "" : preview.fileManagerUnavailableLine',
        ))
        # The drawn footer text keeps the small-window elision budget unchanged;
        # only its words are now derived from the host's own refusal answer.

    def test_fail_closed_statuses_are_unchanged(self):
        for status in ("File manager not opened — invalid target",
                       "File manager could not be launched",
                       "Opened system file manager"):
            with self.subTest(status=status):
                self.assertIn('"' + status + '"', WINDOW)
        self.assertEqual(WINDOW.count('fileManagerStatus = "Opened system file manager"'), 1)
        # "File manager unavailable" named a cause the footer never checked
        # (missing manager, disabled launcher, absent probe) and is replaced by
        # the host-derived sentence.
        require_each(self, WINDOW, ("preview.fileManagerUnavailableLine", "return preview.feedback(status)"))
        forbid_each(self, WINDOW, (
            '"File manager unavailable"',
            '"File manager not opened — bridge unavailable"',
        ))

    def test_backend_success_text_is_composed_from_the_probe_label(self):
        self.assertIn('fileManagerStatus = "Opened " + preview.fileManagerBackendLabel', WINDOW)
        open_body = qml_function_body("openInFileManager")
        self.assertIn("canopyFileManagerBackend.open() === true", open_body)
        # A refused spawn is never reported as success.
        index_success = open_body.index('"Opened " + preview.fileManagerBackendLabel')
        index_refusal = open_body.index('"File manager could not be launched"', index_success)
        self.assertLess(index_success, index_refusal)


class UnchangedSafetyBoundaryTests(unittest.TestCase):
    def test_home_jail_is_untouched(self):
        for fragment in ("resolveUnderHome(", "canonicalFilePath()",
                         "startsWith(prefix, kCase)", 'QStringLiteral("path outside home")'):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, MODEL)

    def test_safe_uri_open_scheme_gate_is_untouched(self):
        require_each(self, SAFE_URI, (
            'QStringLiteral("http")', 'QStringLiteral("https")',
            'QStringLiteral("mailto")',
        ))
        # The new backend never validates or forwards a URI: it opens a program.
        self.assertNotIn("SafeUriOpen", BACKEND_CPP)
        self.assertNotIn("launchUri", BACKEND_H)

    def test_build_membership_is_declared(self):
        require_each(self, CMAKE, (
            "FileManagerBackend.cpp", "canopy-file-manager-backend-test",
            "tests/FileManagerBackendTest.cpp",
        ))


class CompiledProbeTests(unittest.TestCase):
    """Runs the real probe when a built QTest binary is pointed at."""

    def test_compiled_probe_covers_present_absent_and_not_executable(self):
        binary = os.environ.get("CANOPY_FILE_MANAGER_BACKEND_TEST")
        if not binary or not Path(binary).is_file():
            self.skipTest("set CANOPY_FILE_MANAGER_BACKEND_TEST to the built binary")
        with tempfile.TemporaryDirectory() as reports:
            report = Path(reports) / "qtest.txt"
            completed = run_required(
                [binary, "-o", "%s,txt" % report],
                120,
                label="FileManagerBackendTest -o qtest.txt",
                )
            output = report.read_text(encoding="utf-8", errors="replace") \
                if report.exists() else completed.stdout + completed.stderr
        self.assertEqual(completed.returncode, 0, output)
        for case in ("availableWhenBackendIsPresent",
                     "unavailableWhenNoBackendExists",
                     "presentButNotExecutableIsRefusedAndReported"):
            with self.subTest(case=case):
                self.assertIn("PASS   : FileManagerBackendTest::%s()" % case, output)
        self.assertIn("0 failed", output)


if __name__ == "__main__":
    unittest.main()
