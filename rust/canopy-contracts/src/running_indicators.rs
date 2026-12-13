//! Bounded dock running-indicator state derived from trusted application events.
//!
//! Port of `canopy_features/dock/dock_running_indicators.py`, the Python source
//! of truth for the dock's running indicators. The module never observes the
//! desktop, spawns a process, polls, draws a control or measures a clock: the
//! caller feeds already-trusted lifecycle events and receives immutable state
//! from which a dock adapter may later derive an indicator. Event order is
//! explicit and every collection is bounded.
//!
//! # What this module does NOT do
//!
//! * No I/O: it does not read `/proc`, talk to a compositor, D-Bus or X11, or
//!   watch a process. It believes the events it is given.
//! * It does not decide whether an event is *trustworthy*. The trusted host
//!   source is the boundary; this module only decides what a trusted event does
//!   to the indicator state.
//! * It does not approve an application, count UI rows, or draw, animate or
//!   theme an indicator. `running_pid_count` is a fact about the state, not an
//!   approval.
//! * It does not repair a malformed snapshot. A snapshot the reference could
//!   only build by bypassing its constructor cannot be built here at all; see
//!   the divergence note on [`IndicatorState`].

use core::fmt;

/// Maximum number of applications that can show an indicator at once.
pub const MAX_APPS: usize = 64;

/// Maximum number of live processes tracked for one application.
pub const MAX_PIDS_PER_APP: usize = 8;

/// Maximum accepted process id (`2**31 - 1`, the reference's `MAX_PID`).
pub const MAX_PID: i64 = 2_147_483_647;

/// Maximum length of one application identifier, counted in code points.
pub const MAX_ID_LENGTH: usize = 128;

/// Maximum number of events in one [`apply_events`] batch.
pub const MAX_EVENTS: usize = 1024;

/// Why an event or a snapshot was refused.
///
/// The reference raises `ValueError` with the same text for each of these;
/// `Display` reproduces that text.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum IndicatorError {
    /// A snapshot named the same PID twice, or two PIDs for one snapshot entry.
    DuplicateOwnerPid,
    /// A negative event sequence.
    NegativeSequence,
    /// An application identifier that was empty or longer than
    /// [`MAX_ID_LENGTH`] code points.
    InvalidAppId,
    /// A PID outside `1..=`[`MAX_PID`].
    InvalidPid,
    /// A batch held more than [`MAX_EVENTS`] events.
    TooManyEvents(usize),
}

impl IndicatorError {
    /// The reference's message text for this refusal.
    #[must_use]
    pub fn as_str(self) -> &'static str {
        match self {
            Self::DuplicateOwnerPid => "duplicate owner pid",
            Self::NegativeSequence => "sequence must be non-negative",
            Self::InvalidAppId => "invalid app_id",
            Self::InvalidPid => "invalid pid",
            Self::TooManyEvents(_) => "too many events",
        }
    }
}

impl fmt::Display for IndicatorError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::TooManyEvents(count) => {
                write!(f, "{}: {count} > {MAX_EVENTS}", self.as_str())
            }
            _ => f.write_str(self.as_str()),
        }
    }
}

impl std::error::Error for IndicatorError {}

/// A trusted "application started" notification.
///
/// The reference builds `AppStarted(-1, "", 0)` happily and refuses it later,
/// inside `apply_event`. This type refuses it at construction, so an invalid
/// event has no runtime representation: the same inputs are refused, one step
/// earlier. That is the only behavioural difference, and it is named in
/// `rust/README.md`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AppStarted {
    sequence: i64,
    app_id: String,
    pid: i64,
}

/// A trusted "application exited" notification.
///
/// Validated at construction for the same reason as [`AppStarted`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AppExited {
    sequence: i64,
    app_id: String,
    pid: i64,
}

macro_rules! define_event {
    ($name:ident) => {
        impl $name {
            /// Builds the event, refusing an out-of-contract field.
            ///
            /// # Errors
            ///
            /// [`IndicatorError::NegativeSequence`],
            /// [`IndicatorError::InvalidAppId`] or [`IndicatorError::InvalidPid`].
            pub fn new(sequence: i64, app_id: &str, pid: i64) -> Result<Self, IndicatorError> {
                if sequence < 0 {
                    return Err(IndicatorError::NegativeSequence);
                }
                if app_id.is_empty() || app_id.chars().count() > MAX_ID_LENGTH {
                    return Err(IndicatorError::InvalidAppId);
                }
                if !(1..=MAX_PID).contains(&pid) {
                    return Err(IndicatorError::InvalidPid);
                }
                Ok(Self {
                    sequence,
                    app_id: app_id.to_owned(),
                    pid,
                })
            }

            /// The event's sequence number.
            #[must_use]
            pub fn sequence(&self) -> i64 {
                self.sequence
            }

            /// The application the event names.
            #[must_use]
            pub fn app_id(&self) -> &str {
                &self.app_id
            }

            /// The process the event names.
            #[must_use]
            pub fn pid(&self) -> i64 {
                self.pid
            }
        }
    };
}

define_event!(AppStarted);
define_event!(AppExited);

/// One trusted lifecycle event.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum AppEvent {
    /// A process for an application started.
    Started(AppStarted),
    /// A process for an application exited.
    Exited(AppExited),
}

impl AppEvent {
    /// The event's sequence number.
    #[must_use]
    pub fn sequence(&self) -> i64 {
        match self {
            Self::Started(event) => event.sequence(),
            Self::Exited(event) => event.sequence(),
        }
    }

    /// The application the event names.
    #[must_use]
    pub fn app_id(&self) -> &str {
        match self {
            Self::Started(event) => event.app_id(),
            Self::Exited(event) => event.app_id(),
        }
    }

    /// The process the event names.
    #[must_use]
    pub fn pid(&self) -> i64 {
        match self {
            Self::Started(event) => event.pid(),
            Self::Exited(event) => event.pid(),
        }
    }
}

/// An immutable, sequence-stamped mapping of live process IDs to app IDs.
///
/// A PID names exactly one live process, so a snapshot that repeats a PID is
/// refused: otherwise a consumer could report two running processes for one
/// PID. `owners` is a typed `(pid, app_id)` list, which makes the reference's
/// malformed shapes (`(101, "nemo", 9)`, a non-`int` pid, a non-`bool`
/// sequence) unrepresentable here; the reference keeps them constructible and
/// leaves them to its consumers.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct IndicatorState {
    sequence: i64,
    owners: Vec<(i64, String)>,
}

impl IndicatorState {
    /// Builds a snapshot, refusing a repeated PID.
    ///
    /// # Errors
    ///
    /// [`IndicatorError::DuplicateOwnerPid`] when one PID appears twice.
    pub fn new(sequence: i64, owners: Vec<(i64, String)>) -> Result<Self, IndicatorError> {
        for (position, (pid, _)) in owners.iter().enumerate() {
            if owners[..position].iter().any(|(earlier, _)| earlier == pid) {
                return Err(IndicatorError::DuplicateOwnerPid);
            }
        }
        Ok(Self { sequence, owners })
    }

    /// The reference's `empty_state()`: sequence `-1`, no owners.
    #[must_use]
    pub fn empty() -> Self {
        Self {
            sequence: -1,
            owners: Vec::new(),
        }
    }

    /// The sequence number of the last accepted event (`-1` when empty).
    #[must_use]
    pub fn sequence(&self) -> i64 {
        self.sequence
    }

    /// The `(pid, app_id)` owners, sorted by PID then app id.
    #[must_use]
    pub fn owners(&self) -> &[(i64, String)] {
        &self.owners
    }
}

/// Sorts owners the way the reference does (`sorted(owners.items())`).
fn sorted(owners: &[(i64, String)]) -> Vec<(i64, String)> {
    let mut out = owners.to_vec();
    out.sort_by(|left, right| left.0.cmp(&right.0).then_with(|| left.1.cmp(&right.1)));
    out
}

/// Applies one trusted event to a mutable owner map.
///
/// Mirrors `_fold`: a stale event only advances nothing (the caller has already
/// returned `state` for it), a duplicate start only advances the sequence, a
/// PID handed to another application only succeeds when capacity allows it, and
/// an exit only removes the PID when the owner still matches.
fn fold(
    mut owners: Vec<(i64, String)>,
    sequence: i64,
    event: &AppEvent,
) -> (Vec<(i64, String)>, i64) {
    let event_sequence = event.sequence();
    if event_sequence <= sequence {
        return (owners, sequence);
    }
    match event {
        AppEvent::Started(started) => {
            let pid = started.pid();
            let app_id = started.app_id();
            let previous = owners
                .iter()
                .find(|(owner_pid, _)| *owner_pid == pid)
                .map(|(_, owner)| owner.clone());
            if previous.as_deref() == Some(app_id) {
                return (owners, event_sequence);
            }
            let reuse = previous.is_some();
            // Capacity is judged after the old owner is removed, but a refused
            // reuse must leave the original owners untouched, so the trial
            // removal happens on a copy.
            let mut check = owners.clone();
            if reuse {
                check.retain(|(owner_pid, _)| *owner_pid != pid);
            }
            let pid_count = check.iter().filter(|(_, owner)| owner == app_id).count();
            let mut apps: Vec<&str> = check.iter().map(|(_, owner)| owner.as_str()).collect();
            if !apps.contains(&app_id) {
                apps.push(app_id);
            }
            if pid_count >= MAX_PIDS_PER_APP || apps.len() > MAX_APPS {
                return (owners, event_sequence);
            }
            if reuse {
                owners.retain(|(owner_pid, _)| *owner_pid != pid);
            }
            owners.push((pid, app_id.to_owned()));
            (owners, event_sequence)
        }
        AppEvent::Exited(exited) => {
            let pid = exited.pid();
            if owners
                .iter()
                .find(|(owner_pid, _)| *owner_pid == pid)
                .map(|(_, owner)| owner.as_str())
                != Some(exited.app_id())
            {
                return (owners, event_sequence);
            }
            owners.retain(|(owner_pid, _)| *owner_pid != pid);
            (owners, event_sequence)
        }
    }
}

/// Applies one trusted event; stale, duplicate and overflow events are ignored.
///
/// Ignoring rather than raising keeps an event-driven consumer alive when a
/// compositor emits duplicate, late or excessive notifications. Every accepted
/// or ignored event still advances the sequence, so old events cannot be
/// replayed later to mutate the indicator state.
///
/// # Errors
///
/// Never for an event, which is validated when it is built. The `Result` exists
/// because the reference's signature is fallible and later checks may be added;
/// it also keeps the call shape uniform with [`apply_events`].
pub fn apply_event(
    state: &IndicatorState,
    event: &AppEvent,
) -> Result<IndicatorState, IndicatorError> {
    if event.sequence() <= state.sequence {
        return Ok(state.clone());
    }
    let (owners, sequence) = fold(state.owners.clone(), state.sequence, event);
    IndicatorState::new(sequence, sorted(&owners))
}

/// Folds a bounded batch of trusted events in arrival order.
///
/// # Errors
///
/// [`IndicatorError::TooManyEvents`] when the batch exceeds [`MAX_EVENTS`].
pub fn apply_events(
    state: &IndicatorState,
    events: &[AppEvent],
) -> Result<IndicatorState, IndicatorError> {
    if events.len() > MAX_EVENTS {
        return Err(IndicatorError::TooManyEvents(events.len()));
    }
    if events.is_empty() {
        return Ok(state.clone());
    }
    let mut owners = state.owners.clone();
    let mut sequence = state.sequence;
    for event in events {
        (owners, sequence) = fold(owners, sequence, event);
    }
    if sequence == state.sequence {
        return Ok(state.clone());
    }
    IndicatorState::new(sequence, sorted(&owners))
}

/// Sorted identifiers with at least one live process, each exactly once.
#[must_use]
pub fn indicator_ids(state: &IndicatorState) -> Vec<&str> {
    let mut ids: Vec<&str> = state
        .owners
        .iter()
        .map(|(_, owner)| owner.as_str())
        .collect();
    ids.sort_unstable();
    ids.dedup();
    ids
}

/// `true` when `app_id` has at least one live process.
#[must_use]
pub fn has_indicator(state: &IndicatorState, app_id: &str) -> bool {
    state.owners.iter().any(|(_, owner)| owner == app_id)
}

/// Number of live processes owned by `app_id`.
#[must_use]
pub fn running_pid_count(state: &IndicatorState, app_id: &str) -> usize {
    state
        .owners
        .iter()
        .filter(|(_, owner)| owner == app_id)
        .count()
}
