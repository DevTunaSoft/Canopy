//! Properties of the presence fold, stated over the whole table rather than
//! over one example per arm.
//!
//! `decision_matrix.rs` pins the cases the compiled launcher's own tests assert;
//! `parity.rs` pins this crate to the C++ literal. Neither states what has to be
//! true for *every* declared entry under *every* combination of the three
//! presence kinds, which is the gap a mapping change slips through: folding
//! `Hidden` into `Absent` leaves every existing example that names a hidden
//! `Browser` correct as long as no case exercises a hidden entry alone.
//!
//! The three kinds below are the whole vocabulary. `Presence` is a plain enum
//! with no `#[non_exhaustive]`, so a fourth variant stops [`KINDS`] compiling
//! instead of leaving a kind silently untested.
//!
//! The decision is a pure fold over a closure, so a "machine" here is just a
//! function from id to kind and every world is enumerable. The exhaustive test
//! enumerates them; the others name the invariant each failure would violate.

use canopy_launch::{
    decide, launch_sentence, token, Availability, Decision, Presence, Refusal, CANDIDATE_IDS,
};

/// Every presence kind, named once so each test iterates the same list.
const KINDS: [Presence; 3] = [Presence::Absent, Presence::Hidden, Presence::Visible];

/// The name a failure message uses for `kind`, matching the C face's tokens.
fn kind_name(kind: Presence) -> &'static str {
    match kind {
        Presence::Absent => "absent",
        Presence::Hidden => "hidden",
        Presence::Visible => "present",
    }
}

/// The decision when exactly `id` has `kind` and every other entry is absent.
fn one<'a>(label: &str, id: &'a str, kind: Presence) -> Decision<'a> {
    decide(label, Availability::Enabled, |probe| {
        if probe == id {
            kind
        } else {
            Presence::Absent
        }
    })
}

/// The refusal a single entry in `kind` must earn, written as the spec.
fn refusal_for(kind: Presence) -> Refusal {
    match kind {
        Presence::Absent => Refusal::NotInstalled,
        Presence::Hidden => Refusal::HiddenEntry,
        Presence::Visible => Refusal::None,
    }
}

#[test]
fn every_declared_entry_reports_exactly_the_kind_it_was_given() {
    for (label, ids) in CANDIDATE_IDS {
        for &id in ids {
            for kind in KINDS {
                let decision = one(label, id, kind);
                assert_eq!(
                    decision.refusal,
                    refusal_for(kind),
                    "{label}'s {id} was given as {} and must answer as {}, not {:?}",
                    kind_name(kind),
                    kind_name(kind),
                    decision.refusal
                );
                let expected_id = if kind == Presence::Visible {
                    Some(id)
                } else {
                    None
                };
                assert_eq!(
                    decision.desktop_id,
                    expected_id,
                    "{label}'s {id} as {} must {} an id",
                    kind_name(kind),
                    if kind == Presence::Visible {
                        "report"
                    } else {
                        "not report"
                    }
                );
                assert_eq!(decision.may_launch(), kind == Presence::Visible);
            }
        }
    }
}

#[test]
fn no_two_presence_kinds_share_an_answer() {
    // A token is the answer's stable name, so two kinds sharing one is exactly
    // the failure the hidden arm was added to stop: "present but hidden" being
    // answered with "not installed".
    for (label, _) in CANDIDATE_IDS {
        let answers: Vec<&str> = KINDS
            .iter()
            .map(|kind| token(decide(label, Availability::Enabled, |_| *kind).refusal))
            .collect();
        for (i, left) in answers.iter().enumerate() {
            for (j, right) in answers.iter().enumerate().skip(i + 1) {
                assert_ne!(
                    left,
                    right,
                    "{label}: {} and {} both answer {left:?}",
                    kind_name(KINDS[i]),
                    kind_name(KINDS[j])
                );
            }
        }

        // The same, in the wording a card would show: a hidden entry must not
        // borrow the absence sentence.
        let hidden = decide(label, Availability::Enabled, |_| Presence::Hidden);
        let absent = decide(label, Availability::Enabled, |_| Presence::Absent);
        assert_ne!(
            launch_sentence(label, hidden.refusal),
            launch_sentence(label, absent.refusal),
            "{label} would describe a hidden entry as missing"
        );
    }
}

#[test]
fn an_absent_entry_is_never_reported_present() {
    for (label, ids) in CANDIDATE_IDS {
        // The empty machine: no id resolves anywhere.
        let none = decide(label, Availability::Enabled, |_| Presence::Absent);
        assert_eq!(
            none.refusal,
            Refusal::NotInstalled,
            "{label} claimed something on a machine with no entries"
        );
        assert_eq!(none.desktop_id, None);
        assert!(!none.may_launch());
        assert_ne!(token(none.refusal), "available");

        // Exactly one entry present at a time: the answer is that id, never a
        // neighbour the machine reported absent.
        for &id in ids {
            let decision = one(label, id, Presence::Visible);
            assert_eq!(
                decision.desktop_id,
                Some(id),
                "{label}: {id} alone is present, so nothing else may be named"
            );
            assert_eq!(decision.refusal, Refusal::None);
        }
    }
}

#[test]
fn a_hidden_entry_does_not_mask_a_later_present_entry() {
    // The fold looks at every id in table order: a hidden first choice is not a
    // stop sign, it is a fact recorded for the case where nothing is visible.
    for (label, ids) in CANDIDATE_IDS {
        for later in 1..ids.len() {
            let hidden = ids[0];
            let visible = ids[later];
            let decision = decide(label, Availability::Enabled, |probe| {
                if probe == hidden {
                    Presence::Hidden
                } else if probe == visible {
                    Presence::Visible
                } else {
                    Presence::Absent
                }
            });
            assert_eq!(
                decision.refusal,
                Refusal::None,
                "{label}: {visible} is present after hidden {hidden} and must still launch"
            );
            assert_eq!(decision.desktop_id, Some(visible));
        }
    }
}

#[test]
fn every_presence_assignment_decides_the_way_the_order_says() {
    // The exhaustive model: every combination of the three kinds over a row,
    // checked against the order the crate documents. This is what makes a
    // mapping change impossible to hide with examples - it is every example.
    for (label, ids) in CANDIDATE_IDS {
        let worlds = KINDS.len().pow(ids.len() as u32);
        assert!(worlds <= 3usize.pow(7), "the widest row is seven ids");

        for mut encoded in 0..worlds {
            let mut kinds = Vec::with_capacity(ids.len());
            for _ in ids {
                kinds.push(KINDS[encoded % KINDS.len()]);
                encoded /= KINDS.len();
            }

            let decision = decide(label, Availability::Enabled, |probe| {
                let index = ids
                    .iter()
                    .position(|candidate| *candidate == probe)
                    .unwrap_or_else(|| panic!("{label} asked about undeclared id {probe}"));
                kinds[index]
            });

            let first_visible = kinds.iter().position(|kind| *kind == Presence::Visible);
            let expected_id = first_visible.map(|index| ids[index]);
            let expected = if expected_id.is_some() {
                Refusal::None
            } else if kinds.contains(&Presence::Hidden) {
                Refusal::HiddenEntry
            } else {
                Refusal::NotInstalled
            };

            assert_eq!(
                decision.refusal, expected,
                "{label} with {kinds:?} answered {:?}, the order says {expected:?}",
                decision.refusal
            );
            assert_eq!(
                decision.desktop_id, expected_id,
                "{label} with {kinds:?} named {:?}, the order says {expected_id:?}",
                decision.desktop_id
            );
        }
    }
}
