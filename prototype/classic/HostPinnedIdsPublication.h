#ifndef CANOPY_HOST_PINNED_IDS_PUBLICATION_H
#define CANOPY_HOST_PINNED_IDS_PUBLICATION_H

// CDX-FIX-PINS-01 — read-only publication shim for the approved dock pin IDs.
//
// The compiled Classic host already registers `canopyDockPopulation` as a
// narrow, read-only bridge (offered()/withheldSentence()). Main.qml reads
// `canopyDockPopulation.pinnedIds` to feed the merged native pin composer. This
// shim supplies that one missing property from the IDs the owner already
// approved: the eight ordered labels shared by the host's approvedDockLabels()
// and Main.qml's frozen approvedDockCandidates. It does not define a new pin
// table, does not read a user store, does not write a file and does not expose
// a mutator. Publishing the same eight IDs in the same order leaves the
// approved composition unchanged while exercising the pin path.
//
// Adoption is one host-side call after the existing canopyDockPopulation
// context registration and before engine.load():
//     canopy_host_pinned_ids::publish(engine.rootContext());
// main.cpp is owned elsewhere and is intentionally untouched here.

#include <QObject>
#include <QQmlContext>
#include <QString>
#include <QStringList>
#include <QVariant>

namespace canopy_host_pinned_ids {

constexpr int kMaxPublishedPins = 64;

// The approved dock order, already present in the compiled host and the
// owner-frozen QML candidate list. Read-only snapshot; no new pin values.
inline QStringList approvedPinnedIds()
{
    return {QStringLiteral("Browser"), QStringLiteral("Mail"),
            QStringLiteral("Files"), QStringLiteral("Calendar"),
            QStringLiteral("Photos"), QStringLiteral("Music"),
            QStringLiteral("Terminal"), QStringLiteral("Settings")};
}

// A bounded, duplicate-free view of that snapshot. A malformed entry can
// never widen or duplicate the composed dock row.
inline QStringList publishedPinnedIds()
{
    const QStringList approved = approvedPinnedIds();
    QStringList out;
    for (const QString &id : approved) {
        if (id.isEmpty() || out.contains(id)
                || out.size() >= kMaxPublishedPins)
            continue;
        out.append(id);
    }
    return out;
}

// Publish onto the population object the host already registered. The dynamic
// property is written once, before the QML engine loads, and has no setter or
// change signal: QML can read the list but no caller can mutate a pin through
// this shim. Returns false when there is no bridge to publish onto.
inline bool publish(QQmlContext *context)
{
    if (!context)
        return false;
    QObject *population = context->contextProperty(
        QStringLiteral("canopyDockPopulation")).value<QObject *>();
    if (!population)
        return false;
    const QStringList ids = publishedPinnedIds();
    population->setProperty("pinnedIds", QVariant::fromValue(ids));
    return population->property("pinnedIds").toStringList() == ids;
}

}  // namespace canopy_host_pinned_ids

#endif  // CANOPY_HOST_PINNED_IDS_PUBLICATION_H
