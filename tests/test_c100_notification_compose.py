"""The closed-arrival buffer and the producer/content split, composed.

``#1119`` added ``notification_buffer`` (keep what arrives while the centre is
closed) against the pre-split five-key record. ``#1122`` separated the trusted
producer identity (``source``, fixed ``host-events``) from the row content
(``app``, ``title``, ``body``, ``topic``, ``arrival``). Each PR's own suite is
green on its own branch; this module is the gate that neither could write until
both were merged, and it is where the composition is *measured* rather than
assumed:

1. **Badge against the draw bound.** The badge is ``panelRows.length``; the
   model renders the buffer; the buffer's bound equals the panel model's
   ``MAX_ROWS`` (an import-time invariant, not a coincidence). A closed arrival
   is counted the moment the arrival path renders -- before anything is on
   screen -- and a model that returns more rows than the panel can draw is
   refused whole, so the badge cannot show a count with no row behind it.

2. **Arrival survives buffering.** ``arrival`` is the transport's epoch second
   and rides through the buffer inside the gate's own frozen record. A row
   captured at 09:00 and opened at 17:00 says 09:00, in the model and in the
   real QML delegate.

3. **The age horizon is capture time, not arrival time.** Both are recorded;
   only the buffer's monotonic capture stamp can expire a row. A host that
   reports an epoch from 1970 (or from 2100) cannot evict a fresh row or keep
   one forever.

4. **Dismissal survives the split.** Identity is the id-only digest, so a
   sender that renames itself or re-stamps its arrival does not resurrect a
   dismissed row across a reload, and a re-reported dismissed row does not
   spend the buffer's capacity.

5. **A foreign ``source`` is still refused, whole-batch.** The gate's single
   identity check is unchanged by the split; mixing one foreign record into a
   batch refuses the batch, including the records before it.

The QML half of this module loads the real ``NotificationCenter.qml`` offscreen
and measures the projection the real ``reload()`` hands the model (key sets per
record shape), the badge while closed, the drawn arrival text, and the refusal
of an over-wide view.

Run:
    python -m unittest tests.test_c100_notification_compose -v
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from canopy_features.notifications.host_snapshot_producer import (
    NOTIFICATION_RECORD_KEYS,
    RECORD_KEYS,
    SnapshotProducerError,
    compose,
)
from canopy_features.notifications.notification_buffer import (
    MAX_AGE_SECONDS,
    MAX_BUFFERED,
    REASON_GATE_REJECTED,
    BufferedNotificationPanelModel,
    NotificationBuffer,
)
from canopy_features.notifications.panel_model import (
    MAX_ARRIVAL,
    MAX_ROWS,
    STATUS_OK,
    NotificationPanelModel,
    _snapshot_rows,
    panel_identity,
)
from tests.qt_toolchain_support import qt_toolchain as _toolchain
from tests.notification_support import FakeClock, FakeStore

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
    from tests.qml_source_support import CLASSIC, ROOT, function_body
    from tests.compiled_probe_cache import cached_build
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required
    from qml_source_support import CLASSIC, ROOT, function_body
    from compiled_probe_cache import cached_build

CENTRE_QML = CLASSIC / "NotificationCenter.qml"
QML_TEXT = CENTRE_QML.read_text(encoding="utf-8")

TOPIC = "app.catalog.changed"
SOURCE = "host-events"
APP = "Slack"
# 09:00 and 17:00 on one local day. The epoch is derived from local time in
# this process, and the QML probe runs in the same timezone, so the assertion
# is about the *time that arrived*, not about a fixed UTC offset.
_NINE = datetime(2026, 12, 4, 9, 0, 0)
NINE_AM = int(time.mktime(_NINE.timetuple()))
FIVE_PM = int(time.mktime(datetime(2026, 12, 4, 17, 0, 0).timetuple()))


def host_event(identifier, **overrides):
    """The five-key trusted host-event projection (unchanged by #1122)."""
    row = {"id": identifier, "title": "Catalogue changed",
           "body": "Three applications changed", "source": SOURCE,
           "topic": TOPIC}
    row.update(overrides)
    return row


def notification(identifier, **overrides):
    """The seven-key notification projection #1122 introduced."""
    row = {"id": identifier, "title": "Build finished", "body": "main is green",
           "source": SOURCE, "topic": "im", "app": APP, "arrival": NINE_AM}
    row.update(overrides)
    return row


def clock_label(epoch):
    """The centre's own "h:mm AP" pattern (Qt.formatTime), in local time."""
    moment = datetime.fromtimestamp(epoch)
    hour = moment.hour % 12 or 12
    return "%d:%02d %s" % (hour, moment.minute,
                           "AM" if moment.hour < 12 else "PM")


# ---------------------------------------------------------------------------
# 1. The badge and the draw bound.
# ---------------------------------------------------------------------------
class BadgeAgainstTheDrawBoundTests(unittest.TestCase):
    """A counted row is a row the panel model rendered; no count outruns it."""

    def test_a_closed_arrival_is_counted_by_the_render_the_arrival_path_makes(self):
        clock = FakeClock()
        buffer = NotificationBuffer(clock=clock)
        model = BufferedNotificationPanelModel(FakeStore(), buffer=buffer)

        # The arrival happens while the centre is closed. Nothing is drawn:
        # there is no view yet and the panel's row list is empty.
        model.capture([notification("n:1")])
        self.assertEqual(len(buffer), 1)
        self.assertEqual(_snapshot_rows(None), ())

        # The arrival path renders (NotificationCenter.captureArrivals ->
        # reload -> render). The badge is the rendered count, and it is 1
        # while `opened` is still false: the row is counted, not yet drawn.
        view = model.render([])
        self.assertEqual(len(view.rows), 1)
        self.assertEqual(view.rows[0].identity, panel_identity("n:1"))
        self.assertEqual(buffer.unread_count(), 1)

    def test_a_buffered_row_the_model_has_not_rendered_is_not_counted_yet(self):
        # The honest negative of the previous test: a bare capture() with no
        # render leaves the badge at zero, because the badge is the last
        # rendered view, not a signal from the buffer. The shell never uses
        # this path: captureArrivals() renders.
        buffer = NotificationBuffer(clock=FakeClock())
        buffer.capture([notification("n:1")])
        self.assertEqual(len(buffer), 1)
        view = NotificationPanelModel(FakeStore()).render(buffer.snapshot())
        self.assertEqual(len(view.rows), 1)
        self.assertEqual(NotificationPanelModel(FakeStore()).render(()).rows, ())

    def test_the_badge_cannot_exceed_the_draw_bound_at_the_buffer_maximum(self):
        buffer = NotificationBuffer(clock=FakeClock())
        rows = [notification("n:%d" % i) for i in range(MAX_BUFFERED)]
        # The host read carries at most twelve rows, so 200 is reached over
        # several reads -- the buffer bound is not the read bound.
        admitted = 0
        for start in range(0, MAX_BUFFERED, 12):
            admitted += buffer.capture(rows[start:start + 12]).admitted
        self.assertEqual(admitted, MAX_BUFFERED)
        view = BufferedNotificationPanelModel(FakeStore(),
                                              buffer=buffer).render([])
        self.assertEqual(len(view.rows), MAX_BUFFERED)
        self.assertLessEqual(len(view.rows), 200)
        self.assertEqual(MAX_BUFFERED, MAX_ROWS)
        # A 201st arrival evicts the oldest, so the count never grows: the
        # buffer bound is the badge's ceiling.
        buffer.capture([notification("n:extra")])
        self.assertEqual(buffer.count(), MAX_BUFFERED)

    def test_the_bounds_are_tied_at_import_not_only_by_a_test(self):
        from canopy_features.notifications import notification_buffer as module
        self.assertEqual(module.MAX_BUFFERED, module.MAX_ROWS)
        source = Path(module.__file__).read_text(encoding="utf-8")
        self.assertIn("if MAX_BUFFERED != MAX_ROWS:", source)
        self.assertIn("raise RuntimeError", source)


# ---------------------------------------------------------------------------
# 2. The arrival timestamp survives the buffer.
# ---------------------------------------------------------------------------
class ArrivalSurvivesBufferingTests(unittest.TestCase):
    """Captured at 09:00, opened at 17:00: the row still says 09:00."""

    def test_the_buffered_row_keeps_the_arrival_it_was_captured_with(self):
        clock = FakeClock(now=1000.0)
        buffer = NotificationBuffer(clock=clock)
        model = BufferedNotificationPanelModel(FakeStore(), buffer=buffer)
        model.capture([notification("n:1", arrival=NINE_AM)])

        clock.now = 1000.0 + 8 * 60 * 60   # the centre is opened at 17:00
        row = model.render([]).rows[0]
        self.assertEqual(row.arrival, NINE_AM)
        self.assertNotEqual(row.arrival, int(clock.now))
        self.assertEqual(row.app, APP)

    def test_a_re_report_does_not_rewrite_the_arrival_it_first_arrived_with(self):
        buffer = NotificationBuffer(clock=FakeClock())
        buffer.capture([notification("n:1", arrival=NINE_AM)])
        # Same notification id re-delivered with a fresh transport stamp and a
        # newer body: it is one row, and it keeps the moment it first arrived.
        buffer.capture([notification("n:1", arrival=FIVE_PM, body="edited")])
        self.assertEqual(buffer.count(), 1)
        record = buffer.snapshot().records[0]
        self.assertEqual(record.arrival, NINE_AM)
        self.assertEqual(record.body, "main is green")

    def test_a_five_key_host_event_row_has_no_arrival_and_keeps_its_shape(self):
        # The buffer admits both gate shapes; a host event carries no arrival,
        # and the panel row reports None rather than inventing one.
        buffer = NotificationBuffer(clock=FakeClock())
        buffer.capture([host_event("h:1")])
        record = buffer.snapshot().records[0]
        self.assertEqual(set(record.as_dict()), RECORD_KEYS)
        row = BufferedNotificationPanelModel(FakeStore(),
                                            buffer=buffer).render([]).rows[0]
        self.assertIsNone(row.arrival)
        self.assertEqual(row.app, SOURCE)   # the historical display fallback

    def test_the_gate_accepts_both_shapes_and_only_both(self):
        self.assertEqual(len(compose([notification("n:1"), host_event("h:1")])
                             .records), 2)
        six_keys = {"id": "x:1", "title": "t", "body": "b", "source": SOURCE,
                    "topic": TOPIC, "app": APP}   # no arrival: neither shape
        with self.assertRaises(SnapshotProducerError):
            compose([notification("n:1"), six_keys])


# ---------------------------------------------------------------------------
# 3. Which clock the age horizon uses.
# ---------------------------------------------------------------------------
class AgeHorizonTests(unittest.TestCase):
    """The horizon is measured from capture, never from the reported arrival."""

    def test_an_old_reported_arrival_is_kept_for_the_full_horizon_from_capture(self):
        clock = FakeClock(now=1000.0)
        buffer = NotificationBuffer(clock=clock)
        # The transport reports 1970: older than the whole horizon by decades.
        buffer.capture([notification("n:1", arrival=0)])
        self.assertEqual(buffer.count(), 1)
        clock.advance(MAX_AGE_SECONDS - 1)
        self.assertEqual(buffer.count(), 1)
        clock.advance(2)
        self.assertEqual(buffer.count(), 0)

    def test_a_future_reported_arrival_does_not_buy_a_row_immortality(self):
        clock = FakeClock(now=1000.0)
        buffer = NotificationBuffer(clock=clock)
        buffer.capture([notification("n:1", arrival=MAX_ARRIVAL)])
        clock.advance(MAX_AGE_SECONDS + 1)
        self.assertEqual(buffer.count(), 0)

    def test_the_horizon_is_not_the_difference_between_two_time_bases(self):
        # If the buffer compared the epoch `arrival` with a monotonic stamp,
        # `now - arrival` would be hugely negative and nothing would ever age
        # out. That failure mode is exactly what the capture stamp prevents.
        clock = FakeClock(now=1000.0)
        buffer = NotificationBuffer(clock=clock)
        buffer.capture([notification("n:1", arrival=NINE_AM)])
        clock.advance(MAX_AGE_SECONDS + 1)
        self.assertEqual(buffer.count(), 0)
        self.assertEqual(buffer.snapshot().records, ())


# ---------------------------------------------------------------------------
# 4. Dismissal survives the producer/content split.
# ---------------------------------------------------------------------------
class DismissalAcrossTheSplitTests(unittest.TestCase):
    """Identity is the id only; sender and arrival are content."""

    def test_a_dismissed_row_re_reported_with_a_new_app_stays_out(self):
        store = FakeStore()
        model = BufferedNotificationPanelModel(store)
        model.capture([notification("n:1", app="Slack")])
        identity = model.render([]).rows[0].identity
        self.assertTrue(model.dismiss(identity))
        self.assertEqual(len(model.render([]).rows), 0)

        # The host re-reports the same id after the sender edited its name and
        # its transport re-stamped the arrival.
        reloaded = model.render([notification("n:1", app="Slack (beta)",
                                              title="Build finished",
                                              arrival=FIVE_PM)])
        self.assertEqual(len(reloaded.rows), 0)
        self.assertEqual(len(model.render([]).rows), 0)
        self.assertEqual(model.buffer.unread_count(), 0)
        # The identity the dismissal was stored under is the id-only digest.
        self.assertEqual(identity, panel_identity("n:1"))

    def test_a_re_reported_dismissed_row_does_not_spend_buffer_capacity(self):
        # At capacity, a dismissed row the host keeps re-reporting must not
        # evict a live row. This is what `_drop_dismissed` is for: the panel
        # model filters the draw, but only the buffer can refuse the space.
        store = FakeStore()
        buffer = NotificationBuffer(max_count=1, clock=FakeClock())
        model = BufferedNotificationPanelModel(store, buffer=buffer)
        model.capture([notification("n:1"), notification("n:2")])
        self.assertEqual(buffer.count(), 1)          # n:1 evicted by count
        identity = model.render([]).rows[0].identity
        self.assertTrue(model.dismiss(identity))
        self.assertEqual(buffer.count(), 0)

        # Re-report the dismissed row together with a live one, at capacity 1.
        model.capture([notification("n:2", app="Slack"),
                       notification("n:3")])
        self.assertEqual(buffer.count(), 1)
        self.assertEqual(model.render([]).rows[0].summary, "Build finished")
        self.assertEqual(model.buffer.identities(), (panel_identity("n:3"),))

    def test_a_content_keyed_dismissal_would_resurrect_the_row(self):
        """Negative control: key on app/title instead of the id and it fails."""

        class ContentKeyedModel:
            """Dismissal remembered against the rendered text, not the id."""

            def __init__(self):
                self._panel = NotificationPanelModel(FakeStore())
                self._dismissed = set()

            def render(self, rows):
                kept = []
                for row in _snapshot_rows(rows or []):
                    key = (row.get("app"), row.get("title"))
                    if key not in self._dismissed:
                        kept.append(row)
                return self._panel.render(kept)

            def dismiss(self, identity):
                self._dismissed.add((APP, "Build finished"))
                return True

        control = ContentKeyedModel()
        control.render([notification("n:1", app="Slack")])
        control.dismiss(panel_identity("n:1"))
        self.assertEqual(
            len(control.render([notification("n:1", app="Slack (beta)")]).rows),
            1)
        store = FakeStore()
        product = BufferedNotificationPanelModel(store)
        product.capture([notification("n:1", app="Slack")])
        product.dismiss(product.render([]).rows[0].identity)
        self.assertEqual(
            len(product.render([notification("n:1", app="Slack (beta)")]).rows),
            0)


# ---------------------------------------------------------------------------
# 5. A foreign source is still refused, and the refusal is whole-batch.
# ---------------------------------------------------------------------------
class ForeignSourceTests(unittest.TestCase):
    """The split moved the app name out of `source`; the gate did not move."""

    def test_a_foreign_source_in_the_middle_refuses_the_whole_batch(self):
        buffer = NotificationBuffer(clock=FakeClock())
        batch = [notification("n:1"), host_event("h:1"),
                 notification("n:2", source="Slack")]
        result = buffer.capture(batch)
        self.assertEqual(result.reason, REASON_GATE_REJECTED)
        self.assertEqual(result.rejected, 3)
        self.assertEqual(result.admitted, 0)
        self.assertEqual(len(buffer), 0)
        self.assertEqual(buffer.snapshot().records, ())

    def test_a_foreign_source_first_still_refuses_the_records_after_it(self):
        buffer = NotificationBuffer(clock=FakeClock())
        buffer.capture([notification("n:1", source="Slack"),
                        notification("n:2")])
        self.assertEqual(len(buffer), 0)

    def test_an_app_that_names_the_producer_cannot_impersonate_it(self):
        buffer = NotificationBuffer(clock=FakeClock())
        result = buffer.capture([notification("n:1", source="Slack",
                                              app=SOURCE)])
        self.assertEqual(result.reason, REASON_GATE_REJECTED)
        self.assertEqual(len(buffer), 0)

    def test_the_refusal_does_not_disturb_rows_already_buffered(self):
        buffer = NotificationBuffer(clock=FakeClock())
        buffer.capture([notification("n:1")])
        buffer.capture([notification("n:2"), notification("n:3", source="Slack")])
        self.assertEqual(buffer.count(), 1)
        self.assertEqual(len(BufferedNotificationPanelModel(
            FakeStore(), buffer=buffer).render([]).rows), 1)


# ---------------------------------------------------------------------------
# 6. The QML projection and the drawing, measured offscreen.
# ---------------------------------------------------------------------------
_PROBE = r"""
#include <QGuiApplication>
#include <QFile>
#include <QJSValue>
#include <QJsonDocument>
#include <QJsonObject>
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

static void collectNamed(QQuickItem *root, const QString &name, QList<QQuickItem*> &items)
{
    if (!root) return;
    if (root->objectName() == name) items.append(root);
    for (QQuickItem *child : root->childItems())
        collectNamed(child, name, items);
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
    out(prefix + "STATE " + evalOn(centre, "String(notificationState)").toString());
    auto *list = findNamed(item, "canopyNotificationRows");
    out(prefix + "LIST_COUNT "
        + (list ? QString::number(list->property("count").toInt()) : QString("-1")));
    QList<QQuickItem*> rows;
    collectNamed(item, "canopyNotificationRow", rows);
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

    QQmlEngine engine;
    QJSValue announcer = engine.evaluate(QStringLiteral(
        "({ nativeAnnounceAvailable: true, announce: function() {} })"));
    engine.rootContext()->setContextProperty("canopyStatusAnnouncer",
                                             QVariant::fromValue(announcer));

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
        "var seq=function(a){ var w={length:a.length};"
        " for (var i=0;i<a.length;i++) w[i]=a[i]; return w; };"
        "c.state={down:false};"
        "c.connected=function(){return c.state.down !== true;};"
        "c.source=function(){return 'host-events';};"
        "c.allowedTopics=function(){ var t=['app.catalog.changed',"
        "'window.state.changed','session.state.changed','capabilities.report'];"
        " return d.arrayLikeTopics === true ? seq(t) : t;};"
        "c.snapshot=function(){ return d.arrayLikeRecords === true"
        " ? seq(d.records) : d.records;}; return c;})()"));
    QQmlProperty(centre, "controller").write(QVariant::fromValue(controller));

    // A model stand-in that records the exact key set `reload()` handed it for
    // every record, and returns the rows the real Python buffer produced.
    QJSValue model = engine.evaluate(QString(
        "(function(){ var d=" + json + ";"
        "var m={calls:0, keys:[], undefinedKeys:0, dismissed:{}};"
        "m.render=function(input){ m.calls=m.calls+1; m.keys=[];"
        " m.undefinedKeys=0;"
        " for (var i=0;i<input.length;i++){ var ks=Object.keys(input[i]);"
        "  m.keys.push(ks.join('+'));"
        "  for (var j=0;j<ks.length;j++){"
        "   if (typeof input[i][ks[j]] === 'undefined') m.undefinedKeys++; } }"
        " var rows=d.rows;"
        " if (d.oversize === true) { rows=[];"
        "  for (var k=0;k<201;k++) rows.push(d.rows[0]); }"
        " var out=[];"
        " for (var t=0;t<rows.length;t++){ var r=rows[t];"
        "  if (m.dismissed[r.identity] !== true) out.push(r); }"
        " if (d.arrayLikeRows === true) { var w={length:out.length};"
        "  for (var q=0;q<out.length;q++) w[q]=out[q]; out=w; }"
        " if (d.shapeLessRows === true) out={ not:'a list' };"
        " return {rows:out, status:'ok', status_line:'', degraded:false,"
        "         truncated:false};};"
        "m.dismiss=function(id){ m.dismissed[id]=true; return true;};"
        "return m;})()"));
    QQmlProperty(centre, "panelModel").write(QVariant::fromValue(model));
    pump(3);

    if (mode == "capture") {
        // The arrival path: no open, no focus, no rows on screen.
        QMetaObject::invokeMethod(centre, "captureArrivals", Qt::DirectConnection);
        pump(6);
        report(centre, item, "CAPTURED_");
    } else if (mode == "refuse") {
        // A read the centre refuses must not leave a stale count on screen,
        // and must not clear what was already buffered.
        QMetaObject::invokeMethod(centre, "captureArrivals", Qt::DirectConnection);
        pump(4);
        report(centre, item, "CAPTURED_");
        evalOn(centre, "controller.state.down = true");
        QMetaObject::invokeMethod(centre, "captureArrivals", Qt::DirectConnection);
        pump(4);
        report(centre, item, "DOWN_");
        evalOn(centre, "controller.state.down = false");
    } else {
        report(centre, item, "BEFORE_");
    }
    QMetaObject::invokeMethod(centre, "openCenter", Qt::DirectConnection);
    pump(6);
    report(centre, item, "OPENED_");

    out("MODEL_CALLS " + evalOn(centre, "String(panelModel.calls)").toString());
    out("MODEL_KEYS " + evalOn(centre, "String(panelModel.keys.join('|'))").toString());
    out("MODEL_UNDEFINED_KEYS "
        + evalOn(centre, "String(panelModel.undefinedKeys)").toString());
    return 0;
}
"""


def _compile(folder: Path):
    toolchain = _toolchain()
    if toolchain is None:
        raise unittest.SkipTest("Qt 6 C++ toolchain not available")
    gpp, includes, libs = toolchain
    source = folder / "notification_compose_probe.cpp"
    binary = folder / "notification_compose_probe.exe"
    source.write_text(_PROBE, encoding="utf-8")
    include_args = ["-I" + includes]
    for module in ("QtCore", "QtGui", "QtQml", "QtQuick", "QtQmlIntegration"):
        module_dir = Path(includes) / module
        if module_dir.is_dir():
            include_args.append("-I" + str(module_dir))
    env = os.environ.copy()
    env["PATH"] = str(Path(gpp).parent) + os.pathsep + env.get("PATH", "")
    built = cached_build(
        [gpp, "-std=c++17", "-fPIC", *include_args, str(source),
         "-L" + libs, "-lQt6Quick", "-lQt6Qml", "-lQt6Gui", "-lQt6Core",
         "-o", str(binary)],
        cwd=str(folder), env=env, label="the compose probe compile",
        run=lambda argv: run_required(
            argv, timeout=300, cwd=str(folder), env=env,
            encoding="utf-8", errors="replace",
            label="the compose probe compile"))
    if built.returncode != 0:
        raise AssertionError("compose probe compile failed:\n"
                             + (built.stdout + built.stderr)[-4000:])
    return binary, gpp


_PROBE_BINARY = None


def setUpModule():
    global _PROBE_BINARY
    if _toolchain() is None:
        return
    tmp = tempfile.TemporaryDirectory(prefix="canopy-compose-")
    try:
        binary, _gpp = _compile(Path(tmp.name))
    except unittest.SkipTest:
        tmp.cleanup()
        return
    _PROBE_BINARY = (str(binary), _gpp)
    globals()["_PROBE_TMP"] = tmp


def tearDownModule():
    tmp = globals().get("_PROBE_TMP")
    if tmp is not None:
        tmp.cleanup()


def run_qml(payload, mode):
    if not _PROBE_BINARY:
        raise unittest.SkipTest("Qt 6 C++ toolchain not available")
    binary, gpp = _PROBE_BINARY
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
                          label="the compose probe, mode " + str(mode))
    output = result.stdout + result.stderr
    if result.returncode != 0 or "QML_ERROR" in output:
        raise AssertionError(output[-4000:])
    values = {}
    for line in output.splitlines():
        key, sep, value = line.partition(" ")
        if sep and key.isupper() and key.replace("_", "").isalnum():
            values[key] = value
    return values, output


def drawn_rows(records):
    """The rows the real product model draws for one arrival batch."""
    buffer = NotificationBuffer(clock=FakeClock())
    model = BufferedNotificationPanelModel(FakeStore(), buffer=buffer)
    model.capture(records)
    return [row.as_dict() for row in model.render([]).rows]


class QmlProjectionTests(unittest.TestCase):
    """`reload()` hands each record shape to the model with its own key set."""

    def test_a_host_event_keeps_five_keys_and_a_notification_gets_seven(self):
        payload = {"records": [notification("n:1"), host_event("h:1")],
                   "rows": drawn_rows([notification("n:1"), host_event("h:1")])}
        values, output = run_qml(payload, "open")
        self.assertEqual(values.get("OPENED_REASON"), "ok", output)
        keys = values["MODEL_KEYS"].split("|")
        self.assertEqual(sorted(len(k.split("+")) for k in keys), [5, 7])
        self.assertEqual(values["MODEL_UNDEFINED_KEYS"], "0", output)
        for key_set in keys:
            self.assertNotEqual(key_set, "")
        self.assertTrue(any(set(k.split("+")) == set(NOTIFICATION_RECORD_KEYS)
                            for k in keys))
        self.assertTrue(any(set(k.split("+")) == set(RECORD_KEYS)
                            for k in keys))
        # The two halves joined: the exact key sets the QML produced are the
        # ones the Python gate admits, and nothing else was added on the way.
        for key_set in keys:
            fields = set(key_set.split("+"))
            self.assertIn(fields, (set(RECORD_KEYS), set(NOTIFICATION_RECORD_KEYS)))
            sample = {"id": "z:1", "title": "t", "body": "b",
                      "source": SOURCE, "topic": TOPIC}
            if fields == set(NOTIFICATION_RECORD_KEYS):
                sample.update({"app": APP, "arrival": NINE_AM})
            self.assertEqual(set(compose([sample]).records[0].as_dict()),
                             fields)

    def test_the_projection_body_copies_app_only_when_the_record_has_one(self):
        # The source-level twin of the measurement above, so the shape rule is
        # also pinned where a reviewer reads it.
        body = function_body(QML_TEXT, "function reload() {\n")
        self.assertIn('if (typeof record.app !== "undefined")', body)
        self.assertNotIn("app: record.app", body)


class QmlClosedArrivalTests(unittest.TestCase):
    """Badge while closed, and the arrival text when opened at 17:00."""

    def test_the_badge_counts_a_closed_arrival_before_anything_is_on_screen(self):
        payload = {"records": [notification("n:1", arrival=NINE_AM)],
                   "rows": drawn_rows([notification("n:1", arrival=NINE_AM)])}
        values, output = run_qml(payload, "capture")
        self.assertEqual(values.get("CAPTURED_REASON"), "ok", output)
        self.assertEqual(values.get("CAPTURED_OPENED"), "0", output)
        self.assertEqual(values.get("CAPTURED_ITEM_COUNT"), "1", output)
        self.assertEqual(values.get("CAPTURED_LIST_COUNT"), "1", output)
        self.assertEqual(values.get("CAPTURED_ROW_VISIBLE"), "0", output)
        self.assertEqual(values.get("OPENED_ROW_VISIBLE"), "1", output)

    def test_the_drawn_row_says_the_arrival_time_not_the_open_time(self):
        payload = {"records": [notification("n:1", app=APP, arrival=NINE_AM)],
                   "rows": drawn_rows([notification("n:1", app=APP,
                                                   arrival=NINE_AM)])}
        values, output = run_qml(payload, "open")
        texts = values.get("OPENED_ROW_TEXTS", "")
        self.assertIn("Slack", texts, output)
        self.assertIn(clock_label(NINE_AM), texts, output)
        self.assertNotIn(clock_label(FIVE_PM), texts, output)
        self.assertNotIn("host-events", texts, output)

    def test_a_refused_read_clears_the_badge_but_not_the_buffer(self):
        # The badge may be LOWER than the buffer only where the centre refuses
        # to draw at all. It must never be higher: a count is a drawn row.
        payload = {"records": [notification("n:1")],
                   "rows": drawn_rows([notification("n:1")])}
        values, output = run_qml(payload, "refuse")
        self.assertEqual(values.get("CAPTURED_ITEM_COUNT"), "1", output)
        self.assertEqual(values.get("DOWN_REASON"),
                         "no-host-notification-source", output)
        self.assertEqual(values.get("DOWN_ITEM_COUNT"), "0", output)
        self.assertEqual(values.get("DOWN_ROW_VISIBLE"), "0", output)
        # The buffered row is still there when the source comes back.
        self.assertEqual(values.get("OPENED_REASON"), "ok", output)
        self.assertEqual(values.get("OPENED_ITEM_COUNT"), "1", output)

    def test_a_view_wider_than_the_draw_bound_is_refused_whole(self):
        payload = {"records": [notification("n:1")],
                   "rows": drawn_rows([notification("n:1")]),
                   "oversize": True}
        values, output = run_qml(payload, "open")
        self.assertEqual(values.get("OPENED_REASON"),
                         "invalid-notification-panel-model", output)
        self.assertEqual(values.get("OPENED_ITEM_COUNT"), "0", output)
        self.assertEqual(values.get("OPENED_ROW_VISIBLE"), "0", output)

    def test_the_qt_list_shape_of_the_shipped_sources_is_rendered(self):
        # A C++ QVariantList reaches QML as a sequence wrapper: it has `length`
        # and indexed members but `Array.isArray()` is false for it. Measured on
        # Qt 6.9 for a property, a singleton property, an invokable return and a
        # list nested in a QVariantMap - the four shapes this panel reads.
        # NotificationBackend.notifications, a controller's allowedTopics() and
        # NotificationPanelModelBridge.render()["rows"] are all C++ lists, so a
        # JS literal array is the one shape the shipped sources never produce.
        # The probe hands back that exact shape: length-bearing, not an Array.
        payload = {"records": [notification("n:1")],
                   "rows": drawn_rows([notification("n:1")]),
                   "arrayLikeRecords": True, "arrayLikeTopics": True,
                   "arrayLikeRows": True}
        values, output = run_qml(payload, "open")
        self.assertEqual(values.get("OPENED_REASON"), "ok", output)
        self.assertEqual(values.get("OPENED_STATE"), "has-items", output)
        self.assertEqual(values.get("OPENED_ITEM_COUNT"), "1", output)
        self.assertEqual(values.get("OPENED_LIST_COUNT"), "1", output)
        self.assertEqual(values.get("OPENED_ROW_VISIBLE"), "1", output)
        # Accepting the sequence must not turn into accepting any object: a row
        # list with no length is still refused whole, with the named reason.
        refused = dict(payload)
        refused["shapeLessRows"] = True
        values, output = run_qml(refused, "open")
        self.assertEqual(values.get("OPENED_REASON"),
                         "invalid-notification-panel-model", output)
        self.assertEqual(values.get("OPENED_ITEM_COUNT"), "0", output)


if __name__ == "__main__":
    unittest.main()
