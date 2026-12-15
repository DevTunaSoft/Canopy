#include "DockActivationMirror.h"

#include <algorithm>
#include <string>

// A line-for-line copy of rust/canopy-launch's `activation.rs` fold: the same
// ordering rules, the same causes, the same token and sentence tables. The
// ordering is load-bearing and copied deliberately:
//
//   * liveness is absolute -- a running app never resolves to `launched`, and a
//     tile may be reported running by its own window even when the liveness
//     flag says stopped;
//   * the backend is checked before the window, the window before the raise,
//     and the raise before the read-back;
//   * the launcher's opt-in is checked before presence, so a disabled launcher
//     never depends on what is installed.
//
// tests/DockActivationProbe.cpp compares this to the Rust entry over the whole
// fact matrix, so the two cannot drift in silence.
namespace canopy {
namespace dock {
namespace {

enum class Surface { App, Preview, Panel, Location };

bool surfaceOf(const std::string &tile, Surface *out)
{
    if (tile == "Files") {
        *out = Surface::Preview;
    } else if (tile == "Settings") {
        *out = Surface::Panel;
    } else if (tile == "Trash") {
        *out = Surface::Location;
    } else if (tile == "Browser" || tile == "Mail" || tile == "Calendar"
               || tile == "Photos" || tile == "Music" || tile == "Terminal") {
        *out = Surface::App;
    } else {
        return false;
    }
    return true;
}

// Every cause the fold can name: the token it writes, the sentence it earns
// after the tile name, and the companion FOCUS cause when it sent a request.
enum class Cause {
    NotInstalled,
    Hidden,
    LaunchRefused,
    LaunchUnverified,
    LauncherDisabledWhileRunning,
    LauncherDisabledWhileStopped,
    NoGrant,
    UnsupportedBackend,
    NoWindow,
    RaiseRefused,
    NotActive,
    NoPreview,
    NoPanelTarget,
    NoTrashFolder,
};

const char *causeToken(Cause cause)
{
    switch (cause) {
    case Cause::NotInstalled:
    case Cause::LaunchRefused:
        return "refused:unavailable";
    case Cause::Hidden:
        return "refused:hidden";
    case Cause::LaunchUnverified:
        return "refused:launch_unverified";
    case Cause::LauncherDisabledWhileRunning:
        return "refused:intent_ignore";
    case Cause::LauncherDisabledWhileStopped:
        return "refused:intent_reject";
    case Cause::NoGrant:
        return "refused:no_grant";
    case Cause::UnsupportedBackend:
        return "refused:unsupported";
    case Cause::NoWindow:
        return "refused:no_window";
    case Cause::RaiseRefused:
    case Cause::NotActive:
        return "refused:raise_failed";
    case Cause::NoPreview:
        return "refused:no_preview";
    case Cause::NoPanelTarget:
        return "refused:no_target";
    case Cause::NoTrashFolder:
        return "refused:no_trash_location";
    }
    return "refused:unavailable";
}

const char *causeSentence(Cause cause)
{
    switch (cause) {
    case Cause::NotInstalled:
        return " is not installed on this system";
    case Cause::Hidden:
        return " is present but hidden from this session";
    case Cause::LaunchRefused:
        return " could not be launched";
    case Cause::LaunchUnverified:
        return " \xE2\x80\x94 the launch could not be verified";
    case Cause::LauncherDisabledWhileRunning:
        return " activation ignored: launcher disabled";
    case Cause::LauncherDisabledWhileStopped:
        return " cannot be launched: system app launching is off in this session";
    case Cause::NoGrant:
    case Cause::UnsupportedBackend:
    case Cause::NoWindow:
    case Cause::RaiseRefused:
    case Cause::NotActive:
        return " is running; focus is unavailable";
    case Cause::NoPreview:
        return " preview was not created in this session";
    case Cause::NoPanelTarget:
        return " could not be opened: no usable panel target";
    case Cause::NoTrashFolder:
        // U+2014, exactly as the table writes it.
        return " \xE2\x80\x94 no Trash folder on this system";
    }
    return "";
}

const char *focusCause(Cause cause)
{
    switch (cause) {
    case Cause::UnsupportedBackend:
        return "unsupported-backend";
    case Cause::NoWindow:
        return "no-live-window";
    case Cause::RaiseRefused:
        return "request-refused";
    case Cause::NotActive:
        return "not-active";
    default:
        return nullptr;
    }
}

bool running(const std::string &tile, const Facts &facts)
{
    if (facts.running)
        return true;
    return std::any_of(facts.windows.begin(), facts.windows.end(),
                       [&tile](const Facts::Window &w) { return w.owner == tile; });
}

std::uint32_t addressableWindow(const std::string &tile, const Facts &facts)
{
    std::uint32_t lowest = 0;
    for (const Facts::Window &w : facts.windows) {
        if (w.owner != tile || w.id == 0)
            continue;
        if (lowest == 0 || w.id < lowest)
            lowest = w.id;
    }
    return lowest;
}

Decision refused(const std::string &tile, Intent intent, Cause cause,
                 std::uint32_t windowId)
{
    Decision decision;
    decision.produced = true;
    decision.intent = intent;
    decision.refused = true;
    decision.windowId = windowId;
    decision.verification = Verification::Unverified;
    decision.token = causeToken(cause);
    decision.sentence = tile + causeSentence(cause);
    if (const char *companion = focusCause(cause)) {
        decision.focusLog = "CANOPY_DOCK_FOCUS_RAISE_FAILED \"" + tile + "\" "
                + companion;
    }
    decision.line = "CANOPY_DOCK_ACTIVATED \"" + tile + "\" " + decision.token;
    return decision;
}

Decision focused(const std::string &tile, std::uint32_t windowId,
                 Verification verification, std::uint32_t observedWindow,
                 const char *observedActive)
{
    Decision decision;
    decision.produced = true;
    decision.intent = Intent::Focus;
    decision.refused = false;
    decision.windowId = windowId;
    decision.verification = verification;
    decision.token = "focused";
    // The read-back rides beside the accepted raise on the same line. It is
    // evidence, never a gate: the token is `focused` in all three cases.
    decision.line = "CANOPY_DOCK_ACTIVATED \"" + tile + "\" focused requested="
            + std::to_string(windowId) + " observed="
            + std::to_string(observedWindow) + " active=" + observedActive;
    decision.focusLog = "CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"" + tile + "\" "
            + std::to_string(windowId);
    return decision;
}

bool previewOutcome(const std::string &tile, const Facts &facts, Decision *out)
{
    const char *word = nullptr;
    switch (facts.preview) {
    case Facts::Preview::Unobserved:
        return false;
    case Facts::Preview::Opened:
        word = "opened";
        break;
    case Facts::Preview::Closed:
        word = "closed";
        break;
    }
    Decision decision;
    decision.produced = true;
    decision.intent = Intent::Preview;
    decision.refused = false;
    decision.token = "preview";
    decision.detail = word;
    decision.line = "CANOPY_DOCK_ACTIVATED \"" + tile + "\" preview " + word;
    *out = decision;
    return true;
}

bool focusOutcome(const std::string &tile, const Facts &facts, Decision *out)
{
    if (facts.backend != Facts::Backend::Xcb) {
        // Wayland gives no client a way to address another client's surface.
        *out = refused(tile, Intent::Focus, Cause::UnsupportedBackend, 0);
        return true;
    }
    const std::uint32_t windowId = addressableWindow(tile, facts);
    if (windowId == 0) {
        *out = refused(tile, Intent::Focus, Cause::NoWindow, 0);
        return true;
    }
    switch (facts.raise) {
    case Facts::Raise::Unattempted:
        return false;
    case Facts::Raise::Refused:
        *out = refused(tile, Intent::Focus, Cause::RaiseRefused, windowId);
        return true;
    case Facts::Raise::Accepted:
        break;
    }
    switch (facts.readBack) {
    case Facts::ReadBack::Unobserved:
        *out = focused(tile, windowId, Verification::Request, 0, "not_observed");
        return true;
    case Facts::ReadBack::Mismatched:
        // A disagreeing read-back opens no card and never rewrites the accepted
        // raise: only the observation fields on the line change.
        *out = focused(tile, windowId, Verification::ReadBack, 0, "other_active");
        return true;
    case Facts::ReadBack::Matched:
        // A confirmed read-back with no explicit id names the requested window,
        // matching the owner's normalization.
        *out = focused(tile, windowId, Verification::ReadBack, windowId, "active");
        return true;
    }
    return false;
}

}  // namespace

Decision mirrorDecide(const std::string &tile, const Facts &facts)
{
    Surface surface = Surface::App;
    if (!surfaceOf(tile, &surface))
        return Decision{};

    if (surface == Surface::Panel) {
        if (!facts.surfaceAvailable)
            return refused(tile, Intent::Panel, Cause::NoPanelTarget, 0);
        Decision decision;
        decision.produced = true;
        decision.intent = Intent::Panel;
        decision.token = "panel";
        decision.line = "CANOPY_DOCK_ACTIVATED \"" + tile + "\" panel";
        return decision;
    }
    if (surface == Surface::Location) {
        if (!facts.surfaceAvailable)
            return refused(tile, Intent::Preview, Cause::NoTrashFolder, 0);
        Decision decision;
        return previewOutcome(tile, facts, &decision) ? decision : Decision{};
    }
    if (surface == Surface::Preview) {
        if (!facts.surfaceAvailable)
            return refused(tile, Intent::Preview, Cause::NoPreview, 0);
        Decision decision;
        return previewOutcome(tile, facts, &decision) ? decision : Decision{};
    }

    if (running(tile, facts)) {
        if (!facts.launcherEnabled)
            return refused(tile, Intent::Ignore,
                           Cause::LauncherDisabledWhileRunning, 0);
        if (facts.authorised) {
            Decision decision;
            return focusOutcome(tile, facts, &decision) ? decision : Decision{};
        }
        // Running without a grant: no raise is attempted, so no companion line.
        return refused(tile, Intent::Reject, Cause::NoGrant, 0);
    }
    if (facts.presence == Facts::Presence::Visible && facts.launcherEnabled) {
        switch (facts.launch) {
        case Facts::Launch::Accepted: {
            switch (facts.launchObservation) {
            case Facts::LaunchObservation::Started: {
                Decision decision;
                decision.produced = true;
                decision.intent = Intent::Launch;
                decision.token = "launched";
                decision.line = "CANOPY_DOCK_ACTIVATED \"" + tile + "\" launched";
                return decision;
            }
            case Facts::LaunchObservation::Ended:
                return refused(tile, Intent::Launch, Cause::LaunchUnverified, 0);
            case Facts::LaunchObservation::Unobserved:
            case Facts::LaunchObservation::Unobservable: {
                // An accepted request nobody watched is a hand-off, not a start
                // and not a failure: the click claims only `requested`.
                Decision decision;
                decision.produced = true;
                decision.intent = Intent::Launch;
                decision.token = "requested";
                decision.line = "CANOPY_DOCK_ACTIVATED \"" + tile + "\" requested";
                return decision;
            }
            }
            return Decision{};
        }
        case Facts::Launch::Refused:
            return refused(tile, Intent::Launch, Cause::LaunchRefused, 0);
        case Facts::Launch::Unattempted:
            return Decision{};
        }
    }
    if (!facts.launcherEnabled) {
        return refused(tile, Intent::Reject, Cause::LauncherDisabledWhileStopped,
                       0);
    }
    if (facts.presence == Facts::Presence::Hidden)
        return refused(tile, Intent::Reject, Cause::Hidden, 0);
    return refused(tile, Intent::Reject, Cause::NotInstalled, 0);
}

}  // namespace dock
}  // namespace canopy
