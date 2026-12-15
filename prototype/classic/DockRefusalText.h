#pragma once

#include <QString>

#include "SystemAppLauncher.h"

// The single truth table behind every user-visible dock refusal.
//
// Pure: every input is a fact the caller already holds. It opens no file,
// reads no environment variable, starts no process and knows no clock. The
// compiled shell composes through these two functions and the offline test
// (tests/DockRefusalTextTest.cpp) drives the same functions directly, so the
// sentence a person sees and the sentence a test proves cannot drift apart.
//
// Why this exists: the sentence used to be chosen from a boolean or an intent
// name. `canLaunch()` is false for "not installed", "launching is off" and "no
// desktop-entry support", and a REJECT can mean a running application with no
// activation grant, so every sentence built from those inputs named a cause the
// code had not checked. That is the Mail-class lie: "could not be launched" for
// a program that launches fine, "is not installed" for an installed one.
namespace DockRefusalText {

// Why one tile click ended without the application coming forward.
//   name       the frozen dock label (never caller-supplied text)
//   refusal    SystemAppLauncher's own answer for that label
//   running    the trusted activation snapshot says the app owns a live window
//   stateReady the snapshot is trusted; false means no cause can be named
//   intent     the activation gate's decision (LAUNCH/FOCUS/REJECT/IGNORE)
QString activationRefusal(const QString &name,
                          SystemAppLauncher::Refusal refusal,
                          bool running, bool stateReady,
                          const QString &intent);

// Why a launch attempt was refused, when no liveness question is involved.
QString launchRefusal(const QString &name,
                      SystemAppLauncher::Refusal refusal);

}  // namespace DockRefusalText
