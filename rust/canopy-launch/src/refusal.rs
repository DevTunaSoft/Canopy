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
///
/// The token is spelled once, in [`token_c`], and this function is the same
/// bytes without the C string's NUL. One spelling matters here because the C
/// face hands this exact byte string to a caller that branches on it: if the
/// log name and the C name were two matches over two literals, a one-character
/// edit could move one and not the other, and the probe that compares the plan's
/// answer against the compiled-out C++ fold would keep agreeing with a token the
/// product never sees.
#[must_use]
pub fn token(refusal: Refusal) -> &'static str {
    let bytes = token_c(refusal);
    match core::str::from_utf8(&bytes[..bytes.len().saturating_sub(1)]) {
        Ok(text) => text,
        // Unreachable: every arm below is ASCII. A corrupted table answers the
        // one token that claims nothing rather than panicking at the C boundary.
        Err(_) => "invalid",
    }
}

/// [`token`] as a NUL-terminated C string.
///
/// A byte-string literal has static storage, which is what
/// `CanopyLaunchRefusal::token` promises to the C caller: a pointer that stays
/// valid for the process's life and is never freed. Splitting the token into a
/// `&str` here and copying it into a caller buffer would either need an
/// allocation per call or a buffer the next call overwrites, and a caller that
/// kept two answers would then be reading the second one's token under the
/// first one's name.
#[must_use]
pub fn token_c(refusal: Refusal) -> &'static [u8] {
    match refusal {
        Refusal::None => b"available\0",
        Refusal::NotInstalled => b"not-installed\0",
        Refusal::HiddenEntry => b"hidden\0",
        Refusal::Disabled => b"disabled\0",
        Refusal::Unsupported => b"unsupported\0",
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

#[cfg(test)]
mod tests {
    use super::{token, token_c, Refusal};

    const ALL: [Refusal; 5] = [
        Refusal::None,
        Refusal::NotInstalled,
        Refusal::HiddenEntry,
        Refusal::Disabled,
        Refusal::Unsupported,
    ];

    #[test]
    fn a_c_token_is_the_log_token_and_a_nul_and_nothing_else() {
        for refusal in ALL {
            let bytes = token_c(refusal);
            assert_eq!(
                *bytes.last().expect("a C token is never empty"),
                0,
                "{refusal:?}'s C token is not NUL-terminated"
            );
            assert_eq!(
                &bytes[..bytes.len() - 1],
                token(refusal).as_bytes(),
                "{refusal:?}'s C token and log token are two different strings"
            );
            assert!(
                bytes.iter().all(|byte| byte.is_ascii() && *byte != b' '),
                "{refusal:?}'s token must be one ASCII word: the shell logs it and \
                 a C caller branches on it"
            );
        }
    }

    #[test]
    fn no_two_refusals_share_a_token() {
        for (index, refusal) in ALL.iter().enumerate() {
            for other in &ALL[index + 1..] {
                assert_ne!(
                    token(*refusal),
                    token(*other),
                    "two refusals log the same token, so a reader cannot tell which \
                     one stopped a click"
                );
            }
        }
    }
}
