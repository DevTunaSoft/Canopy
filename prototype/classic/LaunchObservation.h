#pragma once

#include <QtGlobal>

// Bounded process observation for a launch that spawned a child itself.
//
// Only a route that owns the spawn (TerminalBackend's QProcess::startDetached)
// can answer "is it still there". The GIO route cannot: g_app_info_launch()
// reports an accepted request, not a pid, so it can never reach
// LaunchOutcome::Started.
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

}  // namespace LaunchObservation
