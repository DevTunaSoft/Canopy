#pragma once

#include <QList>
#include <QObject>
#include <QString>
#include <QStringList>

// Ordered, read-only probe for a real Linux file-manager backend.
//
// Why this exists: the Files window used to decide availability from one fixed
// GIO desktop-entry allowlist (nemo, nautilus, thunar). A Plasma 6 session with
// Dolphin installed therefore rendered "File manager unavailable" next to a
// perfectly usable file manager: the affordance was disabled by a missing entry,
// not by a missing backend.
//
// This probe answers one question honestly: is there any backend on this
// machine that the host can actually start? It walks a fixed, ordered list of
// program names (never caller text), resolves each one to an absolute path on
// PATH, and requires the file to be a real executable. Launching uses that same
// resolved absolute path with an argv list and no shell; the only argument ever
// passed is the process's own home directory, so no QML or user string can
// reach a command line.
//
// It deliberately does not duplicate the GIO desktop-entry path: when GIO
// resolves the "Files" label the existing SystemAppLauncher bridge stays
// authoritative and this backend is not consulted.
class FileManagerBackend final : public QObject {
    Q_OBJECT
public:
    explicit FileManagerBackend(bool enabled, QObject *parent = nullptr);

    bool isEnabled() const { return m_enabled; }

    // Ordered probe. Starts no process and writes nothing.
    Q_INVOKABLE bool available() const;
    // Display name of the resolved backend ("Dolphin", "system file manager"),
    // empty when nothing usable was found.
    Q_INVOKABLE QString backendLabel() const;
    // Stable, fixed-vocabulary explanation that names every probed program.
    // Never contains a filesystem path of the user's data.
    Q_INVOKABLE QString reason() const;
    // The ordered program names that reason() reports, for contracts and tests.
    Q_INVOKABLE QStringList probedNames() const;

    // Opens the resolved backend at the process's own home directory.
    // Returns true only when the OS accepted the spawn request; it never claims
    // that a window actually appeared.
    Q_INVOKABLE bool open();

    // Test seam: the ordered allowlist. No runtime caller supplies this.
    static QStringList orderedProgramNames();

private:
    struct Candidate {
        QString program;
        QString label;
        bool needsDirectory;
    };
    struct Probe {
        QString program;
        QString label;
        QString path;
        bool presentButNotExecutable = false;
    };

    static QList<Candidate> candidates();
    static QStringList searchDirectories();
    static QStringList fileNamesFor(const QString &program);
    static QString resolveProgram(const QStringList &directories,
                                  const QString &program,
                                  bool *presentButNotExecutable);
    QList<Probe> probe() const;

    bool m_enabled;
};
