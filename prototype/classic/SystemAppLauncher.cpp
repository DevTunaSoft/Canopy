// GIO headers must be parsed BEFORE Qt defines its "signals" macro.
// GLib's GDBus structs legitimately contain a member called "signals".
// Without the gio-unix-2.0 dev package the launcher compiles as a disabled
// fallback: every request is refused, so no native app code can run.
#ifdef CANOPY_HAVE_GIO
#include <gio/gdesktopappinfo.h>
#include <gio/gio.h>
#endif

#include "SystemAppLauncher.h"
#include "LaunchObservation.h"
#include "SafeUriOpen.h"

#include <QHash>
#include <QDebug>

#ifdef CANOPY_HAVE_GIO
namespace {

// GIO returns a NUL-terminated string or NULL; never expose either to a log.
QString utf8OrEmpty(const char *text)
{
    return text ? QString::fromUtf8(text) : QString();
}

}  // namespace
#endif

SystemAppLauncher::SystemAppLauncher(bool enabled, QObject *parent)
    : QObject(parent), m_enabled(enabled) {}

QStringList SystemAppLauncher::candidatesFor(const QString &dockName) {
    // Exact dock labels only: no arbitrary desktop IDs, paths, commands,
    // arguments, URLs or free-form user input are accepted at this boundary.
    static const QHash<QString, QStringList> candidates = {
        {QStringLiteral("Browser"), {
            QStringLiteral("firefox.desktop"),
            QStringLiteral("org.mozilla.firefox.desktop"),
            QStringLiteral("chromium.desktop"),
            QStringLiteral("google-chrome.desktop"),
            QStringLiteral("org.gnome.Epiphany.desktop")}},
        {QStringLiteral("Mail"), {
            QStringLiteral("thunderbird.desktop"),
            QStringLiteral("org.mozilla.Thunderbird.desktop"),
            QStringLiteral("org.gnome.Evolution.desktop")}},
        {QStringLiteral("Files"), {
            QStringLiteral("nemo.desktop"),
            QStringLiteral("org.gnome.Nautilus.desktop"),
            QStringLiteral("thunar.desktop")}},
        {QStringLiteral("Calendar"), {
            QStringLiteral("org.gnome.Calendar.desktop"),
            QStringLiteral("org.gnome.Evolution.desktop")}},
        {QStringLiteral("Photos"), {
            QStringLiteral("pix.desktop"),
            QStringLiteral("org.gnome.Loupe.desktop"),
            QStringLiteral("gthumb.desktop")}},
        {QStringLiteral("Music"), {
            QStringLiteral("rhythmbox.desktop"),
            QStringLiteral("org.gnome.Rhythmbox3.desktop"),
            QStringLiteral("org.gnome.Lollypop.desktop")}},
        {QStringLiteral("Terminal"), {
            QStringLiteral("gnome-terminal.desktop"),
            QStringLiteral("org.gnome.Terminal.desktop"),
            QStringLiteral("mate-terminal.desktop"),
            QStringLiteral("xfce4-terminal.desktop"),
            QStringLiteral("org.kde.konsole.desktop"),
            QStringLiteral("konsole.desktop")}},
        {QStringLiteral("Settings"), {
            QStringLiteral("cinnamon-settings.desktop"),
            QStringLiteral("org.gnome.Settings.desktop"),
            QStringLiteral("xfce4-settings-manager.desktop")}},
    };
    return candidates.value(dockName);
}

bool SystemAppLauncher::canLaunch(const QString &dockName) const {
#ifdef CANOPY_HAVE_GIO
    if (!m_enabled)
        return false;
    const QStringList choices = candidatesFor(dockName);
    for (const QString &id : choices) {
        const QByteArray utf8 = id.toUtf8();
        GDesktopAppInfo *info = g_desktop_app_info_new(utf8.constData());
        if (!info)
            continue;
        const bool available = g_app_info_should_show(G_APP_INFO(info));
        g_object_unref(info);
        if (available)
            return true;
    }
    return false;
#else
    Q_UNUSED(dockName);
    return false;
#endif
}

LaunchOutcome SystemAppLauncher::launchOutcome(const QString &dockName) const {
#ifdef CANOPY_HAVE_GIO
    if (!m_enabled)
        return LaunchOutcome::refusal(QStringLiteral("disabled"));
    const QStringList choices = candidatesFor(dockName);
    if (choices.isEmpty()) {
        qWarning() << "CANOPY_APP_LAUNCH_REJECTED: unknown dock action";
        return LaunchOutcome::refusal(QStringLiteral("unknown_action"));
    }
    for (const QString &id : choices) {
        const QByteArray utf8 = id.toUtf8();
        GDesktopAppInfo *info = g_desktop_app_info_new(utf8.constData());
        if (!info)
            continue;
        if (!g_app_info_should_show(G_APP_INFO(info))) {
            g_object_unref(info);
            continue;
        }
        // Resolve the program name from the SAME entry that is about to be
        // launched, before the request: the observation must watch the program
        // GIO was asked for, never a guess made afterwards. Both reads are
        // hoisted so their order is fixed (argument evaluation order is not
        // specified). An entry with no Exec falls back to its own desktop id;
        // one with neither yields nothing to watch, which the outcome then
        // reports as `requested`.
        const QString executablePath =
            utf8OrEmpty(g_app_info_get_executable(G_APP_INFO(info)));
        const QString desktopId =
            utf8OrEmpty(g_app_info_get_id(G_APP_INFO(info)));
        const QString program =
            LaunchObservation::processNameFor(executablePath, desktopId);
        GError *error = nullptr;
        const qint64 requestClock = LaunchObservation::startClockNow();
        const gboolean started = g_app_info_launch(
            G_APP_INFO(info), nullptr, nullptr, &error);
        if (error)
            g_error_free(error);  // Do not expose paths or command lines in logs.
        g_object_unref(info);
        if (started) {
            // The GIO launcher returned TRUE because the request was
            // ACCEPTED, not because a process or a window exists: with no
            // DBUS_SESSION_BUS_ADDRESS the hand-off reaches nothing and the
            // call still returns TRUE (measured on the guest at 4eaf1fba).
            // The token stays exactly `CANOPY_APP_LAUNCH_REQUESTED` so the
            // fake-GIO fixture keeps its spelling.
            qInfo() << "CANOPY_APP_LAUNCH_REQUESTED:" << dockName;
            if (program.isEmpty()) {
                // Nothing to watch. Say only that the request was made:
                // claiming a failure here would fire on a launch that may
                // well have opened, which is the same lie in the other
                // direction as the old `launched`.
                qWarning() << "CANOPY_APP_LAUNCH_UNOBSERVABLE:" << dockName;
                return LaunchOutcome::requestOnly();
            }
            // One held breath, one process-table scan: a matching live
            // process whose start time is after the request is the only
            // evidence this route can have. See LaunchOutcome::Started for
            // what that still does not prove.
            const qint64 observedPid = LaunchObservation::observeStart(
                program, requestClock);
            if (observedPid <= 0) {
                qWarning() << "CANOPY_APP_LAUNCH_UNVERIFIED:" << dockName
                           << program;
                return LaunchOutcome::acceptedUnverified();
            }
            qInfo() << "CANOPY_APP_LAUNCH_OBSERVED:" << dockName << program
                    << observedPid;
            return LaunchOutcome::observedStart(observedPid);
        }
        // Don't automatically launch a different app if a present entry failed.
        qWarning() << "CANOPY_APP_LAUNCH_FAILED:" << dockName;
        return LaunchOutcome::refusal(QStringLiteral("failed"));
    }
    qWarning() << "CANOPY_APP_LAUNCH_UNAVAILABLE:" << dockName;
    return LaunchOutcome::refusal(QStringLiteral("unavailable"));
#else
    Q_UNUSED(dockName);
    // GIO is compiled out: this build can start nothing, so it says so.
    return LaunchOutcome::refusal(QStringLiteral("disabled"));
#endif
}

bool SystemAppLauncher::launch(const QString &dockName) const {
    // The frozen QML surfaces ask one question and it is answered exactly:
    // did the request leave this process. It is never a window claim.
    return launchOutcome(dockName).accepted();
}

bool SystemAppLauncher::launchUri(const QString &dockName, const QString &uri) const {
#ifdef CANOPY_HAVE_GIO
    if (!m_enabled)
        return false;
    // Gate first: refusals log only the stable reason code, never the URI text.
    const SafeUriOpen::Decision decision = SafeUriOpen::validate(uri);
    if (!decision.allowed) {
        qWarning() << "CANOPY_URI_OPEN_REJECTED:" << decision.reason;
        return false;
    }
    const QStringList choices = candidatesFor(dockName);
    if (choices.isEmpty()) {
        qWarning() << "CANOPY_APP_LAUNCH_REJECTED: unknown dock action";
        return false;
    }
    for (const QString &id : choices) {
        const QByteArray appId = id.toUtf8();
        GDesktopAppInfo *info = g_desktop_app_info_new(appId.constData());
        if (!info)
            continue;
        if (!g_app_info_should_show(G_APP_INFO(info))) {
            g_object_unref(info);
            continue;
        }
        // One-element URI list: GIO receives the validated string as data, not
        // as a command line, so nothing is shell-interpreted.
        const QByteArray target = decision.normalized.toUtf8();
        GList *uris = g_list_append(nullptr, g_strdup(target.constData()));
        GError *error = nullptr;
        const gboolean started = g_app_info_launch_uris(
            G_APP_INFO(info), uris, nullptr, &error);
        g_list_free_full(uris, g_free);
        if (error)
            g_error_free(error);  // Do not expose paths, URIs or command lines.
        g_object_unref(info);
        if (started) {
            qInfo() << "CANOPY_URI_OPEN_REQUESTED:" << dockName << decision.scheme;
            return true;
        }
        // Same policy as launch(): never fall through to a different app.
        qWarning() << "CANOPY_URI_OPEN_FAILED:" << dockName;
        return false;
    }
    qWarning() << "CANOPY_APP_LAUNCH_UNAVAILABLE:" << dockName;
    return false;
#else
    Q_UNUSED(dockName);
    Q_UNUSED(uri);
    return false;
#endif
}
