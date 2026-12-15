//! Dock activation outcome: one click in, one decision and its sentences out.
//!
//! `canopy_features/dock/dock_activation_outcome.py` is the table today: an
//! eleven-row fold from the facts one click may know to the single
//! `CANOPY_DOCK_ACTIVATED` line that click earns. That module already says of
//! itself that it "never opens a display, a socket, a file or a process, never
//! polls, never launches and never raises anything" — the platform calls it
//! describes (`GIO` launch, the xcb raise, the window observer) live in
//! `prototype/classic/main.cpp`, on the other side of the fact boundary.
//!
//! That is the whole reason this decision is a Rust candidate: **the fold is
//! already pure, and the impurity is already somewhere else.** What is being
//! ported is the part that decides *which* token and *which* sentence a click
//! earns, given facts somebody else observed. Nothing here launches, raises,
//! polls, reads the environment or looks at a clock.
//!
//! One channel, one cause
//! ---------------------
//! The Python table takes two nullable booleans (`raise_accepted`,
//! `launch_accepted`), a nullable `read_back`, a nullable
//! `preview_visible` and the launch-observation facts (`launch_observed`,
//! `launch_ended`, `launch_unobservable`) — arguments a C caller would have
//! to pass as pointers, and chances to pass `NULL` for "the caller could not
//! observe". Here each of them is a closed set whose *unknown* member is a
//! stated value (`raise=unattempted`, `launch=unattempted`,
//! `launch_observation=unobserved`, `read_back=unobserved`,
//! `preview=unobserved`), so there is no absent argument to omit: a fact that
//! has not been observed is spelled, not dropped.
//!
//! Presence is one value, not two booleans. [`Presence`] is the same enum
//! `crate::decide` already uses: `Absent`, `Hidden`, `Visible`. "Hidden" is a
//! kind of present, so the Python table's impossible pair
//! (`installed=false, hidden=true`) has no spelling here at all, and
//! `presence=hidden` cannot be folded into "not installed" by a caller that
//! forgot a flag.
//!
//! Finally the sentence is derived from a [`Cause`], never from a reason
//! string. In Python `_refusal()` takes the reason and the message as two
//! independent arguments, and `unavailable` alone is the reason for two
//! different sentences ("is not installed on this system" and "could not be
//! launched"). A `Cause` carries its own token and its own sentence tail, so
//! the pair cannot be mismatched.
//!
//! The platform half stays in C++
//! -------------------------------
//! `WindowActivationState::resolveActivation()` still decides whether a click
//! is FOCUS, LAUNCH, REJECT or IGNORE on the compiled side, and
//! `main.cpp` still performs the launch, the raise and the read-back. This
//! module answers what those facts *mean*; it does not observe them. Until a
//! migration deletes the Python table, `tests/activation_parity.rs` runs both
//! and fails if they disagree.

use std::fmt;

use crate::decide::Presence;

/// Longest dock label accepted, in bytes.
///
/// The label is copied into a sentence, so an unbounded label would size an
/// unbounded `format!` at the C boundary. The nine table labels are far
/// shorter; a longer one cannot name a tile.
pub const MAX_TILE_BYTES: usize = 64;

/// Longest fact line accepted, in bytes.
///
/// The widest line is a window row with four fields; this cap refuses a sheet
/// rather than letting a caller size the parse.
pub const MAX_FACT_LINE_BYTES: usize = 256;

/// Most non-empty fact lines one sheet may carry.
///
/// This is the sheet's only structural bound: every window row is a line, so
/// The same cap bounds the window list, and the eleven value keys cannot reach
/// it on their own. The cap is fixed and generous - the widest legal sheet states
/// eleven facts and no more than the remaining lines' worth of windows.
pub const MAX_FACT_LINES: usize = 32;

/// Largest X window id the fold accepts (`0xFFFF_FFFF`).
///
/// `0` is not a window id: it is what [`ActivationPlan::window_id`] answers
/// when the click raised nothing, so it can never be confused with an address.
pub const MAX_WINDOW_ID: u32 = u32::MAX;

/// Every dock tile that has an activation outcome, in the Python table's order.
///
/// `Trash` is here and is not in [`crate::allowlist::DOCK_TILES`]: it is a
/// location, not an approved application, so it never reaches the launcher but
/// it does have a click outcome.
pub const ACTIVATION_TILES: [&str; 9] = [
    "Browser", "Mail", "Files", "Calendar", "Photos", "Music", "Terminal", "Settings", "Trash",
];

/// Which surface one tile owns, or `None` when the label is not a dock tile.
///
/// The three in-window tiles keep one action each and never reach the focus
/// branch: `Files` previews, `Settings` opens a panel, `Trash` previews a
/// location.
#[must_use]
pub fn surface(tile: &str) -> Option<Surface> {
    Some(match tile {
        "Files" => Surface::Preview,
        "Settings" => Surface::Panel,
        "Trash" => Surface::Location,
        "Browser" | "Mail" | "Calendar" | "Photos" | "Music" | "Terminal" => Surface::App,
        _ => return None,
    })
}

/// What a tile's click drives.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Surface {
    /// An approved application: the click may launch or focus it.
    App,
    /// An in-window preview (Files).
    Preview,
    /// An in-window panel (Settings).
    Panel,
    /// A filesystem location (Trash).
    Location,
}

/// The intent gate's answer, as `WindowActivationState::resolveActivation`
/// spells it.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Intent {
    /// The app is running and the raise is what this click may do.
    Focus,
    /// The app is stopped and this click may start it.
    Launch,
    /// Nothing may happen: no grant, nothing installed, or nothing shown.
    Reject,
    /// Nothing may happen because the launcher is off and the app is running.
    Ignore,
    /// An in-window preview.
    Preview,
    /// An in-window panel.
    Panel,
}

impl Intent {
    /// The uppercase name the C++ intent gate, the log line and the Python
    /// table use for this intent.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Intent::Focus => "FOCUS",
            Intent::Launch => "LAUNCH",
            Intent::Reject => "REJECT",
            Intent::Ignore => "IGNORE",
            Intent::Preview => "PREVIEW",
            Intent::Panel => "PANEL",
        }
    }

    /// The integer the C face reports for this intent, stable across versions.
    ///
    /// `0` FOCUS, `1` LAUNCH, `2` REJECT, `3` IGNORE, `4` PREVIEW, `5` PANEL.
    #[must_use]
    pub fn code(self) -> i32 {
        match self {
            Intent::Focus => 0,
            Intent::Launch => 1,
            Intent::Reject => 2,
            Intent::Ignore => 3,
            Intent::Preview => 4,
            Intent::Panel => 5,
        }
    }
}

/// Which display backend the session runs on.
///
/// This is the only fact that makes a raise impossible in principle rather
/// than merely unsuccessful: Wayland gives no client a way to address another
/// client's surface.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Backend {
    /// X11: another client's window can be addressed by id.
    Xcb,
    /// Wayland: no address exists, so the click is refused as unsupported.
    Wayland,
    /// No display: nothing can be raised and nothing is claimed.
    Headless,
}

/// What became of the activation request the click sent.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Raise {
    /// No request was sent, so no claim about one may be made.
    Unattempted,
    /// The window system accepted the request.
    Accepted,
    /// The window system refused the request.
    Refused,
}

/// What a read-back of `_NET_ACTIVE_WINDOW` said about the raise.
///
/// This is a fact the caller supplies, not a gate: a disagreement is reported
/// beside the accepted raise and never rewrites the `focused` token.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum ReadBack {
    /// Nothing read the active window back; the claim stays at `request`.
    Unobserved,
    /// The raised id was `_NET_ACTIVE_WINDOW`.
    Matched,
    /// The raised id was not `_NET_ACTIVE_WINDOW`.
    Mismatched,
}

/// The owner's closed `active` vocabulary for the observation written beside a
/// `focused` line.
///
/// These are the three states this fold can derive from [`ReadBack`]. The
/// fourth owner state (`unsupported`) belongs to a platform with no observer;
/// this pure fold has no such fact, so it cannot claim one. A read-back never
/// changes the token: it only fills these fields and the verification basis.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum ObservedActive {
    /// The raised id was observed active.
    Active,
    /// A different window was active, or the request named none.
    OtherActive,
    /// No readable property, no active window, and no read-back fact.
    NotObserved,
}

impl ObservedActive {
    /// The exact word the Python table writes in `active=`.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            ObservedActive::Active => "active",
            ObservedActive::OtherActive => "other_active",
            ObservedActive::NotObserved => "not_observed",
        }
    }
}

/// What became of the start request the click sent.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum LaunchAttempt {
    /// No start was requested, so no `launched` line may be written.
    Unattempted,
    /// GIO accepted the start request.
    Accepted,
    /// GIO refused the start request.
    Refused,
}

/// What the shell saw after an accepted start request.
///
/// `launch=accepted` is only the hand-off: GIO can return TRUE for a request
/// nobody answers. Python's three launch-observation facts are one closed set
/// here, so an accepted request that was not watched is `Unobserved`, not a
/// start. The four values mirror `LaunchOutcome::State` in the compiled
/// producer (`Requested`, `Accepted`, `Ended`, `Started`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum LaunchObservation {
    /// The request left this process, but no process was seen either way.
    Unobserved,
    /// A process was seen and was still alive after the bounded wait.
    Started,
    /// A process this tree spawned was seen, then was gone inside the wait.
    Ended,
    /// The entry named no program, so nothing could be observed.
    Unobservable,
}

/// The visible state a preview click produced, as the caller read it off the
/// view afterwards.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum PreviewVisibility {
    /// The caller did not look, so no direction may be reported.
    Unobserved,
    /// The view was visible when the click finished.
    Opened,
    /// The view was not visible when the click finished.
    Closed,
}

/// The basis of a `focused` claim.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Verification {
    /// An activation request was handed to the window system.
    Request,
    /// The request was made and `_NET_ACTIVE_WINDOW` agreed afterwards.
    ReadBack,
}

impl Verification {
    /// The integer the C face reports, stable across versions.
    ///
    /// `1` request, `2` read-back; `0` is "no verification", which no
    /// `focused` outcome may carry.
    #[must_use]
    pub fn code(self) -> i32 {
        match self {
            Verification::Request => 1,
            Verification::ReadBack => 2,
        }
    }

    /// The word the Python table writes in the outcome's `verification` field.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Verification::Request => "request",
            Verification::ReadBack => "read_back",
        }
    }
}

/// Why a click resolved to nothing, and the two strings that say so.
///
/// A cause is finer than a refusal reason on purpose: `unavailable` is the
/// reason for both "not installed" and "the start was refused", and those are
/// different sentences. Carrying the cause is what stops a caller pairing one
/// reason with the other sentence.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Cause {
    /// No allowlisted desktop entry exists on this machine.
    NotInstalled,
    /// An allowlisted entry exists and this session does not show it.
    Hidden,
    /// The launcher accepted the request to start and the start failed.
    LaunchRefused,
    /// A watched spawn existed and was gone before the bounded wait ended.
    LaunchUnverified,
    /// The launcher is off and the app is running, so nothing may be done.
    LauncherDisabledWhileRunning,
    /// The launcher is off and the app is stopped, so nothing may start.
    LauncherDisabledWhileStopped,
    /// The app is running and this click holds no activation grant.
    NoGrant,
    /// The backend cannot carry an activation request at all.
    UnsupportedBackend,
    /// No live window owned by this tile could be addressed.
    NoWindow,
    /// The window system refused the activation request.
    RaiseRefused,
    /// The request was made and the read-back said the window is not active.
    NotActive,
    /// The Files preview could not be created in this session.
    NoPreview,
    /// The Settings panel has no usable target in this session.
    NoPanelTarget,
    /// The session has no Trash folder for the Trash tile to preview.
    NoTrashFolder,
}

impl Cause {
    /// The `refused:<reason>` token this cause writes.
    #[must_use]
    pub fn token(self) -> &'static str {
        match self {
            Cause::NotInstalled | Cause::LaunchRefused => "refused:unavailable",
            Cause::Hidden => "refused:hidden",
            Cause::LaunchUnverified => "refused:launch_unverified",
            Cause::LauncherDisabledWhileRunning => "refused:intent_ignore",
            Cause::LauncherDisabledWhileStopped => "refused:intent_reject",
            Cause::NoGrant => "refused:no_grant",
            Cause::UnsupportedBackend => "refused:unsupported",
            Cause::NoWindow => "refused:no_window",
            Cause::RaiseRefused | Cause::NotActive => "refused:raise_failed",
            Cause::NoPreview => "refused:no_preview",
            Cause::NoPanelTarget => "refused:no_target",
            Cause::NoTrashFolder => "refused:no_trash_location",
        }
    }

    /// The reason inside the token, without the `refused:` prefix.
    ///
    /// This is the vocabulary `dock_activation_outcome.REASONS` declares and
    /// the value an outcome's `reason` field carries.
    #[must_use]
    pub fn reason(self) -> &'static str {
        match self {
            Cause::NotInstalled | Cause::LaunchRefused => "unavailable",
            Cause::Hidden => "hidden",
            Cause::LaunchUnverified => "launch_unverified",
            Cause::LauncherDisabledWhileRunning => "intent_ignore",
            Cause::LauncherDisabledWhileStopped => "intent_reject",
            Cause::NoGrant => "no_grant",
            Cause::UnsupportedBackend => "unsupported",
            Cause::NoWindow => "no_window",
            Cause::RaiseRefused | Cause::NotActive => "raise_failed",
            Cause::NoPreview => "no_preview",
            Cause::NoPanelTarget => "no_target",
            Cause::NoTrashFolder => "no_trash_location",
        }
    }

    /// The sentence this cause earns, after the tile name.
    ///
    /// The em dash in the Trash sentence is U+2014, exactly as the Python
    /// table writes it; the parity test compares the rendered sentence.
    #[must_use]
    pub fn sentence_tail(self) -> &'static str {
        match self {
            Cause::NotInstalled => " is not installed on this system",
            Cause::Hidden => " is present but hidden from this session",
            Cause::LaunchRefused => " could not be launched",
            Cause::LaunchUnverified => " \u{2014} the launch could not be verified",
            Cause::LauncherDisabledWhileRunning => " activation ignored: launcher disabled",
            Cause::LauncherDisabledWhileStopped => {
                " cannot be launched: system app launching is off in this session"
            }
            Cause::NoGrant
            | Cause::UnsupportedBackend
            | Cause::NoWindow
            | Cause::RaiseRefused
            | Cause::NotActive => " is running; focus is unavailable",
            Cause::NoPreview => " preview was not created in this session",
            Cause::NoPanelTarget => " could not be opened: no usable panel target",
            Cause::NoTrashFolder => " \u{2014} no Trash folder on this system",
        }
    }

    /// The companion `CANOPY_DOCK_FOCUS_RAISE_FAILED` cause, when one exists.
    ///
    /// Only the FOCUS family sends an activation request, so only those causes
    /// have a companion line. A refusal that never attempted a raise has
    /// nothing to explain.
    #[must_use]
    pub fn focus_cause(self) -> Option<&'static str> {
        match self {
            Cause::UnsupportedBackend => Some("unsupported-backend"),
            Cause::NoWindow => Some("no-live-window"),
            Cause::RaiseRefused => Some("request-refused"),
            Cause::NotActive => Some("not-active"),
            _ => None,
        }
    }
}

/// One window as the observer saw it, including rows it refused to attribute.
///
/// `owner` is the published attribution (`""` when the observer withheld one).
/// `pid_app` and `class_app` are the two evidence channels after they were
/// resolved against the approved table. A row is *unattributed* when `owner`
/// is empty; it still carries its evidence, so the click can refuse instead of
/// launching a second instance.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct WindowFact<'a> {
    /// The X window id.
    pub window_id: u32,
    /// The published owner: `""` when unattributed.
    pub owner: &'a str,
    /// The app the PID evidence names: `""` when there is none.
    pub pid_app: &'a str,
    /// The app the `WM_CLASS` evidence names: `""` when there is none.
    pub class_app: &'a str,
}

/// Why a fact sheet could not become a decision.
///
/// Every variant is a refused input, never an outcome: a caller that receives
/// one has learned nothing about the machine and must not render a sentence
/// from it. This is the Python `OutcomeError`/`TypeError` boundary, with one
/// difference: a fact that is *missing* (no `raise=`, no `preview=`) is an
/// error here too, exactly as `raise_accepted is None` is in Python, because a
/// click that did not try cannot report that it did.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ActivationError {
    /// The dock label is longer than [`MAX_TILE_BYTES`].
    TileTooLong,
    /// The dock label is not one of [`ACTIVATION_TILES`].
    UnknownTile,
    /// The sheet carries more than [`MAX_FACT_LINES`] non-empty lines.
    TooManyFacts,
    /// A line is longer than [`MAX_FACT_LINE_BYTES`].
    LineTooLong {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// A line is not `key=value` with a key this fold reads.
    UnknownFact {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// The same key is stated twice.
    DuplicateFact {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// A value is outside its key's closed vocabulary.
    UnknownValue {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// A window row names an app id that is not a dock tile.
    UnknownAppId {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// A window id is `0`, negative or too large.
    WindowIdRange {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// The same window id is named twice.
    DuplicateWindow {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// A window's published owner disagrees with its own evidence.
    EvidenceDisagrees {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// The click may launch, but no `launch=` fact says what the attempt did.
    LaunchNotStated,
    /// An observation was stated for a launch the OS did not accept.
    LaunchObservationRequiresAccept,
    /// The click may focus, but no `raise=` fact says what the attempt did.
    RaiseNotStated,
    /// A preview tile was clicked, but no `preview=` fact says what it showed.
    PreviewNotStated,
}

impl fmt::Display for ActivationError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            ActivationError::TileTooLong => {
                write!(formatter, "dock label exceeds {MAX_TILE_BYTES} bytes")
            }
            ActivationError::UnknownTile => write!(formatter, "label is not a dock tile"),
            ActivationError::TooManyFacts => {
                write!(formatter, "fact sheet has more than {MAX_FACT_LINES} lines")
            }
            ActivationError::LineTooLong { line } => write!(
                formatter,
                "fact line {line} exceeds {MAX_FACT_LINE_BYTES} bytes"
            ),
            ActivationError::UnknownFact { line } => {
                write!(formatter, "fact line {line} is not a key this table reads")
            }
            ActivationError::DuplicateFact { line } => {
                write!(formatter, "fact line {line} states a key twice")
            }
            ActivationError::UnknownValue { line } => {
                write!(
                    formatter,
                    "fact line {line} states a value outside its vocabulary"
                )
            }
            ActivationError::UnknownAppId { line } => {
                write!(
                    formatter,
                    "fact line {line} names an app id that is not a dock tile"
                )
            }
            ActivationError::WindowIdRange { line } => write!(
                formatter,
                "fact line {line} has a window id outside 1..={MAX_WINDOW_ID}"
            ),
            ActivationError::DuplicateWindow { line } => {
                write!(formatter, "fact line {line} repeats a window id")
            }
            ActivationError::EvidenceDisagrees { line } => write!(
                formatter,
                "fact line {line} attributes a window against its own evidence"
            ),
            ActivationError::LaunchNotStated => {
                write!(
                    formatter,
                    "launch= is required: a click cannot log launched without an attempt"
                )
            }
            ActivationError::LaunchObservationRequiresAccept => {
                write!(formatter, "an observed launch requires an accepted launch")
            }
            ActivationError::RaiseNotStated => {
                write!(
                    formatter,
                    "raise= is required: a click cannot log focused without an attempt"
                )
            }
            ActivationError::PreviewNotStated => {
                write!(
                    formatter,
                    "preview= is required: a preview must report the state it produced"
                )
            }
        }
    }
}

impl std::error::Error for ActivationError {}

/// Everything one click is allowed to know, parsed and validated.
///
/// Built by [`ActivationFacts::parse`] and read-only afterwards: every field
/// is private, so a struct literal cannot smuggle in a duplicate window id or
/// a hidden entry that is not present. All defaults fail closed, exactly as
/// the Python dataclass's do.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ActivationFacts<'a> {
    tile: &'a str,
    presence: Presence,
    running: bool,
    backend: Backend,
    authorised: bool,
    launcher_enabled: bool,
    surface_available: bool,
    raise: Raise,
    read_back: ReadBack,
    launch: LaunchAttempt,
    observation: LaunchObservation,
    preview: PreviewVisibility,
    windows: Vec<WindowFact<'a>>,
}

impl<'a> ActivationFacts<'a> {
    /// Parse one fact sheet against `tile`.
    ///
    /// Blank lines are ignored. Every other line is `key=value`, the key comes
    /// from a closed vocabulary, and a key stated twice is an error rather than
    /// a last-one-wins. A key that is not stated keeps its fail-closed default;
    /// the three keys a branch *requires* (`launch=`, `raise=`, `preview=`) are
    /// errors when the branch is reached without them, not defaults.
    pub fn parse(tile: &'a str, sheet: &'a str) -> Result<Self, ActivationError> {
        if tile.len() > MAX_TILE_BYTES {
            return Err(ActivationError::TileTooLong);
        }
        if surface(tile).is_none() {
            return Err(ActivationError::UnknownTile);
        }
        let mut facts = ActivationFacts {
            tile,
            presence: Presence::Absent,
            running: false,
            backend: Backend::Xcb,
            authorised: false,
            launcher_enabled: true,
            surface_available: true,
            raise: Raise::Unattempted,
            read_back: ReadBack::Unobserved,
            launch: LaunchAttempt::Unattempted,
            observation: LaunchObservation::Unobserved,
            preview: PreviewVisibility::Unobserved,
            windows: Vec::new(),
        };
        // The non-window keys, in the order they may appear, so a duplicate is
        // detected without a hash set sized by the caller.
        let mut stated: Vec<&str> = Vec::new();
        let mut count = 0usize;
        for (index, raw) in sheet.lines().enumerate() {
            let line = index + 1;
            let text = raw.trim();
            if text.is_empty() {
                continue;
            }
            count += 1;
            if count > MAX_FACT_LINES {
                return Err(ActivationError::TooManyFacts);
            }
            if text.len() > MAX_FACT_LINE_BYTES {
                return Err(ActivationError::LineTooLong { line });
            }
            let Some((key, value)) = text.split_once('=') else {
                return Err(ActivationError::UnknownFact { line });
            };
            let (key, value) = (key.trim(), value.trim());
            if key != "window" {
                if stated.contains(&key) {
                    return Err(ActivationError::DuplicateFact { line });
                }
                stated.push(key);
            }
            match key {
                "presence" => {
                    facts.presence =
                        presence_value(value).ok_or(ActivationError::UnknownValue { line })?
                }
                "running" => {
                    facts.running =
                        bool_value(value).ok_or(ActivationError::UnknownValue { line })?
                }
                "backend" => {
                    facts.backend =
                        backend_value(value).ok_or(ActivationError::UnknownValue { line })?
                }
                "authorised" => {
                    facts.authorised =
                        bool_value(value).ok_or(ActivationError::UnknownValue { line })?
                }
                "launcher" => {
                    facts.launcher_enabled =
                        launcher_value(value).ok_or(ActivationError::UnknownValue { line })?
                }
                "surface" => {
                    facts.surface_available =
                        surface_value(value).ok_or(ActivationError::UnknownValue { line })?
                }
                "raise" => {
                    facts.raise =
                        raise_value(value).ok_or(ActivationError::UnknownValue { line })?
                }
                "read_back" => {
                    facts.read_back =
                        read_back_value(value).ok_or(ActivationError::UnknownValue { line })?
                }
                "launch" => {
                    facts.launch =
                        launch_value(value).ok_or(ActivationError::UnknownValue { line })?
                }
                "launch_observation" => {
                    facts.observation =
                        observation_value(value).ok_or(ActivationError::UnknownValue { line })?
                }
                "preview" => {
                    facts.preview =
                        preview_value(value).ok_or(ActivationError::UnknownValue { line })?
                }
                "window" => {
                    let window = window_fact(value, line)?;
                    if facts
                        .windows
                        .iter()
                        .any(|seen| seen.window_id == window.window_id)
                    {
                        return Err(ActivationError::DuplicateWindow { line });
                    }
                    facts.windows.push(window);
                }
                _ => return Err(ActivationError::UnknownFact { line }),
            }
        }
        // An observed end or an unobservable entry is only meaningful after an
        // accepted request: Python refuses that pair in ClickFacts, so this side
        // must refuse it too instead of folding a failure nobody watched.
        if facts.launch != LaunchAttempt::Accepted
            && matches!(
                facts.observation,
                LaunchObservation::Ended | LaunchObservation::Unobservable
            )
        {
            return Err(ActivationError::LaunchObservationRequiresAccept);
        }
        Ok(facts)
    }

    /// The dock label this fact set answers for.
    #[must_use]
    pub fn tile(&self) -> &'a str {
        self.tile
    }

    /// Whether the tile is absent, present-and-hidden, or present-and-shown.
    #[must_use]
    pub fn presence(&self) -> Presence {
        self.presence
    }

    /// Whether the shell observed the app running, ignoring its windows.
    #[must_use]
    pub fn running(&self) -> bool {
        self.running
    }

    /// The display backend this session runs on.
    #[must_use]
    pub fn backend(&self) -> Backend {
        self.backend
    }

    /// Whether this click holds an activation grant for the tile.
    #[must_use]
    pub fn authorised(&self) -> bool {
        self.authorised
    }

    /// Whether the session may start applications at all.
    #[must_use]
    pub fn launcher_enabled(&self) -> bool {
        self.launcher_enabled
    }

    /// Whether the in-window surface exists in this session.
    #[must_use]
    pub fn surface_available(&self) -> bool {
        self.surface_available
    }

    /// What became of the activation request, if one was sent.
    #[must_use]
    pub fn raise(&self) -> Raise {
        self.raise
    }

    /// What the read-back of `_NET_ACTIVE_WINDOW` said, if one was taken.
    #[must_use]
    pub fn read_back(&self) -> ReadBack {
        self.read_back
    }

    /// What became of the start request, if one was sent.
    #[must_use]
    pub fn launch(&self) -> LaunchAttempt {
        self.launch
    }

    /// What the shell saw after the start request, if one was sent.
    #[must_use]
    pub fn launch_observation(&self) -> LaunchObservation {
        self.observation
    }

    /// The visible state the preview click produced, if the caller looked.
    #[must_use]
    pub fn preview(&self) -> PreviewVisibility {
        self.preview
    }

    /// Every window row the observer published, in sheet order.
    #[must_use]
    pub fn windows(&self) -> &[WindowFact<'a>] {
        &self.windows
    }
}

fn bool_value(value: &str) -> Option<bool> {
    match value {
        "yes" => Some(true),
        "no" => Some(false),
        _ => None,
    }
}

fn launcher_value(value: &str) -> Option<bool> {
    match value {
        "on" => Some(true),
        "off" => Some(false),
        _ => None,
    }
}

fn surface_value(value: &str) -> Option<bool> {
    match value {
        "ready" => Some(true),
        "unavailable" => Some(false),
        _ => None,
    }
}

fn presence_value(value: &str) -> Option<Presence> {
    match value {
        "absent" => Some(Presence::Absent),
        "hidden" => Some(Presence::Hidden),
        "visible" => Some(Presence::Visible),
        _ => None,
    }
}

fn backend_value(value: &str) -> Option<Backend> {
    match value {
        "xcb" => Some(Backend::Xcb),
        "wayland" => Some(Backend::Wayland),
        "headless" => Some(Backend::Headless),
        _ => None,
    }
}

fn raise_value(value: &str) -> Option<Raise> {
    match value {
        "unattempted" => Some(Raise::Unattempted),
        "accepted" => Some(Raise::Accepted),
        "refused" => Some(Raise::Refused),
        _ => None,
    }
}

fn read_back_value(value: &str) -> Option<ReadBack> {
    match value {
        "unobserved" => Some(ReadBack::Unobserved),
        "matched" => Some(ReadBack::Matched),
        "mismatched" => Some(ReadBack::Mismatched),
        _ => None,
    }
}

fn launch_value(value: &str) -> Option<LaunchAttempt> {
    match value {
        "unattempted" => Some(LaunchAttempt::Unattempted),
        "accepted" => Some(LaunchAttempt::Accepted),
        "refused" => Some(LaunchAttempt::Refused),
        _ => None,
    }
}

fn observation_value(value: &str) -> Option<LaunchObservation> {
    match value {
        "unobserved" => Some(LaunchObservation::Unobserved),
        "started" => Some(LaunchObservation::Started),
        "ended" => Some(LaunchObservation::Ended),
        "unobservable" => Some(LaunchObservation::Unobservable),
        _ => None,
    }
}

fn preview_value(value: &str) -> Option<PreviewVisibility> {
    match value {
        "unobserved" => Some(PreviewVisibility::Unobserved),
        "opened" => Some(PreviewVisibility::Opened),
        "closed" => Some(PreviewVisibility::Closed),
        _ => None,
    }
}

/// `-` is the spelled empty field, so a trailing evidence slot is visible.
fn field(part: &str) -> &str {
    let part = part.trim();
    if part == "-" {
        ""
    } else {
        part
    }
}

/// One `window=<id>[:<owner>[:<pid>[:<class>]]]` line.
fn window_fact<'a>(value: &'a str, line: usize) -> Result<WindowFact<'a>, ActivationError> {
    let mut parts = value.split(':');
    let id_text = field(parts.next().unwrap_or(""));
    let owner = field(parts.next().unwrap_or(""));
    let pid_app = field(parts.next().unwrap_or(""));
    let class_app = field(parts.next().unwrap_or(""));
    if parts.next().is_some() {
        return Err(ActivationError::UnknownValue { line });
    }
    let window_id: u32 = id_text
        .parse()
        .map_err(|_| ActivationError::WindowIdRange { line })?;
    if window_id == 0 {
        return Err(ActivationError::WindowIdRange { line });
    }
    for app in [owner, pid_app, class_app] {
        if !app.is_empty() && surface(app).is_none() {
            return Err(ActivationError::UnknownAppId { line });
        }
    }
    // A published owner must be what its own evidence says. This is the
    // structural half of "never raise the wrong application": a caller cannot
    // label a disagreeing window as belonging to the tile.
    if !owner.is_empty() {
        for app in [pid_app, class_app] {
            if !app.is_empty() && app != owner {
                return Err(ActivationError::EvidenceDisagrees { line });
            }
        }
    }
    Ok(WindowFact {
        window_id,
        owner,
        pid_app,
        class_app,
    })
}

/// The one decision a click resolves to.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Resolution {
    /// The start was requested and a process was observed alive.
    Launched,
    /// The request was accepted but no process was observed: no claim beyond
    /// the hand-off, and no failure card.
    Requested,
    /// An activation request for this window was accepted.
    Focused {
        /// The window id the request named.
        window_id: u32,
        /// The basis of the claim.
        verification: Verification,
        /// The window the read-back saw, or `0` when it saw none. A matching
        /// read-back with no explicit id names the requested window.
        observed_window: u32,
        /// What the read-back said, reported beside the claim.
        observed_active: ObservedActive,
    },
    /// The in-window preview is in this state after the click.
    Previewed {
        /// `opened` or `closed`, read off the view.
        state: PreviewState,
    },
    /// The in-window panel is open.
    Panel,
    /// Nothing happened, and this is why.
    Refused {
        /// The cause that earns the token and the sentence.
        cause: Cause,
        /// The window id that was addressed before the failure, or `0`.
        window_id: u32,
    },
}

/// The visible state a preview outcome reports.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum PreviewState {
    /// The view was visible when the click finished.
    Opened,
    /// The view was not visible when the click finished.
    Closed,
}

impl PreviewState {
    /// The word the outcome's `detail` carries.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            PreviewState::Opened => "opened",
            PreviewState::Closed => "closed",
        }
    }
}

/// One validated activation outcome: the token, the line, and every sentence
/// that renders it.
///
/// Built by [`activation_plan`], never assembled by a caller.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ActivationPlan<'a> {
    tile: &'a str,
    intent: Intent,
    resolution: Resolution,
}

impl<'a> ActivationPlan<'a> {
    /// The dock label this plan answers for.
    #[must_use]
    pub fn tile(&self) -> &'a str {
        self.tile
    }

    /// The intent gate's answer.
    #[must_use]
    pub fn intent(&self) -> Intent {
        self.intent
    }

    /// The decision itself.
    #[must_use]
    pub fn resolution(&self) -> Resolution {
        self.resolution
    }

    /// The token the click's log line carries: a bare outcome or
    /// `refused:<reason>`.
    #[must_use]
    pub fn token(&self) -> &'static str {
        match self.resolution {
            Resolution::Launched => "launched",
            Resolution::Requested => "requested",
            Resolution::Focused { .. } => "focused",
            Resolution::Previewed { .. } => "preview",
            Resolution::Panel => "panel",
            Resolution::Refused { cause, .. } => cause.token(),
        }
    }

    /// The reason inside a refusal token, and `None` for a successful click.
    #[must_use]
    pub fn reason(&self) -> Option<&'static str> {
        match self.resolution {
            Resolution::Refused { cause, .. } => Some(cause.reason()),
            _ => None,
        }
    }

    /// True when this click produced no effect.
    #[must_use]
    pub fn refused(&self) -> bool {
        matches!(self.resolution, Resolution::Refused { .. })
    }

    /// The window the click raised, or `0` when it raised nothing.
    ///
    /// A refusal that attempted a raise keeps the id it attempted, so the
    /// companion log line and the card name the same window. `0` is never a
    /// window id.
    #[must_use]
    pub fn window_id(&self) -> u32 {
        match self.resolution {
            Resolution::Focused { window_id, .. } | Resolution::Refused { window_id, .. } => {
                window_id
            }
            _ => 0,
        }
    }

    /// The basis of a `focused` claim, and `None` for every other outcome.
    #[must_use]
    pub fn verification(&self) -> Option<Verification> {
        match self.resolution {
            Resolution::Focused { verification, .. } => Some(verification),
            _ => None,
        }
    }

    /// `opened` or `closed` for a preview click, and `None` otherwise.
    #[must_use]
    pub fn detail(&self) -> Option<&'static str> {
        match self.resolution {
            Resolution::Previewed { state } => Some(state.name()),
            _ => None,
        }
    }

    /// The sentence a refusal card shows, and `""` when nothing was refused.
    ///
    /// A successful click has no refusal to describe; the caller gets the
    /// empty string rather than a sentence about a failure that did not happen.
    #[must_use]
    pub fn sentence(&self) -> String {
        match self.resolution {
            Resolution::Refused { cause, .. } => {
                let mut sentence =
                    String::with_capacity(self.tile.len() + cause.sentence_tail().len());
                sentence.push_str(self.tile);
                sentence.push_str(cause.sentence_tail());
                sentence
            }
            _ => String::new(),
        }
    }

    /// The exact `CANOPY_DOCK_ACTIVATED` line this click writes.
    ///
    /// One quoted tile, one token, and the preview direction when there is one,
    /// so a `preview opened` can never be read as the panel closing. A focused
    /// line also carries what was requested and what the read-back saw, so the
    /// two claims are distinguishable by a grep. The observation is beside the
    /// accepted raise, never a gate on it.
    #[must_use]
    pub fn line(&self) -> String {
        let mut line = String::with_capacity(self.tile.len() + 64);
        line.push_str("CANOPY_DOCK_ACTIVATED \"");
        line.push_str(self.tile);
        line.push_str("\" ");
        line.push_str(self.token());
        if let Some(detail) = self.detail() {
            line.push(' ');
            line.push_str(detail);
        }
        if let Resolution::Focused {
            window_id,
            observed_window,
            observed_active,
            ..
        } = self.resolution
        {
            line.push_str(&format!(
                " requested={window_id} observed={observed_window} active={}",
                observed_active.name()
            ));
        }
        line
    }

    /// The companion `CANOPY_DOCK_FOCUS_*` line, and `""` when there is none.
    ///
    /// `focused` writes the request it sent; a FOCUS refusal writes the cause
    /// that stopped it. The click still writes exactly one activation line:
    /// this one starts with a different prefix and the parity test holds that.
    #[must_use]
    pub fn focus_log(&self) -> String {
        match self.resolution {
            Resolution::Focused { window_id, .. } => format!(
                "CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"{}\" {window_id}",
                self.tile
            ),
            Resolution::Refused { cause, .. } => {
                cause.focus_cause().map_or_else(String::new, |cause| {
                    format!("CANOPY_DOCK_FOCUS_RAISE_FAILED \"{}\" {cause}", self.tile)
                })
            }
            _ => String::new(),
        }
    }
}

/// Liveness, with a window owned by the tile as a monotonic second source.
///
/// A caller cannot report a tile as stopped while handing over a window the
/// observer attributed to it: that would resolve to LAUNCH and start a second
/// instance. Liveness may only be raised here, never lowered.
#[must_use]
pub fn is_running(facts: &ActivationFacts<'_>) -> bool {
    facts.running || facts.windows.iter().any(|w| w.owner == facts.tile)
}

/// The lowest live window id whose published owner is exactly the tile.
///
/// A window owned by another app is not a candidate; `0` means "no address",
/// never "guess".
#[must_use]
pub fn addressable_window(facts: &ActivationFacts<'_>) -> u32 {
    facts
        .windows
        .iter()
        .filter(|w| w.owner == facts.tile)
        .map(|w| w.window_id)
        .min()
        .unwrap_or(0)
}

/// The intent gate's answer for an application tile.
///
/// A separate type from [`Intent`] so the fold's application branch is total:
/// `PANEL` and `PREVIEW` are answers this branch cannot give, so they are not
/// values it can be handed.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum AppIntent {
    Focus,
    Launch,
    Reject,
    Ignore,
}

impl AppIntent {
    fn intent(self) -> Intent {
        match self {
            AppIntent::Focus => Intent::Focus,
            AppIntent::Launch => Intent::Launch,
            AppIntent::Reject => Intent::Reject,
            AppIntent::Ignore => Intent::Ignore,
        }
    }
}

/// The intent gate for the application tiles only.
fn app_intent(facts: &ActivationFacts<'_>) -> AppIntent {
    if is_running(facts) {
        if !facts.launcher_enabled {
            return AppIntent::Ignore;
        }
        return if facts.authorised {
            AppIntent::Focus
        } else {
            AppIntent::Reject
        };
    }
    if facts.presence == Presence::Visible && facts.launcher_enabled {
        AppIntent::Launch
    } else {
        AppIntent::Reject
    }
}

/// Build the one outcome a click earns from a fact sheet.
///
/// The ordering rules are the Python table's, and they are load-bearing:
/// liveness is absolute (a running app never resolves to `launched`), the
/// backend is checked before the window, the window before the raise, and the
/// raise before the read-back.
pub fn activation_plan<'a>(
    tile: &'a str,
    sheet: &'a str,
) -> Result<ActivationPlan<'a>, ActivationError> {
    let facts = ActivationFacts::parse(tile, sheet)?;
    fold(&facts)
}

fn refusal<'a>(tile: &'a str, intent: Intent, cause: Cause, window_id: u32) -> ActivationPlan<'a> {
    ActivationPlan {
        tile,
        intent,
        resolution: Resolution::Refused { cause, window_id },
    }
}

fn fold<'a>(facts: &ActivationFacts<'a>) -> Result<ActivationPlan<'a>, ActivationError> {
    let tile = facts.tile;
    let Some(surface) = surface(tile) else {
        return Err(ActivationError::UnknownTile);
    };
    if surface != Surface::App {
        return surface_outcome(facts, surface);
    }
    let intent = app_intent(facts);
    match intent {
        AppIntent::Launch => match facts.launch {
            LaunchAttempt::Accepted => match facts.observation {
                LaunchObservation::Started => Ok(ActivationPlan {
                    tile,
                    intent: intent.intent(),
                    resolution: Resolution::Launched,
                }),
                LaunchObservation::Ended => {
                    Ok(refusal(tile, intent.intent(), Cause::LaunchUnverified, 0))
                }
                LaunchObservation::Unobserved | LaunchObservation::Unobservable => {
                    Ok(ActivationPlan {
                        tile,
                        intent: intent.intent(),
                        resolution: Resolution::Requested,
                    })
                }
            },
            LaunchAttempt::Refused => Ok(refusal(tile, intent.intent(), Cause::LaunchRefused, 0)),
            LaunchAttempt::Unattempted => Err(ActivationError::LaunchNotStated),
        },
        // Running without an authorization grant. No raise is attempted, so
        // there is no companion line to explain: the token names the cause.
        AppIntent::Reject if is_running(facts) => {
            Ok(refusal(tile, intent.intent(), Cause::NoGrant, 0))
        }
        AppIntent::Reject => {
            if !facts.launcher_enabled {
                // Installed but the launcher is off: nothing may start and
                // nothing may be raised. "Activation ignored" describes a
                // running app; a stopped one was never activated at all.
                Ok(refusal(
                    tile,
                    intent.intent(),
                    Cause::LauncherDisabledWhileStopped,
                    0,
                ))
            } else if facts.presence == Presence::Hidden {
                Ok(refusal(tile, intent.intent(), Cause::Hidden, 0))
            } else {
                Ok(refusal(tile, intent.intent(), Cause::NotInstalled, 0))
            }
        }
        AppIntent::Ignore => Ok(refusal(
            tile,
            intent.intent(),
            Cause::LauncherDisabledWhileRunning,
            0,
        )),
        AppIntent::Focus => focus_outcome(facts),
    }
}

fn focus_outcome<'a>(facts: &ActivationFacts<'a>) -> Result<ActivationPlan<'a>, ActivationError> {
    let tile = facts.tile;
    if facts.backend != Backend::Xcb {
        // Wayland gives no client a way to address another client's surface.
        return Ok(refusal(tile, Intent::Focus, Cause::UnsupportedBackend, 0));
    }
    let window_id = addressable_window(facts);
    if window_id == 0 {
        return Ok(refusal(tile, Intent::Focus, Cause::NoWindow, 0));
    }
    match facts.raise {
        Raise::Unattempted => return Err(ActivationError::RaiseNotStated),
        Raise::Refused => return Ok(refusal(tile, Intent::Focus, Cause::RaiseRefused, window_id)),
        Raise::Accepted => {}
    }
    // The read-back is observational: the raise was accepted, so the token is
    // `focused` in all three cases. A disagreement never opens a card; it only
    // upgrades the verification basis and fills the fields beside the claim.
    // A confirmed read-back with no explicit id names the requested window,
    // matching the owner's normalization.
    let (verification, observed_window, observed_active) = match facts.read_back {
        ReadBack::Unobserved => (Verification::Request, 0, ObservedActive::NotObserved),
        ReadBack::Matched => (Verification::ReadBack, window_id, ObservedActive::Active),
        ReadBack::Mismatched => (Verification::ReadBack, 0, ObservedActive::OtherActive),
    };
    Ok(ActivationPlan {
        tile,
        intent: Intent::Focus,
        resolution: Resolution::Focused {
            window_id,
            verification,
            observed_window,
            observed_active,
        },
    })
}

fn surface_outcome<'a>(
    facts: &ActivationFacts<'a>,
    surface: Surface,
) -> Result<ActivationPlan<'a>, ActivationError> {
    let tile = facts.tile;
    match surface {
        Surface::Panel => {
            if !facts.surface_available {
                // The one fact this table holds is that the panel target is
                // not usable; "unavailable" alone named neither the surface
                // nor why.
                return Ok(refusal(tile, Intent::Panel, Cause::NoPanelTarget, 0));
            }
            Ok(ActivationPlan {
                tile,
                intent: Intent::Panel,
                resolution: Resolution::Panel,
            })
        }
        Surface::Location => {
            if !facts.surface_available {
                return Ok(refusal(tile, Intent::Preview, Cause::NoTrashFolder, 0));
            }
            preview_outcome(facts)
        }
        // Files: the frozen delegate has exactly one action, so a running Files
        // app still previews and never raises.
        Surface::Preview => {
            if !facts.surface_available {
                return Ok(refusal(tile, Intent::Preview, Cause::NoPreview, 0));
            }
            preview_outcome(facts)
        }
        Surface::App => Err(ActivationError::UnknownTile),
    }
}

fn preview_outcome<'a>(facts: &ActivationFacts<'a>) -> Result<ActivationPlan<'a>, ActivationError> {
    let state = match facts.preview {
        PreviewVisibility::Unobserved => return Err(ActivationError::PreviewNotStated),
        PreviewVisibility::Opened => PreviewState::Opened,
        PreviewVisibility::Closed => PreviewState::Closed,
    };
    Ok(ActivationPlan {
        tile: facts.tile,
        intent: Intent::Preview,
        resolution: Resolution::Previewed { state },
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The thirteen rows the Python module's docstring declares, as sheets.
    ///
    /// Each entry is (name, tile, sheet, intent, token, sentence).
    const STATE_TABLE: [(&str, &str, &str, Intent, &str, &str); 13] = [
        (
            "not installed",
            "Photos",
            "surface=ready",
            Intent::Reject,
            "refused:unavailable",
            "Photos is not installed on this system",
        ),
        (
            "present but hidden",
            "Photos",
            "presence=hidden",
            Intent::Reject,
            "refused:hidden",
            "Photos is present but hidden from this session",
        ),
        (
            "installed, stopped, observed start",
            "Mail",
            "presence=visible\nlaunch=accepted\nlaunch_observation=started",
            Intent::Launch,
            "launched",
            "",
        ),
        (
            "installed, stopped, launch unobserved",
            "Mail",
            "presence=visible\nlaunch=accepted\nlaunch_observation=unobserved",
            Intent::Launch,
            "requested",
            "",
        ),
        (
            "installed, stopped, watched spawn ended",
            "Mail",
            "presence=visible\nlaunch=accepted\nlaunch_observation=ended",
            Intent::Launch,
            "refused:launch_unverified",
            "Mail \u{2014} the launch could not be verified",
        ),
        (
            "installed, launch refused",
            "Mail",
            "presence=visible\nlaunch=refused",
            Intent::Launch,
            "refused:unavailable",
            "Mail could not be launched",
        ),
        (
            "running, attributed live window",
            "Browser",
            "presence=visible\nrunning=yes\nauthorised=yes\nwindow=7:Browser\nraise=accepted",
            Intent::Focus,
            "focused",
            "",
        ),
        (
            "running, no window",
            "Browser",
            "presence=visible\nrunning=yes\nauthorised=yes\nraise=accepted",
            Intent::Focus,
            "refused:no_window",
            "Browser is running; focus is unavailable",
        ),
        (
            "running, unattributed window",
            "Browser",
            "presence=visible\nrunning=yes\nauthorised=yes\nwindow=12::Browser:Mail\nraise=accepted",
            Intent::Focus,
            "refused:no_window",
            "Browser is running; focus is unavailable",
        ),
        (
            "wayland",
            "Terminal",
            "presence=visible\nrunning=yes\nauthorised=yes\nbackend=wayland\nwindow=9:Terminal\nraise=accepted",
            Intent::Focus,
            "refused:unsupported",
            "Terminal is running; focus is unavailable",
        ),
        (
            "xcb but unauthorised",
            "Terminal",
            "presence=visible\nrunning=yes\nwindow=9:Terminal",
            Intent::Reject,
            "refused:no_grant",
            "Terminal is running; focus is unavailable",
        ),
        (
            "launcher disabled while running",
            "Browser",
            "presence=visible\nrunning=yes\nauthorised=yes\nlauncher=off\nwindow=7:Browser\nraise=accepted",
            Intent::Ignore,
            "refused:intent_ignore",
            "Browser activation ignored: launcher disabled",
        ),
        (
            "launcher disabled while stopped",
            "Music",
            "presence=visible\nlauncher=off",
            Intent::Reject,
            "refused:intent_reject",
            "Music cannot be launched: system app launching is off in this session",
        ),
    ];

    #[test]
    fn every_documented_row_resolves_the_way_the_table_says() {
        for (name, tile, sheet, intent, token, sentence) in STATE_TABLE {
            let plan = activation_plan(tile, sheet)
                .unwrap_or_else(|err| panic!("{name}: the row was refused: {err}"));
            assert_eq!(plan.intent(), intent, "{name}: intent");
            assert_eq!(plan.token(), token, "{name}: token");
            assert_eq!(plan.sentence(), sentence, "{name}: sentence");
        }
    }

    #[test]
    fn the_focused_row_names_the_window_it_raised() {
        let plan = activation_plan(
            "Browser",
            "presence=visible\nrunning=yes\nauthorised=yes\nwindow=7:Browser\nraise=accepted",
        )
        .expect("the row is legal");
        assert_eq!(plan.window_id(), 7);
        assert_eq!(plan.verification(), Some(Verification::Request));
        assert_eq!(
            plan.line(),
            "CANOPY_DOCK_ACTIVATED \"Browser\" focused requested=7 observed=0 active=not_observed"
        );
        assert_eq!(
            plan.focus_log(),
            "CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"Browser\" 7"
        );
    }

    #[test]
    fn the_lowest_tile_owned_window_is_the_one_addressed() {
        let plan = activation_plan(
            "Browser",
            "presence=visible\nrunning=yes\nauthorised=yes\nwindow=99:Browser\nwindow=7:Browser\nraise=accepted",
        )
        .expect("two owned windows are legal");
        assert_eq!(plan.window_id(), 7, "the lowest id is the address");
    }

    #[test]
    fn a_window_of_another_app_is_evidence_of_liveness_for_that_app_only() {
        // A foreign window alone does not make Browser running, so this is
        // LAUNCH, not FOCUS: liveness is raised only by the tile's own window.
        let stopped = activation_plan(
            "Browser",
            "presence=visible\nwindow=9:Mail\nlaunch=accepted\nlaunch_observation=started",
        )
        .expect("a foreign window is a legal fact");
        assert_eq!(stopped.intent(), Intent::Launch);
        assert_eq!(stopped.token(), "launched");

        // Reported running, the foreign window is still not an address.
        let running = activation_plan(
            "Browser",
            "presence=visible\nrunning=yes\nauthorised=yes\nwindow=9:Mail\nraise=accepted",
        )
        .expect("a foreign window is a legal fact");
        assert_eq!(running.intent(), Intent::Focus);
        assert_eq!(running.token(), "refused:no_window");
        assert_eq!(
            running.focus_log(),
            "CANOPY_DOCK_FOCUS_RAISE_FAILED \"Browser\" no-live-window"
        );
    }

    #[test]
    fn a_disagreeing_read_back_is_reported_beside_the_focused_claim() {
        let plan = activation_plan(
            "Browser",
            "presence=visible\nrunning=yes\nauthorised=yes\nwindow=7:Browser\nraise=accepted\nread_back=mismatched",
        )
        .expect("the row is legal");
        assert_eq!(
            plan.token(),
            "focused",
            "an observation never changes the token"
        );
        assert_eq!(plan.window_id(), 7, "the attempted window is still named");
        assert_eq!(plan.verification(), Some(Verification::ReadBack));
        assert_eq!(plan.sentence(), "", "a disagreement opens no card");
        assert_eq!(
            plan.line(),
            "CANOPY_DOCK_ACTIVATED \"Browser\" focused requested=7 observed=0 active=other_active"
        );
        assert_eq!(
            plan.focus_log(),
            "CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"Browser\" 7"
        );
    }

    #[test]
    fn a_clean_read_back_upgrades_the_claim() {
        let plan = activation_plan(
            "Browser",
            "presence=visible\nrunning=yes\nauthorised=yes\nwindow=7:Browser\nraise=accepted\nread_back=matched",
        )
        .expect("the row is legal");
        assert_eq!(plan.token(), "focused");
        assert_eq!(plan.verification(), Some(Verification::ReadBack));
        assert_eq!(
            plan.line(),
            "CANOPY_DOCK_ACTIVATED \"Browser\" focused requested=7 observed=7 active=active"
        );
        assert_eq!(
            plan.focus_log(),
            "CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"Browser\" 7"
        );
    }

    #[test]
    fn a_preview_reports_the_direction_the_click_produced() {
        let opened = activation_plan("Files", "preview=opened").expect("legal");
        assert_eq!(opened.intent(), Intent::Preview);
        assert_eq!(
            opened.line(),
            "CANOPY_DOCK_ACTIVATED \"Files\" preview opened"
        );
        let closed = activation_plan("Files", "preview=closed").expect("legal");
        assert_eq!(
            closed.line(),
            "CANOPY_DOCK_ACTIVATED \"Files\" preview closed"
        );
    }

    #[test]
    fn the_trash_tile_previews_a_location_and_names_the_em_dash() {
        let plan = activation_plan("Trash", "preview=opened").expect("legal");
        assert_eq!(plan.token(), "preview");
        let refused = activation_plan("Trash", "surface=unavailable").expect("legal");
        assert_eq!(refused.token(), "refused:no_trash_location");
        assert_eq!(
            refused.sentence(),
            "Trash \u{2014} no Trash folder on this system"
        );
    }

    #[test]
    fn the_panel_tile_opens_or_names_its_missing_target() {
        let open = activation_plan("Settings", "").expect("legal");
        assert_eq!(open.token(), "panel");
        let refused = activation_plan("Settings", "surface=unavailable").expect("legal");
        assert_eq!(
            refused.sentence(),
            "Settings could not be opened: no usable panel target"
        );
    }

    #[test]
    fn a_click_that_did_not_try_cannot_claim_it_did() {
        assert_eq!(
            activation_plan("Mail", "presence=visible").expect_err("no launch fact"),
            ActivationError::LaunchNotStated
        );
        assert_eq!(
            activation_plan(
                "Browser",
                "presence=visible\nrunning=yes\nauthorised=yes\nwindow=7:Browser"
            )
            .expect_err("no raise fact"),
            ActivationError::RaiseNotStated
        );
        assert_eq!(
            activation_plan("Files", "").expect_err("no preview fact"),
            ActivationError::PreviewNotStated
        );
    }

    #[test]
    fn a_window_id_is_never_a_guess() {
        assert_eq!(
            activation_plan("Browser", "window=0").expect_err("zero is not an id"),
            ActivationError::WindowIdRange { line: 1 }
        );
        assert_eq!(
            activation_plan("Browser", "window=7:Browser\nwindow=7:Browser")
                .expect_err("one id names one window"),
            ActivationError::DuplicateWindow { line: 2 }
        );
    }

    #[test]
    fn the_hidden_pair_the_python_table_rejects_has_no_spelling() {
        // Python has `installed` and `hidden` as two booleans and raises when
        // hidden is true and installed is false. Here presence is one value,
        // so the pair cannot be written at all.
        assert_eq!(
            activation_plan("Photos", "installed=no\nhidden=yes")
                .expect_err("there is no installed= key"),
            ActivationError::UnknownFact { line: 1 }
        );
    }

    #[test]
    fn a_sheet_is_bounded() {
        let long_line = "x".repeat(MAX_FACT_LINE_BYTES + 1);
        assert_eq!(
            activation_plan("Browser", &long_line).expect_err("unbounded line"),
            ActivationError::LineTooLong { line: 1 }
        );
        // Every additional line is a distinct window id, so this is the line
        // cap firing rather than the duplicate-key guard.
        let windows = (1..=MAX_FACT_LINES + 1)
            .map(|id| format!("window={id}\n"))
            .collect::<String>();
        assert_eq!(
            activation_plan("Browser", &windows).expect_err("too many lines"),
            ActivationError::TooManyFacts
        );
    }

    #[test]
    fn a_repeated_fact_is_refused_rather_than_last_one_wins() {
        assert_eq!(
            activation_plan("Browser", "running=no\nrunning=yes")
                .expect_err("a stated fact stated twice"),
            ActivationError::DuplicateFact { line: 2 }
        );
    }

    #[test]
    fn an_unknown_tile_has_no_outcome() {
        assert_eq!(
            activation_plan("Konsole", "").expect_err("not a tile"),
            ActivationError::UnknownTile
        );
        assert_eq!(
            activation_plan("Browser", "backend=x11").expect_err("x11 is not a backend"),
            ActivationError::UnknownValue { line: 1 }
        );
    }

    #[test]
    fn the_refusal_sentence_never_starts_the_activation_line() {
        for (name, tile, sheet, _, _, _) in STATE_TABLE {
            let plan = activation_plan(tile, sheet).expect("legal row");
            assert!(
                !plan.sentence().starts_with("CANOPY_DOCK_ACTIVATED"),
                "{name}: a click writes exactly one activation line"
            );
            assert_eq!(plan.line().matches("CANOPY_DOCK_ACTIVATED").count(), 1);
        }
    }
}
