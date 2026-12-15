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
#include "DockLaunchRefusal.h"
#include "DockRefusalText.h"
#include "SafeUriOpen.h"
#ifdef CANOPY_RUST_LAUNCH
// The opt-in build reads the allowlist from rust/canopy-launch, and asks that
// crate for the launch-refusal decision through DockLaunchRefusal.h. What stays
// here is what only this process can observe: which table ids the session
// resolves, which entries GIO offers for the tile's kind, and the GIO call that
// starts the one program the plan names.
#include "canopy_launch.h"
#endif

#include <QHash>
#include <QSet>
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

namespace {

// The GIO helper the launch observation reads its program name through. It
// sits here, above the trunk helpers, so both read the same entry the same way.
QString utf8OrEmpty(const char *text)
{
    return text ? QString::fromUtf8(text) : QString();
}

#ifdef CANOPY_HAVE_GIO

// One row per dock label that may resolve by capability. Calendar is the only
// such tile: its approved ids are GNOME's, and an image that ships another
// desktop's calendar - KDE's korganizer, kalendar or merkuro - names it in the
// desktop registry and nowhere in the table. A second row is how another tile
// gains the same fallback; the MIME type and the category are the whole
// vocabulary, and both are literals written here, never supplied by a caller.
struct CapabilityIntent {
    const char *label;
    const char *mime;
    const char *category;
};

const CapabilityIntent kCapabilityIntents[] = {
    {"Calendar", "text/calendar", "Calendar"},
};

const CapabilityIntent *intentFor(const QString &dockName)
{
    for (const CapabilityIntent &intent : kCapabilityIntents) {
        if (dockName == QLatin1String(intent.label))
            return &intent;
    }
    return nullptr;
}

// Categories is the unparsed ';'-separated value of the desktop key. Padding
// both ends makes the test an exact token match, so "Calendar" does not match
// a category that merely contains the word. A missing key is never a match.
bool declaresCategory(const char *categories, const char *category)
{
    if (!categories || !*categories || !category || !*category)
        return false;
    const QByteArray padded = QByteArray(";") + categories + ";";
    return padded.contains(QByteArray(";") + category + ";");
}

QString desktopIdOf(GAppInfo *info)
{
    const char *id = g_app_info_get_id(info);
    return id && *id ? QString::fromUtf8(id) : QString();
}

// Every registry entry this session offers for the tile's kind, as observed
// facts: the id, the categories the entry itself declares, and whether GIO says
// this session may show it. Raw on purpose - which of these is a *destination*
// is the refusal fold's decision, not this query's, so the gatherer states what
// it saw and nothing more.
//
// An id the fixed table already names is not repeated: the table's order is the
// approved preference, and stating one id twice is what the plan refuses.
struct CapabilityObservation {
    QString id;
    QByteArray categories;
    bool shown = false;
};

QVector<CapabilityObservation> observeCapability(const QString &dockName)
{
    const CapabilityIntent *intent = intentFor(dockName);
    if (!intent)
        return {};
    const QStringList approved = SystemAppLauncher::candidatesFor(dockName);
    QVector<CapabilityObservation> observed;
    auto offer = [&](GAppInfo *info) {
        const QString id = desktopIdOf(info);
        if (id.isEmpty() || approved.contains(id))
            return;
        for (const CapabilityObservation &seen : observed) {
            if (seen.id == id)
                return;
        }
        // The kind is read from the entry itself. An id is never parsed into a
        // claim of kind, because the registry's own statement is the only one
        // that distinguishes a calendar from a mail client that writes .ics.
        GDesktopAppInfo *entry = g_desktop_app_info_new(id.toUtf8().constData());
        if (!entry)
            return;
        const char *categories = g_desktop_app_info_get_categories(entry);
        observed.append(CapabilityObservation{
            id, QByteArray(categories != nullptr ? categories : ""),
            g_app_info_should_show(G_APP_INFO(entry)) != FALSE});
        g_object_unref(entry);
    };
    // The session's default handler for the type goes first: it is the entry the
    // person's own desktop would open for a calendar file.
    if (GAppInfo *sessionDefault = g_app_info_get_default_for_type(intent->mime, FALSE)) {
        offer(sessionDefault);
        g_object_unref(sessionDefault);
    }
    // Then everything the registry registers for the type, in its order, which
    // is the order the desktop itself offers them in.
    GList *registered = g_app_info_get_all_for_type(intent->mime);
    for (GList *node = registered; node; node = node->next) {
        if (node->data)
            offer(G_APP_INFO(node->data));
    }
    g_list_free_full(registered, g_object_unref);
    return observed;
}

// The sheet the plan decides from: every row id this session resolved, then the
// registry's entries for the tile's kind. One gather serves the answer, the
// launch and the dock's offered/withheld question, so the three cannot be asking
// about different facts.
// `resolved` optionally hands back the entry the row pass actually resolved, so
// a launch can start the very entry the decision saw instead of looking it up a
// second time. The caller owns the reference.
canopy::launch::Sheet sheetFor(const QString &dockName, bool enabled,
                               GDesktopAppInfo **resolved = nullptr)
{
    if (resolved != nullptr)
        *resolved = nullptr;
    canopy::launch::Sheet sheet;
    const QStringList approved = SystemAppLauncher::candidatesFor(dockName);
    sheet.rowNamed(!approved.isEmpty()).launcher(enabled).entrySupported(true);
    // A disabled launcher's reason is "disabled" whatever the machine holds, so
    // the sheet says that and asks the registry nothing -- the same order the
    // fold had, and the same number of GIO calls.
    if (!enabled)
        return sheet;
    bool anyUsable = false;
    for (const QString &id : approved) {
        const QByteArray utf8 = id.toUtf8();
        GDesktopAppInfo *info = g_desktop_app_info_new(utf8.constData());
        if (!info) {
            // GIO returns NULL for a Hidden=true entry exactly like a missing
            // file (gio/gdesktopappinfo.c), so NULL alone cannot tell absence
            // from present-but-hidden. The file is the evidence: an id whose
            // .desktop file exists is stated present-but-hidden, and an id
            // with no file is absence, of which the sheet says nothing. Only
            // the fact is stated here; the fold stays in Rust.
            bool fileExists = false;
            for (const QString &directory : desktopEntryDirectories()) {
                if (QFileInfo(directory + QLatin1Char('/') + id).isFile()) {
                    fileExists = true;
                    break;
                }
            }
            if (fileExists)
                sheet.row(utf8.toStdString(), false);
            continue;
        }
        const bool shown = g_app_info_should_show(G_APP_INFO(info)) != FALSE;
        if (shown && resolved != nullptr) {
            *resolved = info;  // the caller launches this entry and unrefs it
        } else {
            g_object_unref(info);
        }
        sheet.row(utf8.toStdString(), shown);
        // The first shown id is the destination; the fold never looked further,
        // and probing the rest would both cost a query and change the order of
        // the GIO calls the fixture pins.
        if (shown) {
            anyUsable = true;
            break;
        }
    }
    // The registry is consulted only when the approved ids produced nothing
    // usable -- the same laziness the fold had before it moved. A fixed id that
    // resolves is the preference, and asking the registry anyway would both
    // reorder that preference and cost a query per click for no answer.
    const CapabilityIntent *intent = intentFor(dockName);
    if (intent && !anyUsable) {
        for (const CapabilityObservation &entry : observeCapability(dockName)) {
            // The desktop key separates categories with ';' and the plan's sheet
            // separates its fields with ';' too, so the list is stated the way
            // the sheet's own vocabulary states it: comma-separated, and '-'
            // when the entry declares none. Passing the raw key would split one
            // fact into two fields and the plan would reject the line.
            QString categories = QString::fromUtf8(entry.categories);
            categories.replace(QLatin1Char(';'), QLatin1Char(','));
            while (categories.endsWith(QLatin1Char(',')))
                categories.chop(1);
            sheet.capability(entry.id.toUtf8().toStdString(), intent->mime,
                             categories.isEmpty() ? "-"
                                                  : categories.toStdString(),
                             entry.shown);
        }
    }
    return sheet;
}

// The one answer a click may act on, for this process's opt-in state.
canopy::launch::Answer decideLaunch(const QString &dockName, bool enabled,
                                   GDesktopAppInfo **resolved = nullptr)
{
    return canopy::launch::refuse(dockName.toUtf8().toStdString(),
                                  sheetFor(dockName, enabled, resolved));
}

SystemAppLauncher::Refusal refusalOf(int code)
{
    switch (code) {
    case 0:
        return SystemAppLauncher::Refusal::None;
    case 1:
        return SystemAppLauncher::Refusal::NotInstalled;
    case 2:
        return SystemAppLauncher::Refusal::Disabled;
    case 3:
        return SystemAppLauncher::Refusal::Unsupported;
    case 4:
        return SystemAppLauncher::Refusal::HiddenEntry;
    default:
        // -1: no answer was produced. A refused sheet is not a decision, and
        // "this process cannot determine the registry state" is the only arm
        // that claims nothing about the machine (see refusalFor()).
        return SystemAppLauncher::Refusal::Unsupported;
    }
}

// The executable basename a resolved entry would run, lowercased: the token a
// /proc/<pid>/exe read reports. Read from the entry, never parsed out of the
// id, because a reverse-DNS id does not promise its binary's name.
QString executableTokenOf(const QString &desktopId)
{
    GDesktopAppInfo *entry = g_desktop_app_info_new(desktopId.toUtf8().constData());
    if (!entry)
        return QString();
    const char *path = g_app_info_get_executable(G_APP_INFO(entry));
    const QString base = path ? QString::fromUtf8(path) : QString();
    g_object_unref(entry);
    return base.section(QLatin1Char('/'), -1).trimmed().toLower();
}

// The bounded token table main.cpp's observer consults after its compiled rows
// miss. Built once from the session's registry and refreshed whenever a
// capability entry launches, so a program installed after the shell started is
// attributed from the click that starts it.
struct CapabilityTokenTable {
    bool built = false;
    QHash<QString, QString> labelByToken;  // token -> label; empty = ambiguous
};

CapabilityTokenTable &capabilityTokens()
{
    static CapabilityTokenTable table;
    return table;
}

void claimToken(QHash<QString, QString> &labelByToken, const QString &token,
                const QString &label)
{
    const QString key = token.trimmed().toLower();
    if (key.isEmpty())
        return;
    // A window classed `calendar` is not necessarily the calendar application,
    // and a pid whose executable is `/usr/bin/settings` is not Settings. These
    // are category words, not program names: the observer's own derivation
    // drops them, and this map drops them for the same reason.
    static const QSet<QString> kGenericTokens = {
        QStringLiteral("calendar"), QStringLiteral("settings"),
        QStringLiteral("terminal")};
    if (kGenericTokens.contains(key))
        return;
    const auto found = labelByToken.constFind(key);
    if (found == labelByToken.constEnd()) {
        labelByToken.insert(key, label);
        return;
    }
    if (found.value() != label)
        labelByToken.insert(key, QString());  // two tiles claim it: never attribute
}

void rebuildCapabilityTokens()
{
    CapabilityTokenTable &table = capabilityTokens();
    QHash<QString, QString> labelByToken;
    for (const CapabilityIntent &intent : kCapabilityIntents) {
        const QString label = QString::fromLatin1(intent.label);
        for (const QString &id : SystemAppLauncher::capabilityTokenIds(label)) {
            QString stem = id;
            if (stem.endsWith(QLatin1String(".desktop")))
                stem.chop(int(qstrlen(".desktop")));
            stem = stem.toLower();
            claimToken(labelByToken, stem, label);
            claimToken(labelByToken, stem.section(QLatin1Char('.'), -1), label);
            if (stem.contains(QLatin1Char('_'))) {
                // A snap id names its app twice (foo_foo.desktop); both halves
                // are the same program, as in the observer's own derivation.
                for (const QString &part : stem.split(QLatin1Char('_'), Qt::SkipEmptyParts))
                    claimToken(labelByToken, part, label);
            }
            claimToken(labelByToken, executableTokenOf(id), label);
        }
    }
    table.labelByToken = labelByToken;
    table.built = true;
}

#endif  // CANOPY_HAVE_GIO

}  // namespace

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

QStringList SystemAppLauncher::capabilityTokenIds(const QString &dockName)
{
#ifdef CANOPY_HAVE_GIO
    const CapabilityIntent *intent = intentFor(dockName);
    if (!intent)
        return {};
    // The window-attribution vocabulary, not the click's answer: these are the
    // ids a launched capability entry could run under, which is what the token
    // table needs so a calendar's window can be raised from its tile. Whether the
    // tile may start at all is the plan's answer (DockLaunchRefusal.h), so this
    // filter can only ever name a window, never refuse a click.
    QStringList ids;
    for (const CapabilityObservation &entry : observeCapability(dockName)) {
        if (entry.shown && declaresCategory(entry.categories.constData(), intent->category))
            ids.append(entry.id);
    }
    return ids;
#else
    Q_UNUSED(dockName);
    return {};
#endif
}

QString SystemAppLauncher::capabilityAppForToken(const QString &token)
{
#ifdef CANOPY_HAVE_GIO
    const QString needle = token.trimmed().toLower();
    if (needle.isEmpty())
        return QString();
    if (!capabilityTokens().built)
        rebuildCapabilityTokens();
    return capabilityTokens().labelByToken.value(needle);
#else
    Q_UNUSED(token);
    return QString();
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
    // One answer, computed by rust/canopy-launch from the sheet this file
    // gathers: the row ids this session resolved, then the registry's entries
    // for the tile's kind. Both of the old C++ sources are stated as facts and
    // the decision is not made here at all - the OFF build's fold lives in
    // SystemAppLauncherRefusalMirror.cpp and is compiled only without the Rust
    // entry, so the shipped path has one owner.
    const canopy::launch::Answer answer = decideLaunch(dockName, m_enabled);
    if (!answer.produced) {
        // A sheet the plan refused is not a decision: this tree cannot say what
        // the machine holds, and none of the other four arms may be used to say
        // it. Logged with the plan's own reason so a gatherer bug is visible.
        qWarning() << "CANOPY_APP_LAUNCH_PLAN_REFUSED:" << dockName
                   << (canopy::launch::lastError() != nullptr
                           ? canopy::launch::lastError()
                           : "");
        return Refusal::Unsupported;
    }
    return refusalOf(answer.code);
#else
    Q_UNUSED(dockName);
    // Without GIO this build cannot see any desktop entry, so it must not
    // claim the program is missing. It says what it is: unsupported.
    return Refusal::Unsupported;
#endif
}

QString SystemAppLauncher::refusalSentence(const QString &dockName) const {
#ifdef CANOPY_HAVE_GIO
#ifdef CANOPY_RUST_LAUNCH
    // The sentence is part of the plan, so the card shows the same words the
    // token names: one answer, one owner.
    const canopy::launch::Answer answer = decideLaunch(dockName, m_enabled);
    if (answer.produced)
        return QString::fromStdString(answer.sentence);
#endif
#endif
    // No plan (an OFF build, or a refused sheet): the same code through the one
    // composer this shell already had. Both spellings are pinned to each other
    // by rust/canopy-launch/tests/parity.rs.
    return DockRefusalText::launchRefusal(dockName, refusalFor(dockName));
}

bool SystemAppLauncher::tileOffered(const QString &dockName) const {
#ifdef CANOPY_HAVE_GIO
    const QStringList approved = candidatesFor(dockName);
    // A label the closed table does not name can never be a program. The
    // approved composition only names labels in that table, so this arm is a
    // hostile-input guard, not a dock policy.
    if (approved.isEmpty())
        return false;
    // Opt-in first, for the same reason refusalFor() reads it first: a session
    // that has not opted in has not surveyed the machine, and its dock keeps the
    // approved composition. The click says why nothing started.
    if (!m_enabled)
        return true;
    // Offered exactly when the plan names something to start: the same answer
    // the click will act on, so a tile cannot be drawn that cannot be started.
    const canopy::launch::Answer answer = decideLaunch(dockName, m_enabled);
    return answer.produced && answer.code == static_cast<int>(canopy::launch::Verdict::None);
#else
    Q_UNUSED(dockName);
    // No registry visibility: never hide a tile on ignorance.
    return true;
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

LaunchOutcome SystemAppLauncher::launchOutcome(const QString &dockName) const {
#ifdef CANOPY_HAVE_GIO
    if (!m_enabled)
        return LaunchOutcome::refusal(QStringLiteral("disabled"));
    const QStringList approved = candidatesFor(dockName);
    if (approved.isEmpty()) {
        qWarning() << "CANOPY_APP_LAUNCH_REJECTED: unknown dock action";
        return LaunchOutcome::refusal(QStringLiteral("unknown_action"));
    }
    // One id, and the plan names it: row ids first in table order, then the
    // session's own answer for the tile's kind. A present entry that fails to
    // start is the answer, never a reason to try the next program - the plan has
    // already decided which program this click means. The observation below
    // watches the plan's own entry, resolved from that same GAppInfo before
    // the request, so the name is never a guess made afterwards.
    GDesktopAppInfo *resolved = nullptr;
    const canopy::launch::Answer answer = decideLaunch(dockName, m_enabled, &resolved);
    if (!answer.produced || answer.code != static_cast<int>(canopy::launch::Verdict::None)
            || answer.id.empty()) {
        if (resolved != nullptr)
            g_object_unref(resolved);
        qWarning() << "CANOPY_APP_LAUNCH_UNAVAILABLE:" << dockName;
        return LaunchOutcome::refusal(QStringLiteral("unavailable"));
    }
    GDesktopAppInfo *info = resolved != nullptr ? resolved
                                                : g_desktop_app_info_new(answer.id.c_str());
    if (!info) {
        // The entry the plan named is gone from the registry since it was read.
        qWarning() << "CANOPY_APP_LAUNCH_UNAVAILABLE:" << dockName;
        return LaunchOutcome::refusal(QStringLiteral("unavailable"));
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
    const gboolean started = g_app_info_launch(G_APP_INFO(info), nullptr, nullptr, &error);
    if (error)
        g_error_free(error);  // Do not expose paths or command lines in logs.
    g_object_unref(info);
    if (!started) {
        qWarning() << "CANOPY_APP_LAUNCH_FAILED:" << dockName;
        return LaunchOutcome::refusal(QStringLiteral("failed"));
    }
    // A window started from a capability entry may carry an id no compiled row
    // names. Rebuild the token table now, from the entry that just started, so
    // the observer can attribute it the moment it appears. An approved id needs
    // nothing: its tokens are already compiled in.
    if (!approved.contains(QString::fromUtf8(answer.id.c_str())) && intentFor(dockName))
        rebuildCapabilityTokens();
    // The GIO launcher returned TRUE because the request was ACCEPTED, not
    // because a process or a window exists: with no DBUS_SESSION_BUS_ADDRESS
    // the hand-off reaches nothing and the call still returns TRUE (measured
    // on the guest at 4eaf1fba). The token stays exactly
    // `CANOPY_APP_LAUNCH_REQUESTED` so the fake-GIO fixture keeps its spelling.
    qInfo() << "CANOPY_APP_LAUNCH_REQUESTED:" << dockName;
    if (program.isEmpty()) {
        // Nothing to watch. Say only that the request was made: claiming a
        // failure here would fire on a launch that may well have opened, which
        // is the same lie in the other direction as the old `launched`.
        qWarning() << "CANOPY_APP_LAUNCH_UNOBSERVABLE:" << dockName;
        return LaunchOutcome::requestOnly();
    }
    // One held breath, one process-table scan: a matching live process whose
    // start time is after the request is the only evidence this route can
    // have. See LaunchOutcome::Started for what that still does not prove.
    const qint64 observedPid = LaunchObservation::observeStart(program, requestClock);
    if (observedPid <= 0) {
        qWarning() << "CANOPY_APP_LAUNCH_UNVERIFIED:" << dockName << program;
        return LaunchOutcome::acceptedUnverified();
    }
    qInfo() << "CANOPY_APP_LAUNCH_OBSERVED:" << dockName << program << observedPid;
    return LaunchOutcome::observedStart(observedPid);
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
    const QStringList approved = candidatesFor(dockName);
    if (approved.isEmpty()) {
        qWarning() << "CANOPY_APP_LAUNCH_REJECTED: unknown dock action";
        return false;
    }
    // Same answer and same rule as launch(): the plan names the one program this
    // click means, and a present entry that fails is never followed by another.
    const QByteArray target = decision.normalized.toUtf8();
    GDesktopAppInfo *resolved = nullptr;
    const canopy::launch::Answer answer = decideLaunch(dockName, m_enabled, &resolved);
    if (!answer.produced || answer.code != static_cast<int>(canopy::launch::Verdict::None)
            || answer.id.empty()) {
        if (resolved != nullptr)
            g_object_unref(resolved);
        qWarning() << "CANOPY_APP_LAUNCH_UNAVAILABLE:" << dockName;
        return false;
    }
    GDesktopAppInfo *info = resolved != nullptr ? resolved
                                                : g_desktop_app_info_new(answer.id.c_str());
    if (!info) {
        qWarning() << "CANOPY_APP_LAUNCH_UNAVAILABLE:" << dockName;
        return false;
    }
    // One-element URI list: GIO receives the validated string as data, not as a
    // command line, so nothing is shell-interpreted.
    GList *uris = g_list_append(nullptr, g_strdup(target.constData()));
    GError *error = nullptr;
    const gboolean started = g_app_info_launch_uris(G_APP_INFO(info), uris, nullptr, &error);
    g_list_free_full(uris, g_free);
    if (error)
        g_error_free(error);  // Do not expose paths, URIs or command lines.
    g_object_unref(info);
    if (!started) {
        qWarning() << "CANOPY_URI_OPEN_FAILED:" << dockName;
        return false;
    }
    qInfo() << "CANOPY_URI_OPEN_REQUESTED:" << dockName << decision.scheme;
    return true;
#else
    Q_UNUSED(dockName);
    Q_UNUSED(uri);
    return false;
#endif
}
