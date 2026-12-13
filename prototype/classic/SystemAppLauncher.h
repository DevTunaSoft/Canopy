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
    //   HiddenEntry   an allowlisted entry exists, but GIO reports it should
    //                 not be shown in this session (NoDisplay, Hidden, or an
    //                 OnlyShowIn that excludes this desktop) - the program is
    //                 present and the session is excluding it, which is not
    //                 the same fact as absence and may not be said as one
    //   Disabled      this process was not opted in to launching anything
    //   Unsupported   the build has no desktop-entry support at all
    //
    // The values are the answer rust/canopy-launch's plan entry returns; this
    // class maps them and decides none of them. refusalFor() gathers the facts
    // it can observe (which row ids resolve, which the session hides, which
    // registry entries declare the tile's category) and the fold that reads them
    // is compiled in one place: the plan entry, or - with CANOPY_RUST_LAUNCH=OFF
    // - SystemAppLauncherRefusalMirror.cpp, which is never in a Rust build.
    enum class Refusal { None, NotInstalled, HiddenEntry, Disabled, Unsupported };

    // What the desktop database says about one allowlisted id. The launcher
    // decides this from the entry's own `[Desktop Entry]` group, because
    // g_desktop_app_info_new() cannot answer it: GLib returns NULL for every
    // `Hidden=true` entry, which makes "GIO would not give me an object" mean
    // both "no file" and "the file says Hidden" - the exact conflation that
    // produced "is not installed on this system" for a program that is here.
    //   Absent   no desktop file with this id exists in any XDG data directory
    //   Hidden   a file exists and this session does not show it (Hidden,
    //            NoDisplay, or an OnlyShowIn/NotShowIn that excludes it), or
    //            it exists but GIO will not materialise it
    //   Visible  a file exists, its keys show it, and GIO agrees it may start
    enum class Presence { Absent, Hidden, Visible };

    explicit SystemAppLauncher(bool enabled, QObject *parent = nullptr);

    // The presence fact behind refusalFor(), for one desktop id. Public so the
    // launcher's own truth table and the fake-GIO fixture can assert the fact
    // instead of inferring it from a refusal token.
    static Presence presenceFor(const QString &desktopId);

    Q_INVOKABLE bool canLaunch(const QString &dockName) const;
    bool isEnabled() const { return m_enabled; }

    // Whether the dock should offer this label at all on this machine.
    //
    // False only when the launcher can prove the label has no destination: no
    // approved desktop id and no capability candidate resolves to an entry this
    // session may start (absent, or present and excluded). A tile in that state
    // has nothing to lead to, so the dock does not draw it.
    //
    // True when a candidate exists, and also when launching is switched off or
    // this build cannot see the desktop registry at all. "Not opted in" and "I
    // cannot tell" are not absence; a dock that shrank on either would be
    // hiding a fact the launcher does not hold.
    Q_INVOKABLE bool tileOffered(const QString &dockName) const;

    // The single truthful answer behind canLaunch(). canLaunch() is defined
    // as `refusalFor(name) == Refusal::None`, so the boolean the QML gate uses
    // and the sentence a refusal card shows cannot disagree.
    Refusal refusalFor(const QString &dockName) const;
    static QString refusalToken(Refusal refusal);

    // The one sentence a launch refusal earns, naming the tile.
    //
    // The plan carries it (Rust owns the text with the token), so the card and
    // the log cannot describe one answer two ways. With CANOPY_RUST_LAUNCH=OFF
    // this is DockRefusalText::launchRefusal() over the mirrored code, which is
    // the same sentence and is pinned to the Rust one by
    // rust/canopy-launch/tests/parity.rs.
    Q_INVOKABLE QString refusalSentence(const QString &dockName) const;

    // The closed desktop-id vocabulary for one dock label, in launch order.
    // Public so the opt-in table probe can ask the shipped launcher rather
    // than a copy of it; the click path reaches it only through
    // refusalFor()/launch(), which add no input of their own.
    static QStringList candidatesFor(const QString &dockName);

    // The tile's capability fallback: what the session itself offers for the
    // kind of program the tile names.
    //
    // A label whose fixed ids this image does not ship may still have a real
    // destination. The label asks for it through a capability declared here in
    // code - one role MIME type and one desktop category, both literals - and
    // GIO answers with the entries the desktop registry already holds. No
    // caller-supplied label, id, path, command or MIME type reaches the
    // lookup, so this is the same closed boundary as the fixed table, stated
    // as "what kind of program" instead of "which vendor's id".
    //
    // The pair is not invented: tools/qa/guest_click_round.sh checks a refusal
    // against exactly it (intent_handler(): an entry must both register the
    // content type and declare the category), because a mail client registers
    // text/calendar to write .ics files while its Categories name Network and
    // Email.
    //
    // If a label has a capability, refusalFor() states the registry's answer as
    // one capability clause per entry and the plan decides which of them is a
    // destination. Order for the plan: the fixed ids in table order, then the
    // session's own default entry for the type when it declares the category,
    // then the remaining registered entries in GIO's order. First destination
    // wins, and launch never falls through to a second program.
    static QStringList capabilityTokenIds(const QString &dockName);

    // The label a capability-resolved entry's window belongs to, by executable
    // basename or desktop-id stem; empty when no label claims the token, or
    // when two do. The compiled token tables in main.cpp cannot name an id
    // this image invented, so the window observer asks this after they miss;
    // without it a launched calendar would be a window the dock could never
    // raise.
    static QString capabilityAppForToken(const QString &token);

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
    // to watch. Every dock log branches on this. The entry launched here is
    // the one the refusal plan named (decideLaunch), so observation adds a
    // verdict without changing which program a click starts.
    LaunchOutcome launchOutcome(const QString &dockName) const;

public slots:
    // Frozen-QML adapter. Four byte-pinned QML call sites ask one question --
    // "did the request go through" -- and that question is answerable here:
    // true means Accepted or Started, never that a window appeared. It is
    // never used to claim a start; every dock activation goes through
    // launchOutcome() instead. Slot form lets the frozen dock's existing
    // `activated` signal connect from C++ without changing any visual QML bytes.
    bool launch(const QString &dockName) const;

    // Opens one URI with the named dock app. The URI must pass SafeUriOpen
    // (http, https, mailto only) before GIO is touched; it is handed over as a
    // URI list, never through a shell or an argv string.
    Q_INVOKABLE bool launchUri(const QString &dockName, const QString &uri) const;

private:
    bool m_enabled;
};
