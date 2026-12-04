//! The wire model: five total states, a closed reason vocabulary and four
//! independent domain readings.

/// Stable identifier for the document this binary emits.
///
/// Bumped from the Python provider's `v1` because the power token vocabulary
/// gained `full`/`not-charging` and the session row gained `seat`. A consumer
/// that only understands `v1` refuses the document instead of half-reading it.
pub const SCHEMA: &str = "canopy.quick-controls.host-status.v2";

/// Domain order used for serialization.
pub const DOMAINS: [&str; 4] = ["network", "audio", "power", "session"];

/// The five outcomes every domain can have.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum State {
    /// The domain answered with a real value.
    Present,
    /// The input does not exist (no battery, no card list, no session env).
    Absent,
    /// The input exists but could not be read.
    Unreadable,
    /// The input was read but its content is not in the accepted vocabulary.
    Unrecognised,
    /// The input exceeded its byte or entry bound.
    Truncated,
}

impl State {
    /// Stable wire token for this state.
    pub const fn as_str(self) -> &'static str {
        match self {
            State::Present => "present",
            State::Absent => "absent",
            State::Unreadable => "unreadable",
            State::Unrecognised => "unrecognised",
            State::Truncated => "truncated",
        }
    }
}

/// Closed reason vocabulary. Every reason string on the wire is one of these
/// tokens, so no file content, path or environment value can leak into a
/// human-readable explanation.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Reason {
    /// The domain answered; nothing is missing.
    Ok,
    /// The declared input does not exist.
    FileAbsent,
    /// The input exists but could not be read.
    FileUnreadable,
    /// The input was larger than its byte or entry bound.
    FileTooLarge,
    /// The input was readable but did not match the accepted shape.
    MalformedContent,
    /// The input is not a regular file (symlink, directory, device).
    NotRegularFile,
    /// A number was outside its accepted range.
    OutOfRange,
    /// The ALSA card list exists but names no card.
    NoAudioCards,
    /// No power supply of type `battery` exists.
    NoBattery,
    /// The audio card list is real but no default sink was declared or readable.
    NoDefaultSink,
    /// No lock signal file was declared or readable.
    NoLockSignal,
    /// `XDG_SESSION_TYPE` is not set.
    SessionUnset,
    /// `XDG_SEAT` is not set.
    SeatUnset,
    /// A kernel status word is outside the five known statuses.
    UnrecognisedStatus,
}

impl Reason {
    /// Stable wire token for this reason.
    pub const fn as_str(self) -> &'static str {
        match self {
            Reason::Ok => "ok",
            Reason::FileAbsent => "file-absent",
            Reason::FileUnreadable => "file-unreadable",
            Reason::FileTooLarge => "file-too-large",
            Reason::MalformedContent => "malformed-content",
            Reason::NotRegularFile => "not-regular-file",
            Reason::OutOfRange => "out-of-range",
            Reason::NoAudioCards => "no-audio-cards",
            Reason::NoBattery => "no-battery",
            Reason::NoDefaultSink => "no-default-sink",
            Reason::NoLockSignal => "no-lock-signal",
            Reason::SessionUnset => "session-unset",
            Reason::SeatUnset => "seat-unset",
            Reason::UnrecognisedStatus => "unrecognised-status",
        }
    }

    /// The state this reason implies for a domain that could not answer.
    pub const fn state(self) -> State {
        match self {
            Reason::Ok => State::Present,
            Reason::FileAbsent
            | Reason::NoAudioCards
            | Reason::NoBattery
            | Reason::SessionUnset => State::Absent,
            Reason::FileTooLarge => State::Truncated,
            Reason::MalformedContent | Reason::OutOfRange | Reason::UnrecognisedStatus => {
                State::Unrecognised
            }
            Reason::FileUnreadable
            | Reason::NotRegularFile
            | Reason::NoDefaultSink
            | Reason::NoLockSignal
            | Reason::SeatUnset => State::Unreadable,
        }
    }
}

impl From<crate::read::ReadError> for Reason {
    fn from(error: crate::read::ReadError) -> Self {
        use crate::read::ReadError;
        match error {
            ReadError::Absent => Reason::FileAbsent,
            ReadError::Unreadable => Reason::FileUnreadable,
            ReadError::NotRegular => Reason::NotRegularFile,
            ReadError::TooLarge => Reason::FileTooLarge,
            ReadError::Malformed => Reason::MalformedContent,
        }
    }
}

impl From<crate::read::ListError> for Reason {
    fn from(error: crate::read::ListError) -> Self {
        use crate::read::ListError;
        match error {
            ListError::Absent => Reason::FileAbsent,
            ListError::Unreadable => Reason::FileUnreadable,
        }
    }
}

/// Which input answered the network question.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Signal {
    /// `/proc/net/route` carried a default route (or a parsed table without one).
    Route,
    /// The route table was unavailable; `/sys/class/net/*/operstate` answered.
    Operstate,
}

impl Signal {
    /// Stable wire token for this signal.
    pub const fn as_str(self) -> &'static str {
        match self {
            Signal::Route => "route",
            Signal::Operstate => "operstate",
        }
    }
}

/// Every kernel `status` word the power domain distinguishes, plus `Unknown`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PowerState {
    /// Kernel said `Charging`.
    Charging,
    /// Kernel said `Discharging`.
    Discharging,
    /// Kernel said `Full` — plugged in and topped off.
    Full,
    /// Kernel said `Not charging` — on mains but held below full.
    NotCharging,
    /// Kernel said `Unknown`, said nothing, or said something unlisted.
    Unknown,
}

impl PowerState {
    /// Stable wire token for this status.
    pub const fn as_str(self) -> &'static str {
        match self {
            PowerState::Charging => "charging",
            PowerState::Discharging => "discharging",
            PowerState::Full => "full",
            PowerState::NotCharging => "not-charging",
            PowerState::Unknown => "unknown",
        }
    }
}

/// Session types accepted from `XDG_SESSION_TYPE`, lowercased.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SessionType {
    /// An X11 session.
    X11,
    /// A Wayland session.
    Wayland,
    /// A text console.
    Tty,
    /// A Mir session.
    Mir,
    /// The session declared itself unspecified.
    Unspecified,
}

impl SessionType {
    /// Stable wire token for this type.
    pub const fn as_str(self) -> &'static str {
        match self {
            SessionType::X11 => "x11",
            SessionType::Wayland => "wayland",
            SessionType::Tty => "tty",
            SessionType::Mir => "mir",
            SessionType::Unspecified => "unspecified",
        }
    }

    /// Parse a declared session type; `None` means "not in the vocabulary".
    pub fn parse(raw: &str) -> Option<Self> {
        match raw {
            "x11" => Some(SessionType::X11),
            "wayland" => Some(SessionType::Wayland),
            "tty" => Some(SessionType::Tty),
            "mir" => Some(SessionType::Mir),
            "unspecified" => Some(SessionType::Unspecified),
            _ => None,
        }
    }
}

/// Network connectivity as one connected/disconnected fact.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct NetworkStatus {
    /// Always present.
    pub state: State,
    /// Always present and never empty.
    pub reason: Reason,
    /// `Some(true)` only when a default route or an `up` interface was found.
    pub connected: Option<bool>,
    /// Interface that carries the answer; `None` when disconnected.
    pub interface: Option<String>,
    /// Which input answered.
    pub signal: Option<Signal>,
    /// Secondary gaps, in discovery order.
    pub notes: Vec<Reason>,
}

/// Audio presence plus the first ALSA card and optional default sink.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AudioStatus {
    /// Always present.
    pub state: State,
    /// Always present and never empty.
    pub reason: Reason,
    /// Card index 0..=255.
    pub card_index: Option<u8>,
    /// Card name as printed by `/proc/asound/cards`.
    pub card_name: Option<String>,
    /// Declared default sink, when one was readable.
    pub default_sink: Option<String>,
    /// Secondary gaps, in discovery order.
    pub notes: Vec<Reason>,
}

/// Battery presence, charge and the kernel's own status word.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PowerStatus {
    /// Always present.
    pub state: State,
    /// Always present and never empty.
    pub reason: Reason,
    /// One of the five kernel statuses, or `None` when no battery exists.
    pub status: Option<PowerState>,
    /// Raw kernel spelling, preserved so `Full`/`Not charging` stay explainable.
    pub detail: Option<String>,
    /// Charge percentage 0..=100; `None` when unreadable or out of range.
    pub percent: Option<u8>,
    /// Power-supply device name, e.g. `BAT0`.
    pub device: Option<String>,
    /// Secondary gaps, in discovery order.
    pub notes: Vec<Reason>,
}

/// Session type, seat, desktop and lock as independent fields.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SessionStatus {
    /// Always present.
    pub state: State,
    /// Always present and never empty.
    pub reason: Reason,
    /// Declared session type; never inferred from the absence of `DISPLAY`.
    pub session_type: Option<SessionType>,
    /// Declared seat, e.g. `seat0`.
    pub seat: Option<String>,
    /// First `XDG_CURRENT_DESKTOP` token.
    pub desktop: Option<String>,
    /// Lock signal, when one was declared and readable.
    pub locked: Option<bool>,
    /// Secondary gaps, in discovery order.
    pub notes: Vec<Reason>,
}

/// One document: four independent readings.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HostStatus {
    /// Connectivity.
    pub network: NetworkStatus,
    /// Audio presence.
    pub audio: AudioStatus,
    /// Battery.
    pub power: PowerStatus,
    /// Session.
    pub session: SessionStatus,
}

impl HostStatus {
    /// Serialize the document as one compact JSON object.
    pub fn to_json(&self) -> String {
        crate::serialize::to_json(self)
    }

    /// Render a short human summary, one line per domain.
    pub fn to_human(&self) -> String {
        crate::serialize::to_human(self)
    }
}

/// Append a note at most once and keep the list bounded.
pub(crate) fn push_note(notes: &mut Vec<Reason>, reason: Reason) {
    const MAX_NOTES: usize = 4;
    if reason != Reason::Ok && !notes.contains(&reason) && notes.len() < MAX_NOTES {
        notes.push(reason);
    }
}
