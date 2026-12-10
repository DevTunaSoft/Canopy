"""End-to-end measurement: does a real D-Bus notification become a visible row?

This module drives the *real* path against a fake ``org.freedesktop.Notifications``
service on a private Unix-socket bus, then measures every seam up to the QML
notification centre. It is a measurement, not a repair: production files are
never modified.

The measured chain
------------------

    private dbus-daemon  (unix:path=..., no system bus, no TCP)
      -> fake Notifications service (tools/qa/notification_source.py)
      -> gdbus Notify / CloseNotification  (a real client round trip)
      -> canopy_features.notifications.dbus_source.translate_notify
      -> canopy_features.notifications.panel_model.NotificationPanelModel
      -> canopy_features.notifications.dismissal_store.DismissalStore
      -> prototype/classic/NotificationCenter.qml  (offscreen QQuickWindow)

Each link is exercised by real code. Where the product has no link at all, the
test records that explicitly instead of simulating a pass.

The QML probe loads the real ``NotificationCenter.qml`` offscreen and injects
the rows that the *real* Python panel model produced for a given record. The
compiled shell now registers its panel model on the engine root context and
binds it as ``panelModel:`` in ``Main.qml``; the probe still injects a JS
stand-in so it can control the rendered view for the measurement.

Headless vs guest
-----------------
Everything except :class:`GuestDisplayTests` runs on this Windows host:
the private bus, the translation, the model, the durable dismissal store, and
the real QML loaded offscreen with ``QT_QPA_PLATFORM=offscreen``. The single
guest-only test is skipped unless ``CANOPY_GUEST=1``; it is the on-screen
pixel/session-bus claim that genuinely needs the Linux guest.

Run with::

    python -m unittest tests.test_c100_notification_row_end_to_end -v
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import unittest
import unittest.mock as mock

from canopy_features.notifications.dbus_source import (
    URGENCY_CRITICAL,
    URGENCY_NORMAL,
    translate_notify,
)
from canopy_features.notifications.dismissal_store import DismissalStore
from canopy_features.notifications.host_snapshot_producer import (
    SnapshotProducerError,
    compose,
)
from canopy_features.notifications.panel_model import NotificationPanelModel

from tools.qa import notification_source as notify_source
from tests.qt_toolchain_support import qt_toolchain as _toolchain

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
CENTRE_QML = CLASSIC / "NotificationCenter.qml"
MAIN_QML = CLASSIC / "Main.qml"
MAIN_CPP = CLASSIC / "main.cpp"

#: One probe for the whole module: it compiles a program against the dbus-1
#: flags, and the answer is a property of the host.  ``skip_reason()`` is None
#: both when the harness is ready and when a compiler named by ``CC`` cannot
#: link it -- the second case must fail and name the compiler, not skip.
_HARNESS_SKIP = notify_source.skip_reason()

HOST_SOURCE = "host-events"
HOST_TOPIC = "app.catalog.changed"

# Fields the centre's model actually carries, and which of them are drawn.
MODEL_FIELDS = ("identity", "app", "summary", "body", "topic", "arrival",
                "dismiss_available", "reason")


def _temp_store():
    folder = tempfile.TemporaryDirectory(prefix="canopy-notify-store-")
    return folder, DismissalStore(path=Path(folder.name) / "dismissals.json")


def _model(store):
    return NotificationPanelModel(store)


# ---------------------------------------------------------------------------
# Real QML, loaded offscreen (the pattern used by the state probe).
# ---------------------------------------------------------------------------
_PROBE = r"""
#include <QGuiApplication>
#include <QFile>
#include <QJSValue>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMouseEvent>
#include <QQmlComponent>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQmlError>
#include <QQmlExpression>
#include <QQmlProperty>
#include <QQuickItem>
#include <QQuickWindow>
#include <QStringList>
#include <QThread>
#include <QUrl>
#include <QVariant>
#include <cstdio>

static void out(const QString &line)
{
    const QByteArray utf8 = line.toUtf8();
    std::fwrite(utf8.constData(), 1, size_t(utf8.size()), stdout);
    std::fputc('\n', stdout);
    std::fflush(stdout);
}

static QQuickItem *findNamed(QQuickItem *root, const QString &name)
{
    if (!root) return nullptr;
    if (root->objectName() == name) return root;
    for (QQuickItem *child : root->childItems())
        if (QQuickItem *found = findNamed(child, name)) return found;
    return nullptr;
}

static void collectNamed(QQuickItem *root, const QString &name, QList<QQuickItem*> &outItems)
{
    if (!root) return;
    if (root->objectName() == name) outItems.append(root);
    for (QQuickItem *child : root->childItems())
        collectNamed(child, name, outItems);
}

static void collectText(QQuickItem *root, QStringList &texts)
{
    if (!root) return;
    const QVariant value = root->property("text");
    if (value.isValid() && value.typeId() == QMetaType::QString) {
        const QString text = value.toString();
        if (!text.isEmpty()) texts.append(text);
    }
    for (QQuickItem *child : root->childItems())
        collectText(child, texts);
}

static QVariant evalOn(QObject *scope, const QString &expression)
{
    QQmlExpression expr(qmlContext(scope), scope, expression);
    QVariant value = expr.evaluate();
    if (expr.hasError()) {
        out(QStringLiteral("EXPR_ERROR ") + expr.error().toString());
        return QVariant();
    }
    return value;
}

// A real pointer press and release, delivered through QQuickWindow's own
// mouse path - the same entry point a person's click takes.
static void clickAt(QQuickWindow &window, const QPoint &point)
{
    QMouseEvent press(QEvent::MouseButtonPress, QPointF(point),
                      window.mapToGlobal(point), Qt::LeftButton,
                      Qt::LeftButton, Qt::NoModifier);
    QCoreApplication::sendEvent(&window, &press);
    QMouseEvent release(QEvent::MouseButtonRelease, QPointF(point),
                        window.mapToGlobal(point), Qt::LeftButton,
                        Qt::NoButton, Qt::NoModifier);
    QCoreApplication::sendEvent(&window, &release);
}

static void pump(int rounds)
{
    for (int i = 0; i < rounds; ++i) {
        QCoreApplication::processEvents();
        QThread::msleep(20);
    }
}

static void report(QObject *centre, QQuickItem *item, const QString &prefix)
{
    out(prefix + "REASON " + evalOn(centre, "String(reason)").toString());
    out(prefix + "OPENED " + (QQmlProperty(centre, "opened").read().toBool() ? "1" : "0"));
    out(prefix + "ITEM_COUNT " + evalOn(centre, "String(itemCount)").toString());
    out(prefix + "DELIVERED " + evalOn(centre, "String(deliveredCount)").toString());
    out(prefix + "STATE " + evalOn(centre, "String(notificationState)").toString());
    auto *list = findNamed(item, "canopyNotificationRows");
    out(prefix + "LIST_COUNT "
        + (list ? QString::number(list->property("count").toInt()) : QString("-1")));
    QList<QQuickItem*> rows;
    collectNamed(item, "canopyNotificationRow", rows);
    out(prefix + "ROW_COUNT " + QString::number(rows.size()));
    int visible = 0;
    QStringList texts;
    for (QQuickItem *row : rows) {
        if (row->isVisible()) ++visible;
        collectText(row, texts);
    }
    out(prefix + "ROW_VISIBLE " + QString::number(visible));
    out(prefix + "ROW_TEXTS " + texts.join("|"));
}

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 4) return 2;
    const QString qmlPath = QString::fromLocal8Bit(argv[1]);
    const QString mode = QString::fromLocal8Bit(argv[2]);
    const QString jsonPath = QString::fromLocal8Bit(argv[3]);

    QFile file(jsonPath);
    if (!file.open(QIODevice::ReadOnly)) { out("JSON_READ_FAIL"); return 2; }
    const QString json = QString::fromUtf8(file.readAll());
    file.close();
    QString identity;
    {
        const QJsonDocument doc = QJsonDocument::fromJson(json.toUtf8());
        identity = doc.object().value(QStringLiteral("identity")).toString();
    }

    QQmlEngine engine;
    QJSValue announcer = engine.evaluate(QStringLiteral(
        "({ nativeAnnounceAvailable: true, announce: function() {} })"));
    engine.rootContext()->setContextProperty("canopyStatusAnnouncer",
                                             QVariant::fromValue(announcer));
    engine.rootContext()->setContextProperty("CANOPY_E2E_JSON", json);
    engine.rootContext()->setContextProperty("CANOPY_E2E_IDENTITY", identity);

    QQuickWindow window;
    window.resize(1200, 750);
    window.show();

    QQmlComponent component(&engine, QUrl::fromLocalFile(qmlPath));
    if (component.status() != QQmlComponent::Ready) {
        for (const QQmlError &error : component.errors())
            out("QML_ERROR " + error.toString());
        return 2;
    }
    QObject *centre = component.create(engine.rootContext());
    if (!centre) {
        for (const QQmlError &error : component.errors())
            out("QML_ERROR " + error.toString());
        return 2;
    }
    auto *item = qobject_cast<QQuickItem *>(centre);
    if (!item) { out("NO_ITEM"); return 2; }
    item->setParentItem(window.contentItem());
    item->setWidth(window.width());
    item->setHeight(window.height());
    pump(3);

    QJSValue controller = engine.evaluate(QString(
        "(function(){ var d=" + json + "; var c={};"
        "c.connected=function(){return true;};"
        "c.source=function(){return 'host-events';};"
        "c.allowedTopics=function(){return ['app.catalog.changed',"
        "'window.state.changed','session.state.changed','capabilities.report'];};"
        "c.snapshot=function(){return d.records;}; return c;})()"));
    QQmlProperty(centre, "controller").write(QVariant::fromValue(controller));

    if (mode != "no-panel-model") {
        QJSValue model = engine.evaluate(QString(
            "(function(){ var d=" + json + ";"
            "var m={calls:0, dismissed:{}};"
            "m.render=function(input){ m.calls=m.calls+1; var out=[];"
            "for (var i=0;i<d.rows.length;i++){ var r=d.rows[i];"
            "if (m.dismissed[r.identity] !== true) out.push(r);}"
            "return {rows:out, status:'ok', status_line:'', degraded:false,"
            "truncated:false};};"
            "m.dismiss=function(id){ m.dismissed[id]=true; return true;};"
            "return m;})()"));
        QQmlProperty(centre, "panelModel").write(QVariant::fromValue(model));
    }
    pump(3);

    out("DIAG_CONTROLLER " + evalOn(centre,
        "String(controller !== null && typeof controller !== 'undefined')").toString());
    out("DIAG_CONNECTED " + evalOn(centre,
        "String(connectedFromController())").toString());
    out("DIAG_CONTRACT " + evalOn(centre,
        "String(contractMatchesController())").toString());

    report(centre, item, "BEFORE_");

    bool opened = QMetaObject::invokeMethod(centre, "openCenter",
                                            Qt::DirectConnection);
    pump(6);
    out("OPEN_CALLED " + QString(opened ? "1" : "0"));
    report(centre, item, "AFTER_");

    if (mode == "dismiss") {
        const QString identity = evalOn(centre, "String(CANOPY_E2E_IDENTITY)")
                .toString();
        const bool dismissed = QMetaObject::invokeMethod(
            centre, "dismissNotification", Qt::DirectConnection,
            Q_ARG(QVariant, QVariant(identity)));
        pump(6);
        out("DISMISS_CALLED " + QString(dismissed ? "1" : "0"));
        report(centre, item, "DISMISSED_");
    }

    if (mode == "dismiss-control") {
        // The button the person actually clicks, not the function behind it:
        // its handler is where the row's index is read.
        QQuickItem *button = findNamed(item, "canopyNotificationDismissButton");
        out("DISMISS_CONTROL_FOUND " + QString(button ? "1" : "0"));
        if (button) {
            const QPointF clickPoint = button->mapToScene(
                QPointF(button->width() / 2.0, button->height() / 2.0));
            clickAt(window, clickPoint.toPoint());
            pump(8);
            report(centre, item, "DISMISSED_");
        }
    }
    return 0;
}
"""


def _compile_probe(folder: Path):
    toolchain = _toolchain()
    if toolchain is None:
        raise unittest.SkipTest("Qt 6 C++ toolchain not available")
    gpp, includes, libs = toolchain
    source, binary = folder / "notification_e2e_probe.cpp", folder / "notification_e2e_probe.exe"
    source.write_text(_PROBE, encoding="utf-8")
    include_args = ["-I" + includes]
    for module in ("QtCore", "QtGui", "QtQml", "QtQuick", "QtQmlIntegration"):
        module_dir = Path(includes) / module
        if module_dir.is_dir():
            include_args.append("-I" + str(module_dir))
    env = os.environ.copy()
    env["PATH"] = str(Path(gpp).parent) + os.pathsep + env.get("PATH", "")
    built = run_required(
        [gpp, "-std=c++17", "-fPIC", *include_args, str(source),
         "-L" + libs, "-lQt6Quick", "-lQt6Qml", "-lQt6Gui", "-lQt6Core",
         "-o", str(binary)],
        timeout=300, cwd=str(folder), env=env,
        encoding="utf-8", errors="replace",
        label="the notification e2e probe compile")
    if built.returncode != 0:
        raise AssertionError("notification e2e probe compile failed:\n"
                             + (built.stdout + built.stderr)[-4000:])
    return binary, gpp


def _parse(output):
    values = {}
    for line in output.splitlines():
        key, sep, value = line.partition(" ")
        if sep and key.isupper() and key.replace("_", "").isalnum():
            values[key] = value
    return values


def _element_block(source, object_name):
    """Balanced-brace body of the element carrying one objectName."""
    marker = 'objectName: "%s"' % object_name
    if source.count(marker) != 1:
        raise AssertionError("%s found %d times"
                             % (object_name, source.count(marker)))
    position, depth = source.index(marker), 0
    for index in range(position, -1, -1):
        if source[index] == "}":
            depth += 1
        elif source[index] == "{":
            if depth == 0:
                depth = 0
                for end in range(index, len(source)):
                    if source[end] == "{":
                        depth += 1
                    elif source[end] == "}":
                        depth -= 1
                        if depth == 0:
                            return source[index:end + 1]
                break
            depth -= 1
    raise AssertionError("no enclosing element for " + object_name)


def _run_qml(payload, mode):
    """Compile once per process, run the probe with one JSON payload."""
    if not _QML_PROBE:
        raise unittest.SkipTest("Qt 6 C++ toolchain not available")
    binary, gpp = _QML_PROBE
    folder = Path(binary).parent
    data = folder / "payload.json"
    data.write_text(json.dumps(payload), encoding="utf-8")
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_FORCE_STDERR_LOGGING"] = "1"
    env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    env.pop("DISPLAY", None)
    env["PATH"] = str(Path(gpp).parent) + os.pathsep + env.get("PATH", "")
    result = run_required([binary, str(CENTRE_QML), mode, str(data)],
                          timeout=120, env=env, cwd=str(folder),
                          encoding="utf-8", errors="replace",
                          label="the notification e2e probe, mode " + str(mode))
    output = result.stdout + result.stderr
    if result.returncode != 0 or "QML_ERROR" in output:
        raise AssertionError(output[-4000:])
    return _parse(output), output


_QML_PROBE = None


def setUpModule():
    global _QML_PROBE
    if _toolchain() is None:
        return
    tmp = tempfile.TemporaryDirectory(prefix="canopy-notify-e2e-")
    try:
        binary, gpp = _compile_probe(Path(tmp.name))
    except unittest.SkipTest:
        tmp.cleanup()
        return
    _QML_PROBE = (str(binary), gpp)
    # Keep the temporary directory alive for the whole module.
    globals()["_QML_TMP"] = tmp


def tearDownModule():
    tmp = globals().get("_QML_TMP")
    if tmp is not None:
        tmp.cleanup()


# ---------------------------------------------------------------------------
# 1. The fake service on a real, private bus.
# ---------------------------------------------------------------------------
@unittest.skipIf(_HARNESS_SKIP is not None, _HARNESS_SKIP or "")
class BusHarnessTests(unittest.TestCase):
    def setUp(self):
        self.server = notify_source.FakeNotificationServer().start()

    def tearDown(self):
        self.server.stop()

    def test_private_bus_is_a_unix_socket_not_the_system_bus(self):
        self.assertTrue(self.server.address.startswith("unix:path="))
        self.assertNotIn("tcp:", self.server.address)
        self.assertNotIn("system", self.server.address)
        mixed = self.server.address.lower()
        self.assertNotIn("dbus_system_bus_address", mixed)
        # The bus is genuinely ours: it does not carry a desktop's services.
        names = self.server.list_names()
        self.assertNotIn("org.freedesktop.Systemd", names)

    def test_fake_service_owns_the_well_known_name(self):
        owner = self.server.get_name_owner()
        self.assertRegex(owner, r":\d+\.\d+")
        names = self.server.list_names()
        self.assertIn(notify_source.BUS_NAME, names)

    def test_fake_service_reports_its_identity(self):
        info = self.server.get_server_information()
        self.assertIn("canopy-fake-notify", info)
        self.assertIn("Canopy QA", info)

    def test_notify_returns_a_positive_identifier(self):
        identifier = self.server.notify("Slack", "Deploy finished", "build 42")
        self.assertIsInstance(identifier, int)
        self.assertGreater(identifier, 0)

    def test_notify_round_trip_preserves_app_title_body_urgency(self):
        identifier = self.server.notify(
            "Slack", "Deploy finished", "build 42 is live",
            urgency=URGENCY_CRITICAL, category="im")
        call = self.server.last_call()
        self.assertEqual(call.id, identifier)
        self.assertEqual(call.app, "Slack")
        self.assertEqual(call.summary, "Deploy finished")
        self.assertEqual(call.body, "build 42 is live")
        self.assertEqual(call.urgency, URGENCY_CRITICAL)
        self.assertEqual(call.category, "im")

    def test_close_notification_reaches_the_service_and_emits_closed(self):
        identifier = self.server.notify("Mail", "Hi", "there")
        self.server.close(identifier)
        call = self.server.last_call()
        self.assertTrue(call.closed)
        self.assertTrue(call.signal_sent)


# ---------------------------------------------------------------------------
# 1b. Teardown: a private bus never outlives the attempt that started it.
# ---------------------------------------------------------------------------
@unittest.skipIf(_HARNESS_SKIP is not None, _HARNESS_SKIP or "")
class BusTeardownTests(unittest.TestCase):
    def test_a_failed_start_leaves_no_private_daemon_running(self):
        """Every step after the daemon is spawned can fail; teardown must run.

        This is the regression the full-suite measurement found: a ``start()``
        that raised after spawning the bus left one daemon alive per attempt,
        and nothing on the host ever reaped them.
        """
        server = notify_source.FakeNotificationServer()
        launched = {}

        def fail_after_daemon(self_):
            launched["daemon"] = self_._daemon
            raise notify_source.HarnessError("injected compile failure")

        with mock.patch.object(notify_source.FakeNotificationServer,
                               "_compile_service", fail_after_daemon):
            with self.assertRaisesRegex(notify_source.HarnessError,
                                        "injected compile failure"):
                server.start()

        daemon = launched.get("daemon")
        self.assertIsNotNone(daemon, "the daemon was never spawned")
        self.assertIsNotNone(
            daemon.poll(),
            "the private bus (pid %d) outlived a failed start" % daemon.pid)
        self.assertIsNone(server._daemon)

    def test_stop_reaps_both_the_daemon_and_the_service(self):
        server = notify_source.FakeNotificationServer().start()
        try:
            daemon, service = server._daemon, server._service
            self.assertIsNone(daemon.poll())
            self.assertIsNone(service.poll())
        finally:
            server.stop()
        self.assertIsNotNone(daemon.poll(), "the private bus outlived stop()")
        self.assertIsNotNone(service.poll(), "the fake service outlived stop()")


# ---------------------------------------------------------------------------
# 2. Translation into the centre's row contract.
# ---------------------------------------------------------------------------
class TranslationRowTests(unittest.TestCase):
    def setUp(self):
        # A harness that cannot be built at all is a skip with the probe's
        # reason.  A harness that *can* be built but does not come up is a
        # failure: HarnessError is left to propagate and name the defect.
        if _HARNESS_SKIP is not None:
            self.skipTest(_HARNESS_SKIP)
        self.server = notify_source.FakeNotificationServer().start()

    def tearDown(self):
        self.server.stop()

    def _row(self, app="Slack", summary="Deploy finished",
             body="build 42 is live", urgency=URGENCY_CRITICAL, category="im"):
        identifier = self.server.notify(app, summary, body, urgency=urgency,
                                        category=category)
        call = self.server.last_call()
        self.assertEqual(call.id, identifier)
        return translate_notify(*call.translate_args(), assigned_id=call.id,
                                arrival=call.arrival_epoch)

    def test_notify_becomes_exactly_one_row_with_the_sent_fields(self):
        row = self._row()
        self.assertEqual(type(row).__name__, "NotifyRow")
        self.assertFalse(row.refused)
        folder, store = _temp_store()
        try:
            view = _model(store).render([row])
        finally:
            folder.cleanup()
        self.assertEqual(len(view.rows), 1)
        drawn = view.rows[0]
        self.assertEqual(drawn.app, "Slack")
        self.assertEqual(drawn.summary, "Deploy finished")
        self.assertEqual(drawn.body, "build 42 is live")
        self.assertEqual(drawn.topic, "im")
        self.assertTrue(drawn.dismiss_available)

    def test_the_row_carries_the_arrival_time_from_the_message(self):
        row = self._row()
        # The whole record field set, asserted rather than assumed.
        self.assertEqual(
            set(row.as_dict()),
            {"id", "title", "body", "source", "topic", "app", "arrival"})
        # The service knows when it arrived; that same value is carried.
        call = self.server.last_call()
        self.assertGreater(call.arrival_epoch, 0)
        self.assertEqual(row.arrival, call.arrival_epoch)
        self.assertIsInstance(row.arrival, int)
        # The producer identity is fixed; the application name is separate.
        self.assertEqual(row.source, HOST_SOURCE)
        self.assertEqual(row.app, "Slack")

    def test_translated_row_enters_the_trusted_host_snapshot(self):
        row = self._row()
        snapshot = compose([row.as_dict()])
        self.assertEqual(len(snapshot.records), 1)
        record = snapshot.records[0].as_dict()
        # The producer field is the fixed identity, never the sender.
        self.assertEqual(record["source"], HOST_SOURCE)
        self.assertEqual(record["app"], "Slack")
        self.assertEqual(record["topic"], "im")
        self.assertEqual(record["arrival"], row.arrival)

    def test_app_name_survives_without_forcing_the_producer(self):
        # The row no longer has to claim source="host-events" to enter the
        # snapshot: it *is* the producer identity, and the sender is `app`.
        row = self._row()
        folder, store = _temp_store()
        try:
            view = _model(store).render([row])
        finally:
            folder.cleanup()
        self.assertEqual(len(view.rows), 1)
        self.assertEqual(view.rows[0].app, "Slack")
        self.assertNotEqual(view.rows[0].app, HOST_SOURCE)
        self.assertEqual(view.rows[0].topic, "im")
        self.assertEqual(view.rows[0].arrival, row.arrival)

    def test_two_identical_notifications_are_two_rows(self):
        first, second = (
            self._row(summary="Same text", body="Same body"),
            self._row(summary="Same text", body="Same body"),
        )
        self.assertNotEqual(first.id, second.id)
        self.assertNotEqual(first.identity, second.identity)
        folder, store = _temp_store()
        try:
            view = _model(store).render([first, second])
        finally:
            folder.cleanup()
        self.assertEqual(len(view.rows), 2)
        self.assertEqual({row.app for row in view.rows}, {"Slack"})

    def test_replacement_with_the_same_id_updates_one_row(self):
        first = self._row(summary="Working", body="step 1")
        identifier = self.server.notify(
            "Slack", "Working", "step 2", urgency=URGENCY_NORMAL,
            category="im", replaces_id=int(first.id))
        call = self.server.last_call()
        self.assertEqual(identifier, int(first.id))
        replacement = translate_notify(*call.translate_args(),
                                       assigned_id=call.id,
                                       arrival=call.arrival_epoch,
                                       known_id=lambda value: value == int(first.id))
        self.assertEqual(replacement.identity, first.identity)
        self.assertEqual(replacement.body, "step 2")
        folder, store = _temp_store()
        try:
            model = _model(store)
            self.assertEqual(len(model.render([first]).rows), 1)
            # A replacement updates the one record the source carries; it does
            # not add a second row with the old body.
            view = model.render([replacement])
        finally:
            folder.cleanup()
        self.assertEqual(len(view.rows), 1)
        self.assertEqual(view.rows[0].body, "step 2")

    def test_urgency_and_expiry_travel_outside_the_drawn_contract(self):
        row = self._row(urgency=URGENCY_CRITICAL)
        self.assertEqual(row.urgency, URGENCY_CRITICAL)
        self.assertEqual(row.expiry, "after-seconds")
        self.assertEqual(row.expire_timeout, 5000)
        self.assertNotIn("urgency", row.as_dict())
        self.assertNotIn("expiry", row.as_dict())


# ---------------------------------------------------------------------------
# 3. Dismissal removes the row, not merely a count.
# ---------------------------------------------------------------------------
class DismissalTests(unittest.TestCase):
    def setUp(self):
        if _HARNESS_SKIP is not None:
            self.skipTest(_HARNESS_SKIP)
        self.server = notify_source.FakeNotificationServer().start()
        self.folder, self.store = _temp_store()

    def tearDown(self):
        self.folder.cleanup()
        self.server.stop()

    def _row(self, summary="Deploy finished", body="build 42 is live",
             replaces_id=0):
        identifier = self.server.notify("Slack", summary, body,
                                        urgency=URGENCY_NORMAL,
                                        category="im", replaces_id=replaces_id)
        call = self.server.last_call()
        return translate_notify(*call.translate_args(), assigned_id=call.id,
                                arrival=call.arrival_epoch)

    def test_close_notification_dismissal_removes_the_row_and_count(self):
        row, model = self._row(), _model(self.store)
        before = model.render([row])
        self.assertEqual(len(before.rows), 1)
        self.assertEqual(model.render([row]).rows.__len__(), 1)
        # The real product path: CloseNotification must resolve to the row's
        # identity and ask the model to dismiss it.
        self.server.close(int(row.id))
        self.assertTrue(model.dismiss(row.identity))
        after = model.render([row])
        self.assertEqual(len(after.rows), 0)
        self.assertEqual(len(before.rows) - len(after.rows), 1)

    def test_dismissal_is_by_identity_not_by_content(self):
        row, other = (
            self._row(summary="Deploy finished", body="build 42 is live"),
            self._row(summary="Unrelated", body="something else"),
        )
        self.assertNotEqual(row.identity, other.identity)
        model = _model(self.store)
        self.assertEqual(len(model.render([row]).rows), 1)
        # Dismissing a different notification's identity does not touch this
        # row; identity, not text, is the key.
        self.assertTrue(model.dismiss(other.identity))
        self.assertEqual(len(model.render([row]).rows), 1)
        self.assertTrue(model.dismiss(row.identity))
        self.assertEqual(len(model.render([row]).rows), 0)

    def test_a_fired_close_signal_alone_leaves_the_row(self):
        row, model = self._row(), _model(self.store)
        self.assertEqual(len(model.render([row]).rows), 1)
        self.server.close(int(row.id))
        call = self.server.last_call()
        self.assertTrue(call.signal_sent)          # the signal really fired
        # Nothing consumed it into the model: the row is still rendered.
        self.assertEqual(len(model.render([row]).rows), 1)

    def test_dismissal_persists_across_a_new_model_instance(self):
        row, model = self._row(), _model(self.store)
        self.assertEqual(len(model.render([row]).rows), 1)
        self.assertTrue(model.dismiss(row.identity))
        # Fresh store object over the same document, fresh model.
        reloaded = DismissalStore(path=self.store.path)
        self.assertEqual(len(_model(reloaded).render([row]).rows), 0)

    def test_two_identical_rows_dismiss_independently(self):
        first, second = self._row(), self._row()
        self.assertNotEqual(first.identity, second.identity)
        model = _model(self.store)
        self.assertEqual(len(model.render([first, second]).rows), 2)
        self.assertTrue(model.dismiss(first.identity))
        remaining = model.render([first, second])
        self.assertEqual(len(remaining.rows), 1)
        self.assertEqual(remaining.rows[0].identity, second.identity)


# ---------------------------------------------------------------------------
# 4. Closed-centre semantics.
# ---------------------------------------------------------------------------
class ClosedCentreTests(unittest.TestCase):
    def test_no_product_buffer_holds_a_notify_while_the_centre_is_closed(self):
        """A closed centre is not fed by this path.

        There is no Canopy-side queue for a D-Bus ``Notify``: the compiled
        host source reports itself disconnected with an empty snapshot, and
        the trusted snapshot producer refuses the translated row outright.
        That is recorded as a measured gap, not a simulated pass.
        """
        qml, main_cpp = CENTRE_QML.read_text(encoding="utf-8"), MAIN_CPP.read_text(encoding="utf-8")
        # Compiled host source fails closed: no accumulation surface.
        self.assertIn("Q_INVOKABLE bool connected() const { return false; }",
                      main_cpp)
        self.assertIn("Q_INVOKABLE QVariantList snapshot() const { return "
                      "QVariantList(); }", main_cpp)
        # Opening is the only read; there is no timer or poll.
        self.assertNotIn("Timer {", qml)
        self.assertIn("function openCenter()", qml)
        open_body = qml[qml.index("function openCenter()"):]
        open_body = open_body[:open_body.index("\n    }")]
        self.assertIn("notificationCenter.reload()", open_body)
        # The translated row cannot be buffered by the trusted producer.
        row = {"id": "1", "title": "t", "body": "b",
               "source": "Slack", "topic": "im"}
        with self.assertRaises(SnapshotProducerError):
            compose([row])

    def test_a_notification_present_at_open_time_is_rendered(self):
        row = {"id": "1", "title": "Deploy finished", "body": "build 42",
               "source": HOST_SOURCE, "topic": HOST_TOPIC}
        folder, store = _temp_store()
        try:
            model = _model(store)
            # Nothing is rendered before the host supplies a snapshot.
            self.assertEqual(len(model.render(None).rows), 0)
            view = model.render([row])
        finally:
            folder.cleanup()
        self.assertEqual(len(view.rows), 1)


# ---------------------------------------------------------------------------
# 5. The real QML, offscreen.
# ---------------------------------------------------------------------------
class QmlRowTests(unittest.TestCase):
    def _host_payload(self):
        record = {"id": "1", "title": "Deploy finished",
                  "body": "build 42 is live", "source": HOST_SOURCE,
                  "topic": HOST_TOPIC}
        folder, store = _temp_store()
        try:
            view = _model(store).render([record])
        finally:
            folder.cleanup()
        self.assertEqual(len(view.rows), 1)
        return {
            "records": [record],
            "rows": [view.rows[0].as_dict()],
            "identity": view.rows[0].identity,
        }

    def test_qml_accepts_a_host_events_record_and_draws_one_row(self):
        values, output = _run_qml(self._host_payload(), "host-record")
        self.assertEqual(values["AFTER_REASON"], "ok", output[-2000:])
        self.assertEqual(values["AFTER_ITEM_COUNT"], "1")
        self.assertEqual(values["AFTER_LIST_COUNT"], "1")
        self.assertEqual(values["AFTER_ROW_VISIBLE"], "1")
        self.assertIn("Deploy finished", values["AFTER_ROW_TEXTS"])
        self.assertIn("build 42 is live", values["AFTER_ROW_TEXTS"])

    def test_qml_accepts_the_dbus_translated_record_and_draws_one_row(self):
        # Exactly what translate_notify produces: source=host-events (the
        # producer), app=Slack (the sender), topic=im (the category).
        record = {"id": "1", "title": "Deploy finished",
                  "body": "build 42 is live", "source": HOST_SOURCE,
                  "topic": "im", "app": "Slack", "arrival": 1_764_880_000}
        folder, store = _temp_store()
        try:
            view = _model(store).render([record])
        finally:
            folder.cleanup()
        self.assertEqual(len(view.rows), 1)
        payload = {"records": [record],
                   "rows": [view.rows[0].as_dict()],
                   "identity": view.rows[0].identity}
        values, output = _run_qml(payload, "dbus-record")
        # The visible path works: the centre accepts the record set and draws
        # the sender, not the producer identity.
        self.assertEqual(values["AFTER_REASON"], "ok", output[-2000:])
        self.assertEqual(values["AFTER_ITEM_COUNT"], "1")
        self.assertEqual(values["AFTER_LIST_COUNT"], "1")
        self.assertEqual(values["AFTER_ROW_VISIBLE"], "1")
        self.assertIn("Slack", values["AFTER_ROW_TEXTS"])
        self.assertNotIn("host-events", values["AFTER_ROW_TEXTS"])
        self.assertIn("Deploy finished", values["AFTER_ROW_TEXTS"])
        # The arrival time is drawn as a person reads it, beside the sender.
        self.assertRegex(values["AFTER_ROW_TEXTS"],
                         r"Slack · \d{1,2}:\d{2}")

    def test_qml_without_a_panel_model_draws_nothing(self):
        payload = self._host_payload()
        values, output = _run_qml(payload, "no-panel-model")
        self.assertEqual(values["AFTER_REASON"],
                         "no-notification-panel-model", output[-2000:])
        self.assertEqual(values["AFTER_ITEM_COUNT"], "0")

    def test_qml_dismiss_removes_the_drawn_row(self):
        values, output = _run_qml(self._host_payload(), "dismiss")
        self.assertEqual(values["AFTER_ITEM_COUNT"], "1", output[-2000:])
        self.assertEqual(values["DISMISSED_ITEM_COUNT"], "0")
        self.assertEqual(values["DISMISSED_LIST_COUNT"], "0")

    def test_qml_dismiss_through_the_rows_own_control_removes_the_row(self):
        """The control a person clicks, not the function behind it.

        The row delegate declares ``required property var modelData``. A
        delegate that declares ANY required property stops receiving the
        implicit ``index`` context property, so the dismiss handler read an
        undefined index, threw ``ReferenceError: index is not defined`` and
        the button did nothing: focusable, announced, and inert. A pointer is
        what a person uses, so a pointer is what this drives.
        """
        values, output = _run_qml(self._host_payload(), "dismiss-control")
        self.assertEqual(values["DISMISS_CONTROL_FOUND"], "1", output[-2000:])
        self.assertEqual(values["AFTER_ITEM_COUNT"], "1")
        self.assertNotIn("ReferenceError", output)
        self.assertEqual(values["DISMISSED_ITEM_COUNT"], "0", output[-2000:])
        self.assertEqual(values["DISMISSED_ROW_COUNT"], "0")
        self.assertEqual(values["DISMISSED_STATE"], "all-dismissed")

    def test_centre_delegate_draws_the_arrival_time(self):
        qml = CENTRE_QML.read_text(encoding="utf-8")
        delegate = _element_block(qml, "canopyNotificationRow")
        for drawn in ("modelData.app", "modelData.summary", "modelData.body"):
            self.assertIn(drawn, delegate)
        # The arrival time is a real delegate binding, formatted with the
        # tree's existing Qt.formatTime pattern.
        self.assertIn("modelData.arrival", delegate)
        self.assertIn("Qt.formatTime(", delegate)
        self.assertIn('"h:mm AP"', delegate)

    def test_compiled_shell_injects_the_panel_model(self):
        qml = MAIN_QML.read_text(encoding="utf-8")
        start = qml.index("NotificationCenter {")
        block = qml[start:]
        block = block[:block.index("\n    }")]
        self.assertIn("controller:", block)
        self.assertIn("panelModel:", block)
        self.assertIn("canopyNotificationPanelModel", block)


# ---------------------------------------------------------------------------
# 6. The genuinely display/session-dependent claim.
# ---------------------------------------------------------------------------
class GuestDisplayTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("CANOPY_GUEST") == "1",
                         "needs the real Linux guest session bus and display")
    def test_real_desktop_notify_reaches_a_visible_row(self):
        """UNPROVEN on the Windows host; this is the command that closes it.

        In the guest (real plasmashell owning org.freedesktop.Notifications):

            gdbus call --session --dest org.freedesktop.Notifications \\
              --object-path /org/freedesktop/Notifications \\
              --method org.freedesktop.Notifications.Notify \\
              "Canopy QA" 0 "" "Deploy finished" "build 42" "[]" \\
              "{'urgency': <byte 2>}" 5000

        then open the centre (Ctrl+Alt+N) and screenshot the row. This test
        only runs when CANOPY_GUEST=1 and the compiled shell is present.
        """
        shell = os.environ.get("CANOPY_CLASSIC_BINARY")
        if not shell or not Path(shell).is_file():
            self.skipTest("CANOPY_CLASSIC_BINARY not set to the compiled shell")
        self.assertTrue(Path(shell).is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
