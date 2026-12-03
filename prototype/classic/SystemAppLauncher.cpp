// GIO headers must be parsed BEFORE Qt defines its "signals" macro.
// GLib's GDBus structs legitimately contain a member called "signals".
// Without the gio-unix-2.0 dev package the launcher compiles as a disabled
// fallback: every request is refused, so no native app code can run.
#ifdef CANOPY_HAVE_GIO
#include <gio/gdesktopappinfo.h>
#include <gio/gio.h>
#endif

#include "SystemAppLauncher.h"
#include "SafeUriOpen.h"

#include <QDebug>
#include <QDir>
#include <QFileInfo>
#include <QHash>
#include <QProcess>

namespace {

// Fixed standard locations, consulted only when PATH is unusable. Never the
// process working directory: a relative or empty PATH entry is skipped so a
// stray "./konsole" in the current folder can never be picked up. Same table
// as FileManagerBackend, deliberately duplicated rather than shared so the
// filesystem walk stays reviewable per call site.
const char *const kFallbackDirectories[] = {
    "/usr/local/bin", "/usr/bin", "/bin", "/usr/games",
};

QString joinNames(const QStringList &names)
{
    return names.join(QLatin1String(", "));
}

}  // namespace

SystemAppLauncher::SystemAppLauncher(bool enabled, QObject *parent)
    : QObject(parent), m_enabled(enabled) {}

// Explicit, ordered terminal probe. Plasma 6's default terminal comes first,
// then the terminals a desktop user would expect, ending with the Debian
// alternatives symlink. Only these fixed names are ever resolved; the table is
// not reachable from QML, a dock label or any caller text.
QStringList SystemAppLauncher::orderedTerminalPrograms()
{
    return {
        QStringLiteral("konsole"),
        QStringLiteral("gnome-terminal"),
        QStringLiteral("kgx"),
        QStringLiteral("xfce4-terminal"),
        QStringLiteral("mate-terminal"),
        QStringLiteral("lxterminal"),
        QStringLiteral("tilix"),
        QStringLiteral("kitty"),
        QStringLiteral("alacritty"),
        QStringLiteral("terminology"),
        QStringLiteral("xterm"),
        QStringLiteral("x-terminal-emulator"),
    };
}

QStringList SystemAppLauncher::searchDirectories()
{
    QStringList directories;
    const QString raw = qEnvironmentVariable("PATH");
    const auto entries = raw.split(QDir::listSeparator(), Qt::SkipEmptyParts);
    for (const QString &entry : entries) {
        const QString trimmed = entry.trimmed();
        // Relative, empty and unreadable entries are not searched at all.
        if (trimmed.isEmpty() || !QDir::isAbsolutePath(trimmed))
            continue;
        const QString canonical = QDir(trimmed).canonicalPath();
        if (canonical.isEmpty() || directories.contains(canonical))
            continue;
        directories.append(canonical);
    }
    if (directories.isEmpty()) {
        for (const char *directory : kFallbackDirectories) {
            const QString candidate = QString::fromLatin1(directory);
            if (QDir(candidate).exists())
                directories.append(candidate);
        }
    }
    return directories;
}

QStringList SystemAppLauncher::fileNamesFor(const QString &program)
{
    QStringList names{program};
#ifdef Q_OS_WIN
    // The probe is deployed on Linux; the native suffixes keep the same
    // contract testable on a Windows build host.
    for (const char *suffix : {".exe", ".bat", ".cmd", ".com"})
        names.append(program + QLatin1String(suffix));
#endif
    return names;
}

QString SystemAppLauncher::resolveTerminal(const QStringList &directories,
                                           const QString &program,
                                           bool *presentButNotExecutable)
{
    for (const QString &directory : directories) {
        for (const QString &name : fileNamesFor(program)) {
            const QString path = directory + QLatin1Char('/') + name;
            const QFileInfo info(path);
            if (!info.exists() || info.isDir())
                continue;
            if (info.isFile() && info.isExecutable()) {
                const QString canonical = info.canonicalFilePath();
                if (canonical.isEmpty())
                    continue;
                return canonical;
            }
            // A matching name that cannot be executed is reported, never used.
            if (presentButNotExecutable)
                *presentButNotExecutable = true;
        }
    }
    return QString();
}

QString SystemAppLauncher::resolvedTerminalPath(bool *presentButNotExecutable)
{
    const QStringList directories = searchDirectories();
    for (const QString &program : orderedTerminalPrograms()) {
        const QString resolved = resolveTerminal(directories, program,
                                                 presentButNotExecutable);
        if (!resolved.isEmpty())
            return resolved;
    }
    return QString();
}

QStringList SystemAppLauncher::probedTerminalNames() const
{
    return orderedTerminalPrograms();
}

bool SystemAppLauncher::terminalAvailable() const
{
    if (!m_enabled)
        return false;
    return !resolvedTerminalPath(nullptr).isEmpty();
}

QString SystemAppLauncher::terminalLabel() const
{
    if (!m_enabled)
        return QString();
    return QFileInfo(resolvedTerminalPath(nullptr)).fileName();
}

QString SystemAppLauncher::terminalReason() const
{
    if (!m_enabled) {
        return QStringLiteral(
            "Terminal launching is disabled; restart with --enable-system-apps");
    }
    const QString resolved = resolvedTerminalPath(nullptr);
    if (!resolved.isEmpty())
        return QStringLiteral("Terminal backend ready: %1")
                .arg(QFileInfo(resolved).fileName());
    QString reason = QStringLiteral(
        "No terminal program found; probed %1 on PATH")
        .arg(joinNames(orderedTerminalPrograms()));
    // Name-level miss only; the directory it was seen in is never shown.
    bool presentButNotExecutable = false;
    resolvedTerminalPath(&presentButNotExecutable);
    if (presentButNotExecutable) {
        reason += QStringLiteral(
            "; a matching terminal name is present but not executable");
    }
    return reason;
}

bool SystemAppLauncher::launchTerminal() const
{
    if (!m_enabled) {
        qWarning() << "CANOPY_TERMINAL_DISABLED";
        return false;
    }
    const QString program = resolvedTerminalPath(nullptr);
    if (program.isEmpty()) {
        qWarning() << "CANOPY_TERMINAL_UNAVAILABLE:" << terminalReason();
        return false;
    }
    // Absolute resolved program, empty argv, no shell: the terminal opens in
    // the directory the host already runs in and takes no caller text at all.
    const bool started = QProcess::startDetached(program, QStringList());
    if (!started) {
        qWarning() << "CANOPY_TERMINAL_LAUNCH_FAILED";
        return false;
    }
    qInfo() << "CANOPY_TERMINAL_LAUNCH_REQUESTED" << QFileInfo(program).fileName();
    return true;
}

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

bool SystemAppLauncher::launch(const QString &dockName) const {
    // Terminal is the one intent with a second, binary-level backend. The GIO
    // desktop entry stays authoritative when it resolves and starts; when it
    // does not, the ordered terminal probe below decides. No other app ever
    // falls through to a different launcher.
    const bool terminal = dockName == QStringLiteral("Terminal");
#ifdef CANOPY_HAVE_GIO
    if (!m_enabled)
        return false;
    const QStringList choices = candidatesFor(dockName);
    if (choices.isEmpty()) {
        qWarning() << "CANOPY_APP_LAUNCH_REJECTED: unknown dock action";
        return false;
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
        GError *error = nullptr;
        const gboolean started = g_app_info_launch(
            G_APP_INFO(info), nullptr, nullptr, &error);
        if (error)
            g_error_free(error);  // Do not expose paths or command lines in logs.
        g_object_unref(info);
        if (started) {
            qInfo() << "CANOPY_APP_LAUNCH_REQUESTED:" << dockName;
            return true;
        }
        // Don't automatically launch a different app if a present entry failed.
        // Terminal only: a present entry that cannot start is exactly the case
        // the binary probe exists for, so it falls through instead of ending.
        qWarning() << "CANOPY_APP_LAUNCH_FAILED:" << dockName;
        if (terminal)
            break;
        return false;
    }
    if (terminal && launchTerminal()) {
        qInfo() << "CANOPY_APP_LAUNCH_REQUESTED:" << dockName;
        return true;
    }
    qWarning() << "CANOPY_APP_LAUNCH_UNAVAILABLE:" << dockName;
    return false;
#else
    if (terminal)
        return launchTerminal();
    Q_UNUSED(dockName);
    return false;
#endif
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
