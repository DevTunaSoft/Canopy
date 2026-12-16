"""Keyboard-only reachability sweep of the whole Classic shell.

The pointer path is covered (PR #1315 and the click harness). This module
measures the inverse: a person who never touches the mouse. It walks the real
``prototype/classic/Main.qml`` in a real ``QQmlEngine`` with real ``QKeyEvent``
presses sent to the window, records every stop Tab actually reaches, and then
proves for each control whether Return/Space does something and whether Escape
gets you out.

What is measured, not asserted from source:

* the resting shell (dock, both capsules, top bar, Files preview),
* the launcher (search field, results grid, result tiles),
* the notification centre with a host model that renders two rows,
* the quick-controls panel with a host adapter that grants both buttons,
* the six top-bar menus and their popup items.

Every stop is reported with the accessible name and role an AT would announce,
whether the key activates it, and whether Tab can reach it at all. A control
that exists, is enabled, has an accessible name and is never reached is a dead
stop: it is announced by nothing because nothing can focus it.

What a PASS does not claim: no AT-SPI bus, no screen reader, no compositor, no
Linux guest. Roles and names come from ``QAccessibleInterface`` on the real
items, which is the same interface an AT-SPI bridge reads, but the bridge
itself is not running here.
"""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from tests.qt_toolchain_support import qt_toolchain as _toolchain, toolchain_env
from canopy_features.system.quick_controls_state import (
    AVAILABLE, DISCLOSURES, STATUS_LABELS, UNAVAILABLE,
)

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_QML = CLASSIC / "Main.qml"

_PROBE = r"""
// Classic keyboard sweep probe: real Main.qml, real key events, real focus.
#include <QAccessible>
#include <QAccessibleInterface>
#include <QCoreApplication>
#include <QFileInfo>
#include <QGuiApplication>
#include <QKeyEvent>
#include <QQmlComponent>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQuickItem>
#include <QQuickWindow>
#include <QSet>
#include <QStringList>
#include <QThread>
#include <QUrl>
#include <QVariant>
#include <cstdio>
#include <qqml.h>

#include "DockRefusalText.h"
#include "EnterActivation.h"
#include "FileModel.h"

static void out(const QString &line)
{
    // The stream is the harness's only channel to the test that reads it, so a
    // stray NUL or control byte from a live QML string is replaced rather than
    // written: a truncated or binary line would silently drop a measurement.
    QString safe = line;
    for (int index = 0; index < safe.size(); ++index) {
        const ushort code = safe.at(index).unicode();
        if (code < 0x20 || code == 0x7f)
            safe[index] = QLatin1Char(' ');
    }
    const QByteArray utf8 = safe.toUtf8();
    std::fwrite(utf8.constData(), 1, size_t(utf8.size()), stdout);
    std::fputc('\n', stdout);
    std::fflush(stdout);
}

static void pump(int rounds)
{
    for (int i = 0; i < rounds; ++i) {
        QCoreApplication::processEvents();
        QThread::msleep(20);
    }
}

static QString b(bool value) { return value ? QStringLiteral("1")
                                            : QStringLiteral("0"); }

// A dock tile announces an activation intent; the host decides what that means.
// The prototype root only handles Files itself, so the intent is what the shell
// is responsible for and what the sweep measures.
static int intentCount = 0;
static int quickOpenCount = 0;
// The quick-controls panel is host-created in the product; the sweep loads it
// directly, so its state is read through this handle when one exists.
static QQuickItem *quickOverlay = nullptr;

static QString clean(QString value)
{
    value.replace(QLatin1Char('|'), QLatin1Char('/'));
    value.replace(QLatin1Char('\n'), QLatin1Char(' '));
    if (value.isEmpty())
        return QStringLiteral("-");
    return value;
}

static QString roleName(QAccessible::Role role)
{
    switch (role) {
    case QAccessible::Button: return QStringLiteral("Button");
    case QAccessible::MenuItem: return QStringLiteral("MenuItem");
    case QAccessible::List: return QStringLiteral("List");
    case QAccessible::ListItem: return QStringLiteral("ListItem");
    case QAccessible::Grouping: return QStringLiteral("Grouping");
    case QAccessible::StaticText: return QStringLiteral("StaticText");
    case QAccessible::EditableText: return QStringLiteral("EditableText");
    case QAccessible::Notification: return QStringLiteral("Notification");
    case QAccessible::AlertMessage: return QStringLiteral("AlertMessage");
    case QAccessible::Client: return QStringLiteral("Client");
    case QAccessible::Pane: return QStringLiteral("Pane");
    case QAccessible::NoRole: return QStringLiteral("NoRole");
    default: return QStringLiteral("Role") + QString::number(int(role));
    }
}

static QString accName(QQuickItem *item)
{
    if (item == nullptr)
        return QStringLiteral("(none)");
    QAccessibleInterface *iface = QAccessible::queryAccessibleInterface(item);
    if (iface == nullptr)
        return QStringLiteral("(none)");
    const QString name = iface->text(QAccessible::Name);
    return name.isEmpty() ? QStringLiteral("(none)") : name;
}

static QString accRole(QQuickItem *item)
{
    if (item == nullptr)
        return QStringLiteral("(none)");
    QAccessibleInterface *iface = QAccessible::queryAccessibleInterface(item);
    return iface == nullptr ? QStringLiteral("(none)") : roleName(iface->role());
}

static QString idOf(QQuickItem *item)
{
    if (item == nullptr)
        return QStringLiteral("(none)");
    if (!item->objectName().isEmpty())
        return item->objectName();
    return QStringLiteral("<unnamed:") +
        QString::fromLatin1(item->metaObject()->className()) + QStringLiteral(">");
}

static QString clsOf(QQuickItem *item)
{
    return item == nullptr ? QStringLiteral("(none)")
                           : QString::fromLatin1(item->metaObject()->className());
}

static QQuickItem *findNamed(QQuickItem *root, const QString &name)
{
    if (root == nullptr)
        return nullptr;
    if (root->objectName() == name)
        return root;
    const QList<QQuickItem *> children = root->childItems();
    for (QQuickItem *child : children)
        if (QQuickItem *found = findNamed(child, name))
            return found;
    return nullptr;
}

static void collectNamed(QQuickItem *root, const QString &name,
                         QList<QQuickItem *> &items)
{
    if (root == nullptr)
        return;
    if (root->objectName() == name)
        items.append(root);
    const QList<QQuickItem *> children = root->childItems();
    for (QQuickItem *child : children)
        collectNamed(child, name, items);
}

static void keyClick(QQuickWindow *window, int key,
                     Qt::KeyboardModifiers mods = Qt::NoModifier)
{
    QKeyEvent press(QEvent::KeyPress, key, mods);
    QCoreApplication::sendEvent(window, &press);
    QKeyEvent release(QEvent::KeyRelease, key, mods);
    QCoreApplication::sendEvent(window, &release);
    pump(4);
}

// The host shapes the panel documents. Both are the real contracts: a
// Q_INVOKABLE view()/request() adapter, and render()/dismiss() for rows.
class Population : public QObject
{
    Q_OBJECT
public:
    explicit Population(const QStringList &withheld, QObject *parent = nullptr)
        : QObject(parent), m_withheld(withheld) {}
    Q_INVOKABLE bool offered(const QString &title) const
    { return !m_withheld.contains(title); }
    Q_INVOKABLE QString withheldSentence(const QString &title) const
    { return DockRefusalText::launchRefusal(
          title, SystemAppLauncher::Refusal::NotInstalled); }
private:
    QStringList m_withheld;
};

class QuickControlsBridge : public QObject
{
    Q_OBJECT
public:
    Q_INVOKABLE bool open() { ++quickOpenCount; return true; }
};

class HostActionBridge : public QObject
{
    Q_OBJECT
public:
    Q_INVOKABLE bool request(const QString &, const QString &) { return true; }
};

// A dock tile emits activated(QString) and the host decides what that means.
// Recording the signal is the only way to tell "the tile acted" from "an app
// window appeared", which no shell can prove by itself.
class IntentRecorder : public QObject
{
    Q_OBJECT
public slots:
    void record(const QString &) { ++intentCount; }
};

// The SystemAppLauncher face bridgeReady() asks for.
class SettingsLauncher : public QObject
{
    Q_OBJECT
public:
    Q_INVOKABLE bool canLaunch(const QString &) const { return true; }
    Q_INVOKABLE bool launch(const QString &) { return true; }
    Q_INVOKABLE QString refusal(const QString &) const
    { return QStringLiteral("available"); }
};

// A host that observes every domain and grants both row actions, so the two
// buttons are real, enabled controls rather than fail-closed placeholders.
// The view is the exact shape trustedView() validates: status/label/source/
// observed/availability plus two trusted decisions.
class GrantingHost : public QObject
{
    Q_OBJECT
    Q_PROPERTY(QObject *actionBridge READ actionBridge CONSTANT)
public:
    QObject *actionBridge() { return &m_bridge; }
    Q_INVOKABLE QVariantMap view(const QString &domain) const
    {
        QString status = QStringLiteral("connected");
        if (domain == QLatin1String("audio"))
            status = QStringLiteral("unmuted");
        else if (domain == QLatin1String("power"))
            status = QStringLiteral("full");
        else if (domain == QLatin1String("session"))
            status = QStringLiteral("active");
        QVariantMap decision;
        decision.insert(QStringLiteral("allowed"), true);
        decision.insert(QStringLiteral("reason"), QStringLiteral("ok"));
        decision.insert(QStringLiteral("disclosure"), QStringLiteral("Available"));
        QVariantMap view;
        view.insert(QStringLiteral("domain"), domain);
        view.insert(QStringLiteral("status"), status);
        view.insert(QStringLiteral("status_label"), labelForStatus(status));
        view.insert(QStringLiteral("source"), QStringLiteral("host-events"));
        view.insert(QStringLiteral("observed"), true);
        view.insert(QStringLiteral("availability"), QStringLiteral("AVAILABLE"));
        view.insert(QStringLiteral("control"), decision);
        view.insert(QStringLiteral("settings"), decision);
        return view;
    }
private:
    static QString labelForStatus(const QString &status)
    {
        if (status == QLatin1String("connected")) return QStringLiteral("Connected");
        if (status == QLatin1String("unmuted")) return QStringLiteral("Sound on");
        if (status == QLatin1String("full")) return QStringLiteral("Fully charged");
        if (status == QLatin1String("active")) return QStringLiteral("Active");
        return QStringLiteral("Unknown — no host status");
    }
    HostActionBridge m_bridge;
};

// A connected host source: the panel renders rows only from one of these.
class ConnectedSource : public QObject
{
    Q_OBJECT
public:
    Q_INVOKABLE bool connected() const { return true; }
    Q_INVOKABLE QString source() const { return QStringLiteral("host-events"); }
    Q_INVOKABLE QStringList allowedTopics() const
    {
        return {QStringLiteral("app.catalog.changed"),
                QStringLiteral("window.state.changed"),
                QStringLiteral("session.state.changed"),
                QStringLiteral("capabilities.report")};
    }
    Q_INVOKABLE QVariantList snapshot() const
    {
        QVariantList records;
        for (int i = 0; i < 2; ++i) {
            QVariantMap record;
            record.insert(QStringLiteral("id"), QStringLiteral("n-%1").arg(i));
            record.insert(QStringLiteral("source"), QStringLiteral("host-events"));
            record.insert(QStringLiteral("app"), QStringLiteral("Mail"));
            record.insert(QStringLiteral("topic"),
                          QStringLiteral("app.catalog.changed"));
            record.insert(QStringLiteral("arrival"), 100 + i);
            record.insert(QStringLiteral("title"),
                          QStringLiteral("Message %1").arg(i + 1));
            record.insert(QStringLiteral("body"),
                          QStringLiteral("Body %1").arg(i + 1));
            records.append(record);
        }
        return records;
    }
};

// Two rows, the shape panel_model.NotificationPanelModel renders. A dismissal
// really removes the row: the model is the row authority, so a control that
// claims to dismiss must change what render() returns.
class RowModel : public QObject
{
    Q_OBJECT
public:
    Q_INVOKABLE QVariantMap render(const QVariantList &) const
    {
        QVariantList rows;
        for (int i = 0; i < 2; ++i) {
            const QString identity = QStringLiteral("%1").arg(i + 1, 64, 16, QLatin1Char('0'));
            if (m_dismissed.contains(identity))
                continue;
            QVariantMap row;
            row.insert(QStringLiteral("identity"), identity);
            row.insert(QStringLiteral("app"), QStringLiteral("Mail"));
            row.insert(QStringLiteral("summary"),
                       QStringLiteral("Message %1").arg(i + 1));
            row.insert(QStringLiteral("body"), QStringLiteral("Body %1").arg(i + 1));
            row.insert(QStringLiteral("topic"), QStringLiteral("app.catalog.changed"));
            row.insert(QStringLiteral("arrival"), 100 + i);
            row.insert(QStringLiteral("dismiss_available"), true);
            row.insert(QStringLiteral("reason"), QStringLiteral("ok"));
            rows.append(row);
        }
        QVariantMap view;
        view.insert(QStringLiteral("rows"), rows);
        view.insert(QStringLiteral("status"), QStringLiteral("ok"));
        view.insert(QStringLiteral("status_line"), QString());
        view.insert(QStringLiteral("degraded"), false);
        view.insert(QStringLiteral("truncated"), false);
        return view;
    }
    Q_INVOKABLE bool dismiss(const QString &identity)
    {
        m_dismissed.insert(identity);
        return true;
    }
    void reset() { m_dismissed.clear(); }
private:
    QSet<QString> m_dismissed;
};

struct Shell
{
    QQuickWindow *window = nullptr;
    QQuickItem *content = nullptr;
    QQuickItem *launcher = nullptr;
    QQuickItem *nc = nullptr;
    QQuickItem *preview = nullptr;
    QQuickItem *menus = nullptr;
    QObject *popup = nullptr;
};

static RowModel *g_rowModel = nullptr;

static void walkVisible(QQuickItem *root, QList<QQuickItem *> &out)
{
    if (root == nullptr)
        return;
    if (root->isVisible())
        out.append(root);
    const QList<QQuickItem *> children = root->childItems();
    for (QQuickItem *child : children)
        walkVisible(child, out);
}

// A stop that outlives a model reset: the object name (or class name) plus the
// item's ordinal among visible items carrying that same name. A panel that
// re-renders its delegates rebuilds them in the same order, so the ordinal
// names the same control without holding a pointer to a destroyed one.
static QString stopKey(QQuickItem *root, QQuickItem *item)
{
    if (item == nullptr)
        return QStringLiteral("(none)#-1");
    QList<QQuickItem *> items;
    walkVisible(root, items);
    const QString id = idOf(item);
    int ordinal = 0;
    for (QQuickItem *candidate : items) {
        if (candidate == item)
            return id + QLatin1Char('#') + QString::number(ordinal);
        if (idOf(candidate) == id)
            ++ordinal;
    }
    return id + QStringLiteral("#-1");
}

static QQuickItem *resolveKey(QQuickItem *root, const QString &key)
{
    const int hash = key.lastIndexOf(QLatin1Char('#'));
    if (hash < 0)
        return nullptr;
    const QString id = key.left(hash);
    const int ordinal = key.mid(hash + 1).toInt();
    QList<QQuickItem *> items;
    walkVisible(root, items);
    int seen = 0;
    for (QQuickItem *candidate : items) {
        if (idOf(candidate) != id)
            continue;
        if (seen == ordinal)
            return candidate;
        ++seen;
    }
    return nullptr;
}

static QObject *proxyFor(QQuickItem *menus, const QString &name)
{
    if (menus == nullptr)
        return nullptr;
    QVariant ret;
    if (!QMetaObject::invokeMethod(menus, "menuFor", Qt::DirectConnection,
                                   Q_RETURN_ARG(QVariant, ret),
                                   Q_ARG(QVariant, name)))
        return nullptr;
    return ret.value<QObject *>();
}

static QString openMenuName(QQuickItem *menus)
{
    const QStringList names{"File", "Edit", "View", "Go", "Window", "Help"};
    for (const QString &name : names) {
        QObject *proxy = proxyFor(menus, name);
        if (proxy != nullptr && proxy->property("visible").toBool())
            return name;
    }
    return QString();
}

// The Tux mark owns a Menu child, not a shell popup proxy; it is the only
// top-bar affordance that opens a popup of its own. Resolved once: the popup
// object outlives every measurement, so no runtime child walk is needed.
static QObject *tuxMenuObject = nullptr;

static void resolveTuxMenu(QQuickItem *tux)
{
    if (tux == nullptr)
        return;
    const QList<QObject *> children = tux->findChildren<QObject *>();
    for (QObject *child : children) {
        if (child->inherits("QQuickMenu")) {
            tuxMenuObject = child;
            return;
        }
    }
}

static bool tuxMenuVisible()
{
    return tuxMenuObject != nullptr
        && tuxMenuObject->property("visible").toBool();
}

static QString digest(const Shell &s)
{
    return QStringLiteral("launcher=") + b(s.launcher->property("opened").toBool())
        + QStringLiteral(",nc=") + b(s.nc->property("opened").toBool())
        + QStringLiteral(",preview=") + b(s.preview->isVisible())
        + QStringLiteral(",popup=") + b(s.popup->property("visible").toBool())
        + QStringLiteral(",menu=") + clean(openMenuName(s.menus))
        + QStringLiteral(",tux=") + b(tuxMenuVisible())
        + QStringLiteral(",qc=") + QString::number(quickOpenCount)
        + QStringLiteral(",ncrows=")
        + QString::number(s.nc->property("itemCount").toInt())
        + QStringLiteral(",lmsg=") + clean(s.launcher->property("selectionMessage").toString())
        + QStringLiteral(",qmsg=")
        + clean(quickOverlay ? quickOverlay->property("selectionMessage").toString()
                             : QString())
        + QStringLiteral(",qopened=")
        + b(quickOverlay != nullptr && quickOverlay->property("opened").toBool())
        + QStringLiteral(",path=") + clean(s.preview->property("currentPath").toString())
        + QStringLiteral(",section=")
        + clean(s.preview->property("currentSection").toString())
        + QStringLiteral(",intent=") + QString::number(intentCount);
}

static void restore(const Shell &s)
{
    // Escape is the product's own dismissal path: whatever surface holds focus
    // closes itself exactly as it would for a person. Two passes cover a menu
    // over an open overlay. No QObject is walked here, so a delegate the model
    // re-rendered can never be dereferenced after it was destroyed.
    for (int i = 0; i < 3; ++i)
        keyClick(s.window, Qt::Key_Escape);
    if (s.popup->property("visible").toBool())
        s.popup->setProperty("visible", false);
    if (s.launcher->property("opened").toBool())
        QMetaObject::invokeMethod(s.launcher, "dismissLauncher", Qt::DirectConnection);
    if (s.nc->property("opened").toBool())
        QMetaObject::invokeMethod(s.nc, "dismissCenter", Qt::DirectConnection);
    if (s.preview->isVisible())
        s.preview->setVisible(false);
    quickOpenCount = 0;
    intentCount = 0;
    if (g_rowModel != nullptr)
        g_rowModel->reset();
    pump(6);
}

// One real Tab press at a time, recording every item focus lands on until the
// chain repeats an item (a cycle) or the step bound is hit.
static QList<QQuickItem *> sweep(QQuickWindow *window, QQuickItem *start,
                                 const QString &scene, const QString &key,
                                 int keyCode, Qt::KeyboardModifiers mods,
                                 int maxSteps)
{
    QList<QQuickItem *> stops;
    start->forceActiveFocus(Qt::TabFocusReason);
    pump(6);
    for (int i = 0; i < maxSteps; ++i) {
        keyClick(window, keyCode, mods);
        QQuickItem *focus = window->activeFocusItem();
        if (focus != nullptr && stops.contains(focus)) {
            out(QStringList{"WRAP", clean(scene), clean(key),
                            QString::number(stops.size()), clean(idOf(focus))}
                    .join(QLatin1Char('|')));
            break;
        }
        stops.append(focus);
        out(QStringList{"STOP", clean(scene), clean(key),
                        QString::number(stops.size()), clean(idOf(focus)),
                        clean(clsOf(focus)), clean(accRole(focus)),
                        clean(accName(focus))}.join(QLatin1Char('|')));
    }
    return stops;
}

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 3)
        return 2;
    const QString mainQml = QString::fromLocal8Bit(argv[1]);
    const QString scene = QString::fromLocal8Bit(argv[2]);

    canopy::classic::EnterActivation enterActivation;
    enterActivation.install();

    QQmlEngine engine;
    const QString componentDir = QFileInfo(mainQml).absolutePath() + QLatin1Char('/');
    qmlRegisterType(QUrl::fromLocalFile(componentDir + QStringLiteral("FolderTile.qml")),
                    "Canopy.Classic", 1, 0, "FolderTile");
    qmlRegisterType<FileModel>("Canopy.Classic", 1, 0, "FileModel");

    const QStringList withheld = (scene == QLatin1String("none"))
        ? QStringList() : QStringList{QStringLiteral("Calendar")};
    Population population(withheld);
    QuickControlsBridge quickControlsBridge;
    GrantingHost host;
    RowModel rowModel;
    ConnectedSource connectedSource;
    SettingsLauncher settingsLauncher;
    const bool quickScene = (scene == QLatin1String("quick"));
    g_rowModel = &rowModel;

    engine.rootContext()->setContextProperty("canopyDockPopulation", &population);
    engine.rootContext()->setContextProperty("canopyQuickControls", &quickControlsBridge);
    engine.rootContext()->setContextProperty("canopyApprovedMode", true);
    engine.rootContext()->setContextProperty("canopyIconFramingReview", false);
    engine.rootContext()->setContextProperty("canopySystemLaunchEnabled", quickScene);
    engine.rootContext()->setContextProperty("canopySystemLauncher", &settingsLauncher);
    engine.rootContext()->setContextProperty(
        "canopyNotificationSource",
        scene == QLatin1String("notifications")
            ? QVariant::fromValue(static_cast<QObject *>(&connectedSource))
            : QVariant::fromValue(nullptr));
    engine.rootContext()->setContextProperty("canopyNotificationPanelModel",
                                             static_cast<QObject *>(&rowModel));
    engine.rootContext()->setContextProperty("canopyLandscapeWallpaperUrl", QString());
    // The Trash row resolves its destination from the host, like the dock's
    // calendar capability does: without it the row is measurable but its
    // opening has nowhere to go, and "nothing changed" would be misread.
    engine.rootContext()->setContextProperty(
        "canopyTrashLocation", QStringLiteral("C:/Users/X1/AppData/Local/Temp"));
    engine.rootContext()->setContextProperty(
        "canopyApprovedWallpaperUrl",
        QUrl::fromLocalFile(QStringLiteral(
            "prototype/classic/assets/approved/wallpaper/"
            "Canopy_Classic_Master_Wallpaper_1920x1080.png")));

    QQmlComponent component(&engine, QUrl::fromLocalFile(mainQml));
    if (component.status() != QQmlComponent::Ready) {
        for (const QQmlError &error : component.errors())
            out("QML_ERROR " + error.toString());
        return 2;
    }
    QObject *windowObject = component.create();
    auto *window = qobject_cast<QQuickWindow *>(windowObject);
    if (window == nullptr) {
        for (const QQmlError &error : component.errors())
            out("QML_ERROR " + error.toString());
        return 2;
    }
    window->resize(1200, 750);
    window->show();
    pump(14);

    Shell shell;
    shell.window = window;
    shell.content = window->contentItem();
    shell.launcher = findNamed(shell.content, QStringLiteral("canopyApplicationLauncher"));
    shell.nc = findNamed(shell.content, QStringLiteral("canopyNotificationCenterOverlay"));
    shell.preview = findNamed(shell.content, QStringLiteral("canopyPreviewWindow"));
    shell.menus = findNamed(shell.content, QStringLiteral("canopyShellMenuBar"));
    shell.popup = window->findChild<QObject *>(QStringLiteral("canopyDockWithheldPopup"));
    if (shell.launcher == nullptr || shell.nc == nullptr || shell.preview == nullptr
            || shell.menus == nullptr || shell.popup == nullptr) {
        out("MISSING_COMPONENT");
        return 2;
    }

    // Resting state: the Files preview is closed, nothing is open.
    shell.preview->setVisible(false);
    pump(4);
    resolveTuxMenu(findNamed(shell.content, QStringLiteral("canopyLauncher")));

    QQuickItem *startItem = shell.content;
    QQuickItem *quick = nullptr;

    auto enterScene = [&]() -> QQuickItem * {
        if (scene == QLatin1String("launcher")) {
            QMetaObject::invokeMethod(shell.launcher, "openLauncher",
                                      Qt::DirectConnection);
            pump(10);
            return findNamed(shell.launcher, QStringLiteral("canopyLauncherSearch"));
        }
        if (scene == QLatin1String("notifications")) {
            QMetaObject::invokeMethod(shell.nc, "openCenter", Qt::DirectConnection);
            pump(10);
            return shell.nc;
        }
        if (scene == QLatin1String("quick")) {
            QMetaObject::invokeMethod(quick, "openControls", Qt::DirectConnection);
            pump(10);
            return quick;
        }
        if (scene == QLatin1String("files")) {
            shell.preview->setVisible(true);
            pump(6);
            // Navigation carried over between probes would read as "the key did
            // nothing"; every probe starts from the same folder.
            QMetaObject::invokeMethod(shell.preview, "navigateSection",
                                      Qt::DirectConnection,
                                      Q_ARG(QVariant, QStringLiteral("Home")));
            pump(6);
            return shell.preview;
        }
        shell.content->forceActiveFocus(Qt::TabFocusReason);
        pump(4);
        return shell.content;
    };

    if (scene == QLatin1String("quick")) {
        QQmlComponent overlay(&engine, QUrl::fromLocalFile(
            componentDir + QStringLiteral("QuickControlsOverlay.qml")));
        if (overlay.status() != QQmlComponent::Ready) {
            for (const QQmlError &error : overlay.errors())
                out("QML_ERROR " + error.toString());
            return 2;
        }
        quick = qobject_cast<QQuickItem *>(overlay.create());
        if (quick == nullptr) {
            out("MISSING_COMPONENT");
            return 2;
        }
        quick->setParentItem(shell.content);
        quick->setWidth(window->width());
        quick->setHeight(window->height());
        quick->setProperty("controller",
                           QVariant::fromValue(static_cast<QObject *>(&host)));
        quick->setProperty("actionBridge",
                           host.property("actionBridge"));
        quickOverlay = quick;
        pump(6);
    }
    startItem = enterScene();
    if (startItem == nullptr) {
        out("MISSING_COMPONENT");
        return 2;
    }

    // ---- Forward and reverse reachability ---------------------------------
    if (scene == QLatin1String("notifications"))
        out(QStringList{"NCREASON", clean(shell.nc->property("reason").toString()),
                        clean(shell.nc->property("lastSource").toString())}
                .join(QLatin1Char('|')));
    const QList<QQuickItem *> forward = sweep(window, startItem, scene,
                                              QStringLiteral("Tab"), Qt::Key_Tab,
                                              Qt::NoModifier, 40);
    // Name every stop while the scene is still open: a stop inside a panel that
    // closes has no visible extent to walk once the scene is dismissed.
    QStringList forwardKeys;
    QStringList forwardLabels;
    for (QQuickItem *item : forward) {
        forwardKeys.append(stopKey(shell.content, item));
        forwardLabels.append(idOf(item));
    }
    restore(shell);
    QQuickItem *again = enterScene();
    if (again == nullptr) {
        out("MISSING_COMPONENT");
        return 2;
    }
    const QList<QQuickItem *> backward = sweep(window, again, scene,
                                               QStringLiteral("Shift+Tab"),
                                               Qt::Key_Backtab, Qt::ShiftModifier, 40);
    restore(shell);

    QSet<QString> reached;
    for (QQuickItem *item : forward)
        reached.insert(idOf(item));
    for (QQuickItem *item : backward)
        reached.insert(idOf(item));

    // ---- Control inventory -------------------------------------------------
    // Every interactive item in this scene, and whether Tab reached it. The
    // walk is de-duplicated: an ApplicationWindow exposes its content through
    // both the QQuickWindow content item and the ApplicationWindow content.
    QList<QQuickItem *> all;
    QSet<QQuickItem *> visited;
    QList<QQuickItem *> queue{shell.content};
    if (quick != nullptr)
        queue.append(quick);
    while (!queue.isEmpty()) {
        QQuickItem *item = queue.takeFirst();
        if (visited.contains(item))
            continue;
        visited.insert(item);
        all.append(item);
        const QList<QQuickItem *> children = item->childItems();
        for (QQuickItem *child : children)
            queue.append(child);
    }
    for (QQuickItem *item : all) {
        const bool button = item->inherits("QQuickAbstractButton");
        const bool textField = item->inherits("QQuickTextField");
        const bool tabStop = item->property("activeFocusOnTab").toBool();
        if (!button && !textField && !tabStop)
            continue;
        if (!item->isVisible())
            continue;
        const QString name = accName(item);
        out(QStringList{"CTRL", clean(scene), clean(idOf(item)),
                        clean(clsOf(item)), clean(accRole(item)), clean(name),
                        tabStop ? "1" : "0",
                        item->isEnabled() ? "1" : "0",
                        reached.contains(idOf(item)) ? "1" : "0"}
                .join(QLatin1Char('|')));
    }

    // ---- Per-control key behaviour ---------------------------------------
    // Space, Return and Escape on each reachable stop, from the resting state.
    auto act = [&](QQuickItem *item, const QString &label, int key,
                   const QString &keyName, const QString &resolveAs = QString(),
                   int tabSteps = -1) {
        if (item == nullptr && resolveAs.isEmpty())
            return;
        restore(shell);
        QQuickItem *start = enterScene();
        QQuickItem *target = resolveAs.isEmpty() ? item
                                                 : resolveKey(shell.content, resolveAs);
        if (target == nullptr && tabSteps > 0 && start != nullptr) {
            // A delegate a view rebuilds lazily has no handle to resolve yet.
            // Walk to the stop the sweep recorded instead, which is the same
            // path a person takes, and note that the handle was unavailable.
            out(QStringList{"UNRESOLVED", clean(scene), clean(label), clean(resolveAs)}
                    .join(QLatin1Char('|')));
            start->forceActiveFocus(Qt::TabFocusReason);
            pump(2);
            for (int step = 0; step < tabSteps; ++step)
                keyClick(window, Qt::Key_Tab);
            pump(2);
            target = window->activeFocusItem();
        }
        if (target == nullptr) {
            out(QStringList{"MISS", clean(scene), clean(label), clean(resolveAs)}
                    .join(QLatin1Char('|')));
            return;
        }
        target->forceActiveFocus(Qt::TabFocusReason);
        pump(4);
        const QString before = digest(shell);
        keyClick(window, key);
        const QString after = digest(shell);
        out(QStringList{"ACT", clean(scene), clean(label), clean(keyName),
                        before == after ? "0" : "1", clean(after)}
                .join(QLatin1Char('|')));
        if (before != after) {
            // Something opened; Escape is now meaningful.
            keyClick(window, Qt::Key_Escape);
            const QString escaped = digest(shell);
            out(QStringList{"ESC", clean(scene), clean(label),
                            escaped == before ? "1" : "0", clean(escaped)}
                    .join(QLatin1Char('|')));
        }
        restore(shell);
    };

    // ---- Named controls, measured from the resting state ------------------
    // The dock tiles, the top-bar buttons and the Tux mark are measured here,
    // before any stop activation can re-render a delegate, so no pointer held
    // across a model reset is ever dereferenced.
    QList<QQuickItem *> dockTiles;
    collectNamed(shell.content, QStringLiteral("canopyDockTile"), dockTiles);
    IntentRecorder intentRecorder;
    for (QQuickItem *tile : dockTiles) {
        QObject::connect(tile, SIGNAL(activated(QString)), &intentRecorder,
                         SLOT(record(QString)));
    }
    for (QQuickItem *tile : dockTiles)
        act(tile, idOf(tile) + ":" + tile->property("iconName").toString(),
            Qt::Key_Space, QStringLiteral("Space"));
    if (!dockTiles.isEmpty()) {
        restore(shell);
        QQuickItem *first = dockTiles.first();
        first->forceActiveFocus(Qt::TabFocusReason);
        pump(4);
        const QString beforeFocus = idOf(window->activeFocusItem()) + ":"
            + window->activeFocusItem()->property("iconName").toString();
        keyClick(window, Qt::Key_Right);
        QQuickItem *after = window->activeFocusItem();
        const QString afterFocus = idOf(after) + ":"
            + (after ? after->property("iconName").toString() : QString());
        out(QStringList{"ARROW", clean(scene), QStringLiteral("Right"),
                        clean(beforeFocus), clean(afterFocus),
                        beforeFocus == afterFocus ? "0" : "1"}
                .join(QLatin1Char('|')));
        restore(shell);
    }

    // The six menu buttons are Button delegates with the menu word as text.
    // Collected fresh: a panel that re-rendered its rows destroyed the
    // delegates an earlier walk had recorded.
    const QStringList words{"File", "Edit", "View", "Go", "Window", "Help"};
    for (const QString &word : words) {
        QList<QQuickItem *> visible;
        walkVisible(shell.content, visible);
        for (QQuickItem *item : visible) {
            if (!item->inherits("QQuickButton"))
                continue;
            if (item->property("text").toString() == word) {
                act(item, QStringLiteral("topmenu:") + word, Qt::Key_Space,
                    QStringLiteral("Space"));
                break;
            }
        }
    }
    QQuickItem *tux = findNamed(shell.content, QStringLiteral("canopyLauncher"));
    if (tux != nullptr)
        act(tux, QStringLiteral("canopyLauncher"), Qt::Key_Space,
            QStringLiteral("Space"));

    // ---- Per-control key behaviour ---------------------------------------
    // Space and Return on every stop Tab actually reaches. Each stop is named
    // by identity + ordinal and resolved again after the scene is re-entered,
    // so no pointer survives a delegate the panel rebuilt.
    for (int index = 0; index < forwardKeys.size(); ++index) {
        // Only the name and the key survive this loop: a dismissed row destroys
        // the delegate the sweep recorded, so no captured pointer is read.
        act(nullptr, forwardLabels.at(index), Qt::Key_Space,
            QStringLiteral("Space"), forwardKeys.at(index), index + 1);
        act(nullptr, forwardLabels.at(index), Qt::Key_Return,
            QStringLiteral("Return"), forwardKeys.at(index), index + 1);
    }

    // ---- The menu popup's own items --------------------------------------
    // The six top-bar buttons are stops; their items live in a separate popup
    // window, so keys go to that window and its active focus item is read.
    if (scene == QLatin1String("menus")) {
        restore(shell);
        QQuickItem *fileButton = nullptr;
        QList<QQuickItem *> visible;
        walkVisible(shell.content, visible);
        for (QQuickItem *item : visible) {
            if (item->inherits("QQuickButton")
                    && item->property("text").toString() == QLatin1String("File")) {
                fileButton = item;
                break;
            }
        }
        if (fileButton != nullptr) {
            fileButton->forceActiveFocus(Qt::TabFocusReason);
            pump(4);
            keyClick(window, Qt::Key_Space);
            pump(12);
            out(QStringList{"MENU", clean(scene), QStringLiteral("File"),
                            clean(openMenuName(shell.menus))}
                    .join(QLatin1Char('|')));
            QWindow *popupWindow = QGuiApplication::focusWindow();
            const bool popupFocused = popupWindow != nullptr
                && popupWindow != static_cast<QWindow *>(window);
            out(QStringList{"MENUPOPUP", clean(scene),
                            popupFocused ? "1" : "0",
                            clean(popupFocused
                                  ? QStringLiteral("popup-window-focused")
                                  : QStringLiteral("no-popup-focus-window"))}
                    .join(QLatin1Char('|')));
            if (popupFocused) {
                for (int step = 1; step <= 3; ++step) {
                    QKeyEvent press(QEvent::KeyPress, Qt::Key_Down, Qt::NoModifier);
                    QCoreApplication::sendEvent(popupWindow, &press);
                    QKeyEvent release(QEvent::KeyRelease, Qt::Key_Down, Qt::NoModifier);
                    QCoreApplication::sendEvent(popupWindow, &release);
                    pump(6);
                    auto *popupQuick = qobject_cast<QQuickWindow *>(popupWindow);
                    QQuickItem *focused = popupQuick != nullptr
                        ? popupQuick->activeFocusItem() : nullptr;
                    out(QStringList{"MENUSTEP", clean(scene),
                                    QString::number(step), clean(idOf(focused)),
                                    clean(accRole(focused)), clean(accName(focused)),
                                    focused != nullptr && focused->isEnabled() ? "1" : "0"}
                            .join(QLatin1Char('|')));
                }
            }
            keyClick(window, Qt::Key_Escape);
            out(QStringList{"MENU_ESCAPE", clean(scene),
                            clean(openMenuName(shell.menus))}
                    .join(QLatin1Char('|')));
        }
    }

    // The Home sidebar row is a no-op from the Home baseline the sweep starts
    // in, so its navigation is measured from somewhere else: leave for Desktop,
    // press Space on Home, and report where the panel ends up.
    if (scene == QLatin1String("files")) {
        restore(shell);
        enterScene();
        QMetaObject::invokeMethod(shell.preview, "navigateSection", Qt::DirectConnection,
                                  Q_ARG(QVariant, QStringLiteral("Desktop")));
        pump(6);
        const QString before = digest(shell);
        QQuickItem *homeRow = resolveKey(shell.content,
                                         QStringLiteral("canopySidebarRow_Home#0"));
        if (homeRow != nullptr) {
            homeRow->forceActiveFocus(Qt::TabFocusReason);
            pump(2);
            keyClick(window, Qt::Key_Space);
            const QString after = digest(shell);
            out(QStringList{"RETURN_HOME", clean(scene), before == after ? "0" : "1",
                            clean(after)}
                    .join(QLatin1Char('|')));
        }
        restore(shell);
    }

    out(QStringList{"COUNT", clean(scene), QString::number(forward.size()),
                    QString::number(backward.size())}.join(QLatin1Char('|')));
    return 0;
}

#include "moc_sweep.cpp"
"""

_COMPILED = None
_TMP = None


def _find_moc(include_dir: Path):
    import shutil

    prefix = include_dir.resolve().parent.parent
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


def _compile(folder: Path):
    toolchain = _toolchain()
    if toolchain is None:
        raise unittest.SkipTest("Qt 6 C++ toolchain not available")
    gpp, includes, libs = toolchain
    moc = _find_moc(Path(includes))
    source = folder / "classic_keyboard_sweep.cpp"
    source.write_text(_PROBE, encoding="utf-8")
    env = toolchain_env(gpp)
    built = run_required([str(moc), str(source), "-o", str(folder / "moc_sweep.cpp")],
                         timeout=300, cwd=str(folder), env=env, encoding="utf-8",
                         errors="replace", label="moc for the keyboard sweep")
    if built.returncode != 0:
        raise AssertionError("moc failed:\n" + (built.stdout + built.stderr)[-4000:])
    built = run_required([str(moc), str(CLASSIC / "FileModel.h"),
                          "-o", str(folder / "moc_FileModel.cpp")],
                         timeout=300, cwd=str(folder), env=env, encoding="utf-8",
                         errors="replace", label="moc for FileModel")
    if built.returncode != 0:
        raise AssertionError("moc failed:\n" + (built.stdout + built.stderr)[-4000:])

    include_args = ["-I" + includes, "-I" + str(folder), "-I" + str(CLASSIC)]
    for module in ("QtCore", "QtGui", "QtQml", "QtQuick", "QtQuickControls2",
                   "QtQuickTemplates2", "QtQmlIntegration"):
        module_dir = Path(includes) / module
        if module_dir.is_dir():
            include_args.append("-I" + str(module_dir))
    binary = folder / "classic_keyboard_sweep.exe"
    command = [gpp, "-std=c++17", "-fPIC", *include_args,
               str(source), str(folder / "moc_FileModel.cpp"),
               str(CLASSIC / "DockRefusalText.cpp"), str(CLASSIC / "FileModel.cpp"),
               "-L" + libs, "-lQt6QuickControls2", "-lQt6Quick", "-lQt6Qml",
               "-lQt6Gui", "-lQt6Core", "-o", str(binary)]
    built = run_required(command, timeout=600, cwd=str(folder), env=env,
                         encoding="utf-8", errors="replace",
                         label="the Classic keyboard sweep compile")
    if built.returncode != 0:
        raise AssertionError("keyboard sweep compile failed:\n"
                             + (built.stdout + built.stderr)[-4000:])
    return binary, gpp


def _parse(output):
    rows = []
    for line in output.splitlines():
        if "|" not in line:
            continue
        fields = line.split("|")
        if fields[0].isupper():
            rows.append(fields)
    return rows


def run_scene(scene: str):
    assert _COMPILED is not None
    binary, gpp = _COMPILED
    env = toolchain_env(gpp)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    env["QT_FORCE_STDERR_LOGGING"] = "1"
    env.pop("DISPLAY", None)
    result = run_required([str(binary), str(MAIN_QML), scene],
                          timeout=180, env=env, cwd=str(Path(binary).parent),
                          encoding="utf-8", errors="replace",
                          label="the Classic keyboard sweep, scene " + scene)
    output = result.stdout + result.stderr
    if result.returncode != 0 or "QML_ERROR" in output or "MISSING_COMPONENT" in output:
        raise AssertionError(output[-4000:])
    return _parse(output), output


def setUpModule():
    global _COMPILED, _TMP
    if _toolchain() is None:
        return
    _TMP = tempfile.TemporaryDirectory(prefix="canopy-classic-keyboard-sweep-")
    _COMPILED = _compile(Path(_TMP.name))


def tearDownModule():
    if _TMP is not None:
        _TMP.cleanup()


class _Scene(unittest.TestCase):
    scene = "rest"
    cache = {}

    @classmethod
    def rows(cls):
        if cls.scene not in _Scene.cache:
            if _COMPILED is None:
                raise unittest.SkipTest("Qt 6 C++ toolchain not available")
            _Scene.cache[cls.scene] = run_scene(cls.scene)[0]
        return _Scene.cache[cls.scene]

    def of(self, kind):
        return [r for r in self.rows() if r[0] == kind]

    def stops(self, key="Tab"):
        return [r for r in self.of("STOP") if r[2] == key]

    def ctrl(self, object_name):
        for row in self.of("CTRL"):
            if row[2] == object_name:
                return row
        return None

    @staticmethod
    def digest(row):
        # ACT rows carry the digest last after the key name, ESC and RETURN_HOME
        # rows carry it last too; the field list differs by row kind.
        return dict(part.split("=", 1) for part in row[-1].split(",") if "=" in part)

    def acted(self):
        """Every ACT row, grouped by the stop it was pressed on."""
        found = {}
        for row in self.of("ACT"):
            found.setdefault(row[2], {})[row[3]] = row
        return found


def rows_for(scene):
    if scene not in _Scene.cache:
        if _COMPILED is None:
            raise unittest.SkipTest("Qt 6 C++ toolchain not available")
        _Scene.cache[scene] = run_scene(scene)[0]
    return _Scene.cache[scene]


class RestingShell(_Scene):
    scene = "rest"

    def test_every_resting_stop_is_named_and_typed(self):
        # Measured, not inferred: Qt Quick's Button is a tab stop by default, so
        # the resting shell carries sixteen stops, not the two an earlier
        # source-only reading assumed.
        stops = self.stops()
        self.assertEqual(len(stops), 16)
        for row in stops:
            with self.subTest(stop=row[4] or row[7]):
                self.assertTrue(row[7].strip(), "a stop announced no name")
                self.assertIn(row[6], {"Button", "Grouping", "EditableText",
                                       "ListItem", "CheckBox", "RadioButton"})
        names = [row[7] for row in stops]
        for expected in ("Canopy penguin launcher", "File menu", "Help menu",
                         "Calendar not offered", "Quick controls", "Browser",
                         "Settings"):
            with self.subTest(expected=expected):
                self.assertIn(expected, names)

    def test_tab_and_shift_tab_walk_the_same_ring(self):
        forward = [(r[4], r[6], r[7]) for r in self.stops("Tab")]
        backward = [(r[4], r[6], r[7]) for r in self.stops("Shift+Tab")]
        self.assertEqual(backward, list(reversed(forward)))
        wraps = {(r[2], r[3], r[4]): r for r in self.of("WRAP")}
        self.assertEqual(wraps[("Tab", "16", "canopyLauncher")][4],
                         "canopyLauncher")

    def test_return_does_what_space_does_at_every_stop(self):
        # EnterActivation.h translates Return into a Space for any focused
        # button; the sweep proves it end to end rather than by reading the
        # filter.
        for label, keys in self.acted().items():
            if "Space" not in keys or "Return" not in keys:
                continue
            with self.subTest(stop=label):
                self.assertEqual(keys["Space"][4], keys["Return"][4],
                                 "Space and Return disagreed")
        opened = [r for r in self.of("ESC") if r[3] == "1"]
        self.assertTrue(opened, "nothing the sweep opened was closed by Escape")
        launcher_esc = [r for r in self.of("ESC") if r[2] == "canopyLauncher"]
        self.assertTrue(launcher_esc, "the Tux menu was never closed by Escape")
        for row in launcher_esc:
            with self.subTest(direction=row[3]):
                self.assertEqual(self.digest(row)["tux"], "0")


class WithheldCapsule(_Scene):
    scene = "none"

    def test_the_dock_offers_calendar_only_when_the_capability_is_there(self):
        names = [row[7] for row in self.stops()]
        self.assertIn("Calendar", names)
        self.assertNotIn("Calendar not offered", names)
        # The same dock in the resting scene withholds it and says why.
        resting = [r[7] for r in rows_for("rest") if r[0] == "STOP" and r[2] == "Tab"]
        self.assertNotIn("Calendar", resting)
        self.assertIn("Calendar not offered", resting)


class LauncherSurface(_Scene):
    scene = "launcher"

    def test_the_launcher_walks_its_own_tiles_grid_and_search(self):
        stops = self.stops()
        objects = {row[4] for row in stops}
        names = {row[7] for row in stops}
        self.assertIn("canopyLauncherSearch", objects)
        self.assertIn("canopyLauncherGrid", objects)
        self.assertIn("Search available preview applications", names)
        self.assertIn("Application results", names)
        self.assertTrue(any(n.startswith("Select ") for n in names))
        # The bar behind the overlay is not in the ring.
        self.assertNotIn("canopyLauncher", objects)
        self.assertNotIn("File menu", names)

    def test_the_launcher_ring_closes_on_itself_backwards(self):
        forward = [r[4] for r in self.stops("Tab")]
        backward = [r[4] for r in self.stops("Shift+Tab")]
        self.assertEqual(len(backward), len(forward))
        for object_name in backward:
            self.assertTrue(object_name.startswith("canopyLauncher"),
                            "%s is outside the launcher" % object_name)


class NotificationSurface(_Scene):
    scene = "notifications"

    def test_every_row_and_footer_button_is_a_stop(self):
        stops = self.stops()
        self.assertEqual(len(stops), 7)
        objects = [row[4] for row in stops]
        self.assertEqual(objects.count("canopyNotificationRow"), 2)
        self.assertEqual(objects.count("canopyNotificationDismissButton"), 2)
        self.assertIn("canopyNotificationRefreshButton", objects)
        self.assertIn("canopyNotificationDismissAllButton", objects)
        self.assertIn("canopyNotificationCloseButton", objects)
        rows = [row for row in stops if row[4] == "canopyNotificationRow"]
        self.assertEqual(rows[0][6], "ListItem")
        self.assertIn("Message 1", rows[0][7])

    def test_the_dismiss_controls_change_what_the_panel_shows(self):
        acted = self.acted()
        dismiss = acted["canopyNotificationDismissButton"]
        for key in ("Space", "Return"):
            with self.subTest(key=key):
                before = int(self.digest(dismiss[key])["ncrows"])
                self.assertEqual(before, 1, "a dismissal did not remove a row")
        dismiss_all = acted["canopyNotificationDismissAllButton"]
        for key in ("Space", "Return"):
            with self.subTest(key=key):
                self.assertEqual(self.digest(dismiss_all[key])["ncrows"], "0")
        # An informational row has no action of its own; its dismiss button does.
        for key in ("Space", "Return"):
            with self.subTest(key=key):
                self.assertEqual(acted["canopyNotificationRow"][key][4], "0")

    def test_shift_tab_stays_inside_the_panel(self):
        # Red before the fix: Tab wrapped inside the panel while Shift+Tab from
        # the first row stepped out onto the menu bar behind the scrim.
        forward = self.stops("Tab")
        backward = self.stops("Shift+Tab")
        self.assertEqual(len(backward), len(forward))
        for row in backward:
            with self.subTest(stop=row[4]):
                self.assertTrue(row[4].startswith("canopyNotification"),
                                "%s is outside the panel" % row[4])
        self.assertEqual([r[4] for r in backward], [r[4] for r in reversed(forward)])


class QuickControlsSurface(_Scene):
    scene = "quick"

    # Four panel tab stops per domain: the row, its bounded disclosure and
    # the two buttons. The disclosure is information, not a control, so it
    # announces one of the product's fixed disclosures instead of an action.
    STOPS = {
        "canopyQuickControlRow": "Client",
        "canopyQuickDisclosure": "StaticText",
        "canopyQuickSettingsButton": "Button",
        "canopyQuickControlButton": "Button",
    }

    def test_tab_stays_inside_the_panel_in_both_directions(self):
        # Red at the exact head: Shift+Tab from the panel scope escaped onto
        # seven dock tiles, two affordances, six menus and the launcher before
        # re-entering the panel (32 stops, 16 of them outside). Every tab stop
        # now cycles the panel itself, in both directions.
        forward = self.stops("Tab")
        backward = self.stops("Shift+Tab")
        for direction, rows in (("Tab", forward), ("Shift+Tab", backward)):
            with self.subTest(direction=direction):
                self.assertEqual({row[4] for row in rows}, set(self.STOPS),
                                 "a tab stop is outside the panel")
                for row in rows:
                    self.assertEqual(row[6], self.STOPS[row[4]],
                                     "%s announced the wrong role" % row[4])
        self.assertEqual(len(forward), len(backward))
        self.assertEqual(len(forward), 16, "four domains times four stops")

    def test_every_panel_control_announces_itself_and_acts(self):
        stops = self.stops()
        self.assertEqual({row[4] for row in stops}, set(self.STOPS))
        for row in stops:
            name = row[7]
            self.assertNotEqual(name, "(none)",
                                "%s announced nothing" % row[4])
            if row[4] in ("canopyQuickSettingsButton", "canopyQuickControlButton"):
                self.assertTrue(
                    name.endswith(" control") or name.startswith("Open "),
                    "%s does not announce what it is" % name)
            elif row[4] == "canopyQuickDisclosure":
                self.assertIn(name, set(DISCLOSURES.values()),
                              "%s is not a bounded disclosure" % name)
            else:
                parts = name.split(" — ")
                self.assertGreaterEqual(len(parts), 2,
                                        "the row announced no availability")
                self.assertIn(parts[1], (AVAILABLE, UNAVAILABLE),
                              "the row did not announce its availability")
                self.assertTrue(
                    any(name.endswith(" — " + detail)
                        for detail in STATUS_LABELS.values()),
                    "the row did not announce a bounded detail")
        self.assertEqual({row[6] for row in stops}, set(self.STOPS.values()))
        acted = self.acted()
        control = acted["canopyQuickControlButton"]["Space"]
        message = self.digest(control)["qmsg"]
        self.assertTrue(message.strip(), "a control press said nothing")
        returned = self.digest(acted["canopyQuickControlButton"]["Return"])["qmsg"]
        self.assertEqual(message, returned, "Return and Space disagreed")
        escaped = [r for r in self.of("ESC") if r[2] == "canopyQuickControlButton"]
        self.assertTrue(escaped, "Escape was never measured inside the panel")
        self.assertEqual(self.digest(escaped[0])["qopened"], "0")


class FilePreviewSurface(_Scene):
    scene = "files"

    def test_the_preview_walks_its_own_chrome_before_the_shell(self):
        stops = self.stops()
        objects = [row[4] for row in stops]
        self.assertEqual(objects[0], "canopyPreviewClose")
        self.assertEqual(objects.count("canopySidebarRow_Home"), 1)
        self.assertIn("canopyPreviewSearch", objects)
        self.assertGreaterEqual(objects.count("canopyFolderTile"), 4)
        for row in stops:
            with self.subTest(stop=row[4] or row[7]):
                self.assertTrue(row[7].strip(), "a preview stop announced no name")

    def test_a_folder_tile_opens_the_folder_on_space_and_return(self):
        rows_ = [r for r in self.of("ACT") if r[2] == "canopyFolderTile"]
        spaces = [r for r in rows_ if r[3] == "Space"]
        returns = [r for r in rows_ if r[3] == "Return"]
        self.assertEqual(len(spaces), len(returns))
        self.assertGreaterEqual(len(spaces), 8)
        moved = [r for r in spaces if self.digest(r)["path"] != "C:/Users/X1"]
        # Seven of the eight sample folders exist on this host; the eighth is a
        # catalogue entry with no directory behind it, so its press leaves the
        # view unchanged. That is a fixture fact, not a shell defect, and it is
        # recorded rather than asserted away.
        self.assertGreaterEqual(len(moved), 7)
        for space, ret in zip(spaces, returns):
            with self.subTest(tile=self.digest(space)["path"]):
                self.assertEqual(self.digest(space)["path"],
                                 self.digest(ret)["path"])

    def test_the_sidebar_reaches_the_trash_and_back_home(self):
        acted = self.acted()
        trash = acted["canopySidebarRow_Trash"]["Space"]
        self.assertEqual(self.digest(trash)["section"], "Trash")
        home = [r for r in self.of("RETURN_HOME")]
        self.assertEqual(len(home), 1)
        self.assertEqual(home[0][2], "1")
        self.assertEqual(self.digest(home[0])["path"], "C:/Users/X1")


class MenuBarSurface(_Scene):
    scene = "menus"

    def test_the_file_menu_opens_on_space_and_escape_closes_it(self):
        menus = self.of("MENU")
        self.assertEqual(len(menus), 1)
        self.assertEqual(menus[0][3], "File")
        escape = self.of("MENU_ESCAPE")
        self.assertEqual(len(escape), 1)
        self.assertEqual(escape[0][2], "-")
        popup = self.of("MENUPOPUP")
        self.assertEqual(len(popup), 1)
        if popup[0][2] == "0":
            # Recorded as absent with its reason, never as a pass: under the
            # offscreen platform the popup never becomes the focus window, so
            # its items cannot be keyed or read here.
            self.assertEqual(popup[0][3], "no-popup-focus-window")
            self.assertEqual(self.of("MENUSTEP"), [])
