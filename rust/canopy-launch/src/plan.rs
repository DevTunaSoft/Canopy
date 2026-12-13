//! A validated launch plan: the one answer a click may act on.
//!
//! [`crate::decide::decide`] answers *whether* a label may start and which id
//! it would start. This module adds the two values a caller must not recompute
//! (the stable [`token`] and the rendered [`sentence`](LaunchPlan::sentence))
//! and takes every fact through **one sheet**, in two line shapes:
//!
//! * a row line, `+<desktop-id>` (the session shows the entry) or
//!   `-<desktop-id>` (it resolves but the session hides it), for an id in the
//!   label's closed table row;
//! * a capability line, `@<marker><mime>;<categories>;<row>;<desktop-id>`, for an
//!   entry the desktop registry offers for the kind of program the tile names
//!   and that is in no row at all. `<marker>` is `+` or `-` as above,
//!   `<categories>` is what the entry itself declares (comma-separated, `-` for
//!   none), and `<row>` is `out` for an id outside the label's row or `row` when
//!   the caller says it is in one.
//!
//! The row lines are the tile's own vocabulary; the capability lines are the
//! second source `SystemAppLauncher::refusalFor()` has always read, and modelling
//! them here is what lets this plan be that function's one owner instead of a
//! strictly smaller shadow of it. Without the capability channel the Calendar
//! tile is unimplementable on an image that ships KDE's calendar, because its
//! approved ids are GNOME's and the destination has no row.
//!
//! The two-list C face (`installed`, `hidden`) made one particular defect
//! possible: a signature can declare a `hidden` parameter and pass `NULL` for
//! it, so a program that is present but hidden answers `not-installed`. There
//! is no second parameter here to omit - an entry is visible, hidden, or not in
//! the sheet at all - and a line that tries to say both is a duplicate, which
//! [`PlanError::DuplicateId`] refuses. A capability line cannot restate a row
//! id either ([`PlanError::CapabilityInRow`]): one fact, one line. The plan is
//! stricter than the old decision entry on purpose: a caller that wants the
//! historical "visibility wins" fold still has `canopy_launch_decide_with_hidden`;
//! a caller building a plan must state one fact per id.
//!
//! Everything here is pure. No GIO, no filesystem, no environment and no
//! clock: the caller supplies the sheet, and the answer is a value.

use std::fmt;

use crate::allowlist::{candidates, capability};
use crate::decide::{decide_with_capabilities, Availability, CapabilityFact, Decision, Presence};
use crate::refusal::{launch_sentence, token, Refusal};

/// Longest dock label a plan accepts, in bytes.
///
/// The label is copied into the refusal sentence, so an unbounded label would
/// size an unbounded `format!` at the C boundary. The eight table labels are
/// far shorter; a longer label cannot name a tile.
pub const MAX_LABEL_BYTES: usize = 64;

/// Most lines one sheet may carry, row lines and capability clauses together.
///
/// The widest table row has seven ids, so a plan needs at most seven row facts;
/// the registry offers a handful of entries for one role type. The cap is
/// generous, fixed, and refuses a sheet rather than growing with a caller's
/// input.
pub const MAX_PRESENCE_LINES: usize = 64;

/// Longest desktop id accepted in a line, in bytes.
pub const MAX_ID_BYTES: usize = 255;

/// Longest MIME type or category list accepted in a capability line, in bytes.
///
/// `Categories` is a short list of spec tokens and a role type is a MIME type;
/// both are far under this, and the cap keeps a hostile line from sizing the
/// token and sentence buffers.
pub const MAX_CAPABILITY_FIELD_BYTES: usize = 128;

/// Whether a presence line says the session shows the entry or hides it.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum PresenceKind {
    /// The resolver found the entry and the session shows it.
    Visible,
    /// The resolver found the entry and the session does not show it.
    Hidden,
}

impl PresenceKind {
    /// The [`Presence`] this kind is, as the decision fold sees it.
    #[must_use]
    pub fn presence(self) -> Presence {
        match self {
            PresenceKind::Visible => Presence::Visible,
            PresenceKind::Hidden => Presence::Hidden,
        }
    }

    /// The marker a sheet line uses for this kind: `'+'` or `'-'`.
    #[must_use]
    pub fn marker(self) -> char {
        match self {
            PresenceKind::Visible => '+',
            PresenceKind::Hidden => '-',
        }
    }
}

/// One parsed presence line: a desktop id and the fact stated about it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PresenceLine<'a> {
    /// The desktop id this line names, borrowed from the sheet.
    pub id: &'a str,
    /// Whether the id is visible or hidden in this session.
    pub kind: PresenceKind,
}

/// Why a presence sheet could not become a plan.
///
/// Every variant is a refused input, never a decision: a caller that receives
/// one has learned nothing about the machine, and must not render a refusal
/// sentence from it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PlanError {
    /// The dock label is longer than [`MAX_LABEL_BYTES`].
    LabelTooLong,
    /// The sheet has more than [`MAX_PRESENCE_LINES`] non-empty lines.
    TooManyPresenceLines,
    /// A line does not start with `'+'` or `'-'`.
    UnknownMarker {
        /// One-based line number in the sheet.
        line: usize,
        /// The marker character that was found instead.
        marker: char,
    },
    /// A line states a marker and no id.
    EmptyId {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// A line's id is longer than [`MAX_ID_BYTES`].
    IdTooLong {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// The same id is named by an earlier line.
    ///
    /// This is the single-channel guarantee: one id cannot be both visible and
    /// hidden, so the two-list hybrid cannot be expressed as a plan.
    DuplicateId {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// The label's table row does not contain the id.
    ///
    /// A fact about an id this tile could never start is not a fact about this
    /// plan; ignoring it would let a caller believe it constrained the answer.
    IdOutsideRow {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// A capability line's `@` clause is not four `;`-separated fields with a
    /// marker, or its `<row>` field is neither `out` nor `row`.
    ///
    /// The shape is fixed so that a malformed clause cannot be read as a
    /// shorter one: `@+text/calendar;;out;x` is not "no categories", it is a
    /// line that did not say something it was required to say.
    CapabilityShape {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// A capability line's MIME type or category list is longer than
    /// [`MAX_CAPABILITY_FIELD_BYTES`].
    CapabilityFieldTooLong {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// A capability line asks about a kind of program the tile does not declare,
    /// or the label declares no capability at all.
    ///
    /// The vocabulary is closed on purpose: the MIME type the registry may be
    /// asked about is a literal in [`crate::allowlist::CAPABILITIES`], so a
    /// caller cannot widen it by writing a line.
    UndeclaredCapability {
        /// One-based line number in the sheet.
        line: usize,
    },
    /// A capability line names an id that belongs to the label's closed row.
    ///
    /// Either the clause says so in its `<row>` field, or the row contains the
    /// id anyway. A row id's presence is one fact and it is stated on a row
    /// line; restating it here would give one id two owners inside one sheet.
    CapabilityInRow {
        /// One-based line number in the sheet.
        line: usize,
    },
}

impl fmt::Display for PlanError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            PlanError::LabelTooLong => {
                write!(formatter, "dock label exceeds {MAX_LABEL_BYTES} bytes")
            }
            PlanError::TooManyPresenceLines => write!(
                formatter,
                "presence sheet has more than {MAX_PRESENCE_LINES} lines"
            ),
            PlanError::UnknownMarker { line, marker } => write!(
                formatter,
                "presence line {line} starts with {marker:?}, not '+' or '-'"
            ),
            PlanError::EmptyId { line } => {
                write!(formatter, "presence line {line} names no desktop id")
            }
            PlanError::IdTooLong { line } => {
                write!(
                    formatter,
                    "presence line {line} id exceeds {MAX_ID_BYTES} bytes"
                )
            }
            PlanError::DuplicateId { line } => {
                write!(formatter, "presence line {line} repeats an id")
            }
            PlanError::IdOutsideRow { line } => write!(
                formatter,
                "presence line {line} names an id outside the label's table row"
            ),
            PlanError::CapabilityShape { line } => write!(
                formatter,
                "capability line {line} is not '@<+|-><mime>;<categories>;<out|row>;<id>'"
            ),
            PlanError::CapabilityFieldTooLong { line } => write!(
                formatter,
                "capability line {line} field exceeds {MAX_CAPABILITY_FIELD_BYTES} bytes"
            ),
            PlanError::UndeclaredCapability { line } => write!(
                formatter,
                "capability line {line} asks about a kind of program this label does not declare"
            ),
            PlanError::CapabilityInRow { line } => write!(
                formatter,
                "capability line {line} names an id that belongs to the label's table row"
            ),
        }
    }
}

impl std::error::Error for PlanError {}

/// One validated launch answer, with the token and sentence that render it.
///
/// The fields are private so the one invariant cannot be broken by a struct
/// literal: `desktop_id.is_some()` exactly when `may_launch()` is true, and the
/// sentence is always the one [`Refusal`] earns. A plan is built by
/// [`launch_plan`], never assembled by a caller.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct LaunchPlan<'a> {
    label: &'a str,
    refusal: Refusal,
    desktop_id: Option<&'a str>,
}

impl<'a> LaunchPlan<'a> {
    /// The dock label this plan answers for.
    #[must_use]
    pub fn label(&self) -> &'a str {
        self.label
    }

    /// Whether the tile may start something, and if not, why.
    #[must_use]
    pub fn refusal(&self) -> Refusal {
        self.refusal
    }

    /// The entry this click would start, in the order the answer consults.
    ///
    /// A row id is `&'static str` widened to this plan's borrow; a capability id
    /// is borrowed from the sheet the plan was built from, which is why the
    /// lifetime is the plan's rather than `'static`.
    #[must_use]
    pub fn desktop_id(&self) -> Option<&'a str> {
        self.desktop_id
    }

    /// True when this click may reach GIO.
    #[must_use]
    pub fn may_launch(&self) -> bool {
        self.desktop_id.is_some()
    }

    /// The stable token a log line or a QML property carries.
    #[must_use]
    pub fn token(&self) -> &'static str {
        token(self.refusal)
    }

    /// The sentence a refusal card shows for this plan.
    ///
    /// For [`Refusal::None`] this is the post-failure sentence ("could not be
    /// launched"), exactly as [`launch_sentence`] documents: a launchable plan
    /// has no refusal to describe until the start attempt itself fails.
    #[must_use]
    pub fn sentence(&self) -> String {
        launch_sentence(self.label, self.refusal)
    }

    /// The decision behind this plan, for a caller that wants the plain pair.
    #[must_use]
    pub fn decision(&self) -> Decision<'a> {
        Decision {
            refusal: self.refusal,
            desktop_id: self.desktop_id,
        }
    }
}

/// One parsed sheet: the row facts and the capability clauses it stated.
///
/// The two channels are kept apart rather than merged into one list because the
/// decision consults them in that order and treats them differently: a row id
/// that resolves but is hidden is presence, a capability entry that is hidden is
/// not a destination. See [`crate::decide`]'s "Two channels" section.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Sheet<'a> {
    /// The `+<id>` / `-<id>` lines, in sheet order.
    pub presence: Vec<PresenceLine<'a>>,
    /// The `@...` lines, in sheet order, which is offer order.
    pub capabilities: Vec<CapabilityFact<'a>>,
}

/// The fields of one capability line, after the `@` and its marker.
///
/// Split out of [`parse_sheet`] so the shape is checked in one place and the
/// error always names the line.
fn capability_fields(text: &str, line: usize) -> Result<(&str, &str, &str, &str), PlanError> {
    let mut fields = text.split(';');
    let (Some(mime), Some(categories), Some(row), Some(id), None) = (
        fields.next(),
        fields.next(),
        fields.next(),
        fields.next(),
        fields.next(),
    ) else {
        return Err(PlanError::CapabilityShape { line });
    };
    if mime.is_empty() || categories.is_empty() || id.is_empty() || !matches!(row, "out" | "row") {
        return Err(PlanError::CapabilityShape { line });
    }
    if mime.len() > MAX_CAPABILITY_FIELD_BYTES || categories.len() > MAX_CAPABILITY_FIELD_BYTES {
        return Err(PlanError::CapabilityFieldTooLong { line });
    }
    if id.len() > MAX_ID_BYTES {
        return Err(PlanError::IdTooLong { line });
    }
    Ok((mime, categories, row, id))
}

/// Parse one sheet against `label`'s table row and its declared capability.
///
/// Blank lines are ignored. Every other line is one of:
///
/// * `+<id>` or `-<id>` - the id must belong to the label's closed row;
/// * `@<marker><mime>;<categories>;<row>;<id>` - the MIME type must be the one
///   the label declares, the id must not belong to the row in either direction,
///   and the categories are what the entry itself declares.
///
/// No id may appear twice, on either channel: one id, one fact.
#[must_use = "a rejected sheet is a refusal, not an empty fact set"]
pub fn parse_sheet<'a>(label: &str, sheet: &'a str) -> Result<Sheet<'a>, PlanError> {
    let row = candidates(label);
    let intent = capability(label);
    let mut parsed = Sheet {
        presence: Vec::new(),
        capabilities: Vec::new(),
    };
    for (index, raw) in sheet.lines().enumerate() {
        let line = index + 1;
        let text = raw.trim();
        if text.is_empty() {
            continue;
        }
        if parsed.presence.len() + parsed.capabilities.len() == MAX_PRESENCE_LINES {
            return Err(PlanError::TooManyPresenceLines);
        }
        let mut chars = text.chars();
        // `text` is non-empty, so this iterator yields one character.
        let marker = chars.next().unwrap_or('\0');
        if marker == '@' {
            let mut clause = chars;
            let sign = clause.next().unwrap_or('\0');
            let kind = match sign {
                '+' => PresenceKind::Visible,
                '-' => PresenceKind::Hidden,
                other => {
                    return Err(PlanError::UnknownMarker {
                        line,
                        marker: other,
                    })
                }
            };
            let (mime, categories, row_flag, id) = capability_fields(clause.as_str(), line)?;
            // The MIME type is the question, and the tile's is the only one it
            // may ask: a caller cannot widen the vocabulary by writing a line.
            if intent.is_none_or(|declared| declared.mime != mime) {
                return Err(PlanError::UndeclaredCapability { line });
            }
            // A row id's presence belongs to its row line, and only there.
            if row_flag == "row" || row.is_some_and(|ids| ids.contains(&id)) {
                return Err(PlanError::CapabilityInRow { line });
            }
            if parsed.presence.iter().any(|seen| seen.id == id)
                || parsed.capabilities.iter().any(|seen| seen.id == id)
            {
                return Err(PlanError::DuplicateId { line });
            }
            parsed.capabilities.push(CapabilityFact {
                id,
                mime,
                categories,
                in_row: false,
                presence: kind.presence(),
            });
            continue;
        }
        let kind = match marker {
            '+' => PresenceKind::Visible,
            '-' => PresenceKind::Hidden,
            other => {
                return Err(PlanError::UnknownMarker {
                    line,
                    marker: other,
                })
            }
        };
        let id = chars.as_str().trim();
        if id.is_empty() {
            return Err(PlanError::EmptyId { line });
        }
        if id.len() > MAX_ID_BYTES {
            return Err(PlanError::IdTooLong { line });
        }
        if !row.is_some_and(|ids| ids.contains(&id)) {
            return Err(PlanError::IdOutsideRow { line });
        }
        if parsed.presence.iter().any(|seen| seen.id == id) {
            return Err(PlanError::DuplicateId { line });
        }
        parsed.presence.push(PresenceLine { id, kind });
    }
    Ok(parsed)
}

/// Build the one answer a click may act on, from a single sheet.
///
/// This is the migration target for `SystemAppLauncher::refusalFor()`, and it is
/// now that function's implementation: the sheet carries both sources the C++
/// answer reads - the label's closed row and the entries the desktop registry
/// offers for the tile's kind - so the answer models the whole question rather
/// than the row-shaped part of it.
///
/// The decision itself is [`decide_with_capabilities`]: this function only turns
/// a validated sheet into its two channels and wraps the result with the token
/// and sentence it earns. A label the table does not name with an empty sheet
/// answers [`Refusal::NotInstalled`], exactly as the old entry does.
pub fn launch_plan<'a>(
    label: &'a str,
    availability: Availability,
    sheet: &'a str,
) -> Result<LaunchPlan<'a>, PlanError> {
    if label.len() > MAX_LABEL_BYTES {
        return Err(PlanError::LabelTooLong);
    }
    let parsed = parse_sheet(label, sheet)?;
    let decision = decide_with_capabilities(
        label,
        availability,
        |probe| {
            parsed
                .presence
                .iter()
                .find(|line| line.id == probe)
                .map_or(Presence::Absent, |line| line.kind.presence())
        },
        &parsed.capabilities,
    );
    let plan = LaunchPlan {
        label,
        refusal: decision.refusal,
        desktop_id: decision.desktop_id,
    };
    debug_assert_eq!(
        plan.may_launch(),
        plan.desktop_id.is_some(),
        "a plan may launch exactly when it names an id"
    );
    Ok(plan)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::allowlist::CANDIDATE_IDS;
    use std::fs;
    use std::path::{Path, PathBuf};

    const KINDS: [Option<PresenceKind>; 3] = [
        // There is no `Absent` line: a fact that is not in the sheet is absent.
        None,
        Some(PresenceKind::Visible),
        Some(PresenceKind::Hidden),
    ];

    fn repo_root() -> PathBuf {
        Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(2)
            .expect("crate lives two levels under the repository root")
            .to_path_buf()
    }

    fn repo_text(relative: &str) -> String {
        let path = repo_root().join(relative);
        fs::read_to_string(&path)
            .unwrap_or_else(|err| panic!("cannot read {path:?}: {err}"))
            .replace("\r\n", "\n")
    }

    #[test]
    fn a_visible_line_plans_the_first_visible_id_in_table_order() {
        // The sheet's line order is not the launch order: the table is.
        let plan = launch_plan(
            "Browser",
            Availability::Enabled,
            "+org.mozilla.firefox.desktop\n+firefox.desktop\n",
        )
        .expect("both ids belong to Browser");
        assert_eq!(plan.refusal(), Refusal::None);
        assert_eq!(plan.desktop_id(), Some("firefox.desktop"));
        assert!(plan.may_launch());
        assert_eq!(plan.token(), "available");
    }

    #[test]
    fn a_hidden_line_is_present_and_never_launchable() {
        let plan = launch_plan("Photos", Availability::Enabled, "-pix.desktop")
            .expect("pix.desktop belongs to Photos");
        assert_eq!(plan.refusal(), Refusal::HiddenEntry);
        assert_eq!(plan.desktop_id(), None);
        assert!(!plan.may_launch());
        assert_eq!(plan.token(), "hidden");
        assert_eq!(
            plan.sentence(),
            "Photos is present but hidden from this session"
        );
    }

    #[test]
    fn one_id_cannot_be_both_visible_and_hidden() {
        // The exact two-list hybrid this API exists to make unrepresentable.
        let error = launch_plan(
            "Browser",
            Availability::Enabled,
            "+firefox.desktop\n-firefox.desktop",
        )
        .expect_err("a duplicate presence fact is not a plan");
        assert_eq!(error, PlanError::DuplicateId { line: 2 });
    }

    #[test]
    fn a_line_without_a_marker_is_not_a_presence_fact() {
        assert_eq!(
            launch_plan("Browser", Availability::Enabled, "firefox.desktop")
                .expect_err("a bare id states nothing"),
            PlanError::UnknownMarker {
                line: 1,
                marker: 'f'
            }
        );
    }

    #[test]
    fn an_id_outside_the_rows_vocabulary_is_refused() {
        assert_eq!(
            launch_plan("Browser", Availability::Enabled, "+nemo.desktop")
                .expect_err("nemo is Files, not Browser"),
            PlanError::IdOutsideRow { line: 1 }
        );
        assert_eq!(
            launch_plan("Trash", Availability::Enabled, "+firefox.desktop")
                .expect_err("Trash has no row at all"),
            PlanError::IdOutsideRow { line: 1 }
        );
    }

    #[test]
    fn a_label_too_long_to_render_is_refused_before_deciding() {
        let label = "B".repeat(MAX_LABEL_BYTES + 1);
        assert_eq!(
            launch_plan(&label, Availability::Enabled, "").expect_err("unbounded label"),
            PlanError::LabelTooLong
        );
    }

    /// A capability clause for `Calendar`, written the way the C++ gatherer
    /// writes it: the tile's own MIME type, the entry's declared Categories, and
    /// `out` for an id no row names.
    fn clause(sign: char, categories: &str, id: &str) -> String {
        format!("@{sign}text/calendar;{categories};out;{id}\n")
    }

    #[test]
    fn a_capability_destination_is_offered_without_a_row() {
        // The audit's named case. `org.kde.korganizer.desktop` is a calendar on
        // an image that ships KDE's calendar, and it is in no row: as a row line
        // it is IdOutsideRow, as a capability it is the tile's destination.
        let sheet = clause('+', "Calendar", "org.kde.korganizer.desktop");
        assert_eq!(
            launch_plan(
                "Calendar",
                Availability::Enabled,
                "+org.kde.korganizer.desktop"
            )
            .expect_err("no row names it"),
            PlanError::IdOutsideRow { line: 1 }
        );

        let plan = launch_plan("Calendar", Availability::Enabled, &sheet)
            .expect("a capability clause is a fact this tile asked for");
        assert_eq!(plan.refusal(), Refusal::None);
        assert_eq!(plan.desktop_id(), Some("org.kde.korganizer.desktop"));
        assert_eq!(plan.token(), "available");
        assert_eq!(plan.sentence(), "Calendar could not be launched");
    }

    #[test]
    fn an_unsatisfied_capability_is_the_refusal_the_old_entry_answered() {
        // Three ways for an entry to be the wrong program: it declares another
        // category (a mail client that writes .ics), it declares none, or the
        // session hides it. All three answer exactly what `refusalFor()` answers
        // today for a row with nothing in it.
        for sheet in [
            clause('+', "Network,Email", "thunderbird.desktop"),
            clause('+', "-", "org.kde.merkuro.desktop"),
            clause('-', "Calendar", "org.kde.kalendar.desktop"),
        ] {
            let plan = launch_plan("Calendar", Availability::Enabled, &sheet)
                .unwrap_or_else(|err| panic!("{sheet:?} was refused: {err}"));
            assert_eq!(plan.refusal(), Refusal::NotInstalled, "{sheet:?}");
            assert_eq!(plan.token(), "not-installed", "{sheet:?}");
            assert_eq!(plan.desktop_id(), None, "{sheet:?}");
            assert_eq!(
                plan.sentence(),
                "Calendar is not installed on this system",
                "{sheet:?}"
            );
        }
    }

    #[test]
    fn a_named_row_entry_outranks_a_capability_and_keeps_its_own_fact() {
        // A visible row id wins even when a capability is offered, and a hidden
        // row id still answers "hidden" once the capability is unsatisfied -
        // the row channel is what makes presence, exactly as in C++.
        let both = format!(
            "+org.gnome.Calendar.desktop\n{}",
            clause('+', "Calendar", "org.kde.korganizer.desktop")
        );
        let plan = launch_plan("Calendar", Availability::Enabled, &both)
            .expect("both channels are well formed");
        assert_eq!(plan.desktop_id(), Some("org.gnome.Calendar.desktop"));

        let hidden_row = "-org.gnome.Calendar.desktop\n";
        let plan = launch_plan("Calendar", Availability::Enabled, hidden_row)
            .expect("a hidden row id is a fact");
        assert_eq!(plan.refusal(), Refusal::HiddenEntry);
        assert_eq!(plan.token(), "hidden");
    }

    #[test]
    fn the_first_satisfied_capability_in_sheet_order_wins() {
        // Sheet order is offer order: the session's own default for the type
        // comes first, and the answer names that one, not the last.
        let sheet = format!(
            "{}{}",
            clause('+', "Network,Email", "thunderbird.desktop"),
            clause('+', "Calendar", "org.kde.korganizer.desktop")
        );
        let plan = launch_plan("Calendar", Availability::Enabled, &sheet).expect("well formed");
        assert_eq!(plan.desktop_id(), Some("org.kde.korganizer.desktop"));

        let reversed = format!(
            "{}{}",
            clause('+', "Calendar", "org.kde.korganizer.desktop"),
            clause('+', "Calendar", "org.kde.kalendar.desktop")
        );
        let plan = launch_plan("Calendar", Availability::Enabled, &reversed).expect("well formed");
        assert_eq!(plan.desktop_id(), Some("org.kde.korganizer.desktop"));
    }

    #[test]
    fn a_clause_for_a_kind_the_tile_does_not_declare_is_refused() {
        // Browser declares no capability at all, Calendar declares text/calendar
        // only, and Trash has no row. A caller cannot widen the vocabulary by
        // writing a line: the MIME type is the question, and it is closed.
        for (label, sheet) in [
            (
                "Browser",
                clause('+', "Calendar", "org.kde.korganizer.desktop"),
            ),
            (
                "Calendar",
                "@+text/vcard;Contacts;out;org.kde.kaddressbook.desktop\n".to_string(),
            ),
            (
                "Trash",
                clause('+', "Calendar", "org.kde.korganizer.desktop"),
            ),
        ] {
            assert_eq!(
                launch_plan(label, Availability::Enabled, &sheet)
                    .expect_err("this tile never asked about that kind"),
                PlanError::UndeclaredCapability { line: 1 },
                "{label}: {sheet:?}"
            );
        }
    }

    #[test]
    fn a_capability_clause_may_not_restate_a_row_id() {
        // Either the caller says so in the row field, or the row contains the
        // id anyway. One id, one fact: a row id's presence is a row line.
        for sheet in [
            "@+text/calendar;Calendar;row;org.kde.korganizer.desktop\n",
            "@+text/calendar;Calendar;out;org.gnome.Calendar.desktop\n",
        ] {
            assert_eq!(
                launch_plan("Calendar", Availability::Enabled, sheet)
                    .expect_err("a row id is stated once"),
                PlanError::CapabilityInRow { line: 1 },
                "{sheet:?}"
            );
        }
    }

    #[test]
    fn a_malformed_capability_clause_states_nothing() {
        let shape = [
            // Three fields, five fields.
            "@+text/calendar;Calendar;org.kde.korganizer.desktop\n",
            "@+text/calendar;Calendar;out;org.kde.korganizer.desktop;extra\n",
            // An empty field is a fact the caller did not state.
            "@+text/calendar;;out;org.kde.korganizer.desktop\n",
            "@+;Calendar;out;org.kde.korganizer.desktop\n",
            "@+text/calendar;Calendar;out;\n",
            // A row field outside its two words.
            "@+text/calendar;Calendar;side;org.kde.korganizer.desktop\n",
        ];
        for sheet in shape {
            assert_eq!(
                launch_plan("Calendar", Availability::Enabled, sheet)
                    .expect_err("a malformed clause is not a fact"),
                PlanError::CapabilityShape { line: 1 },
                "{sheet:?}"
            );
        }
        // The marker is checked before the shape, because `@id` states nothing
        // about presence at all.
        assert_eq!(
            launch_plan(
                "Calendar",
                Availability::Enabled,
                "@text/calendar;Calendar;out;x\n"
            )
            .expect_err("no marker"),
            PlanError::UnknownMarker {
                line: 1,
                marker: 't'
            }
        );
        // An over-long category list is refused rather than copied.
        let long = format!(
            "@+text/calendar;{};out;org.kde.korganizer.desktop\n",
            "C".repeat(MAX_CAPABILITY_FIELD_BYTES + 1)
        );
        assert_eq!(
            launch_plan("Calendar", Availability::Enabled, &long).expect_err("bounded field"),
            PlanError::CapabilityFieldTooLong { line: 1 }
        );
    }

    #[test]
    fn one_id_cannot_be_stated_twice_on_either_channel() {
        let sheet = format!(
            "{}{}",
            clause('+', "Calendar", "org.kde.korganizer.desktop"),
            clause('-', "Calendar", "org.kde.korganizer.desktop")
        );
        assert_eq!(
            launch_plan("Calendar", Availability::Enabled, &sheet).expect_err("one id, one fact"),
            PlanError::DuplicateId { line: 2 }
        );
    }

    #[test]
    fn a_disabled_launcher_never_reads_a_capability() {
        // Opt-in outranks the database on both channels: the answer cannot
        // depend on which kind of entry happens to be installed.
        let sheet = clause('+', "Calendar", "org.kde.korganizer.desktop");
        let plan = launch_plan("Calendar", Availability::Disabled, &sheet).expect("well formed");
        assert_eq!(plan.refusal(), Refusal::Disabled);
        assert_eq!(plan.desktop_id(), None);
    }

    /// The capability worlds a label can be handed.
    ///
    /// The empty world for every label; for a label that declares a capability,
    /// one entry that is a destination, one that is the wrong kind, one that
    /// declares nothing, one the session hides, and two two-entry worlds that
    /// pin offer order.
    fn capability_worlds(label: &str) -> Vec<Vec<(char, &'static str, &'static str)>> {
        let mut worlds = vec![Vec::new()];
        if capability(label).is_none() {
            return worlds;
        }
        for sign in ['+', '-'] {
            for categories in ["Calendar", "Network,Email", "-"] {
                worlds.push(vec![(sign, categories, "org.kde.korganizer.desktop")]);
            }
        }
        worlds.push(vec![
            ('+', "Network,Email", "thunderbird.desktop"),
            ('+', "Calendar", "org.kde.korganizer.desktop"),
        ]);
        worlds.push(vec![
            ('+', "Calendar", "org.kde.korganizer.desktop"),
            ('-', "Calendar", "org.kde.kalendar.desktop"),
        ]);
        worlds
    }

    #[test]
    fn every_world_plans_the_way_decide_decides() {
        // The sheet is only a second spelling of the closure the fold takes,
        // on both channels. Enumerating every world over every row - and every
        // capability world a label can be handed - is what makes that claim
        // exhaustive rather than one example per arm.
        let mut worlds_checked = 0;
        for (label, ids) in CANDIDATE_IDS {
            let row_worlds = KINDS.len().pow(ids.len() as u32);
            for world in capability_worlds(label) {
                for mut encoded in 0..row_worlds {
                    let mut kinds = Vec::with_capacity(ids.len());
                    for _ in ids {
                        kinds.push(KINDS[encoded % KINDS.len()]);
                        encoded /= KINDS.len();
                    }
                    let mut sheet = String::new();
                    for (id, kind) in ids.iter().zip(&kinds) {
                        match kind {
                            Some(PresenceKind::Visible) => sheet.push('+'),
                            Some(PresenceKind::Hidden) => sheet.push('-'),
                            None => continue,
                        }
                        sheet.push_str(id);
                        sheet.push('\n');
                    }
                    for (sign, categories, id) in &world {
                        sheet.push_str(&clause(*sign, categories, id));
                    }
                    let plan = launch_plan(label, Availability::Enabled, &sheet)
                        .unwrap_or_else(|err| panic!("{label}: {sheet:?} was refused: {err}"));

                    let facts: Vec<CapabilityFact<'_>> = world
                        .iter()
                        .map(|(sign, categories, id)| CapabilityFact {
                            id,
                            mime: "text/calendar",
                            categories,
                            in_row: false,
                            presence: if *sign == '+' {
                                Presence::Visible
                            } else {
                                Presence::Hidden
                            },
                        })
                        .collect();
                    let decision = decide_with_capabilities(
                        label,
                        Availability::Enabled,
                        |probe| {
                            let index = ids
                                .iter()
                                .position(|candidate| *candidate == probe)
                                .unwrap_or_else(|| {
                                    panic!("{label} asked about undeclared id {probe}")
                                });
                            match kinds[index] {
                                Some(kind) => kind.presence(),
                                None => Presence::Absent,
                            }
                        },
                        &facts,
                    );
                    assert_eq!(
                        plan.refusal(),
                        decision.refusal,
                        "{label}: {kinds:?} {world:?}"
                    );
                    assert_eq!(
                        plan.desktop_id(),
                        decision.desktop_id,
                        "{label}: {kinds:?} {world:?}"
                    );
                    assert_eq!(plan.token(), token(decision.refusal));
                    assert_eq!(plan.sentence(), launch_sentence(label, decision.refusal));
                    worlds_checked += 1;
                }
            }
        }
        // The count is asserted so a loop that stops enumerating is red, not a
        // smaller corpus: 3,546 row worlds plus 72 more once Calendar carries
        // the nine capability shapes.
        assert_eq!(worlds_checked, 3618);
    }

    #[test]
    fn the_hidden_sentence_is_the_one_python_and_qml_show() {
        // Both surfaces already render this fact. Rust is allowed to own the
        // rule only while the three spellings agree; this is the parity half of
        // the migration, executed rather than restated.
        let python = repo_text("canopy_features/dock/dock_activation_outcome.py");
        let qml = repo_text("prototype/classic/LauncherOverlay.qml");
        let sentence = launch_sentence("Photos", Refusal::HiddenEntry);

        assert!(
            python.contains("facts.tile + \" is present but hidden from this session\""),
            "the Python dock outcome no longer renders the hidden fact Rust owns"
        );
        assert!(
            python.contains("\"hidden\","),
            "the Python reason vocabulary no longer names 'hidden'"
        );
        assert!(
            python.contains("if self.hidden and not self.installed:"),
            "the Python table no longer rejects a hidden entry that is not present"
        );
        assert!(
            qml.contains("name + \" is present but hidden from this session\""),
            "the launcher overlay no longer renders the hidden fact Rust owns"
        );
        assert!(
            qml.contains("\"Present but hidden from this session\""),
            "the spoken form of the hidden fact moved without the Rust contract"
        );
        assert_eq!(sentence, "Photos is present but hidden from this session");
    }
}
