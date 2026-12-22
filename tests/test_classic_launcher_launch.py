"""Clicking a discovered Classic launcher tile actually starts the application.

The launcher used to list real XDG applications and do nothing when one was
clicked. These tests pin the fix: one gated launch path, argv resolved as data,
a bounded visible reason for every refusal, and a launcher that closes only
after the OS accepted the spawn.

The compiled probes build the owned ``LauncherBackend`` against Qt and drive it
with fixtures in a temporary directory: a tiny copy of the probe binary stands
in for the application, writes a marker file from its own argv, and
``PATH``/``XDG_DATA_*`` point only at those fixtures. No real desktop entry is
launched, no account, network or guest VM is touched, and every spawned child
is the fixture itself.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unittest

from tests.test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]; CLASSIC = ROOT / "prototype" / "classic"; BACKEND_H = CLASSIC / "LauncherBackend.h"; BACKEND_CPP = CLASSIC / "LauncherBackend.cpp"; TERMINAL_CPP = CLASSIC / "TerminalBackend.cpp"; LAUNCHER = CLASSIC / "LauncherOverlay.qml"

HINT = "Check availability, then try again"; EMPTY_MESSAGE = "No applications found"; MAX_MESSAGE_CHARS = 96


def _toolchain():
    """Return (g++, moc, include dir, lib dir) or None when Qt is absent."""
    gpp = os.environ.get("CANOPY_QT_GPP")
    if not gpp:
        for candidate in (shutil.which("g++"), "C:/msys64/ucrt64/bin/g++.exe",
                          "/usr/bin/g++"):
            if candidate and Path(candidate).is_file():
                gpp = candidate
                break
    if not gpp or not Path(gpp).is_file():
        return None
    qmake = os.environ.get("CANOPY_QT_QMAKE")
    if not qmake:
        for candidate in (shutil.which("qmake6"),
                          "C:/msys64/ucrt64/bin/qmake6.exe", "/usr/bin/qmake6"):
            if candidate and Path(candidate).is_file():
                qmake = candidate
                break
    if not qmake:
        return None

    def query(flag):
        result = run_bounded([qmake, "-query", flag], timeout=30, text=False)
        return result.stdout.decode("utf-8", "replace").strip()

    includes, libs = query("QT_INSTALL_HEADERS"), query("QT_INSTALL_LIBS"); moc = None
    for flag in ("QT_HOST_LIBEXECS", "QT_INSTALL_LIBEXECS",
                 "QT_HOST_BINS", "QT_INSTALL_BINS"):
        candidate = Path(query(flag)) / ("moc.exe" if os.name == "nt" else "moc")
        if candidate.is_file():
            moc = candidate
            break
    if not includes or not libs or moc is None:
        return None
    if not Path(includes).is_dir() or not Path(libs).is_dir():
        return None
    return gpp, str(moc), includes, libs


BACKEND_PROBE = r'''
#include "LauncherBackend.h"

#include <QCoreApplication>
#include <QFile>
#include <QList>
#include <QStringList>

#include <cstdio>

static void out(const QString &line)
{
    const QByteArray utf8 = line.toUtf8();
    std::fwrite(utf8.constData(), 1, size_t(utf8.size()), stdout);
    std::fputc('\n', stdout);
}

static LauncherBackend *g_backend = nullptr;
static QString g_appId;
static bool g_duplicate = false;
static int g_nested = -1;
static QString g_nestedReason;

// Reentrant second click: the signal is emitted while launching() is true.
static void onStateChanged()
{
    if (!g_duplicate || g_backend == nullptr || g_nested >= 0)
        return;
    if (!g_backend->launching())
        return;
    g_nestedReason = g_backend->resolve(g_appId).reason;
    g_nested = g_backend->launch(g_appId) ? 1 : 0;
}

static void printDecision(const LauncherBackend::LaunchDecision &decision)
{
    out(QStringLiteral("ALLOWED %1").arg(decision.allowed ? 1 : 0));
    out(QStringLiteral("REASON ") + decision.reason);
    out(QStringLiteral("MESSAGE ") + decision.message);
    out(QStringLiteral("PROGRAM ") + decision.program);
    for (const QString &argument : decision.arguments)
        out(QStringLiteral("ARG ") + argument);
}

int main(int argc, char **argv)
{
    QCoreApplication app(argc, argv);
    if (argc < 2)
        return 2;

    // Fixture application: write the argv it really received, one line of
    // 0x1f-joined tokens. This is the only thing the probes ever spawn.
    if (QString::fromLocal8Bit(argv[1]) == QStringLiteral("--touch")) {
        if (argc < 3)
            return 2;
        QFile marker(QString::fromLocal8Bit(argv[2]));
        if (!marker.open(QIODevice::WriteOnly | QIODevice::Append))
            return 3;
        QStringList tokens;
        for (int i = 3; i < argc; ++i)
            tokens.append(QString::fromLocal8Bit(argv[i]));
        marker.write(tokens.join(QLatin1Char('\x1f')).toUtf8());
        marker.write("\n");
        marker.close();
        return 0;
    }

    const QString mode = QString::fromLocal8Bit(argv[1]);
    if (mode == QStringLiteral("classify")) {
        // The terminal table is checked against the real backend: every name
        // TerminalBackend probes must be refused as needing a terminal.
        for (int i = 2; i < argc; ++i) {
            LauncherBackend::LaunchIntent intent;
            intent.program = QString::fromLocal8Bit(argv[i]);
            const LauncherBackend::LaunchDecision decision =
                LauncherBackend::evaluate(intent, true, QStringList());
            out(QStringLiteral("CLASSIFY ") + intent.program + QLatin1Char(' ')
                + decision.reason);
        }
        out(QStringLiteral("PROBE_OK"));
        return 0;
    }
    if (argc < 3)
        return 2;

    const QString appsDir = QString::fromLocal8Bit(argv[2]);
    const QString appId = argc > 3 ? QString::fromLocal8Bit(argv[3]) : QString();
    LauncherBackend backend;
    backend.setLaunchEnabled(qEnvironmentVariable("CANOPY_PROBE_ENABLED") != "0");
    backend.refresh(QStringList{appsDir});

    if (mode == QStringLiteral("resolve")) {
        printDecision(backend.resolve(appId));
        out(QStringLiteral("PROBE_OK"));
        return 0;
    }
    if (mode == QStringLiteral("launch")) {
        g_backend = &backend;
        g_appId = appId;
        g_duplicate = qEnvironmentVariable("CANOPY_PROBE_DUPLICATE") == "1";
        if (g_duplicate) {
            QObject::connect(&backend, &LauncherBackend::launchStateChanged,
                             &onStateChanged);
        }
        const bool started = backend.launch(appId);
        out(QStringLiteral("RESULT %1").arg(started ? 1 : 0));
        out(QStringLiteral("MESSAGE ") + backend.launchMessage());
        out(QStringLiteral("LAUNCHING %1").arg(backend.launching() ? 1 : 0));
        if (g_nested >= 0) {
            out(QStringLiteral("NESTED %1").arg(g_nested));
            out(QStringLiteral("NESTED_REASON ") + g_nestedReason);
        }
        out(QStringLiteral("PROBE_OK"));
        return 0;
    }
    return 2;
}
'''

QML_PROBE = r'''
#include "LauncherBackend.h"

#include <QGuiApplication>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQmlExpression>
#include <QQmlProperty>
#include <QQuickItem>
#include <QQuickView>
#include <QVariantMap>
#include <QtQml/qqml.h>

#include <cstdio>

static void out(const QString &line)
{
    const QByteArray utf8 = line.toUtf8();
    std::fwrite(utf8.constData(), 1, size_t(utf8.size()), stdout);
    std::fputc('\n', stdout);
}

static void collect(QQuickItem *root, const QString &name,
                    QList<QQuickItem *> *found)
{
    for (QQuickItem *child : root->childItems()) {
        if (child->objectName() == name)
            found->append(child);
        collect(child, name, found);
    }
}

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 2)
        return 2;
    qmlRegisterType<LauncherBackend>("Canopy.Classic", 1, 0, "LauncherBackend");

    QQuickView view;
    view.engine()->rootContext()->setContextProperty(
        QStringLiteral("canopySystemLaunchEnabled"), true);
    view.engine()->rootContext()->setContextProperty(
        QStringLiteral("canopyStatusAnnouncer"),
        QVariantMap{{QStringLiteral("nativeAnnounceAvailable"), true}});
    // The compiled host always registers this bridge. An inactive map is the
    // same host marker QML sees before any --launcher-catalog snapshot, so
    // discovery runs instead of the fixed fixture.
    view.engine()->rootContext()->setContextProperty(
        QStringLiteral("canopyLauncherCatalog"),
        QVariantMap{{QStringLiteral("active"), false}});
    view.setResizeMode(QQuickView::SizeRootObjectToView);
    view.resize(1200, 750);
    view.setSource(QUrl::fromLocalFile(QString::fromLocal8Bit(argv[1])));
    if (view.status() != QQuickView::Ready) {
        for (const QQmlError &error : view.errors())
            out(QStringLiteral("QML_ERROR ") + error.toString());
        return 2;
    }
    view.show();
    QObject *launcher = view.rootObject();
    QMetaObject::invokeMethod(launcher, "openLauncher", Qt::DirectConnection);
    QCoreApplication::processEvents();

    auto readString = [launcher](const char *name) {
        return QQmlProperty(launcher, QString::fromLatin1(name)).read().toString();
    };
    auto readInt = [launcher](const char *name) {
        return QQmlProperty(launcher, QString::fromLatin1(name)).read().toInt();
    };
    auto readBool = [launcher](const char *name) {
        return QQmlProperty(launcher, QString::fromLatin1(name)).read().toBool();
    };
    auto evaluate = [launcher](const QString &code) {
        QQmlExpression expression(qmlContext(launcher), launcher, code);
        const QVariant value = expression.evaluate();
        if (expression.hasError())
            out(QStringLiteral("QML_EXPRESSION_ERROR ")
                + expression.error().toString());
        return value;
    };

    out(QStringLiteral("DISCOVERY_ACTIVE %1").arg(readBool("discoveryActive") ? 1 : 0));
    out(QStringLiteral("CATALOG_COUNT %1").arg(readInt("catalogCount")));
    out(QStringLiteral("STATUS_BEFORE ") + readString("visibleStatus"));

    if (argc > 2 && QString::fromLocal8Bit(argv[2]) != QStringLiteral("-"))
        out(QStringLiteral("CLICK %1").arg(evaluate(
            QStringLiteral("chooseAt(%1)").arg(QString::fromLocal8Bit(argv[2])))
            .toBool() ? 1 : 0));
    QCoreApplication::processEvents();

    out(QStringLiteral("OPENED %1").arg(readBool("opened") ? 1 : 0));
    out(QStringLiteral("STATUS ") + readString("visibleStatus"));
    QList<QQuickItem *> tiles;
    QList<QQuickItem *> surfaces;
    if (auto *item = qobject_cast<QQuickItem *>(launcher)) {
        collect(item, QStringLiteral("canopyLauncherAppButton"), &tiles);
        collect(item, QStringLiteral("canopyLauncherGridSurface"), &surfaces);
    }
    out(QStringLiteral("TILES %1").arg(tiles.size()));
    out(QStringLiteral("SURFACE_VISIBLE %1").arg(
        !surfaces.isEmpty() && surfaces.first()->property("visible").toBool()
            ? 1 : 0));
    out(QStringLiteral("QML_PROBE_OK"));
    return 0;
}
'''


def _run_retry(command, **kwargs):
    """Run a compiler helper, retrying the same command on a silent failure.

    Every attempt uses the tree-killing bound: a hung compiler or moc cannot
    leave grandchildren holding the pipes after a bare stdlib timeout.
    """
    kwargs.pop("stdout", None); kwargs.pop("stderr", None)
    kwargs.pop("check", None)
    timeout = kwargs.pop("timeout", 300)
    text_mode = kwargs.pop("text", False)

    def attempt():
        result = run_bounded(command, timeout=timeout, text=text_mode, **kwargs)
        result.stdout = result.stdout + result.stderr
        return result

    result = attempt()
    for _ in range(2):
        if result.returncode == 0:
            break
        time.sleep(2); result = attempt()
    return result


def desktop_text(title, exec_line, *extra):
    lines = ["[Desktop Entry]", "Type=Application", "Name=" + title,
             "Exec=" + exec_line]
    lines.extend(extra)
    return "\n".join(lines) + "\n"


def posix(path) -> str:
    """Forward-slash form for a desktop Exec line.

    A backslash inside a quoted Exec token is an escape character, so a native
    Windows path would either be reinterpreted or make the entry malformed.
    Qt and Windows both accept forward slashes, and the surface under test is
    the parser plus the argv, not the separator.
    """
    return str(path).replace("\\", "/")


def write_entry(directory: Path, filename: str, text: str) -> Path:
    path = directory / filename; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text, encoding="utf-8")
    return path


def parse_lines(output: str):
    values, repeated = {}, {}
    for line in output.splitlines():
        key, _, rest = line.partition(" ")
        if key in ("ALLOWED", "REASON", "MESSAGE", "PROGRAM", "RESULT",
                   "LAUNCHING", "NESTED", "NESTED_REASON", "CLASSIFY",
                   "DISCOVERY_ACTIVE", "CATALOG_COUNT", "STATUS_BEFORE",
                   "CLICK", "OPENED", "STATUS", "TILES", "SURFACE_VISIBLE"):
            if line.startswith("CLASSIFY "):
                name, _, reason = rest.partition(" "); repeated.setdefault("CLASSIFY", {})[name] = reason
                continue
            values[key] = rest
    return values, repeated


@unittest.skipUnless(_toolchain(), "Qt 6 C++ toolchain not available")
class ClassicLauncherLaunchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        gpp, moc, includes, libs = _toolchain(); cls.gpp, cls.moc, cls.includes, cls.libs = gpp, moc, includes, libs; cls.work = tempfile.TemporaryDirectory(prefix="canopy-launcher-launch-"); work = Path(cls.work.name); tool_env = os.environ.copy()
        # cc1plus and the Qt DLLs resolve from the toolchain's own bin dir, so
        # it must lead PATH even when the caller found g++ by absolute path.
        tool_env["PATH"] = os.pathsep.join(
            filter(None, [str(Path(gpp).parent), str(Path(libs).parent / "bin"),
                          tool_env.get("PATH", "")]))
        include_args = ["-I" + includes, "-I" + str(CLASSIC)]
        for module in ("QtCore", "QtGui", "QtQml", "QtQuick", "QtQmlModels"):
            module_dir = Path(includes) / module
            if module_dir.is_dir():
                include_args.append("-I" + str(module_dir))
        moc_source = work / "moc_LauncherBackend.cpp"
        moc_run = _run_retry(
            [moc, str(BACKEND_H), "-o", str(moc_source), *include_args],
            env=tool_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=120, check=False)
        if moc_run.returncode != 0:
            raise RuntimeError(
                "moc failed rc=%d:\n%s" %
                (moc_run.returncode,
                 moc_run.stdout.decode("utf-8", "replace")[-4000:]))

        def compile_probe(name, text):
            source = work / (name + ".cpp"); source.write_text(text, encoding="utf-8"); binary = work / (name + (".exe" if os.name == "nt" else ""))
            command = [gpp, "-std=c++17", "-fPIC", *include_args,
                       str(source), str(BACKEND_CPP), str(moc_source),
                       "-L" + libs, "-lQt6Quick", "-lQt6Qml", "-lQt6Gui",
                       "-lQt6Core", "-o", str(binary)]
            built = _run_retry(command, cwd=str(work),
                               stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=300,
                               check=False)
            if built.returncode != 0:
                raise RuntimeError(
                    "%s compile failed rc=%d:\n%s" %
                    (name, built.returncode,
                     built.stdout.decode("utf-8", "replace")[-6000:]))
            return str(binary)

        cls.backend_probe = compile_probe("launcher_launch_probe", BACKEND_PROBE); cls.qml_probe = compile_probe("launcher_launch_qml_probe", QML_PROBE)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="canopy-launch-fixture-"); self.base = Path(self.tmp.name); self.home = self.base / "data-home"; self.home.mkdir(); self.apps = self.base / "applications"; self.apps.mkdir()
        # The trusted prefix the fixture application lives in.
        self.bin = self.base / "bin"; self.bin.mkdir(); self.fixture = self.install_fixture(); self.marker = self.base / "marker.txt"

    def tearDown(self):
        # QProcess::startDetached leaves the fixture child alive briefly after
        # it wrote the marker. Windows keeps the copied executable mapped until
        # that child exits, so rmtree can hit WinError 5 on the .exe even though
        # every assertion already passed. Retry the deletion for a bounded
        # window while the child releases the image; a still-locked executable
        # after the deadline remains a real failure.
        deadline = time.monotonic() + 10.0
        while True:
            try:
                self.tmp.cleanup()
                return
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)

    def install_fixture(self) -> Path:
        name = "canopy-launch-fixture" + (".exe" if os.name == "nt" else ""); target = self.bin / name; shutil.copy2(self.backend_probe, target)
        if os.name != "nt":
            target.chmod(0o755)
        return target

    def environment(self, prefixes=(), **extra):
        env = os.environ.copy(); env["QT_QPA_PLATFORM"] = "offscreen"; env["QT_QUICK_CONTROLS_STYLE"] = "Basic"; env["QT_FORCE_STDERR_LOGGING"] = "1"; env["XDG_DATA_HOME"] = str(self.home); env["XDG_DATA_DIRS"] = str(self.base / "empty-data-dirs")
        entries = [str(Path(self.gpp).parent),
                   str(Path(self.libs).parent / "bin")]
        entries.extend(str(prefix) for prefix in (self.bin, *prefixes)); entries.append(env.get("PATH", "")); env["PATH"] = os.pathsep.join(entry for entry in entries if entry); env.update(extra)
        return env

    def run_backend(self, mode, arguments, **extra):
        env = self.environment(**extra)
        result = run_bounded(
            [self.backend_probe, mode, *map(str, arguments)],
            env=env, cwd=str(self.base), timeout=120, text=False)
        output = (result.stdout + result.stderr).decode("utf-8", "replace"); self.assertEqual(result.returncode, 0, output[-4000:]); self.assertIn("PROBE_OK", output, output[-4000:]); values, repeated = parse_lines(output); values["_raw"] = output
        return values, repeated

    def resolve(self, exec_line, *extra, app_id="app.desktop", title="App",
                **environment):
        write_entry(self.apps, app_id, desktop_text(title, exec_line, *extra))
        values, _ = self.run_backend("resolve", [self.apps, app_id],
                                     **environment)
        return values

    def launch(self, exec_line, *extra, app_id="app.desktop", title="App",
               **environment):
        write_entry(self.apps, app_id, desktop_text(title, exec_line, *extra))
        values, _ = self.run_backend("launch", [self.apps, app_id],
                                     **environment)
        return values

    def wait_marker(self, timeout=15.0) -> bytes:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.marker.exists():
                data = self.marker.read_bytes()
                if data.count(b"\n") >= 1:
                    return data
            time.sleep(0.1)
        return b""

    def assert_bounded(self, message: str):
        self.assertTrue(message, "refusal message must not be empty"); self.assertLessEqual(len(message), MAX_MESSAGE_CHARS, message); self.assertNotIn("/", message, message); self.assertNotIn("\\", message, message)

    # ---- the single gated path ---------------------------------------
    def test_launcher_launch_checks(self):
        for check in ('_check_one_spawn_call_site_and_no_shell', '_check_launch_is_disabled_until_the_host_enables_it', '_check_terminal_table_matches_the_terminal_backend', '_check_terminal_programs_are_refused_by_the_real_backend', '_check_qml_keeps_grid_empty_state_and_failure_boundary', '_check_exec_with_a_pipe_is_refused', '_check_pipe_launch_reports_the_refusal_and_spawns_nothing', '_check_exec_with_a_redirect_is_refused', '_check_sh_dash_c_is_refused', '_check_bash_login_command_is_refused', '_check_command_separator_is_refused', '_check_command_substitution_is_refused', '_check_exec_wrapper_is_refused', '_check_absolute_path_outside_any_prefix_is_refused', '_check_absolute_path_inside_a_prefix_is_allowed', '_check_program_missing_from_the_prefix_is_refused', '_check_present_but_not_executable_program_is_refused', '_check_relative_program_is_not_resolved_against_the_working_directory', '_check_unknown_application_is_a_bounded_reason', '_check_disabled_backend_refuses_every_launch', '_check_click_launches_with_literal_argv', '_check_bare_program_name_resolves_through_the_prefix', '_check_duplicate_click_while_launching_spawns_once', '_check_directory_named_like_the_program_is_refused', '_check_launch_reports_a_program_that_is_not_installed', '_check_qml_click_launches_and_closes_the_launcher', '_check_qml_click_failure_stays_open_with_a_bounded_reason', '_check_qml_click_on_a_missing_program_reports_it', '_check_qml_empty_state_is_unchanged',):
            with self.subTest(check=check):
                self.setUp()
                try:
                    getattr(self, check)()
                finally:
                    self.tearDown()

    def _check_one_spawn_call_site_and_no_shell(self):
        source = BACKEND_CPP.read_text(encoding="utf-8"); self.assertEqual(source.count("QProcess::startDetached("), 1)
        for forbidden in ("QProcess::execute", "QProcess::start(",
                          "std::system", "popen(", "execl", "execv",
                          "QDesktopServices"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)
        self.assertIn("absolute program, argv list, no shell", source)
        # No joined command string: the only spawn takes the argv list.
        self.assertNotIn("startDetached(program +", source); self.assertNotIn("join(\" \")", source)

    def _check_launch_is_disabled_until_the_host_enables_it(self):
        header = BACKEND_H.read_text(encoding="utf-8"); self.assertIn("Q_PROPERTY(bool launchEnabled READ launchEnabled", header)
        self.assertIn("bool m_launchEnabled = false;", header)
        self.assertIn("Q_INVOKABLE bool launch(const QString &appId)", header); overlay = LAUNCHER.read_text(encoding="utf-8")
        self.assertIn("launcherDiscovery.launchEnabled = launcher.systemLaunchApproved",
                      overlay)
        self.assertIn('typeof canopySystemLaunchEnabled !== "undefined"', overlay)

    def _check_terminal_table_matches_the_terminal_backend(self):
        terminal = TERMINAL_CPP.read_text(encoding="utf-8"); body = terminal[terminal.index("TerminalBackend::candidates()"):]
        body = body[:body.index("\n    return table;")]
        expected = set(re.findall(r'QStringLiteral\("([a-z0-9-]+)"\)', body)); backend = BACKEND_CPP.read_text(encoding="utf-8"); table = backend[backend.index("QStringList LauncherBackend::terminalPrograms()"):]; table = table[:table.index("}")]; actual = set(re.findall(r'QStringLiteral\("([a-z0-9-]+)"\)', table)); self.assertEqual(actual, expected); self.assertTrue(actual)

    def _check_terminal_programs_are_refused_by_the_real_backend(self):
        terminal = TERMINAL_CPP.read_text(encoding="utf-8"); body = terminal[terminal.index("TerminalBackend::candidates()"):]
        body = body[:body.index("\n    return table;")]
        names = re.findall(r'QStringLiteral\("([a-z0-9-]+)"\)', body); values, repeated = self.run_backend("classify", names); classified = repeated["CLASSIFY"]
        for name in names:
            with self.subTest(program=name):
                self.assertEqual(classified.get(name), "terminal_required")
        self.assertEqual(len(classified), len(names))

    def _check_qml_keeps_grid_empty_state_and_failure_boundary(self):
        overlay = LAUNCHER.read_text(encoding="utf-8")
        for needle in ("var columns = width < 470 ? 3 : 4",
                       "readonly property int launcherTileWidth: 193",
                       'objectName: "canopyLauncherGridSurface"',
                       'objectName: "canopyLauncherStatus"',
                       "readonly property bool catalogueEmpty",
                       "launcher.launcherDiscovery.emptyMessage",
                       "function launchDiscovered(app)",
                       "function chooseAt(index)",
                       "launcher.launcherDiscovery.launch(app.appId)",
                       "launcher.closeLauncher()",
                       'readonly property string retryHint: "' + HINT + '"'):
            with self.subTest(needle=needle):
                self.assertIn(needle, overlay)

    # ---- Exec refusal rules ------------------------------------------
    def _check_exec_with_a_pipe_is_refused(self):
        values = self.resolve('myapp --list | cat'); self.assertEqual(values["ALLOWED"], "0"); self.assertEqual(values["REASON"], "shell_construct"); self.assert_bounded(values["MESSAGE"]); self.assertEqual(values["PROGRAM"], "")

    def _check_pipe_launch_reports_the_refusal_and_spawns_nothing(self):
        values = self.launch('myapp --list | cat'); self.assertEqual(values["RESULT"], "0"); self.assert_bounded(values["MESSAGE"]); self.assertIn("needs a shell", values["MESSAGE"]); self.assertFalse(self.marker.exists())

    def _check_exec_with_a_redirect_is_refused(self):
        for exec_line in ('myapp > /tmp/out', 'myapp 2>&1', 'myapp < input'):
            with self.subTest(exec=exec_line):
                values = self.resolve(exec_line); self.assertEqual(values["REASON"], "shell_construct", exec_line)

    def _check_sh_dash_c_is_refused(self):
        values = self.resolve('sh -c "myapp --flag"'); self.assertEqual(values["ALLOWED"], "0")
        # The quoted payload carries no metacharacter, so the refusal comes
        # from the interpreter program itself, not from token syntax.
        self.assertEqual(values["REASON"], "shell_interpreter"); self.assert_bounded(values["MESSAGE"])

    def _check_bash_login_command_is_refused(self):
        values = self.resolve('bash -lc myapp'); self.assertEqual(values["REASON"], "shell_interpreter")

    def _check_command_separator_is_refused(self):
        values = self.resolve('myapp --one ; myapp --two')
        self.assertEqual(values["REASON"], "shell_construct")

    def _check_command_substitution_is_refused(self):
        values = self.resolve('myapp "$(id)"'); self.assertEqual(values["REASON"], "shell_construct")

    def _check_exec_wrapper_is_refused(self):
        values = self.resolve('env myapp --flag'); self.assertEqual(values["REASON"], "exec_wrapper"); self.assert_bounded(values["MESSAGE"])

    def _check_absolute_path_outside_any_prefix_is_refused(self):
        untrusted = self.base / "untrusted"; untrusted.mkdir(); name = "canopy-launch-fixture" + (".exe" if os.name == "nt" else ""); hidden = untrusted / name; shutil.copy2(self.backend_probe, hidden)
        if os.name != "nt":
            hidden.chmod(0o755)
        self.assertTrue(hidden.is_file()); values = self.resolve(posix(hidden)); self.assertEqual(values["ALLOWED"], "0"); self.assertEqual(values["REASON"], "program_outside_prefix"); self.assert_bounded(values["MESSAGE"])

    def _check_absolute_path_inside_a_prefix_is_allowed(self):
        values = self.resolve(posix(self.fixture)); self.assertEqual(values["ALLOWED"], "1", values["_raw"]); self.assertEqual(values["REASON"], ""); self.assertTrue(Path(values["PROGRAM"]).is_absolute()); self.assertEqual(Path(values["PROGRAM"]).name, self.fixture.name)

    def _check_program_missing_from_the_prefix_is_refused(self):
        values = self.resolve("definitely-not-installed-app --flag"); self.assertEqual(values["REASON"], "program_not_found"); self.assert_bounded(values["MESSAGE"]); self.assertIn("not installed", values["MESSAGE"])

    def _check_present_but_not_executable_program_is_refused(self):
        blocked = self.bin / "not-executable.txt"
        blocked.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        if os.name != "nt":
            blocked.chmod(0o644)
        values = self.resolve("not-executable.txt"); self.assertEqual(values["REASON"], "program_not_executable"); self.assert_bounded(values["MESSAGE"])

    def _check_relative_program_is_not_resolved_against_the_working_directory(self):
        values = self.resolve("./" + self.fixture.name); self.assertEqual(values["REASON"], "program_not_found")
        # The fixture really is in the probe's working directory's parent, yet
        # a relative program is never resolved from there.
        self.assertFalse(values["PROGRAM"])

    def _check_unknown_application_is_a_bounded_reason(self):
        write_entry(self.apps, "known.desktop",
                    desktop_text("Known", posix(self.fixture)))
        values, _ = self.run_backend("launch", [self.apps, "gone.desktop"]); self.assertEqual(values["RESULT"], "0")
        self.assertEqual(values["MESSAGE"],
                         "This application is no longer available")
        self.assert_bounded(values["MESSAGE"])

    def _check_disabled_backend_refuses_every_launch(self):
        write_entry(self.apps, "app.desktop",
                    desktop_text("App", posix(self.fixture)))
        values, _ = self.run_backend("launch", [self.apps, "app.desktop"],
                                     CANOPY_PROBE_ENABLED="0")
        self.assertEqual(values["RESULT"], "0")
        self.assertEqual(values["MESSAGE"],
                         "Application launching is disabled")
        self.assertFalse(self.marker.exists())

    # ---- a click really starts the application -----------------------
    def _check_click_launches_with_literal_argv(self):
        exec_line = ('%s --touch "%s" "say \\"hi\\"" "a b" plain'
                     % (posix(self.fixture), posix(self.marker)))
        values = self.launch(exec_line, title="Fixture"); self.assertEqual(values["RESULT"], "1", values["_raw"]); self.assertEqual(values["MESSAGE"], ""); self.assertEqual(values["LAUNCHING"], "0"); data = self.wait_marker(); self.assertTrue(data, "the fixture application never ran"); tokens = data.decode("utf-8", "replace").strip().split("\x1f")
        # The quoted argument stays one token, quotes and spaces included, and
        # nothing was shell-split or expanded. The child records the payload
        # arguments it received after its own --touch <marker> pair.
        self.assertEqual(tokens, ['say "hi"', "a b", "plain"]); self.assertEqual(data.count(b"\n"), 1)

    def _check_bare_program_name_resolves_through_the_prefix(self):
        values = self.launch('%s --touch "%s"'
                             % (self.fixture.stem, posix(self.marker)))
        self.assertEqual(values["RESULT"], "1", values["_raw"]); self.assertTrue(self.wait_marker())

    def _check_duplicate_click_while_launching_spawns_once(self):
        values = self.launch('"%s" --touch "%s"'
                             % (posix(self.fixture), posix(self.marker)),
                             CANOPY_PROBE_DUPLICATE="1")
        self.assertEqual(values["RESULT"], "1", values["_raw"]); self.assertEqual(values["NESTED"], "0"); self.assertEqual(values["NESTED_REASON"], "already_launching"); self.wait_marker(); time.sleep(1.0); data = self.marker.read_bytes(); self.assertEqual(data.count(b"\n"), 1, data)

    def _check_directory_named_like_the_program_is_refused(self):
        # Present, but a directory is never an executable program.
        (self.bin / "squatter").mkdir(); values = self.resolve("squatter --flag"); self.assertEqual(values["REASON"], "program_not_found"); self.assert_bounded(values["MESSAGE"])

    def _check_launch_reports_a_program_that_is_not_installed(self):
        values = self.launch("missing-application --flag", title="Missing"); self.assertEqual(values["RESULT"], "0"); self.assertEqual(values["MESSAGE"], "Missing is not installed"); self.assertFalse(self.marker.exists())

    # ---- the launcher's own presentation -----------------------------
    def run_qml(self, click="0"):
        result = run_bounded([self.qml_probe, str(LAUNCHER), click],
                             env=self.environment(), cwd=str(self.base),
                             timeout=180, text=False)
        output = (result.stdout + result.stderr).decode("utf-8", "replace"); self.assertEqual(result.returncode, 0, output[-6000:]); self.assertNotIn("QML_ERROR", output, output[-6000:]); self.assertNotIn("QML_EXPRESSION_ERROR", output, output[-6000:]); self.assertIn("QML_PROBE_OK", output, output[-6000:]); values, _ = parse_lines(output); values["_raw"] = output
        return values

    def _check_qml_click_launches_and_closes_the_launcher(self):
        write_entry(self.home / "applications", "fixture.desktop",
                    desktop_text("Fixture", '"%s" --touch "%s"'
                                 % (posix(self.fixture), posix(self.marker))))
        values = self.run_qml(click="0"); self.assertEqual(values["DISCOVERY_ACTIVE"], "1", values["_raw"]); self.assertEqual(values["CATALOG_COUNT"], "1"); self.assertEqual(values["CLICK"], "1"); self.assertEqual(values["OPENED"], "0"); self.assertTrue(self.wait_marker(), values["_raw"])

    def _check_qml_click_failure_stays_open_with_a_bounded_reason(self):
        write_entry(self.home / "applications", "flag.desktop",
                    desktop_text("Flag", 'sh -c "myapp"'))
        values = self.run_qml(click="0"); self.assertEqual(values["CLICK"], "0"); self.assertEqual(values["OPENED"], "1"); self.assertIn("needs a shell to start", values["STATUS"]); self.assertIn(HINT, values["STATUS"]); self.assertNotIn("not connected", values["STATUS"])

    def _check_qml_click_on_a_missing_program_reports_it(self):
        write_entry(self.home / "applications", "ghost.desktop",
                    desktop_text("Ghost", "ghost-application --flag"))
        values = self.run_qml(click="0"); self.assertEqual(values["CLICK"], "0"); self.assertEqual(values["OPENED"], "1"); self.assertIn("Ghost is not installed", values["STATUS"]); self.assertIn(HINT, values["STATUS"])

    def _check_qml_empty_state_is_unchanged(self):
        values = self.run_qml(click="0"); self.assertEqual(values["DISCOVERY_ACTIVE"], "1"); self.assertEqual(values["CATALOG_COUNT"], "0"); self.assertEqual(values["STATUS"], EMPTY_MESSAGE); self.assertEqual(values["TILES"], "0"); self.assertEqual(values["SURFACE_VISIBLE"], "0")


class LauncherLaunchSourceTests(unittest.TestCase):
    """Source contracts that hold without a Qt toolchain."""

    def setUp(self):
        self.overlay = LAUNCHER.read_text(encoding="utf-8"); self.backend = BACKEND_CPP.read_text(encoding="utf-8"); self.header = BACKEND_H.read_text(encoding="utf-8")

    def test_launcher_launch_source_checks(self):
        for check in ('_check_no_new_colour_icon_or_geometry_literal', '_check_reason_vocabulary_is_fixed_and_bounded', '_check_backend_never_echoes_an_exec_line_or_path_in_a_message', '_check_launch_logs_no_path_or_argv',):
            with self.subTest(check=check):
                self.setUp()
                try:
                    getattr(self, check)()
                finally:
                    self.tearDown()

    def _check_no_new_colour_icon_or_geometry_literal(self):
        approved = {
            "#263a4f", "#2b3e52", "#2c4055", "#5687b3", "#5c8fb8", "#657b90",
            "#690d1a2b", "#b7d0dce8", "#cad7e2", "#dceaf5", "#f3f8fc", "#ffffff",
        }
        found = {match.lower() for match in re.findall(r"#[0-9a-fA-F]{3,8}\b",
                                                       self.overlay)}
        self.assertEqual(found - approved, set())

    def _check_reason_vocabulary_is_fixed_and_bounded(self):
        for reason in ("disabled", "unknown_application", "no_launch_intent",
                       "terminal_required", "shell_construct", "shell_interpreter",
                       "exec_wrapper", "too_many_arguments", "invalid_argument",
                       "program_not_found", "program_outside_prefix",
                       "program_not_executable", "launch_failed",
                       "already_launching"):
            with self.subTest(reason=reason):
                self.assertIn('QLatin1String("%s")' % reason, self.backend)
        self.assertIn("MaxLaunchMessageChars = 96", self.header)
        self.assertIn("text.left(LauncherBackend::MaxLaunchMessageChars - 1)",
                      self.backend)

    def _check_backend_never_echoes_an_exec_line_or_path_in_a_message(self):
        body = self.backend[self.backend.index("QString messageFor("):]; body = body[:body.index("\n}\n")]; self.assertNotIn("intent.", body); self.assertNotIn("decision.program", body); self.assertNotIn("program +", body)

    def _check_launch_logs_no_path_or_argv(self):
        body = self.backend[self.backend.index("bool LauncherBackend::launch("):]
        for forbidden in ("<< decision.program", "<< decision.arguments",
                          "<< appId", "<< titleFor"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, body)


if __name__ == "__main__":
    unittest.main()
