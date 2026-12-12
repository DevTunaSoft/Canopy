// The real-registry witness for the dock's capability fallback.
//
// `tests/LaunchRefusalProbe.cpp` proves the rule over every sheet the gatherer
// can hand the boundary, without a desktop session: it never calls GIO. This
// probe is the other half. It asks the shipped `SystemAppLauncher` - the same
// object the dock calls - against the desktop registry of the machine it runs
// on, and prints what the tile would answer and (with `--launch`) whether the
// click actually reaches GIO.
//
// It is the "you click an icon and it leads where it is supposed to" check for
// the Calendar tile on an image that ships another desktop's calendar: the
// approved ids are GNOME's, the registry offers KDE's, and the capability pass
// is the only reason the tile can be offered at all. Run it twice on the same
// guest - before and after installing a `text/calendar` handler that declares
// the Calendar category - and the two lines are the test.
//
// Usage:
//   canopy-capability-registry-probe [label] [--launch] [--expect=<token>]
//
//   label          dock label to ask; default Calendar
//   --launch       call launch() after the refusal answer, and report it
//   --expect=TOK   exit 1 unless the refusal token is exactly TOK (`available`
//                  for an offered tile). Use it to pin the two directions:
//                  `--expect=not-installed` with no handler installed and
//                  `--expect=available --launch` after one is.
//
// Every line is prefixed `CAPABILITY_REGISTRY` so a log is greppable and a
// person can diff two runs without reading prose.

#include <QCoreApplication>
#include <QStringList>
#include <QTextStream>

#include <cstdio>
#include <string>

#include "SystemAppLauncher.h"

namespace {

QString describe(quintptr value)
{
    return QString::number(value);
}

QString sentenceFor(const SystemAppLauncher &launcher, const QString &label)
{
    return launcher.refusalSentence(label);
}

}  // namespace

int main(int argc, char **argv)
{
    QCoreApplication app(argc, argv);
    QTextStream out(stdout);
    QTextStream err(stderr);

    QString label = QStringLiteral("Calendar");
    bool doLaunch = false;
    QString expect;

    const QStringList args = app.arguments().mid(1);
    for (const QString &arg : args) {
        if (arg == QLatin1String("--launch"))
            doLaunch = true;
        else if (arg.startsWith(QLatin1String("--expect=")))
            expect = arg.mid(int(qstrlen("--expect=")));
        else if (arg.startsWith(QLatin1String("--")))
            err << "unknown option " << arg << "\n";
        else
            label = arg;
    }

#ifdef CANOPY_HAVE_GIO
    const QString gio = QStringLiteral("1");
#else
    const QString gio = QStringLiteral("0");
#endif
#ifdef CANOPY_RUST_LAUNCH
    const QString rust = QStringLiteral("1");
#else
    const QString rust = QStringLiteral("0");
#endif

    SystemAppLauncher launcher(true);
    const SystemAppLauncher::Refusal refusal = launcher.refusalFor(label);
    const QString token = SystemAppLauncher::refusalToken(refusal);
    const QString sentence = sentenceFor(launcher, label);
    const QStringList approved = SystemAppLauncher::candidatesFor(label);
    const QStringList capabilityIds = SystemAppLauncher::capabilityTokenIds(label);

    out << "CAPABILITY_REGISTRY gio=" << gio << " rust=" << rust
        << " label=" << label << "\n";
    out << "CAPABILITY_REGISTRY approved="
        << (approved.isEmpty() ? QStringLiteral("-") : approved.join(QLatin1Char(',')))
        << "\n";
    out << "CAPABILITY_REGISTRY capabilityIds="
        << (capabilityIds.isEmpty() ? QStringLiteral("-")
                                    : capabilityIds.join(QLatin1Char(',')))
        << "\n";
    out << "CAPABILITY_REGISTRY refusal token=" << token
        << " code=" << static_cast<int>(refusal)
        << " canLaunch=" << (launcher.canLaunch(label) ? 1 : 0)
        << " tileOffered=" << (launcher.tileOffered(label) ? 1 : 0)
        << " sentence=\"" << sentence << "\"\n";
    out.flush();

    bool launched = false;
    if (doLaunch) {
        launched = launcher.launch(label);
        out << "CAPABILITY_REGISTRY launch requested=" << (launched ? 1 : 0) << "\n";
        out.flush();
    }

    // The window-attribution half of the click: a capability entry has no
    // compiled row, so the dock's observer asks this table after its own rows
    // miss. A token that resolves to no label is a launched calendar the dock
    // could never raise; print the mapping the observer would see.
    for (const QString &id : capabilityIds) {
        QString stem = id;
        if (stem.endsWith(QLatin1String(".desktop")))
            stem.chop(int(qstrlen(".desktop")));
        const QString tokenStem = stem.section(QLatin1Char('.'), -1).toLower();
        const QString owner = SystemAppLauncher::capabilityAppForToken(tokenStem);
        out << "CAPABILITY_REGISTRY windowToken " << tokenStem << " -> "
            << (owner.isEmpty() ? QStringLiteral("-") : owner) << "\n";
    }
    out.flush();

    if (!expect.isEmpty() && token != expect) {
        err << "FAIL expected token " << expect << ", got " << token << "\n";
        return 1;
    }
    // An expected `available` must also have been offered, and a `--launch`
    // run must have reached GIO; anything else would be a tile that says it
    // can start and then cannot.
    if (expect == QLatin1String("available") && !launcher.tileOffered(label)) {
        err << "FAIL token is available but the tile is not offered\n";
        return 1;
    }
    if (doLaunch && !launched) {
        err << "FAIL launch() did not reach GIO\n";
        return 1;
    }
    return 0;
}
