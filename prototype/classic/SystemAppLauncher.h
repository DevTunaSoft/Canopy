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
    // Why a dock tile cannot be launched right now. The launcher, and nothing
    // else, decides this: a refusal card that guessed "not installed" for a
    // program that exists would be telling the person something false.
    //   None          a candidate exists and this session may start it
    //   NotInstalled  no allowlisted desktop entry exists on this machine
    //   Disabled      this process was not opted in to launching anything
    //   Unsupported   the build has no desktop-entry support at all
    enum class Refusal { None, NotInstalled, Disabled, Unsupported };

    explicit SystemAppLauncher(bool enabled, QObject *parent = nullptr);

    Q_INVOKABLE bool canLaunch(const QString &dockName) const;
    bool isEnabled() const { return m_enabled; }

    // The single truthful answer behind canLaunch(). canLaunch() is defined
    // as `refusalFor(name) == Refusal::None`, so the boolean the QML gate uses
    // and the sentence a refusal card shows cannot disagree.
    Refusal refusalFor(const QString &dockName) const;
    static QString refusalToken(Refusal refusal);

    // The same answer, for QML. Every surface that explains why a tile did
    // not start reads this instead of guessing from a boolean: `canLaunch()`
    // is false for "not installed", "launching is off" and "no entry support",
    // and a sentence composed from that boolean cannot tell them apart.
    Q_INVOKABLE QString refusal(const QString &dockName) const {
        return refusalToken(refusalFor(dockName));
    }

    // What one launch attempt can actually prove. g_app_info_launch() returns
    // TRUE when the request was accepted (it hands off to D-Bus activation or
    // to the desktop entry's own launcher) and reports no pid. This launch is
    // therefore observed by name instead: the process name is resolved from
    // the same GAppInfo that was launched, and one bounded scan of the process
    // table after the request decides whether a matching live process was
    // there. Started means that process was seen; Accepted means the request
    // left and nothing matched it; Requested means the entry named no program
    // to watch. Every dock log branches on this.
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
