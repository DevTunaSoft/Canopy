//! A validated launch plan: the one answer a click may act on.
//!
//! [`crate::decide::decide`] answers *whether* a label may start and which id
//! it would start. This module adds the two values a caller must not recompute
//! (the stable [`token`] and the rendered [`sentence`](LaunchPlan::sentence))
//! and takes every presence fact through **one channel**: a sheet whose lines
//! are each `+<desktop-id>` (the session shows the entry) or `-<desktop-id>`
//! (the entry resolves but the session hides it).
//!
//! The two-list C face (`installed`, `hidden`) made one particular defect
//! possible: a signature can declare a `hidden` parameter and pass `NULL` for
//! it, so a program that is present but hidden answers `not-installed`. There
//! is no second parameter here to omit - an entry is visible, hidden, or not in
//! the sheet at all - and a line that tries to say both is a duplicate, which
//! [`PlanError::DuplicateId`] refuses. The plan is stricter than the old
//! decision entry on purpose: a caller that wants the historical "visibility
//! wins" fold still has `canopy_launch_decide_with_hidden`; a caller building a
//! plan must state one fact per id.
//!
//! Everything here is pure. No GIO, no filesystem, no environment and no
//! clock: the caller supplies the presence sheet, and the answer is a value.

use std::fmt;

use crate::allowlist::candidates;
use crate::decide::{decide, Availability, Decision, Presence};
use crate::refusal::{launch_sentence, token, Refusal};

/// Longest dock label a plan accepts, in bytes.
///
/// The label is copied into the refusal sentence, so an unbounded label would
/// size an unbounded `format!` at the C boundary. The eight table labels are
/// far shorter; a longer label cannot name a tile.
pub const MAX_LABEL_BYTES: usize = 64;

/// Most presence lines one sheet may carry.
///
/// The widest table row has seven ids, so a plan needs at most seven facts.
/// The cap is generous, fixed, and refuses a sheet rather than growing with a
/// caller's input.
pub const MAX_PRESENCE_LINES: usize = 64;

/// Longest desktop id accepted in a presence line, in bytes.
pub const MAX_ID_BYTES: usize = 255;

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
    desktop_id: Option<&'static str>,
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

    /// The first allowlisted id the sheet marks visible, in table order.
    #[must_use]
    pub fn desktop_id(&self) -> Option<&'static str> {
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
    pub fn decision(&self) -> Decision {
        Decision {
            refusal: self.refusal,
            desktop_id: self.desktop_id,
        }
    }
}

/// Parse one presence sheet against `label`'s table row.
///
/// Blank lines are ignored; every other line must be `+<id>` or `-<id>`, the
/// id must belong to the label's closed row, and no id may appear twice.
#[must_use = "a rejected sheet is a refusal, not an empty presence set"]
pub fn parse_presence<'a>(label: &str, sheet: &'a str) -> Result<Vec<PresenceLine<'a>>, PlanError> {
    let row = candidates(label);
    let mut lines = Vec::new();
    for (index, raw) in sheet.lines().enumerate() {
        let line = index + 1;
        let text = raw.trim();
        if text.is_empty() {
            continue;
        }
        if lines.len() == MAX_PRESENCE_LINES {
            return Err(PlanError::TooManyPresenceLines);
        }
        let mut chars = text.chars();
        // `text` is non-empty, so this iterator yields one character.
        let marker = chars.next().unwrap_or('\0');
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
        if lines.iter().any(|seen: &PresenceLine<'_>| seen.id == id) {
            return Err(PlanError::DuplicateId { line });
        }
        lines.push(PresenceLine { id, kind });
    }
    Ok(lines)
}

/// Build the one answer a click may act on, from a single presence sheet.
///
/// No product caller yet. This is the migration target for
/// `SystemAppLauncher::refusalFor()`, and it cannot take that job while
/// [`parse_presence`] rejects an id outside the label's closed row
/// ([`PlanError::IdOutsideRow`]): `refusalFor` also admits capability entries
/// found through the MIME registry, which have no row. The fake-GIO subject PR
/// that widens the sheet to capability ids is its product caller;
/// `prototype/classic/tests/RustLaunchProbe.cpp` is its only caller until then
/// (`tests/export_callers.rs` pins that classification).
///
/// The decision itself is [`decide`]: this function only turns validated facts
/// into its closure and wraps the result with the token and sentence it earns.
/// A label the table does not name with an empty sheet answers
/// [`Refusal::NotInstalled`], exactly as the old entry does; a label the table
/// does not name with any presence line is [`PlanError::IdOutsideRow`], because
/// no such id could belong to a row that does not exist.
pub fn launch_plan<'a>(
    label: &'a str,
    availability: Availability,
    sheet: &'a str,
) -> Result<LaunchPlan<'a>, PlanError> {
    if label.len() > MAX_LABEL_BYTES {
        return Err(PlanError::LabelTooLong);
    }
    let lines = parse_presence(label, sheet)?;
    let decision = decide(label, availability, |probe| {
        lines
            .iter()
            .find(|line| line.id == probe)
            .map_or(Presence::Absent, |line| line.kind.presence())
    });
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

    #[test]
    fn every_presence_world_plans_the_way_decide_decides() {
        // The sheet is only a second spelling of the closure `decide()` takes.
        // Enumerating every world over every row is what makes that claim
        // exhaustive rather than one example per arm.
        for (label, ids) in CANDIDATE_IDS {
            let worlds = KINDS.len().pow(ids.len() as u32);
            for mut encoded in 0..worlds {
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
                let plan = launch_plan(label, Availability::Enabled, &sheet)
                    .unwrap_or_else(|err| panic!("{label}: {sheet:?} was refused: {err}"));

                let decision = decide(label, Availability::Enabled, |probe| {
                    let index = ids
                        .iter()
                        .position(|candidate| *candidate == probe)
                        .unwrap_or_else(|| panic!("{label} asked about undeclared id {probe}"));
                    match kinds[index] {
                        Some(kind) => kind.presence(),
                        None => Presence::Absent,
                    }
                });
                assert_eq!(plan.refusal(), decision.refusal, "{label}: {kinds:?}");
                assert_eq!(plan.desktop_id(), decision.desktop_id, "{label}: {kinds:?}");
                assert_eq!(plan.token(), token(decision.refusal));
                assert_eq!(plan.sentence(), launch_sentence(label, decision.refusal));
            }
        }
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
