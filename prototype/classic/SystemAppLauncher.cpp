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
#include <QSet>
#include <QDebug>

namespace {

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

// Any entry in `ids` that GIO says this session may show. `present` records
// that at least one entry resolved at all, which is what separates absence
// from an entry that exists and is excluded from this session.
bool anyShown(const QStringList &ids, bool *present)
{
    for (const QString &id : ids) {
        const QByteArray utf8 = id.toUtf8();
        GDesktopAppInfo *info = g_desktop_app_info_new(utf8.constData());
        if (!info)
            continue;
        if (present)
            *present = true;
        const bool available = g_app_info_should_show(G_APP_INFO(info));
        g_object_unref(info);
        if (available)
            return true;
    }
    return false;
}

QString desktopIdOf(GAppInfo *info)
{
    const char *id = g_app_info_get_id(info);
    return id && *id ? QString::fromUtf8(id) : QString();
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
        for (const QString &id : SystemAppLauncher::capabilityCandidates(label)) {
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

QStringList SystemAppLauncher::capabilityCandidates(const QString &dockName)
{
#ifdef CANOPY_HAVE_GIO
    const CapabilityIntent *intent = intentFor(dockName);
    if (!intent)
        return {};
    // One entry is offered at most once, and an id the fixed table already
    // names is not repeated: the table's order is the approved preference and
    // the capability entries follow it.
    const QStringList approved = candidatesFor(dockName);
    QStringList ids;
    auto offer = [&](GAppInfo *info) {
        const QString id = desktopIdOf(info);
        if (id.isEmpty() || approved.contains(id) || ids.contains(id))
            return;
        // The kind is read from the entry itself. An id is never parsed into a
        // claim of kind, because the registry's own statement is the only one
        // that distinguishes a calendar from a mail client that writes .ics.
        GDesktopAppInfo *entry = g_desktop_app_info_new(id.toUtf8().constData());
        if (!entry)
            return;
        const bool shown = g_app_info_should_show(G_APP_INFO(entry));
        const bool declares = declaresCategory(
            g_desktop_app_info_get_categories(entry), intent->category);
        g_object_unref(entry);
        if (shown && declares)
            ids.append(id);
    };
    // The session's default handler for the type goes first: it is the entry
    // the person's own desktop would open for a calendar file. It still has to
    // declare the category, so a mail client that is the default .ics writer
    // does not become the Calendar tile's destination.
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

SystemAppLauncher::Refusal SystemAppLauncher::refusalFor(
        const QString &dockName) const {
#ifdef CANOPY_HAVE_GIO
    const QStringList approved = candidatesFor(dockName);
    // A label the table does not name has no entry that could ever match, and
    // no capability either: a capability row is keyed by a table label.
    if (approved.isEmpty())
        return Refusal::NotInstalled;
    // Opt-in first, before the desktop database is consulted: a disabled
    // launcher makes no GIO call at all, and its reason is "disabled" whatever
    // happens to be installed. Probing here would also make the answer depend
    // on the machine, which is exactly what this enum exists to avoid. The
    // capability lookup below is a database read, so it stays behind this.
    if (!m_enabled)
        return Refusal::Disabled;
    // Two different facts share this probe. An entry that does not resolve is
    // absence; an entry that resolves but that GIO says should not be shown is
    // presence the session is hiding (NoDisplay, Hidden, an OnlyShowIn that
    // excludes this desktop). Saying "not installed" for the second one is a
    // false claim about the machine, so the probe remembers that it saw an
    // entry and answers HiddenEntry instead of folding both into NotInstalled.
    //
    // Order: the tile's approved ids first, then - only when none of them is
    // usable - what the session itself offers for the tile's kind. A named
    // vendor entry stays the destination wherever it exists, and the database
    // is not consulted at all on that path.
    bool entryPresent = false;
    if (anyShown(approved, &entryPresent))
        return Refusal::None;
    if (anyShown(capabilityCandidates(dockName), &entryPresent))
        return Refusal::None;
    return entryPresent ? Refusal::HiddenEntry : Refusal::NotInstalled;
#else
    Q_UNUSED(dockName);
    // Without GIO this build cannot see any desktop entry, so it must not
    // claim the program is missing. It says what it is: unsupported.
    return Refusal::Unsupported;
#endif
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
    // that has not opted in has not surveyed the machine, and its dock keeps
    // the approved composition. The click says why nothing started.
    if (!m_enabled)
        return true;
    if (anyShown(approved, nullptr))
        return true;
    // The tile's own capability: a calendar named by the session's registry is
    // a destination even though no approved vendor id exists.
    return anyShown(capabilityCandidates(dockName), nullptr);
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

bool SystemAppLauncher::launch(const QString &dockName) const {
#ifdef CANOPY_HAVE_GIO
    if (!m_enabled)
        return false;
    const QStringList approved = candidatesFor(dockName);
    if (approved.isEmpty()) {
        qWarning() << "CANOPY_APP_LAUNCH_REJECTED: unknown dock action";
        return false;
    }
    // Launch order, and one rule across both passes: a present entry that
    // fails to start is the answer, never a reason to try the next program.
    // The capability pass is reached only when nothing approved could be
    // started, so a named vendor entry still wins wherever it exists.
    enum class Started { None, Yes, Failed };
    QString startedId;
    auto startFirstShown = [&startedId](const QStringList &ids) {
        for (const QString &id : ids) {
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
            startedId = id;
            return started ? Started::Yes : Started::Failed;
        }
        return Started::None;
    };
    Started started = startFirstShown(approved);
    if (started == Started::None)
        started = startFirstShown(capabilityCandidates(dockName));
    if (started == Started::Yes) {
        // A window started from a capability entry may carry an id no compiled
        // row names. Rebuild the token table now, from the entry that just
        // started, so the observer can attribute it the moment it appears. An
        // approved id needs nothing: its tokens are already compiled in, and
        // the registry is never consulted on that path.
        if (!approved.contains(startedId) && intentFor(dockName))
            rebuildCapabilityTokens();
        qInfo() << "CANOPY_APP_LAUNCH_REQUESTED:" << dockName;
        return true;
    }
    if (started == Started::Failed) {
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
    const QStringList approved = candidatesFor(dockName);
    if (approved.isEmpty()) {
        qWarning() << "CANOPY_APP_LAUNCH_REJECTED: unknown dock action";
        return false;
    }
    // Same order and same rule as launch(): approved ids first, then the
    // session's own answer for the tile's kind, and a present entry that fails
    // is never followed by a different program.
    enum class Started { None, Yes, Failed };
    const QByteArray target = decision.normalized.toUtf8();
    auto openFirstShown = [&target](const QStringList &ids) {
        for (const QString &id : ids) {
            const QByteArray appId = id.toUtf8();
            GDesktopAppInfo *info = g_desktop_app_info_new(appId.constData());
            if (!info)
                continue;
            if (!g_app_info_should_show(G_APP_INFO(info))) {
                g_object_unref(info);
                continue;
            }
            // One-element URI list: GIO receives the validated string as data,
            // not as a command line, so nothing is shell-interpreted.
            GList *uris = g_list_append(nullptr, g_strdup(target.constData()));
            GError *error = nullptr;
            const gboolean started = g_app_info_launch_uris(
                G_APP_INFO(info), uris, nullptr, &error);
            g_list_free_full(uris, g_free);
            if (error)
                g_error_free(error);  // Do not expose paths, URIs or command lines.
            g_object_unref(info);
            return started ? Started::Yes : Started::Failed;
        }
        return Started::None;
    };
    Started started = openFirstShown(approved);
    if (started == Started::None)
        started = openFirstShown(capabilityCandidates(dockName));
    if (started == Started::Yes) {
        qInfo() << "CANOPY_URI_OPEN_REQUESTED:" << dockName << decision.scheme;
        return true;
    }
    if (started == Started::Failed) {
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
