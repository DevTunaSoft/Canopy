#pragma once

#include <QString>
#include <QtGlobal>

// Bounded process observation for a launch.
//
// Two routes launch an application on this desktop, and each can prove a
// different thing:
//
//   * a route that owns the spawn (TerminalBackend's QProcess::startDetached)
//     is given a pid by the OS and watches that pid for one bounded window;
//   * the GIO route (SystemAppLauncher -> g_app_info_launch()) is given no pid
//     at all -- it reports acceptance of a hand-off -- but it does know which
//     program it asked the desktop to start. On Linux a process carries that
//     program's name in /proc/<pid>/comm, so the GIO route is observable by
//     name, not by pid.
//
// Neither observation is a window. See LaunchOutcome.h for what a live process
// does and does not prove.
namespace LaunchObservation {

// One short, bounded wait. It is deliberately short: this runs on the dock
// click path and must never stall the shell. It is NOT a window check -- see
// LaunchOutcome::Started for what a live pid does not prove.
constexpr int kSurvivalWindowMs = 350;
constexpr int kPollIntervalMs = 25;

// True only while `pid` names a process that has not exited. A zombie counts
// as dead: on Linux the /proc state letter is read, so a child that exited but
// has not been reaped yet is not mistaken for a running application. A pid we
// may not signal (EPERM) still exists, so it counts as alive.
bool processAlive(qint64 pid);

// Polls processAlive() across one bounded window. True only when the process
// was alive at the first probe and still alive at the last one.
bool observeSurvival(qint64 pid, int windowMs = kSurvivalWindowMs);

// The GIO route's window, in which the matching process must still be there.
//
// It is the same held breath as kSurvivalWindowMs, for the same reason: the
// click path blocks for it. It has to be long enough that a process still
// present when it closes was not merely passing through -- a desktop entry's
// `Exec=sh -c "..."` wrapper exits in milliseconds and must not be read as a
// start -- and short enough that a dock click never feels hung. A launch that
// needs longer than this (a D-Bus activation that has not forked yet) is
// reported unverified, which is the honest answer this tree can give.
constexpr int kStartWindowMs = 350;
static_assert(kStartWindowMs == kSurvivalWindowMs,
              "both launch routes spend one held breath; splitting them needs review");

// The clock the start-time comparison uses, read immediately BEFORE the launch
// request. Opaque to callers: on Linux it is clock ticks since boot derived
// from /proc/uptime, on Windows a 100 ns FILETIME stamp. 0 means this host has
// no such clock, and no start may then be claimed.
qint64 startClockNow();

// The pid of a live process named `programName` that started at or after
// `requestClock`, or 0 when no such process is there when the window closes.
//
// Cost: one held breath, then one directory scan of /proc (Linux) or one
// Toolhelp process snapshot (Windows). No shell, no `ps`, no polling loop.
// Sleeping first is what makes "still there" meaningful; scanning once is what
// keeps it cheap. On a host with neither table this returns 0, so the caller
// says unverified rather than claiming a start it never saw.
qint64 observeStart(const QString &programName, qint64 requestClock,
                    int windowMs = kStartWindowMs);

// The process name a launched desktop entry appears under: the basename of
// g_app_info_get_executable(), else the desktop id's basename without
// ``.desktop``. Empty when the entry supplies neither -- and an empty answer is
// the only honest one: guessing a name would turn a working launch into a
// failure card. See LaunchOutcome::Requested.
QString processNameFor(const QString &executablePath, const QString &desktopId);

}  // namespace LaunchObservation
