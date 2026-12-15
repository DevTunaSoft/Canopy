#pragma once

#include <QList>
#include <QObject>
#include <QString>
#include <QStringList>

#include "LaunchOutcome.h"

// Ordered, read-only probe for a real Linux terminal binary.
//
// Why this exists: the Terminal dock tile asked GIO for a desktop entry and
// nothing else. A Plasma 6 session with konsole installed but no usable
// konsole.desktop entry therefore resolved nothing, so the tile reported
// "Terminal could not be launched" and the application launcher was opened as
// its error surface (see the native acceptance report, D4).
//
// This probe answers one question honestly: is there a terminal program on this
// machine that the host can actually start? It walks a fixed, ordered name
// table (never caller text), resolves each name to an absolute path on PATH,
// and requires the file to be a real executable. Launching uses that same
// resolved absolute path with an empty argv list and no shell, so no QML
// property, dock label, URI or other caller string can reach a command line.
//
// The shape deliberately mirrors FileManagerBackend: same PATH sanitisation
// (empty and relative entries skipped, no working-directory search), same
// "a real executable or nothing" rule, same name-level reason text that never
// echoes a filesystem path.
class TerminalBackend final : public QObject {
    Q_OBJECT
public:
    explicit TerminalBackend(bool enabled, QObject *parent = nullptr);

    bool isEnabled() const { return m_enabled; }

    // Ordered probe. Starts no process and writes nothing.
    Q_INVOKABLE bool available() const;
    // Basename of the resolved program ("konsole"), empty when nothing usable
    // was found.
    Q_INVOKABLE QString backendLabel() const;
    // Stable, fixed-vocabulary explanation that names every probed program.
    // Never contains a filesystem path.
    //
    // After a failed open() this is the cause of *that* attempt, not a status
    // summary: a card that says "Terminal unavailable - Terminal backend
    // ready: konsole" contradicts itself, which is the same class of lie as
    // a refusal that names a condition the code never checked.
    Q_INVOKABLE QString reason() const;
    // The probe's current state, ignoring any earlier failed attempt.
    QString statusReason() const;
    // The ordered program names that reason() reports, for contracts and tests.
    Q_INVOKABLE QStringList probedNames() const;

    // Starts the resolved terminal with no arguments.
    // Returns LaunchOutcome::Started only when the spawn was accepted AND the
    // child was still alive after one bounded wait (LaunchObservation), with
    // its pid. An accepted spawn whose child exited during that wait is
    // Accepted -- never Started -- and nothing here claims a window appeared.
    LaunchOutcome open();

    // Test seam: the ordered allowlist. No runtime caller supplies it.
    static QStringList orderedProgramNames();

private:
    struct Candidate {
        QString program;
    };
    struct Probe {
        QString program;
        QString path;
        bool presentButNotExecutable = false;
    };

    static QList<Candidate> candidates();
    static QStringList searchDirectories();
    static QStringList fileNamesFor(const QString &program);
    static QString resolveProgram(const QStringList &directories,
                                  const QString &program,
                                  bool *presentButNotExecutable);
    static Probe probeFirst();

    bool m_enabled;
    // Cause of the most recent failed open(), cleared by a successful one.
    // reason() reports it instead of a status summary so the dock card can
    // never say "unavailable - backend ready".
    QString m_lastFailure;
};
