// Fixture-only driver: compiles the UNMODIFIED SystemAppLauncher.cpp from the
// pinned integration tip against the fake GIO shim (or with GIO compiled out).
// It prints one CASE_PASS/CASE_FAIL line per assertion and exits non-zero on
// any failure. Visual assets, QML and production sources are never written.
//
// The shim is file-backed: each case writes the `.desktop` entry it describes
// into a throwaway XDG data home, so the launcher reads a real file's
// `[Desktop Entry]` group and GIO's own NULL-for-Hidden=true is modelled. A
// case cannot pass by agreeing with a CSV that never had a Hidden key. The
// capability cases write their registry entries as files too, and script the
// registry with fake_gio_configure_type(), so the launcher's observeCapability
// re-probe (g_desktop_app_info_new on the offered id) resolves against a file.
#include "SystemAppLauncher.h"
#include <fake_gio_test_api.h>

#include <QCoreApplication>
#include <QDebug>
#include <QDir>
#include <QFile>
#include <QStringList>
#include <QTextStream>

#include <cstdio>

namespace {

QStringList capturedMessages;
QString dataHome;

void captureMessages(QtMsgType type, const QMessageLogContext &context,
                     const QString &message) {
    Q_UNUSED(type);
    Q_UNUSED(context);
    capturedMessages.append(message);
}

QStringList readLog(const QString &path) {
    QStringList lines;
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly | QIODevice::Text))
        return lines;
    QTextStream stream(&file);
    while (!stream.atEnd()) {
        const QString line = stream.readLine();
        if (!line.isEmpty())
            lines.append(line);
    }
    return lines;
}

bool hasMessage(const QString &fragment) {
    for (const QString &message : capturedMessages) {
        if (message.contains(fragment))
            return true;
    }
    return false;
}

int countPrefix(const QStringList &lines, const QString &prefix) {
    int count = 0;
    for (const QString &line : lines) {
        if (line.startsWith(prefix))
            ++count;
    }
    return count;
}

void report(const QString &name, bool passed, const QString &detail) {
    if (passed)
        printf("CASE_PASS: %s | %s\n", qPrintable(name), qPrintable(detail));
    else {
        printf("CASE_FAIL: %s | %s\n", qPrintable(name), qPrintable(detail));
        printf("DEBUG_MESSAGES: %s\n",
               qPrintable(capturedMessages.join(QStringLiteral(" ~~ "))));
    }
}

#ifndef NO_GIO_BUILD
// Six dock labels, each with the first id the fixture makes resolvable. Every
// label and id here exists in both launch tables today and is held there by
// tests/test_rust_launch_table_parity.py, which is what lets this file outlive
// the C++ literal: the same names are launched whether the row is declared in
// SystemAppLauncher.cpp or in rust/canopy-launch.
struct Target {
    const char *label;
    const char *firstId;
};

// One throwaway XDG data home per case, so a file written by one case cannot
// answer for another.
void resetDesktopEntries() {
    QDir(dataHome).removeRecursively();
    QDir().mkpath(dataHome + QStringLiteral("/applications"));
}

QString desktopEntry(const char *name, const char *extraKeys) {
    return QStringLiteral("[Desktop Entry]\nType=Application\nName=%1\n"
                          "Exec=%2\n%3")
        .arg(QString::fromLatin1(name), QString::fromLatin1(name),
             QString::fromLatin1(extraKeys ? extraKeys : ""));
}

void writeDesktopEntry(const char *id, const QString &body) {
    QFile file(dataHome + QStringLiteral("/applications/")
               + QString::fromLatin1(id));
    if (file.open(QIODevice::WriteOnly | QIODevice::Truncate))
        file.write(body.toUtf8());
}

bool positiveMapping(const Target &target, const QString &logPath) {
    resetDesktopEntries();
    writeDesktopEntry(target.firstId, desktopEntry(target.label, ""));
    fake_gio_configure(qPrintable(dataHome), "", qPrintable(logPath));
    capturedMessages.clear();

    SystemAppLauncher launcher(true);
    const bool canLaunch = launcher.canLaunch(QString::fromLatin1(target.label));
    const bool launched = launcher.launch(QString::fromLatin1(target.label));
    const QString id = QString::fromLatin1(target.firstId);
    // The subject is the launcher's own table answer, not the file that
    // declares it. The fixture requires the row it is about to expect to begin
    // with the id it made resolvable, so the same assertion reads correctly
    // whether the row came from the C++ literal or from rust/canopy-launch.
    // Without this, deleting the literal would leave the call log as the only
    // witness of which name was launched.
    const QStringList row =
        SystemAppLauncher::candidatesFor(QString::fromLatin1(target.label));
    const bool rowStartsWithId = !row.isEmpty() && row.first() == id;
    // canLaunch() -> new+should_show; launch() -> new+should_show, the entry's
    // own program name (read, never executed), its id, then launch.
    const QStringList expected = {
        QStringLiteral("new ") + id,
        QStringLiteral("should_show ") + id,
        QStringLiteral("new ") + id,
        QStringLiteral("should_show ") + id,
        QStringLiteral("executable ") + id,
        QStringLiteral("id ") + id,
        QStringLiteral("launch ") + id,
    };
    const QStringList actual = readLog(logPath);
    const bool passed = canLaunch && launched && rowStartsWithId && actual == expected
        && hasMessage(QStringLiteral("CANOPY_APP_LAUNCH_REQUESTED: \"")
                      + QString::fromLatin1(target.label) + QStringLiteral("\""))
        && !hasMessage(QStringLiteral("CANOPY_APP_LAUNCH_REJECTED"))
        && !hasMessage(QStringLiteral("CANOPY_APP_LAUNCH_FAILED"))
        && !hasMessage(QStringLiteral("CANOPY_APP_LAUNCH_UNAVAILABLE"));
    const QString detail = QStringLiteral("can=%1 launch=%2 calls=%3")
        .arg(canLaunch).arg(launched).arg(actual.join(QStringLiteral(" > ")));
    report(QStringLiteral("mapping:%1").arg(QString::fromLatin1(target.label)),
           passed, detail);
    return passed;
}

bool fallbackOrder(const QString &logPath) {
    const char *second = "org.mozilla.firefox.desktop";
    resetDesktopEntries();
    writeDesktopEntry(second, desktopEntry("Firefox", ""));
    fake_gio_configure(qPrintable(dataHome), "", qPrintable(logPath));
    capturedMessages.clear();

    SystemAppLauncher launcher(true);
    const bool canLaunch = launcher.canLaunch(QStringLiteral("Browser"));
    const bool launched = launcher.launch(QStringLiteral("Browser"));
    // Each phase probes in table order: firefox.desktop has no file, so GIO
    // answers NULL and the file probe states nothing (absent); the mozilla id
    // resolves and is asked should_show. launch() repeats the same sheet.
    // The row's order is the contract the launch order below asserts: first id
    // first, second id second. Reading it from the launcher keeps this case
    // true under either table.
    const QStringList row = SystemAppLauncher::candidatesFor(QStringLiteral("Browser"));
    const bool rowStartsWithFirst =
        row.size() >= 2 && row.at(0) == QStringLiteral("firefox.desktop")
        && row.at(1) == QStringLiteral("org.mozilla.firefox.desktop");
    const QStringList expected = {
        QStringLiteral("new firefox.desktop"),
        QStringLiteral("new org.mozilla.firefox.desktop"),
        QStringLiteral("should_show org.mozilla.firefox.desktop"),
        QStringLiteral("new firefox.desktop"),
        QStringLiteral("new org.mozilla.firefox.desktop"),
        QStringLiteral("should_show org.mozilla.firefox.desktop"),
        QStringLiteral("executable org.mozilla.firefox.desktop"),
        QStringLiteral("id org.mozilla.firefox.desktop"),
        QStringLiteral("launch org.mozilla.firefox.desktop"),
    };
    const QStringList actual = readLog(logPath);
    const bool passed = canLaunch && launched && rowStartsWithFirst && actual == expected;
    report(QStringLiteral("mapping:Browser-fallback-order"), passed,
           QStringLiteral("can=%1 launch=%2 calls=%3")
               .arg(canLaunch).arg(launched)
               .arg(actual.join(QStringLiteral(" > "))));
    return passed;
}

bool disabledRefusal(const QString &logPath) {
    resetDesktopEntries();
    writeDesktopEntry("firefox.desktop", desktopEntry("Firefox", ""));
    fake_gio_configure(qPrintable(dataHome), "", qPrintable(logPath));
    capturedMessages.clear();

    SystemAppLauncher launcher(false);
    const bool canLaunch = launcher.canLaunch(QStringLiteral("Browser"));
    const bool launched = launcher.launch(QStringLiteral("Browser"));
    const QStringList actual = readLog(logPath);
    const bool passed = !canLaunch && !launched && actual.isEmpty();
    report(QStringLiteral("refusal:opt-in-disabled"), passed,
           QStringLiteral("gio_calls=%1").arg(actual.size()));
    return passed;
}

bool unknownActionRefusal(const QString &logPath) {
    resetDesktopEntries();
    writeDesktopEntry("firefox.desktop", desktopEntry("Firefox", ""));
    writeDesktopEntry("gnome-terminal.desktop", desktopEntry("Terminal", ""));
    writeDesktopEntry("nemo.desktop", desktopEntry("Files", ""));
    fake_gio_configure(qPrintable(dataHome), "", qPrintable(logPath));
    capturedMessages.clear();

    SystemAppLauncher launcher(true);
    const bool canLaunch = launcher.canLaunch(QStringLiteral("firefox.desktop"));
    const bool launched = launcher.launch(QStringLiteral("Browser;echo hacked"));
    const bool emptyLaunch = launcher.launch(QStringLiteral(""));
    const QStringList actual = readLog(logPath);
    const bool passed = !canLaunch && !launched && !emptyLaunch
        && actual.isEmpty()
        && hasMessage(QStringLiteral("CANOPY_APP_LAUNCH_REJECTED: unknown dock action"));
    report(QStringLiteral("refusal:unknown-action"), passed,
           QStringLiteral("gio_calls=%1 message=%2")
               .arg(actual.size())
               .arg(hasMessage(QStringLiteral("CANOPY_APP_LAUNCH_REJECTED"))));
    return passed;
}

bool unavailableRefusal(const QString &logPath) {
    resetDesktopEntries();
    fake_gio_configure(qPrintable(dataHome), "", qPrintable(logPath));
    capturedMessages.clear();

    SystemAppLauncher launcher(true);
    const bool canLaunch = launcher.canLaunch(QStringLiteral("Terminal"));
    // The detail counts the launch attempt's probes: one GIO `new` per
    // approved id (six Terminal ids), each answered NULL because no file
    // exists. canLaunch() probed the same six ids and stated nothing; the
    // log is truncated here so the count below is the launch phase alone.
    fake_gio_reset_log();
    const bool launched = launcher.launch(QStringLiteral("Terminal"));
    const QStringList actual = readLog(logPath);
    // 12 = the Terminal row's six ids, probed once by canLaunch() and once by
    // launch(). The row length is the table's, whichever table it is; the
    // parity test holds both at six and a row change updates this deliberately.
    const bool passed = !canLaunch && !launched
        && countPrefix(actual, QStringLiteral("new ")) == 6
        && countPrefix(actual, QStringLiteral("should_show ")) == 0
        && countPrefix(actual, QStringLiteral("launch ")) == 0
        && hasMessage(QStringLiteral("CANOPY_APP_LAUNCH_UNAVAILABLE: \"Terminal\""));
    report(QStringLiteral("refusal:unavailable"), passed,
           QStringLiteral("can=%1 launch=%2 new_calls=%3")
               .arg(canLaunch).arg(launched)
               .arg(countPrefix(actual, QStringLiteral("new "))));
    return passed;
}

// The case this fixture was missing: a `.desktop` file that exists with
// `Hidden=true`. GLib's g_desktop_app_info_new() returns NULL for it (real GIO
// unrefs the object), so a launcher that reads only that NULL cannot tell it
// from a machine with no entry at all and says "not installed". The file is the
// evidence, and the answer must be the hidden token on every surface.
bool hiddenEntryRefusal(const QString &logPath) {
    resetDesktopEntries();
    writeDesktopEntry("pix.desktop", desktopEntry("Photos", "Hidden=true\n"));
    fake_gio_configure(qPrintable(dataHome), "", qPrintable(logPath));
    capturedMessages.clear();

    SystemAppLauncher launcher(true);
    const bool canLaunch = launcher.canLaunch(QStringLiteral("Photos"));
    const QString refusal = launcher.refusal(QStringLiteral("Photos"));
    const bool launched = launcher.launch(QStringLiteral("Photos"));
    const QStringList actual = readLog(logPath);
    const bool passed = !canLaunch
        && refusal == QStringLiteral("hidden")
        && !launched
        // A hidden entry is never asked "should the session show you": its
        // presence is decided from the file, and GIO would only say NULL.
        && countPrefix(actual, QStringLiteral("should_show ")) == 0
        && countPrefix(actual, QStringLiteral("launch ")) == 0
        && hasMessage(QStringLiteral("CANOPY_APP_LAUNCH_UNAVAILABLE: \"Photos\""));
    report(QStringLiteral("refusal:hidden-entry"), passed,
           QStringLiteral("can=%1 refusal=%2 launch=%3")
               .arg(canLaunch).arg(refusal).arg(launched));
    return passed;
}

bool launchFailureNoFallback(const QString &logPath) {
    resetDesktopEntries();
    writeDesktopEntry("gnome-terminal.desktop", desktopEntry("Terminal", ""));
    fake_gio_configure(qPrintable(dataHome), "gnome-terminal.desktop",
                       qPrintable(logPath));
    capturedMessages.clear();

    SystemAppLauncher launcher(true);
    const bool canLaunch = launcher.canLaunch(QStringLiteral("Terminal"));
    const bool launched = launcher.launch(QStringLiteral("Terminal"));
    const QStringList actual = readLog(logPath);
    const bool passed = canLaunch && !launched
        && countPrefix(actual, QStringLiteral("launch ")) == 1
        && !actual.contains(QStringLiteral("launch mate-terminal.desktop"))
        && !actual.contains(QStringLiteral("launch xfce4-terminal.desktop"))
        && hasMessage(QStringLiteral("CANOPY_APP_LAUNCH_FAILED: \"Terminal\""));
    report(QStringLiteral("refusal:launch-failure-no-fallback"), passed,
           QStringLiteral("can=%1 launch=%2 launch_calls=%3")
               .arg(canLaunch).arg(launched)
               .arg(countPrefix(actual, QStringLiteral("launch "))));
    return passed;
}

// Order proof: a measured family still wins. With the GNOME entry installed
// next to a KDE calendar, the dock starts the GNOME one and never asks the
// registry what else could open a calendar.
bool capabilityOrder(const QString &logPath) {
    resetDesktopEntries();
    writeDesktopEntry("org.gnome.Calendar.desktop",
                      desktopEntry("Calendar", "Categories=Office;Calendar;\n"));
    writeDesktopEntry("org.kde.korganizer.desktop",
                      desktopEntry("KOrganizer", "Categories=Office;Calendar;\n"));
    fake_gio_configure(qPrintable(dataHome), "", qPrintable(logPath));
    fake_gio_configure_type(
        "text/calendar", "*org.kde.korganizer.desktop|Office;Calendar;|korganizer");
    capturedMessages.clear();

    SystemAppLauncher launcher(true);
    const bool canLaunch = launcher.canLaunch(QStringLiteral("Calendar"));
    const bool launched = launcher.launch(QStringLiteral("Calendar"));
    const QStringList actual = readLog(logPath);
    const int queries = countPrefix(actual, QStringLiteral("default_for_type "))
        + countPrefix(actual, QStringLiteral("all_for_type "));
    const bool passed = canLaunch && launched
        && actual.contains(QStringLiteral("launch org.gnome.Calendar.desktop"))
        && !actual.contains(QStringLiteral("launch org.kde.korganizer.desktop"))
        && queries == 0;
    report(QStringLiteral("capability:fixed-ids-win"), passed,
           QStringLiteral("can=%1 launch=%2 capability_queries=%3")
               .arg(canLaunch).arg(launched).arg(queries));
    return passed;
}

// The defect this exists for: the image's own calendar has an id the table
// never names. The dock must start it, and the window it opens must be
// attributable to the Calendar tile, or the tile would launch an app it could
// never raise.
bool capabilityFallback(const QString &logPath) {
    resetDesktopEntries();
    writeDesktopEntry("org.kde.korganizer.desktop",
                      desktopEntry("KOrganizer", "Categories=Office;Calendar;\n"));
    fake_gio_configure(qPrintable(dataHome), "", qPrintable(logPath));
    fake_gio_configure_type(
        "text/calendar", "*org.kde.korganizer.desktop|Office;Calendar;|korganizer");
    capturedMessages.clear();

    SystemAppLauncher launcher(true);
    const bool canLaunch = launcher.canLaunch(QStringLiteral("Calendar"));
    const bool launched = launcher.launch(QStringLiteral("Calendar"));
    const QString attributed =
        SystemAppLauncher::capabilityAppForToken(QStringLiteral("korganizer"));
    const QStringList actual = readLog(logPath);
    const int tableProbe = actual.indexOf(
        QStringLiteral("new org.gnome.Calendar.desktop"));
    const int capabilityProbe = actual.indexOf(
        QStringLiteral("default_for_type text/calendar"));
    const bool passed = canLaunch && launched
        && actual.contains(QStringLiteral("launch org.kde.korganizer.desktop"))
        && attributed == QStringLiteral("Calendar")
        && tableProbe >= 0 && capabilityProbe > tableProbe;
    report(QStringLiteral("capability:resolves-the-image-calendar"), passed,
           QStringLiteral("can=%1 launch=%2 id=org.kde.korganizer.desktop "
                          "attributed=%3 table_first=%4")
               .arg(canLaunch).arg(launched).arg(attributed)
               .arg(capabilityProbe > tableProbe ? 1 : 0));
    return passed;
}

// The false positive the pair exists to stop: a mail client is the session's
// default handler for text/calendar (it writes .ics files) and is not a
// calendar. The tile must refuse rather than open the mail client.
bool capabilityRejectsMailClient(const QString &logPath) {
    resetDesktopEntries();
    writeDesktopEntry("thunderbird.desktop",
                      desktopEntry("Thunderbird", "Categories=Network;Email;\n"));
    fake_gio_configure(qPrintable(dataHome), "", qPrintable(logPath));
    fake_gio_configure_type(
        "text/calendar", "*thunderbird.desktop|Network;Email;|thunderbird");
    capturedMessages.clear();

    SystemAppLauncher launcher(true);
    const bool canLaunch = launcher.canLaunch(QStringLiteral("Calendar"));
    const bool launched = launcher.launch(QStringLiteral("Calendar"));
    const QStringList actual = readLog(logPath);
    const int launches = countPrefix(actual, QStringLiteral("launch "));
    const int asked = countPrefix(actual, QStringLiteral("default_for_type "))
        + countPrefix(actual, QStringLiteral("all_for_type "));
    const bool passed = !canLaunch && !launched && launches == 0 && asked > 0
        && hasMessage(QStringLiteral("CANOPY_APP_LAUNCH_UNAVAILABLE: ")
                      + QStringLiteral("\"Calendar\""));
    report(QStringLiteral("refusal:capability-rejects-a-mail-client"), passed,
           QStringLiteral("can=%1 launch=%2 launch_calls=%3 asked=%4")
               .arg(canLaunch).arg(launched).arg(launches)
               .arg(asked > 0 ? 1 : 0));
    return passed;
}
#endif

bool gioLessFallback() {
    capturedMessages.clear();
    SystemAppLauncher launcher(true);
    bool passed = true;
    const char *labels[] = {"Browser", "Terminal", "Calendar",
                            "Photos", "Mail", "Files", "Unknown"};
    for (const char *label : labels) {
        const bool canLaunch = launcher.canLaunch(QString::fromLatin1(label));
        const bool launched = launcher.launch(QString::fromLatin1(label));
        if (canLaunch || launched)
            passed = false;
    }
    report(QStringLiteral("refusal:no-gio-fallback-build"), passed,
           QStringLiteral("7 labels x (canLaunch,launch) all false"));
    return passed;
}

}  // namespace

#ifndef NO_GIO_BUILD
// The eleven core cases: six dock mappings, the Browser fallback order
// and four GIO refusals. The present-but-hidden entry case is counted in the
// capability group so this count stays the eleven the owner-gated workflow
// asserts. launchFailureNoFallback() runs last on purpose -- every case
// truncates the shared fake-GIO call log, so the bytes left behind are the
// ones the evidence gate reads back verbatim.
bool runCoreCases(const QString &logPath, int &cases) {
    const Target targets[] = {
        {"Browser",  "firefox.desktop"},
        {"Terminal", "gnome-terminal.desktop"},
        {"Calendar", "org.gnome.Calendar.desktop"},
        {"Photos",   "pix.desktop"},
        {"Mail",     "thunderbird.desktop"},
        {"Files",    "nemo.desktop"},
    };
    bool allPassed = true;
    for (const Target &target : targets) {
        allPassed = positiveMapping(target, logPath) && allPassed;
        ++cases;
    }
    allPassed = fallbackOrder(logPath) && allPassed;
    ++cases;
    allPassed = disabledRefusal(logPath) && allPassed;
    ++cases;
    allPassed = unknownActionRefusal(logPath) && allPassed;
    ++cases;
    allPassed = unavailableRefusal(logPath) && allPassed;
    ++cases;
    allPassed = launchFailureNoFallback(logPath) && allPassed;
    ++cases;
    return allPassed;
}

// Population policy: the dock offers the tile exactly when a program exists
// for it. The session's own calendar makes it offered; the mail client that
// merely registers the type does not; a session that has not opted in keeps
// the approved composition even though nothing can start.
bool capabilityTileOffered(const QString &logPath) {
    resetDesktopEntries();
    writeDesktopEntry("org.kde.korganizer.desktop",
                      desktopEntry("KOrganizer", "Categories=Office;Calendar;\n"));
    fake_gio_configure(qPrintable(dataHome), "", qPrintable(logPath));
    fake_gio_configure_type(
        "text/calendar", "*org.kde.korganizer.desktop|Office;Calendar;|korganizer");
    const bool offeredWithCalendar =
        SystemAppLauncher(true).tileOffered(QStringLiteral("Calendar"));

    resetDesktopEntries();
    writeDesktopEntry("thunderbird.desktop",
                      desktopEntry("Thunderbird", "Categories=Network;Email;\n"));
    fake_gio_configure(qPrintable(dataHome), "", qPrintable(logPath));
    fake_gio_configure_type(
        "text/calendar", "*thunderbird.desktop|Network;Email;|thunderbird");
    const bool offeredWithMailOnly =
        SystemAppLauncher(true).tileOffered(QStringLiteral("Calendar"));

    const bool offeredWhenDisabled =
        SystemAppLauncher(false).tileOffered(QStringLiteral("Calendar"));

    const bool passed = offeredWithCalendar && !offeredWithMailOnly
        && offeredWhenDisabled;
    report(QStringLiteral("capability:tile-offered"), passed,
           QStringLiteral("calendar_present=%1 mail_only=%2 disabled=%3")
               .arg(offeredWithCalendar ? 1 : 0)
               .arg(offeredWithMailOnly ? 1 : 0)
               .arg(offeredWhenDisabled ? 1 : 0));
    return passed;
}

// The cases that measure the capability fallback plus the present-but-hidden
// entry, kept in their own argv group so a gate can hold the core count at
// eleven while this group grows or shrinks on its own evidence.
bool runCapabilityCases(const QString &logPath, int &cases) {
    bool allPassed = capabilityOrder(logPath);
    ++cases;
    allPassed = capabilityFallback(logPath) && allPassed;
    ++cases;
    allPassed = capabilityRejectsMailClient(logPath) && allPassed;
    ++cases;
    allPassed = capabilityTileOffered(logPath) && allPassed;
    ++cases;
    // Same compiled production code and refusal=hidden assertion as before;
    // the case is counted here, not in the owner-gated workflow's core group.
    allPassed = hiddenEntryRefusal(logPath) && allPassed;
    ++cases;
    return allPassed;
}
#endif

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    qInstallMessageHandler(captureMessages);
    if (argc < 2) {
        fprintf(stderr, "usage: %s <fake-gio-log-path> [core|capability]\n",
                argv[0]);
        return 2;
    }
    const QString logPath = QString::fromLocal8Bit(argv[1]);
    dataHome = logPath + QStringLiteral(".xdg-data");
    // OnlyShowIn/NotShowIn are matched against this session's desktop names.
    // Pinned so the fixture cannot depend on whatever the host runs.
    qputenv("XDG_CURRENT_DESKTOP", QByteArrayLiteral("KDE"));
    bool allPassed = true;
    int cases = 0;

#ifdef NO_GIO_BUILD
    allPassed = gioLessFallback();
    cases = 1;
#else
    // The group is required, never defaulted: one invocation runs one set and
    // reports that set's count, so no run can describe eleven cases while it
    // also ran three more under the same summary.
    if (argc < 3) {
        fprintf(stderr, "%s: missing case group (core|capability)\n", argv[0]);
        return 2;
    }
    const QString group = QString::fromLocal8Bit(argv[2]);
    if (group == QStringLiteral("core")) {
        allPassed = runCoreCases(logPath, cases);
    } else if (group == QStringLiteral("capability")) {
        allPassed = runCapabilityCases(logPath, cases);
    } else {
        fprintf(stderr, "%s: unknown case group '%s' (core|capability)\n",
                argv[0], argv[2]);
        return 2;
    }
#endif

    printf("SUMMARY: cases=%d result=%s\n", cases,
           allPassed ? "ALL_PASS" : "FAIL");
    return allPassed ? 0 : 1;
}
