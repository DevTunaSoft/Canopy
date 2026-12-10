//! Why a tile cannot be launched, and the one sentence each reason earns.
//!
//! Two sentence families exist in the compiled shell and they are not the same
//! family, so this module keeps them apart rather than merging them into one
//! "refusal" string:
//!
//! * [`Refusal`] — `SystemAppLauncher::refusalFor()`'s answer, rendered by
//!   `DockRefusalText::launchRefusal()` in `prototype/classic/DockRefusalText.cpp`.
//! * [`FocusRefusal`] — the intent gate's answer, rendered by
//!   `DockRefusalText::activationRefusal()` in the same file.
//!
//! Collapsing them would lose the distinction the #1163 work was about: "not
//! installed" is a fact about the machine, "the launcher is off" is a fact about
//! this session, and "could not be launched" is a fact about the attempt. A card
//! that said any of those for the wrong cause would be lying.

/// The launcher's answer to "may this tile start something right now".
///
/// Mirrors `SystemAppLauncher::Refusal` exactly, including that the boolean
/// `canLaunch()` is defined as `refusal == None` rather than computed separately.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Refusal {
    /// A candidate exists and this session may start it.
    None,
    /// No allowlisted desktop entry exists on this machine.
    NotInstalled,
    /// An allowlisted entry exists, but the desktop says this session should
    /// not show it (NoDisplay, Hidden, or an OnlyShowIn that excludes it).
    /// The program is present; that is not the same fact as absence.
    HiddenEntry,
    /// This process was not opted in to launching anything.
    Disabled,
    /// The build has no desktop-entry support at all.
    Unsupported,
}

/// The intent gate's answer, as the sentences that render it.
///
/// `CouldNotLaunch` is the fall-through the gate uses for every intent that is
/// not FOCUS or IGNORE once the state is trusted and READY.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum FocusRefusal {
    /// The activation snapshot is not usable, so no intent can be trusted.
    StateUnavailable,
    /// The app is running and the raise is what is unavailable.
    FocusUnavailable,
    /// The launcher is off; nothing may start and nothing may be raised.
    LauncherDisabled,
    /// A candidate exists and starting it is what failed.
    CouldNotLaunch,
}

/// The stable token the shell logs beside a refusal.
///
/// These are contract values; `tests/test_c100_dock_activation_actions.py` and
/// the fake-GIO fixture both read them.
#[must_use]
pub fn token(refusal: Refusal) -> &'static str {
    match refusal {
        Refusal::None => "available",
        Refusal::NotInstalled => "not-installed",
        Refusal::HiddenEntry => "hidden",
        Refusal::Disabled => "disabled",
        Refusal::Unsupported => "unsupported",
    }
}

/// The one sentence a refusal card shows for `refusal`, naming the tile.
///
/// The `None` arm is not a refusal in the enum sense, but it is the sentence the
/// card uses when the launcher said yes and the start still failed, so it belongs
/// beside the other three rather than at a call site.
#[must_use]
pub fn launch_sentence(label: &str, refusal: Refusal) -> String {
    match refusal {
        Refusal::NotInstalled => format!("{label} is not installed on this system"),
        Refusal::HiddenEntry => {
            format!("{label} is present but hidden from this session")
        }
        Refusal::Disabled => {
            format!("{label} cannot be launched: system app launching is off in this session")
        }
        Refusal::Unsupported => {
            format!("{label} cannot be launched: this build has no desktop entry support")
        }
        Refusal::None => format!("{label} could not be launched"),
    }
}

/// The one sentence the intent gate's refusal earns, naming the tile.
///
/// No product caller. The shell renders these sentences from
/// `DockRefusalText::activationRefusal()` (`prototype/classic/main.cpp`), and
/// the activation fold renders its own from a `Cause`; this copy exists because
/// `tests/parity.rs` pins it sentence-for-sentence to that C++ file, so the two
/// cannot drift. It is a mirror of live product text, not an independent truth:
/// delete it when `DockRefusalText.cpp` goes, not before.
#[must_use]
pub fn focus_sentence(label: &str, refusal: FocusRefusal) -> String {
    match refusal {
        FocusRefusal::StateUnavailable => {
            format!("{label} window activation state unavailable")
        }
        FocusRefusal::FocusUnavailable => format!("{label} is running; focus is unavailable"),
        FocusRefusal::LauncherDisabled => {
            format!("{label} activation ignored: launcher disabled")
        }
        FocusRefusal::CouldNotLaunch => format!("{label} could not be launched"),
    }
}
