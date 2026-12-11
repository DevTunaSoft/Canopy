"""What the notification centre does when a row is dismissed, measured.

Two findings from the interaction audit (#1312) were handed on: after the last
row is dismissed the all-dismissed sentence was **drawn twice** - once in the
caption and again in the card - and **nothing reached the accessible layer** when
a row was dismissed, so a screen reader user got no confirmation at all.

This module measures the real component, not a description of it:

* ``prototype/classic/NotificationCenter.qml`` is loaded into a live
  ``QQmlEngine``/``QQuickWindow`` (``QT_QPA_PLATFORM=offscreen``,
  ``QT_QUICK_CONTROLS_STYLE=Basic``), parented to the window content item and
  driven through the entry point the shell uses - ``openCenter()``.
* The two contract shapes are injected exactly as ``Main.qml`` injects them: a
  connected trusted controller (``connected()`` / ``source()`` /
  ``allowedTopics()`` / ``snapshot()``) and a panel model (``render()`` /
  ``dismiss()`` over a 64-hex identity).
* The dismiss control is clicked with a real ``QMouseEvent`` press and release
  at the button's own centre, delivered through ``QQuickWindow``'s mouse path.
* The accessible side is the real ``QAccessible`` layer: an update handler
  records every ``Announcement`` message and every ``Alert`` source the
  platform bridge would consume, and the rendered labels are read through
  ``QAccessibleInterface`` (``role``, ``Name``).  AT-SPI and a screen reader are
  not exercised; there is no guest here.
* ``canopyStatusAnnouncer`` is the C++ bridge from ``main.cpp``, body unchanged:
  the only thing this probe supplies is its compile-time answer to
  ``nativeAnnounceAvailable``, so both branches of the same guarded call are
  measured on one Qt (6.12 here, where the product takes the native branch).

Measured facts, per run: the panel state and rendered count, how many *visible*
text items carry the state sentence, which item holds focus afterwards, and
which announcement - if any - reached the accessible layer.

Run with::

    python -m unittest tests.test_c100_notification_dismiss_announcement -v
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from tests.compiled_probe_cache import cached_build
from tests.qt_toolchain_support import build_failure_report, toolchain_env
from tests.qt_toolchain_support import qt_toolchain as _toolchain

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
CENTRE_QML = CLASSIC / "NotificationCenter.qml"

#: The sentences the panel composes.  Named here because the next change to the
#: panel will pin them; the assertion below reads them back from the component.
ALL_DISMISSED_SENTENCE = "No current notifications — 1 dismissed"
DISMISS_LAST = "Dismissed Deploy finished — no notifications left"
DISMISS_ONE_OF_TWO = "Dismissed Deploy finished — 1 notification left"
DISMISS_ALL = "Dismissed all notifications — no notifications left"


def row_identity(label: str) -> str:
    """A stable 64-hex identity, the shape the panel model emits."""
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def rendered_row(app: str, summary: str, body: str) -> dict:
    """One row of the panel model's rendered view."""
    return {
        "identity": row_identity(summary),
        "app": app,
        "summary": summary,
        "body": body,
        "topic": "app.catalog.changed",
        "reason": "host-event",
        "dismiss_available": True,
        "arrival": 1700000000,
    }


def host_record(index: int, summary: str, body: str) -> dict:
    """One bounded notification record on the trusted host snapshot."""
    return {
        "id": "notice-%d" % index,
        "source": "host-events",
        "app": "Files",
        "title": summary,
        "body": body,
        "topic": "app.catalog.changed",
        "arrival": 1700000000,
    }


def payload(rows, mode="row", dismiss_returns=True):
    return {
        "records": [host_record(i, r["summary"], r["body"])
                    for i, r in enumerate(rows)],
        "rows": rows,
        "mode": mode,
        "dismiss_returns": dismiss_returns,
    }


PROBE = r"""
#include <QAccessible>
#include <QCoreApplication>
#include <QFile>
#include <QGuiApplication>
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

// The status announcement bridge from main.cpp, body unchanged.  Only its
// compile-time answer is supplied by the run, so a Qt that reports no native
// announce can be measured without a second toolchain.
class StatusAnnounceBridge final : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool nativeAnnounceAvailable READ nativeAnnounceAvailable CONSTANT)
public:
    explicit StatusAnnounceBridge(bool native, QObject *parent = nullptr)
        : QObject(parent), m_native(native) {}

    bool nativeAnnounceAvailable() const { return m_native; }

    Q_INVOKABLE void announce(QObject *item, const QString &text) {
        ++m_calls;
        m_item = item;
        m_text = text;
        const QString trimmed = text.trimmed();
        if (trimmed.isEmpty() || item == nullptr)
            return;
        QAccessibleEvent event(item, QAccessible::Alert);
        QAccessible::updateAccessibility(&event);
    }

    int calls() const { return m_calls; }
    QString itemName() const { return m_item ? m_item->objectName() : QString(); }
    QString text() const { return m_text; }

private:
    bool m_native;
    int m_calls = 0;
    QObject *m_item = nullptr;
    QString m_text;
};

// What the platform bridge would consume.  Announcement carries its message;
// the Alert path carries the node the platform reads.
struct Recorded {
    QString kind;
    QString source;
    QString name;
    QString message;
};
static QList<Recorded> g_events;

static void onAccessibleEvent(QAccessibleEvent *event)
{
    Recorded recorded;
    if (auto *announcement = dynamic_cast<QAccessibleAnnouncementEvent *>(event)) {
        recorded.kind = QStringLiteral("Announcement");
        recorded.message = announcement->message();
    } else if (event->type() == QAccessible::Alert) {
        recorded.kind = QStringLiteral("Alert");
    } else {
        return;  // layout, focus and state noise is not an announcement
    }
    if (QObject *object = event->object())
        recorded.source = object->objectName();
    if (QAccessibleInterface *iface = event->accessibleInterface())
        recorded.name = iface->text(QAccessible::Name);
    g_events.append(recorded);
}

static QQuickItem *findNamed(QQuickItem *root, const QString &name)
{
    if (!root) return nullptr;
    if (root->objectName() == name) return root;
    for (QQuickItem *child : root->childItems())
        if (QQuickItem *found = findNamed(child, name)) return found;
    return nullptr;
}

static void collectNamed(QQuickItem *root, const QString &name,
                         QList<QQuickItem*> &items)
{
    if (!root) return;
    if (root->objectName() == name) items.append(root);
    for (QQuickItem *child : root->childItems())
        collectNamed(child, name, items);
}

// How many VISIBLE text items draw exactly this sentence.  This is the
// duplicate measurement: a sentence drawn twice is two live items.
static int drawnCount(QQuickItem *root, const QString &sentence)
{
    if (!root) return 0;
    int count = 0;
    const QVariant text = root->property("text");
    if (text.isValid() && text.typeId() == QMetaType::QString
            && text.toString() == sentence && root->isVisible())
        ++count;
    for (QQuickItem *child : root->childItems())
        count += drawnCount(child, sentence);
    return count;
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

// A real pointer press and release through QQuickWindow's own mouse path.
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

static QString accessibleField(QQuickItem *item, bool name)
{
    if (!item) return QStringLiteral("-");
    QAccessibleInterface *iface = QAccessible::queryAccessibleInterface(item);
    if (!iface) return QStringLiteral("-");
    if (name) return iface->text(QAccessible::Name);
    return QString::number(int(iface->role()));
}

static void report(QObject *centre, QQuickItem *root, QQuickWindow &window,
                   const QString &prefix)
{
    const QString sentence = evalOn(centre, QStringLiteral("String(stateText)"))
            .toString();
    out(prefix + "STATE " + evalOn(centre, QStringLiteral("String(notificationState)"))
            .toString());
    out(prefix + "ITEM_COUNT "
        + evalOn(centre, QStringLiteral("String(itemCount)")).toString());
    out(prefix + "DELIVERED "
        + evalOn(centre, QStringLiteral("String(deliveredCount)")).toString());
    out(prefix + "SENTENCE " + sentence);

    QQuickItem *caption = findNamed(root, QStringLiteral("canopyNotificationCaption"));
    QQuickItem *card = findNamed(root, QStringLiteral("canopyNotificationAllDismissedLine"));
    out(prefix + "CAPTION_VISIBLE "
        + QString(caption && caption->isVisible() ? "1" : "0"));
    out(prefix + "CAPTION_TEXT "
        + (caption ? caption->property("text").toString() : QStringLiteral("-")));
    out(prefix + "CARD_VISIBLE " + QString(card && card->isVisible() ? "1" : "0"));
    out(prefix + "CARD_TEXT "
        + (card ? card->property("text").toString() : QStringLiteral("-")));
    out(prefix + "DRAWN_COUNT " + QString::number(drawnCount(root, sentence)));
    out(prefix + "CAPTION_A11Y_ROLE " + accessibleField(caption, false));
    out(prefix + "CAPTION_A11Y_NAME " + accessibleField(caption, true));
    out(prefix + "CARD_A11Y_ROLE " + accessibleField(card, false));
    out(prefix + "CARD_A11Y_NAME " + accessibleField(card, true));

    QList<QQuickItem*> rows;
    collectNamed(root, QStringLiteral("canopyNotificationRow"), rows);
    int visible = 0;
    for (QQuickItem *row : rows)
        if (row->isVisible()) ++visible;
    out(prefix + "ROW_VISIBLE " + QString::number(visible));

    QQuickItem *focus = window.activeFocusItem();
    out(prefix + "FOCUS_OBJ "
        + (focus ? focus->objectName() : QStringLiteral("-")));
    out(prefix + "FOCUS_A11Y_NAME " + accessibleField(focus, true));
}

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 4) return 2;
    const QString qmlPath = QString::fromLocal8Bit(argv[1]);
    const QString jsonPath = QString::fromLocal8Bit(argv[2]);
    const bool native = QString::fromLocal8Bit(argv[3]) == QStringLiteral("1");

    QFile file(jsonPath);
    if (!file.open(QIODevice::ReadOnly)) { out("JSON_READ_FAIL"); return 2; }
    const QString json = QString::fromUtf8(file.readAll());
    file.close();
    const QJsonObject data = QJsonDocument::fromJson(json.toUtf8()).object();
    const QString mode = data.value(QStringLiteral("mode")).toString();

    QAccessible::installUpdateHandler(&onAccessibleEvent);

    QQmlEngine engine;
    StatusAnnounceBridge bridge(native);
    engine.rootContext()->setContextProperty(QStringLiteral("canopyStatusAnnouncer"),
                                             &bridge);
    engine.rootContext()->setContextProperty(QStringLiteral("CANOPY_DISMISS_JSON"),
                                             json);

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
    auto *root = qobject_cast<QQuickItem *>(centre);
    if (!root) { out("NO_ITEM"); return 2; }
    root->setParentItem(window.contentItem());
    root->setWidth(window.width());
    root->setHeight(window.height());
    pump(3);

    out(QStringLiteral("NATIVE ") + (native ? QStringLiteral("1") : QStringLiteral("0")));

    QJSValue controller = engine.evaluate(QString(
        "(function(){ var d=" + json + "; var c={};"
        "c.connected=function(){return true;};"
        "c.source=function(){return 'host-events';};"
        "c.allowedTopics=function(){return ['app.catalog.changed',"
        "'window.state.changed','session.state.changed','capabilities.report'];};"
        "c.snapshot=function(){return d.records;}; return c;})()"));
    QQmlProperty(centre, QStringLiteral("controller")).write(QVariant::fromValue(controller));

    QJSValue model = engine.evaluate(QString(
        "(function(){ var d=" + json + "; var m={dismissed:{}};"
        "m.render=function(input){ var rows=[];"
        "for (var i=0;i<d.rows.length;i++){ var r=d.rows[i];"
        "if (m.dismissed[r.identity] !== true) rows.push(r);}"
        "return {rows:rows, status:'ok', status_line:'', degraded:false,"
        "truncated:false};};"
        "m.dismiss=function(id){ if (d.dismiss_returns !== true) return false;"
        "m.dismissed[id]=true; return true;};"
        "return m;})()"));
    QQmlProperty(centre, QStringLiteral("panelModel")).write(QVariant::fromValue(model));
    pump(3);

    report(centre, root, window, QStringLiteral("BEFORE_"));

    QMetaObject::invokeMethod(centre, "openCenter", Qt::DirectConnection);
    pump(6);
    report(centre, root, window, QStringLiteral("OPEN_"));

    // Only events raised from here on belong to the dismissal.
    g_events.clear();

    if (mode == QStringLiteral("row")) {
        QList<QQuickItem*> rows;
        collectNamed(root, QStringLiteral("canopyNotificationRow"), rows);
        QQuickItem *button = nullptr;
        for (QQuickItem *row : rows) {
            if (!row->isVisible()) continue;
            button = findNamed(row, QStringLiteral("canopyNotificationDismissButton"));
            if (button && button->isVisible()) break;
            button = nullptr;
        }
        out(QStringLiteral("DISMISS_CONTROL_FOUND ")
            + (button ? QStringLiteral("1") : QStringLiteral("0")));
        if (button) {
            const QPointF point = button->mapToScene(
                QPointF(button->width() / 2.0, button->height() / 2.0));
            clickAt(window, point.toPoint());
            pump(10);
        }
    } else if (mode == QStringLiteral("dismiss-all")) {
        QQuickItem *button = findNamed(root,
                                      QStringLiteral("canopyNotificationDismissAllButton"));
        out(QStringLiteral("DISMISS_CONTROL_FOUND ")
            + (button ? QStringLiteral("1") : QStringLiteral("0")));
        if (button) {
            const QPointF point = button->mapToScene(
                QPointF(button->width() / 2.0, button->height() / 2.0));
            clickAt(window, point.toPoint());
            pump(10);
        }
    }

    report(centre, root, window, QStringLiteral("AFTER_"));

    int announcements = 0, alerts = 0;
    QString announcementMessage, alertSource, alertName;
    for (const Recorded &event : g_events) {
        if (event.kind == QStringLiteral("Announcement")) {
            ++announcements;
            if (announcementMessage.isEmpty()) announcementMessage = event.message;
        } else {
            ++alerts;
            if (alertSource.isEmpty()) { alertSource = event.source; alertName = event.name; }
        }
    }
    out(QStringLiteral("ANN_COUNT ") + QString::number(announcements));
    out(QStringLiteral("ANN_MESSAGE ") + announcementMessage);
    out(QStringLiteral("ALERT_COUNT ") + QString::number(alerts));
    out(QStringLiteral("ALERT_SOURCE ") + alertSource);
    out(QStringLiteral("ALERT_NAME ") + alertName);
    out(QStringLiteral("BRIDGE_CALLS ") + QString::number(bridge.calls()));
    out(QStringLiteral("BRIDGE_TEXT ") + bridge.text());
    out(QStringLiteral("BRIDGE_ITEM ") + bridge.itemName());
    return 0;
}

#include "moc_probe.cpp"
"""


def _find_moc(include_dir: Path):
    """The moc that belongs to the Qt whose headers we compile against."""
    import shutil

    prefix = include_dir.resolve().parent.parent   # .../include/qt6 -> prefix
    for relative in ("share/qt6/bin/moc.exe", "share/qt6/bin/moc",
                     "lib/qt6/libexec/moc.exe", "lib/qt6/libexec/moc",
                     "bin/moc.exe", "bin/moc"):
        candidate = prefix / relative
        if candidate.is_file():
            return candidate
    found = shutil.which("moc") or shutil.which("moc6")
    if found:
        return Path(found)
    raise unittest.SkipTest("no moc next to the Qt 6 headers")


def _compile_probe(folder: Path):
    toolchain = _toolchain()
    if toolchain is None:
        raise unittest.SkipTest("Qt 6 C++ toolchain not available")
    gpp, includes, libs = toolchain
    moc = _find_moc(Path(includes))
    source = folder / "dismiss_announcement_probe.cpp"
    binary = folder / "dismiss_announcement_probe.exe"
    source.write_text(PROBE, encoding="utf-8")
    env = toolchain_env(gpp)
    built = run_required([str(moc), str(source), "-o", str(folder / "moc_probe.cpp")],
                         timeout=300, cwd=str(folder), env=env, encoding="utf-8",
                         errors="replace", label="moc for the dismissal probe")
    if built.returncode != 0:
        raise AssertionError("moc failed:\n" + (built.stdout + built.stderr)[-4000:])
    include_args = ["-I" + includes, "-I" + str(folder)]
    for module in ("QtCore", "QtGui", "QtQml", "QtQuick"):
        module_dir = Path(includes) / module
        if module_dir.is_dir():
            include_args.append("-I" + str(module_dir))
    compile_cmd = [gpp, "-std=c++17", "-fPIC", *include_args, str(source),
                   "-L" + libs, "-lQt6Quick", "-lQt6Qml", "-lQt6Gui",
                   "-lQt6Core", "-o", str(binary)]
    built = cached_build(
        compile_cmd, cwd=str(folder), env=env,
        label="g++ compiled notification dismissal probe",
        run=lambda argv: run_required(
            argv, 300, cwd=str(folder), text=False,
            label="g++ compiled notification dismissal probe", env=env))
    built.stdout = (built.stdout or b"") + (built.stderr or b"")
    if built.returncode != 0:
        # The toolchain is present -- this module is only reached because
        # qt_toolchain() returned one -- so a compile that fails is not a skip.
        raise AssertionError(build_failure_report(
            compile_cmd, built.stdout.decode("utf-8", "replace"),
            compiler=gpp, libs=libs, returncode=built.returncode,
            context="the notification dismissal probe did not build"))
    return binary, gpp


def _parse(output):
    values = {}
    for line in output.splitlines():
        key, sep, value = line.partition(" ")
        if sep and key.isupper() and key.replace("_", "").isalnum():
            values[key] = value
    return values


_PROBE = None


def setUpModule():
    global _PROBE
    if _toolchain() is None:
        return
    tmp = tempfile.TemporaryDirectory(prefix="canopy-dismiss-announce-")
    try:
        binary, gpp = _compile_probe(Path(tmp.name))
    except unittest.SkipTest:
        tmp.cleanup()
        return
    _PROBE = (str(binary), gpp)
    globals()["_PROBE_TMP"] = tmp


def _run(data, native=True):
    """Run the compiled probe once with one payload."""
    if not _PROBE:
        raise unittest.SkipTest("Qt 6 C++ toolchain not available")
    binary, gpp = _PROBE
    folder = Path(binary).parent
    path = folder / "payload.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    env = toolchain_env(gpp)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_FORCE_STDERR_LOGGING"] = "1"
    env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    env.pop("DISPLAY", None)
    result = run_required(
        [binary, str(CENTRE_QML), str(path), "1" if native else "0"],
        timeout=120, env=env, cwd=str(folder), encoding="utf-8",
        errors="replace",
        label="the notification dismissal probe")
    output = result.stdout + result.stderr
    if result.returncode != 0 or "QML_ERROR" in output or "EXPR_ERROR" in output:
        raise AssertionError(output[-4000:])
    values = _parse(output)
    values["_output"] = output
    return values


ONE_ROW = [rendered_row("Files", "Deploy finished", "build 42 is live")]
TWO_ROWS = ONE_ROW + [rendered_row("Mail", "Build failed", "3 tests are red")]


class DuplicateSentenceTests(unittest.TestCase):
    """The all-dismissed sentence is drawn once, in the card that owns it."""

    def test_the_last_dismissal_draws_one_state_sentence(self):
        values = _run(payload(ONE_ROW))
        output = values["_output"]
        self.assertEqual(values.get("AFTER_STATE"), "all-dismissed", output)
        self.assertEqual(values.get("AFTER_SENTENCE"), ALL_DISMISSED_SENTENCE, output)
        # Exactly one visible item draws it.  Before the fix this was 2: the
        # caption and the card both rendered stateText.
        self.assertEqual(values.get("AFTER_DRAWN_COUNT"), "1", output)
        self.assertEqual(values.get("AFTER_CARD_VISIBLE"), "1", output)
        self.assertEqual(values.get("AFTER_CARD_TEXT"), ALL_DISMISSED_SENTENCE,
                         output)
        self.assertEqual(values.get("AFTER_CAPTION_VISIBLE"), "0", output)

    def test_the_surviving_state_line_is_the_announced_node(self):
        values = _run(payload(ONE_ROW))
        output = values["_output"]
        # The card is the one live node that carries the sentence, and it is
        # what assistive technology reads for it.
        self.assertEqual(values.get("AFTER_CARD_A11Y_NAME"), ALL_DISMISSED_SENTENCE,
                         output)
        self.assertNotEqual(values.get("AFTER_CARD_A11Y_ROLE"), "-", output)
        # The caption keeps its text but is no longer drawn: a hidden duplicate
        # would still be a second node AT could reach.
        self.assertEqual(values.get("AFTER_CAPTION_VISIBLE"), "0", output)


class AnnouncementTests(unittest.TestCase):
    """A completed dismissal reaches the accessible layer exactly once."""

    def test_the_last_dismissal_announces_what_went_and_what_is_left(self):
        values = _run(payload(ONE_ROW), native=True)
        output = values["_output"]
        self.assertEqual(values.get("ANN_COUNT"), "1", output)
        self.assertEqual(values.get("ANN_MESSAGE"), DISMISS_LAST, output)
        # The native path is the shipping one on this Qt, so the C++ fallback
        # must not also fire: one dismissal, one announcement.
        self.assertEqual(values.get("BRIDGE_CALLS"), "0", output)
        self.assertEqual(values.get("ALERT_COUNT"), "0", output)

    def test_the_fallback_bridge_announces_on_the_state_line(self):
        values = _run(payload(ONE_ROW), native=False)
        output = values["_output"]
        self.assertEqual(values.get("NATIVE"), "0", output)
        self.assertEqual(values.get("BRIDGE_CALLS"), "1", output)
        self.assertEqual(values.get("BRIDGE_TEXT"), DISMISS_LAST, output)
        # The fallback raises Alert on a live node; the platform reads that
        # node's own name, which is the state line now on screen.
        self.assertEqual(values.get("ALERT_COUNT"), "1", output)
        self.assertEqual(values.get("ALERT_SOURCE"),
                         "canopyNotificationAllDismissedLine", output)
        self.assertEqual(values.get("ALERT_NAME"), ALL_DISMISSED_SENTENCE, output)
        self.assertEqual(values.get("ANN_COUNT"), "0", output)

    def test_dismissing_one_of_two_rows_focuses_and_names_the_survivor(self):
        values = _run(payload(TWO_ROWS), native=True)
        output = values["_output"]
        self.assertEqual(values.get("AFTER_STATE"), "has-items", output)
        self.assertEqual(values.get("AFTER_ITEM_COUNT"), "1", output)
        self.assertEqual(values.get("AFTER_ROW_VISIBLE"), "1", output)
        # Focus lands on the row that took the dismissed row's place, not Close.
        self.assertEqual(values.get("AFTER_FOCUS_OBJ"), "canopyNotificationRow",
                         output)
        self.assertEqual(values.get("AFTER_FOCUS_A11Y_NAME"),
                         "Build failed — 3 tests are red", output)
        # And the announcement must not claim the panel is empty.
        self.assertEqual(values.get("ANN_COUNT"), "1", output)
        self.assertEqual(values.get("ANN_MESSAGE"), DISMISS_ONE_OF_TWO, output)
        self.assertNotIn("no notifications left", values.get("ANN_MESSAGE", ""),
                         output)

    def test_a_refused_dismissal_announces_nothing(self):
        values = _run(payload(ONE_ROW, dismiss_returns=False), native=True)
        output = values["_output"]
        self.assertEqual(values.get("AFTER_ITEM_COUNT"), "1", output)
        self.assertEqual(values.get("AFTER_STATE"), "has-items", output)
        self.assertEqual(values.get("ANN_COUNT"), "0", output)
        self.assertEqual(values.get("ALERT_COUNT"), "0", output)
        self.assertEqual(values.get("BRIDGE_CALLS"), "0", output)

    def test_dismiss_all_announces_its_own_outcome_once(self):
        values = _run(payload(TWO_ROWS, mode="dismiss-all"), native=True)
        output = values["_output"]
        self.assertEqual(values.get("AFTER_STATE"), "all-dismissed", output)
        self.assertEqual(values.get("ANN_COUNT"), "1", output)
        self.assertEqual(values.get("ANN_MESSAGE"), DISMISS_ALL, output)
        self.assertEqual(values.get("AFTER_DRAWN_COUNT"), "1", output)


class SourceContractTests(unittest.TestCase):
    """The sentences the next change will pin, read from the component."""

    def setUp(self):
        self.qml = CENTRE_QML.read_text(encoding="utf-8")

    def test_the_caption_is_drawn_only_for_a_filled_list(self):
        self.assertIn(
            'visible: notificationCenter.notificationState === "has-items"',
            self.qml)
        self.assertNotIn(
            'visible: notificationCenter.notificationState !== "empty"',
            self.qml)

    def test_the_announcement_uses_the_guarded_pair_every_panel_uses(self):
        block = self.qml[self.qml.index("function announceDismissal"):
                         self.qml.index("function rowAccessibleName")]
        for required in ("canopyStatusAnnouncer.nativeAnnounceAvailable",
                         "Accessible.announce(text, Accessible.Assertive)",
                         "canopyStatusAnnouncer.announce(carrier, text)",
                         'if (text === "")'):
            self.assertIn(required, block)
        # The dismissal path calls it, and only after the model agreed.
        dismiss = self.qml[self.qml.index("function dismissNotification"):
                           self.qml.index("function dismissRow")]
        self.assertLess(dismiss.index("if (!dismissed)"),
                        dismiss.index("announceDismissal"))
        self.assertIn("notificationCenter.reload()", dismiss)


if __name__ == "__main__":
    unittest.main()
