//! Immutable pinned-application order state for a Canopy dock.
//!
//! Port of `canopy_features/dock/dock_pinned_items.py`, the Python source of
//! truth for the dock pin order. Ordering decisions only: the module does not
//! draw the dock, read user files, start services or repair state behind the
//! caller's back. Duplicate and missing identifiers are idempotent no-ops, so
//! a repeated user action cannot corrupt the pinned list, and every collection
//! is bounded.
//!
//! # What this module does NOT do
//!
//! * No I/O: it reads no configuration, no `.desktop` file and no desktop
//!   session, and it writes nothing.
//! * No persistence. It does not save the pin order; a caller owns the store
//!   and its failure modes.
//! * It does not validate that an `app_id` names an installed application.
//!   `_valid_id` only bounds the string; an unknown but well-formed id is
//!   accepted exactly as in the reference.
//! * It does not approve, launch or sandbox anything, and it says nothing about
//!   the dock's geometry or artwork.
//! * It does not check a whole `PinnedItems` for well-formed ids. The
//!   reference's constructor only refuses duplicates; an id that `add` would
//!   refuse (`""`, `" x "`, 129 characters) can still be present in a
//!   hand-built state. The port keeps that split, because making construction
//!   stricter would refuse states the reference accepts.

use core::fmt;

/// Maximum number of pinned applications.
pub const MAX_PINS: usize = 64;

/// Maximum length of one application identifier, counted in code points.
pub const MAX_ID_LENGTH: usize = 128;

/// Maximum number of operations in one [`apply_operations`] batch.
pub const MAX_OPERATIONS: usize = 1024;

/// Why a pinned-item operation was refused.
///
/// These are caller errors, not hostile input: the reference raises
/// `ValueError` with the same text for each. `Display` reproduces that text.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum PinError {
    /// A hand-built state repeated one identifier.
    DuplicateAppId,
    /// The identifier was empty, longer than [`MAX_ID_LENGTH`] code points, or
    /// had leading/trailing whitespace.
    InvalidAppId,
    /// A batch held more than [`MAX_OPERATIONS`] operations.
    TooManyOperations(usize),
}

impl PinError {
    /// The reference's message text for this refusal.
    #[must_use]
    pub fn as_str(self) -> &'static str {
        match self {
            Self::DuplicateAppId => "duplicate app_id",
            Self::InvalidAppId => "invalid app_id",
            Self::TooManyOperations(_) => "too many operations",
        }
    }
}

impl fmt::Display for PinError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::TooManyOperations(count) => {
                write!(f, "{}: {count} > {MAX_OPERATIONS}", self.as_str())
            }
            _ => f.write_str(self.as_str()),
        }
    }
}

impl std::error::Error for PinError {}

/// `str.isspace()`: Unicode `White_Space` plus the four C0 separators.
///
/// Rust's `char::is_whitespace` is the `White_Space` property and omits
/// U+001C..=U+001F; Python's `str.strip()` removes them. Using this predicate
/// keeps "has leading or trailing whitespace" identical to the reference.
fn is_python_space(c: char) -> bool {
    c.is_whitespace() || matches!(c, '\u{1c}' | '\u{1d}' | '\u{1e}' | '\u{1f}')
}

/// The reference's `_valid_id`: non-empty, bounded, and already trimmed.
#[must_use]
pub fn is_valid_app_id(app_id: &str) -> bool {
    !app_id.is_empty()
        && app_id.chars().count() <= MAX_ID_LENGTH
        && !app_id.starts_with(is_python_space)
        && !app_id.ends_with(is_python_space)
}

/// An immutable, ordered sequence of unique trusted application IDs.
///
/// The fields are private and there are no setters, so a value that exists is
/// either empty, built by [`add`], or built by [`PinnedItems::new`] — which
/// refuses duplicate ids exactly as the reference's `__post_init__` does.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct PinnedItems {
    items: Vec<String>,
}

impl PinnedItems {
    /// Builds a state from an explicit order.
    ///
    /// Refuses a repeated identifier and nothing else: the reference's
    /// constructor does not run `_valid_id`, so neither does this one.
    ///
    /// # Errors
    ///
    /// [`PinError::DuplicateAppId`] when `items` repeats a value.
    pub fn new(items: Vec<String>) -> Result<Self, PinError> {
        for (position, app_id) in items.iter().enumerate() {
            if items[..position].contains(app_id) {
                return Err(PinError::DuplicateAppId);
            }
        }
        Ok(Self { items })
    }

    /// The empty pin order (the reference's `empty()`).
    #[must_use]
    pub fn empty() -> Self {
        Self { items: Vec::new() }
    }

    /// The pins in order.
    #[must_use]
    pub fn items(&self) -> &[String] {
        &self.items
    }

    /// The number of pins.
    #[must_use]
    pub fn len(&self) -> usize {
        self.items.len()
    }

    /// `true` when nothing is pinned.
    #[must_use]
    pub fn is_empty(&self) -> bool {
        self.items.is_empty()
    }
}

/// `true` when `app_id` is pinned. Refuses an invalid identifier.
///
/// # Errors
///
/// [`PinError::InvalidAppId`] when `app_id` fails [`is_valid_app_id`].
pub fn contains(state: &PinnedItems, app_id: &str) -> Result<bool, PinError> {
    if !is_valid_app_id(app_id) {
        return Err(PinError::InvalidAppId);
    }
    Ok(state.items.iter().any(|item| item == app_id))
}

/// Appends a pin. A duplicate, an invalid id and an over-capacity add are
/// no-ops that return `state` unchanged.
///
/// # Errors
///
/// [`PinError::InvalidAppId`] when `app_id` fails [`is_valid_app_id`].
pub fn add(state: &PinnedItems, app_id: &str) -> Result<PinnedItems, PinError> {
    if !is_valid_app_id(app_id) {
        return Err(PinError::InvalidAppId);
    }
    if state.items.iter().any(|item| item == app_id) || state.items.len() >= MAX_PINS {
        return Ok(state.clone());
    }
    let mut items = state.items.clone();
    items.push(app_id.to_owned());
    Ok(PinnedItems { items })
}

/// Removes a pin. A missing id is a no-op that returns `state` unchanged.
///
/// # Errors
///
/// [`PinError::InvalidAppId`] when `app_id` fails [`is_valid_app_id`].
pub fn remove(state: &PinnedItems, app_id: &str) -> Result<PinnedItems, PinError> {
    if !is_valid_app_id(app_id) {
        return Err(PinError::InvalidAppId);
    }
    if !state.items.iter().any(|item| item == app_id) {
        return Ok(state.clone());
    }
    let items = state
        .items
        .iter()
        .filter(|item| item.as_str() != app_id)
        .cloned()
        .collect();
    Ok(PinnedItems { items })
}

/// Moves an existing pin to a clamped target index, never duplicating it.
///
/// `target_index` is clamped to `0..=len(remaining)`. Python's `move` is
/// spelled `move_to` here because `move` is a Rust keyword; the behaviour is
/// the reference's.
///
/// # Errors
///
/// [`PinError::InvalidAppId`] when `app_id` fails [`is_valid_app_id`].
pub fn move_to(
    state: &PinnedItems,
    app_id: &str,
    target_index: i64,
) -> Result<PinnedItems, PinError> {
    if !is_valid_app_id(app_id) {
        return Err(PinError::InvalidAppId);
    }
    if !state.items.iter().any(|item| item == app_id) {
        return Ok(state.clone());
    }
    let mut remaining: Vec<String> = state
        .items
        .iter()
        .filter(|item| item.as_str() != app_id)
        .cloned()
        .collect();
    let index = target_index.clamp(0, remaining.len() as i64) as usize;
    remaining.insert(index, app_id.to_owned());
    Ok(PinnedItems { items: remaining })
}

/// The pin's position, or `-1` when it is not pinned.
///
/// The `-1` sentinel is the reference's return value and is part of the
/// contract, so it is kept rather than replaced with `Option<usize>`.
///
/// # Errors
///
/// [`PinError::InvalidAppId`] when `app_id` fails [`is_valid_app_id`].
pub fn index_of(state: &PinnedItems, app_id: &str) -> Result<i64, PinError> {
    if !is_valid_app_id(app_id) {
        return Err(PinError::InvalidAppId);
    }
    Ok(match state.items.iter().position(|item| item == app_id) {
        Some(index) => index as i64,
        None => -1,
    })
}

/// One entry of an [`apply_operations`] batch.
///
/// The reference accepts `(name, app_id)` or `(name, app_id, target_index)`
/// with `name` in `{"add", "remove", "move"}` and refuses anything else with
/// `invalid operation` / `unsupported operation`. In Rust the three names and
/// the arity are the enum, so a malformed operation cannot be built: there is
/// no runtime counterpart for those two refusals.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PinOperation {
    /// `("add", app_id)`.
    Add {
        /// The identifier to append.
        app_id: String,
    },
    /// `("remove", app_id)`.
    Remove {
        /// The identifier to drop.
        app_id: String,
    },
    /// `("move", app_id, target_index)`; a two-element tuple defaults the
    /// index to `0`, which this variant spells explicitly.
    Move {
        /// The identifier to reposition.
        app_id: String,
        /// The requested index, clamped by [`move_to`].
        target_index: i64,
    },
}

/// Folds a bounded batch of operations over `state`, in order.
///
/// # Errors
///
/// [`PinError::TooManyOperations`] when the batch exceeds [`MAX_OPERATIONS`],
/// plus any error the individual operation returns. A refused operation stops
/// the fold and leaves the caller's `state` untouched, because `state` is only
/// read.
pub fn apply_operations(
    state: &PinnedItems,
    operations: &[PinOperation],
) -> Result<PinnedItems, PinError> {
    if operations.len() > MAX_OPERATIONS {
        return Err(PinError::TooManyOperations(operations.len()));
    }
    let mut current = state.clone();
    for operation in operations {
        current = match operation {
            PinOperation::Add { app_id } => add(&current, app_id)?,
            PinOperation::Remove { app_id } => remove(&current, app_id)?,
            PinOperation::Move {
                app_id,
                target_index,
            } => move_to(&current, app_id, *target_index)?,
        };
    }
    Ok(current)
}
