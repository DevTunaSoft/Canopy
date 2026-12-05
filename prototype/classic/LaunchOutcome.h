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
// difference. This type names the three states a launcher can prove:
//
//   Refused   -- nothing was started. ``reason`` says why, in the closed
//                vocabulary of ``launchRefusalReasons()``.
//   Accepted  -- the OS accepted the request. No process, pid or window was
//                observed. This is explicitly NOT a claim that the
//                application opened; it is the state every GIO launch can
//                prove at most.
//   Started   -- a process was spawned, the OS reported its pid, and it was
//                still alive after one bounded wait; ``pid`` carries that pid.
//
// What ``Started`` does not prove: a still-alive pid is not a window. A
// terminal that failed to connect to the display and is still retrying is
// alive and windowless, and would be reported Started. "Alive after N ms" is
// the strongest claim this tree can make until #1115 adds a window observer;
// it must never be described as "a window appeared".
struct LaunchOutcome {
    enum State {
        Refused,
        Accepted,
        Started,
    };

    State state = Refused;
    QString reason;  // launchRefusalReasons() token; empty unless Refused
    qint64 pid = 0;  // > 0 only when the OS reported one

    bool refused() const { return state == Refused; }
    // Accepted or better: the request left this process. Never a window
    // claim. This is the question the frozen QML call sites ask: did the
    // request go through.
    bool accepted() const { return state != Refused; }
    bool started() const { return state == Started; }

    static LaunchOutcome refusal(const QString &why)
    {
        return LaunchOutcome{Refused, why, 0};
    }

    static LaunchOutcome acceptedUnverified()
    {
        return LaunchOutcome{Accepted, QString(), 0};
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
