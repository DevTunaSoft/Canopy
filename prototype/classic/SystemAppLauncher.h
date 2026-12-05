#pragma once

#include <QObject>
#include <QString>
#include <QStringList>

#include "LaunchOutcome.h"

// Host-owned, opt-in launching of named Linux desktop applications.
// Uses the system's GIO desktop database (no shell, no user-provided Exec).
// Prototype only: this is NOT a Canopy session, app index or sandbox.
class SystemAppLauncher final : public QObject {
    Q_OBJECT
public:
    explicit SystemAppLauncher(bool enabled, QObject *parent = nullptr);

    Q_INVOKABLE bool canLaunch(const QString &dockName) const;
    bool isEnabled() const { return m_enabled; }

    // What one launch attempt can actually prove. GIO cannot reach
    // LaunchOutcome::Started: g_app_info_launch() returns TRUE when the
    // request was accepted (it hands off to D-Bus activation or to the
    // desktop entry's own launcher) and reports no pid, so an accepted
    // launch is Accepted, never Started. Every dock log branches on this.
    LaunchOutcome launchOutcome(const QString &dockName) const;

public slots:
    // Frozen-QML adapter. Four byte-pinned QML call sites ask one question --
    // "did the request go through" -- and that question is answerable here:
    // true means Accepted or Started, never that a window appeared. It is
    // never used to claim a start; every dock activation goes through
    // launchOutcome() instead.
    bool launch(const QString &dockName) const;

    // Opens one URI with the named dock app. The URI must pass SafeUriOpen
    // (http, https, mailto only) before GIO is touched; it is handed over as a
    // URI list, never through a shell or an argv string.
    Q_INVOKABLE bool launchUri(const QString &dockName, const QString &uri) const;

private:
    static QStringList candidatesFor(const QString &dockName);
    bool m_enabled;
};
