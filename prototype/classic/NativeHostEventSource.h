#ifndef CANOPY_NATIVE_HOST_EVENT_SOURCE_H
#define CANOPY_NATIVE_HOST_EVENT_SOURCE_H

// Compiled Classic boundary for OS-sourced host events. The class observes
// only signals already delivered by the platform/GIO/GDBus event dispatch;
// it owns no timer, thread, poll loop, second main loop or unbounded queue.
// Without --native-host-events it is inert and reports connected() == false.

#include <QObject>
#include <QString>
#include <QStringList>
#include <QVariantList>
#include <QVariantMap>

#include "NativeHostEventContract.h"

class QGuiApplication;
class QWindow;

#if defined(CANOPY_HAVE_GIO) && !defined(Q_OS_WIN)
// Qt defines `signals` as `public`; GLib's GDBus introspection headers have a
// real member named `signals`. Scope the macro out only for that include so
// both Q_OBJECT sections and GIO declarations compile in either include order.
#pragma push_macro("signals")
#undef signals
#include <gio/gio.h>
#pragma pop_macro("signals")
#endif

class NativeHostEventSource final : public QObject {
    Q_OBJECT
public:
    explicit NativeHostEventSource(QObject *parent = nullptr);
    ~NativeHostEventSource() override;

    bool install(QGuiApplication *app);
    bool isConnected() const;

    Q_INVOKABLE bool connected() const;
    Q_INVOKABLE QString source() const;
    Q_INVOKABLE QStringList allowedTopics() const;
    Q_INVOKABLE QVariantList snapshot() const;
    Q_INVOKABLE QString json() const;

    // One-shot direct observation for a trusted read-only adapter command.
    // No loop: the process exits after one bounded snapshot.
    bool refreshFromSignals();

    static int selfTest();

signals:
    void eventReady(const QString &topic, const QVariantMap &payload);

private slots:
    void onApplicationStateChanged(Qt::ApplicationState state);
    void onFocusWindowChanged(QWindow *window);

private:
    bool post(canopy_native_events::Event event);
    void closeNativeSources();
    static QString stateToken(Qt::ApplicationState state);

#if defined(CANOPY_HAVE_GIO) && !defined(Q_OS_WIN)
    static void onAppInfoChanged(GAppInfoMonitor *monitor, gpointer user_data);
    static void onNameOwnerChanged(GDBusConnection *connection,
                                   const gchar *sender, const gchar *object_path,
                                   const gchar *interface_name,
                                   const gchar *signal_name, GVariant *parameters,
                                   gpointer user_data);
#endif

    canopy_native_events::Gate m_gate;
    QGuiApplication *m_app = nullptr;
    QString m_platformToken;
    bool m_installed = false;
    bool m_realPlatform = false;
    bool m_qtWired = false;
    bool m_directSnapshot = false;
    std::int64_t m_wireSequence = 0;
    std::int64_t m_dbusTransitions = 0;

#if defined(CANOPY_HAVE_GIO) && !defined(Q_OS_WIN)
    GAppInfoMonitor *m_appMonitor = nullptr;
    gulong m_appMonitorHandler = 0;
    GDBusConnection *m_bus = nullptr;
    guint m_dbusSubscription = 0;
#endif
};

#endif  // CANOPY_NATIVE_HOST_EVENT_SOURCE_H
