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
// What proves WHICH table answered
// --------------------------------
// A byte-identical dump alone proves the two tables agree; it does not prove
// the ON build asked Rust, because a C++ literal that matches Rust produces the
// same bytes. So this probe also reads canopy_launch_candidates_reads() - a
// counter compiled into the Rust archive - before and after every
// candidatesFor() call, and fails unless it advanced by exactly one. The C++
// literal branch cannot advance a counter that lives in Rust, so with the
// option ON a matching dump plus a moved counter means the launcher's answer
// came from Rust. With the option OFF the check is #ifdef'd out and the dump is
// the literal's, which is what makes the two dumps a fair comparison rather
// than one side grading itself.
//
// What this still does NOT prove: that GIO resolves the same first id from the
// Rust row on a live session. The table is the vocabulary, not the launch, and
// this option does not touch the GIO path.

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
#ifdef CANOPY_RUST_LAUNCH
    unsigned long long reads = 0;
#endif
    for (const char *label : labels) {
#ifdef CANOPY_RUST_LAUNCH
        const unsigned long long readsBefore = canopy_launch_candidates_reads();
#endif
        const QStringList ids =
            SystemAppLauncher::candidatesFor(QString::fromUtf8(label));
#ifdef CANOPY_RUST_LAUNCH
        const unsigned long long readsAfter = canopy_launch_candidates_reads();
        // The counter is Rust's. One label must be one crossing: zero means
        // this build answered from its own literal, and more than one means
        // the launcher asks twice where the table call should be singular.
        if (readsAfter != readsBefore + 1) {
            std::printf("FAIL label=%s rust reads moved %llu, wanted 1\n", label,
                        readsAfter - readsBefore);
            ++failures;
        }
        reads += readsAfter - readsBefore;
#endif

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
#ifdef CANOPY_RUST_LAUNCH
    const unsigned long long trashBefore = canopy_launch_candidates_reads();
#endif
    const QStringList unknown =
        SystemAppLauncher::candidatesFor(QStringLiteral("Trash"));
    std::printf("label=Trash count=%d\n", int(unknown.size()));
    if (!unknown.isEmpty()) {
        std::printf("FAIL label=Trash answered ids\n");
        ++failures;
    }
#ifdef CANOPY_RUST_LAUNCH
    // A refusal is still a crossing: the table is asked and answers nothing,
    // which is different from the table never being asked.
    if (canopy_launch_candidates_reads() != trashBefore + 1) {
        std::printf("FAIL label=Trash did not cross the rust boundary\n");
        ++failures;
    }
    ++reads;
#endif

    if (rows != expectedRows) {
        std::printf("FAIL printed %d rows, wanted %d\n", rows, expectedRows);
        ++failures;
    }

#ifdef CANOPY_RUST_LAUNCH
    // One crossing per label, plus the Trash refusal. Printed rather than only
    // asserted so a reviewer can read the number in the log.
    std::printf("rust table reads: %llu (wanted %d)\n", reads, expectedRows + 1);
    if (reads != static_cast<unsigned long long>(expectedRows + 1)) {
        std::printf("FAIL the launcher did not read Rust once per label\n");
        ++failures;
    }
#endif

    if (failures != 0) {
        std::printf("TABLE_PROBE_FAIL: %d\n", failures);
        return 1;
    }
    std::printf("TABLE_PROBE_PASS: %d rows\n", rows);
    return 0;
}
