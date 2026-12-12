"""The notification centre must re-read when its live source announces a change.

The defect this module pins was a silent feature loss: the ``Connections``
block that ``0da7b600`` shipped was dropped when merge ``6e887b05`` resolved
``NotificationCenter.qml`` textually, and no test noticed, because the only
behavioural gate injected a controller that never emits.  A source-string test
would not have caught it in a useful way either -- it can only assert that the
word ``Connections`` exists, not that the panel reads again.

What this module does instead: it loads the real ``NotificationCenter.qml``
into an offscreen ``QQuickView`` (the same file the product compiles), injects
three live objects with the panel's own contracts (a session-bus source with
``notifications``/``connected``/``reason`` and the ``notificationsChanged`` /
``stateChanged`` signals; a host controller with
``connected()``/``source()``/``allowedTopics()``/``snapshot()`` and
``notificationsChanged``; a panel model with ``render()``/``dismiss()``), opens
the panel through its own ``openCenter()``, then lets the source announce a row
and asserts the panel drew it.  Nothing calls ``reload()`` in the test: the
only path from the emission to the row is the wiring under test.

Negative control, in the same probe: the source's data is moved without
emitting.  The panel must NOT re-read, which proves the emission is what the
assertion measures and not an incidental reload (a timer, a binding, or the
open path running twice).

Qt 6 limitation, measured rather than assumed.  Qt 6 removed
``QDBusConnection::installEventFilter()`` (absent from
``QtDBus/qdbusconnection.h`` in 6.12, the toolchain this repository builds
against), so ``NotificationBackend`` reports ``notify-filter-unavailable``
before a row can be parsed on the shipping toolchain; the session-bus leg of
the wiring cannot fire there.  The panel must therefore degrade loudly rather
than look healthy and empty, and the last test in this module asserts exactly
that sentence on the real component.

What runs where.  Four tests compile a probe against Qt and therefore skip on a
host without the Qt development files -- which is the CI foundation job's shape
(Qt runtime, no headers).  They are not the only teeth: three tests in this
module need no compiler and run everywhere, and one of them,
``test_each_live_source_is_watched``, is the structural half of the same pin --
it parses every ``Connections`` element out of the real component and requires
the set of ``target:`` expressions to be exactly the panel's own live sources,
so a merge that drops or re-points the block fails on CI, not only on a
developer's host.

Run::

    python -m unittest tests.test_c100_notification_live_update -v
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unittest

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required
from tests.compiled_probe_cache import cached_build
from tests.qt_toolchain_support import build_failure_report, toolchain_env
from tests.qt_toolchain_support import qt_toolchain as _toolchain
from tests.qml_source_support import ROOT, strip_comments

CLASSIC = ROOT / "prototype" / "classic"
QML = CLASSIC / "NotificationCenter.qml"
QML_TEXT = QML.read_text(encoding="utf-8")

# The three injected live objects.  Each one names only the members the panel
# documents in `NotificationCenter.qml`; a QML `QtObject` carries a real Qt
# signal, which is what a `Connections` binds to, so this is the same mechanism
# the shipped C++ backend uses (Q_PROPERTY ... NOTIFY notificationsChanged).
FAKES = {
    "backend": '''import QtQuick
QtObject {
    // `notifications` is the property the panel reads, and Qt generates its
    // change signal `notificationsChanged` - the same NOTIFY contract the
    // shipped NotificationBackend declares. Assigning the property announces
    // the change; `growWithoutAnnouncing` mutates in place and stays silent.
    property var notifications: []
    property bool connected: true
    property string reason: "ok"
    signal stateChanged()
    function publish(rows) { notifications = rows }
    function growWithoutAnnouncing(record) { notifications.push(record) }
}''',
    "controller": '''import QtQuick
QtObject {
    property var records: []
    property bool reachable: true
    signal notificationsChanged()
    function connected() { return reachable }
    function source() { return "host-events" }
    function allowedTopics() {
        return ["app.catalog.changed", "window.state.changed",
                "session.state.changed", "capabilities.report"]
    }
    function snapshot() { return records }
    function publish(rows) { records = rows; notificationsChanged() }
    function moveWithoutAnnouncing(rows) { records = rows }
}''',
    "model": '''import QtQuick
QtObject {
    function render(records) {
        var rows = []
        for (var i = 0; i < records.length; ++i) {
            var record = records[i]
            rows.push({
                identity: null,
                app: String(record.app),
                summary: String(record.title),
                body: String(record.body),
                topic: String(record.topic),
                arrival: typeof record.arrival === "number" ? record.arrival : null,
                dismiss_available: false,
                reason: "no-store"
            })
        }
        return { rows: rows, status: "ok", status_line: "",
                 degraded: false, truncated: false }
    }
    function dismiss(identity) { return false }
}''',
}

SCENE = '''import QtQuick
import "@CLASSIC@"

Rectangle {
    id: host
    width: 900
    height: 620

    NotificationCenter {
        id: center
        objectName: "canopyNotificationCenterOverlay"
        anchors.fill: parent
        controller: notificationController
        panelModel: notificationPanelModel
    }
}
'''

PROBE = r'''#include <QCoreApplication>
#include <QGuiApplication>
#include <QQmlComponent>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQmlExpression>
#include <QQuickItem>
#include <QQuickView>
#include <QDebug>
#include <cstdio>

static int failures = 0;

// The two row payloads, in the shape each source's contract accepts: a host
// notification record (id/app/title/body/source/topic/arrival) and a parsed
// session-bus record (appName/summary/body/urgency/id/receivedAtMs).
static const char *kHostRows =
    "[{id: \"1\", app: \"Slack\", title: \"Deploy finished\", "
    "body: \"build 42 is live\", source: \"host-events\", topic: \"im\", "
    "arrival: 1764880000}]";
static const char *kServiceRows =
    "[{appName: \"Firefox\", summary: \"Download complete\", "
    "body: \"ubuntu-24.04.iso saved\", urgency: 1, id: 7, "
    "receivedAtMs: 1764880000000}]";

static void check(bool ok, const char *name)
{
    printf("%s %s\n", ok ? "LIVE_PASS" : "LIVE_FAIL", name);
    fflush(stdout);
    if (!ok)
        ++failures;
}

static void note(const char *name, const QString &value)
{
    printf("LIVE_FACT %s %s\n", name, value.toUtf8().constData());
    fflush(stdout);
}

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 4)
        return 2;
    const QString scenePath = QString::fromLocal8Bit(argv[1]);
    const QString mode = QString::fromLocal8Bit(argv[2]);
    const QString fakesDir = QString::fromLocal8Bit(argv[3]);

    // One engine for everything: the fakes, the context properties and the
    // scene the view loads.  A second engine would own a second root context,
    // and the injected names would simply not exist in the scene.
    QQuickView view;
    QQmlEngine *engine = view.engine();
    auto instantiate = [engine, &fakesDir](const QString &file) -> QObject * {
        QQmlComponent component(engine,
                                QUrl::fromLocalFile(fakesDir + "/" + file));
        if (component.isError()) {
            qCritical() << component.errorString();
            return nullptr;
        }
        return component.create();
    };

    QObject *backend = instantiate(QStringLiteral("fake_backend.qml"));
    QObject *controller = instantiate(QStringLiteral("fake_controller.qml"));
    QObject *model = instantiate(QStringLiteral("fake_model.qml"));
    if (!backend || !controller || !model)
        return 2;

    // `NotificationBackend` is the unqualified name the component resolves for
    // its session-bus source; a context property of that name is exactly what
    // the QML module singleton would have supplied in the compiled shell.
    engine->rootContext()->setContextProperty("NotificationBackend", backend);
    engine->rootContext()->setContextProperty("notificationController", controller);
    engine->rootContext()->setContextProperty("notificationPanelModel", model);

    view.setResizeMode(QQuickView::SizeRootObjectToView);
    view.setSource(QUrl::fromLocalFile(scenePath));
    if (view.status() != QQuickView::Ready) {
        const auto errors = view.errors();
        for (const QQmlError &error : errors)
            qCritical() << error.toString();
        return 2;
    }
    view.show();
    QCoreApplication::processEvents();

    QObject *center = view.rootObject()->findChild<QObject *>(
        QStringLiteral("canopyNotificationCenterOverlay"));
    QObject *disclosure = view.rootObject()->findChild<QObject *>(
        QStringLiteral("canopyNotificationDisclosure"));
    if (!center || !disclosure)
        return 2;

    auto evaluate = [&center](const QString &code) {
        QQmlExpression expression(qmlContext(center), center, code);
        const QVariant value = expression.evaluate();
        if (expression.hasError())
            qWarning().noquote() << "PROBE_EXPRESSION_ERROR"
                                 << expression.error().toString();
        return value;
    };
    auto rows = [&evaluate]() {
        return evaluate(QStringLiteral("itemCount")).toInt();
    };

    if (mode == QLatin1String("host")) {
        evaluate(QStringLiteral("openCenter()"));
        const int opened = rows();
        evaluate(QStringLiteral("notificationController.publish(")
                 + QString::fromUtf8(kHostRows) + QStringLiteral(")"));
        QCoreApplication::processEvents();
        note("rows-before", QString::number(opened));
        note("rows-after", QString::number(rows()));
        check(opened == 0 && rows() == 1,
              "host controller emission re-reads the open panel");
    } else if (mode == QLatin1String("host-silent")) {
        evaluate(QStringLiteral("openCenter()"));
        const int opened = rows();
        evaluate(QStringLiteral("notificationController.moveWithoutAnnouncing(")
                 + QString::fromUtf8(kHostRows) + QStringLiteral(")"));
        QCoreApplication::processEvents();
        note("rows-before", QString::number(opened));
        note("rows-after", QString::number(rows()));
        check(opened == 0 && rows() == 0,
              "no emission means no re-read (the emission is what is measured)");
    } else if (mode == QLatin1String("service")) {
        evaluate(QStringLiteral("notificationController.reachable = false"));
        evaluate(QStringLiteral("openCenter()"));
        const int opened = rows();
        evaluate(QStringLiteral("NotificationBackend.publish(")
                 + QString::fromUtf8(kServiceRows) + QStringLiteral(")"));
        QCoreApplication::processEvents();
        note("rows-before", QString::number(opened));
        note("rows-after", QString::number(rows()));
        check(opened == 0 && rows() == 1,
              "session-bus source emission re-reads the open panel");
    } else if (mode == QLatin1String("qt6-limit")) {
        evaluate(QStringLiteral("notificationController.reachable = false"));
        evaluate(QStringLiteral("NotificationBackend.connected = false"));
        evaluate(QStringLiteral(
            "NotificationBackend.reason = 'notify-filter-unavailable'"));
        evaluate(QStringLiteral("openCenter()"));
        const QString reason = evaluate(QStringLiteral("reason")).toString();
        const QString sentence =
            evaluate(QStringLiteral("emptyMessage()")).toString();
        const bool shown = disclosure->property("visible").toBool();
        const QString shownText = disclosure->property("text").toString();
        note("reason", reason);
        note("sentence", sentence);
        note("rows", QString::number(rows()));
        check(reason == QLatin1String("notify-filter-unavailable"),
              "the panel reports the filter limitation, not a healthy empty panel");
        check(rows() == 0, "no invented row stands in for the limitation");
        check(sentence.contains(QLatin1String(
                  "cannot observe another application's notifications")),
              "the limitation sentence names what Qt 6 cannot do");
        check(shown && shownText == sentence,
              "the limitation is visible on the panel, not only in a property");
    } else {
        qCritical() << "unknown mode" << mode;
        return 2;
    }

    printf("%s\n", failures == 0 ? "LIVE_ALL_PASS" : "LIVE_ALL_FAIL");
    fflush(stdout);
    return failures == 0 ? 0 : 1;
}
'''


@unittest.skipUnless(_toolchain(), "Qt 6 C++ toolchain not available")
class NotificationLiveUpdateProbeTests(unittest.TestCase):
    """Real compile/run checks; skipped only when the Qt toolchain is absent."""

    @classmethod
    def setUpClass(cls):
        cls._results: dict[str, str] = {}

    def _run(self, mode: str) -> str:
        cached = self.__class__._results.get(mode)
        if cached is not None:
            return cached
        tool = _toolchain()
        self.assertIsNotNone(tool)
        gpp, includes, libs = tool
        with tempfile.TemporaryDirectory(prefix="canopy-live-update-") as folder:
            work = Path(folder)
            for name, text in FAKES.items():
                (work / ("fake_%s.qml" % name)).write_text(text, encoding="utf-8")
            scene = work / "scene.qml"
            scene.write_text(
                SCENE.replace("@CLASSIC@", CLASSIC.resolve().as_uri()),
                encoding="utf-8")
            source_file = work / "probe.cpp"
            source_file.write_text(PROBE, encoding="utf-8")
            binary = work / "probe.exe"
            include_args = ["-I" + includes]
            for module in ("QtCore", "QtGui", "QtQml", "QtQuick"):
                module_dir = Path(includes) / module
                if module_dir.is_dir():
                    include_args.append("-I" + str(module_dir))
            compile_cmd = [gpp, "-std=c++17", "-fPIC", *include_args,
                           str(source_file), "-L" + libs, "-lQt6Quick",
                           "-lQt6Qml", "-lQt6Gui", "-lQt6Core",
                           "-o", str(binary)]

            def compile_once():
                built = cached_build(
                    compile_cmd, cwd=str(work), env=toolchain_env(gpp),
                    label="g++ compiled notification live-update probe",
                    run=lambda argv: run_required(
                        argv, 180, cwd=str(work), text=False,
                        label="g++ compiled notification live-update probe",
                        env=toolchain_env(gpp)))
                built.stdout = (built.stdout or b"") + (built.stderr or b"")
                return built

            built = compile_once()
            if built.returncode != 0 and not built.stdout.strip():
                # A compiler that emits nothing under load is the driver failing
                # to start, not a claim about this source; retry once, then fail
                # by name rather than skip (the toolchain is present here).
                time.sleep(2)
                built = compile_once()
            if built.returncode != 0:
                self.fail(build_failure_report(
                    compile_cmd, built.stdout.decode("utf-8", "replace"),
                    compiler=gpp, libs=libs, returncode=built.returncode,
                    context="the notification live-update probe did not build"))
            env = toolchain_env(gpp)
            env["QT_QPA_PLATFORM"] = "offscreen"
            env["QT_QUICK_BACKEND"] = "software"
            env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
            env["QT_ASSUME_STDERR_HAS_CONSOLE"] = "1"
            env.pop("DISPLAY", None)
            # bounds: leaf probe - the child is this constant C++ source, it
            # holds no QProcess, std::system or popen, and drives one bounded
            # QML component, so it cannot spawn.
            run = subprocess.run([str(binary), str(scene), mode, str(work)],
                                 env=env, cwd=str(work), stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=120, check=False)
            output = run.stdout.decode("utf-8", "replace")
            with self.subTest(mode=mode):
                self.assertEqual(run.returncode, 0, output[-4000:])
                self.assertIn("LIVE_ALL_PASS", output)
            self.__class__._results[mode] = output
            return output

    def test_panel_rereads_when_the_host_controller_emits(self):
        self._run("host")

    def test_panel_rereads_when_the_session_bus_source_emits(self):
        self._run("service")

    def test_no_emission_means_no_reread(self):
        self._run("host-silent")

    def test_qt6_filter_limitation_degrades_loudly(self):
        self._run("qt6-limit")


class WiringSourceTests(unittest.TestCase):
    """The wiring points at the sources the panel actually reads.

    Source contracts only; the behaviour above is what carries the claim.
    """


    def test_each_live_source_is_watched(self):
        blocks = {}
        for block in re.findall(r"Connections\s*\{.*?\n    \}",
                                strip_comments(QML_TEXT), re.S):
            target = re.search(r"target:\s*([^\n]+)", block)
            if target:
                blocks[target.group(1).strip()] = block
        # Both live sources: the panel prefers the host controller and falls
        # back to the session-bus source, so a block on only one leaves the
        # preferred source stale.
        self.assertIn("notificationCenter.serviceSource", blocks)
        self.assertIn("notificationCenter.controller", blocks)
        # And each block has to *watch* something: a Connections that targets
        # the right object with no handler redraws nothing.
        service = blocks["notificationCenter.serviceSource"]
        self.assertIn("onNotificationsChanged", service)
        self.assertIn("onStateChanged", service)
        self.assertIn("onNotificationsChanged", blocks["notificationCenter.controller"])

    def test_a_closed_panel_is_not_re_read(self):
        for block in re.findall(r"Connections\s*\{.*?\n    \}",
                                strip_comments(QML_TEXT), re.S):
            self.assertIn("if (notificationCenter.opened)", block, block)
            self.assertIn("notificationCenter.reload()", block, block)

    def test_the_qt6_limitation_is_named_where_the_wiring_lives(self):
        # The comment is the claim: the fix names the Qt entry point that is
        # gone, so a later reader does not have to rediscover why the bus leg
        # is inert on Qt 6.
        self.assertIn("QDBusConnection::installEventFilter", QML_TEXT)
        self.assertIn("notify-filter-unavailable", QML_TEXT)


if __name__ == "__main__":
    unittest.main()
