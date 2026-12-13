//! Offline deterministic focus-navigation contract for Canopy Classic.
//!
//! Port of `canopy_features/accessibility/focus_order_contract.py`, the Python
//! source of truth for the focus rings declared in
//! `prototype/classic/{Main,ShellMenuBar,LauncherOverlay}.qml`. Every transition
//! takes a frozen [`FocusSession`] and returns a new one, so a test can assert
//! focus order without a display. Inputs are bounded and unknown views or
//! commands fail closed.
//!
//! # What this module does NOT do
//!
//! * It does not import Qt, open a window, read QML, poll, spawn a thread, read
//!   a clock or use randomness, and it proves nothing about a running desktop.
//!   The compiled application must wire the same contract for runtime use.
//! * It does not map key events to commands. The host decides which command a
//!   key press means; this module only replays commands it is given.
//! * It does not resolve a view by focus-chain or hit-testing, does not read
//!   accessibility APIs, and does not draw or measure a focus ring.
//! * It does not repair a broken ring. [`verify_focus_order`] reports an
//!   `initial` that names a missing or disabled target; the caller decides.
//!
//! # Where the port is narrower than the reference
//!
//! Python validates values at run time, so it can refuse a non-`str` name, a
//! non-`bool` flag, a `list` where a `tuple` was required, a `(view, index)`
//! cursor pair of the wrong shape, or an `int` cursor index that is negative.
//! Rust's types make all of those unrepresentable, so they have no runtime
//! counterpart here; the same callers are refused one layer earlier, at
//! construction, by the type system instead of by [`FocusContractError`].
//! [`deterministic_trace`] takes a [`Command`] enum, so Python's
//! `unknown command %r` refusal likewise has no runtime counterpart.
//!
//! The one place where Rust is *wider* is printability: `std` has no Unicode
//! general-category table, so [`is_printable`] cannot recognise an unassigned
//! code point (general category `Cn`) and accepts it where Python refuses it.
//! Every assigned non-printable category (`Cc`, `Cf`, `Zs`, `Zl`, `Zp`, `Co`)
//! is enumerated and refused. See `rust/README.md`.

use core::fmt;

/// The contract revision, mirrored from the reference's `CONTRACT_VERSION`.
pub const CONTRACT_VERSION: i32 = 1;

/// Menu-bar names in declaration order.
pub const MENU_NAMES: [&str; 6] = ["File", "Edit", "View", "Go", "Window", "Help"];

/// The launcher's default application labels.
pub const APPROVED_APPS: [&str; 8] = [
    "Browser", "Mail", "Files", "Calendar", "Photos", "Music", "Terminal", "Settings",
];

/// Maximum length of a name, counted in code points.
pub const MAX_NAME_LENGTH: usize = 128;

/// Maximum number of views in one session.
pub const MAX_VIEWS: usize = 32;

/// Maximum number of targets in one view, and of `filtered_apps` labels.
pub const MAX_TARGETS: usize = 64;

/// Maximum depth of the open-view stack.
pub const MAX_STACK_DEPTH: usize = 16;

/// Maximum number of commands in one [`deterministic_trace`].
pub const MAX_COMMANDS: usize = 256;

/// Why a contract value or transition was refused.
///
/// The reference raises `FocusContractError` (a `ValueError`) with the same
/// text for each of these; `Display` reproduces that text.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FocusContractError {
    /// A required name was empty or only whitespace.
    EmptyName(&'static str),
    /// A name exceeded [`MAX_NAME_LENGTH`] code points.
    NameTooLong(&'static str),
    /// A name held a non-printable code point.
    NonPrintable(&'static str),
    /// An `accessible_name` exceeded [`MAX_NAME_LENGTH`] code points.
    AccessibleNameTooLong,
    /// A view declared more than [`MAX_TARGETS`] targets.
    TooManyTargets,
    /// A view repeated a target name.
    DuplicateTarget(String),
    /// A session declared more than [`MAX_VIEWS`] views.
    TooManyViews,
    /// A session repeated a view name.
    DuplicateView,
    /// A transition named a view the session does not declare.
    UnknownView(String),
    /// A cursor named a view twice, or named a view the session lacks.
    CursorNamesMustBeKnown,
    /// The open-view stack would exceed [`MAX_STACK_DEPTH`].
    StackTooDeep,
    /// A focus step used a zero delta.
    ZeroDelta,
    /// A trace held more than [`MAX_COMMANDS`] commands.
    TooManyCommands(usize),
    /// A launcher catalogue held more than [`MAX_TARGETS`] labels.
    TooManyFilteredApps,
    /// A base view cannot be replaced while a modal view is open.
    ModalBlocksBase,
}

impl FocusContractError {
    /// The reference's message text, without the variable parts.
    #[must_use]
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::EmptyName(field) | Self::NameTooLong(field) | Self::NonPrintable(field) => field,
            Self::AccessibleNameTooLong => "accessible_name exceeds length limit",
            Self::TooManyTargets => "too many focus targets",
            Self::DuplicateTarget(_) => "duplicate focus target in view",
            Self::TooManyViews => "too many focus views",
            Self::DuplicateView => "duplicate focus view name",
            Self::UnknownView(_) => "unknown focus view",
            Self::CursorNamesMustBeKnown => "cursor names must be known views",
            Self::StackTooDeep => "focus stack is too deep",
            Self::ZeroDelta => "delta must be a non-zero int",
            Self::TooManyCommands(_) => "too many commands",
            Self::TooManyFilteredApps => "too many filtered applications",
            Self::ModalBlocksBase => "cannot replace base while a modal is open",
        }
    }
}

impl fmt::Display for FocusContractError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::EmptyName(field) => write!(f, "{field} must be a non-empty string"),
            Self::NameTooLong(field) => {
                write!(f, "{field} exceeds {MAX_NAME_LENGTH} characters")
            }
            Self::NonPrintable(field) => write!(f, "{field} contains a non-printable character"),
            Self::DuplicateTarget(name) => write!(f, "{}, {name:?}", self.as_str()),
            Self::UnknownView(name) => write!(f, "{} {name:?}", self.as_str()),
            Self::TooManyCommands(count) => {
                write!(f, "{}: {count} > {MAX_COMMANDS}", self.as_str())
            }
            _ => f.write_str(self.as_str()),
        }
    }
}

impl std::error::Error for FocusContractError {}

/// `str.isspace()`: Unicode `White_Space` plus U+001C..=U+001F.
fn is_python_space(c: char) -> bool {
    c.is_whitespace() || matches!(c, '\u{1c}' | '\u{1d}' | '\u{1e}' | '\u{1f}')
}

/// `true` when the value is empty or only Python whitespace.
fn is_blank(value: &str) -> bool {
    value.chars().all(is_python_space)
}

/// Format characters (`Cf`), Unicode 16.0.
///
/// Enumerated because `std` exposes no general-category table. `Cf` code points
/// are non-printable in Python and must stay non-printable here.
fn is_format_char(c: char) -> bool {
    matches!(
        c,
        '\u{00ad}'
            | '\u{0600}'..='\u{0605}'
            | '\u{061c}'
            | '\u{06dd}'
            | '\u{070f}'
            | '\u{0890}'..='\u{0891}'
            | '\u{08e2}'
            | '\u{180e}'
            | '\u{200b}'..='\u{200f}'
            | '\u{202a}'..='\u{202e}'
            | '\u{2060}'..='\u{2064}'
            | '\u{2066}'..='\u{206f}'
            | '\u{feff}'
            | '\u{fff9}'..='\u{fffb}'
            | '\u{110bd}'
            | '\u{110cd}'
            | '\u{13430}'..='\u{1343f}'
            | '\u{1bca0}'..='\u{1bca3}'
            | '\u{1d173}'..='\u{1d17a}'
            | '\u{e0001}'
            | '\u{e0020}'..='\u{e007f}'
    )
}

/// Private-use code points (`Co`).
fn is_private_use(c: char) -> bool {
    matches!(c, '\u{e000}'..='\u{f8ff}' | '\u{f0000}'..='\u{ffffd}' | '\u{100000}'..='\u{10fffd}')
}

/// Approximates `str.isprintable()`.
///
/// Python refuses `Cc`, `Cf`, `Cs`, `Co`, `Cn`, `Zl`, `Zp` and `Zs` except the
/// space. `Cs` cannot occur in a Rust `char`; `Cc` is [`char::is_control`];
/// `Zl`/`Zp`/`Zs` are [`char::is_whitespace`]; `Cf` and `Co` are enumerated.
/// `Cn` (unassigned) is the one category `std` cannot know, so it is accepted
/// here and refused by Python.
#[must_use]
pub fn is_printable(c: char) -> bool {
    if c == ' ' {
        return true;
    }
    !(c.is_control() || c.is_whitespace() || is_format_char(c) || is_private_use(c))
}

/// The reference's `_require_name`.
fn require_name(field: &'static str, value: &str) -> Result<(), FocusContractError> {
    if is_blank(value) {
        return Err(FocusContractError::EmptyName(field));
    }
    if value.chars().count() > MAX_NAME_LENGTH {
        return Err(FocusContractError::NameTooLong(field));
    }
    if !value.chars().all(is_printable) {
        return Err(FocusContractError::NonPrintable(field));
    }
    Ok(())
}

/// One focusable element. `name` is unique inside its view.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FocusTarget {
    name: String,
    accessible_name: String,
    enabled: bool,
}

impl FocusTarget {
    /// A target with an empty accessible name, enabled.
    ///
    /// # Errors
    ///
    /// [`FocusContractError::EmptyName`], [`FocusContractError::NameTooLong`] or
    /// [`FocusContractError::NonPrintable`] for `name`.
    pub fn new(name: &str) -> Result<Self, FocusContractError> {
        require_name("name", name)?;
        Ok(Self {
            name: name.to_owned(),
            accessible_name: String::new(),
            enabled: true,
        })
    }

    /// A target with an accessible name. Unlike `name`, the accessible name may
    /// be empty and is only length-bounded, exactly as in the reference.
    ///
    /// # Errors
    ///
    /// The `name` errors of [`FocusTarget::new`], plus
    /// [`FocusContractError::AccessibleNameTooLong`].
    pub fn with_accessible_name(
        name: &str,
        accessible_name: &str,
    ) -> Result<Self, FocusContractError> {
        let mut target = Self::new(name)?;
        if accessible_name.chars().count() > MAX_NAME_LENGTH {
            return Err(FocusContractError::AccessibleNameTooLong);
        }
        target.accessible_name = accessible_name.to_owned();
        Ok(target)
    }

    /// The same target, not focusable.
    #[must_use]
    pub fn disabled(mut self) -> Self {
        self.enabled = false;
        self
    }

    /// The unique name inside the view.
    #[must_use]
    pub fn name(&self) -> &str {
        &self.name
    }

    /// The name a screen reader announces; may be empty.
    #[must_use]
    pub fn accessible_name(&self) -> &str {
        &self.accessible_name
    }

    /// `false` for a target the ring closes over.
    #[must_use]
    pub fn enabled(&self) -> bool {
        self.enabled
    }
}

/// An ordered focus ring: menu bar, open menu, launcher overlay or grid.
///
/// `wraps` is the tab-ring behaviour at either end; `modal` marks an overlay
/// that traps focus so the base view is neither navigable nor replaceable while
/// it is open.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FocusView {
    name: String,
    targets: Vec<FocusTarget>,
    initial: Option<String>,
    wraps: bool,
    modal: bool,
}

impl FocusView {
    /// Builds a ring, refusing duplicate target names.
    ///
    /// # Errors
    ///
    /// The `name` errors of [`FocusTarget::new`], [`FocusContractError::TooManyTargets`],
    /// [`FocusContractError::DuplicateTarget`], and the `initial` name errors.
    pub fn new(
        name: &str,
        targets: Vec<FocusTarget>,
        initial: Option<&str>,
        wraps: bool,
        modal: bool,
    ) -> Result<Self, FocusContractError> {
        require_name("view name", name)?;
        if targets.len() > MAX_TARGETS {
            return Err(FocusContractError::TooManyTargets);
        }
        for (position, target) in targets.iter().enumerate() {
            if targets[..position]
                .iter()
                .any(|earlier| earlier.name == target.name)
            {
                return Err(FocusContractError::DuplicateTarget(name.to_owned()));
            }
        }
        if let Some(initial) = initial {
            require_name("initial", initial)?;
        }
        Ok(Self {
            name: name.to_owned(),
            targets,
            initial: initial.map(str::to_owned),
            wraps,
            modal,
        })
    }

    /// The view's unique name.
    #[must_use]
    pub fn name(&self) -> &str {
        &self.name
    }

    /// Every declared target, in ring order.
    #[must_use]
    pub fn targets(&self) -> &[FocusTarget] {
        &self.targets
    }

    /// The declared initial target, if any.
    #[must_use]
    pub fn initial(&self) -> Option<&str> {
        self.initial.as_deref()
    }

    /// `true` when the ring rotates at either end.
    #[must_use]
    pub fn wraps(&self) -> bool {
        self.wraps
    }

    /// `true` when the view traps focus while open.
    #[must_use]
    pub fn modal(&self) -> bool {
        self.modal
    }

    /// The focusable targets in declared order.
    #[must_use]
    pub fn enabled_targets(&self) -> Vec<&FocusTarget> {
        self.targets
            .iter()
            .filter(|target| target.enabled)
            .collect()
    }
}

/// Immutable traversal state: the view stack plus one cursor per view.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FocusSession {
    views: Vec<FocusView>,
    stack: Vec<String>,
    cursors: Vec<(String, Option<usize>)>,
}

impl FocusSession {
    /// The reference's `new_session`: validates `views` and returns an empty
    /// session with nothing focused.
    ///
    /// Duplicate view names are refused here rather than resolved silently, so
    /// a broken ring cannot look navigable.
    ///
    /// # Errors
    ///
    /// [`FocusContractError::TooManyViews`] or
    /// [`FocusContractError::DuplicateView`].
    pub fn new(views: Vec<FocusView>) -> Result<Self, FocusContractError> {
        Self::from_parts(views, Vec::new(), Vec::new())
    }

    /// Builds a session from all three parts, validating every invariant the
    /// reference's `__post_init__` checks.
    ///
    /// # Errors
    ///
    /// [`FocusContractError::TooManyViews`], [`FocusContractError::DuplicateView`],
    /// [`FocusContractError::StackTooDeep`],
    /// [`FocusContractError::UnknownView`] or
    /// [`FocusContractError::CursorNamesMustBeKnown`].
    pub fn from_parts(
        views: Vec<FocusView>,
        stack: Vec<String>,
        cursors: Vec<(String, Option<usize>)>,
    ) -> Result<Self, FocusContractError> {
        if views.len() > MAX_VIEWS {
            return Err(FocusContractError::TooManyViews);
        }
        for (position, view) in views.iter().enumerate() {
            if views[..position]
                .iter()
                .any(|earlier| earlier.name == view.name)
            {
                return Err(FocusContractError::DuplicateView);
            }
        }
        if stack.len() > MAX_STACK_DEPTH {
            return Err(FocusContractError::StackTooDeep);
        }
        for name in &stack {
            if !views.iter().any(|view| view.name == *name) {
                return Err(FocusContractError::UnknownView(name.clone()));
            }
        }
        for (position, (name, _)) in cursors.iter().enumerate() {
            if !views.iter().any(|view| view.name == *name)
                || cursors[..position]
                    .iter()
                    .any(|(earlier, _)| earlier == name)
            {
                return Err(FocusContractError::CursorNamesMustBeKnown);
            }
        }
        Ok(Self {
            views,
            stack,
            cursors,
        })
    }

    /// Every declared view.
    #[must_use]
    pub fn views(&self) -> &[FocusView] {
        &self.views
    }

    /// The open-view stack, bottom first.
    #[must_use]
    pub fn stack(&self) -> &[String] {
        &self.stack
    }

    /// The stored `(view, index)` cursors, in insertion order.
    #[must_use]
    pub fn cursors(&self) -> &[(String, Option<usize>)] {
        &self.cursors
    }

    /// The named view.
    ///
    /// # Errors
    ///
    /// [`FocusContractError::UnknownView`] when no view has that name.
    pub fn view(&self, name: &str) -> Result<&FocusView, FocusContractError> {
        self.views
            .iter()
            .find(|view| view.name == name)
            .ok_or_else(|| FocusContractError::UnknownView(name.to_owned()))
    }

    /// The stored cursor for `name`, or `None` when unset.
    #[must_use]
    pub fn cursor(&self, name: &str) -> Option<usize> {
        self.cursors
            .iter()
            .find(|(view_name, _)| view_name == name)
            .and_then(|(_, index)| *index)
    }

    /// A copy with one cursor replaced.
    ///
    /// # Errors
    ///
    /// [`FocusContractError::UnknownView`] when `name` is not a declared view.
    pub fn with_cursor(
        &self,
        name: &str,
        index: Option<usize>,
    ) -> Result<Self, FocusContractError> {
        if !self.views.iter().any(|view| view.name == name) {
            return Err(FocusContractError::UnknownView(name.to_owned()));
        }
        let mut cursors = self.cursors.clone();
        match cursors.iter_mut().find(|(view_name, _)| view_name == name) {
            Some(slot) => slot.1 = index,
            None => cursors.push((name.to_owned(), index)),
        }
        Self::from_parts(self.views.clone(), self.stack.clone(), cursors)
    }
}

/// The top of the stack, or `None` when no view is open.
#[must_use]
pub fn active_view(session: &FocusSession) -> Option<&FocusView> {
    session
        .stack
        .last()
        .and_then(|name| session.views.iter().find(|view| view.name == *name))
}

/// `(view, target)` for the active cursor, or `None`.
#[must_use]
pub fn current_target(session: &FocusSession) -> Option<(&str, &str)> {
    let view = active_view(session)?;
    let enabled = view.enabled_targets();
    let index = session.cursor(view.name())?;
    let target = enabled.get(index)?;
    Some((view.name(), target.name()))
}

/// Pushes `name` onto the stack and focuses its initial target.
///
/// # Errors
///
/// [`FocusContractError::UnknownView`] or [`FocusContractError::StackTooDeep`].
pub fn open_view(session: &FocusSession, name: &str) -> Result<FocusSession, FocusContractError> {
    require_name("view name", name)?;
    session.view(name)?;
    if session.stack.len() >= MAX_STACK_DEPTH {
        return Err(FocusContractError::StackTooDeep);
    }
    let mut stack = session.stack.clone();
    stack.push(name.to_owned());
    let pushed = FocusSession::from_parts(session.views.clone(), stack, session.cursors.clone())?;
    focus_initial(&pushed)
}

/// Replaces the root view with `name` and focuses its initial target.
///
/// Refused while any open view is modal: replacing the base underneath a focus
/// trap would move focus out of the overlay.
///
/// # Errors
///
/// [`FocusContractError::ModalBlocksBase`], [`FocusContractError::UnknownView`].
pub fn set_base(session: &FocusSession, name: &str) -> Result<FocusSession, FocusContractError> {
    require_name("view name", name)?;
    for open_name in &session.stack {
        if session.view(open_name)?.modal {
            return Err(FocusContractError::ModalBlocksBase);
        }
    }
    session.view(name)?;
    let rebased = FocusSession::from_parts(
        session.views.clone(),
        vec![name.to_owned()],
        session.cursors.clone(),
    )?;
    focus_initial(&rebased)
}

/// Pops the top view. The view below keeps the cursor it had when covered.
#[must_use]
pub fn close_view(session: &FocusSession) -> FocusSession {
    if session.stack.is_empty() {
        return session.clone();
    }
    let mut stack = session.stack.clone();
    stack.pop();
    FocusSession {
        views: session.views.clone(),
        stack,
        cursors: session.cursors.clone(),
    }
}

/// Escape closes the top overlay (`Keys.onEscapePressed` in the QML).
#[must_use]
pub fn escape(session: &FocusSession) -> FocusSession {
    close_view(session)
}

/// Moves the active view's cursor to its declared initial target.
///
/// # Errors
///
/// Never for a session built through this module; the `Result` carries
/// [`FocusContractError::UnknownView`] through from [`FocusSession::with_cursor`]
/// so the function has no panic path.
pub fn focus_initial(session: &FocusSession) -> Result<FocusSession, FocusContractError> {
    let Some(view) = active_view(session) else {
        return Ok(session.clone());
    };
    let enabled = view.enabled_targets();
    if enabled.is_empty() {
        return session.with_cursor(view.name(), None);
    }
    let index = match view.initial() {
        Some(initial) => enabled
            .iter()
            .position(|target| target.name() == initial)
            .unwrap_or(0),
        None => 0,
    };
    session.with_cursor(view.name(), Some(index))
}

/// Moves the active cursor by `delta` slots inside the active view only.
///
/// `wraps` views rotate at either end; non-wrapping views clamp to the first or
/// last enabled target instead of leaving the ring. A disabled target is never
/// focused, and a view with no enabled target keeps no focus.
///
/// # Errors
///
/// [`FocusContractError::ZeroDelta`].
pub fn step_focus(session: &FocusSession, delta: i64) -> Result<FocusSession, FocusContractError> {
    if delta == 0 {
        return Err(FocusContractError::ZeroDelta);
    }
    let Some(view) = active_view(session) else {
        return Ok(session.clone());
    };
    let enabled = view.enabled_targets();
    let len = enabled.len() as i128;
    if len == 0 {
        return session.with_cursor(view.name(), None);
    }
    let index = match session.cursor(view.name()) {
        Some(index) if (index as i128) < len => index as i128,
        _ => {
            let landing = if delta > 0 { 0 } else { len - 1 };
            return session.with_cursor(view.name(), Some(landing as usize));
        }
    };
    // `delta` is an `i64` and `index` a `usize`; widen both before adding so a
    // `delta` of `i64::MAX` cannot overflow.
    let mut moved = index + i128::from(delta);
    if moved < 0 || moved >= len {
        if view.wraps() {
            moved = moved.rem_euclid(len);
        } else {
            // A non-wrapping ring holds at the end it ran into; resetting to
            // index 0 would silently wrap, which is the behaviour `wraps ==
            // false` exists to prevent.
            moved = if moved >= len { len - 1 } else { 0 };
        }
    }
    session.with_cursor(view.name(), Some(moved as usize))
}

/// Advance one slot in the active ring (Tab / Down).
///
/// # Errors
///
/// Propagates [`step_focus`]'s errors.
pub fn focus_next(session: &FocusSession) -> Result<FocusSession, FocusContractError> {
    step_focus(session, 1)
}

/// Retreat one slot in the active ring (Shift-Tab / Up).
///
/// # Errors
///
/// Propagates [`step_focus`]'s errors.
pub fn focus_previous(session: &FocusSession) -> Result<FocusSession, FocusContractError> {
    step_focus(session, -1)
}

/// Sorted contract problems for one ring. Empty means valid.
///
/// Construction already refuses duplicate targets and duplicate view names, so
/// the only remaining way to declare a broken ring is an `initial` that names a
/// missing or disabled target — the common QML mistake this check exists for.
#[must_use]
pub fn verify_focus_order(view: &FocusView) -> Vec<&'static str> {
    let mut problems = Vec::new();
    if let Some(initial) = view.initial() {
        if !view.targets().iter().any(|target| target.name() == initial) {
            problems.push("initial target missing");
        } else if !view
            .enabled_targets()
            .iter()
            .any(|target| target.name() == initial)
        {
            problems.push("initial target disabled");
        }
    }
    problems.sort_unstable();
    problems
}

/// One entry of a [`deterministic_trace`] command list.
///
/// Python accepts `"next"`, `"previous"`, `"initial"`, `"pop"`,
/// `("set_base", name)` and `("push", name)` and refuses everything else with
/// `unknown command`. The enum is that set, so an unknown command cannot be
/// built.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Command<'a> {
    /// `"next"`: advance one slot.
    Next,
    /// `"previous"`: retreat one slot.
    Previous,
    /// `"initial"`: jump to the declared initial target.
    Initial,
    /// `"pop"`: close the top view.
    Pop,
    /// `("set_base", name)`.
    SetBase(&'a str),
    /// `("push", name)`.
    Push(&'a str),
}

/// Replays commands on a fresh session and returns the focus after each one.
///
/// Identical commands always produce an identical trace.
///
/// # Errors
///
/// [`FocusContractError::TooManyCommands`], plus any error a command raises.
pub fn deterministic_trace(
    views: Vec<FocusView>,
    commands: &[Command<'_>],
) -> Result<Vec<Option<(String, String)>>, FocusContractError> {
    if commands.len() > MAX_COMMANDS {
        return Err(FocusContractError::TooManyCommands(commands.len()));
    }
    let mut session = FocusSession::new(views)?;
    let mut trace = Vec::with_capacity(commands.len());
    for command in commands {
        session = match command {
            Command::Next => focus_next(&session)?,
            Command::Previous => focus_previous(&session)?,
            Command::Initial => focus_initial(&session)?,
            Command::Pop => close_view(&session),
            Command::SetBase(name) => set_base(&session, name)?,
            Command::Push(name) => open_view(&session, name)?,
        };
        trace.push(
            current_target(&session).map(|(view, target)| (view.to_owned(), target.to_owned())),
        );
    }
    Ok(trace)
}

/// Declared focus rings matched to the Classic QML object/accessible names.
///
/// `filtered_apps` is the launcher's visible catalogue; pass an empty slice to
/// model the "No matching applications" view. Every label is validated and the
/// catalogue is bounded.
///
/// # Errors
///
/// [`FocusContractError::TooManyFilteredApps`], or a label name error.
pub fn classic_focus_views(filtered_apps: &[&str]) -> Result<Vec<FocusView>, FocusContractError> {
    if filtered_apps.len() > MAX_TARGETS {
        return Err(FocusContractError::TooManyFilteredApps);
    }
    for label in filtered_apps {
        require_name("application label", label)?;
    }

    let mut menu_targets = Vec::with_capacity(MENU_NAMES.len());
    for name in MENU_NAMES {
        menu_targets.push(FocusTarget::new(&format!("{name} menu"))?);
    }

    let mut views = vec![
        FocusView::new("menu_bar", menu_targets, Some("File menu"), true, false)?,
        FocusView::new(
            "launcher",
            vec![
                FocusTarget::with_accessible_name(
                    "canopyLauncherSearch",
                    "Search available preview applications",
                )?,
                FocusTarget::with_accessible_name("canopyLauncherGrid", "Application grid")?,
            ],
            Some("canopyLauncherSearch"),
            true,
            true,
        )?,
        FocusView::new(
            "launcher_grid",
            filtered_apps
                .iter()
                .map(|app| {
                    FocusTarget::with_accessible_name(
                        &format!("Select {app}"),
                        &format!("Select {app}"),
                    )
                })
                .collect::<Result<Vec<_>, _>>()?,
            None,
            true,
            false,
        )?,
    ];

    // Each open menu is its own modal ring of enabled items; separators and the
    // disabled "Current Files location" item are not focus targets.
    let menu_items: [(&str, &[&str]); 6] = [
        (
            "File",
            &[
                "canopyMenuFileOpen",
                "canopyMenuFileClose",
                "canopyMenuFileHome",
            ],
        ),
        ("Edit", &["canopyMenuEditFind", "canopyMenuEditClear"]),
        (
            "View",
            &["canopyMenuViewToggle", "canopyMenuViewFocusSearch"],
        ),
        (
            "Go",
            &["canopyMenuGoBack", "canopyMenuGoUp", "canopyMenuGoHome"],
        ),
        (
            "Window",
            &["canopyMenuWindowFiles", "canopyMenuWindowClose"],
        ),
        (
            "Help",
            &["canopyMenuHelpApplications", "canopyMenuHelpAbout"],
        ),
    ];
    for (name, items) in menu_items {
        let targets = items
            .iter()
            .map(|item| FocusTarget::new(item))
            .collect::<Result<Vec<_>, _>>()?;
        let view_name = format!("menu_{}", name.to_lowercase());
        views.push(FocusView::new(
            &view_name,
            targets,
            Some(items[0]),
            true,
            true,
        )?);
    }
    Ok(views)
}
