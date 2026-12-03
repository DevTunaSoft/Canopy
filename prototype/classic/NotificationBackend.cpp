#include "NotificationBackend.h"

#include <QDateTime>
#include <QDebug>

#include <memory>
#include <type_traits>
#include <utility>

// Only for the Qt < 6.5 singleton registration at the bottom of this file.
#if QT_VERSION < QT_VERSION_CHECK(6, 5, 0)
#include <QJSEngine>
#include <QQmlEngine>
#endif

#if defined(CANOPY_HAVE_QTDBUS)
#include <QDBusAbstractInterface>
#include <QDBusArgument>
#include <QDBusConnection>
#include <QDBusMessage>
#endif

namespace canopy::notifications {

#if defined(CANOPY_HAVE_QTDBUS)
namespace {

// Detect the QtDBus message-filter entry point at compile time. Qt 5 exposed
// QDBusConnection::installEventFilter(QDBusAbstractInterface *); Qt 6 does not.
// The detection keeps the same source honest on both without guessing versions.
template <typename Connection, typename Filter, typename = void>
struct supports_message_filter : std::false_type
{
};

template <typename Connection, typename Filter>
struct supports_message_filter<
    Connection, Filter,
    std::void_t<decltype(std::declval<Connection &>().installEventFilter(
        std::declval<Filter *>()))>> : std::true_type
{
};

template <typename Connection, typename Filter>
bool installMessageFilter(Connection &connection, Filter *filter, bool *apiPresent)
{
    if constexpr (supports_message_filter<Connection, Filter>::value) {
        *apiPresent = true;
        return connection.installEventFilter(filter);
    } else {
        *apiPresent = false;
        Q_UNUSED(connection);
        Q_UNUSED(filter);
        return false;
    }
}

}   // namespace

// QtDBus filter object. `message()` is the hook QtDBus calls for every message
// on this connection when a filter entry point exists. Returning false is part
// of the contract: the message still reaches its real recipient, so Canopy can
// never suppress or delay another application's notification.
class NotifyCallFilter final : public QDBusAbstractInterface
{
    Q_OBJECT

public:
    NotifyCallFilter(NotificationBackend *backend, const QDBusConnection &connection)
        : QDBusAbstractInterface(QStringLiteral("org.freedesktop.Notifications"),
                                 QStringLiteral("/org/freedesktop/Notifications"),
                                 "org.freedesktop.Notifications", connection, backend)
        , m_backend(backend)
    {
    }

    Q_INVOKABLE bool message(const QDBusMessage &message)
    {
        if (m_backend)
            m_backend->observeMessage(message);
        return false;
    }

private:
    NotificationBackend *m_backend;
};

#endif   // CANOPY_HAVE_QTDBUS

NotificationBackend::NotificationBackend(QObject *parent)
    : QObject(parent)
{
    install();
}

NotificationBackend::~NotificationBackend() = default;

void NotificationBackend::setState(bool connected, const QString &reason,
                                   const QString &detail)
{
    if (m_connected == connected && m_reason == reason && m_detail == detail)
        return;
    m_connected = connected;
    m_reason = reason;
    m_detail = detail;
    qInfo().noquote() << "CANOPY_NOTIFICATIONS_STREAM:"
                      << (m_connected ? QStringLiteral("connected")
                                      : QStringLiteral("unavailable"))
                      << "reason=" + m_reason;
    emit stateChanged();
}

void NotificationBackend::clear()
{
    if (m_rows.isEmpty())
        return;
    m_rows.clear();
    emit notificationsChanged();
}

bool NotificationBackend::install()
{
#if defined(CANOPY_HAVE_QTDBUS)
    // A refresh replaces the filter instead of stacking a second one.
    if (m_filter) {
        m_filter->deleteLater();
        m_filter = nullptr;
    }

    // Never let QDBusConnection autolaunch a bus. On Unix an unset
    // DBUS_SESSION_BUS_ADDRESS makes Qt try X11 autolaunch, which forks
    // dbus-launch; a notification reader must not spawn a process. Checking the
    // address first keeps this host process-free and honest.
    const QByteArray address = qgetenv("DBUS_SESSION_BUS_ADDRESS").trimmed();
    if (address.isEmpty()) {
        setState(false, QStringLiteral("dbus-session-missing"),
                 QStringLiteral("No D-Bus session bus address is present"));
        return false;
    }

    QDBusConnection bus = QDBusConnection::sessionBus();
    if (!bus.isConnected()) {
        setState(false, QStringLiteral("dbus-session-missing"),
                 QStringLiteral("The session bus did not accept a connection"));
        return false;
    }

    auto filter = std::make_unique<NotifyCallFilter>(this, bus);
    bool apiPresent = false;
    const bool installed = installMessageFilter(bus, filter.get(), &apiPresent);
    if (!apiPresent) {
        setState(false, QStringLiteral("notify-filter-unavailable"),
                 QStringLiteral("This Qt build exposes no session-bus message "
                                "filter, so another application's Notify call "
                                "cannot be observed"));
        return false;
    }
    if (!installed) {
        setState(false, QStringLiteral("notify-filter-unavailable"),
                 QStringLiteral("The session bus refused the Notify message filter"));
        return false;
    }

    m_filter = filter.release();
    setState(true, QStringLiteral("ok"),
             QStringLiteral("Listening for org.freedesktop.Notifications Notify calls"));
    return true;
#else
    setState(false, QStringLiteral("notify-filter-unavailable"),
             QStringLiteral("This build has no Qt DBus support"));
    return false;
#endif
}

bool NotificationBackend::observeMessage(const QDBusMessage &message)
{
#if defined(CANOPY_HAVE_QTDBUS)
    if (message.type() != QDBusMessage::MethodCallMessage)
        return false;
    if (message.interface() != QStringLiteral("org.freedesktop.Notifications"))
        return false;
    if (message.member() != QStringLiteral("Notify"))
        return false;

    // Exact freedesktop Notify signature: s u s s s as a{sv} i. Anything else is
    // not a Notify call we understand, and is dropped without guessing.
    if (message.signature() != QStringLiteral("susssasa{sv}i")) {
        ++m_rejected;
        emit rejectedCountChanged();
        return false;
    }
    const QList<QVariant> arguments = message.arguments();
    if (arguments.size() != 8) {
        ++m_rejected;
        emit rejectedCountChanged();
        return false;
    }

    RawNotification raw;
    raw.appName = arguments.at(0).toString();
    raw.replacesId = arguments.at(1).toUInt();
    // arguments.at(2) is app_icon; it is deliberately never resolved, opened or
    // looked up. arguments.at(5) (actions) is ignored for the same reason.
    raw.summary = arguments.at(3).toString();
    raw.body = arguments.at(4).toString();
    raw.hints = qdbus_cast<QVariantMap>(arguments.at(6));
    // arguments.at(7) is expire_timeout; it is ignored, never turned into a time.

    const NotificationParse parsed = parseNotification(
        raw, QDateTime::currentMSecsSinceEpoch(), m_nextId);
    if (!parsed.accepted) {
        ++m_rejected;
        emit rejectedCountChanged();
        return false;
    }

    ++m_nextId;
    m_rows.append(parsed.entry);
    emit notificationsChanged();
    return true;
#else
    Q_UNUSED(message);
    return false;
#endif
}

}   // namespace canopy::notifications

// Qt 6.4 has no QQmlModuleRegistration: a QML_ELEMENT type that lives in an
// executable's QML module is registered by a backing plugin the engine never
// loads, so the type is missing at runtime even though it is in the qmltypes.
// Register the singleton explicitly on those builds; Qt 6.5+ does it
// automatically and a second registration would only warn about a duplicate.
#if QT_VERSION < QT_VERSION_CHECK(6, 5, 0)
namespace {

QObject *createNotificationBackend(QQmlEngine *, QJSEngine *)
{
    return new canopy::notifications::NotificationBackend;
}

const bool notificationBackendRegistered = [] {
    qmlRegisterSingletonType<canopy::notifications::NotificationBackend>(
        "Canopy.Classic", 1, 0, "NotificationBackend", createNotificationBackend);
    return true;
}();

}   // namespace
#endif

// AUTOMOC: NotifyCallFilter carries Q_OBJECT in this translation unit.
#include "NotificationBackend.moc"

