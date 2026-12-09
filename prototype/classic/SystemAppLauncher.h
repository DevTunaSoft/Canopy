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
    // Why a dock tile cannot be launched right now. The launcher, and nothing
    // else, decides this: a refusal card that guessed "not installed" for a
    // program that exists would be telling the person something false.
    //   None          a candidate exists and this session may start it
    //   NotInstalled  no allowlisted desktop entry exists on this machine
    //   HiddenEntry   an allowlisted entry exists, but GIO reports it should
    //                 not be shown in this session (NoDisplay, Hidden, or an
    //                 OnlyShowIn that excludes this desktop) - the program is
    //                 present and the session is excluding it, which is not
    //                 the same fact as absence and may not be said as one
    //   Disabled      this process was not opted in to launching anything
    //   Unsupported   the build has no desktop-entry support at all
    enum class Refusal { None, NotInstalled, HiddenEntry, Disabled, Unsupported };

    explicit SystemAppLauncher(bool enabled, QObject *parent = nullptr);

    Q_INVOKABLE bool canLaunch(const QString &dockName) const;
    bool isEnabled() const { return m_enabled; }

    // The single truthful answer behind canLaunch(). canLaunch() is defined
    // as `refusalFor(name) == Refusal::None`, so the boolean the QML gate uses
    // and the sentence a refusal card shows cannot disagree.
    Refusal refusalFor(const QString &dockName) const;
    static QString refusalToken(Refusal refusal);

    // The closed desktop-id vocabulary for one dock label, in launch order.
    // Public so the opt-in table probe can ask the shipped launcher rather
    // than a copy of it; the click path reaches it only through
    // refusalFor()/launch(), which add no input of their own.
    static QStringList candidatesFor(const QString &dockName);

    // The same answer, for QML. Every surface that explains why a tile did
    // not start reads this instead of guessing from a boolean: `canLaunch()`
    // is false for "not installed", "launching is off" and "no entry support",
    // and a sentence composed from that boolean cannot tell them apart.
    Q_INVOKABLE QString refusal(const QString &dockName) const {
        return refusalToken(refusalFor(dockName));
    }

public slots:
    // Slot form lets the frozen dock's existing `activated` signal connect
    // from C++ without changing any visual QML bytes.
    bool launch(const QString &dockName) const;

    // Opens one URI with the named dock app. The URI must pass SafeUriOpen
    // (http, https, mailto only) before GIO is touched; it is handed over as a
    // URI list, never through a shell or an argv string.
    Q_INVOKABLE bool launchUri(const QString &dockName, const QString &uri) const;

private:
    bool m_enabled;
};
