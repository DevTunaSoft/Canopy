// Prints the launch table exactly as the shipped launcher answers it.
//
// Built with CANOPY_RUST_LAUNCH (CMake target canopy-rust-launch-table-probe)
// SystemAppLauncher::candidatesFor() reads rust/canopy-launch through the C
// face; built without the definition the same translation unit reads its own
// literal. Both builds print the same format, so the two dumps must be
// byte-identical - that is the proof that the option moves the table without
// moving the behaviour. The Rust side is additionally checked against the C
// face here, id for id and in order, because a shared table read two ways is
// still two reads that can disagree.
//
// What this does NOT prove: that the ON build consulted Rust. Only changing a
// Rust id, rebuilding ON, and seeing this dump change does that (see the PR
// body's mutation record). A dump that matches proves the two agree, not which
// one spoke.

#include <cstdio>

#include <QString>
#include <QStringList>

#include "SystemAppLauncher.h"
#ifdef CANOPY_RUST_LAUNCH
#include "canopy_launch.h"
#endif

namespace {

int failures = 0;

} // namespace

int main() {
    const char *labels[] = {"Browser", "Mail", "Files", "Calendar",
                            "Photos", "Music", "Terminal", "Settings"};
    const int expectedRows = int(sizeof labels / sizeof labels[0]);

#ifdef CANOPY_RUST_LAUNCH
    std::fprintf(stderr, "table source: rust/canopy-launch via canopy_launch.h\n");
#else
    std::fprintf(stderr, "table source: SystemAppLauncher.cpp literal\n");
#endif

    int rows = 0;
    for (const char *label : labels) {
        const QStringList ids =
            SystemAppLauncher::candidatesFor(QString::fromUtf8(label));

        if (ids.isEmpty()) {
            std::printf("FAIL label=%s answers no ids\n", label);
            ++failures;
        }

#ifdef CANOPY_RUST_LAUNCH
        // The same table through the C face, compared to the launcher's answer.
        // A row the boundary truncated would answer -1; a row it reordered
        // would differ here.
        char table[1024];
        const int count = canopy_launch_candidates(label, table, sizeof table);
        const QStringList direct =
            count < 0
                ? QStringList()
                : QString::fromUtf8(table).split(QLatin1Char('\n'),
                                                 Qt::SkipEmptyParts);
        if (count != int(ids.size()) || direct != ids) {
            std::printf("FAIL label=%s launcher=%d c-face=%d\n", label,
                        int(ids.size()), count);
            ++failures;
        }
#endif

        std::printf("label=%s count=%d\n", label, int(ids.size()));
        for (const QString &id : ids)
            std::printf("  %s\n", id.toUtf8().constData());
        ++rows;
    }

    // A label the table does not name has no ids. Trash is a location, not an
    // application, and is the one label the dock never sends here.
    const QStringList unknown =
        SystemAppLauncher::candidatesFor(QStringLiteral("Trash"));
    std::printf("label=Trash count=%d\n", int(unknown.size()));
    if (!unknown.isEmpty()) {
        std::printf("FAIL label=Trash answered ids\n");
        ++failures;
    }

    if (rows != expectedRows) {
        std::printf("FAIL printed %d rows, wanted %d\n", rows, expectedRows);
        ++failures;
    }

    if (failures != 0) {
        std::printf("TABLE_PROBE_FAIL: %d\n", failures);
        return 1;
    }
    std::printf("TABLE_PROBE_PASS: %d rows\n", rows);
    return 0;
}
