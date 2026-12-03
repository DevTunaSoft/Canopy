//! The Python pinned-item tests, replayed against the Rust port.
//!
//! Every test in `tests/test_c100_dock_pinned_items.py` has a counterpart here,
//! plus the differential matrix: 3,000 generated operation batches whose
//! expected pin orders were produced by running
//! `canopy_features/dock/dock_pinned_items.py` itself.

mod support;

use canopy_contracts::pinned_items::{
    add, apply_operations, contains, index_of, is_valid_app_id, move_to, remove, PinError,
    PinOperation, PinnedItems, MAX_ID_LENGTH, MAX_OPERATIONS, MAX_PINS,
};

fn ids(values: &[&str]) -> Vec<String> {
    values.iter().map(|value| (*value).to_owned()).collect()
}

fn items(state: &PinnedItems) -> Vec<String> {
    state.items().to_vec()
}

#[test]
fn empty_and_append() {
    let mut state = PinnedItems::empty();
    assert!(state.items().is_empty());
    state = add(&state, "nemo").expect("valid id");
    state = add(&state, "terminal").expect("valid id");
    assert_eq!(items(&state), ids(&["nemo", "terminal"]));
    assert_eq!(index_of(&state, "terminal"), Ok(1));
    assert_eq!(contains(&state, "nemo"), Ok(true));
}

#[test]
fn duplicate_add_is_idempotent() {
    let state = add(&PinnedItems::empty(), "nemo").expect("valid id");
    let again = add(&state, "nemo").expect("valid id");
    assert_eq!(again, state);
    assert_eq!(again.items().iter().filter(|id| *id == "nemo").count(), 1);
}

#[test]
fn duplicate_ids_are_rejected_at_construction() {
    for values in [&["nemo", "nemo"][..], &["a", "b", "a"][..]] {
        assert_eq!(
            PinnedItems::new(ids(values)),
            Err(PinError::DuplicateAppId),
            "{values:?} must be refused"
        );
    }
}

#[test]
fn replace_cannot_reintroduce_duplicate_ids() {
    let state = add(&PinnedItems::empty(), "nemo").expect("valid id");
    // `dataclasses.replace(state, items=(...))` re-runs `__post_init__`; the
    // Rust equivalent is rebuilding through the validating constructor.
    assert_eq!(
        PinnedItems::new(ids(&["nemo", "nemo"])),
        Err(PinError::DuplicateAppId)
    );
    assert_eq!(items(&state), ids(&["nemo"]));
}

#[test]
fn valid_pinned_state_still_constructs() {
    let state = PinnedItems::new(ids(&["nemo", "terminal"])).expect("unique ids");
    assert_eq!(items(&state), ids(&["nemo", "terminal"]));
    assert_eq!(index_of(&state, "terminal"), Ok(1));
}

#[test]
fn remove_missing_id_is_idempotent() {
    let state = add(&PinnedItems::empty(), "nemo").expect("valid id");
    assert_eq!(remove(&state, "not-pinned"), Ok(state.clone()));
    assert!(remove(&state, "nemo").expect("valid id").items().is_empty());
}

#[test]
fn remove_preserves_remaining_order() {
    let state = apply_operations(
        &PinnedItems::empty(),
        &[
            PinOperation::Add { app_id: "a".into() },
            PinOperation::Add { app_id: "b".into() },
            PinOperation::Add { app_id: "c".into() },
        ],
    )
    .expect("valid batch");
    assert_eq!(items(&state), ids(&["a", "b", "c"]));
    assert_eq!(
        items(&remove(&state, "b").expect("valid id")),
        ids(&["a", "c"])
    );
}

#[test]
fn move_clamps_target_index() {
    let state = apply_operations(
        &PinnedItems::empty(),
        &[
            PinOperation::Add { app_id: "a".into() },
            PinOperation::Add { app_id: "b".into() },
            PinOperation::Add { app_id: "c".into() },
        ],
    )
    .expect("valid batch");
    assert_eq!(
        items(&move_to(&state, "a", 99).expect("valid id")),
        ids(&["b", "c", "a"])
    );
    assert_eq!(
        items(&move_to(&state, "c", -5).expect("valid id")),
        ids(&["c", "a", "b"])
    );
    assert_eq!(
        items(&move_to(&state, "a", 0).expect("valid id")),
        ids(&["a", "b", "c"])
    );
}

#[test]
fn move_missing_id_is_noop() {
    let state = add(&PinnedItems::empty(), "nemo").expect("valid id");
    assert_eq!(move_to(&state, "missing", 0), Ok(state.clone()));
}

#[test]
fn move_never_duplicates_an_id() {
    let state = apply_operations(
        &PinnedItems::empty(),
        &[
            PinOperation::Add { app_id: "a".into() },
            PinOperation::Add { app_id: "b".into() },
        ],
    )
    .expect("valid batch");
    let moved = move_to(&state, "a", 1).expect("valid id");
    assert_eq!(items(&moved), ids(&["b", "a"]));
    assert_eq!(moved.len(), 2);
}

#[test]
fn index_of_missing_id_is_minus_one() {
    assert_eq!(index_of(&PinnedItems::empty(), "nemo"), Ok(-1));
}

#[test]
fn pin_cap_is_bounded() {
    let operations: Vec<PinOperation> = (0..MAX_PINS + 5)
        .map(|index| PinOperation::Add {
            app_id: format!("app-{index}"),
        })
        .collect();
    let state = apply_operations(&PinnedItems::empty(), &operations).expect("valid batch");
    assert_eq!(state.len(), MAX_PINS);
}

#[test]
fn states_are_immutable() {
    let state = add(&PinnedItems::empty(), "nemo").expect("valid id");
    let extended = add(&state, "terminal").expect("valid id");
    // Adding returns a new value: the receiver cannot observe a mutation, which
    // is the Rust equivalent of `FrozenInstanceError` for this shape.
    assert_eq!(items(&state), ids(&["nemo"]));
    assert_eq!(items(&extended), ids(&["nemo", "terminal"]));
}

#[test]
fn invalid_identifiers_are_rejected() {
    let state = PinnedItems::empty();
    let long = "x".repeat(MAX_ID_LENGTH + 1);
    for app_id in ["", " x ", "x ", " x", "\u{1c}x", "\tx", long.as_str()] {
        assert!(matches!(add(&state, app_id), Err(PinError::InvalidAppId)));
        assert!(matches!(
            remove(&state, app_id),
            Err(PinError::InvalidAppId)
        ));
        assert!(matches!(
            contains(&state, app_id),
            Err(PinError::InvalidAppId)
        ));
        assert!(matches!(
            index_of(&state, app_id),
            Err(PinError::InvalidAppId)
        ));
    }
    // The reference also refuses a non-`str` id; a `&str` cannot be one.
    assert!(add(&state, "\u{4e2d}\u{6587}").is_ok());
    assert!(add(&state, &"x".repeat(MAX_ID_LENGTH)).is_ok());
    assert!(is_valid_app_id("app-1"));
}

#[test]
fn invalid_target_index_is_rejected() {
    let state = add(&PinnedItems::empty(), "nemo").expect("valid id");
    // A `bool`, a `float` and a `str` index have no `i64` representation; the
    // reference refuses them, and here the call does not type-check. Negative
    // integers are accepted and clamp, exactly as in the reference.
    assert_eq!(
        items(&move_to(&state, "nemo", -1).expect("valid")),
        ids(&["nemo"])
    );
    assert_eq!(
        items(&move_to(&state, "nemo", i64::MIN).expect("valid")),
        ids(&["nemo"])
    );
    assert_eq!(
        items(&move_to(&state, "nemo", i64::MAX).expect("valid")),
        ids(&["nemo"])
    );
}

#[test]
fn operation_batches_are_bounded_and_validated() {
    let batch = vec![PinOperation::Add { app_id: "x".into() }; MAX_OPERATIONS + 1];
    assert_eq!(
        apply_operations(&PinnedItems::empty(), &batch),
        Err(PinError::TooManyOperations(MAX_OPERATIONS + 1))
    );
    let at_bound = vec![PinOperation::Add { app_id: "x".into() }; MAX_OPERATIONS];
    assert!(apply_operations(&PinnedItems::empty(), &at_bound).is_ok());
    // `"not-a-batch"`, `[("bogus", "x")]`, `[None]` and `[("add",)]` are
    // unrepresentable: the batch is a slice of the three-variant enum.
}

#[test]
fn non_state_inputs_are_rejected() {
    // `pins.add([], "x")` has no Rust counterpart: every function takes
    // `&PinnedItems`, so a list cannot reach it.
    assert!(contains(&PinnedItems::empty(), "x").is_ok());
}

// --------------------------------------------------------------------------
// Differential matrix
// --------------------------------------------------------------------------

#[test]
fn differential_matrix_matches_the_python_reference() {
    const FIXTURE: &str = include_str!("vectors/pinned_items_differential.tsv");
    let rows = support::rows(FIXTURE);
    assert_eq!(rows.len(), 3000, "the matrix is pinned at 3,000 rows");

    let mut compared = 0usize;
    for (line_number, line) in rows.iter().enumerate() {
        let fields = support::fields(line);
        assert_eq!(fields.len(), 6, "row {line_number} has 6 fields");
        let initial = PinnedItems::new(support::parse_ids(fields[0]))
            .unwrap_or_else(|error| panic!("row {line_number}: initial state refused: {error}"));
        let operations = support::parse_pin_operations(fields[1]);
        let probe = support::unescape(fields[3]);
        match apply_operations(&initial, &operations) {
            Ok(result) => {
                assert_ne!(
                    fields[2], "ERR",
                    "row {line_number}: Rust accepted, Python refused"
                );
                assert_eq!(
                    items(&result),
                    support::parse_ids(&fields[2]["ok:".len()..]),
                    "row {line_number} diverged: {} | {}",
                    fields[0],
                    fields[1]
                );
                assert_eq!(
                    contains(&result, &probe).expect("probe is valid"),
                    fields[4] == "1",
                    "row {line_number}: contains diverged"
                );
                assert_eq!(
                    index_of(&result, &probe)
                        .expect("probe is valid")
                        .to_string(),
                    fields[5],
                    "row {line_number}: index_of diverged"
                );
                compared += 1;
            }
            Err(error) => {
                panic!("row {line_number}: Rust refused a Python-accepted batch: {error}")
            }
        }
    }
    assert_eq!(compared, 3000);
}
