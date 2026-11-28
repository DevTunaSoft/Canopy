#include "RoundedDockIconProvider.h"
#include "SystemAppLauncher.h"
#include "WindowActivationState.h"
#include "LauncherModel.h"
#include "ReducedMotionPolicy.h"

#include <QGuiApplication>
#include <QQmlApplicationEngine>
#include <QQuickWindow>
#include <QQuickItem>
#include <QtMath>
#include <QDebug>
#include <QTimer>
#include <QElapsedTimer>
#include <QDateTime>
#include <QCursor>
#include <QCoreApplication>
#include <QImage>
#include <QColor>
#include <QImageReader>
#include <QStringList>
#include <QRegularExpression>
#include <QSet>
#include <QVector>
#include <QQmlContext>
#include <QQmlComponent>
#include <QShortcut>
#include <QKeySequence>
#include <QCryptographicHash>
#include <QFile>
#include <QFileInfo>
#include <QDir>
#include <QJsonDocument>
#include <QJsonArray>
#include <QJsonObject>
#include <QJsonParseError>
#include <QQmlComponent>
#include <QQmlProperty>
#include <QUrl>
#include <QAction>
#include <QSettings>
#include <QAccessible>
#include <functional>
#include <utility>

static void showActivationStatus(QObject *status, const QString &message);
static QString activationRefusal(const WindowActivationState &state,
                                 const QString &name,
                                 const QString &intent);

// Non-visual status announcement bridge. QML keeps the exact rendered status
// text; this class only forwards a new non-empty status to the platform
// accessibility API. Qt 6.8+ exposes Accessible.announce to QML directly and
// QML selects that path through nativeAnnounceAvailable. This repo pins Qt 6.4,
// where the supported fallback is a QAccessible::Alert event (a C++ Event
// enum, distinct from the QML Role enum). Empty text is always ignored.
class StatusAnnounceBridge final : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool nativeAnnounceAvailable READ nativeAnnounceAvailable CONSTANT)
public:
    explicit StatusAnnounceBridge(QObject *parent = nullptr) : QObject(parent) {}

    bool nativeAnnounceAvailable() const {
#if QT_VERSION >= QT_VERSION_CHECK(6, 8, 0)
        return true;
#else
        return false;
#endif
    }

    Q_INVOKABLE void announce(QObject *item, const QString &text) {
        const QString trimmed = text.trimmed();
        if (trimmed.isEmpty() || item == nullptr)
            return;
        // Alert is a C++ Event enum, not the QML Role enum. Raising it on the
        // status label makes the platform read that label's Accessible.name,
        // which QML binds to the exact rendered status text.
        QAccessibleEvent event(item, QAccessible::Alert);
        QAccessible::updateAccessibility(&event);
    }
};

// Classic settings bridge. In-process QSettings only: no daemon, no privileged
// path, no host probing. The value domain mirrors
// canopy_features/accessibility/reduced_motion_contract.py; every other key is
// disclosed as unavailable rather than pretending to work. Corrupt stored
// values are discarded to the safe default without rewriting the store.
class SettingsPreferencesBridge final : public QObject {
    Q_OBJECT
public:
    explicit SettingsPreferencesBridge(QObject *parent = nullptr)
        : QObject(parent), m_settings(QStringLiteral("DevTunaSoft"),
                                      QStringLiteral("Canopy Classic")) {
        const QString stored = m_settings.value(
            QStringLiteral("accessibility/reduced_motion")).toString();
        m_reducedMotion = allowedValues().contains(stored)
                ? stored : QStringLiteral("unset");
        if (!stored.isEmpty() && stored != m_reducedMotion)
            qWarning() << "CANOPY_SETTINGS_INVALID_STORED_VALUE_DISCARDED";
    }

    Q_INVOKABLE QVariantMap view(const QString &key) const {
        QVariantMap result;
        result.insert(QStringLiteral("key"), key);
        result.insert(QStringLiteral("title"), titleFor(key));
        result.insert(QStringLiteral("value"), QString());
        result.insert(QStringLiteral("available"), false);
        result.insert(QStringLiteral("source"), QStringLiteral("none"));
        result.insert(QStringLiteral("disclosure"),
                      QStringLiteral("Unavailable — unknown preference key"));
        if (key == QStringLiteral("reduced_motion")) {
            result.insert(QStringLiteral("value"), m_reducedMotion);
            result.insert(QStringLiteral("available"), true);
            result.insert(QStringLiteral("source"),
                          QStringLiteral("reduced_motion_contract"));
            result.insert(QStringLiteral("disclosure"), QStringLiteral(
                "Saved for the host; approved preview visuals do not change"));
        } else if (key == QStringLiteral("network") || key == QStringLiteral("audio")
                   || key == QStringLiteral("shell_pack")
                   || key == QStringLiteral("notifications")) {
            result.insert(QStringLiteral("disclosure"), QStringLiteral(
                "Unavailable — no host control interface"));
        } else if (key == QStringLiteral("power") || key == QStringLiteral("session")) {
            result.insert(QStringLiteral("disclosure"), QStringLiteral(
                "Unavailable — privileged host changes are not performed"));
        } else if (key == QStringLiteral("theme")) {
            result.insert(QStringLiteral("disclosure"), QStringLiteral(
                "Unavailable — approved visual identity is unchanged"));
        }
        return result;
    }

    Q_INVOKABLE bool setPreference(const QString &key, const QString &value) {
        // Only the one contract-backed preference may ever reach durable state.
        if (key != QStringLiteral("reduced_motion")
            || !allowedValues().contains(value))
            return false;
        if (m_reducedMotion == value)
            return true;
        m_reducedMotion = value;
        m_settings.setValue(QStringLiteral("accessibility/reduced_motion"), value);
        m_settings.sync();
        emit preferenceChanged(key, value);
        return true;
    }

    QString reducedMotion() const { return m_reducedMotion; }

signals:
    void preferenceChanged(const QString &key, const QString &value);

private:
    static QString titleFor(const QString &key) {
        if (key == QStringLiteral("reduced_motion"))
            return QStringLiteral("Reduced motion");
        if (key == QStringLiteral("network"))
            return QStringLiteral("Network");
        if (key == QStringLiteral("audio"))
            return QStringLiteral("Sound");
        if (key == QStringLiteral("power"))
            return QStringLiteral("Power");
        if (key == QStringLiteral("session"))
            return QStringLiteral("Session");
        if (key == QStringLiteral("shell_pack"))
            return QStringLiteral("Shell pack");
        if (key == QStringLiteral("notifications"))
            return QStringLiteral("Notifications");
        if (key == QStringLiteral("theme"))
            return QStringLiteral("Appearance");
        return QStringLiteral("Unknown");
    }

    static QStringList allowedValues() {
        return { QStringLiteral("unset"), QStringLiteral("full"),
                 QStringLiteral("reduce") };
    }

    QSettings m_settings;
    QString m_reducedMotion;
};

// Read-only policy bridge for QML animation durations. Native accessibility
// state is authoritative when it asks for reduced motion; the one persisted
// Canopy preference is the only app-level input. No animation is created
// here, no visual constant is touched, and QML keeps a single duration entry
// point: duration: canopyReducedMotion.duration(nominalMs).
class ReducedMotionBridge final : public QObject {
    Q_OBJECT
public:
    explicit ReducedMotionBridge(const QString &user, QObject *parent = nullptr)
        : QObject(parent),
          m_native(canopyReducedMotion::nativePreference()),
          m_user(canopyReducedMotion::normalize(user)) {}

    Q_PROPERTY(bool reduced READ reduced NOTIFY reducedChanged)
    Q_PROPERTY(QString nativePreference READ nativePreference NOTIFY reducedChanged)
    Q_PROPERTY(QString userPreference READ userPreference NOTIFY reducedChanged)

    bool reduced() const {
        return canopyReducedMotion::reduced(m_native, m_user);
    }
    QString nativePreference() const { return m_native; }
    QString userPreference() const { return m_user; }

    // Bound by any QML animation that may be introduced later; zero duration
    // means an instant state change, never a redesigned visual state.
    Q_INVOKABLE int duration(int nominalMs) const {
        return canopyReducedMotion::duration(nominalMs, reduced());
    }
    Q_INVOKABLE bool motionAllowed() const { return !reduced(); }

public slots:
    void setUserPreference(const QString &value) {
        const QString normalized = canopyReducedMotion::normalize(value);
        if (normalized == m_user)
            return;
        m_user = normalized;
        emit reducedChanged();
    }

    void refreshNativePreference() {
        const QString native = canopyReducedMotion::nativePreference();
        if (native == m_native)
            return;
        m_native = native;
        emit reducedChanged();
    }

signals:
    void reducedChanged();

private:
    QString m_native;
    QString m_user;
};

// Host-side adapter for the single frozen Files dock interaction. It owns
// no launcher logic: it forwards only the exact dock label to the existing
// SystemAppLauncher and reports a refusal in the existing launcher footer.
class FilesDockLaunchBridge final : public QObject {
    Q_OBJECT
public:
    FilesDockLaunchBridge(SystemAppLauncher &launcher, WindowActivationState &state,
                          QObject *statusOverlay, QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher), m_state(state), m_status(statusOverlay) {}

public slots:
    void activate(const QString &name) {
        if (name != QStringLiteral("Files")) {
            qWarning() << "CANOPY_FILES_DOCK_REJECTED: unknown action";
            return;
        }
        const QString intent = m_state.resolveActivation(
            name, QStringLiteral("Canopy"));
        if (intent != QStringLiteral("LAUNCH")) {
            qWarning() << "CANOPY_FILES_DOCK_INTENT_REFUSED" << intent;
            showActivationStatus(m_status, activationRefusal(m_state, name, intent));
            return;
        }
        // Intent is authoritative: only LAUNCH may reach the GIO service.
        if (m_launcher.launch(name)) {
            qInfo() << "CANOPY_FILES_DOCK_LAUNCH_REQUESTED";
            return;
        }
        qWarning() << "CANOPY_FILES_DOCK_LAUNCH_REFUSED";
        if (!m_status)
            return;
        // openLauncher() clears the prior message, so set the refusal
        // AFTER opening; the existing footer Label binds to this text.
        if (!QMetaObject::invokeMethod(m_status, "openLauncher",
                                       Qt::DirectConnection)) {
            qWarning() << "CANOPY_FILES_DOCK_STATUS_UNAVAILABLE";
            return;
        }
        m_status->setProperty("selectionMessage",
                              QStringLiteral("Files could not be launched"));
    }

private:
    SystemAppLauncher &m_launcher;
    WindowActivationState &m_state;
    QObject *m_status;
};

// Workstream A: the Browser dock tile uses the SAME validated SystemAppLauncher
// service through an adapter identical in shape to the Files one above. It owns
// no launcher logic, accepts only the exact frozen dock label, and reports a
// refusal in the existing launcher footer. No QML, artwork, geometry or colour
// changes; this bridge mirrors the reviewed Files adapter rather than adding
// any second GIO/shell code path.
class BrowserDockLaunchBridge final : public QObject {
    Q_OBJECT
public:
    BrowserDockLaunchBridge(SystemAppLauncher &launcher, WindowActivationState &state,
                            QObject *statusOverlay, QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher), m_state(state), m_status(statusOverlay) {}

public slots:
    void activate(const QString &name) {
        if (name != QStringLiteral("Browser")) {
            qWarning() << "CANOPY_BROWSER_DOCK_REJECTED: unknown action";
            return;
        }
        const QString intent = m_state.resolveActivation(
            name, QStringLiteral("Canopy"));
        if (intent != QStringLiteral("LAUNCH")) {
            qWarning() << "CANOPY_BROWSER_DOCK_INTENT_REFUSED" << intent;
            showActivationStatus(m_status, activationRefusal(m_state, name, intent));
            return;
        }
        // Intent is authoritative: only LAUNCH may reach the GIO service.
        if (m_launcher.launch(name)) {
            qInfo() << "CANOPY_BROWSER_DOCK_LAUNCH_REQUESTED";
            return;
        }
        qWarning() << "CANOPY_BROWSER_DOCK_LAUNCH_REFUSED";
        if (!m_status)
            return;
        // openLauncher() clears the prior message, so set the refusal
        // AFTER opening; the existing footer Label binds to this text.
        if (!QMetaObject::invokeMethod(m_status, "openLauncher",
                                       Qt::DirectConnection)) {
            qWarning() << "CANOPY_BROWSER_DOCK_STATUS_UNAVAILABLE";
            return;
        }
        m_status->setProperty("selectionMessage",
                              QStringLiteral("Browser could not be launched"));
    }

private:
    SystemAppLauncher &m_launcher;
    WindowActivationState &m_state;
    QObject *m_status;
};

// Workstream A third app: the Mail dock tile uses the SAME validated
// SystemAppLauncher service through an adapter identical in shape to the
// reviewed Files/Browser ones. It owns no launcher logic, accepts only the
// exact frozen dock label, and reports a refusal in the existing launcher
// footer. No QML, artwork, geometry or colour changes; no second GIO/shell
// code path is introduced.
class MailDockLaunchBridge final : public QObject {
    Q_OBJECT
public:
    MailDockLaunchBridge(SystemAppLauncher &launcher, WindowActivationState &state,
                         QObject *statusOverlay, QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher), m_state(state), m_status(statusOverlay) {}

public slots:
    void activate(const QString &name) {
        if (name != QStringLiteral("Mail")) {
            qWarning() << "CANOPY_MAIL_DOCK_REJECTED: unknown action";
            return;
        }
        const QString intent = m_state.resolveActivation(
            name, QStringLiteral("Canopy"));
        if (intent != QStringLiteral("LAUNCH")) {
            qWarning() << "CANOPY_MAIL_DOCK_INTENT_REFUSED" << intent;
            showActivationStatus(m_status, activationRefusal(m_state, name, intent));
            return;
        }
        // Intent is authoritative: only LAUNCH may reach the GIO service.
        if (m_launcher.launch(name)) {
            qInfo() << "CANOPY_MAIL_DOCK_LAUNCH_REQUESTED";
            return;
        }
        qWarning() << "CANOPY_MAIL_DOCK_LAUNCH_REFUSED";
        if (!m_status)
            return;
        // openLauncher() clears the prior message, so set the refusal
        // AFTER opening; the existing footer Label binds to this text.
        if (!QMetaObject::invokeMethod(m_status, "openLauncher",
                                       Qt::DirectConnection)) {
            qWarning() << "CANOPY_MAIL_DOCK_STATUS_UNAVAILABLE";
            return;
        }
        m_status->setProperty("selectionMessage",
                              QStringLiteral("Mail could not be launched"));
    }

private:
    SystemAppLauncher &m_launcher;
    WindowActivationState &m_state;
    QObject *m_status;
};

// The three remaining named dock apps (Calendar, Photos, Terminal) use the
// SAME host-owned SystemAppLauncher service as Files, Browser and Mail. The
// bridge is constructed with one frozen dock label from a closed set and
// refuses every other activation before the launcher is touched. No shell,
// argv, path, URL, second GIO code path or QML/asset edit is introduced.
class RemainingDockLaunchBridge final : public QObject {
    Q_OBJECT
public:
    RemainingDockLaunchBridge(SystemAppLauncher &launcher,
                              QObject *statusOverlay, const QString &name,
                              QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher), m_status(statusOverlay),
          m_name(name) {}

    static bool isRemainingDockName(const QString &name) {
        return name == QStringLiteral("Calendar")
            || name == QStringLiteral("Photos")
            || name == QStringLiteral("Terminal");
    }

public slots:
    void activate(const QString &name) {
        if (!isRemainingDockName(name) || name != m_name) {
            qWarning() << "CANOPY_REMAINING_DOCK_REJECTED: unknown action";
            return;
        }
        // Only the host-owned launcher may actuate. It accepts fixed desktop
        // IDs only; a failed or unavailable launch is never reported as a
        // success and is disclosed in the existing launcher footer.
        if (m_launcher.launch(name)) {
            qInfo() << "CANOPY_REMAINING_DOCK_LAUNCH_REQUESTED" << name;
            return;
        }
        qWarning() << "CANOPY_REMAINING_DOCK_LAUNCH_REFUSED" << name;
        if (!m_status)
            return;
        if (!QMetaObject::invokeMethod(m_status, "openLauncher",
                                       Qt::DirectConnection)) {
            qWarning() << "CANOPY_REMAINING_DOCK_STATUS_UNAVAILABLE";
            return;
        }
        m_status->setProperty("selectionMessage",
                              name + QStringLiteral(" could not be launched"));
    }

private:
    SystemAppLauncher &m_launcher;
    QObject *m_status;
    QString m_name;
};

// Terminal was the last approved dock tile that could stay preview-only with
// a refusal footer when the session's installed terminal was a Konsole
// desktop entry rather than one of the host launcher's frozen candidates.
// This adapter keeps the single host-owned GIO path: the exact frozen dock
// label is resolved through SystemAppLauncher when an installed desktop entry
// is available. Otherwise it takes the documented fallback below instead of
// claiming a launch failure. No QML, artwork, geometry, process, shell or
// second GIO code path is introduced.
class TerminalDockLaunchBridge final : public QObject {
    Q_OBJECT
public:
    TerminalDockLaunchBridge(SystemAppLauncher &launcher,
                             WindowActivationState &state,
                             QObject *statusOverlay, QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher), m_state(state),
          m_status(statusOverlay) {}

    static bool isTerminalDockName(const QString &name)
    {
        return name == QStringLiteral("Terminal");
    }

    // Fixed, non-refusal status for the documented fallback.
    static QString fallbackMessage()
    {
        return QStringLiteral("Choose an installed terminal application");
    }

public slots:
    void activate(const QString &name) {
        if (!isTerminalDockName(name)) {
            qWarning() << "CANOPY_TERMINAL_DOCK_REJECTED: unknown action";
            return;
        }
        const QString intent = m_state.resolveActivation(
            name, QStringLiteral("Canopy"));
        if (intent == QStringLiteral("FOCUS")
                || intent == QStringLiteral("IGNORE")) {
            // Truthful, explicit states: a running terminal needs a focus
            // grant and a disabled launcher cannot launch anything.
            qWarning() << "CANOPY_TERMINAL_DOCK_INTENT_REFUSED" << intent;
            showActivationStatus(m_status,
                                 activationRefusal(m_state, name, intent));
            return;
        }
        // LAUNCH and REJECT with no installed candidate both reach the same
        // native app model first. Only the host launcher may actuate; a
        // failed or unavailable launch is never reported as a success.
        if (intent == QStringLiteral("LAUNCH")
                && m_launcher.canLaunch(name) && m_launcher.launch(name)) {
            qInfo() << "CANOPY_TERMINAL_DOCK_NATIVE_LAUNCH_REQUESTED";
            return;
        }
        if (!m_status)
            return;
        // Documented fallback: hand the user the existing native launcher so
        // an installed terminal (for example a Konsole desktop entry) can be
        // chosen explicitly. No refusal footer and no invented success.
        if (!QMetaObject::invokeMethod(m_status, "openLauncher",
                                       Qt::DirectConnection)) {
            qWarning() << "CANOPY_TERMINAL_DOCK_STATUS_UNAVAILABLE";
            return;
        }
        m_status->setProperty("selectionMessage", fallbackMessage());
        qInfo() << "CANOPY_TERMINAL_DOCK_FALLBACK_OPENED";
    }

private:
    SystemAppLauncher &m_launcher;
    WindowActivationState &m_state;
    QObject *m_status;
};

// Host-owned window-activation snapshot source. The adapter itself never
// observes or actuates; the shell supplies only facts it already owns:
// the Qt platform backend and the GIO launcher allowlist. No process or
// window telemetry is invented: owners/grants/focus stay empty unless a
// trusted host snapshot is explicitly supplied.
static QString activationBackendId()
{
    const QString platform = QGuiApplication::platformName().toLower();
    if (platform.contains(QStringLiteral("wayland")))
        return QStringLiteral("wayland");
    if (platform.contains(QStringLiteral("xcb"))
            || platform.contains(QStringLiteral("x11")))
        return QStringLiteral("x11");
    if (platform.contains(QStringLiteral("offscreen"))
            || platform.contains(QStringLiteral("minimal")))
        return QStringLiteral("headless");
    return QString();  // unknown backend: adapter fails closed
}

static QVariantMap hostActivationSnapshot(SystemAppLauncher &launcher,
                                          const QString &backend,
                                          int sequence)
{
    QVariantMap snapshot;
    snapshot.insert(QStringLiteral("schema"), WindowActivationState::kSchema);
    snapshot.insert(QStringLiteral("sequence"), sequence);
    snapshot.insert(QStringLiteral("backend"), backend);
    snapshot.insert(QStringLiteral("negotiation"),
                    backend.isEmpty()
                        ? QStringLiteral("UNSUPPORTED")
                        : (backend == QStringLiteral("headless")
                               ? QStringLiteral("PARTIAL")
                               : QStringLiteral("SUPPORTED")));
    snapshot.insert(QStringLiteral("launcherEnabled"), launcher.isEnabled());

    QVariantList installed;
    static const QStringList approved = {
        QStringLiteral("Browser"), QStringLiteral("Mail"),
        QStringLiteral("Files"), QStringLiteral("Calendar"),
        QStringLiteral("Photos"), QStringLiteral("Music"),
        QStringLiteral("Terminal"), QStringLiteral("Settings")
    };
    for (const QString &name : approved) {
        if (launcher.canLaunch(name))
            installed.append(name);
    }
    snapshot.insert(QStringLiteral("installed"), installed);
    snapshot.insert(QStringLiteral("owners"), QVariantList());
    snapshot.insert(QStringLiteral("grants"), QVariantList());
    return snapshot;
}

static bool applyActivationJson(WindowActivationState &state,
                                const QByteArray &json)
{
    QJsonParseError parseError{};
    const QJsonDocument document = QJsonDocument::fromJson(json, &parseError);
    if (parseError.error != QJsonParseError::NoError || !document.isObject()) {
        state.applySnapshot(QVariantMap());  // clear every indicator
        return false;
    }
    return state.applySnapshot(document.toVariant().toMap());
}

static bool loadActivationSnapshotFile(WindowActivationState &state,
                                       const QString &path)
{
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly) || file.size() > 65536) {
        state.applySnapshot(QVariantMap());
        return false;
    }
    return applyActivationJson(state, file.readAll());
}

static void showActivationStatus(QObject *status, const QString &message)
{
    if (!status)
        return;
    // openLauncher() clears the prior message, so set the disclosure AFTER
    // opening; the existing footer Label binds to this text.
    if (!QMetaObject::invokeMethod(status, "openLauncher", Qt::DirectConnection))
        return;
    status->setProperty("selectionMessage", message);
}

static QString activationRefusal(const WindowActivationState &state,
                                 const QString &name,
                                 const QString &intent)
{
    if (state.status() != QStringLiteral("READY"))
        return name + QStringLiteral(" window activation state unavailable");
    if (intent == QStringLiteral("FOCUS"))
        return name + QStringLiteral(" is running; focus is unavailable");
    if (intent == QStringLiteral("IGNORE"))
        return name + QStringLiteral(" activation ignored: launcher disabled");
    return name + QStringLiteral(" could not be launched");
}

// The remaining approved dock tiles use the same fail-closed intent gate.
// FOCUS is disclosed rather than actuated: Classic owns no window-focus
// backend, so claiming focus would be a false success.
class IntentDockBridge final : public QObject {
    Q_OBJECT
public:
    IntentDockBridge(SystemAppLauncher &launcher, WindowActivationState &state,
                     QObject *statusOverlay, QObject *parent = nullptr)
        : QObject(parent), m_launcher(launcher), m_state(state),
          m_status(statusOverlay) {}

public slots:
    void activate(const QString &name) {
        const QString intent = m_state.resolveActivation(
            name, QStringLiteral("Canopy"));
        if (intent == QStringLiteral("LAUNCH")) {
            if (m_launcher.launch(name))
                qInfo() << "CANOPY_INTENT_DOCK_LAUNCH_REQUESTED" << name;
            else
                showActivationStatus(m_status, activationRefusal(
                                         m_state, name, QStringLiteral("REJECT")));
            return;
        }
        qWarning() << "CANOPY_INTENT_DOCK_REFUSED" << name << intent;
        showActivationStatus(m_status, activationRefusal(m_state, name, intent));
    }

private:
    SystemAppLauncher &m_launcher;
    WindowActivationState &m_state;
    QObject *m_status;
};

// Trusted host boundary for the notification centre. The preview has NO
// notification service: connected() is always false and snapshot() is always
// empty. It exists only to carry the already-defined host event topic contract
// to QML, so the panel can validate a future host adapter without inventing a
// new event topic, daemon or notification. No D-Bus, socket, process or poll.
class NotificationHostSource final : public QObject {
    Q_OBJECT
public:
    Q_INVOKABLE bool connected() const { return false; }
    Q_INVOKABLE QString source() const { return QStringLiteral("none"); }
    Q_INVOKABLE QStringList allowedTopics() const {
        return {
            QStringLiteral("app.catalog.changed"),
            QStringLiteral("window.state.changed"),
            QStringLiteral("session.state.changed"),
            QStringLiteral("capabilities.report")
        };
    }
    Q_INVOKABLE QVariantList snapshot() const { return QVariantList(); }
};

// Read-only QML face of the opt-in desktop-entry catalogue. The model is a
// plain bounded C++ value owned by main(): no Q_OBJECT on it, no signals,
// timers, sockets, process calls or privileged paths. QML sees only the
// already-validated snapshot and its row count.
class LauncherCatalogBridge final : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool active READ active CONSTANT)
    Q_PROPERTY(int rowCount READ rowCount CONSTANT)
public:
    explicit LauncherCatalogBridge(const LauncherCatalogModel &model,
                                   QObject *parent = nullptr)
        : QObject(parent), m_model(model) {}

    bool active() const { return m_model.active(); }
    int rowCount() const { return m_model.rowCount(); }
    Q_INVOKABLE QVariantList applications() const
    {
        return m_model.applications();
    }

private:
    const LauncherCatalogModel &m_model;
};

// A Repeater can give its delegates QObject owners different from their
// visual parents. Traverse the actual QQuickItem scene tree for UI assertions.
static QQuickItem *findVisualItem(QQuickItem *parent, const QString &name) {
    if (!parent)
        return nullptr;
    if (parent->objectName() == name)
        return parent;
    for (QQuickItem *child : parent->childItems()) {
        if (auto *match = findVisualItem(child, name))
            return match;
    }
    return nullptr;
}

// Find the named dock control in the *visual* tree, including Repeater items.
static QQuickItem *findDockTile(QQuickItem *parent, const QString &iconName) {
    if (!parent)
        return nullptr;
    if (parent->objectName() == QStringLiteral("canopyDockTile") &&
        parent->property("iconName").toString() == iconName)
        return parent;
    for (QQuickItem *child : parent->childItems()) {
        if (auto *match = findDockTile(child, iconName))
            return match;
    }
    return nullptr;
}

// Compiled fixture for the three remaining named dock apps. It proves that
// the exact frozen label reaches the single GIO bridge and that a refusal is
// visible in the launcher footer. A hostile lookalike label is refused before
// the launcher is touched and never changes the user-visible status.
static bool runRemainingDockFixture(QQuickWindow *window,
                                    SystemAppLauncher &launcher,
                                    const QString &name, bool statusCase)
{
    if (!window || !RemainingDockLaunchBridge::isRemainingDockName(name))
        return false;
    const QString tag = name.toUpper();
    const bool installed = launcher.canLaunch(name);
    if (statusCase && installed) {
        qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: status case needs no app";
        return false;
    }
    if (!statusCase && !installed) {
        qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: GIO app unavailable";
        return false;
    }
    auto *tile = findDockTile(window->contentItem(), name);
    auto *overlay = findVisualItem(window->contentItem(),
                                   QStringLiteral("canopyApplicationLauncher"));
    auto *status = findVisualItem(window->contentItem(),
                                  QStringLiteral("canopyLauncherStatus"));
    if (!tile || !overlay || !status) {
        qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: frozen dock or footer missing";
        return false;
    }
    const QString initialStatus = status->property("text").toString();
    const QString hostile = name + QStringLiteral(";echo bad");
    if (!QMetaObject::invokeMethod(tile, "activated", Qt::DirectConnection,
                                   Q_ARG(QString, hostile))) {
        qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: signal not invokable";
        return false;
    }
    QCoreApplication::processEvents();
    if (overlay->property("opened").toBool()
            || status->property("text").toString() != initialStatus) {
        qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: unknown action accepted";
        return false;
    }
    if (!QMetaObject::invokeMethod(tile, "activated", Qt::DirectConnection,
                                   Q_ARG(QString, name))) {
        qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: dock activation failed";
        return false;
    }
    QCoreApplication::processEvents();
    if (statusCase) {
        const QString shown = status->property("text").toString();
        if (!overlay->property("opened").toBool()
                || !shown.contains(name + QStringLiteral(" could not be launched"))) {
            qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: refusal not visible";
            return false;
        }
        const QString marker = tag + QStringLiteral("_DOCK_STATUS_FIXTURE_PASS");
        qInfo() << qPrintable(marker) << "refusal visible in launcher footer";
    } else {
        if (overlay->property("opened").toBool()
                || status->property("text").toString() != initialStatus) {
            qCritical() << qPrintable(tag) << "_DOCK_FIXTURE_FAIL: launch reported a refusal";
            return false;
        }
        const QString marker = tag + QStringLiteral("_DOCK_LAUNCH_FIXTURE_PASS");
        qInfo() << qPrintable(marker) << "dock signal reached GIO service";
    }
    QTimer::singleShot(0, QCoreApplication::instance(), &QCoreApplication::quit);
    return true;
}

// Compiled fixture for the last Terminal dock tile. It proves the exact
// frozen label reaches the one host-owned GIO launcher when an installed
// desktop entry resolves, and that the documented fallback opens the existing
// launcher with a neutral status instead of a refusal footer. A hostile
// lookalike label is refused before any launcher is touched.
static bool runTerminalDockFixture(QQuickWindow *window,
                                   SystemAppLauncher &launcher,
                                   bool statusCase)
{
    if (!window)
        return false;
    const QString name = QStringLiteral("Terminal");
    const bool installed = launcher.canLaunch(name);
    if (statusCase && installed) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: status case needs no app";
        return false;
    }
    if (!statusCase && !installed) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: GIO app unavailable";
        return false;
    }
    auto *tile = findDockTile(window->contentItem(), name);
    auto *overlay = findVisualItem(window->contentItem(),
                                   QStringLiteral("canopyApplicationLauncher"));
    auto *status = findVisualItem(window->contentItem(),
                                  QStringLiteral("canopyLauncherStatus"));
    if (!tile || !overlay || !status) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: frozen dock or footer missing";
        return false;
    }
    const QString initialStatus = status->property("text").toString();
    const QString hostile = name + QStringLiteral(";echo bad");
    if (!QMetaObject::invokeMethod(tile, "activated", Qt::DirectConnection,
                                   Q_ARG(QString, hostile))) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: signal not invokable";
        return false;
    }
    QCoreApplication::processEvents();
    if (overlay->property("opened").toBool()
            || status->property("text").toString() != initialStatus) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: unknown action accepted";
        return false;
    }
    if (!QMetaObject::invokeMethod(tile, "activated", Qt::DirectConnection,
                                   Q_ARG(QString, name))) {
        qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: dock activation failed";
        return false;
    }
    QCoreApplication::processEvents();
    const QString shown = status->property("text").toString();
    if (statusCase) {
        if (!overlay->property("opened").toBool()
                || !shown.contains(TerminalDockLaunchBridge::fallbackMessage())
                || shown.contains(QStringLiteral("could not be launched"))) {
            qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: documented fallback missing";
            return false;
        }
        qInfo() << QStringLiteral("TERMINAL_DOCK_STATUS_FIXTURE_PASS")
                << "fallback visible without a refusal footer";
    } else {
        if (overlay->property("opened").toBool()
                || status->property("text").toString() != initialStatus) {
            qCritical() << "TERMINAL_DOCK_FIXTURE_FAIL: launch reported a refusal";
            return false;
        }
        qInfo() << QStringLiteral("TERMINAL_DOCK_LAUNCH_FIXTURE_PASS")
                << "dock signal reached the native GIO launcher";
    }
    QTimer::singleShot(0, QCoreApplication::instance(), &QCoreApplication::quit);
    return true;
}

static int countReadyFolderTiles(QQuickItem *parent) {
    if (!parent)
        return 0;
    int ready = parent->objectName() == QStringLiteral("canopyFolderTile")
                && parent->property("imageReady").toBool() ? 1 : 0;
    for (QQuickItem *child : parent->childItems())
        ready += countReadyFolderTiles(child);
    return ready;
}

static int countReadyDockTiles(QQuickItem *parent) {
    if (!parent)
        return 0;
    int ready = parent->objectName() == QStringLiteral("canopyDockTile")
                && parent->property("iconReady").toBool() ? 1 : 0;
    for (QQuickItem *child : parent->childItems())
        ready += countReadyDockTiles(child);
    return ready;
}

static QVariant tileProperty(const QObject *object, const QString &name)
{
    return object->property(name.toUtf8().constData());
}

static void setTileProperty(QObject *object, const QString &name,
                            const QVariant &value)
{
    object->setProperty(name.toUtf8().constData(), value);
}

// Apply trusted state to the frozen DockTile QObjects from the host. No
// visual QML byte is changed: these are dynamic object properties and the
// existing accessibility attached property, updated only on stateChanged.
static void updateDockActivationProperties(QQuickItem *root,
                                           WindowActivationState &state,
                                           QObject *adapter)
{
    if (!root || !adapter)
        return;
    const bool available = adapter->property("indicatorsAvailable").toBool();
    const int sequence = adapter->property("sequence").toInt();
    static const QStringList approved = {
        QStringLiteral("Browser"), QStringLiteral("Mail"),
        QStringLiteral("Files"), QStringLiteral("Calendar"),
        QStringLiteral("Photos"), QStringLiteral("Music"),
        QStringLiteral("Terminal"), QStringLiteral("Settings")
    };
    for (const QString &name : approved) {
        QQuickItem *tile = findDockTile(root, name);
        if (!tile)
            continue;
        const bool running = available && state.isRunning(name);
        const bool active = available && state.isActive(name);
        const QString intent = available
                ? state.resolveActivation(name, QStringLiteral("Canopy"))
                : QStringLiteral("REJECT");
        setTileProperty(tile, QStringLiteral("activationAvailable"), available);
        setTileProperty(tile, QStringLiteral("activationSequence"), sequence);
        setTileProperty(tile, QStringLiteral("windowRunning"), running);
        setTileProperty(tile, QStringLiteral("windowActive"), active);
        setTileProperty(tile, QStringLiteral("activationIntent"), intent);

        QString description;
        if (!available)
            description = name + QStringLiteral(" window activation state unavailable");
        else if (active)
            description = name + QStringLiteral(" active window");
        else if (running)
            description = name + QStringLiteral(" running; focus requires an explicit grant");
        else if (intent == QStringLiteral("LAUNCH"))
            description = name + QStringLiteral(" available to launch");
        else if (intent == QStringLiteral("IGNORE"))
            description = name + QStringLiteral(" activation ignored");
        else
            description = name + QStringLiteral(" preview only; not installed in this session");
        QQmlProperty accessibleDescription(
            tile, QStringLiteral("Accessible.description"),
            QQmlEngine::contextForObject(tile));
        if (accessibleDescription.isValid())
            accessibleDescription.write(description);
    }
}

// A rendered launcher must contain actual ready QML Image objects.
// A centered GridView rectangle or successful icon catalog lookup alone
// does not prove that the approved resource decoded.
static int countReadyLauncherImages(QQuickItem *parent) {
    if (!parent)
        return 0;
    int ready = parent->objectName() == QStringLiteral("canopyLauncherIcon")
                && parent->property("imageReady").toBool() ? 1 : 0;
    for (QQuickItem *child : parent->childItems())
        ready += countReadyLauncherImages(child);
    return ready;
}

// The previous tests centered dock tiles but never checked the actual
// launcher's image position relative to its own clickable app button.
// Inspect instantiated Qt Quick geometry at runtime, at each test size.
static bool launcherButtonImagesAreCentered(QQuickItem *item, int *checked) {
    if (!item)
        return false;
    if (item->objectName() == QStringLiteral("canopyLauncherAppButton")) {
        auto *icon = findVisualItem(item, QStringLiteral("canopyLauncherIcon"));
        if (!icon || !icon->isVisible() ||
            !icon->property("imageReady").toBool())
            return false;
        const QPointF imageOrigin = icon->mapToItem(item, QPointF(0, 0));
        const qreal imageMidX = imageOrigin.x() + icon->width() / 2;
        if (qAbs(imageMidX - item->width() / 2) > 0.75 ||
            imageOrigin.y() < -0.75 ||
            imageOrigin.y() + icon->height() > item->height() + 0.75)
            return false;
        ++*checked;
    }
    for (QQuickItem *child : item->childItems())
        if (!launcherButtonImagesAreCentered(child, checked))
            return false;
    return true;
}

static int countVisualItems(QQuickItem *parent, const QString &objectName) {
    if (!parent)
        return 0;
    int count = parent->objectName() == objectName ? 1 : 0;
    for (QQuickItem *child : parent->childItems())
        count += countVisualItems(child, objectName);
    return count;
}

static void collectVisualItems(QQuickItem *parent, const QString &objectName,
                               QVector<QQuickItem *> *found) {
    if (!parent)
        return;
    if (parent->objectName() == objectName)
        found->append(parent);
    for (QQuickItem *child : parent->childItems())
        collectVisualItems(child, objectName, found);
}

// The registered overlay must remain fail closed in the compiled shell:
// four named domains, unknown status, visible unavailable disclosures,
// disabled direct controls, and Settings only when the existing opt-in host
// launcher can actually handle it. This inspects the live QML scene, not
// source strings or a scratch harness.
static bool verifyQuickControlsScene(QQuickItem *content, bool settingsExpected,
                                     QString *reason) {
    auto *overlay = findVisualItem(content, QStringLiteral("canopyQuickControlsOverlay"));
    if (!overlay) {
        *reason = QStringLiteral("registered overlay missing from scene");
        return false;
    }
    if (overlay->property("opened").toBool() || overlay->isVisible()) {
        *reason = QStringLiteral("overlay must start hidden so approved desktop visuals stay unchanged");
        return false;
    }
    if (overlay->property("domainCount").toInt() != 4) {
        *reason = QStringLiteral("expected four quick-control domains");
        return false;
    }
    if (!QMetaObject::invokeMethod(overlay, "openControls", Qt::DirectConnection)) {
        *reason = QStringLiteral("openControls() not invokable");
        return false;
    }
    QCoreApplication::processEvents();
    if (!overlay->property("opened").toBool() || !overlay->isVisible()) {
        *reason = QStringLiteral("overlay did not open");
        return false;
    }
    QVector<QQuickItem *> rows;
    QVector<QQuickItem *> statuses;
    QVector<QQuickItem *> disclosures;
    QVector<QQuickItem *> settingsButtons;
    QVector<QQuickItem *> controlButtons;
    collectVisualItems(content, QStringLiteral("canopyQuickControlRow"), &rows);
    collectVisualItems(content, QStringLiteral("canopyQuickStatus"), &statuses);
    collectVisualItems(content, QStringLiteral("canopyQuickDisclosure"), &disclosures);
    collectVisualItems(content, QStringLiteral("canopyQuickSettingsButton"), &settingsButtons);
    collectVisualItems(content, QStringLiteral("canopyQuickControlButton"), &controlButtons);
    if (rows.size() != 4 || statuses.size() != 4 || disclosures.size() != 4
        || settingsButtons.size() != 4 || controlButtons.size() != 4) {
        *reason = QStringLiteral("incomplete instantiated control rows");
        return false;
    }
    int privilegedDisclosures = 0;
    for (QQuickItem *label : statuses) {
        if (label->property("text").toString()
            != QStringLiteral("Unknown — no host status")) {
            *reason = QStringLiteral("status was guessed instead of disclosed as unknown");
            return false;
        }
    }
    for (QQuickItem *label : disclosures) {
        const QString text = label->property("text").toString();
        if (!text.startsWith(QStringLiteral("Unavailable — "))) {
            *reason = QStringLiteral("unavailable control lacks a visible disclosure");
            return false;
        }
        if (text.contains(QStringLiteral("privileged host changes")))
            ++privilegedDisclosures;
    }
    if (privilegedDisclosures != 2) {
        *reason = QStringLiteral("Power and Session must disclose privileged host changes");
        return false;
    }
    for (QQuickItem *button : settingsButtons) {
        if (button->property("enabled").toBool() != settingsExpected) {
            *reason = QStringLiteral("Settings bridge state does not match the host adapter");
            return false;
        }
    }
    for (QQuickItem *button : controlButtons) {
        if (button->property("enabled").toBool()) {
            *reason = QStringLiteral("direct control enabled without a host action bridge");
            return false;
        }
    }
    if (!QMetaObject::invokeMethod(overlay, "closeControls", Qt::DirectConnection)) {
        *reason = QStringLiteral("closeControls() not invokable");
        return false;
    }
    QCoreApplication::processEvents();
    if (overlay->property("opened").toBool() || overlay->isVisible()) {
        *reason = QStringLiteral("overlay did not close");
        return false;
    }
    return true;
}

// The notification centre must stay fail closed in the compiled shell: no
// invented rows, a visible host-source disclosure, a disabled refresh control
// and a working close path. This inspects the live QML scene, not source text.
static bool verifyNotificationCenterScene(QQuickItem *content, QString *reason) {
    auto *center = findVisualItem(content, QStringLiteral("canopyNotificationCenterOverlay"));
    if (!center) {
        *reason = QStringLiteral("notification centre absent from compiled scene");
        return false;
    }
    if (center->property("opened").toBool() || center->isVisible()) {
        *reason = QStringLiteral("notification centre must start hidden");
        return false;
    }
    if (center->property("sourceConnected").toBool()
        || center->property("itemCount").toInt() != 0) {
        *reason = QStringLiteral("preview claimed a host notification source or rows");
        return false;
    }
    if (!QMetaObject::invokeMethod(center, "openCenter", Qt::DirectConnection)) {
        *reason = QStringLiteral("openCenter() not invokable");
        return false;
    }
    QCoreApplication::processEvents();
    if (!center->property("opened").toBool() || !center->isVisible()) {
        *reason = QStringLiteral("notification centre did not open");
        return false;
    }
    if (!findVisualItem(content, QStringLiteral("canopyNotificationCenterPanel"))
        || !findVisualItem(content, QStringLiteral("canopyNotificationEmptyState"))) {
        *reason = QStringLiteral("panel or empty state not instantiated");
        return false;
    }
    auto *disclosure = findVisualItem(content, QStringLiteral("canopyNotificationDisclosure"));
    if (!disclosure || !disclosure->isVisible()
        || !disclosure->property("text").toString().startsWith(
            QStringLiteral("Unavailable — "))) {
        *reason = QStringLiteral("missing visible fail-closed disclosure");
        return false;
    }
    QVector<QQuickItem *> rows;
    collectVisualItems(content, QStringLiteral("canopyNotificationRow"), &rows);
    if (!rows.isEmpty()) {
        *reason = QStringLiteral("notification rows were fabricated without a host source");
        return false;
    }
    auto *refresh = findVisualItem(content, QStringLiteral("canopyNotificationRefreshButton"));
    if (!refresh || refresh->property("enabled").toBool()) {
        *reason = QStringLiteral("refresh control enabled without a connected host source");
        return false;
    }
    auto *closeButton = findVisualItem(content, QStringLiteral("canopyNotificationCloseButton"));
    if (!closeButton || !closeButton->property("enabled").toBool()) {
        *reason = QStringLiteral("working close control missing");
        return false;
    }
    if (!QMetaObject::invokeMethod(center, "closeCenter", Qt::DirectConnection)) {
        *reason = QStringLiteral("closeCenter() not invokable");
        return false;
    }
    QCoreApplication::processEvents();
    if (center->property("opened").toBool() || center->isVisible()) {
        *reason = QStringLiteral("notification centre did not close");
        return false;
    }
    return true;
}

// An approved visual is never loaded from a guessed path or a replacement
// file. The manifest is source-controlled, and all nine external PNGs must
// match the exact source bytes before Qt is allowed to open the scene.
static bool verifyExactArtwork(const QString &dirPath, bool requireWave, QString *error,
                               QHash<QString, QByteArray> *verifiedBytes = nullptr) {
    const QDir root(dirPath);
    const QString canonicalRoot = root.canonicalPath();
    if (canonicalRoot.isEmpty() || QFileInfo(dirPath).isSymLink()) {
        *error = QStringLiteral("approved-art directory is missing or is a symlink");
        return false;
    }
    QFile manifest(QStringLiteral(":/Canopy/Classic/assets/approved/manifest.json"));
    if (!manifest.open(QIODevice::ReadOnly)) {
        *error = QStringLiteral("embedded approved-art manifest missing");
        return false;
    }
    QJsonParseError parseError;
    const QJsonDocument json = QJsonDocument::fromJson(manifest.readAll(), &parseError);
    if (parseError.error != QJsonParseError::NoError || !json.isObject()) {
        *error = QStringLiteral("approved-art manifest failed to parse");
        return false;
    }
    const QJsonObject config = json.object();
    const QJsonArray icons = config.value(QStringLiteral("icons")).toArray();
    const QJsonObject wallpaper = config.value(QStringLiteral("wallpaper")).toObject();
    if (config.value(QStringLiteral("schema_version")).toInt() != 1 ||
        icons.size() != 8 || wallpaper.isEmpty()) {
        *error = QStringLiteral("approved manifest must contain exactly eight icons and one wallpaper");
        return false;
    }
    QSet<QString> checkedPaths;
    auto verify = [&](const QJsonObject &item, bool keepBytes) -> bool {
        const QString relative = item.value(QStringLiteral("path")).toString();
        const QString sha = item.value(QStringLiteral("sha256")).toString();
        if (relative.isEmpty() || !relative.endsWith(QStringLiteral(".png")) ||
            relative.startsWith(QLatin1Char('/')) ||
            relative.contains(QLatin1Char('\\')) ||
            relative.split(QLatin1Char('/')).contains(QStringLiteral("..")) ||
            checkedPaths.contains(relative) || sha.size() != 64) {
            *error = QStringLiteral("invalid or duplicate approved-art manifest entry");
            return false;
        }
        checkedPaths.insert(relative);
        const QFileInfo asset(root.filePath(relative));
        if (!asset.exists() || !asset.isFile() || asset.isSymLink() ||
            asset.size() > 12'000'000 ||
            !asset.canonicalFilePath().startsWith(canonicalRoot + QLatin1Char('/'))) {
            *error = QStringLiteral("approved image is missing, unsafe or outside approved directory: ") + relative;
            return false;
        }
        QFile file(asset.absoluteFilePath());
        if (!file.open(QIODevice::ReadOnly)) {
            *error = QStringLiteral("cannot read approved art: ") + relative;
            return false;
        }
        const QByteArray bytes = file.readAll();
        if (bytes.isEmpty()) {
            *error = QStringLiteral("cannot read approved art: ") + relative;
            return false;
        }
        const QByteArray digest = QCryptographicHash::hash(
            bytes, QCryptographicHash::Sha256).toHex();
        if (digest != sha.toLatin1()) {
            *error = QStringLiteral("SHA-256 mismatch, refusing substitute: ") + relative;
            return false;
        }
        // The already-verified bytes are reused by the approved icon provider,
        // so startup does not open and read the same eight PNGs a second time.
        if (verifiedBytes && keepBytes)
            verifiedBytes->insert(relative, bytes);
        return true;
    };
    for (const QJsonValue &item : icons) {
        if (!item.isObject() || !verify(item.toObject(), true))
            return false;
    }
    if ((requireWave && !verify(wallpaper, false)) ||
        checkedPaths.size() != (requireWave ? 9 : 8)) {
        if (error->isEmpty())
            *error = QStringLiteral("incomplete approved-art set");
        return false;
    }
    return true;
}

// Explicit, non-approval owner-icons preview. The manifest is embedded and
// source-controlled: a caller-supplied directory can never name its own art.
// Every one of the eight PNGs must be byte-exact and a transparent square
// before any provider is registered. Default startup never calls this.
static const char kOwnerIconsZipSha256[] =
    "d84916fbe66f05821167c73b3fa5bde1a039547fb6f5d7969c666b1f2457415d";
static bool verifyOwnerIconsPreview(const QString &dirPath, QString *error) {
    const QDir root(dirPath);
    const QString canonicalRoot = root.canonicalPath();
    if (canonicalRoot.isEmpty() || QFileInfo(dirPath).isSymLink()) {
        *error = QStringLiteral("owner icons directory is missing or is a symlink");
        return false;
    }
    QFile manifest(QStringLiteral(
        ":/Canopy/Classic/assets/owner_icons_20261126/manifest.json"));
    if (!manifest.open(QIODevice::ReadOnly)) {
        *error = QStringLiteral("embedded owner icons manifest missing");
        return false;
    }
    QJsonParseError parseError;
    const QJsonDocument json = QJsonDocument::fromJson(
        manifest.readAll(), &parseError);
    if (parseError.error != QJsonParseError::NoError || !json.isObject()) {
        *error = QStringLiteral("owner icons manifest failed to parse");
        return false;
    }
    const QJsonObject config = json.object();
    const QJsonObject canvas = config.value(QStringLiteral("canvas")).toObject();
    const QJsonArray icons = config.value(QStringLiteral("icons")).toArray();
    const int side = canvas.value(QStringLiteral("width")).toInt();
    const int alphaThreshold = canvas.value(QStringLiteral("alpha_threshold")).toInt();
    const int cornerMax = canvas.value(QStringLiteral("corner_alpha_max")).toInt();
    const int tolerance = canvas.value(QStringLiteral("bbox_tolerance")).toInt();
    if (config.value(QStringLiteral("schema_version")).toInt() != 1 ||
        config.value(QStringLiteral("source_zip_sha256")).toString()
            != QLatin1String(kOwnerIconsZipSha256) ||
        config.value(QStringLiteral("kind")).toString()
            != QStringLiteral("owner-icons-preview-not-approved") ||
        icons.size() != 8 || side < 512 || side > 4096 ||
        canvas.value(QStringLiteral("height")).toInt() != side ||
        alphaThreshold < 0 || alphaThreshold > 32 ||
        cornerMax < 0 || cornerMax > 32 || tolerance < 0 || tolerance > 4) {
        *error = QStringLiteral("owner icons manifest contract is invalid");
        return false;
    }
    static const QSet<QString> expectedNames = {
        QStringLiteral("Browser"), QStringLiteral("Mail"),
        QStringLiteral("Files"), QStringLiteral("Calendar"),
        QStringLiteral("Photos"), QStringLiteral("Music"),
        QStringLiteral("Terminal"), QStringLiteral("Settings")
    };
    QSet<QString> checkedPaths;
    QSet<QString> checkedNames;
    auto verifyIcon = [&](const QJsonObject &item) -> bool {
        const QString name = item.value(QStringLiteral("name")).toString();
        const QString relative = item.value(QStringLiteral("path")).toString();
        const QString sha = item.value(QStringLiteral("sha256")).toString();
        const QJsonArray bbox = item.value(QStringLiteral("alpha_bbox")).toArray();
        const QStringList parts = relative.split(QLatin1Char('/'));
        if (!expectedNames.contains(name) || checkedNames.contains(name) ||
            parts.size() != 2 || parts.first() != QStringLiteral("icons") ||
            !relative.endsWith(QStringLiteral(".png")) ||
            relative.startsWith(QLatin1Char('/')) ||
            relative.contains(QLatin1Char('\\')) ||
            parts.contains(QStringLiteral("..")) ||
            checkedPaths.contains(relative) || sha.size() != 64 ||
            bbox.size() != 4) {
            *error = QStringLiteral("invalid or duplicate owner icon manifest entry");
            return false;
        }
        QVector<int> expectedBbox;
        for (const QJsonValue &coordinate : bbox) {
            if (!coordinate.isDouble() || coordinate.toInt() < 0 ||
                coordinate.toInt() > side) {
                *error = QStringLiteral("owner icon alpha bbox out of bounds");
                return false;
            }
            expectedBbox.append(coordinate.toInt());
        }
        if (expectedBbox.at(0) >= expectedBbox.at(2) ||
            expectedBbox.at(1) >= expectedBbox.at(3)) {
            *error = QStringLiteral("owner icon alpha bbox is empty");
            return false;
        }
        checkedPaths.insert(relative);
        checkedNames.insert(name);
        const QFileInfo asset(root.filePath(relative));
        if (!asset.exists() || !asset.isFile() || asset.isSymLink() ||
            asset.size() > 4'000'000 ||
            !asset.canonicalFilePath().startsWith(
                canonicalRoot + QLatin1Char('/'))) {
            *error = QStringLiteral("owner icon is missing, unsafe or outside the directory: ") + relative;
            return false;
        }
        QFile file(asset.absoluteFilePath());
        if (!file.open(QIODevice::ReadOnly)) {
            *error = QStringLiteral("cannot read owner icon: ") + relative;
            return false;
        }
        const QByteArray bytes = file.readAll();
        const QByteArray digest = QCryptographicHash::hash(
            bytes, QCryptographicHash::Sha256).toHex();
        if (digest != sha.toLatin1()) {
            *error = QStringLiteral("OWNER_ICON_SHA256_MISMATCH refusing substitute: ") + relative;
            return false;
        }
        QImageReader reader(asset.canonicalFilePath());
        const QSize dimensions = reader.size();
        if (reader.format().toLower() != "png" ||
            dimensions.width() != side || dimensions.height() != side) {
            *error = QStringLiteral("owner icon is not the exact square PNG canvas: ") + relative;
            return false;
        }
        const QImage image = reader.read();
        if (image.isNull() || !image.hasAlphaChannel() || image.depth() != 32) {
            *error = QStringLiteral("owner icon lacks a 32-bit alpha channel: ") + relative;
            return false;
        }
        const auto alphaAt = [&](int x, int y) -> int {
            return *(reinterpret_cast<const uchar *>(image.constScanLine(y))
                     + x * 4 + 3);
        };
        if (alphaAt(0, 0) > cornerMax ||
            alphaAt(side - 1, 0) > cornerMax ||
            alphaAt(0, side - 1) > cornerMax ||
            alphaAt(side - 1, side - 1) > cornerMax) {
            *error = QStringLiteral("owner icon corners are not transparent: ") + relative;
            return false;
        }
        int minX = side, minY = side, maxX = -1, maxY = -1;
        for (int y = 0; y < side; ++y) {
            const uchar *row = reinterpret_cast<const uchar *>(
                image.constScanLine(y));
            for (int x = 0; x < side; ++x) {
                if (row[x * 4 + 3] <= alphaThreshold)
                    continue;
                minX = qMin(minX, x);
                minY = qMin(minY, y);
                maxX = qMax(maxX, x);
                maxY = qMax(maxY, y);
            }
        }
        const int observed[4] = { minX, minY, maxX + 1, maxY + 1 };
        for (int i = 0; i < 4; ++i) {
            if (qAbs(observed[i] - expectedBbox.at(i)) > tolerance) {
                *error = QStringLiteral("owner icon transparent square bbox mismatch: ") + relative;
                return false;
            }
        }
        return true;
    };
    for (const QJsonValue &item : icons) {
        if (!item.isObject() || !verifyIcon(item.toObject()))
            return false;
    }
    if (checkedPaths.size() != 8 || checkedNames.size() != 8) {
        *error = QStringLiteral("incomplete owner icon set");
        return false;
    }
    return true;
}

// Owner-icons preview source. This provider deliberately contains NO painter,
// crop, matte, offset, scale or regeneration step: the QImage returned here
// is decoded straight from a file whose exact bytes were SHA-256 locked and
// alpha validated at startup (and re-hashed below). Any failure empties the
// cache so QQuickImage reports a missing image instead of a substitute.
OwnerIconsPreviewProvider::OwnerIconsPreviewProvider(
    const QString &previewRoot, QString *error)
    : QQuickImageProvider(QQuickImageProvider::Image) {
    const QString canonicalRoot = QDir(previewRoot).canonicalPath();
    if (canonicalRoot.isEmpty()) {
        *error = QStringLiteral("owner icons preview directory is missing");
        return;
    }
    QFile manifest(QStringLiteral(
        ":/Canopy/Classic/assets/owner_icons_20261126/manifest.json"));
    if (!manifest.open(QIODevice::ReadOnly)) {
        *error = QStringLiteral("embedded owner icons manifest missing");
        return;
    }
    const QJsonDocument json = QJsonDocument::fromJson(manifest.readAll());
    if (!json.isObject() || json.object().value(
            QStringLiteral("schema_version")).toInt() != 1) {
        *error = QStringLiteral("owner icons manifest is invalid");
        return;
    }
    const QJsonArray entries = json.object().value(
        QStringLiteral("icons")).toArray();
    if (entries.size() != 8) {
        *error = QStringLiteral("owner icons manifest needs exactly eight entries");
        return;
    }
    QSet<QString> names;
    for (const QJsonValue &value : entries) {
        const QJsonObject item = value.toObject();
        const QString name = item.value(QStringLiteral("name")).toString();
        const QString relative = item.value(QStringLiteral("path")).toString();
        const QString digest = item.value(QStringLiteral("sha256")).toString();
        const QStringList parts = relative.split(QLatin1Char('/'));
        if (name.isEmpty() || names.contains(name) ||
            relative.isEmpty() || parts.size() != 2 ||
            parts.first() != QStringLiteral("icons") ||
            !relative.endsWith(QStringLiteral(".png")) ||
            relative.contains(QLatin1Char('\\')) ||
            parts.contains(QStringLiteral("..")) || digest.size() != 64) {
            *error = QStringLiteral("invalid owner icons manifest entry");
            m_images.clear();
            return;
        }
        names.insert(name);
        const QString path = QDir(canonicalRoot).filePath(relative);
        const QFileInfo info(path);
        if (!info.exists() || !info.isFile() || info.isSymLink() ||
            info.size() > 4'000'000 ||
            !info.canonicalFilePath().startsWith(
                canonicalRoot + QLatin1Char('/'))) {
            *error = QStringLiteral("owner icon file is missing or unsafe");
            m_images.clear();
            return;
        }
        QFile file(path);
        if (!file.open(QIODevice::ReadOnly)) {
            *error = QStringLiteral("owner icon file is unreadable");
            m_images.clear();
            return;
        }
        const QByteArray bytes = file.readAll();
        if (QString::fromLatin1(QCryptographicHash::hash(
                bytes, QCryptographicHash::Sha256).toHex()).toLower() !=
            digest.toLower()) {
            *error = QStringLiteral("owner icon SHA-256 mismatch, refusing substitute");
            m_images.clear();
            return;
        }
        QImageReader reader(path);
        const QSize size = reader.size();
        if (reader.format().toLower() != "png" ||
            !size.isValid() || size.width() != size.height() ||
            size.width() < 512 || size.width() > 4096) {
            *error = QStringLiteral("owner icon is not a bounded square PNG");
            m_images.clear();
            return;
        }
        const QImage image = reader.read();
        if (image.isNull() || !image.hasAlphaChannel()) {
            *error = QStringLiteral("owner icon has no transparency");
            m_images.clear();
            return;
        }
        m_images.insert(name.toLower(), image);
    }
}

QImage OwnerIconsPreviewProvider::requestImage(const QString &id, QSize *size,
                                               const QSize &requestedSize) {
    Q_UNUSED(requestedSize);
    const QImage exact = m_images.value(id.toLower());
    if (exact.isNull()) {
        if (size)
            *size = QSize();
        return QImage(); // No SVG or regenerated fallback is ever consulted.
    }
    if (size)
        *size = exact.size();
    return exact; // Exact decoded PNG bytes; QML owns the frozen 54px slot.
}

// Local photo only; never download artwork, follow symlinks, or decode an
// unbounded image. QImageReader checks headers without allocating a bitmap.
static bool verifyLandscapeWallpaper(const QString &filePath,
                                     QString *canonicalPath, QString *error) {
    const QFileInfo file(filePath);
    if (!file.exists() || !file.isFile() || file.isSymLink() ||
        file.size() <= 0 || file.size() > 24'000'000) {
        *error = QStringLiteral("wallpaper must be a regular local image (up to 24 MB)");
        return false;
    }
    const QString extension = file.suffix().toLower();
    if (extension != QStringLiteral("png") &&
        extension != QStringLiteral("jpg") &&
        extension != QStringLiteral("jpeg")) {
        *error = QStringLiteral("wallpaper must be PNG or JPEG");
        return false;
    }
    const QString canonical = file.canonicalFilePath();
    if (canonical.isEmpty()) {
        *error = QStringLiteral("wallpaper path is invalid");
        return false;
    }
    QImageReader reader(canonical);
    const QByteArray format = reader.format().toLower();
    if (!reader.canRead() ||
        (format != "png" && format != "jpeg" && format != "jpg")) {
        *error = QStringLiteral("wallpaper content is not a readable PNG/JPEG");
        return false;
    }
    const QSize size = reader.size();
    if (!size.isValid() || size.width() < 1920 || size.height() < 1080 ||
        size.width() > 8192 || size.height() > 8192 ||
        qint64(size.width()) * size.height() > 32'000'000 ||
        double(size.width()) / size.height() < 1.45 ||
        double(size.width()) / size.height() > 2.15) {
        *error = QStringLiteral("wallpaper must be landscape, at least 1920x1080, at most 32 megapixels");
        return false;
    }
    *canonicalPath = canonical;
    return true;
}

// In-process host-state controller for Classic quick controls. It reuses the
// already-defined canopy_core.host_events v2 contract: the trusted owner
// delivers an *already-produced*, bounded payload on an allowlisted topic
// directly in this process. This class never creates an event bus, subscribes
// to a transport, opens a socket, starts a service/daemon, spawns a process or
// changes the host. No new topic or field name is introduced; every label is a
// fixed token from canopy_features.system.quick_controls_state. QML receives
// only view(domain), the same contract the Python adapter implements.
class QuickControlsHostStateController final : public QObject {
    Q_OBJECT
public:
    explicit QuickControlsHostStateController(QObject *parent = nullptr)
        : QObject(parent) {}

    // Trusted, in-process delivery. The whole payload is validated before any
    // member changes; a malformed field leaves the previous snapshot intact
    // (fail closed). Unknown fields belong to other consumers: ignored, never
    // echoed. No caller text ever reaches a status label.
    Q_INVOKABLE bool applyHostEvent(const QString &topic, const QVariantMap &payload) {
        static const QSet<QString> allowedTopics = {
            QStringLiteral("capabilities.report"),
            QStringLiteral("app.catalog.changed"),
            QStringLiteral("window.state.changed"),
            QStringLiteral("session.state.changed"),
        };
        if (!allowedTopics.contains(topic))
            return false;

        bool haveNetwork = false, network = false;
        bool haveMuted = false, muted = false;
        bool haveCharging = false, charging = false;
        int volume = -1, brightness = -1;
        bool settingsBridge = m_settingsBridge;
        QString source = m_source;
        for (auto it = payload.cbegin(); it != payload.cend(); ++it) {
            const QString key = it.key();
            const QVariant value = it.value();
            if (key == QStringLiteral("network_connected")) {
                if (value.metaType() != QMetaType(QMetaType::Bool))
                    return false;
                network = value.toBool();
                haveNetwork = true;
            } else if (key == QStringLiteral("audio_muted")) {
                if (value.metaType() != QMetaType(QMetaType::Bool))
                    return false;
                muted = value.toBool();
                haveMuted = true;
            } else if (key == QStringLiteral("battery_charging")) {
                if (value.metaType() != QMetaType(QMetaType::Bool))
                    return false;
                charging = value.toBool();
                haveCharging = true;
            } else if (key == QStringLiteral("volume_percent")
                       || key == QStringLiteral("brightness_percent")) {
                // A bool is an int in Qt's variant system: reject it explicitly
                // so a hostile caller cannot turn "true" into volume 1.
                if (value.metaType() != QMetaType(QMetaType::Int))
                    return false;
                const int percent = value.toInt();
                if (percent < 0 || percent > 100)
                    return false;
                if (key == QStringLiteral("volume_percent"))
                    volume = percent;
                else
                    brightness = percent;
            } else if (key == QStringLiteral("settings_bridge")) {
                if (value.metaType() != QMetaType(QMetaType::Bool))
                    return false;
                settingsBridge = value.toBool();
            } else if (key == QStringLiteral("source")) {
                if (value.metaType() != QMetaType(QMetaType::QString))
                    return false;
                source = value.toString();
                if (source.size() > 64)
                    return false;
                for (const QChar ch : source) {
                    const ushort code = ch.unicode();
                    const bool legal = (code >= 'a' && code <= 'z')
                        || (code >= '0' && code <= '9')
                        || code == '_' || code == '.' || code == ':'
                        || code == '-';
                    if (!legal)
                        return false;
                }
            }
            // Other consumers' fields are ignored; nothing is interpolated.
        }

        // Commit only after every field passed validation.
        m_hasNetwork = haveNetwork;
        m_network = network;
        m_hasMuted = haveMuted;
        m_muted = muted;
        m_hasCharging = haveCharging;
        m_charging = charging;
        m_volume = volume;
        m_brightness = brightness;
        m_settingsBridge = settingsBridge;
        m_source = source;
        emit viewChanged();
        return true;
    }

    // The single read-only view() surface consumed by QuickControlsOverlay.qml.
    Q_INVOKABLE QVariantMap view(const QString &domain) const {
        QVariantMap result;
        if (domain != QStringLiteral("network") && domain != QStringLiteral("audio")
                && domain != QStringLiteral("power")
                && domain != QStringLiteral("session")) {
            result.insert(QStringLiteral("domain"), QStringLiteral("unknown"));
            result.insert(QStringLiteral("status"), QStringLiteral("unknown"));
            result.insert(QStringLiteral("status_label"),
                          QStringLiteral("Unknown — no host status"));
            result.insert(QStringLiteral("source"), QStringLiteral("none"));
            result.insert(QStringLiteral("observed"), false);
            result.insert(QStringLiteral("availability"), QStringLiteral("UNAVAILABLE"));
            insertDecision(result, QStringLiteral("control"), false,
                           QStringLiteral("invalid-domain"));
            insertDecision(result, QStringLiteral("settings"), false,
                           QStringLiteral("invalid-domain"));
            return result;
        }

        QString token;
        bool observed = false;
        if (domain == QStringLiteral("network") && m_hasNetwork) {
            token = m_network ? QStringLiteral("connected")
                              : QStringLiteral("disconnected");
            observed = true;
        } else if (domain == QStringLiteral("audio") && m_hasMuted) {
            token = m_muted ? QStringLiteral("muted") : QStringLiteral("unmuted");
            observed = true;
        } else if (domain == QStringLiteral("power") && m_hasCharging) {
            token = m_charging ? QStringLiteral("charging")
                               : QStringLiteral("discharging");
            observed = true;
        }
        // Session stays unknown: the compiled shell has no reconciled session
        // source and must not invent one.

        result.insert(QStringLiteral("domain"), domain);
        result.insert(QStringLiteral("status"),
                      token.isEmpty() ? QStringLiteral("unknown") : token);
        result.insert(QStringLiteral("status_label"), labelFor(token));
        result.insert(QStringLiteral("source"),
                      observed ? m_source : QStringLiteral("none"));
        result.insert(QStringLiteral("observed"), observed);

        const bool privileged = domain == QStringLiteral("power")
                             || domain == QStringLiteral("session");
        insertDecision(result, QStringLiteral("control"), false,
                       privileged ? QStringLiteral("privileged-host-change")
                                  : QStringLiteral("no-host-interface"));
        insertDecision(result, QStringLiteral("settings"), m_settingsBridge,
                       m_settingsBridge ? QStringLiteral("ok")
                                        : QStringLiteral("bridge-disabled"));
        result.insert(QStringLiteral("availability"),
                      m_settingsBridge ? QStringLiteral("AVAILABLE")
                                       : QStringLiteral("UNAVAILABLE"));

        QString kind;
        int value = -1;
        if (domain == QStringLiteral("audio") && m_volume >= 0) {
            kind = QStringLiteral("volume");
            value = m_volume;
        } else if (domain == QStringLiteral("power") && m_brightness >= 0) {
            kind = QStringLiteral("brightness");
            value = m_brightness;
        }
        result.insert(QStringLiteral("detail_kind"), kind);
        result.insert(QStringLiteral("detail_value"), value);
        return result;
    }

signals:
    // Emitted only after a complete, validated commit. The compiled shell
    // rebinds the existing hostState property so QML bindings that call
    // view() are invalidated without editing any visual QML.
    void viewChanged();

private:
    static QString labelFor(const QString &token) {
        if (token == QStringLiteral("connected")) return QStringLiteral("Connected");
        if (token == QStringLiteral("disconnected")) return QStringLiteral("Not connected");
        if (token == QStringLiteral("muted")) return QStringLiteral("Muted");
        if (token == QStringLiteral("unmuted")) return QStringLiteral("Sound on");
        if (token == QStringLiteral("charging")) return QStringLiteral("Charging");
        if (token == QStringLiteral("discharging")) return QStringLiteral("On battery");
        return QStringLiteral("Unknown — no host status");
    }

    static void insertDecision(QVariantMap &view, const QString &key,
                               bool allowed, const QString &reason) {
        QString disclosure;
        if (reason == QStringLiteral("ok"))
            disclosure = QStringLiteral("Available");
        else if (reason == QStringLiteral("bridge-disabled"))
            disclosure = QStringLiteral("Unavailable — host control bridge disabled");
        else if (reason == QStringLiteral("privileged-host-change"))
            disclosure = QStringLiteral("Unavailable — privileged host changes are not performed");
        else if (reason == QStringLiteral("invalid-domain"))
            disclosure = QStringLiteral("Unavailable — unknown control domain");
        else
            disclosure = QStringLiteral("Unavailable — no host control interface");
        QVariantMap decision;
        decision.insert(QStringLiteral("allowed"), allowed);
        decision.insert(QStringLiteral("reason"), reason);
        decision.insert(QStringLiteral("disclosure"), disclosure);
        view.insert(key, decision);
    }

    bool m_hasNetwork = false;
    bool m_network = false;
    bool m_hasMuted = false;
    bool m_muted = false;
    bool m_hasCharging = false;
    bool m_charging = false;
    int m_volume = -1;
    int m_brightness = -1;
    bool m_settingsBridge = false;
    QString m_source = QStringLiteral("host-events");
};

// Bounded, event-driven compiled seam for the four reviewed protocol-v2 host
// event topics. A trusted host calls dispatch() only when a real, already
// produced event arrives: this class creates no bus, subscription, transport,
// socket, process, service, timer or poll loop. It adds no topic, payload field
// or protocol version; the topic set is the frozen one in HOST_EVENT_CONTRACT.
// Each destination bridge keeps its own fail-closed payload validation, so the
// dispatcher only guards the trust boundary (topic, non-empty payload and a
// bounded overload gate), routes the payload to the matching already-merged
// bridge and records a fixed outcome token. No caller text is ever echoed into
// an outcome or a log. There is no process-lifetime event freeze: a lazy token
// bucket is refilled from a monotonic clock sampled only inside dispatch(), so
// sustained valid events keep routing while a burst of overload is refused
// with a truthful deferred token. A fresh catalog refresh is never dropped:
// one boolean latch carries it to the next dispatch that observes a token, so
// authoritative reconciliation cannot be starved by a same-tick valid flood.
// The latch is one bit, not a queue: no timer object, thread, sleep, poll loop,
// retry path or background wakeup is created.
class ClassicHostEventBridge final : public QObject {
    Q_OBJECT
public:
    using ClockFn = std::function<qint64()>;
    // Hard bounds, never caller-configurable: 16 tokens refill one per second,
    // history stays at 16 entries, catalog refresh coalescing keeps at most
    // four fingerprints, and one boolean carries a pending refresh. All are
    // fixed-size; none grow with the event count.
    static constexpr int kBucketCapacity = 16;
    static constexpr qint64 kRefillMs = 1000;
    static constexpr int kMaxHistory = 16;
    static constexpr int kDuplicateWindow = 4;

    explicit ClassicHostEventBridge(
        QuickControlsHostStateController &quickControls,
        WindowActivationState &activation, ClockFn clock = ClockFn(),
        QObject *parent = nullptr)
        : QObject(parent), m_quickControls(&quickControls),
          m_activation(&activation), m_clock(std::move(clock)) {
        m_timer.start();
        m_lastRefillMs = now();
    }

    // The exact four topics of canopy_core.host_events protocol v2. Exact
    // spelling is required; there is no dynamic registration or fifth topic.
    QStringList allowedTopics() const {
        return {
            QStringLiteral("app.catalog.changed"),
            QStringLiteral("window.state.changed"),
            QStringLiteral("session.state.changed"),
            QStringLiteral("capabilities.report")
        };
    }

    Q_INVOKABLE bool dispatch(const QString &topic, const QVariantMap &payload) {
        ++m_total;
        // The monotonic clock is sampled only here, on a real event. refill()
        // and the latch flush are both event-driven: no timer, poll or retry.
        refill();
        flushPendingRefresh();
        if (!allowedTopics().contains(topic) || payload.isEmpty()) {
            record(QStringLiteral("rejected"));
            return false;
        }
        if (topic == QStringLiteral("capabilities.report")
                || topic == QStringLiteral("session.state.changed")) {
            // Quick-controls state and display power detail (brightness) are
            // the single read-only view of the existing controller. Session
            // observations stay fail-closed: view("session") remains unknown
            // until a reconciled source exists, so no privileged control opens.
            if (!m_quickControls->applyHostEvent(topic, payload)) {
                record(QStringLiteral("rejected"));
                return false;
            }
            const bool throttled = !takeToken();
            // The authoritative commit already happened. Never report failure
            // for committed state: the deferred token says the bucket was
            // empty while the state is fresh.
            if (topic == QStringLiteral("capabilities.report")) {
                record(throttled ? QStringLiteral("quick-controls-applied-deferred")
                                 : QStringLiteral("quick-controls-applied"));
            } else {
                record(throttled ? QStringLiteral("session-observed-deferred")
                                 : QStringLiteral("session-observed"));
            }
            return true;
        }
        if (topic == QStringLiteral("window.state.changed")) {
            // The window bridge owns the snapshot contract. Check only that
            // its frozen required keys are present before delegating, so a
            // malformed token cannot call clear() on live activation state.
            for (const QString &key : snapshotKeys()) {
                if (!payload.contains(key)) {
                    record(QStringLiteral("rejected"));
                    return false;
                }
            }
            if (!m_activation->applySnapshot(payload)) {
                record(QStringLiteral("window-rejected"));
                return false;
            }
            const bool throttled = !takeToken();
            record(throttled ? QStringLiteral("window-applied-deferred")
                             : QStringLiteral("window-applied"));
            return true;
        }
        // app.catalog.changed: native catalog re-production belongs to the
        // already-merged host bridge, not to the compiled shell. Publish a
        // bounded refresh token only: no path discovery, process, poll or
        // visual/asset edit is introduced here.
        // Bounded duplicate suppression: within one refill tick, identical
        // catalog refresh payload shapes coalesce to one signal. The stored
        // state is a four-slot ring of integer fingerprints, never caller text.
        const quint64 fingerprint = refreshFingerprint(
            m_lastRefillMs / kRefillMs, payload);
        if (m_recentRefreshKeys.contains(fingerprint)) {
            record(QStringLiteral("catalog-refresh-coalesced"));
            return true;
        }
        if (m_recentRefreshKeys.size() == kDuplicateWindow)
            m_recentRefreshKeys.removeFirst();
        m_recentRefreshKeys.append(fingerprint);
        // Token ordering: emit the authoritative refresh before spending the
        // bucket token, and latch the one-bit request if no token is present.
        // A duplicate never spends a token; a pending refresh is flushed by
        // the next dispatch that observes one, so no flood can lose it.
        if (m_tokens > 0) {
            // Authoritative emission precedes the token charge: a fresh
            // refresh is never lost to an exhausted bucket.
            emit catalogRefreshRequested();
            takeToken();
            ++m_refreshSignals;
            record(QStringLiteral("catalog-refresh-requested"));
        } else {
            m_refreshPending = true;
            record(QStringLiteral("catalog-refresh-pending"));
        }
        return true;
    }

    Q_INVOKABLE int dispatchCount() const { return m_total; }
    Q_INVOKABLE int acceptedCount() const { return m_accepted; }
    Q_INVOKABLE int rejectedCount() const { return m_rejected; }
    Q_INVOKABLE QString lastOutcome() const { return m_lastOutcome; }
    Q_INVOKABLE QStringList outcomeHistory() const { return m_history; }
    // Observability for the compiled self-test only: no new transport or
    // protocol surface. Both values are bounded by fixed-size state.
    Q_INVOKABLE int refreshSignalCount() const { return m_refreshSignals; }
    Q_INVOKABLE bool refreshPending() const { return m_refreshPending; }
    Q_INVOKABLE int recentRefreshKeys() const {
        return m_recentRefreshKeys.size();
    }

signals:
    void catalogRefreshRequested();

private:
    static const QStringList &snapshotKeys() {
        static const QStringList keys = {
            QStringLiteral("schema"), QStringLiteral("backend"),
            QStringLiteral("negotiation"), QStringLiteral("sequence"),
            QStringLiteral("installed"), QStringLiteral("owners"),
            QStringLiteral("grants"), QStringLiteral("launcherEnabled")
        };
        return keys;
    }

    // Monotonic clock sampled only from dispatch(): there is no timer object,
    // thread, sleep, poll loop or background wakeup anywhere in this seam.
    qint64 now() const {
        return m_clock ? m_clock() : m_timer.elapsed();
    }

    void refill() {
        const qint64 current = now();
        if (current <= m_lastRefillMs)
            return;
        const qint64 elapsed = current - m_lastRefillMs;
        const qint64 steps = elapsed / kRefillMs;
        if (steps <= 0)
            return;
        m_tokens = qMin<int>(
            kBucketCapacity,
            m_tokens + static_cast<int>(qMin<qint64>(steps, kBucketCapacity)));
        m_lastRefillMs = current - (elapsed % kRefillMs);
    }

    bool takeToken() {
        refill();
        if (m_tokens == 0)
            return false;
        --m_tokens;
        return true;
    }

    // One-bit deferred authoritative catalog refresh. Called only from
    // dispatch() on a real event: when a token is available the latch emits
    // exactly once and clears. Reconciliation is exempt from the overload
    // charge because its work already happened in the producer bridge; no
    // queue, retry loop, timer or thread is introduced.
    void flushPendingRefresh() {
        if (!m_refreshPending || m_tokens == 0)
            return;
        m_refreshPending = false;
        emit catalogRefreshRequested();
        ++m_refreshSignals;
    }

    static quint64 refreshFingerprint(qint64 tick, const QVariantMap &payload) {
        // QVariantMap iterates in sorted key order; only a bounded integer
        // fingerprint is retained, never caller text.
        QString canonical = QString::number(tick);
        const QStringList keys = payload.keys();
        for (const QString &key : keys) {
            const QVariant value = payload.value(key);
            canonical += QLatin1Char('|') + key + QLatin1Char(':');
            canonical += QString::number(value.metaType().id());
            canonical += QLatin1Char('=') + value.toString();
        }
        return static_cast<quint64>(qHash(canonical));
    }

    void record(const QString &outcome) {
        const bool rejected = outcome == QStringLiteral("rejected")
            || outcome == QStringLiteral("window-rejected");
        if (rejected)
            ++m_rejected;
        else
            ++m_accepted;
        m_lastOutcome = outcome;
        if (m_history.size() == kMaxHistory)
            m_history.removeFirst();
        m_history.append(outcome);
    }

    QuickControlsHostStateController *m_quickControls;
    WindowActivationState *m_activation;
    QElapsedTimer m_timer;
    ClockFn m_clock;
    qint64 m_lastRefillMs = 0;
    int m_tokens = kBucketCapacity;
    bool m_refreshPending = false;
    int m_refreshSignals = 0;
    QVector<quint64> m_recentRefreshKeys;
    int m_total = 0;
    int m_accepted = 0;
    int m_rejected = 0;
    QString m_lastOutcome = QStringLiteral("unset");
    QStringList m_history;
};

int main(int argc, char *argv[]) {
    QGuiApplication app(argc, argv);
    QGuiApplication::setApplicationDisplayName(QStringLiteral("Canopy Classic Spike"));
    const QStringList args = QCoreApplication::arguments();
    // Native Linux app launching is opt-in. Default preview visuals, dock
    // geometry and screenshot contracts are unchanged when the flag is absent.
    const bool enableSystemApps = args.contains(QStringLiteral("--enable-system-apps"));
    SystemAppLauncher systemLauncher(enableSystemApps);
    WindowActivationState activationState;
    SettingsPreferencesBridge settingsPreferences;
    // QML animation durations read this one policy object. It is declared
    // before the engine so it outlives every binding that references it.
    ReducedMotionBridge reducedMotion(settingsPreferences.reducedMotion());
    // Declared before the engine so the QML status labels can reach the
    // version-guarded announcement path for their whole lifetime.
    StatusAnnounceBridge statusAnnouncer;
    QObject::connect(&settingsPreferences,
                     &SettingsPreferencesBridge::preferenceChanged,
                     &reducedMotion,
                     [&reducedMotion](const QString &key, const QString &value) {
        if (key == QStringLiteral("reduced_motion"))
            reducedMotion.setUserPreference(value);
    });
#if QT_VERSION >= QT_VERSION_CHECK(6, 12, 0)
    QObject::connect(QGuiApplication::styleHints()->accessibility(),
                     &QAccessibilityHints::motionPreferenceChanged, &reducedMotion,
                     [&reducedMotion] { reducedMotion.refreshNativePreference(); });
#endif
    // Declared before the QQmlApplicationEngine below so this trusted controller
    // outlives the engine, the context property and every QML object using it.
    QuickControlsHostStateController hostStateController;
    // Opt-in desktop-entry catalogue: inactive unless --launcher-catalog is
    // given with a valid, bounded snapshot. Both objects outlive the engine.
    LauncherCatalogModel launcherCatalog;
    LauncherCatalogBridge launcherCatalogBridge(launcherCatalog);
    // One compiled host-event seam for the four reviewed protocol-v2 tokens.
    // It is declared before the engine and routes only to already-merged
    // bridges that outlive it; it owns no transport, timer or poll source.
    ClassicHostEventBridge hostEventBridge(hostStateController, activationState);
    const QString activationBackend = activationBackendId();
    activationState.applySnapshot(
        hostActivationSnapshot(systemLauncher, activationBackend, 1));
    const int activationSnapshotIndex = args.indexOf(
        QStringLiteral("--window-activation-snapshot"));
    if (activationSnapshotIndex >= 0) {
        if (activationSnapshotIndex + 1 >= args.size()
                || args.at(activationSnapshotIndex + 1).startsWith(QLatin1Char('-'))) {
            qCritical() << "CANOPY_ACTIVATION_SNAPSHOT_FAIL: missing path";
            return 2;
        }
        if (loadActivationSnapshotFile(
                    activationState, args.at(activationSnapshotIndex + 1))) {
            qInfo() << "CANOPY_ACTIVATION_SNAPSHOT_APPLIED";
        } else {
            qWarning() << "CANOPY_ACTIVATION_SNAPSHOT_REJECTED_FAIL_CLOSED";
        }
    } else if (activationBackend.isEmpty()) {
        qWarning() << "CANOPY_ACTIVATION_BACKEND_UNKNOWN_FAIL_CLOSED";
    }
    if (args.contains(QStringLiteral("--self-test-launcher-catalog-model")))
        return LauncherCatalogModel::selfTest() ? 0 : 1;
    // Opt-in host bridge: one explicit, read-only snapshot file. Absence,
    // wrong arguments or any malformed row leaves the approved catalogue and
    // all visuals untouched. No XDG walk, network or privileged operation.
    const int launcherCatalogIndex = args.indexOf(
        QStringLiteral("--launcher-catalog"));
    if (launcherCatalogIndex >= 0) {
        if (launcherCatalogIndex + 1 >= args.size()
            || args.at(launcherCatalogIndex + 1).startsWith(QLatin1Char('-'))) {
            qWarning() << "CANOPY_LAUNCHER_CATALOG_REJECTED_FAIL_CLOSED: missing path";
        } else if (launcherCatalog.loadFromFile(
                       args.at(launcherCatalogIndex + 1))) {
            qInfo() << "CANOPY_LAUNCHER_CATALOG_CONNECTED: opt-in rows"
                    << launcherCatalog.rowCount();
        } else {
            qWarning() << "CANOPY_LAUNCHER_CATALOG_REJECTED_FAIL_CLOSED";
        }
    }
    const bool launcherFixture = args.contains(QStringLiteral("--self-test-launcher-launch-fixture"));
    if (args.contains(QStringLiteral("--self-test-system-apps-capability"))) {
#ifdef CANOPY_HAVE_GIO
        qInfo() << "CANOPY_GIO_ENABLED";
#else
        qInfo() << "CANOPY_GIO_DISABLED";
#endif
        return 0;
    }
    if (args.contains(QStringLiteral("--self-test-system-apps-fixture"))) {
        // CI supplies a disposable XDG_DATA_HOME with a nemo.desktop whose
        // Exec touches a marker. This exercises the real GIO launch path and
        // never opens any of the current user's applications.
        if (!enableSystemApps || !systemLauncher.canLaunch(QStringLiteral("Files"))
            || !systemLauncher.launch(QStringLiteral("Files"))) {
            qCritical() << "SYSTEM_APP_LAUNCH_FIXTURE_FAIL: GIO desktop launch unsuccessful";
            return 1;
        }
        qInfo() << "SYSTEM_APP_LAUNCH_FIXTURE_PASS: GIO accepted isolated desktop entry";
        return 0;
    }
    if (args.contains(QStringLiteral("--self-test-system-apps"))) {
        // Never executes a valid desktop app. Prove shell text, paths, desktop
        // IDs and free-form input cannot cross the fixed eight-name allowlist.
        const QStringList denied = {
            QStringLiteral("sh -c 'touch /tmp/canopy-bad'"),
            QStringLiteral("../firefox.desktop"),
            QStringLiteral("Browser;echo hacked"),
            QStringLiteral("firefox.desktop"),
            QStringLiteral(""),
            QStringLiteral("Unknown")
        };
        for (const QString &value : denied) {
            if (systemLauncher.canLaunch(value) || systemLauncher.launch(value)) {
                qCritical() << "SYSTEM_APP_LAUNCH_TEST_FAIL: arbitrary launch accepted";
                return 1;
            }
        }
        if (!enableSystemApps && (systemLauncher.canLaunch(QStringLiteral("Browser"))
                                  || systemLauncher.launch(QStringLiteral("Browser")))) {
            qCritical() << "SYSTEM_APP_LAUNCH_TEST_FAIL: launch not opt-in";
            return 1;
        }
        qInfo() << "SYSTEM_APP_LAUNCH_TEST_PASS: unknown or dangerous actions refused, no application executed";
        return 0;
    }
    const int approvedIndex = args.indexOf(QStringLiteral("--approved-art-dir"));
    const bool approvedMode = approvedIndex >= 0;
    const int ownerIconsIndex = args.indexOf(
        QStringLiteral("--owner-icons-preview"));
    const bool ownerIconsMode = ownerIconsIndex >= 0;
    if (ownerIconsMode && !approvedMode) {
        qCritical() << "OWNER_ICONS_PREVIEW_FAIL: --owner-icons-preview requires --approved-art-dir";
        return 2;
    }
    if (ownerIconsMode && (ownerIconsIndex + 1 >= args.size()
        || args.at(ownerIconsIndex + 1).startsWith(QLatin1Char('-')))) {
        qCritical() << "OWNER_ICONS_PREVIEW_FAIL: missing --owner-icons-preview PATH";
        return 2;
    }
    const bool framingReviewMode = args.contains(QStringLiteral("--icon-framing-review"));
    if (framingReviewMode && !approvedMode) {
        qCritical() << "ICON_FRAMING_REVIEW_FAIL: exact SHA-locked approved art required";
        return 2;
    }
    // PR #580 registered the proven v3 five-icon renderer, but this shell
    // still constructed it with every review flag false, so the corrected
    // Mail/Terminal/Settings pixels never reached the default runtime.
    // Select the proven clean-matte + five-center composition by default;
    // the explicit flags below are exact, fail-closed rollbacks.
    const bool dockOriginalFitMode =
        args.contains(QStringLiteral("--dock-original-fit"));
    const bool dockInnerReviewMode =
        args.contains(QStringLiteral("--dock-inner-framing-review"));
    const bool dockBalancedFitReviewMode =
        args.contains(QStringLiteral("--dock-balanced-fit-review"));
    const bool explicitOpticalBalanceReview =
        args.contains(QStringLiteral("--dock-optical-balance-review"));
    const bool dockCleanEdgesReviewMode =
        args.contains(QStringLiteral("--dock-clean-edges-review"));
    const bool dockFiveCenterReviewMode =
        args.contains(QStringLiteral("--dock-five-center-review"));
    const int iconReviewFlags = (dockInnerReviewMode ? 1 : 0)
        + (dockBalancedFitReviewMode ? 1 : 0)
        + (explicitOpticalBalanceReview ? 1 : 0)
        + (dockCleanEdgesReviewMode ? 1 : 0)
        + (dockFiveCenterReviewMode ? 1 : 0);
    if (iconReviewFlags > 1) {
        qCritical() << "DOCK_OPTICAL_BALANCE_FAIL: conflicting dock visual modes";
        return 2;
    }
    if (dockOriginalFitMode && iconReviewFlags > 0) {
        qCritical() << "DOCK_OPTICAL_BALANCE_FAIL: original fit cannot combine with previews";
        return 2;
    }
    const bool dockOpticalBalanceReviewMode =
        approvedMode && explicitOpticalBalanceReview;
    const bool dockCleanEdgesReviewModeSelected =
        approvedMode && !dockOriginalFitMode &&
        !dockInnerReviewMode && !dockBalancedFitReviewMode &&
        !explicitOpticalBalanceReview;
    // --dock-clean-edges-review preserves the previous five-icon appearance
    // as an exact rollback; Calendar, Photos and Music are never targeted.
    const bool dockFiveCenterModeSelected =
        dockCleanEdgesReviewModeSelected &&
        (dockFiveCenterReviewMode || !dockCleanEdgesReviewMode);
    if (dockInnerReviewMode && !approvedMode) {
        qCritical() << "DOCK_INNER_FRAMING_REVIEW_FAIL: exact SHA-locked approved art required";
        return 2;
    }
    if (dockBalancedFitReviewMode && !approvedMode) {
        qCritical() << "DOCK_BALANCED_FIT_REVIEW_FAIL: approved SHA-locked art required";
        return 2;
    }
    if (explicitOpticalBalanceReview && !approvedMode) {
        qCritical() << "DOCK_OPTICAL_BALANCE_FAIL: approved SHA-locked originals required";
        return 2;
    }
    if (dockOriginalFitMode && !approvedMode) {
        qCritical() << "DOCK_OPTICAL_BALANCE_FAIL: original fit requires approved art";
        return 2;
    }
    if (dockCleanEdgesReviewMode && !approvedMode) {
        qCritical() << "DOCK_CLEAN_EDGES_FAIL: SHA-locked approved art required";
        return 2;
    }
    if (dockFiveCenterReviewMode && !approvedMode) {
        qCritical() << "DOCK_FIVE_CENTER_FAIL: exact approved icon masters required";
        return 2;
    }
    const bool requireApproved = args.contains(QStringLiteral("--self-test-approved"));
    const int landscapeIndex = args.indexOf(QStringLiteral("--landscape-wallpaper"));
    const bool landscapeMode = landscapeIndex >= 0;
    const int terminalRefinementIndex = args.indexOf(QStringLiteral("--terminal-refinement"));
    QString landscapePath;
    if (landscapeMode) {
        if (landscapeIndex + 1 >= args.size() ||
            args.at(landscapeIndex + 1).startsWith(QLatin1Char('-'))) {
            qCritical() << "LANDSCAPE_WALLPAPER_FAIL: missing --landscape-wallpaper PATH";
            return 2;
        }
        QString error;
        if (!verifyLandscapeWallpaper(args.at(landscapeIndex + 1),
                                      &landscapePath, &error)) {
            qCritical().noquote() << "LANDSCAPE_WALLPAPER_FAIL:" << error;
            return 3;
        }
        qInfo() << "CANOPY_LANDSCAPE_WALLPAPER_VERIFIED: local PNG/JPEG";
    }
    if (requireApproved && !approvedMode) {
        qCritical() << "APPROVED_ART_FAIL: --self-test-approved requires --approved-art-dir";
        return 2;
    }
    QString approvedRoot;
    // Byte-exact PNG payloads already hashed by the approved-art gate. They
    // are handed to the icon provider so startup never reopens the same files;
    // cleared as soon as the provider has decoded its fixed cache.
    QHash<QString, QByteArray> verifiedArtBytes;
    if (approvedMode) {
        if (approvedIndex + 1 >= args.size() || args.at(approvedIndex + 1).startsWith(QLatin1Char('-'))) {
            qCritical() << "APPROVED_ART_FAIL: missing --approved-art-dir PATH";
            return 2;
        }
        const QString requested = args.at(approvedIndex + 1);
        QString error;
        if (!verifyExactArtwork(requested, !landscapeMode, &error,
                                &verifiedArtBytes)) {
            qCritical().noquote() << "APPROVED_ART_FAIL:" << error;
            return 3;
        }
        approvedRoot = QDir(requested).canonicalPath();
        qInfo() << (landscapeMode ?
            "CANOPY_APPROVED_ART_VERIFIED: eight exact PNG icons; landscape wallpaper separately checked" :
            "CANOPY_APPROVED_ART_VERIFIED: eight exact PNG icons and legacy blue wave");
    }
    QString ownerRoot;
    if (ownerIconsMode) {
        QString ownerError;
        if (!verifyOwnerIconsPreview(args.at(ownerIconsIndex + 1), &ownerError)) {
            qCritical().noquote() << "OWNER_ICONS_PREVIEW_FAIL:" << ownerError;
            return 3;
        }
        ownerRoot = QDir(args.at(ownerIconsIndex + 1)).canonicalPath();
    }
    // The new art is a proposal only; verify it separately and never
    // overwrite or bypass the eight SHA-locked, user-approved master PNGs.
    QString terminalCandidatePath;
    if (terminalRefinementIndex >= 0) {
        if (!approvedMode || terminalRefinementIndex + 1 >= args.size() ||
            args.at(terminalRefinementIndex + 1).startsWith(QLatin1Char('-'))) {
            qCritical() << "TERMINAL_REFINEMENT_FAIL: requires approved art and a PNG path";
            return 2;
        }
        const QFileInfo candidate(args.at(terminalRefinementIndex + 1));
        if (!candidate.exists() || !candidate.isFile() || candidate.isSymLink() ||
            candidate.size() < 256 || candidate.size() > 5'000'000) {
            qCritical() << "TERMINAL_REFINEMENT_FAIL: unsafe or missing PNG";
            return 3;
        }
        const QString filePath = candidate.canonicalFilePath();
        QImageReader reader(filePath);
        const QSize dimensions = reader.size();
        if (!reader.canRead() || reader.format().toLower() != "png" ||
            !dimensions.isValid() || dimensions.width() < 256 ||
            dimensions.width() > 2048 || dimensions.height() != dimensions.width()) {
            qCritical() << "TERMINAL_REFINEMENT_FAIL: expected square 256-2048px PNG";
            return 3;
        }
        const QImage image = reader.read();
        if (image.isNull() || !image.hasAlphaChannel() ||
            image.pixelColor(0, 0).alpha() > 32 ||
            image.pixelColor(image.width() - 1, 0).alpha() > 32 ||
            image.pixelColor(0, image.height() - 1).alpha() > 32 ||
            image.pixelColor(image.width() - 1,
                             image.height() - 1).alpha() > 32) {
            qCritical() << "TERMINAL_REFINEMENT_FAIL: image lacks transparent corners";
            return 3;
        }
        terminalCandidatePath = filePath;
        qInfo() << "CANOPY_TERMINAL_CANDIDATE_VERIFIED: optional, Terminal only";
    }
    // Explicit offline pack export, never normal user startup. The exact
    // SHA-locked master PNGs were verified before this point.
    const int packExportIndex =
        args.indexOf(QStringLiteral("--export-five-production-icons"));
    if (packExportIndex >= 0) {
        if (!approvedMode || !terminalCandidatePath.isEmpty() ||
            packExportIndex + 1 >= args.size() ||
            args.at(packExportIndex + 1).startsWith(QLatin1Char('-'))) {
            qCritical() << "FIVE_PRODUCTION_EXPORT_FAIL: original masters and output directory required";
            return 2;
        }
        QString error;
        RoundedDockIconProvider productionSource(
            approvedRoot, QString(), false, &error, false, false, true, true);
        if (!productionSource.isValid() || !productionSource.allCornersClipped() ||
            !productionSource.exportFiveProductionPack(
                args.at(packExportIndex + 1), approvedRoot, &error)) {
            qCritical().noquote() << "FIVE_PRODUCTION_EXPORT_FAIL:" << error;
            return 3;
        }
        qInfo() << "FIVE_PRODUCTION_EXPORT_PASS: five verified original-master icons "
                   "at 192/384/576 pixels; Calendar/Photos/Music excluded";
        return 0;
    }
    QQmlApplicationEngine engine;
    if (approvedMode) {
        if (ownerIconsMode) {
            // Exact source bytes only. The approved renderer below is left
            // unconstructed: no matte, crop, offset or any regenerated art.
            QString ownerProviderError;
            auto *ownerIcons = new OwnerIconsPreviewProvider(
                ownerRoot, &ownerProviderError);
            if (!ownerIcons->isValid()) {
                qCritical().noquote() << "OWNER_ICONS_PREVIEW_FAIL:"
                                      << ownerProviderError;
                delete ownerIcons;
                return 3;
            }
            engine.addImageProvider(QStringLiteral("canopy-dock"), ownerIcons);
            qInfo() << "CANOPY_OWNER_ICONS_VERIFIED: eight exact SHA-locked owner PNGs, transparent square, dark frosted dock preview";
        } else {
        // Source PNGs were SHA-verified above; transform copies IN MEMORY
        // only. The files and their immutable manifest remain unchanged.
        QString roundedError;
        // The v3 five-icon mode is now the default approved-art runtime:
        // the proven clean-matte source trim plus the bounded five-icon
        // centering correct only Mail, Terminal and Settings. Browser and
        // Files keep their prior rendered bytes; Calendar, Photos and Music
        // never enter this mode. Explicit flags above remain exact rollbacks.
        // A verified pack beside the binary (or in the install share dir)
        // supplies high-density rasters; a missing or SHA-invalid pack falls
        // back to the same v3 in-memory master-derived renderer, never to
        // substituted artwork.
        QString productionPackRoot =
            QCoreApplication::applicationDirPath() + QStringLiteral("/production-icons");
        if (!QFileInfo::exists(productionPackRoot + QStringLiteral("/manifest.json")))
            productionPackRoot = QDir(QCoreApplication::applicationDirPath())
                .absoluteFilePath(QStringLiteral("../share/canopy/classic/icons"));
        auto *roundedIcons = new RoundedDockIconProvider(
            approvedRoot, terminalCandidatePath, false, &roundedError,
            dockBalancedFitReviewMode, dockOpticalBalanceReviewMode,
            dockCleanEdgesReviewModeSelected, dockFiveCenterModeSelected,
            productionPackRoot, &verifiedArtBytes);
        if (!roundedIcons->isValid() || !roundedIcons->allCornersClipped()) {
            qCritical().noquote() << "APPROVED_ART_FAIL: rounded dock rendering:"
                                   << roundedError;
            delete roundedIcons;
            return 3;
        }
        if (args.contains(QStringLiteral("--require-five-production-icons")) &&
            (!dockFiveCenterModeSelected || !roundedIcons->productionPackVerified())) {
            qCritical() << "FIVE_PRODUCTION_PACK_FAIL: pack absent or SHA-invalid";
            delete roundedIcons;
            return 3;
        }
        if (dockFiveCenterModeSelected) {
            qInfo() << (roundedIcons->productionPackVerified()
                ? "FIVE_PRODUCTION_PACK_VERIFIED: exactly five SHA-verified original-derived icons"
                : "FIVE_PRODUCTION_PACK_FALLBACK: exact original-derived Qt renderer");
        }
        if (dockCleanEdgesReviewModeSelected)
            qInfo() << "DOCK_CLEAN_EDGES_ACTIVE: exact approved source cleanup selected "
                       "for normal startup; frozen PNGs and QML geometry unchanged";
        if (dockFiveCenterModeSelected)
            qInfo() << "DOCK_FIVE_CENTER_ACTIVE: Browser, Mail, Files, Terminal, Settings "
                       "v3 composition inside unchanged mask; "
                       "Calendar/Photos/Music exact pixel lock retained";
        engine.addImageProvider(QStringLiteral("canopy-dock"), roundedIcons);
        qInfo() << "CANOPY_ROUNDED_DOCK_VERIFIED: eight original icons, padded, alpha-clipped";
        if (framingReviewMode) {
            QString reviewError;
            auto *launcherReviewIcons = new RoundedDockIconProvider(
                approvedRoot, terminalCandidatePath, true, &reviewError,
                false, false, false, false, QString(), &verifiedArtBytes);
            if (!launcherReviewIcons->isValid() ||
                !launcherReviewIcons->allCornersClipped()) {
                qCritical().noquote()
                    << "ICON_FRAMING_REVIEW_FAIL: launcher-only rendering:"
                    << reviewError;
                delete launcherReviewIcons;
                return 3;
            }
            engine.addImageProvider(QStringLiteral("canopy-launcher-review"),
                                    launcherReviewIcons);
            qInfo() << "ICON_FRAMING_REVIEW_ACTIVE: launcher-only source-content"
                       " review, dock provider and original masters unchanged;"
                       " owner visual approval NOT granted";
        }
        // Verified payloads are no longer needed after the providers have
        // decoded their bounded caches; do not retain them for the session.
        verifiedArtBytes.clear();
        }
    }
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyWindowActivationState"), &activationState);
    QQmlComponent activationComponent(
        &engine, QUrl(QStringLiteral(
            "qrc:/Canopy/Classic/WindowActivationIndicators.qml")));
    if (activationComponent.isError()) {
        qCritical() << "WINDOW_ACTIVATION_ADAPTER_FAIL: QML component error";
        return 1;
    }
    QObject *activationAdapter = activationComponent.create();
    if (!activationAdapter) {
        qCritical() << "WINDOW_ACTIVATION_ADAPTER_FAIL: no QML instance";
        return 1;
    }
    activationAdapter->setParent(&engine);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyWindowActivation"), activationAdapter);
    qInfo() << "WINDOW_ACTIVATION_ADAPTER_LOADED";

    engine.rootContext()->setContextProperty(QStringLiteral("canopyApprovedMode"), approvedMode);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyOwnerIconsPreview"), ownerIconsMode);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopySystemLaunchEnabled"), enableSystemApps);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopySystemLauncher"), &systemLauncher);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopySettingsPreferences"), &settingsPreferences);
    // Non-visual policy for QML animation durations; no visual input changes.
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyReducedMotion"), &reducedMotion);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyIconFramingReview"), framingReviewMode);
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyLandscapeWallpaperUrl"),
        landscapeMode ? QUrl::fromLocalFile(landscapePath).toString() : QString());
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyApprovedIconBase"),
        approvedMode ? QUrl::fromLocalFile(approvedRoot + QStringLiteral("/icons/")).toString()
                     : QString());
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyApprovedWallpaperUrl"),
        approvedMode ? QUrl::fromLocalFile(
            approvedRoot + QStringLiteral("/wallpaper/canopy-wave-preview.png")).toString()
                     : QString());
    // Trusted, disconnected host boundary for the notification centre. It is
    // registered before QML load but exposes no notifications and no new event
    // topic; the panel therefore opens to a disclosure in every preview run.
    NotificationHostSource notificationSource;
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyNotificationSource"), &notificationSource);
    // The read-only catalogue bridge is always registered so QML can use a
    // plain typeof guard; it reports active=false unless a valid opt-in
    // snapshot was loaded above.
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyLauncherCatalog"), &launcherCatalogBridge);
    // app.catalog.changed is dispatched to the read-only catalogue bridge as
    // a bounded refresh token. Rebinding the same context property invalidates
    // existing QML bindings without a second file read, a new path, a process
    // or any visual/asset edit. Native catalog re-production stays in the
    // already-merged Python host bridge.
    QObject::connect(&hostEventBridge,
                     &ClassicHostEventBridge::catalogRefreshRequested,
                     &app, [&engine, &launcherCatalogBridge]() {
        engine.rootContext()->setContextProperty(
            QStringLiteral("canopyLauncherCatalog"), &launcherCatalogBridge);
    });
    // Real in-process host-state injection: the trusted shell delivers one
    // bounded, already-produced payload on an existing host-event topic. No
    // bus, transport, process or privileged write is created. The controller
    // is read-only to QML and declared before the engine, so it outlives every
    // object that points at it.
    {
        QVariantMap hostFacts;
        hostFacts.insert(QStringLiteral("source"), QStringLiteral("host-events"));
        hostFacts.insert(QStringLiteral("settings_bridge"),
                         enableSystemApps
                         && systemLauncher.canLaunch(QStringLiteral("Settings")));
        if (!hostStateController.applyHostEvent(
                QStringLiteral("capabilities.report"), hostFacts))
            qWarning() << "CANOPY_QUICK_CONTROLS_HOST_REJECTED_FAIL_CLOSED";
    }
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyHostState"), &hostStateController);
    qInfo() << "CANOPY_QUICK_CONTROLS_HOST_INJECTED: in-process view() only";
    // Non-visual: one guarded announcement bridge for the five status labels.
    engine.rootContext()->setContextProperty(
        QStringLiteral("canopyStatusAnnouncer"), &statusAnnouncer);
    engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")));
    if (engine.rootObjects().isEmpty())
        return 1;
    auto *window = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
    if (!window || !window->isVisible()) {
        qCritical() << "Canopy Classic: QML root did not create a visible window";
        return 1;
    }
    qInfo() << "CANOPY_CLASSIC_WINDOW_READY";
    if (ownerIconsMode) {
        // Dark frosted slate dock from the owner's scratch preview:
        // rgba(31,42,51,.64) face and rgba(198,216,228,.20) edge. Applied
        // only to the live item from trusted host code, so every QML byte
        // and the default approved dock stay exactly unchanged.
        auto *ownerDock = window->findChild<QQuickItem *>(
            QStringLiteral("canopyDock"));
        if (!ownerDock
            || window->property("ownerIconsPreviewActive").toBool()
                != ownerIconsMode) {
            qCritical() << "OWNER_ICONS_PREVIEW_FAIL: frozen dock item missing";
            return 1;
        }
        QQmlProperty face(ownerDock, QStringLiteral("color"),
                          QQmlEngine::contextForObject(ownerDock));
        QQmlProperty edge(ownerDock, QStringLiteral("border.color"),
                          QQmlEngine::contextForObject(ownerDock));
        if (!face.write(QColor(QStringLiteral("#a31f2a33")))
            || !edge.write(QColor(QStringLiteral("#33c6d8e4")))) {
            qCritical() << "OWNER_ICONS_PREVIEW_FAIL: dock frost unavailable";
            return 1;
        }
        qInfo() << "CANOPY_OWNER_DOCK_FROST_ACTIVE: dark frosted slate face and edge";
    }
    QObject::connect(&activationState, &WindowActivationState::stateChanged,
                     &app, [window, &activationState, activationAdapter]() {
        updateDockActivationProperties(
            window->contentItem(), activationState, activationAdapter);
    });
    updateDockActivationProperties(
        window->contentItem(), activationState, activationAdapter);

    // Register the PR #582 overlay in the compiled shell without changing
    // Main.qml or any approved QML/asset bytes. It is created hidden, filled
    // to the window and raised above the existing chrome; the only opener is
    // a local host shortcut, mirroring the existing host-side dock bridges.
    QShortcut *quickControlsShortcut = nullptr;
    QQuickItem *quickControlsOverlay = nullptr;
    {
        QQmlComponent component(&engine,
            QUrl(QStringLiteral("qrc:/Canopy/Classic/QuickControlsOverlay.qml")));
        if (!component.isReady() || component.isError()) {
            qCritical().noquote() << "QUICK_CONTROLS_FAIL: QML component:"
                                  << component.errorString();
            return 1;
        }
        QVariantMap initial;
        initial.insert(QStringLiteral("width"), window->contentItem()->width());
        initial.insert(QStringLiteral("height"), window->contentItem()->height());
        initial.insert(QStringLiteral("hostState"),
                       QVariant::fromValue(static_cast<QObject *>(&hostStateController)));
        quickControlsOverlay = qobject_cast<QQuickItem *>(
            component.createWithInitialProperties(initial, engine.rootContext()));
        if (!quickControlsOverlay) {
            qCritical().noquote() << "QUICK_CONTROLS_FAIL: could not instantiate overlay:"
                                  << component.errorString();
            return 1;
        }
        auto *content = window->contentItem();
        quickControlsOverlay->setParent(content);
        quickControlsOverlay->setParentItem(content);
        quickControlsOverlay->setZ(100);
        const auto syncGeometry = [quickControlsOverlay, content]() {
            quickControlsOverlay->setWidth(content->width());
            quickControlsOverlay->setHeight(content->height());
        };
        QObject::connect(content, &QQuickItem::widthChanged,
                         quickControlsOverlay, syncGeometry);
        QObject::connect(content, &QQuickItem::heightChanged,
                         quickControlsOverlay, syncGeometry);
        // A trusted host update invalidates the live view() bindings without
        // touching any visual QML: rebind the same controller on the overlay.
        // The connection is scoped to the overlay, which is owned by the QML
        // engine; the controller is declared before the engine and outlives it.
        QObject::connect(&hostStateController,
                         &QuickControlsHostStateController::viewChanged,
                         quickControlsOverlay,
                         [quickControlsOverlay, &hostStateController]() {
            quickControlsOverlay->setProperty("hostState", QVariant());
            quickControlsOverlay->setProperty("hostState",
                QVariant::fromValue(static_cast<QObject *>(&hostStateController)));
        });
        quickControlsShortcut = new QShortcut(
            QKeySequence(QStringLiteral("Ctrl+Alt+Q")), window);
        QObject::connect(quickControlsShortcut, &QShortcut::activated,
                         quickControlsOverlay, [quickControlsOverlay]() {
            QMetaObject::invokeMethod(quickControlsOverlay, "toggleControls",
                                      Qt::DirectConnection);
        });
        qInfo() << "CANOPY_QUICK_CONTROLS_REGISTERED: hidden until requested, "
                   "no host control bridge, no visual asset changes";
    }

    // Classic settings panel: host-side registration without editing any
    // approved QML or artwork. Only the trusted preference bridge is injected;
    // the panel starts hidden and every unimplemented setting stays disclosed.
    QAction *settingsOpener = nullptr;
    QQuickItem *settingsOverlay = nullptr;
    {
        QQmlComponent component(&engine,
            QUrl(QStringLiteral("qrc:/Canopy/Classic/SettingsPanel.qml")));
        if (!component.isReady() || component.isError()) {
            qCritical().noquote() << "SETTINGS_PANEL_FAIL: QML component:"
                                  << component.errorString();
            return 1;
        }
        QVariantMap initial;
        initial.insert(QStringLiteral("width"), window->contentItem()->width());
        initial.insert(QStringLiteral("height"), window->contentItem()->height());
        initial.insert(QStringLiteral("controller"),
                       QVariant::fromValue<QObject *>(&settingsPreferences));
        settingsOverlay = qobject_cast<QQuickItem *>(
            component.createWithInitialProperties(initial, engine.rootContext()));
        if (!settingsOverlay) {
            qCritical().noquote() << "SETTINGS_PANEL_FAIL: could not instantiate:"
                                  << component.errorString();
            return 1;
        }
        auto *content = window->contentItem();
        settingsOverlay->setParent(content);
        settingsOverlay->setParentItem(content);
        settingsOverlay->setZ(101);
        const auto syncSettingsGeometry = [settingsOverlay, content]() {
            settingsOverlay->setWidth(content->width());
            settingsOverlay->setHeight(content->height());
        };
        QObject::connect(content, &QQuickItem::widthChanged,
                         settingsOverlay, syncSettingsGeometry);
        QObject::connect(content, &QQuickItem::heightChanged,
                         settingsOverlay, syncSettingsGeometry);
        settingsOpener = new QAction(window);
        settingsOpener->setShortcutContext(Qt::ApplicationShortcut);
        settingsOpener->setShortcut(QKeySequence(QStringLiteral("Ctrl+Alt+S")));
        QObject::connect(settingsOpener, &QAction::triggered,
                         settingsOverlay, [settingsOverlay]() {
            QMetaObject::invokeMethod(settingsOverlay, "togglePanel",
                                      Qt::DirectConnection);
        });
        qInfo() << "CANOPY_SETTINGS_PANEL_REGISTERED: hidden until requested, "
                   "one contract-backed preference, no approved visual changes";
    }

    if (enableSystemApps) {
        // Dock integration without editing the frozen dock QML bytes: wire the
        // existing DockTile `activated` signal to the host-owned GIO service.
        static const QStringList dockNames = {
            QStringLiteral("Browser"), QStringLiteral("Mail"),
            QStringLiteral("Files"), QStringLiteral("Calendar"),
            QStringLiteral("Photos"), QStringLiteral("Music"),
            QStringLiteral("Terminal"), QStringLiteral("Settings"),
            QStringLiteral("Trash")
        };
        for (const QString &name : dockNames) {
            // Files, Browser and Mail are wired to the same host service
            // below, with a fail-closed status path; other tiles keep their
            // original direct connection.
            if (name == QStringLiteral("Files") || name == QStringLiteral("Browser"))
                continue;
            if (name == QStringLiteral("Mail"))
                continue;
            if (name != QStringLiteral("Trash"))
                continue;  // approved names use the intent gate below
            if (auto *tile = findDockTile(window->contentItem(), name))
                QObject::connect(tile, SIGNAL(activated(QString)),
                                 &systemLauncher, SLOT(launch(QString)));
        }
        qInfo() << "CANOPY_SYSTEM_APP_DOCK_CONNECTED: opt-in, fixed allowlist only";
    }


        // Connect the EXISTING Files dock interaction (its frozen QML
        // `activated("Files")` signal) to real desktop behavior. No QML,
        // artwork, dock geometry or color is changed: this is a host-side
        // adapter over the single SystemAppLauncher service.
        auto *filesLaunchTile = findDockTile(window->contentItem(),
                                              QStringLiteral("Files"));
        auto *filesStatusOverlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        if (filesLaunchTile) {
            auto *filesBridge = new FilesDockLaunchBridge(
                systemLauncher, activationState,
                filesStatusOverlay, &app);
            QObject::connect(filesLaunchTile, SIGNAL(activated(QString)),
                             filesBridge, SLOT(activate(QString)));
            qInfo() << "CANOPY_FILES_DOCK_NATIVE_LAUNCH_CONNECTED";
        }

        // Same host-side adapter for the existing Browser dock interaction.
        // No QML/asset edits: the frozen `activated("Browser")` signal alone is
        // connected, and Browser is removed from the direct-connect loop above.
        auto *browserLaunchTile = findDockTile(window->contentItem(),
                                                QStringLiteral("Browser"));
        auto *browserStatusOverlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        if (browserLaunchTile) {
            auto *browserBridge = new BrowserDockLaunchBridge(
                systemLauncher, activationState,
                browserStatusOverlay, &app);
            QObject::connect(browserLaunchTile, SIGNAL(activated(QString)),
                             browserBridge, SLOT(activate(QString)));
            qInfo() << "CANOPY_BROWSER_DOCK_NATIVE_LAUNCH_CONNECTED";
        }

        // Same host-side adapter for the existing Mail dock interaction.
        // Mail is present in the approved eight-icon dock; the frozen QML
        // `activated("Mail")` signal alone is connected and Mail is removed
        // from the direct-connect loop above. No QML or asset bytes change.
        auto *mailLaunchTile = findDockTile(window->contentItem(),
                                            QStringLiteral("Mail"));
        auto *mailStatusOverlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        if (mailLaunchTile) {
            auto *mailBridge = new MailDockLaunchBridge(
                systemLauncher, activationState,
                mailStatusOverlay, &app);
            QObject::connect(mailLaunchTile, SIGNAL(activated(QString)),
                             mailBridge, SLOT(activate(QString)));
            qInfo() << "CANOPY_MAIL_DOCK_NATIVE_LAUNCH_CONNECTED";
        }

        auto *intentStatusOverlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        auto *intentBridge = new IntentDockBridge(
            systemLauncher, activationState, intentStatusOverlay, &app);
        auto *remainingStatusOverlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        static const QStringList remainingDockNames = {
            QStringLiteral("Calendar"), QStringLiteral("Photos")
        };
        for (const QString &name : remainingDockNames) {
            if (auto *tile = findDockTile(window->contentItem(), name)) {
                auto *bridge = new RemainingDockLaunchBridge(
                    systemLauncher, remainingStatusOverlay, name, &app);
                QObject::connect(tile, SIGNAL(activated(QString)),
                                 bridge, SLOT(activate(QString)));
                qInfo() << "CANOPY_REMAINING_DOCK_NATIVE_LAUNCH_CONNECTED" << name;
            }
        }
        // Terminal keeps its own exact-label adapter: installed desktop
        // entries launch through the same host service, otherwise the
        // documented fallback opens the launcher with no refusal footer.
        static const QStringList terminalDockNames = {
            QStringLiteral("Terminal")
        };
        for (const QString &name : terminalDockNames) {
            if (auto *tile = findDockTile(window->contentItem(), name)) {
                auto *bridge = new TerminalDockLaunchBridge(
                    systemLauncher, activationState,
                    remainingStatusOverlay, &app);
                QObject::connect(tile, SIGNAL(activated(QString)),
                                 bridge, SLOT(activate(QString)));
                qInfo() << "CANOPY_TERMINAL_DOCK_NATIVE_LAUNCH_CONNECTED" << name;
            }
        }
        static const QStringList gatedDockNames = {
            QStringLiteral("Music"), QStringLiteral("Settings")
        };
        for (const QString &name : gatedDockNames) {
            if (auto *tile = findDockTile(window->contentItem(), name)) {
                QObject::connect(tile, SIGNAL(activated(QString)),
                                 intentBridge, SLOT(activate(QString)));
                qInfo() << "CANOPY_INTENT_DOCK_CONNECTED" << name;
            }
        }
    const bool activationFixture = args.contains(
        QStringLiteral("--self-test-window-activation-fixture"));
    if (activationFixture) {
        // Trusted host snapshot: running + active + explicit grant.
        const QByteArray trusted = R"JSON({
          "schema": 1, "backend": "x11", "negotiation": "SUPPORTED",
          "sequence": 10, "launcherEnabled": true,
          "installed": ["Files"],
          "owners": [{"pid": 4242, "app_id": "Files"}],
          "grants": [["Canopy", "Files"]],
          "focus": {"app_id": "Files", "window_id": 7,
                    "serial": 1, "status": "GRANTED"}
        })JSON";
        auto *filesTile = findDockTile(window->contentItem(),
                                       QStringLiteral("Files"));
        auto *status = findVisualItem(
            window->contentItem(), QStringLiteral("canopyLauncherStatus"));
        if (!applyActivationJson(activationState, trusted)
                || !filesTile || !status
                || activationState.status() != QStringLiteral("READY")) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: trusted snapshot";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!tileProperty(filesTile, QStringLiteral("windowRunning")).toBool()
                || !tileProperty(filesTile, QStringLiteral("windowActive")).toBool()
                || tileProperty(filesTile, QStringLiteral("activationIntent")).toString()
                        != QStringLiteral("FOCUS")
                || !activationAdapter->property("indicatorsAvailable").toBool()) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: indicators";
            return 1;
        }
        const QQmlProperty trustedDescription(
            filesTile, QStringLiteral("Accessible.description"),
            QQmlEngine::contextForObject(filesTile));
        if (!trustedDescription.isValid()
                || !trustedDescription.read().toString().contains(
                       QStringLiteral("active window"))) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: accessibility disclosure";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: dock running and active indicators reflect trusted snapshot";
        if (!QMetaObject::invokeMethod(
                    filesTile, "activated", Qt::DirectConnection,
                    Q_ARG(QString, QStringLiteral("Files")))) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: activation";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!status->property("text").toString().contains(
                    QStringLiteral("focus is unavailable"))) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: focus disclosed";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: dock activation intent reaches host gate without false focus";

        // Closed state: no owners and no focus for the same app.
        const QByteArray closed = R"JSON({
          "schema": 1, "backend": "x11", "negotiation": "SUPPORTED",
          "sequence": 11, "launcherEnabled": true,
          "installed": ["Files"], "owners": [], "grants": []
        })JSON";
        if (!applyActivationJson(activationState, closed)) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: closed snapshot";
            return 1;
        }
        QCoreApplication::processEvents();
        if (tileProperty(filesTile, QStringLiteral("windowRunning")).toBool()
                || tileProperty(filesTile, QStringLiteral("windowActive")).toBool()
                || tileProperty(filesTile, QStringLiteral("activationIntent")).toString()
                        != QStringLiteral("LAUNCH")) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: closed state";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: closed snapshot clears running and active indicators";

        // Unknown backend must clear every indicator and remove trust.
        const QByteArray invalid = R"JSON({
          "schema": 1, "backend": "unknown", "negotiation": "SUPPORTED",
          "sequence": 12, "launcherEnabled": true,
          "installed": ["Files"],
          "owners": [{"pid": 4242, "app_id": "Files"}], "grants": []
        })JSON";
        QCoreApplication::processEvents();
        if (applyActivationJson(activationState, invalid)
                || activationState.status() != QStringLiteral("UNAVAILABLE")
                || tileProperty(filesTile, QStringLiteral("activationAvailable")).toBool()
                || tileProperty(filesTile, QStringLiteral("windowRunning")).toBool()
                || tileProperty(filesTile, QStringLiteral("activationIntent")).toString()
                        != QStringLiteral("REJECT")
                || activationAdapter->property("indicatorsAvailable").toBool()) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: fail closed";
            return 1;
        }
        const QQmlProperty clearedDescription(
            filesTile, QStringLiteral("Accessible.description"),
            QQmlEngine::contextForObject(filesTile));
        if (!clearedDescription.isValid()
                || !clearedDescription.read().toString().contains(
                       QStringLiteral("window activation state unavailable"))) {
            qCritical() << "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: cleared disclosure";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: untrusted snapshot clears all indicators";
        qInfo() << "WINDOW_ACTIVATION_HOST_SELF_TEST_PASS"
                << "running=ok active=ok closed=ok fail_closed=ok";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (args.contains(QStringLiteral("--self-test-quick-controls"))) {
        const bool settingsExpected =
            enableSystemApps && systemLauncher.canLaunch(QStringLiteral("Settings"));
        if (!quickControlsShortcut || !quickControlsOverlay) {
            qCritical() << "QUICK_CONTROLS_FIXTURE_FAIL: overlay or opener missing";
            return 1;
        }
        // Trigger the real host shortcut connection, not the QML function
        // directly, so the compiled-shell opener is part of the evidence.
        if (!QMetaObject::invokeMethod(quickControlsShortcut, "activated",
                                       Qt::DirectConnection)) {
            qCritical() << "QUICK_CONTROLS_FIXTURE_FAIL: opener not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!quickControlsOverlay->property("opened").toBool()
            || !quickControlsOverlay->isVisible()) {
            qCritical() << "QUICK_CONTROLS_FIXTURE_FAIL: opener did not open overlay";
            return 1;
        }
        if (!QMetaObject::invokeMethod(quickControlsOverlay, "closeControls",
                                       Qt::DirectConnection)) {
            qCritical() << "QUICK_CONTROLS_FIXTURE_FAIL: overlay close failed";
            return 1;
        }
        QCoreApplication::processEvents();
        QString reason;
        if (!verifyQuickControlsScene(window->contentItem(), settingsExpected,
                                      &reason)) {
            qCritical().noquote() << "QUICK_CONTROLS_FIXTURE_FAIL:" << reason;
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: quick controls registered in compiled shell";
        qInfo() << "QUICK_CONTROLS_FIXTURE_PASS: opener wired, four domains fail closed,"
                   " approved visuals unchanged";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (args.contains(QStringLiteral("--self-test-quick-controls-host"))) {
        // Prove the *compiled* path: a trusted in-process host event updates
        // the injected controller and the live QML scene renders bounded real
        // values, while privileged controls stay denied and hostile input is
        // rejected atomically. No bus, socket, process or host change is used.
        if (!quickControlsOverlay || !quickControlsShortcut) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: overlay/opener missing";
            return 1;
        }
        QObject *wired = quickControlsOverlay->property("hostState").value<QObject *>();
        if (wired != &hostStateController) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: controller not wired";
            return 1;
        }
        QVariantMap facts;
        facts.insert(QStringLiteral("network_connected"), true);
        facts.insert(QStringLiteral("audio_muted"), false);
        facts.insert(QStringLiteral("battery_charging"), false);
        facts.insert(QStringLiteral("volume_percent"), 42);
        facts.insert(QStringLiteral("brightness_percent"), 68);
        facts.insert(QStringLiteral("source"), QStringLiteral("host-events"));
        if (!hostStateController.applyHostEvent(
                QStringLiteral("capabilities.report"), facts)) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: bounded event rejected";
            return 1;
        }
        if (!QMetaObject::invokeMethod(quickControlsShortcut, "activated",
                                       Qt::DirectConnection)) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: opener not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!quickControlsOverlay->property("opened").toBool()) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: overlay did not open";
            return 1;
        }
        auto *content = window->contentItem();
        QVector<QQuickItem *> statuses;
        QVector<QQuickItem *> disclosures;
        QVector<QQuickItem *> controlButtons;
        collectVisualItems(content, QStringLiteral("canopyQuickStatus"), &statuses);
        collectVisualItems(content, QStringLiteral("canopyQuickDisclosure"), &disclosures);
        collectVisualItems(content, QStringLiteral("canopyQuickControlButton"),
                           &controlButtons);
        const QStringList expected = {
            QStringLiteral("Connected"),
            QStringLiteral("Sound on · Volume 42%"),
            QStringLiteral("On battery · Brightness 68%"),
            QStringLiteral("Unknown — no host status"),
        };
        if (statuses.size() != expected.size() || disclosures.size() != 4
                || controlButtons.size() != 4) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: incomplete row scene";
            return 1;
        }
        for (int i = 0; i < expected.size(); ++i) {
            if (statuses.at(i)->property("text").toString() != expected.at(i)) {
                qCritical().noquote() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: row"
                                      << i << statuses.at(i)->property("text").toString();
                return 1;
            }
        }
        for (QQuickItem *label : disclosures) {
            if (!label->property("text").toString().startsWith(
                    QStringLiteral("Unavailable — "))) {
                qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: disclosure lost";
                return 1;
            }
        }
        for (QQuickItem *button : controlButtons) {
            if (button->property("enabled").toBool()) {
                qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: privileged/direct control enabled";
                return 1;
            }
        }
        // Atomic rejection: malformed value or unlisted topic must leave the
        // rendered observations byte-for-byte unchanged.
        QVariantMap hostile;
        hostile.insert(QStringLiteral("volume_percent"), 999);
        hostile.insert(QStringLiteral("network_connected"), QStringLiteral("true"));
        if (hostStateController.applyHostEvent(
                QStringLiteral("capabilities.report"), hostile)
                || hostStateController.applyHostEvent(
                    QStringLiteral("wifi.scan.changed"), facts)) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: hostile event accepted";
            return 1;
        }
        QCoreApplication::processEvents();
        for (int i = 0; i < expected.size(); ++i) {
            if (statuses.at(i)->property("text").toString() != expected.at(i)) {
                qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: hostile event mutated view";
                return 1;
            }
        }
        if (!QMetaObject::invokeMethod(quickControlsOverlay, "closeControls",
                                       Qt::DirectConnection)) {
            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: overlay close failed";
            return 1;
        }
        QCoreApplication::processEvents();
        qInfo() << "SELF_TEST_PASS: quick-controls host state rendered in compiled shell";
        qInfo() << "QUICK_CONTROLS_HOST_SELF_TEST_PASS: wired=ok details=ok "
                   "privileged=denied hostile=rejected visuals=unchanged";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (args.contains(QStringLiteral("--self-test-host-event-bridge"))) {
        // Prove the *compiled* dispatch seam: each reviewed token reaches its
        // merged bridge, unlisted or malformed input is fail closed, outcomes
        // are fixed tokens and the history/caps stay bounded. No QML, geometry,
        // timer-driven observation, process or host change is involved.
        if (hostEventBridge.allowedTopics().size() != 4
                || hostEventBridge.dispatchCount() != 0) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: bad initial state";
            return 1;
        }
        int refreshes = 0;
        QObject::connect(&hostEventBridge,
                         &ClassicHostEventBridge::catalogRefreshRequested,
                         &app, [&refreshes]() { ++refreshes; });

        QVariantMap facts;
        facts.insert(QStringLiteral("network_connected"), true);
        facts.insert(QStringLiteral("audio_muted"), false);
        facts.insert(QStringLiteral("battery_charging"), true);
        facts.insert(QStringLiteral("volume_percent"), 33);
        facts.insert(QStringLiteral("brightness_percent"), 61);
        facts.insert(QStringLiteral("source"), QStringLiteral("host-events"));
        if (!hostEventBridge.dispatch(QStringLiteral("capabilities.report"), facts)) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: quick-controls token lost";
            return 1;
        }
        QVariantMap session;
        session.insert(QStringLiteral("settings_bridge"), true);
        if (!hostEventBridge.dispatch(QStringLiteral("session.state.changed"), session)) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: session token lost";
            return 1;
        }
        // A partial window snapshot is rejected before delegation, so the
        // window bridge never clears live activation state on a malformed token.
        QVariantMap partialWindow;
        partialWindow.insert(QStringLiteral("focus_app"), QStringLiteral("Files"));
        if (hostEventBridge.dispatch(QStringLiteral("window.state.changed"),
                                     partialWindow)) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: partial snapshot accepted";
            return 1;
        }
        QVariantMap tokenOnly;
        tokenOnly.insert(QStringLiteral("source"), QStringLiteral("host-events"));
        if (!hostEventBridge.dispatch(QStringLiteral("app.catalog.changed"), tokenOnly)
                || refreshes != 1) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: catalog token lost";
            return 1;
        }
        QVariantMap hostile;
        hostile.insert(QStringLiteral("volume_percent"), 999);
        if (hostEventBridge.dispatch(QStringLiteral("wifi.scan.changed"), facts)
                || hostEventBridge.dispatch(QStringLiteral("capabilities.report"), hostile)) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: hostile event accepted";
            return 1;
        }
        if (hostEventBridge.dispatchCount() != 6
                || hostEventBridge.acceptedCount() != 3
                || hostEventBridge.rejectedCount() != 3
                || hostEventBridge.outcomeHistory().size() != 6
                || hostEventBridge.lastOutcome() != QStringLiteral("rejected")
                || hostEventBridge.refreshSignalCount() != 1) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: bounded counters wrong";
            return 1;
        }

        // Regression for the removed 64-event lifetime freeze: an injectable
        // monotonic clock advances exactly one bucket tick per dispatch, so
        // 200 valid events must all route with no sleep, poll or timer thread.
        qint64 sustainedNow = 0;
        ClassicHostEventBridge sustained(
            hostStateController, activationState,
            [&sustainedNow]() { return sustainedNow; });
        int sustainedAccepted = 0;
        for (int index = 0; index < 200; ++index) {
            sustainedNow += 1000;
            QVariantMap sustainedFacts;
            sustainedFacts.insert(QStringLiteral("network_connected"), true);
            sustainedFacts.insert(QStringLiteral("volume_percent"), 33);
            if (!sustained.dispatch(QStringLiteral("capabilities.report"),
                                    sustainedFacts))
                break;
            ++sustainedAccepted;
        }
        if (sustainedAccepted != 200
                || sustained.dispatchCount() != 200
                || sustained.acceptedCount() != 200
                || sustained.rejectedCount() != 0
                || sustained.outcomeHistory().size() != 16) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: sustained 200 dispatch froze";
            return 1;
        }

        // Load control: a same-tick burst of valid state events keeps every
        // authoritative commit and reports a truthful deferred token when the
        // bucket is empty. No committed state is ever reported as failed.
        qint64 burstNow = 0;
        ClassicHostEventBridge burst(
            hostStateController, activationState,
            [&burstNow]() { return burstNow; });
        int burstAccepted = 0;
        for (int index = 0; index < 200; ++index) {
            QVariantMap burstFacts;
            burstFacts.insert(QStringLiteral("network_connected"), true);
            burstFacts.insert(QStringLiteral("volume_percent"), 33);
            if (burst.dispatch(QStringLiteral("capabilities.report"), burstFacts))
                ++burstAccepted;
        }
        if (burstAccepted != 200
                || burst.rejectedCount() != 0
                || burst.acceptedCount() != 200
                || burst.outcomeHistory().size() != 16
                || burst.lastOutcome() != QStringLiteral(
                       "quick-controls-applied-deferred")
                || burst.refreshPending() != false
                || burst.recentRefreshKeys() != 0) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: burst outcome dishonest";
            return 1;
        }

        // Catalog coalescing is bounded: identical tokens in one tick emit one
        // signal and the fingerprint ring never exceeds four entries.
        qint64 refreshNow = 0;
        ClassicHostEventBridge coalescing(
            hostStateController, activationState,
            [&refreshNow]() { return refreshNow; });
        QVariantMap catalogToken;
        catalogToken.insert(QStringLiteral("source"), QStringLiteral("host-events"));
        for (int index = 0; index < 10; ++index)
            coalescing.dispatch(QStringLiteral("app.catalog.changed"), catalogToken);
        if (coalescing.refreshSignalCount() != 1
                || coalescing.recentRefreshKeys() != 1) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: refresh not coalesced";
            return 1;
        }
        for (int tick = 1; tick <= 10; ++tick) {
            refreshNow += 1000;
            coalescing.dispatch(QStringLiteral("app.catalog.changed"), catalogToken);
            if (coalescing.recentRefreshKeys() > 4) {
                qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: refresh ring unbounded";
                return 1;
            }
        }
        if (coalescing.refreshSignalCount() != 11
                || coalescing.recentRefreshKeys() != 4) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: refresh ring wrong";
            return 1;
        }

        // Liveness regression: 17 valid events per tick (16 state events then
        // one catalog refresh) must never starve authoritative catalog
        // reconciliation. The one-bit latch flushes on the next tick; it is
        // never a queue, timer or retry loop.
        qint64 floodNow = 0;
        ClassicHostEventBridge flood(
            hostStateController, activationState,
            [&floodNow]() { return floodNow; });
        int floodRefreshes = 0;
        QObject::connect(&flood, &ClassicHostEventBridge::catalogRefreshRequested,
                         &app, [&floodRefreshes]() { ++floodRefreshes; });
        for (int tick = 1; tick <= 20; ++tick) {
            floodNow += ClassicHostEventBridge::kRefillMs;
            for (int index = 0; index < 16; ++index) {
                QVariantMap state;
                state.insert(QStringLiteral("network_connected"), true);
                state.insert(QStringLiteral("volume_percent"), index);
                if (!flood.dispatch(QStringLiteral("capabilities.report"), state)) {
                    qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: flood state lost";
                    return 1;
                }
            }
            QVariantMap catalogToken;
            catalogToken.insert(QStringLiteral("count"), tick);
            if (!flood.dispatch(QStringLiteral("app.catalog.changed"), catalogToken)
                    || !flood.refreshPending()) {
                qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: refresh not latched";
                return 1;
            }
        }
        if (floodRefreshes < 19
                || flood.refreshSignalCount() != floodRefreshes
                || flood.recentRefreshKeys() > 4
                || flood.outcomeHistory().size() != 16) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: catalog starved by flood";
            return 1;
        }
        // One more real event with a refilled token flushes the last latch.
        floodNow += ClassicHostEventBridge::kRefillMs;
        QVariantMap flushTrigger;
        flushTrigger.insert(QStringLiteral("network_connected"), true);
        if (!flood.dispatch(QStringLiteral("capabilities.report"), flushTrigger)
                || floodRefreshes != 20 || flood.refreshPending()) {
            qCritical() << "HOST_EVENT_BRIDGE_FIXTURE_FAIL: deferred refresh lost";
            return 1;
        }
        qInfo() << "HOST_EVENT_BRIDGE_SELF_TEST_PASS: topics=4 routed=4 "
                   "fail_closed=ok sustained=200/200 burst=200/200 "
                   "bucket=16/1s history=16/16 dedup=4 latch=1 "
                   "flood=17/tick refresh=20/20 visuals=unchanged";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (args.contains(QStringLiteral("--self-test-notification-center"))) {
        auto *center = findVisualItem(
            window->contentItem(), QStringLiteral("canopyNotificationCenterOverlay"));
        auto *opener = window->findChild<QObject *>(
            QStringLiteral("canopyNotificationCenterShortcut"));
        if (!center) {
            qCritical() << "NOTIFICATION_CENTER_FIXTURE_FAIL: centre missing from visual scene";
            return 1;
        }
        if (!opener) {
            qCritical() << "NOTIFICATION_CENTER_FIXTURE_FAIL: opener shortcut missing";
            return 1;
        }
        // Trigger the real QML shortcut connection rather than calling the
        // QML function directly, so compiled-shell wiring is under test.
        if (!QMetaObject::invokeMethod(opener, "activated", Qt::DirectConnection)) {
            qCritical() << "NOTIFICATION_CENTER_FIXTURE_FAIL: opener not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!center->property("opened").toBool() || !center->isVisible()) {
            qCritical() << "NOTIFICATION_CENTER_FIXTURE_FAIL: opener did not open centre";
            return 1;
        }
        // The verifier expects the resting (closed) state, as in the quick
        // controls fixture: close through the real QML path first.
        if (!QMetaObject::invokeMethod(center, "closeCenter", Qt::DirectConnection)) {
            qCritical() << "NOTIFICATION_CENTER_FIXTURE_FAIL: close not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        QString reason;
        if (!verifyNotificationCenterScene(window->contentItem(), &reason)) {
            qCritical().noquote() << "NOTIFICATION_CENTER_FIXTURE_FAIL:" << reason;
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: notification centre registered in compiled shell";
        qInfo() << "NOTIFICATION_CENTER_FIXTURE_PASS: opener wired, zero host rows,"
                   " disclosure visible, refresh disabled, close works";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (args.contains(QStringLiteral("--self-test-settings"))) {
        if (!settingsOpener || !settingsOverlay) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: panel or opener missing";
            return 1;
        }
        if (settingsOverlay->property("opened").toBool()
            || settingsOverlay->isVisible()) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: panel must start hidden";
            return 1;
        }
        if (settingsOverlay->property("rowCount").toInt() != 8) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: expected eight setting rows";
            return 1;
        }
        if (!QMetaObject::invokeMethod(settingsOpener, "triggered",
                                       Qt::DirectConnection)) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: opener not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (!settingsOverlay->property("opened").toBool()
            || !settingsOverlay->isVisible()) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: opener did not open panel";
            return 1;
        }
        QVector<QQuickItem *> rows;
        QVector<QQuickItem *> disclosures;
        QVector<QQuickItem *> disabledButtons;
        QVector<QQuickItem *> optionButtons;
        collectVisualItems(window->contentItem(),
                           QStringLiteral("canopySettingsRow"), &rows);
        collectVisualItems(window->contentItem(),
                           QStringLiteral("canopySettingsDisclosure"), &disclosures);
        collectVisualItems(window->contentItem(),
                           QStringLiteral("canopySettingsUnavailableButton"),
                           &disabledButtons);
        collectVisualItems(window->contentItem(),
                           QStringLiteral("canopySettingsOptionButton"),
                           &optionButtons);
        int visibleDisabled = 0;
        for (QQuickItem *button : disabledButtons) {
            if (button->property("enabled").toBool()) {
                qCritical() << "SETTINGS_FIXTURE_FAIL: unavailable setting enabled";
                return 1;
            }
            if (button->isVisible())
                ++visibleDisabled;
        }
        if (rows.size() != 8 || disclosures.size() != 8
            || disabledButtons.size() != 8 || visibleDisabled != 7
            || optionButtons.size() != 3) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: incomplete instantiated rows"
                        << rows.size() << disclosures.size()
                        << disabledButtons.size() << visibleDisabled
                        << optionButtons.size();
            return 1;
        }
        for (QQuickItem *label : disclosures) {
            if (!label->property("text").toString().startsWith(
                    QStringLiteral("Unavailable — "))
                && !label->property("text").toString().startsWith(
                    QStringLiteral("Saved for the host"))) {
                qCritical() << "SETTINGS_FIXTURE_FAIL: missing honest disclosure";
                return 1;
            }
        }
        auto *systemButton = findVisualItem(window->contentItem(),
            QStringLiteral("canopySettingsOpenSystem"));
        if (!systemButton || systemButton->property("enabled").toBool()) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: system bridge must fail closed by default";
            return 1;
        }
        // Persist only the contract-backed value; refusal must not write.
        const QString original = settingsPreferences.reducedMotion();
        const QString probe = original == QStringLiteral("reduce")
                ? QStringLiteral("full") : QStringLiteral("reduce");
        if (!settingsPreferences.setPreference(QStringLiteral("reduced_motion"), probe)
            || settingsPreferences.reducedMotion() != probe
            || settingsPreferences.setPreference(
                QStringLiteral("power"), QStringLiteral("suspend"))
            || settingsPreferences.setPreference(
                QStringLiteral("reduced_motion"), QStringLiteral("danger"))
            || settingsPreferences.reducedMotion() != probe) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: persistence allowlist broken";
            return 1;
        }
        settingsPreferences.setPreference(QStringLiteral("reduced_motion"), original);
        if (!QMetaObject::invokeMethod(settingsOverlay, "closePanel",
                                       Qt::DirectConnection)
            || settingsOverlay->isVisible()) {
            qCritical() << "SETTINGS_FIXTURE_FAIL: panel close failed";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: Classic settings panel fail closed in compiled shell";
        qInfo() << "SETTINGS_FIXTURE_PASS: one persisted preference, seven disclosed,"
                   " approved visuals unchanged";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    if (launcherFixture) {
        // Drive the actual QML overlay's choose("Files") path. CI supplies a
        // disposable GIO desktop entry and checks its marker, not a real app.
        if (!enableSystemApps) {
            qCritical() << "LAUNCHER_LAUNCH_FIXTURE_FAIL: native apps not enabled";
            return 1;
        }
        auto *overlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        if (!overlay || !QMetaObject::invokeMethod(
                overlay, "choose", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Files")))
            || overlay->property("opened").toBool()) {
            qCritical() << "LAUNCHER_LAUNCH_FIXTURE_FAIL: QML launcher activation failed";
            return 1;
        }
        qInfo() << "SELF_TEST_PASS: QML launcher choose() activated native GIO app";
        qInfo() << "LAUNCHER_LAUNCH_FIXTURE_PASS: QML launcher activation verified";
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    const bool filesDockStatusFixture = args.contains(
        QStringLiteral("--self-test-files-dock-status"));
    const bool filesDockLaunchFixture = args.contains(
        QStringLiteral("--self-test-files-dock-fixture"));
    if (filesDockStatusFixture || filesDockLaunchFixture) {
        if (!enableSystemApps) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: native launch not enabled";
            return 1;
        }
        const bool canLaunchFiles =
            systemLauncher.canLaunch(QStringLiteral("Files"));
        if (filesDockStatusFixture && canLaunchFiles) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: status case needs no file manager";
            return 1;
        }
        if (filesDockLaunchFixture && !canLaunchFiles) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: GIO file manager unavailable";
            return 1;
        }
        auto *filesTile = findDockTile(
            window->contentItem(), QStringLiteral("Files"));
        auto *filesOverlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        auto *filesStatus = findVisualItem(
            window->contentItem(), QStringLiteral("canopyLauncherStatus"));
        if (!filesTile || !filesOverlay || !filesStatus) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: frozen dock or status footer missing";
            return 1;
        }
        const QString initialStatus = filesStatus->property("text").toString();
        // A hostile lookalike label must change neither launcher nor status.
        if (!QMetaObject::invokeMethod(
                filesTile, "activated", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Browser;echo bad")))) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: signal not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (filesOverlay->property("opened").toBool()
            || filesStatus->property("text").toString() != initialStatus) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: unknown action accepted";
            return 1;
        }
        if (!QMetaObject::invokeMethod(
                filesTile, "activated", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Files")))) {
            qCritical() << "FILES_DOCK_FIXTURE_FAIL: dock activation failed";
            return 1;
        }
        QCoreApplication::processEvents();
        if (filesDockStatusFixture) {
            const QString shown = filesStatus->property("text").toString();
            if (!filesOverlay->property("opened").toBool()
                || !shown.contains(QStringLiteral("Files could not be launched"))) {
                qCritical() << "FILES_DOCK_FIXTURE_FAIL: refusal not visible to user";
                return 1;
            }
            qInfo() << "FILES_DOCK_STATUS_FIXTURE_PASS: refusal visible in launcher footer";
        } else {
            if (filesOverlay->property("opened").toBool()
                || filesStatus->property("text").toString() != initialStatus) {
                qCritical() << "FILES_DOCK_FIXTURE_FAIL: native launch reported a refusal";
                return 1;
            }
            qInfo() << "SELF_TEST_PASS: Files dock activated native GIO launch";
            qInfo() << "FILES_DOCK_LAUNCH_FIXTURE_PASS: dock signal reached GIO service";
        }
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    const bool browserDockStatusFixture = args.contains(
        QStringLiteral("--self-test-browser-dock-status"));
    const bool browserDockLaunchFixture = args.contains(
        QStringLiteral("--self-test-browser-dock-fixture"));
    if (browserDockStatusFixture || browserDockLaunchFixture) {
        if (!enableSystemApps) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: native launch not enabled";
            return 1;
        }
        const bool canLaunchBrowser =
            systemLauncher.canLaunch(QStringLiteral("Browser"));
        if (browserDockStatusFixture && canLaunchBrowser) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: status case needs no browser";
            return 1;
        }
        if (browserDockLaunchFixture && !canLaunchBrowser) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: GIO browser unavailable";
            return 1;
        }
        auto *browserTile = findDockTile(
            window->contentItem(), QStringLiteral("Browser"));
        auto *browserOverlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        auto *browserStatus = findVisualItem(
            window->contentItem(), QStringLiteral("canopyLauncherStatus"));
        if (!browserTile || !browserOverlay || !browserStatus) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: frozen dock or status footer missing";
            return 1;
        }
        const QString initialStatus = browserStatus->property("text").toString();
        // A hostile lookalike label must change neither launcher nor status.
        if (!QMetaObject::invokeMethod(
                browserTile, "activated", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Browser;echo bad")))) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: signal not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (browserOverlay->property("opened").toBool()
            || browserStatus->property("text").toString() != initialStatus) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: unknown action accepted";
            return 1;
        }
        if (!QMetaObject::invokeMethod(
                browserTile, "activated", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Browser")))) {
            qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: dock activation failed";
            return 1;
        }
        QCoreApplication::processEvents();
        if (browserDockStatusFixture) {
            const QString shown = browserStatus->property("text").toString();
            if (!browserOverlay->property("opened").toBool()
                || !shown.contains(QStringLiteral("Browser could not be launched"))) {
                qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: refusal not visible to user";
                return 1;
            }
            qInfo() << "BROWSER_DOCK_STATUS_FIXTURE_PASS: refusal visible in launcher footer";
        } else {
            if (browserOverlay->property("opened").toBool()
                || browserStatus->property("text").toString() != initialStatus) {
                qCritical() << "BROWSER_DOCK_FIXTURE_FAIL: native launch reported a refusal";
                return 1;
            }
            qInfo() << "SELF_TEST_PASS: Browser dock activated native GIO launch";
            qInfo() << "BROWSER_DOCK_LAUNCH_FIXTURE_PASS: dock signal reached GIO service";
        }
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    const bool mailDockStatusFixture = args.contains(
        QStringLiteral("--self-test-mail-dock-status"));
    const bool mailDockLaunchFixture = args.contains(
        QStringLiteral("--self-test-mail-dock-fixture"));
    if (mailDockStatusFixture || mailDockLaunchFixture) {
        if (!enableSystemApps) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: native launch not enabled";
            return 1;
        }
        // Mail is a tile only in the approved eight-icon dock. Requesting it
        // explicitly keeps the frozen visual source untouched.
        if (!approvedMode) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: approved dock required";
            return 1;
        }
        const bool canLaunchMail = systemLauncher.canLaunch(QStringLiteral("Mail"));
        if (mailDockStatusFixture && canLaunchMail) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: status case needs no mail app";
            return 1;
        }
        if (mailDockLaunchFixture && !canLaunchMail) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: GIO mail app unavailable";
            return 1;
        }
        auto *mailTile = findDockTile(
            window->contentItem(), QStringLiteral("Mail"));
        auto *mailOverlay = findVisualItem(
            window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
        auto *mailStatus = findVisualItem(
            window->contentItem(), QStringLiteral("canopyLauncherStatus"));
        if (!mailTile || !mailOverlay || !mailStatus) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: frozen dock or status footer missing";
            return 1;
        }
        const QString initialStatus = mailStatus->property("text").toString();
        // A hostile lookalike label must change neither launcher nor status.
        if (!QMetaObject::invokeMethod(
                mailTile, "activated", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Mail;echo bad")))) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: signal not invokable";
            return 1;
        }
        QCoreApplication::processEvents();
        if (mailOverlay->property("opened").toBool()
            || mailStatus->property("text").toString() != initialStatus) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: unknown action accepted";
            return 1;
        }
        if (!QMetaObject::invokeMethod(
                mailTile, "activated", Qt::DirectConnection,
                Q_ARG(QString, QStringLiteral("Mail")))) {
            qCritical() << "MAIL_DOCK_FIXTURE_FAIL: dock activation failed";
            return 1;
        }
        QCoreApplication::processEvents();
        if (mailDockStatusFixture) {
            const QString shown = mailStatus->property("text").toString();
            if (!mailOverlay->property("opened").toBool()
                || !shown.contains(QStringLiteral("Mail could not be launched"))) {
                qCritical() << "MAIL_DOCK_FIXTURE_FAIL: refusal not visible to user";
                return 1;
            }
            qInfo() << "MAIL_DOCK_STATUS_FIXTURE_PASS: refusal visible in launcher footer";
        } else {
            if (mailOverlay->property("opened").toBool()
                || mailStatus->property("text").toString() != initialStatus) {
                qCritical() << "MAIL_DOCK_FIXTURE_FAIL: native launch reported a refusal";
                return 1;
            }
            qInfo() << "SELF_TEST_PASS: Mail dock activated native GIO launch";
            qInfo() << "MAIL_DOCK_LAUNCH_FIXTURE_PASS: dock signal reached GIO service";
        }
        QTimer::singleShot(0, &app, &QCoreApplication::quit);
    }
    const bool calendarDockStatusFixture = args.contains(
        QStringLiteral("--self-test-calendar-dock-status"));
    const bool calendarDockLaunchFixture = args.contains(
        QStringLiteral("--self-test-calendar-dock-fixture"));
    const bool photosDockStatusFixture = args.contains(
        QStringLiteral("--self-test-photos-dock-status"));
    const bool photosDockLaunchFixture = args.contains(
        QStringLiteral("--self-test-photos-dock-fixture"));
    const bool terminalDockStatusFixture = args.contains(
        QStringLiteral("--self-test-terminal-dock-status"));
    const bool terminalDockLaunchFixture = args.contains(
        QStringLiteral("--self-test-terminal-dock-fixture"));
    if (calendarDockStatusFixture || calendarDockLaunchFixture
            || photosDockStatusFixture || photosDockLaunchFixture
            || terminalDockStatusFixture || terminalDockLaunchFixture) {
        if (!enableSystemApps || !approvedMode) {
            qCritical() << "REMAINING_DOCK_FIXTURE_FAIL: native launch and approved dock required";
            return 1;
        }
        if ((calendarDockStatusFixture || calendarDockLaunchFixture)
                && !runRemainingDockFixture(window, systemLauncher,
                                            QStringLiteral("Calendar"),
                                            calendarDockStatusFixture))
            return 1;
        if ((photosDockStatusFixture || photosDockLaunchFixture)
                && !runRemainingDockFixture(window, systemLauncher,
                                            QStringLiteral("Photos"),
                                            photosDockStatusFixture))
            return 1;
        if ((terminalDockStatusFixture || terminalDockLaunchFixture)
                && !runTerminalDockFixture(window, systemLauncher,
                                           terminalDockStatusFixture))
            return 1;
    }
    const int sizeIndex = args.indexOf(QStringLiteral("--self-test-size"));
    if (sizeIndex >= 0) {
        if (sizeIndex + 1 >= args.size()) {
            qCritical() << "Missing --self-test-size WIDTHxHEIGHT";
            return 2;
        }
        const auto match = QRegularExpression(QStringLiteral("^(\\d+)x(\\d+)$")).match(args.at(sizeIndex + 1));
        if (!match.hasMatch()) {
            qCritical() << "Invalid --self-test-size value";
            return 2;
        }
        const int width = match.captured(1).toInt();
        const int height = match.captured(2).toInt();
        if (width < 720 || height < 480 || width > 3840 || height > 2160) {
            qCritical() << "Self-test size outside supported test range";
            return 2;
        }
        window->resize(width, height);
    }
    const int launcherShotIndex = args.indexOf(
        QStringLiteral("--self-test-launcher-screenshot"));
    if (launcherShotIndex >= 0 &&
        (launcherShotIndex + 1 >= args.size() ||
         !args.at(launcherShotIndex + 1).endsWith(QStringLiteral(".png")) ||
         !args.contains(QStringLiteral("--self-test-screenshot")))) {
        qCritical() << "Missing or invalid --self-test-launcher-screenshot PNG path";
        return 2;
    }
    if (launcherShotIndex >= 0 &&
        launcherShotIndex + 1 < args.size() &&
        args.at(launcherShotIndex + 1) == args.value(
            args.indexOf(QStringLiteral("--self-test-screenshot")) + 1)) {
        qCritical() << "Launcher screenshot must not replace desktop screenshot";
        return 2;
    }
    const bool quickSettingsExpected =
        enableSystemApps && systemLauncher.canLaunch(QStringLiteral("Settings"));
    // The opt-in catalogue changes only the result set; default approved
    // ordering and geometry stay exactly as before.
    const bool launcherCatalogActive = launcherCatalog.active();
    const int expectedLauncherCount = launcherCatalogActive
        ? launcherCatalog.rowCount() : (approvedMode ? 8 : 6);
    const QStringList expectedLauncherTitles = launcherCatalogActive
        ? launcherCatalog.titles() : QStringList();
    const int screenshotIndex = args.indexOf(QStringLiteral("--self-test-screenshot"));
    if (screenshotIndex >= 0) {
        if (screenshotIndex + 1 >= args.size()) {
            qCritical() << "Missing screenshot output path";
            return 2;
        }
        const QString screenshotPath = args.at(screenshotIndex + 1);
        const QString launcherScreenshotPath = launcherShotIndex >= 0
            ? args.at(launcherShotIndex + 1) : QString();
        QTimer::singleShot(1000, window,
            [window, screenshotPath, launcherScreenshotPath, approvedMode,
             ownerIconsMode, landscapeMode,
             launcherCatalogActive, expectedLauncherCount, expectedLauncherTitles,
             framingReviewMode, quickSettingsExpected, settingsOverlay,
             settingsOpen = args.contains(QStringLiteral("--self-test-settings-open")),
             terminalCandidateMode = !terminalCandidatePath.isEmpty()]() {
            auto *bar = window->findChild<QQuickItem *>(QStringLiteral("canopyTopBar"));
            auto *clock = window->findChild<QQuickItem *>(QStringLiteral("canopyTopBarClock"));
            auto *dock = window->findChild<QQuickItem *>(QStringLiteral("canopyDock"));
            auto *launcher = window->findChild<QQuickItem *>(QStringLiteral("canopyLauncher"));
            auto *preview = window->findChild<QQuickItem *>(QStringLiteral("canopyPreviewWindow"));
            auto *wallpaper = window->findChild<QQuickItem *>(QStringLiteral("canopyWallpaper"));
            if (!bar || !dock || !launcher || !preview || !wallpaper) {
                qCritical() << "SELF_TEST_FAIL: missing required desktop chrome";
                QCoreApplication::exit(1);
                return;
            }
            if (settingsOpen && settingsOverlay
                && !QMetaObject::invokeMethod(settingsOverlay, "openPanel",
                                              Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: settings panel could not open for capture";
                QCoreApplication::exit(1);
                return;
            }
            // Exercise the real QML binding and the one-minute wakeup contract
            // without waiting in CI. Restore the current value before capture.
            if (!clock || !clock->isVisible()
                || !clock->property("refreshScheduled").toBool()) {
                qCritical() << "SELF_TEST_FAIL: local date/time clock absent or inactive";
                QCoreApplication::exit(1);
                return;
            }
            const QVariant originalTime = clock->property("currentTime");
            const QString originalText = clock->property("text").toString();
            const QDateTime controlledMoment(QDate(2037, 4, 5), QTime(9, 41));
            const bool injected = clock->setProperty("currentTime", controlledMoment);
            const QString updatedText = clock->property("text").toString();
            clock->setProperty("currentTime", originalTime);
            if (!injected || originalText.isEmpty() || updatedText == originalText
                || !updatedText.contains(QStringLiteral("9:41"))) {
                qCritical() << "SELF_TEST_FAIL: local clock text is frozen";
                QCoreApplication::exit(1);
                return;
            }
            const QPointF clockOrigin = clock->mapToItem(window->contentItem(), QPointF(0, 0));
            if (clockOrigin.x() < 0 || clockOrigin.y() < 0
                || clockOrigin.x() + clock->width() > window->width()
                || clockOrigin.y() + clock->height() > bar->height() + 1) {
                qCritical() << "SELF_TEST_FAIL: local clock clipped outside top bar";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: local top bar clock updates and fits";

            // Exercise the registered quick-controls overlay on the real
            // compiled scene, then leave it closed so the captured desktop
            // remains the approved resting composition at every resolution.
            QString quickReason;
            if (!verifyQuickControlsScene(window->contentItem(),
                                          quickSettingsExpected, &quickReason)) {
                qCritical().noquote() << "SELF_TEST_FAIL: quick controls:"
                                      << quickReason;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: quick controls registered and fail closed";

            // Exercise the compiled notification centre and leave it closed
            // so the captured frame stays the approved resting composition.
            QString notificationReason;
            if (!verifyNotificationCenterScene(window->contentItem(),
                                               &notificationReason)) {
                qCritical().noquote() << "SELF_TEST_FAIL: notification centre:"
                                      << notificationReason;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: notification centre registered and fail closed";

            // Exercise the integrated QML launcher on the actual compiled
            // scene, then close it before capturing the resting desktop.
            auto *applicationLauncher = findVisualItem(
                window->contentItem(), QStringLiteral("canopyApplicationLauncher"));
            auto *launcherSearch = findVisualItem(
                window->contentItem(), QStringLiteral("canopyLauncherSearch"));
            if (!applicationLauncher || !launcherSearch
                || applicationLauncher->property("catalogCount").toInt() !=
                    expectedLauncherCount
                || !QMetaObject::invokeMethod(applicationLauncher, "openLauncher",
                                               Qt::DirectConnection)
                || !applicationLauncher->isVisible() || !dock->isVisible()) {
                qCritical() << "SELF_TEST_FAIL: original application search failed to open";
                QCoreApplication::exit(1);
                return;
            }
            // Inspect actual QML image components, not just catalog strings.
            QCoreApplication::processEvents();
            const int launcherImageCount = countVisualItems(
                applicationLauncher, QStringLiteral("canopyLauncherIcon"));
            if (launcherImageCount != expectedLauncherCount
                || countReadyLauncherImages(applicationLauncher) != launcherImageCount) {
                qCritical() << "SELF_TEST_FAIL: incomplete launcher image catalogue"
                            << launcherImageCount;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: actual launcher image component count"
                    << launcherImageCount;
            int centeredLauncherButtons = 0;
            if (!launcherButtonImagesAreCentered(applicationLauncher,
                                                  &centeredLauncherButtons) ||
                centeredLauncherButtons != launcherImageCount) {
                qCritical() << "SELF_TEST_FAIL: launcher icon not centered"
                            << "checked" << centeredLauncherButtons
                            << "images" << launcherImageCount;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: actual launcher button image geometry centered"
                    << centeredLauncherButtons;
            const bool selectedMatch =
                applicationLauncher->setProperty("searchQuery", QStringLiteral("fIlEs"))
                && applicationLauncher->property("filteredCount").toInt() == 1;
            const bool emptyMatch =
                applicationLauncher->setProperty("searchQuery", QStringLiteral("no-such-canopy-application"))
                && applicationLauncher->property("filteredCount").toInt() == 0;
            const bool restoredMatch =
                applicationLauncher->setProperty("searchQuery", QString())
                && applicationLauncher->property("filteredCount").toInt() ==
                    expectedLauncherCount;
            // Compiled proof that the host snapshot, not a copied QML list,
            // reached the actual launcher: titles must match in order.
            bool catalogMatches = true;
            if (launcherCatalogActive) {
                const QVariantList actual =
                    applicationLauncher->property("applications").toList();
                catalogMatches = actual.size() == expectedLauncherTitles.size();
                for (int i = 0; catalogMatches && i < actual.size(); ++i) {
                    catalogMatches =
                        actual.at(i).toMap().value(QStringLiteral("title")).toString()
                        == expectedLauncherTitles.at(i);
                }
            }
            const bool closed = QMetaObject::invokeMethod(
                applicationLauncher, "closeLauncher", Qt::DirectConnection)
                && !applicationLauncher->isVisible() && dock->isVisible();
            if (!selectedMatch || !emptyMatch || !restoredMatch || !catalogMatches
                || !closed) {
                qCritical() << "SELF_TEST_FAIL: launcher search or dismissal inconsistent";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: actual Qt launcher opens, searches and closes";
            if (launcherCatalogActive)
                qInfo() << "SELF_TEST_PASS: opt-in desktop-entry catalogue reached QML"
                        << expectedLauncherCount;
            if (framingReviewMode)
                qInfo() << "SELF_TEST_PASS: launcher-only Qt frame review enabled; dock frozen";

            const QPointF barOrigin = bar->mapToItem(window->contentItem(), QPointF(0, 0));
            const QPointF dockOrigin = dock->mapToItem(window->contentItem(), QPointF(0, 0));
            const bool barFits = qAbs(barOrigin.x()) <= 2 && qAbs(barOrigin.y()) <= 2
                && qAbs(bar->width() - window->width()) <= 2 && bar->height() >= 30;
            const bool dockFits = dockOrigin.x() >= 0 && dockOrigin.y() >= bar->height()
                && dockOrigin.x() + dock->width() <= window->width() + 1
                && dockOrigin.y() + dock->height() <= window->height() + 1
                && qAbs(dockOrigin.x() + dock->width() / 2 - window->width() / 2) <= 2;
            if (!launcher->property("imageReady").toBool()) {
                qCritical() << "SELF_TEST_FAIL: original Canopy launcher icon did not load";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: original Canopy penguin launcher loaded";
            const QPointF launcherOrigin = launcher->mapToItem(window->contentItem(), QPointF(0, 0));
            const bool launcherFits = launcher->width() >= 24 && launcher->height() >= 28
                && launcherOrigin.x() >= 0 && launcherOrigin.y() >= 0
                && launcherOrigin.x() + launcher->width() <= window->width()
                && launcherOrigin.y() + launcher->height() <= bar->height() + 1;
            if (!barFits || !dockFits || !launcherFits) {
                qCritical() << "SELF_TEST_FAIL: desktop chrome geometry invalid"
                            << "window" << window->size() << "bar" << barOrigin << bar->size()
                            << "dock" << dockOrigin << dock->size()
                            << "launcher" << launcherOrigin << launcher->size();
                QCoreApplication::exit(1);
                return;
            }
            const QPointF previewOrigin = preview->mapToItem(window->contentItem(), QPointF(0, 0));
            const bool previewFits = previewOrigin.x() >= 0
                && previewOrigin.y() >= bar->height() - 1
                && previewOrigin.x() + preview->width() <= window->width() + 1
                && previewOrigin.y() + preview->height() <= dockOrigin.y() - 12
                && preview->width() >= 480 && preview->height() >= 250;
            if (!previewFits) {
                qCritical() << "SELF_TEST_FAIL: preview overlaps desktop chrome or is too small"
                            << "window" << window->size() << "preview" << previewOrigin
                            << preview->size() << "dock" << dockOrigin << dock->size();
                QCoreApplication::exit(1);
                return;
            }
            const int dockTileCount = countVisualItems(dock, QStringLiteral("canopyDockTile"));
            if (!wallpaper->property("imageReady").toBool()) {
                if (landscapeMode)
                    qCritical() << "SELF_TEST_FAIL: validated landscape wallpaper did not decode";
                else
                    qCritical() << "SELF_TEST_FAIL: Blue Current wallpaper image did not load"
                                << "check Qt SVG plugin and embedded artwork";
                QCoreApplication::exit(1);
                return;
            }
            if (landscapeMode)
                qInfo() << "SELF_TEST_PASS: validated custom landscape wallpaper loaded";
            else
                qInfo() << "SELF_TEST_PASS: original SVG wallpaper image loaded";
            const QPointF wallpaperOrigin = wallpaper->mapToItem(window->contentItem(), QPointF(0, 0));
            const bool wallpaperFits = qAbs(wallpaperOrigin.x()) <= 1
                && qAbs(wallpaperOrigin.y()) <= 1
                && qAbs(wallpaper->width() - window->width()) <= 1
                && qAbs(wallpaper->height() - window->height()) <= 1;
            const int iconReadyCount = countReadyDockTiles(dock);
            if (iconReadyCount != (approvedMode ? 8 : 6)) {
                qCritical() << "SELF_TEST_FAIL: original dock artwork failed to load"
                            << "ready icons" << iconReadyCount;
                QCoreApplication::exit(1);
                return;
            }
            if (approvedMode && terminalCandidateMode)
                qInfo() << "SELF_TEST_PASS: seven original dock PNGs plus one Terminal candidate loaded";
            else if (approvedMode)
                qInfo() << "SELF_TEST_PASS: all eight exact approved dock PNGs loaded";
            else
                qInfo() << "SELF_TEST_PASS: all six SVG dock candidates loaded (legacy demo only)";
            {
                // Also exercise this geometry check in CI's six-icon legacy
                // scene so the layout cannot regress when approved PNGs are
                // unavailable on the runner. Full eight-icon QA runs locally.
                // A successful icon decoder doesn't prove the dock looks aligned.
                // Test all eight ACTUAL QML image rectangles in the running scene.
                // Each 54px art slot must be centred on its 58x70px button,
                // and its button must be centered vertically inside the dock.
                const QStringList names = approvedMode ? QStringList{
                    QStringLiteral("Browser"), QStringLiteral("Mail"),
                    QStringLiteral("Files"), QStringLiteral("Calendar"),
                    QStringLiteral("Photos"), QStringLiteral("Music"),
                    QStringLiteral("Terminal"), QStringLiteral("Settings")
                } : QStringList{
                    QStringLiteral("Files"), QStringLiteral("Browser"),
                    QStringLiteral("Settings"), QStringLiteral("Photos"),
                    QStringLiteral("Terminal"), QStringLiteral("Trash")
                };
                qreal previousRight = -1;
                for (const QString &name : names) {
                    auto *button = findDockTile(dock, name);
                    auto *art = button ? findVisualItem(button, QStringLiteral("canopyDockIcon"))
                                       : nullptr;
                    if (!button || !art) {
                        qCritical() << "SELF_TEST_FAIL: dock centering missing control" << name;
                        QCoreApplication::exit(1);
                        return;
                    }
                    const QPointF iconStart = art->mapToItem(dock, QPointF(0, 0));
                    const QPointF tileStart = button->mapToItem(dock, QPointF(0, 0));
                    const qreal iconMidX = iconStart.x() + art->width() / 2;
                    const qreal iconMidY = iconStart.y() + art->height() / 2;
                    const qreal buttonMidX = tileStart.x() + button->width() / 2;
                    const qreal buttonMidY = tileStart.y() + button->height() / 2;
                    if (qAbs(iconMidX - buttonMidX) > 0.75 ||
                        qAbs(iconMidY - buttonMidY) > 0.75 ||
                        qAbs(iconMidY - dock->height() / 2) > 1.0 ||
                        iconStart.y() < 7 || iconStart.y() + art->height()
                             > dock->height() - 7 ||
                        tileStart.x() < previousRight ||
                        art->width() < 50 || art->width() > 56 ||
                        art->height() != art->width()) {
                        qCritical() << "SELF_TEST_FAIL: dock icon optical alignment"
                                    << name << "image" << iconStart << art->size()
                                    << "tile" << tileStart << button->size()
                                    << "dock" << dock->size();
                        QCoreApplication::exit(1);
                        return;
                    }
                    previousRight = tileStart.x() + button->width();
                }
                qInfo() << "SELF_TEST_PASS: dock icons horizontally/vertically centred"
                        << "count" << names.size()
                        << "with equal 54px art slots and 7px minimum dock insets";
            }
            if (ownerIconsMode) {
                const QColor face = dock->property("color").value<QColor>();
                QQmlProperty edgeProperty(dock, QStringLiteral("border.color"),
                                          QQmlEngine::contextForObject(dock));
                const QColor edge = edgeProperty.read().value<QColor>();
                QVector<QQuickItem *> ownerArt;
                collectVisualItems(dock, QStringLiteral("canopyDockIcon"),
                                   &ownerArt);
                bool exactSources = ownerArt.size() == 8;
                for (QQuickItem *art : ownerArt) {
                    const QString source = art->property("source").toString();
                    // Frozen DockTile.qml requests image://canopy-dock/...;
                    // in opt-in mode that URI is served by the exact-PNG
                    // provider, never the approved renderer.
                    if (!source.startsWith(QStringLiteral(
                            "image://canopy-dock/")) ||
                        qAbs(art->width() - 54) > 0.5 ||
                        qAbs(art->height() - 54) > 0.5)
                        exactSources = false;
                }
                if (face.name(QColor::HexArgb).toLower()
                        != QStringLiteral("#a31f2a33") ||
                    edge.name(QColor::HexArgb).toLower()
                        != QStringLiteral("#33c6d8e4") ||
                    !exactSources) {
                    qCritical() << "SELF_TEST_FAIL: owner preview scene invalid"
                                << "face" << face.name(QColor::HexArgb)
                                << "edge" << edge.name(QColor::HexArgb)
                                << "exactSources" << exactSources
                                << "art" << ownerArt.size();
                    QCoreApplication::exit(1);
                    return;
                }
                qInfo() << "SELF_TEST_PASS: owner exact-PNG icons and dark frosted dock at frozen 54px slots";
            }
            if (!wallpaperFits || dockTileCount != (approvedMode ? 8 : 6)) {
                qCritical() << "SELF_TEST_FAIL: wallpaper bounds or dock icon count invalid"
                            << "wallpaper" << wallpaperOrigin << wallpaper->size()
                            << "icon count" << dockTileCount;
                QCoreApplication::exit(1);
                return;
            }
            const int folderCount = countVisualItems(preview, QStringLiteral("canopyFolderTile"));
            const int searchCount = countVisualItems(preview, QStringLiteral("canopyPreviewSearch"));
            if (folderCount != 8 || searchCount != 1) {
                qCritical() << "SELF_TEST_FAIL: sample Files preview content incomplete"
                            << "sample folders" << folderCount << "search inputs" << searchCount;
                QCoreApplication::exit(1);
                return;
            }
            auto *folderScroller = findVisualItem(
                preview, QStringLiteral("canopyFolderScroller"));
            // An always-visible scrollbar previously masked clipped folder
            // rows at 760x500. Require two fully visible rows on compact
            // captures and a four-column cap at larger resolutions.
            auto *folderFlow = findVisualItem(
                preview, QStringLiteral("canopyFolderFlow"));
            const bool compactGrid = window->width() <= 800;
            const bool folderGridFits = folderScroller &&
                folderScroller->property("contentHeight").toDouble()
                    <= folderScroller->height() + 3;
            const bool fourColumnGrid = folderFlow &&
                folderFlow->width() <= 462.5 &&
                folderFlow->width() >= 449.5;
            if (!folderScroller || !folderScroller->clip() || !fourColumnGrid
                || (compactGrid && !folderGridFits)) {
                qCritical() << "SELF_TEST_FAIL: Files folder grid clipped or unbalanced"
                            << "compact" << compactGrid
                            << "viewport" << (folderScroller ? folderScroller->height() : 0)
                            << "content" << (folderScroller ?
                                folderScroller->property("contentHeight").toDouble() : 0)
                            << "gridWidth" << (folderFlow ? folderFlow->width() : 0);
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: compact folder grid fits and four-column cap verified";
            const int folderArtworkReady = countReadyFolderTiles(preview);
            if (folderArtworkReady != 8) {
                qCritical() << "SELF_TEST_FAIL: folder artwork did not load"
                            << "ready sample folders" << folderArtworkReady;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: all eight original sample folder images loaded";
            qInfo() << "SELF_TEST_PASS: eight demo folders and one search control present";
            if (approvedMode && landscapeMode)
                qInfo() << "SELF_TEST_PASS: eight SHA-locked icon PNGs and separate landscape wallpaper present";
            else if (approvedMode)
                qInfo() << "SELF_TEST_PASS: verified user-supplied blue wave and eight selected PNG icons present";
            else
                qInfo() << "SELF_TEST_PASS: original wallpaper and six dock icon candidates present";
            qInfo() << "SELF_TEST_PASS: preview window fits above dock" << previewOrigin
                    << preview->size();
            qInfo() << "SELF_TEST_PASS: desktop chrome geometry" << window->size();
            // Exercise the actual QML Button clicked signal, not only source strings.
            // Toggle twice so the screenshot remains the original visible scene.
            auto *filesTile = findDockTile(dock, QStringLiteral("Files"));
            if (!filesTile || !preview->isVisible() ||
                !filesTile->property("previewActive").toBool() ||
                !QMetaObject::invokeMethod(filesTile, "clicked", Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: Files dock click setup invalid";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            if (preview->isVisible() || filesTile->property("previewActive").toBool()) {
                qCritical() << "SELF_TEST_FAIL: Files dock did not hide preview";
                QCoreApplication::exit(1);
                return;
            }
            if (!QMetaObject::invokeMethod(filesTile, "clicked", Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: Files dock second click failed";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            if (!preview->isVisible() || !filesTile->property("previewActive").toBool()) {
                qCritical() << "SELF_TEST_FAIL: Files dock did not restore preview";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: Files dock hide/restore and activity indicator";
            auto *closeControl = findVisualItem(preview, QStringLiteral("canopyPreviewClose"));
            if (!closeControl ||
                !QMetaObject::invokeMethod(closeControl, "clicked", Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: Files close control missing or inactive";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            if (preview->isVisible() || filesTile->property("previewActive").toBool()) {
                qCritical() << "SELF_TEST_FAIL: Files close control did not hide preview";
                QCoreApplication::exit(1);
                return;
            }
            if (!QMetaObject::invokeMethod(filesTile, "clicked", Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: Files dock could not reopen closed preview";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            if (!preview->isVisible() || !filesTile->property("previewActive").toBool()) {
                qCritical() << "SELF_TEST_FAIL: Files preview failed to reopen after close";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: Files close control and dock reopen";
            // Trigger the QML shortcut signals directly to verify bindings;
            // this does not claim OS-level keyboard dispatch or global hooks.
            auto *closeShortcut = window->findChild<QObject *>(
                QStringLiteral("canopyFilesCloseShortcut"));
            auto *openShortcut = window->findChild<QObject *>(
                QStringLiteral("canopyFilesOpenShortcut"));
            if (!closeShortcut || !openShortcut ||
                !closeShortcut->property("enabled").toBool() ||
                !QMetaObject::invokeMethod(closeShortcut, "activated", Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: Files keyboard close shortcut unavailable";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            if (preview->isVisible() || !openShortcut->property("enabled").toBool() ||
                !QMetaObject::invokeMethod(openShortcut, "activated", Qt::DirectConnection)) {
                qCritical() << "SELF_TEST_FAIL: Files keyboard shortcut close/open failed";
                QCoreApplication::exit(1);
                return;
            }
            QCoreApplication::processEvents();
            if (!preview->isVisible() || !closeShortcut->property("enabled").toBool()) {
                qCritical() << "SELF_TEST_FAIL: Files keyboard shortcut did not reopen preview";
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: Files keyboard close and reopen bindings";
            const QImage frame = window->grabWindow();
            if (frame.isNull() || frame.width() < 720 || frame.height() < 480) {
                qCritical() << "SELF_TEST_FAIL: invalid screenshot dimensions";
                QCoreApplication::exit(1);
                return;
            }
            QSet<QRgb> sampledColors;
            for (int y = 0; y < frame.height(); y += qMax(1, frame.height() / 12)) {
                for (int x = 0; x < frame.width(); x += qMax(1, frame.width() / 12)) {
                    sampledColors.insert(frame.pixel(x, y));
                }
            }
            // Prove the *visible wallpaper* varies, without trusting just one
            // chosen sky/foreground pair. Scenic photos may give two similar
            // colors at a narrow display's left edge; both outer strips remain
            // unobscured by the central demo Files window at supported sizes.
            const int edgeX = qMax(2, frame.width() / 100);
            const int edgeXs[] = { edgeX, frame.width() - edgeX - 1 };
            QVector<QRgb> wallpaperSamples;
            for (int x : edgeXs) {
                for (int y = qMax(50, frame.height() / 8);
                     y < frame.height() - 10;
                     y += qMax(1, frame.height() / 10)) {
                    wallpaperSamples.append(frame.pixel(x, y));
                }
            }
            int maxArtworkDifference = 0;
            for (int i = 0; i < wallpaperSamples.size(); ++i) {
                for (int j = 0; j < i; ++j) {
                    const QRgb a = wallpaperSamples.at(i);
                    const QRgb b = wallpaperSamples.at(j);
                    maxArtworkDifference = qMax(maxArtworkDifference,
                        qAbs(qRed(a) - qRed(b)) +
                        qAbs(qGreen(a) - qGreen(b)) +
                        qAbs(qBlue(a) - qBlue(b)));
                }
            }
            if (maxArtworkDifference < 55) {
                qCritical() << "SELF_TEST_FAIL: wallpaper regions unexpectedly uniform"
                            << "maximum color distance" << maxArtworkDifference;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: wallpaper regions visually distinct";
            if (sampledColors.size() < 8) {
                qCritical() << "SELF_TEST_FAIL: screenshot appears blank or uniform";
                QCoreApplication::exit(1);
                return;
            }
            if (!frame.save(screenshotPath, "PNG")) {
                qCritical() << "SELF_TEST_FAIL: could not capture window" << screenshotPath;
                QCoreApplication::exit(1);
                return;
            }
            qInfo() << "SELF_TEST_PASS: nonuniform window screenshot captured" << frame.size()
                    << "sampled colors" << sampledColors.size();
            if (!launcherScreenshotPath.isEmpty()) {
                if (!QMetaObject::invokeMethod(applicationLauncher, "openLauncher",
                                               Qt::DirectConnection)) {
                    qCritical() << "SELF_TEST_FAIL: could not open launcher for capture";
                    QCoreApplication::exit(1);
                    return;
                }
                // Neutralize Xvfb's default pointer hover so transient tooltips
                // cannot obscure the owner's actual-open visual evidence.
                QCursor::setPos(window->mapToGlobal(QPoint(
                    8, window->height() - 8)));
                // QQuickWindow::grabWindow() returns PHYSICAL pixels.
                // Never compare those dimensions to logical QQuickWindow
                // geometry: at 150% scale, a 1200x750 window is 1800x1125.
                // Require both actual Qt captures to share the exact same
                // pixel dimensions instead; this catches clipped/stale frames
                // while allowing legitimate high-DPI device pixel ratios.
                const QSize desktopPhysicalPixels = frame.size();
                QTimer::singleShot(250, window,
                    [window, applicationLauncher, launcherScreenshotPath,
                     desktopPhysicalPixels]() {
                        const QImage launcherFrame = window->grabWindow();
                        if (!applicationLauncher->isVisible() ||
                            launcherFrame.isNull() ||
                            launcherFrame.size() != desktopPhysicalPixels ||
                            !launcherFrame.save(launcherScreenshotPath, "PNG")) {
                            qCritical() << "SELF_TEST_FAIL: actual launcher screenshot unavailable";
                            QCoreApplication::exit(1);
                            return;
                        }
                        qInfo() << "SELF_TEST_PASS: actual launcher overlay screenshot captured"
                                << launcherFrame.size();
                        QCoreApplication::quit();
                    });
                return;
            }
            QCoreApplication::quit();
        });
    }
    return app.exec();
}

#include "main.moc"
