"""Real XDG catalogue discovery for the Classic launcher.

Every fixture directory is written by the test in a temporary directory. The
tests compile the owned ``LauncherBackend`` against Qt Core (plus Qt Quick for
the two presentation checks) and exercise precedence, the four exclusion keys,
malformed/unreadable/oversized files, duplicate ids, non-ASCII names, launch
intent parsing and the empty state the launcher shows in one line.

The toolchain is asked to compile a two-line program before anything else.  A
host with no compiler, no Qt headers or no moc skips with that named reason;
a compiler that is present but cannot build ordinary C++ stays an error, as
does any probe whose real compile fails after a clean classification.

No real XDG directory, desktop, account, network or guest VM is touched; the
environment handed to the probe points only at the temporary fixtures.
"""
from __future__ import annotations

import contextlib
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from typing import NamedTuple
import unittest

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
BACKEND_H = CLASSIC / "LauncherBackend.h"
BACKEND_CPP = CLASSIC / "LauncherBackend.cpp"
LAUNCHER = CLASSIC / "LauncherOverlay.qml"

EMPTY_MESSAGE = "No applications found"


TOOLCHAIN_SKIP_REASONS = ("no-compiler", "no-qt-headers", "no-moc")
TOOLCHAIN_FAILURE_REASONS = ("compiler-failed",)
TOOLCHAIN_REASONS = TOOLCHAIN_SKIP_REASONS + TOOLCHAIN_FAILURE_REASONS

TRIVIAL_PROGRAM = "int main()\n{ return 0; }\n"
QT_HEADER_PROGRAM = "#include <QCoreApplication>\nint main() { return 0; }\n"


class ToolchainStatus(NamedTuple):
    """Outcome of asking the environment whether it can build the probe."""

    gpp: str | None
    moc: str | None
    includes: str | None
    libs: str | None
    reason: str | None
    detail: str = ""

    @property
    def usable(self) -> bool:
        return self.reason is None


def _find_tool(name, override, environ, which):
    """Find a tool only where the caller explicitly says to look.

    No hard-coded install roots: a guessed path that exists but cannot run is
    how an environment problem gets reported as a product failure.
    """
    configured = environ.get(override)
    if configured:
        return configured if Path(configured).is_file() else None
    found = which(name, path=environ.get("PATH", ""))
    return found if found and Path(found).is_file() else None


def _run_tool(runner, command, timeout):
    return runner(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                  timeout=timeout, check=False)


def _compile_check(gpp, source_text, extra_args, runner, timeout, work):
    """Compile one probe and return the compiler's exit code."""
    source = Path(work) / "toolchain_probe.cpp"
    source.write_text(source_text, encoding="utf-8")
    binary = Path(work) / ("toolchain_probe" + (".exe" if os.name == "nt" else ""))
    command = [gpp, "-std=c++17", *extra_args]
    if "-fsyntax-only" in extra_args:
        command.append(str(source))
    else:
        command.extend((str(source), "-o", str(binary)))
    return _run_tool(runner, command, timeout).returncode


def _qmake_query(qmake, flag, runner, timeout):
    result = _run_tool(runner, [qmake, "-query", flag], timeout)
    if result.returncode != 0:
        return ""
    return result.stdout.decode("utf-8", "replace").strip()


def classify_toolchain(environ=None, runner=subprocess.run, which=shutil.which,
                       timeout=60):
    """Ask the toolchain to build a two-line program and classify the result.

    The reason is one of ``no-compiler``, ``compiler-failed``,
    ``no-qt-headers`` or ``no-moc``.  Only ``compiler-failed`` means a
    compiler is physically present but refuses ordinary C++; that is a broken
    build environment and ``require_toolchain`` keeps it an error.  The other
    reasons mean the toolchain is absent and the consumer should skip.
    """
    env = dict(os.environ if environ is None else environ)
    gpp = _find_tool("g++", "CANOPY_QT_GPP", env, which)
    if gpp is None:
        return ToolchainStatus(None, None, None, None, "no-compiler",
                               "g++ not found via CANOPY_QT_GPP or PATH")
    with tempfile.TemporaryDirectory(prefix="canopy-toolchain-") as work:
        rc = _compile_check(gpp, TRIVIAL_PROGRAM, (), runner, timeout, work)
    if rc != 0:
        return ToolchainStatus(
            gpp, None, None, None, "compiler-failed",
            "%s is present but cannot compile a two-line program (rc=%d)"
            % (gpp, rc))

    qmake = _find_tool("qmake6", "CANOPY_QT_QMAKE", env, which)
    if qmake is None:
        return ToolchainStatus(gpp, None, None, None, "no-qt-headers",
                               "qmake6 not found via CANOPY_QT_QMAKE or PATH")
    includes = _qmake_query(qmake, "QT_INSTALL_HEADERS", runner, timeout)
    libs = _qmake_query(qmake, "QT_INSTALL_LIBS", runner, timeout)
    if (not includes or not libs or not Path(includes).is_dir()
            or not Path(libs).is_dir()):
        return ToolchainStatus(
            gpp, None, includes or None, libs or None, "no-qt-headers",
            "qmake6 did not report usable Qt include/library directories")
    include_args = ["-I" + includes]
    for module in ("QtCore", "QtGui", "QtQml", "QtQuick", "QtQmlModels"):
        module_dir = Path(includes) / module
        if module_dir.is_dir():
            include_args.append("-I" + str(module_dir))
    with tempfile.TemporaryDirectory(prefix="canopy-toolchain-") as work:
        rc = _compile_check(gpp, QT_HEADER_PROGRAM,
                            ("-fsyntax-only", *include_args),
                            runner, timeout, work)
    if rc != 0:
        return ToolchainStatus(
            gpp, None, includes, libs, "no-qt-headers",
            "Qt headers under %s were rejected by %s (rc=%d)"
            % (includes, gpp, rc))

    moc = None
    for flag in ("QT_HOST_LIBEXECS", "QT_INSTALL_LIBEXECS",
                 "QT_HOST_BINS", "QT_INSTALL_BINS"):
        base = _qmake_query(qmake, flag, runner, timeout)
        if not base:
            continue
        candidate = Path(base) / ("moc.exe" if os.name == "nt" else "moc")
        if candidate.is_file():
            moc = str(candidate)
            break
    if moc is None:
        return ToolchainStatus(
            gpp, None, includes, libs, "no-moc",
            "moc not found in any qmake6-reported bin directory")
    return ToolchainStatus(gpp, moc, includes, libs, None)


def require_toolchain(status=None, **kwargs):
    """Return a usable status, skip when absent, or fail on a broken compiler.

    ``compiler-failed`` deliberately raises ``RuntimeError`` rather than
    ``SkipTest``: a compiler that cannot compile ``int main()`` is a broken
    environment, and a probe that fails after a clean classification is a
    product regression.  Only genuinely absent pieces become skips.
    """
    if status is None:
        status = classify_toolchain(**kwargs)
    if status.reason in TOOLCHAIN_FAILURE_REASONS:
        raise RuntimeError("toolchain probe failed: %s: %s"
                           % (status.reason, status.detail))
    if status.reason:
        raise unittest.SkipTest(
            status.reason + (": " + status.detail if status.detail else ""))
    return status


BACKEND_PROBE = r'''
#include "LauncherBackend.h"

#include <QCoreApplication>
#include <QStringList>
#include <QVariantMap>

#include <cstdio>

static void out(const QString &line)
{
    const QByteArray utf8 = line.toUtf8();
    std::fwrite(utf8.constData(), 1, size_t(utf8.size()), stdout);
    std::fputc('\n', stdout);
}

static void report(const QString &mode, const QVector<LauncherBackend::Entry> &entries,
                   const LauncherBackend *backend)
{
    out(QStringLiteral("MODE ") + mode);
    out(QStringLiteral("COUNT %1").arg(entries.size()));
    for (const LauncherBackend::Entry &entry : entries) {
        out(QStringLiteral("ENTRY ") + entry.appId + QLatin1Char('\t')
            + entry.name + QLatin1Char('\t') + entry.icon);
        out(QStringLiteral("INTENT ") + entry.appId + QLatin1Char('\t')
            + entry.intent.program + QLatin1Char('\t')
            + entry.intent.arguments.join(QChar(0x1f)));
    }
    if (backend) {
        out(QStringLiteral("ACTIVE %1").arg(backend->active() ? 1 : 0));
        out(QStringLiteral("EMPTY %1").arg(backend->empty() ? 1 : 0));
        out(QStringLiteral("MESSAGE ") + backend->emptyMessage());
        for (const QVariant &row : backend->applications()) {
            const QVariantMap map = row.toMap();
            out(QStringLiteral("APPKEYS ") + map.value("appId").toString()
                + QLatin1Char('\t') + map.keys().join(QLatin1Char(',')));
        }
    }
    out(QStringLiteral("PROBE_OK"));
}

int main(int argc, char **argv)
{
    QCoreApplication app(argc, argv);
    if (argc < 2)
        return 2;
    const QString mode = QString::fromLocal8Bit(argv[1]);
    QStringList directories;
    for (int i = 2; i < argc; ++i)
        directories.append(QString::fromLocal8Bit(argv[i]));

    if (mode == QStringLiteral("discover")) {
        report(mode, LauncherBackend::discover(directories, QStringList()), nullptr);
        return 0;
    }
    if (mode == QStringLiteral("refresh")) {
        LauncherBackend backend;
        backend.refresh(directories);
        report(mode, backend.entries(), &backend);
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
        QStringLiteral("canopySystemLaunchEnabled"), false);
    view.engine()->rootContext()->setContextProperty(
        QStringLiteral("canopyStatusAnnouncer"),
        QVariantMap{{QStringLiteral("nativeAnnounceAvailable"), true}});
    // The compiled host always registers this bridge. An inactive map is the
    // same host marker QML sees before any --launcher-catalog snapshot.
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

    const QVariantList applications =
        QQmlProperty(launcher, QStringLiteral("applications")).read().toList();
    QStringList titles;
    for (const QVariant &row : applications)
        titles.append(row.toMap().value(QStringLiteral("title")).toString());

    out(QStringLiteral("CATALOG_COUNT %1").arg(readInt("catalogCount")));
    out(QStringLiteral("FILTERED_COUNT %1").arg(readInt("filteredCount")));
    out(QStringLiteral("TITLES ") + titles.join(QChar(0x1f)));
    out(QStringLiteral("STATUS ") + readString("visibleStatus"));
    out(QStringLiteral("EMPTY_STATE %1").arg(readBool("catalogueEmpty") ? 1 : 0));
    out(QStringLiteral("DISCOVERY_ACTIVE %1").arg(readBool("discoveryActive") ? 1 : 0));

    QList<QQuickItem *> tiles;
    QList<QQuickItem *> surfaces;
    QList<QQuickItem *> statusLabels;
    if (auto *item = qobject_cast<QQuickItem *>(launcher)) {
        collect(item, QStringLiteral("canopyLauncherAppButton"), &tiles);
        collect(item, QStringLiteral("canopyLauncherGridSurface"), &surfaces);
        collect(item, QStringLiteral("canopyLauncherStatus"), &statusLabels);
    }
    out(QStringLiteral("TILES %1").arg(tiles.size()));
    out(QStringLiteral("SURFACE_VISIBLE %1")
        .arg(!surfaces.isEmpty()
             && surfaces.first()->property("visible").toBool() ? 1 : 0));
    int emptyLines = 0;
    for (QQuickItem *label : statusLabels) {
        if (label->property("visible").toBool()
            && label->property("text").toString() == QStringLiteral("No applications found"))
            ++emptyLines;
    }
    out(QStringLiteral("EMPTY_LINES %1").arg(emptyLines));
    out(QStringLiteral("QML_PROBE_OK"));
    return 0;
}
'''


def _run_retry(command, timeout, *, label=None, **kwargs):
    """Run a compiler helper, retrying the same command on a silent failure.

    A loaded MSYS2 host occasionally fails to start cc1plus/ld with no
    diagnostics; retrying the identical command is deterministic and keeps a
    real compile error (which prints text) fatal on the first attempt.

    ``timeout`` is required: an unbounded compiler child is the hang this
    helper used to have.  A bound expiry is *not* retried -- it aborts at once
    with a message naming the command and the bound.  The compiler spawns
    cc1plus/ld, so the child is run through the tree-killing harness rather
    than ``subprocess.run(timeout=)``, whose reaping is unbounded on Windows.
    """
    result = run_required(command, timeout, label=label, **kwargs)
    for _ in range(2):
        if result.returncode == 0:
            break
        time.sleep(2)
        result = run_required(command, timeout, label=label, **kwargs)
    return result


@contextlib.contextmanager
def unreadable(path: Path):
    """Make one regular file fail to open in the scanning process."""
    if os.name == "nt":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateFileW.restype = ctypes.c_void_p
        kernel32.CreateFileW.argtypes = [
            ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
            ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        handle = kernel32.CreateFileW(str(path), 0x80000000, 0, None, 3, 0x80,
                                      None)
        invalid = ctypes.c_void_p(-1).value
        if not handle or handle == invalid:
            raise OSError("could not lock the fixture file")
        try:
            yield
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
    else:
        os.chmod(path, 0)
        try:
            yield
        finally:
            os.chmod(path, 0o600)


def desktop_text(title="Application", exec_line="/usr/bin/true %U", *,
                 icon=None, extra=()):
    lines = ["[Desktop Entry]", "Type=Application"]
    if title is not None:
        lines.append("Name=" + title)
    if exec_line is not None:
        lines.append("Exec=" + exec_line)
    if icon is not None:
        lines.append("Icon=" + icon)
    lines.extend(extra)
    return "\n".join(lines) + "\n"


def write_entry(directory: Path, filename: str, text: str) -> Path:
    path = directory / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def parse_entries(output: str):
    entries, intents, app_keys = {}, {}, {}
    for line in output.splitlines():
        if line.startswith("ENTRY "):
            parts = line[6:].split("\t")
            entries[parts[0]] = {"name": parts[1], "icon": parts[2]}
        elif line.startswith("INTENT "):
            parts = line[7:].split("\t")
            arguments = parts[2].split("\x1f") if len(parts) > 2 and parts[2] else []
            intents[parts[0]] = {"program": parts[1], "arguments": arguments}
        elif line.startswith("APPKEYS "):
            app_id, keys = line[8:].split("\t", 1)
            app_keys[app_id] = keys.split(",") if keys else []
    return entries, intents, app_keys


def parse_scalars(output: str):
    values = {}
    for line in output.splitlines():
        for key in ("COUNT", "ACTIVE", "EMPTY", "MESSAGE", "CATALOG_COUNT",
                    "FILTERED_COUNT", "TITLES", "STATUS", "EMPTY_STATE",
                    "DISCOVERY_ACTIVE", "TILES", "SURFACE_VISIBLE", "EMPTY_LINES"):
            prefix = key + " "
            if line.startswith(prefix):
                values[key] = line[len(prefix):]
    return values


class ClassicLauncherAppsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        status = require_toolchain()
        gpp, moc, includes, libs = (status.gpp, status.moc,
                                    status.includes, status.libs)
        assert gpp is not None and moc is not None
        assert includes is not None and libs is not None
        cls.gpp, cls.moc, cls.includes, cls.libs = gpp, moc, includes, libs
        cls.work = tempfile.TemporaryDirectory(prefix="canopy-launcher-apps-")
        work = Path(cls.work.name)
        tool_env = os.environ.copy()
        tool_env["PATH"] = str(Path(libs).parent / "bin") + os.pathsep + \
            tool_env.get("PATH", "")
        include_args = ["-I" + includes, "-I" + str(CLASSIC)]
        for module in ("QtCore", "QtGui", "QtQml", "QtQuick", "QtQmlModels"):
            module_dir = Path(includes) / module
            if module_dir.is_dir():
                include_args.append("-I" + str(module_dir))
        moc_source = work / "moc_LauncherBackend.cpp"
        moc_run = _run_retry(
            [moc, str(BACKEND_H), "-o", str(moc_source), *include_args],
            timeout=120, label="moc LauncherBackend.h", env=tool_env)
        if moc_run.returncode != 0:
            raise RuntimeError(
                "moc failed rc=%d:\n%s" %
                (moc_run.returncode,
                 moc_run.stdout.decode("utf-8", "replace")[-4000:]))

        def compile_probe(name, text):
            source = work / (name + ".cpp")
            source.write_text(text, encoding="utf-8")
            binary = work / (name + (".exe" if os.name == "nt" else ""))
            command = [gpp, "-std=c++17", "-fPIC", *include_args,
                       str(source), str(BACKEND_CPP), str(moc_source),
                       "-L" + libs, "-lQt6Quick", "-lQt6Qml", "-lQt6Gui",
                       "-lQt6Core", "-o", str(binary)]
            built = _run_retry(command, timeout=300,
                               label=name + " compile", cwd=str(work))
            if built.returncode != 0:
                raise RuntimeError(
                    "%s compile failed rc=%d:\n%s" %
                    (name, built.returncode,
                     built.stdout.decode("utf-8", "replace")[-6000:]))
            return str(binary)

        cls.backend_probe = compile_probe("launcher_backend_probe", BACKEND_PROBE)
        cls.qml_probe = compile_probe("launcher_qml_probe", QML_PROBE)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="canopy-launcher-fixture-")
        self.base = Path(self.tmp.name)
        self.home = self.base / "data-home"
        self.home.mkdir()
        self.apps = self.base / "applications"
        self.apps.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def environment(self, **extra):
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
        env["QT_FORCE_STDERR_LOGGING"] = "1"
        env["XDG_DATA_HOME"] = str(self.home)
        env["XDG_DATA_DIRS"] = str(self.base / "empty-data-dirs")
        env["PATH"] = str(Path(self.libs).parent / "bin") + os.pathsep + \
            env.get("PATH", "")
        env.update(extra)
        return env

    def run_backend(self, mode, directories=(), **extra):
        # bounds: leaf probe - this child is the compiled launcher probe whose C++ source
        # (BACKEND_PROBE / QML_PROBE) is a constant in this module with no QProcess,
        # std::system or popen, so it cannot spawn.
        result = subprocess.run(
            [self.backend_probe, mode, *map(str, directories)],
            env=self.environment(**extra), cwd=str(self.base),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120,
            check=False)
        output = result.stdout.decode("utf-8", "replace")
        self.assertEqual(result.returncode, 0, output[-4000:])
        self.assertIn("PROBE_OK", output, output[-4000:])
        entries, intents, app_keys = parse_entries(output)
        return entries, intents, app_keys, parse_scalars(output), output

    # ---- ordering and precedence -------------------------------------
    def test_presentation_order_is_sorted_by_desktop_id(self):
        for name in ("zulu", "alpha", "mike"):
            write_entry(self.apps, name + ".desktop",
                        desktop_text(title=name.title()))
        entries, _, _, _, _ = self.run_backend("discover", [self.apps])
        self.assertEqual(list(entries), ["alpha.desktop", "mike.desktop",
                                         "zulu.desktop"])

    def test_caller_directory_order_wins(self):
        first = self.base / "first"
        second = self.base / "second"
        write_entry(first, "org.example.Same.desktop",
                    desktop_text(title="First wins"))
        write_entry(second, "org.example.Same.desktop",
                    desktop_text(title="Second loses"))
        entries, _, _, _, _ = self.run_backend("discover", [first, second])
        self.assertEqual(entries["org.example.Same.desktop"]["name"],
                         "First wins")
        self.assertEqual(len(entries), 1)

    def test_xdg_data_dirs_follow_caller_directories(self):
        share = self.base / "share"
        write_entry(share / "applications", "org.example.Same.desktop",
                    desktop_text(title="Data dirs lose"))
        write_entry(share / "applications", "org.example.OnlyInData.desktop",
                    desktop_text(title="From data dirs"))
        write_entry(self.apps, "org.example.Same.desktop",
                    desktop_text(title="Caller wins"))
        entries, _, _, _, _ = self.run_backend(
            "refresh", [self.apps], XDG_DATA_DIRS=str(share))
        self.assertEqual(entries["org.example.Same.desktop"]["name"],
                         "Caller wins")
        self.assertEqual(entries["org.example.OnlyInData.desktop"]["name"],
                         "From data dirs")

    def test_hidden_higher_precedence_copy_masks_lower_one(self):
        first = self.base / "first"
        second = self.base / "second"
        write_entry(first, "org.example.Masked.desktop",
                    desktop_text(title="Masked", extra=["Hidden=true"]))
        write_entry(second, "org.example.Masked.desktop",
                    desktop_text(title="Should not appear"))
        entries, _, _, _, _ = self.run_backend("discover", [first, second])
        self.assertEqual(entries, {})

    # ---- the four exclusion keys -------------------------------------
    # One row per former sibling method: the label is that method's name, and
    # the pair is that method's own entry key and extra desktop line. Each row
    # writes the hostile entry beside a visible one and demands only the visible
    # one survives discovery.
    SKIPPED_ENTRY_ROWS = (
        # label, entry file name, title, extra lines
        ('test_hidden_entry_is_skipped', "hidden.desktop", "Hidden",
         ["Hidden=true"]),
        ('test_nodisplay_entry_is_skipped', "nodisplay.desktop", "NoDisplay",
         ["NoDisplay=true"]),
        ('test_terminal_entry_is_skipped', "terminal.desktop", "Terminal",
         ["Terminal=true"]),
    )

    def test_entries_that_must_be_skipped_are_skipped(self):
        for label, name, title, extra in self.SKIPPED_ENTRY_ROWS:
            with self.subTest(label):
                write_entry(self.apps, name,
                            desktop_text(title=title, extra=extra))
                write_entry(self.apps, "visible.desktop",
                            desktop_text(title="Visible"))
                entries, _, _, _, _ = self.run_backend("discover", [self.apps])
                self.assertEqual(list(entries), ["visible.desktop"])

    def test_missing_name_or_exec_is_skipped(self):
        write_entry(self.apps, "no-name.desktop",
                    desktop_text(title=None, exec_line="/usr/bin/true"))
        write_entry(self.apps, "no-exec.desktop",
                    desktop_text(title="No exec", exec_line=None))
        write_entry(self.apps, "empty-exec.desktop",
                    desktop_text(title="Empty exec", exec_line=""))
        write_entry(self.apps, "good.desktop", desktop_text(title="Good"))
        entries, _, _, _, _ = self.run_backend("discover", [self.apps])
        self.assertEqual(list(entries), ["good.desktop"])

    # ---- hostile files -----------------------------------------------
    def test_malformed_files_are_skipped_without_failing_the_scan(self):
        write_entry(self.apps, "invalid-utf8.desktop", "")
        (self.apps / "invalid-utf8.desktop").write_bytes(
            b"\xff\xfe[Desktop Entry]\nName=Bad\nExec=/bin/true\n")
        write_entry(self.apps, "no-group.desktop",
                    "Name=Groupless\nExec=/bin/true\n")
        write_entry(self.apps, "duplicate-key.desktop",
                    "[Desktop Entry]\nName=One\nName=Two\nExec=/bin/true\n")
        write_entry(self.apps, "good.desktop", desktop_text(title="Good"))
        entries, _, _, _, _ = self.run_backend("discover", [self.apps])
        self.assertEqual(list(entries), ["good.desktop"])

    def test_unreadable_file_is_skipped_without_failing_the_scan(self):
        if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root can read a chmod 0 fixture")
        locked = write_entry(self.apps, "locked.desktop",
                             desktop_text(title="Locked"))
        write_entry(self.apps, "good.desktop", desktop_text(title="Good"))
        with unreadable(locked):
            entries, _, _, _, _ = self.run_backend("discover", [self.apps])
        self.assertEqual(list(entries), ["good.desktop"])

    def test_oversized_file_is_skipped(self):
        oversized = write_entry(self.apps, "oversized.desktop",
                                desktop_text(title="Oversized"))
        with oversized.open("ab") as handle:
            handle.write(b"# " + b"x" * (70 * 1024) + b"\n")
        write_entry(self.apps, "good.desktop", desktop_text(title="Good"))
        entries, _, _, _, _ = self.run_backend("discover", [self.apps])
        self.assertEqual(list(entries), ["good.desktop"])

    def test_duplicate_desktop_id_collapses_to_the_first_file(self):
        # Both paths produce the desktop file id "org-example-Dup.desktop".
        write_entry(self.apps, "org-example-Dup.desktop",
                    desktop_text(title="Flat first"))
        write_entry(self.apps, "org-example/Dup.desktop",
                    desktop_text(title="Nested second"))
        entries, _, _, _, _ = self.run_backend("discover", [self.apps])
        self.assertEqual(list(entries), ["org-example-Dup.desktop"])
        self.assertEqual(entries["org-example-Dup.desktop"]["name"],
                         "Flat first")

    def test_non_ascii_name_is_preserved(self):
        write_entry(self.apps, "unicode.desktop",
                    desktop_text(title="Café 日本語 – naïve"))
        entries, _, _, _, _ = self.run_backend("discover", [self.apps])
        self.assertEqual(entries["unicode.desktop"]["name"],
                         "Café 日本語 – naïve")

    def test_exec_is_only_exposed_as_a_launch_intent(self):
        write_entry(self.apps, "intent.desktop",
                    desktop_text(title="Intent",
                                 exec_line='myapp --flag "a b" %% %U'))
        entries, intents, app_keys, _, output = self.run_backend(
            "refresh", [self.apps])
        self.assertIn("intent.desktop", entries)
        self.assertEqual(intents["intent.desktop"],
                         {"program": "myapp",
                          "arguments": ["--flag", "a b", "%"]})
        keys = [key.lower() for key in app_keys["intent.desktop"]]
        self.assertNotIn("exec", keys)
        self.assertIn("title", keys)
        exposed = [line for line in output.splitlines()
                   if line.startswith(("ENTRY ", "APPKEYS "))]
        self.assertNotIn("myapp", "\n".join(exposed))

    def test_zero_applications_is_an_active_empty_model(self):
        entries, _, _, scalars, _ = self.run_backend("refresh", [self.apps])
        self.assertEqual(entries, {})
        self.assertEqual(scalars["COUNT"], "0")
        self.assertEqual(scalars["ACTIVE"], "1")
        self.assertEqual(scalars["EMPTY"], "1")
        self.assertEqual(scalars["MESSAGE"], EMPTY_MESSAGE)

    # ---- QML presentation --------------------------------------------
    def run_qml(self, data_dirs=None):
        env = self.environment(
            XDG_DATA_DIRS=str(data_dirs) if data_dirs else
            str(self.base / "empty-data-dirs"))
        # bounds: leaf probe - this child is the compiled launcher probe whose C++ source
        # (BACKEND_PROBE / QML_PROBE) is a constant in this module with no QProcess,
        # std::system or popen, so it cannot spawn.
        result = subprocess.run([self.qml_probe, str(LAUNCHER)], env=env,
                                cwd=str(self.base), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=180,
                                check=False)
        output = result.stdout.decode("utf-8", "replace")
        self.assertEqual(result.returncode, 0, output[-6000:])
        self.assertNotIn("QML_ERROR", output, output[-6000:])
        self.assertIn("QML_PROBE_OK", output, output[-6000:])
        return parse_scalars(output), output

    def test_qml_shows_the_discovered_applications(self):
        share = self.base / "share"
        write_entry(share / "applications", "zulu.desktop",
                    desktop_text(title="Zulu"))
        write_entry(share / "applications", "alpha.desktop",
                    desktop_text(title="Alpha"))
        scalars, _ = self.run_qml(share)
        self.assertEqual(scalars["DISCOVERY_ACTIVE"], "1")
        self.assertEqual(scalars["CATALOG_COUNT"], "2")
        self.assertEqual(scalars["FILTERED_COUNT"], "2")
        self.assertEqual(scalars["TITLES"], "Alpha\x1fZulu")
        self.assertEqual(scalars["TILES"], "2")
        self.assertEqual(scalars["SURFACE_VISIBLE"], "1")
        self.assertEqual(scalars["EMPTY_STATE"], "0")

    def test_qml_says_no_applications_found_in_one_line(self):
        scalars, _ = self.run_qml(None)
        self.assertEqual(scalars["DISCOVERY_ACTIVE"], "1")
        self.assertEqual(scalars["CATALOG_COUNT"], "0")
        self.assertEqual(scalars["FILTERED_COUNT"], "0")
        self.assertEqual(scalars["EMPTY_STATE"], "1")
        self.assertEqual(scalars["STATUS"], EMPTY_MESSAGE)
        self.assertEqual(scalars["TILES"], "0")
        self.assertEqual(scalars["SURFACE_VISIBLE"], "0")
        self.assertEqual(scalars["EMPTY_LINES"], "1")


if __name__ == "__main__":
    unittest.main()
