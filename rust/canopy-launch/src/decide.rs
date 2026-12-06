//! One call, one answer: may this label start something, and what would it start.
//!
//! The evaluation order is copied from `SystemAppLauncher::refusalFor()` and it
//! matters, because the order is what makes the sentences true:
//!
//! 1. no desktop-entry support in this build -> [`Refusal::Unsupported`], and
//!    nothing else is consulted, because the build cannot see a desktop entry at
//!    all and must not claim the program is missing;
//! 2. a label the table does not name -> [`Refusal::NotInstalled`], because no
//!    entry could ever match;
//! 3. launcher not opted in -> [`Refusal::Disabled`], *before* the database is
//!    consulted, so the answer cannot depend on what happens to be installed;
//! 4. the first resolvable id in table order -> [`Refusal::None`] with that id;
//! 5. nothing resolvable -> [`Refusal::NotInstalled`].
//!
//! Step 3 preceding step 4 is the whole point of the #1163 change: a launcher
//! that was merely not opted in used to answer "is not installed", which was
//! false about the machine.

use crate::allowlist::candidates;
use crate::refusal::Refusal;

/// The three states the host can be in, as one value.
///
/// Two positional booleans (`enabled, supported`) invite a call site that swaps
/// them and compiles; a three-variant enum cannot be swapped.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Availability {
    /// The build has no desktop-entry support (`CANOPY_HAVE_GIO` unset).
    Unsupported,
    /// The build can launch, but this process was not opted in.
    Disabled,
    /// The build can launch and this process opted in.
    Enabled,
}

/// The answer, plus the id `launch()` would start.
///
/// `desktop_id` is `Some` exactly when `refusal` is [`Refusal::None`]. It is not
/// `Option` beside a separate boolean: one field carries the whole answer, so a
/// caller cannot report "launchable" and hand over no id.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Decision {
    /// Whether the tile may start something, and if not, why.
    pub refusal: Refusal,
    /// The first allowlisted id the desktop database resolves, in table order.
    pub desktop_id: Option<&'static str>,
}

impl Decision {
    /// True when this click may reach GIO.
    ///
    /// Defined as `refusal == Refusal::None`, exactly as
    /// `SystemAppLauncher::canLaunch()` is defined, so the boolean a QML gate
    /// reads and the sentence a card shows cannot disagree.
    #[must_use]
    pub fn may_launch(&self) -> bool {
        self.refusal == Refusal::None
    }
}

/// Decide one tile, taking the desktop database as a caller-supplied predicate.
///
/// `resolvable` stands in for `g_desktop_app_info_new(id) != NULL &&
/// g_app_info_should_show(...)`: it answers "would the desktop database resolve
/// this id to a visible entry on this machine". Keeping it a closure is what lets
/// this function stay pure — no GIO, no filesystem, no environment — and it is
/// also the seam an in-process FFI caller would fill.
#[must_use]
pub fn decide<F>(label: &str, availability: Availability, resolvable: F) -> Decision
where
    F: Fn(&str) -> bool,
{
    if availability == Availability::Unsupported {
        return Decision {
            refusal: Refusal::Unsupported,
            desktop_id: None,
        };
    }

    let Some(ids) = candidates(label) else {
        return Decision {
            refusal: Refusal::NotInstalled,
            desktop_id: None,
        };
    };

    if ids.is_empty() {
        return Decision {
            refusal: Refusal::NotInstalled,
            desktop_id: None,
        };
    }

    if availability == Availability::Disabled {
        return Decision {
            refusal: Refusal::Disabled,
            desktop_id: None,
        };
    }

    match ids.iter().copied().find(|id| resolvable(id)) {
        Some(id) => Decision {
            refusal: Refusal::None,
            desktop_id: Some(id),
        },
        None => Decision {
            refusal: Refusal::NotInstalled,
            desktop_id: None,
        },
    }
}
