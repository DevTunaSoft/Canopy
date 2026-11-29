#include "NativeHostEventSource.h"

#include <QDebug>
#include <QGuiApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QScreen>
#include <QWindow>

#include <algorithm>
#include <string>

namespace {

QVariant toVariant(const canopy_native_events::Value &value) {
    using canopy_native_events::Value;
    if (std::holds_alternative<std::monostate>(value)) return QVariant();
    if (const auto *flag = std::get_if<bool>(&value)) return QVariant(*flag);
    if (const auto *number = std::get_if<std::int64_t>(&value)) {
        return QVariant(static_cast<qlonglong>(*number));
    }
    if (const auto *number = std::get_if<double>(&value)) return QVariant(*number);
    if (const auto *text = std::get_if<std::string>(&value)) {
        return QVariant(QString::fromStdString(*text));
    }
    return QVariant();
}

QVariantMap toPayload(const canopy_native_events::Fields &fields) {
    QVariantMap payload;
    for (const auto &entry : fields) {
        payload.insert(QString::fromStdString(entry.first), toVariant(entry.second));
    }
    return payload;
}

}  // namespace

NativeHostEventSource::NativeHostEventSource(QObject *parent)
    : QObject(parent), m_gate(true) {}

NativeHostEventSource::~NativeHostEventSource() { closeNativeSources(); }

void NativeHostEventSource::closeNativeSources() {
#if defined(CANOPY_HAVE_GIO) && !defined(Q_OS_WIN)
    if (m_dbusSubscription != 0 && m_bus != nullptr) {
        g_dbus_connection_signal_unsubscribe(m_bus, m_dbusSubscription);
        m_dbusSubscription = 0;
    }
    if (m_appMonitor != nullptr) {
        if (m_appMonitorHandler != 0) {
            g_signal_handler_disconnect(m_appMonitor, m_appMonitorHandler);
            m_appMonitorHandler = 0;
        }
        g_object_unref(m_appMonitor);
        m_appMonitor = nullptr;
    }
    if (m_bus != nullptr) {
        g_object_unref(m_bus);
        m_bus = nullptr;
    }
#endif
    m_qtWired = false;
}

bool NativeHostEventSource::install(QGuiApplication *app) {
    if (m_installed) return isConnected();
    m_app = app;
    if (m_app == nullptr) {
        qWarning() << "CANOPY_NATIVE_HOST_EVENTS_UNAVAILABLE_FAIL_CLOSED";
        return false;
    }
    const QString platform = QGuiApplication::platformName();
    m_realPlatform = platform.contains(QStringLiteral("xcb"))
        || platform.contains(QStringLiteral("wayland"));
    if (!m_realPlatform) {
        qInfo() << "CANOPY_NATIVE_HOST_EVENTS_SOURCE_UNAVAILABLE" << platform;
        return false;
    }
    m_platformToken = platform.contains(QStringLiteral("wayland"))
        ? QString::fromLatin1(canopy_native_events::SOURCE_QT_WAYLAND)
        : QString::fromLatin1(canopy_native_events::SOURCE_QT_XCB);

    const bool stateWired = connect(
        m_app, &QGuiApplication::applicationStateChanged, this,
        &NativeHostEventSource::onApplicationStateChanged);
    const bool focusWired = connect(
        m_app, &QGuiApplication::focusWindowChanged, this,
        &NativeHostEventSource::onFocusWindowChanged);
    m_qtWired = stateWired && focusWired;
    if (!m_qtWired) {
        closeNativeSources();
        qWarning() << "CANOPY_NATIVE_HOST_EVENTS_UNAVAILABLE_FAIL_CLOSED";
        return false;
    }

#if defined(CANOPY_HAVE_GIO) && !defined(Q_OS_WIN)
    m_appMonitor = g_app_info_monitor_get();
    if (m_appMonitor == nullptr) {
        closeNativeSources();
        qWarning() << "CANOPY_NATIVE_HOST_EVENTS_UNAVAILABLE_FAIL_CLOSED";
        return false;
    }
    m_appMonitorHandler = g_signal_connect(
        m_appMonitor, "changed",
        G_CALLBACK(&NativeHostEventSource::onAppInfoChanged), this);
    if (m_appMonitorHandler == 0) {
        closeNativeSources();
        qWarning() << "CANOPY_NATIVE_HOST_EVENTS_UNAVAILABLE_FAIL_CLOSED";
        return false;
    }
    GError *error = nullptr;
    m_bus = g_bus_get_sync(G_BUS_TYPE_SESSION, nullptr, &error);
    if (m_bus == nullptr) {
        if (error != nullptr) g_error_free(error);
        closeNativeSources();
        qWarning() << "CANOPY_NATIVE_HOST_EVENTS_UNAVAILABLE_FAIL_CLOSED";
        return false;
    }
    m_dbusSubscription = g_dbus_connection_signal_subscribe(
        m_bus, "org.freedesktop.DBus", "org.freedesktop.DBus",
        "NameOwnerChanged", "/org/freedesktop/DBus", nullptr,
        G_DBUS_SIGNAL_FLAGS_NONE,
        &NativeHostEventSource::onNameOwnerChanged, this, nullptr);
    if (m_dbusSubscription == 0) {
        closeNativeSources();
        qWarning() << "CANOPY_NATIVE_HOST_EVENTS_UNAVAILABLE_FAIL_CLOSED";
        return false;
    }
#endif

    m_installed = true;
    qInfo() << "CANOPY_NATIVE_HOST_EVENTS_WIRED: platform and bus signals only";
    return isConnected();
}

bool NativeHostEventSource::isConnected() const {
#if defined(CANOPY_HAVE_GIO) && !defined(Q_OS_WIN)
    const bool gioReady = m_appMonitor != nullptr && m_bus != nullptr
        && m_dbusSubscription != 0 && m_appMonitorHandler != 0;
#else
    const bool gioReady = true;  // GIO absent: only Qt platform signals exist.
#endif
    return m_installed && m_realPlatform && m_qtWired && gioReady;
}

bool NativeHostEventSource::connected() const { return isConnected(); }

QString NativeHostEventSource::source() const {
    return QStringLiteral("host-events-native");
}

QStringList NativeHostEventSource::allowedTopics() const {
    return {
        QString::fromLatin1(canopy_native_events::APP_CATALOG_TOPIC),
        QString::fromLatin1(canopy_native_events::WINDOW_TOPIC),
        QString::fromLatin1(canopy_native_events::SESSION_TOPIC),
        QString::fromLatin1(canopy_native_events::CAPABILITIES_TOPIC),
    };
}

bool NativeHostEventSource::post(canopy_native_events::Event event) {
    if (event.sequence <= 0) {
        if (m_wireSequence >= canopy_native_events::MAX_WIRE_SEQUENCE) {
            qWarning() << "CANOPY_NATIVE_HOST_EVENT_REJECTED_FAIL_CLOSED bound";
            return false;
        }
        event.sequence = ++m_wireSequence;
    }
    event.wire_sequence = event.sequence;
    std::string outcome;
    const bool accepted = m_gate.apply(event, &outcome);
    if (!accepted) {
        qWarning() << "CANOPY_NATIVE_HOST_EVENT_REJECTED_FAIL_CLOSED"
                   << QString::fromStdString(outcome);
        return false;
    }
    qInfo() << "CANOPY_NATIVE_HOST_EVENT_DELIVERED"
            << QString::fromStdString(event.topic)
            << QString::fromStdString(event.source);
    emit eventReady(QString::fromStdString(event.topic), toPayload(event.fields));
    return true;
}

QString NativeHostEventSource::stateToken(Qt::ApplicationState state) {
    switch (state) {
    case Qt::ApplicationActive: return QStringLiteral("active");
    case Qt::ApplicationInactive: return QStringLiteral("inactive");
    case Qt::ApplicationHidden: return QStringLiteral("hidden");
    case Qt::ApplicationSuspended: return QStringLiteral("suspended");
    }
    return QStringLiteral("unknown");
}

void NativeHostEventSource::onApplicationStateChanged(Qt::ApplicationState state) {
    if (!isConnected()) return;
    canopy_native_events::Event event;
    event.topic = canopy_native_events::SESSION_TOPIC;
    event.source = m_platformToken.toStdString();
    event.fields["state"] = std::string(stateToken(state).toUtf8().constData());
    post(event);
}

void NativeHostEventSource::onFocusWindowChanged(QWindow *window) {
    if (!isConnected() || m_app == nullptr) return;
    canopy_native_events::Event event;
    event.topic = canopy_native_events::WINDOW_TOPIC;
    event.source = m_platformToken.toStdString();
    const int screenCount = std::min<int>(
        64, static_cast<int>(QGuiApplication::screens().size()));
    event.fields["window_count"] =
        static_cast<std::int64_t>(window == nullptr ? 0 : std::max(1, screenCount));
    event.fields["state"] = std::string(
        window == nullptr ? "unfocused" : "focused");
    post(event);
}

#if defined(CANOPY_HAVE_GIO) && !defined(Q_OS_WIN)
void NativeHostEventSource::onAppInfoChanged(GAppInfoMonitor *, gpointer user_data) {
    auto *self = static_cast<NativeHostEventSource *>(user_data);
    if (self == nullptr || !self->isConnected()) return;
    GList *apps = g_app_info_get_all();
    std::int64_t count = 0;
    for (GList *node = apps; node != nullptr && count < 64; node = node->next) {
        if (node->data != nullptr) ++count;
    }
    if (apps != nullptr) g_list_free_full(apps, g_object_unref);
    canopy_native_events::Event event;
    event.topic = canopy_native_events::APP_CATALOG_TOPIC;
    event.source = canopy_native_events::SOURCE_GIO_APPINFO;
    event.fields["item_count"] = count;
    event.fields["available"] = true;
    self->post(event);
}

void NativeHostEventSource::onNameOwnerChanged(
        GDBusConnection *, const gchar *, const gchar *, const gchar *,
        const gchar *, GVariant *parameters, gpointer user_data) {
    auto *self = static_cast<NativeHostEventSource *>(user_data);
    if (self == nullptr || !self->isConnected() || parameters == nullptr) return;
    const gchar *name = nullptr;
    const gchar *oldOwner = nullptr;
    const gchar *newOwner = nullptr;
    g_variant_get(parameters, "(&s&s&s)", &name, &oldOwner, &newOwner);
    if (name == nullptr || std::string(name).rfind("org.canopy.", 0) != 0) return;
    if ((oldOwner == nullptr || *oldOwner == '\0')
            == (newOwner == nullptr || *newOwner == '\0')) {
        return;  // Not an owner transition.
    }
    if (self->m_dbusTransitions < 64) ++self->m_dbusTransitions;
    canopy_native_events::Event event;
    event.topic = canopy_native_events::APP_CATALOG_TOPIC;
    event.source = canopy_native_events::SOURCE_GDBUS_SESSION;
    event.fields["item_count"] = self->m_dbusTransitions;
    event.fields["available"] = (newOwner != nullptr && *newOwner != '\0');
    self->post(event);
}
#endif

bool NativeHostEventSource::refreshFromSignals() {
    const QString platform = QGuiApplication::platformName();
    const bool realPlatform = platform.contains(QStringLiteral("xcb"))
        || platform.contains(QStringLiteral("wayland"));
    if (!realPlatform) {
        qInfo() << "CANOPY_NATIVE_HOST_EVENTS_SOURCE_UNAVAILABLE" << platform;
        return false;
    }
    const QString token = platform.contains(QStringLiteral("wayland"))
        ? QString::fromLatin1(canopy_native_events::SOURCE_QT_WAYLAND)
        : QString::fromLatin1(canopy_native_events::SOURCE_QT_XCB);
    canopy_native_events::Event session;
    session.topic = canopy_native_events::SESSION_TOPIC;
    session.source = token.toStdString();
    session.fields["state"] = std::string(
        stateToken(QGuiApplication::applicationState()).toUtf8().constData());
    const bool sessionOk = post(session);
    canopy_native_events::Event window;
    window.topic = canopy_native_events::WINDOW_TOPIC;
    window.source = token.toStdString();
    const int screens = std::min<int>(
        64, static_cast<int>(QGuiApplication::screens().size()));
    window.fields["window_count"] = static_cast<std::int64_t>(screens);
    window.fields["state"] = std::string(
        QGuiApplication::focusWindow() == nullptr ? "unfocused" : "focused");
    const bool windowOk = post(window);
    m_directSnapshot = sessionOk || windowOk;
    return sessionOk && windowOk;
}

QVariantList NativeHostEventSource::snapshot() const {
    QVariantList rows;
    if (!isConnected() && !m_directSnapshot) return rows;
    for (auto it = m_gate.records().rbegin(); it != m_gate.records().rend(); ++it) {
        QVariantMap row;
        row.insert(QStringLiteral("version"), it->version);
        row.insert(QStringLiteral("topic"), QString::fromStdString(it->topic));
        row.insert(QStringLiteral("sequence"), static_cast<qlonglong>(it->sequence));
        row.insert(QStringLiteral("wire_sequence"),
                   static_cast<qlonglong>(it->wire_sequence));
        row.insert(QStringLiteral("source"), QString::fromStdString(it->source));
        row.insert(QStringLiteral("fields"), toPayload(it->fields));
        rows.append(row);
    }
    return rows;
}

QString NativeHostEventSource::json() const {
    QVariantMap out;
    out.insert(QStringLiteral("connected"), isConnected());
    out.insert(QStringLiteral("source"), source());
    out.insert(QStringLiteral("allowed_topics"), allowedTopics());
    out.insert(QStringLiteral("accepted"), static_cast<qlonglong>(m_gate.accepted()));
    out.insert(QStringLiteral("rejected"), static_cast<qlonglong>(m_gate.rejected()));
    out.insert(QStringLiteral("records"), snapshot());
    return QString::fromUtf8(
        QJsonDocument(QJsonObject::fromVariantMap(out)).toJson(QJsonDocument::Compact));
}

int NativeHostEventSource::selfTest() {
    using namespace canopy_native_events;
    int failures = 0;
    Gate unavailable(false);
    std::string outcome;
    Event sourceFailure;
    sourceFailure.topic = WINDOW_TOPIC;
    sourceFailure.sequence = 1;
    sourceFailure.source = SOURCE_QT_XCB;
    sourceFailure.fields["window_count"] = std::int64_t(1);
    if (unavailable.apply(sourceFailure, &outcome)
            || outcome != OUTCOME_SOURCE_UNAVAILABLE
            || !unavailable.records().empty()) {
        ++failures;
        qCritical() << "CANOPY_NATIVE_HOST_EVENTS_SELFTEST_FAIL source-failure";
    }
    Gate gate(true);
    Event first = sourceFailure;
    if (!gate.apply(first, &outcome) || outcome != OUTCOME_ACCEPTED) ++failures;
    Event replay = sourceFailure;
    replay.sequence = 1;
    replay.fields["window_count"] = std::int64_t(9);
    if (gate.apply(replay, &outcome) || outcome != OUTCOME_REPLAYED) ++failures;
    Event duplicate;
    duplicate.topic = WINDOW_TOPIC;
    duplicate.sequence = 2;
    duplicate.source = SOURCE_QT_WAYLAND;
    duplicate.fields["window_count"] = std::int64_t(1);
    if (gate.apply(duplicate, &outcome) || outcome != OUTCOME_DUPLICATE) ++failures;
    Event control;
    control.topic = CAPABILITIES_TOPIC;
    control.sequence = 3;
    control.source = SOURCE_QT_XCB;
    control.fields["status"] = std::string("CAPABILITY_REPORT");
    control.fields["network_connected"] = false;
    if (!gate.apply(control, &outcome) || outcome != OUTCOME_ACCEPTED) ++failures;
    Event hostile;
    hostile.topic = CAPABILITIES_TOPIC;
    hostile.sequence = 4;
    hostile.source = SOURCE_QT_XCB;
    hostile.fields["password"] = std::string("SECRET-do-not-commit");
    if (gate.apply(hostile, &outcome) || outcome != OUTCOME_REJECTED) ++failures;
    if (gate.records().size() != 2 || gate.accepted() != 2
            || gate.rejected() != 3) {
        ++failures;
    }
    if (failures != 0) {
        qCritical() << "CANOPY_NATIVE_HOST_EVENTS_SELFTEST_FAIL";
        return 1;
    }
    qInfo() << "CANOPY_NATIVE_HOST_EVENTS_SELFTEST_PASS: gate only, no delivery claim";
    return 0;
}
