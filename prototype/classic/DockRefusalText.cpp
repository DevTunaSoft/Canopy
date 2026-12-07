#include "DockRefusalText.h"

namespace DockRefusalText {

QString launchRefusal(const QString &name,
                      SystemAppLauncher::Refusal refusal)
{
    switch (refusal) {
    case SystemAppLauncher::Refusal::NotInstalled:
        // The only branch allowed to claim absence: the launcher's own
        // allowlist found no desktop entry at all.
        return name + QStringLiteral(" is not installed on this system");
    case SystemAppLauncher::Refusal::HiddenEntry:
        // An entry was found and GIO says this session should not show it. The
        // program is here; what is true is that the session excludes it, so
        // this sentence names the exclusion and claims no absence.
        return name + QStringLiteral(" is present but hidden from this session");
    case SystemAppLauncher::Refusal::Disabled:
        // Nothing was handed to GIO, so nothing "failed to launch".
        return name + QStringLiteral(
            " cannot be launched: system app launching is off in this session");
    case SystemAppLauncher::Refusal::Unsupported:
        // A build without entry support cannot see the database, so it may not
        // report absence either.
        return name + QStringLiteral(
            " cannot be launched: this build has no desktop entry support");
    case SystemAppLauncher::Refusal::None:
        break;
    }
    // A candidate exists and starting it is what failed.
    return name + QStringLiteral(" could not be launched");
}

QString activationRefusal(const QString &name,
                          SystemAppLauncher::Refusal refusal,
                          bool running, bool stateReady,
                          const QString &intent)
{
    if (!stateReady) {
        // No trusted snapshot: the shell cannot say whether the app is running
        // or absent, so it names that, and claims no other cause.
        return name + QStringLiteral(" window activation state unavailable");
    }
    if (running) {
        if (intent == QStringLiteral("IGNORE")
                && refusal == SystemAppLauncher::Refusal::Disabled)
            return name + QStringLiteral(
                " activation ignored: launcher disabled");
        // The tile is live. Nothing was launched, so no sentence may say so;
        // what is unavailable is focus, and the log line carries the precise
        // reason token (no_grant / unsupported / no_window / raise_failed).
        // "launcher disabled" is said only when the launcher itself confirmed
        // it: an IGNORE that arrived with any other answer would make that
        // claim false, so it falls back to the fact that is always true here.
        return name + QStringLiteral(" is running; focus is unavailable");
    }
    return launchRefusal(name, refusal);
}

}  // namespace DockRefusalText
