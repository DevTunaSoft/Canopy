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
//! 5. then the tile's capability pass, in the caller's order: the first entry
//!    the session offers for the tile's kind -> [`Refusal::None`] with that id;
//! 6. an id resolved but every resolved entry is one the session hides ->
//!    [`Refusal::HiddenEntry`], because the program is present and saying it is
//!    missing would be false;
//! 7. nothing resolved at all -> [`Refusal::NotInstalled`].
//!
//! Step 3 preceding step 4 is the whole point of the #1163 change: a launcher
//! that was merely not opted in used to answer "is not installed", which was
//! false about the machine.
//!
//! # Two channels, and why they are not symmetric
//!
//! `refusalFor()` answers from two sources, and this fold states both: the
//! label's closed row ([`crate::allowlist::candidates`]) and the tile's
//! capability ([`crate::allowlist::capability`]) - ids discovered through the
//! desktop registry that are in no row at all. A tile whose approved ids this
//! image does not ship still has a destination when the session offers one of
//! the right kind, and that is what makes the Calendar tile work on KDE.
//!
//! The asymmetry is deliberate and is the product's existing answer, not a new
//! one: only a **row** id that resolves while the session hides it makes
//! [`Refusal::HiddenEntry`] true. A capability entry that is hidden, or that
//! declares some other category, is not a destination the tile offers, and it
//! does not turn absence into presence - `capabilityCandidates()` filters those
//! out before `refusalFor()` ever counts them. [`Refusal::HiddenEntry`] is
//! reachable through the row channel only, exactly as it is in C++, and
//! `tests/presence_guarantees.rs` states that once so a future change to it is
//! a decision rather than a drift.

use crate::allowlist::{candidates, capability};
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
///
/// The borrow is the caller's: an id from the table is `'static`, an id from a
/// capability clause is the caller's own string, and both answer the same
/// question - which entry a click would start.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Decision<'a> {
    /// Whether the tile may start something, and if not, why.
    pub refusal: Refusal,
    /// The first entry this session offers, in the order the answer consults.
    pub desktop_id: Option<&'a str>,
}

impl Decision<'_> {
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

/// What the desktop database says about one allowlisted id.
///
/// `Absent` and `Hidden` are the two facts the launcher must not fold together:
/// an id that does not resolve means the program is missing, while an id that
/// resolves to an entry this session does not show means the program is here
/// and the session is excluding it.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Presence {
    /// The id does not resolve to a desktop entry at all.
    Absent,
    /// The id resolves, but the entry is not shown in this session.
    Hidden,
    /// The id resolves to an entry this session may start.
    Visible,
}

/// One entry the desktop registry offers for a tile's kind.
///
/// This is the second channel `refusalFor()` reads, stated as facts: the id, the
/// role MIME type the caller asked the registry for, the categories the entry
/// itself declares, whether the id is in the label's closed row after all, and
/// whether this session shows it.
///
/// Only the last of those decides anything on its own. An entry is a destination
/// when the session shows it, it is not a row id, and its declared categories
/// name the tile's own; everything else is an entry of the right type that is
/// not this tile's program - a mail client that writes `.ics` files, a calendar
/// the session hides - and contributes no fact to the refusal.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CapabilityFact<'a> {
    /// The desktop id the registry named.
    pub id: &'a str,
    /// The role MIME type the caller asked for; must be the tile's own.
    pub mime: &'a str,
    /// The categories the entry declares, comma-separated, or `-` for none.
    pub categories: &'a str,
    /// Whether the id also appears in the label's closed row.
    ///
    /// A row id's presence is stated once, on the row channel; a capability
    /// clause may not restate it, and [`crate::plan::launch_plan`] refuses a
    /// sheet that tries.
    pub in_row: bool,
    /// Whether the session shows the entry.
    pub presence: Presence,
}

impl CapabilityFact<'_> {
    /// True when this entry's own Categories name `category`.
    ///
    /// `Categories` is a list, so the test is per token: an entry declaring
    /// `Network,Email` does not declare `Calendar` because a neighbouring token
    /// contains the word, and `-` (no categories at all) matches nothing.
    #[must_use]
    pub fn declares(&self, category: &str) -> bool {
        !category.is_empty()
            && self
                .categories
                .split(',')
                .any(|declared| declared.trim() == category)
    }

    /// True when this entry is a destination for the tile that declares
    /// `intent`.
    ///
    /// The three conditions are the ones `capabilityCandidates()` applies before
    /// it hands an id to `refusalFor()`: shown, of the tile's kind, and not a
    /// row id the table already named.
    #[must_use]
    pub fn offered_by(&self, intent: Option<crate::allowlist::Capability>) -> bool {
        let Some(intent) = intent else {
            return false;
        };
        self.presence == Presence::Visible
            && !self.in_row
            && self.mime == intent.mime
            && self.declares(intent.category)
    }
}

/// Decide one tile, taking the desktop database as a caller-supplied predicate.
///
/// `presence` stands in for `g_desktop_app_info_new(id)` followed by
/// `g_app_info_should_show(...)`: `Absent` is a null result, `Hidden` is an
/// entry `should_show` refused, `Visible` is both. Keeping it a closure is what
/// lets this function stay pure — no GIO, no filesystem, no environment — and it
/// is also the seam an in-process FFI caller would fill.
#[must_use]
pub fn decide<F>(label: &str, availability: Availability, presence: F) -> Decision<'static>
where
    F: Fn(&str) -> Presence,
{
    decide_with_capabilities(label, availability, presence, &[])
}

/// The same fold, with the tile's capability clauses as a second channel.
///
/// `capabilities` is in the caller's order - the order the desktop registry
/// offered the entries, with the session's own default for the type first - and
/// the first entry that is a destination wins. A capability is consulted only
/// after every row id has been looked at, so a named vendor entry stays the
/// destination wherever it exists.
#[must_use]
pub fn decide_with_capabilities<'a, F>(
    label: &str,
    availability: Availability,
    presence: F,
    capabilities: &[CapabilityFact<'a>],
) -> Decision<'a>
where
    F: Fn(&str) -> Presence,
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

    let mut saw_entry = false;
    for id in ids {
        match presence(id) {
            Presence::Visible => {
                return Decision {
                    refusal: Refusal::None,
                    desktop_id: Some(id),
                }
            }
            Presence::Hidden => saw_entry = true,
            Presence::Absent => {}
        }
    }

    // The capability pass. `saw_entry` is not touched here: a hidden capability
    // entry is one the tile never named, and C++ counts only the row's resolved
    // entries before answering `hidden` (module docs, "Two channels").
    let intent = capability(label);
    for fact in capabilities {
        if fact.offered_by(intent) {
            return Decision {
                refusal: Refusal::None,
                desktop_id: Some(fact.id),
            };
        }
    }

    Decision {
        refusal: if saw_entry {
            Refusal::HiddenEntry
        } else {
            Refusal::NotInstalled
        },
        desktop_id: None,
    }
}
