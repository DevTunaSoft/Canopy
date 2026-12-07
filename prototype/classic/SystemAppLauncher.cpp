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
#ifdef CANOPY_RUST_LAUNCH
// The opt-in build reads the allowlist from rust/canopy-launch. Only the
// table call crosses this boundary: the decision, the GIO lookup and the
// refusal text stay in this file, so CANOPY_RUST_LAUNCH cannot change what a
// refusal means, only where the closed vocabulary comes from.
#include "canopy_launch.h"
#endif

#include <QHash>
#include <QDebug>
#include <QFileInfo>
#include <QStringList>

#ifdef CANOPY_HAVE_GIO
namespace {

// Every directory XDG says a desktop id may live in, in the order the spec and
// the desktop database search them: $XDG_DATA_HOME/applications first, then
// each $XDG_DATA_DIRS/applications. GLib owns the defaults and the environment
// overrides, and a distro adds its snap/flatpak exports to XDG_DATA_DIRS, so
// this is the list the database was built from rather than a second guess at it.
QStringList desktopEntryDirectories() {
    QStringList directories;
    if (const char *home = g_get_user_data_dir())
        directories << QString::fromLocal8Bit(home)
                           + QStringLiteral("/applications");
    for (const char *const *directory = g_get_system_data_dirs();
         directory && *directory; ++directory)
        directories << QString::fromLocal8Bit(*directory)
                           + QStringLiteral("/applications");
    return directories;
}

// The ordered names in $XDG_CURRENT_DESKTOP. OnlyShowIn/NotShowIn are matched
// against them one at a time, first match wins, exactly as the pure policy in
// canopy_features/launcher/desktop_entry_visibility.py does (and that module's
// tests are the statement of the rule).
QStringList currentDesktops() {
    QStringList desktops;
    const QString current =
        QString::fromLocal8Bit(qgetenv("XDG_CURRENT_DESKTOP"));
    const QStringList names = current.split(QLatin1Char(':'));
    for (const QString &name : names) {
        const QString trimmed = name.trimmed();
        if (!trimmed.isEmpty())
            desktops << trimmed;
    }
    return desktops;
}

// A Desktop Entry boolean as GKeyFile parses it: true/false/1/0, with a
// malformed value refused rather than guessed. A malformed key may not turn a
// present entry into an absent one, so it answers "not true".
bool desktopEntryBoolean(GKeyFile *file, const char *key) {
    GError *error = nullptr;
    const gboolean value =
        g_key_file_get_boolean(file, "Desktop Entry", key, &error);
    if (error) {
        g_error_free(error);
        return false;
    }
    return value != FALSE;
}

// The `;`-separated entries of a Desktop Entry string list.
QStringList desktopEntryList(GKeyFile *file, const char *key) {
    GError *error = nullptr;
    gsize length = 0;
    gchar **values =
        g_key_file_get_string_list(file, "Desktop Entry", key, &length, &error);
    if (error) {
        g_error_free(error);
        return {};
    }
    QStringList list;
    for (gsize index = 0; values && index < length; ++index)
        list << QString::fromUtf8(values[index]).trimmed();
    if (values)
        g_strfreev(values);
    return list;
}

// True when the entry's OnlyShowIn/NotShowIn keys exclude this session. An
// absent key restricts nothing; a present but empty OnlyShowIn admits nobody.
// For one desktop name an OnlyShowIn match beats a NotShowIn match.
bool desktopEntryExcludedBySession(GKeyFile *file) {
    const bool hasOnlyShowIn =
        g_key_file_has_key(file, "Desktop Entry", "OnlyShowIn", nullptr);
    const bool hasNotShowIn =
        g_key_file_has_key(file, "Desktop Entry", "NotShowIn", nullptr);
    if (!hasOnlyShowIn && !hasNotShowIn)
        return false;
    const QStringList onlyShowIn = desktopEntryList(file, "OnlyShowIn");
    const QStringList notShowIn = desktopEntryList(file, "NotShowIn");
    for (const QString &desktop : currentDesktops()) {
        if (hasOnlyShowIn && onlyShowIn.contains(desktop))
            return false;
        if (hasNotShowIn && notShowIn.contains(desktop))
            return true;
    }
    return hasOnlyShowIn;
}

}  // namespace
#endif

SystemAppLauncher::SystemAppLauncher(bool enabled, QObject *parent)
    : QObject(parent), m_enabled(enabled) {}


QStringList SystemAppLauncher::candidatesFor(const QString &dockName) {
#ifdef CANOPY_RUST_LAUNCH
    // CANOPY_RUST_LAUNCH=ON: the table is rust/canopy-launch's, read through
    // the crate's C face, and the literal below is not compiled. The two are
    // held identical by tests/test_rust_launch_table_parity.py and
    // rust/canopy-launch/tests/parity.rs, so turning the option on cannot
    // change which ids a tile may start - only which file declares them.
    //
    // 1024 bytes is measured, not guessed: the longest row today (Browser,
    // seven ids) needs 159 including separators. The Rust side answers -1
    // rather than truncate, and the parity test pins the constant, so a row
    // that outgrew this buffer would fail the build's tests before it could
    // make every tile refuse.
    char table[1024];
    const int count = canopy_launch_candidates(
        dockName.toUtf8().constData(), table, sizeof table);
    // -1 is "no answer", never "no ids" (unknown labels return 0 and an empty
    // string), so a failure here refuses instead of launching a partial row.
    if (count < 0)
        return {};
    const QStringList ids = QString::fromUtf8(table).split(
        QLatin1Char('\n'), Qt::SkipEmptyParts);
    // The count is the table's own row length. A mismatch means the boundary
    // lost or invented an id; refuse rather than start half of one.
    if (ids.size() != count)
        return {};
    return ids;
#else
    // Exact dock labels only: no arbitrary desktop IDs, paths, commands,
    // arguments, URLs or free-form user input are accepted at this boundary.
    static const QHash<QString, QStringList> candidates = {
        {QStringLiteral("Browser"), {
            QStringLiteral("firefox.desktop"),
            QStringLiteral("org.mozilla.firefox.desktop"),
            // Ubuntu and Kubuntu ship the browser as a snap, and snapd names
            // its desktop file <snap>_<app>.desktop. Without these two ids a
            // stock Kubuntu guest has a browser and the allowlist cannot see
            // it, which is a fact about the list, not about the machine.
            QStringLiteral("firefox_firefox.desktop"),
            QStringLiteral("chromium.desktop"),
            QStringLiteral("chromium_chromium.desktop"),
            QStringLiteral("google-chrome.desktop"),
            QStringLiteral("org.gnome.Epiphany.desktop")}},
        {QStringLiteral("Mail"), {
            QStringLiteral("thunderbird.desktop"),
            // Thunderbird is a snap on Ubuntu/Kubuntu too, and snapd names the
            // desktop file <snap>_<app>.desktop. Without this id a stock guest
            // has Mail and the allowlist cannot see it -- the same fact about
            // the list, not about the machine, that #1141 fixed for Browser.
            //
            // Kubuntu and Ubuntu ship Thunderbird as a snap, and snapd names
            // its desktop file <snap>_<app>.desktop in /var/lib/snapd/desktop.
            // The click round found exactly this: the tile refused with
            // "Mail could not be launched" while `gio launch` of this id opened
            // Thunderbird in the same session. That was a fact about the list,
            // not about the machine.
            QStringLiteral("thunderbird_thunderbird.desktop"),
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
            QStringLiteral("gthumb.desktop"),
            // KDE ships Gwenview on the Plasma 6 guest this dock runs on, and
            // the click round found /usr/bin/gwenview while the tile said
            // Photos "is not installed". KF6 names the entry org.kde.*; the
            // bare id is the older KDE4-era name.
            QStringLiteral("org.kde.gwenview.desktop"),
            QStringLiteral("gwenview.desktop")}},
        {QStringLiteral("Music"), {
            QStringLiteral("rhythmbox.desktop"),
            QStringLiteral("org.gnome.Rhythmbox3.desktop"),
            QStringLiteral("org.gnome.Lollypop.desktop"),
            // KDE ships Elisa on the Plasma 6 guest this dock runs on. The
            // click round measured `org.kde.elisa.desktop` as the session's
            // own default handler for audio/mpeg, with /usr/bin/elisa
            // present and `gio launch` opening it - while the tile said
            // "Music could not be launched" because this list named two
            // players that guest does not have. KF6 names the entry
            // org.kde.*; the bare id is the older KDE4-era name.
            //
            // The list stays a list on purpose: it is the closed vocabulary
            // of programs the tile may start, so a hostile label can never
            // reach GIO with an id of its choosing. Every addition here is a
            // fact measured on a distro this shell ships to, not a guess.
            QStringLiteral("org.kde.elisa.desktop"),
            QStringLiteral("elisa.desktop")}},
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
#endif
}

bool SystemAppLauncher::canLaunch(const QString &dockName) const {
    // One truth: the boolean IS the enum. A refusal card can therefore never
    // say "not installed" for a tile this method reports as launchable, and
    // the QML gate and the card cannot drift apart.
    return refusalFor(dockName) == Refusal::None;
}

SystemAppLauncher::Presence SystemAppLauncher::presenceFor(
        const QString &desktopId) {
#ifdef CANOPY_HAVE_GIO
    // 1. Where the file would be. A desktop id that has no file in any XDG
    //    data directory is the one and only absence: g_desktop_app_info_new()
    //    returning NULL is NOT that fact, because it also returns NULL for
    //    every Hidden=true entry (gio/gdesktopappinfo.c, "if
    //    (g_desktop_app_info_get_is_hidden (appinfo)) { ... appinfo = NULL; }").
    QString path;
    const QStringList directories = desktopEntryDirectories();
    for (const QString &directory : directories) {
        const QString candidate =
            directory + QLatin1Char('/') + desktopId;
        if (QFileInfo(candidate).isFile()) {
            path = candidate;
            break;
        }
    }
    if (path.isEmpty())
        return Presence::Absent;

    // 2. What the entry itself says. This is the only reader that can answer
    //    Hidden: GIO has already discarded the object by the time it could be
    //    asked. A file that exists but cannot be parsed is present and not
    //    shown, which is Hidden and never absence - the file is right there.
    GKeyFile *file = g_key_file_new();
    GError *error = nullptr;
    const gboolean loaded = g_key_file_load_from_file(
        file, path.toUtf8().constData(), G_KEY_FILE_NONE, &error);
    if (error)
        g_error_free(error);
    const bool hidden = !loaded
        || desktopEntryBoolean(file, "Hidden")
        || desktopEntryBoolean(file, "NoDisplay")
        || desktopEntryExcludedBySession(file);
    g_key_file_free(file);
    if (hidden)
        return Presence::Hidden;

    // 3. GIO is the launch authority, so a file that says "show me" is not
    //    enough on its own: if GIO cannot materialise the entry (a malformed
    //    Exec, a Type that is not Application) the session cannot start it.
    //    The program is present either way, so this is Hidden, never Absent.
    GDesktopAppInfo *info =
        g_desktop_app_info_new(desktopId.toUtf8().constData());
    if (!info)
        return Presence::Hidden;
    const bool available = g_app_info_should_show(G_APP_INFO(info));
    g_object_unref(info);
    return available ? Presence::Visible : Presence::Hidden;
#else
    Q_UNUSED(desktopId);
    // Without GIO this build cannot see any desktop entry, so there is no
    // presence fact to report. refusalFor() answers Unsupported before it
    // could ask.
    return Presence::Absent;
#endif
}

SystemAppLauncher::Refusal SystemAppLauncher::refusalFor(
        const QString &dockName) const {
#ifdef CANOPY_HAVE_GIO
    const QStringList choices = candidatesFor(dockName);
    // A label the table does not name has no entry that could ever match.
    if (choices.isEmpty())
        return Refusal::NotInstalled;
    // Opt-in first, before the database is consulted: a disabled launcher
    // makes no GIO call at all, and its reason is "disabled" whatever happens
    // to be installed. Probing here would also make the answer depend on the
    // machine, which is exactly what this enum exists to avoid.
    if (!m_enabled)
        return Refusal::Disabled;
    // Two different facts share this loop. An id with no desktop file at all is
    // absence; an id whose file exists but that this session does not show is
    // presence the session is excluding (Hidden, NoDisplay, an OnlyShowIn that
    // excludes this desktop, or an entry GIO will not materialise). Saying "not
    // installed" for the second one is a false claim about the machine, so the
    // loop remembers that it saw an entry and answers HiddenEntry instead of
    // folding both into NotInstalled.
    bool sawEntry = false;
    for (const QString &id : choices) {
        switch (presenceFor(id)) {
        case Presence::Visible:
            return Refusal::None;
        case Presence::Hidden:
            sawEntry = true;
            break;
        case Presence::Absent:
            break;
        }
    }
    return sawEntry ? Refusal::HiddenEntry : Refusal::NotInstalled;
#else
    Q_UNUSED(dockName);
    // Without GIO this build cannot see any desktop entry, so it must not
    // claim the program is missing. It says what it is: unsupported.
    return Refusal::Unsupported;
#endif
}

QString SystemAppLauncher::refusalToken(Refusal refusal) {
    switch (refusal) {
    case Refusal::None:
        return QStringLiteral("available");
    case Refusal::NotInstalled:
        return QStringLiteral("not-installed");
    case Refusal::HiddenEntry:
        return QStringLiteral("hidden");
    case Refusal::Disabled:
        return QStringLiteral("disabled");
    case Refusal::Unsupported:
        return QStringLiteral("unsupported");
    }
    return QStringLiteral("unknown");
}

bool SystemAppLauncher::launch(const QString &dockName) const {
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
        qWarning() << "CANOPY_APP_LAUNCH_FAILED:" << dockName;
        return false;
    }
    qWarning() << "CANOPY_APP_LAUNCH_UNAVAILABLE:" << dockName;
    return false;
#else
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
