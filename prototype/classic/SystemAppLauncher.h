#pragma once

#include <QObject>
#include <QString>
#include <QStringList>

// Host-owned, opt-in launching of named Linux desktop applications.
// Uses the system's GIO desktop database (no shell, no user-provided Exec).
// Prototype only: this is NOT a Canopy session, app index or sandbox.
class SystemAppLauncher final : public QObject {
    Q_OBJECT
public:
    explicit SystemAppLauncher(bool enabled, QObject *parent = nullptr);

    Q_INVOKABLE bool canLaunch(const QString &dockName) const;
    bool isEnabled() const { return m_enabled; }

public slots:
    // Slot form lets the frozen dock's existing `activated` signal connect
    // from C++ without changing any visual QML bytes.
    bool launch(const QString &dockName) const;

    // Opens one URI with the named dock app. The URI must pass SafeUriOpen
    // (http, https, mailto only) before GIO is touched; it is handed over as a
    // URI list, never through a shell or an argv string.
    Q_INVOKABLE bool launchUri(const QString &dockName, const QString &uri) const;

    // Terminal intent.
    //
    // Why this exists: GIO's desktop-entry allowlist resolves nothing for
    // Terminal in a Plasma 6 session that has a terminal binary installed but
    // no matching .desktop file (observed: konsole installed, dock click
    // reported "Terminal could not be launched" and popped the application
    // launcher as an error surface). launch("Terminal") therefore keeps the
    // GIO entry as its first choice and then resolves a real terminal binary
    // through an explicit, ordered, read-only probe shaped exactly like
    // FileManagerBackend's file-manager probe: a fixed name table resolved
    // against sanitized absolute PATH entries, requiring a real executable.
    // The resolved absolute path is spawned with an empty argv list and no
    // shell; no dock label, QML property or caller string becomes a command.
    Q_INVOKABLE bool terminalAvailable() const;   // probe only, starts nothing
    Q_INVOKABLE QString terminalLabel() const;    // resolved binary basename
    Q_INVOKABLE QString terminalReason() const;   // stable, path-free disclosure
    Q_INVOKABLE QStringList probedTerminalNames() const;

    // Test seam: the ordered terminal name table. No runtime caller supplies it.
    static QStringList orderedTerminalPrograms();

private:
    static QStringList candidatesFor(const QString &dockName);
    static QStringList searchDirectories();
    static QStringList fileNamesFor(const QString &program);
    static QString resolveTerminal(const QStringList &directories,
                                   const QString &program,
                                   bool *presentButNotExecutable);
    static QString resolvedTerminalPath(bool *presentButNotExecutable);
    bool launchTerminal() const;
    bool m_enabled;
};
