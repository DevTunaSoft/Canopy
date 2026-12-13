#pragma once

#include <QString>
#include <QStringList>
#include <QtGlobal>

// One launch attempt, told apart by what was actually observed.
//
// ``g_app_info_launch()`` returns TRUE when the request was *accepted*: it
// hands the launch to D-Bus activation or to the desktop entry's own launcher.
// From a session without ``DBUS_SESSION_BUS_ADDRESS`` that hand-off reaches
// nothing and still returns TRUE. Measured on the guest at 4eaf1fba: the
// Terminal tile logged ``CANOPY_DOCK_ACTIVATED "Terminal" launched`` while no
// process and no window appeared, because the bool could not carry the
// difference. This type names the four states a launcher can prove:
//
//   Refused   -- nothing was started. ``reason`` says why, in the closed
//                vocabulary of ``launchRefusalReasons()``.
//   Requested -- the OS accepted the request, but the same entry yielded no
//                program name to watch (no Exec and no desktop id), so there
//                is nothing this tree can observe. Neither a start nor a
//                failure may be claimed: guessing one way would call a
//                working launch broken, the other way a broken one working.
//   Accepted  -- the OS accepted the request and no live process matched it
//                inside the launch window. This is NOT a claim that the
//                application failed to open; it is the state of a launch this
//                tree could neither see start nor see fail.
//   Ended     -- a spawn this process made was observed and was gone again
//                before the window closed. Unlike Accepted this IS an
//                observation, and it is the only state that may be described
//                as a launch that did not survive: the pid existed and then
//                did not. ``pid`` carries the pid that was seen.
//   Started   -- a process was observed. ``pid`` carries the pid that was
//                observed: the one the OS returned for a spawn this process
//                made, or the one whose process name matched the launched
//                entry and whose start time is after the request.
//
// Only Refused and Ended are failures. Requested and Accepted are the two
// shapes of "this tree cannot say", and neither is allowed to raise a failure
// card: an accepted GIO request that matched nothing is not evidence that the
// application failed to open, because the whole hand-off happened outside this
// process.
//
// What ``Started`` does not prove: a live process is not a window. A terminal
// that failed to connect to the display and is still retrying is alive and
// windowless, and would be reported Started. "Alive after N ms" is the
// strongest claim this tree can make until #1115 adds a window observer; it
// must never be described as "a window appeared".
//
// What a *matching process name* still does not prove, even when it is alive:
//
//   * a launcher process that forks the real application and exits -- the
//     matched name is the launcher's, and the application that follows it is
//     not the process that earned the claim;
//   * a single-instance application that hands the request to an instance that
//     was already running -- the running instance started before the request,
//     so nothing newer matches and the click is reported Accepted even though
//     the window did come forward;
//   * an application whose executable name differs from its process name (a
//     D-Bus activation, a renamed wrapper, a script that renames itself) --
//     the name we resolved is simply not the name the process carries.
//
// Each of those is a case where the token is weaker than the truth; none of
// them is a claim that the application failed.
struct LaunchOutcome {
    enum State {
        Refused,
        Requested,
        Accepted,
        Ended,
        Started,
    };

    State state = Refused;
    QString reason;  // launchRefusalReasons() token; empty unless Refused
    qint64 pid = 0;  // > 0 only when a process was observed

    bool refused() const { return state == Refused; }
    // Accepted or better: the request left this process. Never a window
    // claim. This is the question the frozen QML call sites ask: did the
    // request go through.
    bool accepted() const { return state != Refused; }
    bool started() const { return state == Started; }
    // Accepted, but the entry named no program to watch: nothing may be
    // claimed beyond the request itself, and no failure card is owed.
    bool unobservable() const { return state == Requested; }
    // A spawn this process made was seen and then seen to be gone.
    bool ended() const { return state == Ended; }
    // The request was accepted AND a program name was resolved, but no live
    // process matched it inside the window. Still no claim about the app.
    bool unmatched() const { return state == Accepted; }
    // The request left this process and nothing here can say whether it
    // worked: Requested (nothing to watch) or Accepted (watched, no match).
    // Neither may raise a failure card. Everything that is not an explicit
    // refusal and not an observed outcome belongs here.
    bool unconfirmed() const { return state == Requested || state == Accepted; }

    static LaunchOutcome refusal(const QString &why)
    {
        return LaunchOutcome{Refused, why, 0};
    }

    static LaunchOutcome requestOnly()
    {
        return LaunchOutcome{Requested, QString(), 0};
    }

    static LaunchOutcome acceptedUnverified()
    {
        return LaunchOutcome{Accepted, QString(), 0};
    }

    static LaunchOutcome observedEnd(qint64 endedPid)
    {
        return LaunchOutcome{Ended, QString(), endedPid};
    }

    static LaunchOutcome observedStart(qint64 startedPid)
    {
        return LaunchOutcome{Started, QString(), startedPid};
    }
};

// The closed refusal vocabulary. A caller may branch on these tokens, so they
// are stable, secret-free and never composed from caller text.
//   disabled       -- native launching is off (not started with the opt-in)
//   unknown_action -- the dock label is not in the fixed allowlist
//   unavailable    -- no desktop entry / executable exists for this tile
//   failed         -- the OS refused the spawn the launcher asked for
inline QStringList launchRefusalReasons()
{
    return {QStringLiteral("disabled"), QStringLiteral("unknown_action"),
            QStringLiteral("unavailable"), QStringLiteral("failed")};
}
