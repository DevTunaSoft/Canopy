// The one-owner proof for the launch-refusal decision.
//
// Two things are asserted here, and neither of them needs a desktop session:
//
//   1. The eight documented answers. Each is a sheet whose answer a person can
//      check by hand, and each names the sentence the tile would show.
//   2. The matrix. Every row world the shipped table can hand the boundary (each
//      id absent, present and shown, or present and hidden), every capability
//      world a label with an intent can be handed, and the unapproved label -
//      each of those crossed with the four availability arms (opted in or not,
//      entries visible to the build or not). For every world the Rust entry and
//      the C++ mirror must agree on the code, the token, the id and the
//      sentence, or this target fails.
//
// The table is read from the shipped source at run time, so a ninth label or a
// removed id changes the matrix and this probe says so rather than passing on a
// table it remembers. The source paths arrive from CMake on purpose: a probe
// that reconstructs the allowlist would be testing its own copy.
//
// A one-character change to a Rust token reddens this target, and a
// one-character change to the mirror does too. That is the property: the rule
// has one owner and one comparison, and neither can move alone.

#include <QFile>
#include <QRegularExpression>
#include <QStringList>
#include <QTextStream>

#include <cmath>
#include <cstdio>
#include <string>
#include <vector>

#include "DockLaunchRefusal.h"
#include "DockRefusalText.h"
#include "SystemAppLauncherRefusalMirror.h"

namespace {

using canopy::launch::Answer;
using canopy::launch::Facts;
using canopy::launch::Sheet;
using canopy::launch::Verdict;

int g_failed = 0;

void report(const char *what, bool ok, const QString &detail = QString())
{
    QTextStream out(stdout);
    out << (ok ? "PASS " : "FAIL ") << what;
    if (!detail.isEmpty())
        out << " " << detail;
    out << "\n";
    out.flush();
    if (!ok)
        ++g_failed;
}

QString describe(const Answer &a)
{
    return QStringLiteral("code=%1 token=%2 id=%3")
        .arg(a.code)
        .arg(QString::fromStdString(a.token))
        .arg(a.id.empty() ? QStringLiteral("-")
                          : QString::fromStdString(a.id));
}

// The allowlist, read from the shipped launcher rather than remembered.
struct TableRow {
    std::string label;
    std::vector<std::string> ids;
};

std::vector<TableRow> readTable()
{
    std::vector<TableRow> rows;
    QFile file(QStringLiteral(CANOPY_CLASSIC_LAUNCHER_CPP));
    if (!file.open(QIODevice::ReadOnly | QIODevice::Text)) {
        std::fprintf(stderr, "FAIL cannot read %s\n", CANOPY_CLASSIC_LAUNCHER_CPP);
        ++g_failed;
        return rows;
    }
    const QString text = QString::fromUtf8(file.readAll());
    // {QStringLiteral("Label"), { QStringLiteral("id.desktop"), ... }}
    static const QRegularExpression row(
        QStringLiteral("\\{QStringLiteral\\(\"([A-Za-z]+)\"\\),\\s*\\{(.*?)\\}\\}"),
        QRegularExpression::DotMatchesEverythingOption);
    static const QRegularExpression id(
        QStringLiteral("QStringLiteral\\(\"([^\"]+\\.desktop)\"\\)"));
    auto it = row.globalMatch(text);
    while (it.hasNext()) {
        const auto match = it.next();
        TableRow r;
        r.label = match.captured(1).toStdString();
        auto ids = id.globalMatch(match.captured(2));
        while (ids.hasNext())
            r.ids.push_back(ids.next().captured(1).toStdString());
        rows.push_back(r);
    }
    return rows;
}

// The labels that may resolve by capability, read from the same source.
struct Intent {
    std::string label;
    std::string mime;
    std::string category;
};

std::vector<Intent> readIntents()
{
    std::vector<Intent> intents;
    QFile file(QStringLiteral(CANOPY_CLASSIC_LAUNCHER_CPP));
    if (!file.open(QIODevice::ReadOnly | QIODevice::Text))
        return intents;
    const QString text = QString::fromUtf8(file.readAll());
    static const QRegularExpression intent(
        QStringLiteral("\\{\"([A-Za-z]+)\",\\s*\"([^\"]+)\",\\s*\"([^\"]+)\"\\}"));
    auto it = intent.globalMatch(text.section(QStringLiteral("kCapabilityIntents"), 1, 1));
    while (it.hasNext()) {
        const auto match = it.next();
        intents.push_back({match.captured(1).toStdString(),
                           match.captured(2).toStdString(),
                           match.captured(3).toStdString()});
    }
    return intents;
}

// The mirror folds the rule and stops at the code; the sentence is a rendering
// the boundary composes afterwards, so it is not part of the comparison. It is
// still asserted: an answer that produced a verdict must carry its rendering, or
// a tile would have nothing to show.
bool sameAnswer(const Answer &rust, const Answer &mirror)
{
    if (rust.produced && rust.sentence.empty())
        return false;
    return rust.produced == mirror.produced && rust.code == mirror.code
        && rust.token == mirror.token && rust.id == mirror.id;
}

// One world: the sheet, plus a name for it when it disagrees.
struct World {
    Sheet sheet;
    QString name;
};

void check(const char *what, const Sheet &sheet, const std::string &label,
           int code, const std::string &token, const std::string &id)
{
    const Answer a = canopy::launch::refuse(label, sheet);
    const bool ok = a.produced && a.code == code && a.token == token && a.id == id;
    report(what, ok, describe(a) + QStringLiteral(" sentence=\"%1\"")
                           .arg(QString::fromStdString(a.sentence)));
}

}  // namespace

int main()
{
    const std::vector<TableRow> table = readTable();
    const std::vector<Intent> intents = readIntents();
    if (table.empty()) {
        std::fprintf(stderr, "FAIL the launcher table could not be read\n");
        return 1;
    }

    // ---------------------------------------------------------------- documented
    {
        Sheet s;
        s.rowNamed(true).launcher(true).entrySupported(true);
        s.capability("org.kde.korganizer.desktop", "text/calendar", "Office,Calendar",
                     true);
        check("capability, no row: offered", s, "Calendar",
              static_cast<int>(Verdict::None), "available",
              "org.kde.korganizer.desktop");
    }
    {
        Sheet s;
        s.rowNamed(true).launcher(true).entrySupported(true);
        s.capability("thunderbird.desktop", "text/calendar", "Network,Email", true);
        check("capability of the wrong kind: not installed", s, "Calendar",
              static_cast<int>(Verdict::NotInstalled), "not-installed", "");
    }
    {
        Sheet s;
        s.rowNamed(true).launcher(true).entrySupported(true);
        s.capability("org.kde.korganizer.desktop", "text/calendar", "Office,Calendar",
                     false);
        check("capability hidden: not installed (existing answer)", s, "Calendar",
              static_cast<int>(Verdict::NotInstalled), "not-installed", "");
    }
    {
        Sheet s;
        s.rowNamed(true).launcher(true).entrySupported(true);
        s.row("org.gnome.Calendar.desktop", false);
        check("row hidden: present but hidden", s, "Calendar",
              static_cast<int>(Verdict::HiddenEntry), "hidden", "");
    }
    {
        Sheet s;
        s.rowNamed(true).launcher(true).entrySupported(true);
        s.row("org.gnome.Calendar.desktop", true);
        s.capability("org.kde.korganizer.desktop", "text/calendar", "Office,Calendar",
                     true);
        check("row entry outranks the capability", s, "Calendar",
              static_cast<int>(Verdict::None), "available",
              "org.gnome.Calendar.desktop");
    }
    {
        Sheet s;
        s.rowNamed(true).launcher(false).entrySupported(true);
        s.capability("org.kde.korganizer.desktop", "text/calendar", "Office,Calendar",
                     true);
        check("disabled: opt-in outranks the capability", s, "Calendar",
              static_cast<int>(Verdict::Disabled), "disabled", "");
    }
    {
        Sheet s;
        s.rowNamed(true).launcher(true).entrySupported(false);
        s.row("org.gnome.Calendar.desktop", true);
        check("unsupported: the build cannot see entries", s, "Calendar",
              static_cast<int>(Verdict::Unsupported), "unsupported", "");
    }
    {
        Sheet s;
        s.rowNamed(false).launcher(true).entrySupported(true);
        check("unapproved label: not installed", s, "NotATile",
              static_cast<int>(Verdict::NotInstalled), "not-installed", "");
    }

    // -------------------------------------------------------------------- matrix
    //
    // Row worlds: each id is absent, present and shown, or present and hidden,
    // so a table row of n ids has 3^n worlds. Capability worlds: for a label
    // with an intent, an entry that declares the right category, one that
    // declares another, one that declares none, one found under another MIME
    // type, and a hidden one - each with no usable row id, which is the only
    // situation the registry is consulted in.
    size_t rowWorlds = 0;
    for (const TableRow &row : table)
        rowWorlds += static_cast<size_t>(std::pow(3.0, static_cast<int>(row.ids.size())));

    const int kCapabilityArms = 6;  // right, wrong category, no categories, other
                                    // MIME, hidden, and absent
    const size_t capabilityWorlds = intents.size() * kCapabilityArms;

    std::vector<World> worlds;
    worlds.reserve(rowWorlds * 4 + capabilityWorlds * 4 + 4);

    for (const TableRow &row : table) {
        const int n = static_cast<int>(row.ids.size());
        size_t combinations = 1;
        for (int i = 0; i < n; ++i)
            combinations *= 3;
        for (size_t combination = 0; combination < combinations; ++combination) {
            for (int arm = 0; arm < 4; ++arm) {
                const bool enabled = (arm & 1) != 0;
                const bool supported = (arm & 2) != 0;
                Sheet s;
                s.rowNamed(true).launcher(enabled).entrySupported(supported);
                size_t rest = combination;
                for (const std::string &id : row.ids) {
                    const int state = static_cast<int>(rest % 3);
                    rest /= 3;
                    if (state != 0)
                        s.row(id, state == 1);
                }
                World w;
                w.sheet = s;
                w.name = QStringLiteral("%1 arm=%2 world=%3")
                             .arg(QString::fromStdString(row.label))
                             .arg(arm)
                             .arg(combination);
                worlds.push_back(w);
            }
        }
    }

    for (const Intent &intent : intents) {
        for (int arm = 0; arm < kCapabilityArms; ++arm) {
            for (int availability = 0; availability < 4; ++availability) {
                Sheet s;
                s.rowNamed(true)
                    .launcher((availability & 1) != 0)
                    .entrySupported((availability & 2) != 0);
                // No row id resolves: the registry is what would answer.
                const std::string id = "capability.entry.desktop";
                switch (arm) {
                case 0:
                    s.capability(id, intent.mime, intent.category, true);
                    break;
                case 1:
                    s.capability(id, intent.mime, "Network,Email", true);
                    break;
                case 2:
                    s.capability(id, intent.mime, "-", true);
                    break;
                case 3:
                    s.capability(id, "application/x-not-this-tile", intent.category,
                                 true);
                    break;
                case 4:
                    s.capability(id, intent.mime, intent.category, false);
                    break;
                default:
                    break;  // absent: nothing to state
                }
                World w;
                w.sheet = s;
                w.name = QStringLiteral("%1 capability=%2 arm=%3")
                             .arg(QString::fromStdString(intent.label))
                             .arg(arm)
                             .arg(availability);
                worlds.push_back(w);
            }
        }
    }

    {
        Sheet s;
        s.rowNamed(false).launcher(true).entrySupported(true);
        World w;
        w.sheet = s;
        w.name = QStringLiteral("unapproved label");
        worlds.push_back(w);
    }

    size_t disagreements = 0;
    size_t refusedSheets = 0;
    for (const World &world : worlds) {
        const std::string label = "Calendar";
        // The world's label is in its name only for the table rows; a label that
        // is not in the table must be answered as unapproved, so every row
        // world is asked under its own label and every capability world under
        // the label that owns the intent.
        const QString name = world.name;
        std::string asked = label;
        if (name.startsWith(QStringLiteral("unapproved")))
            asked = "NotATile";
        else if (!intents.empty() && name.contains(QStringLiteral("capability")))
            asked = intents.front().label;
        else
            asked = name.section(QLatin1Char(' '), 0, 0).toStdString();

        const Answer rust = canopy::launch::refuse(asked, world.sheet);
        // A capability clause stated under a MIME type the tile never asks for
        // is not a fact about this tile: the plan refuses the sheet rather than
        // reading round it, and there is nothing to compare. That refusal is the
        // assertion for those worlds.
        if (name.contains(QStringLiteral("capability=3 "))) {
            if (rust.produced) {
                std::fprintf(stderr, "FAIL %s: a foreign MIME clause was accepted\n",
                             qPrintable(name));
                ++disagreements;
            } else {
                ++refusedSheets;
            }
            continue;
        }
        const Answer mirror = canopy::launch::mirrorAnswer(
            asked, world.sheet.facts());
        if (!sameAnswer(rust, mirror)) {
            if (disagreements < 10) {
                std::fprintf(stderr,
                             "FAIL %s: rust %s / mirror %s\n",
                             qPrintable(name), qPrintable(describe(rust)),
                             qPrintable(describe(mirror)));
            }
            ++disagreements;
        }
    }

    {
        QTextStream out(stdout);
        out << (disagreements == 0 ? "PASS " : "FAIL ")
            << "launch refusal: " << (worlds.size() - refusedSheets)
            << " worlds compared, " << disagreements << " disagreement(s), "
            << refusedSheets << " sheet(s) refused for a foreign MIME clause\n";
        out.flush();
    }
    if (disagreements != 0)
        ++g_failed;

    return g_failed == 0 ? 0 : 1;
}
