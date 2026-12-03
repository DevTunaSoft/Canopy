//! The Python running-indicator tests, replayed against the Rust port.
//!
//! Every test in `tests/test_c100_dock_running_indicators.py` has a counterpart
//! here, plus the differential matrix: 3,000 generated event batches whose
//! expected snapshots were produced by running
//! `canopy_features/dock/dock_running_indicators.py` itself.

mod support;

use canopy_contracts::running_indicators::{
    apply_event, apply_events, has_indicator, indicator_ids, running_pid_count, AppEvent,
    AppExited, AppStarted, IndicatorError, IndicatorState, MAX_APPS, MAX_EVENTS, MAX_ID_LENGTH,
    MAX_PID, MAX_PIDS_PER_APP,
};

fn started(sequence: i64, app_id: &str, pid: i64) -> AppEvent {
    AppEvent::Started(AppStarted::new(sequence, app_id, pid).expect("valid start"))
}

fn exited(sequence: i64, app_id: &str, pid: i64) -> AppEvent {
    AppEvent::Exited(AppExited::new(sequence, app_id, pid).expect("valid exit"))
}

fn app(state: &IndicatorState, sequence: i64, app_id: &str, pid: i64) -> IndicatorState {
    apply_event(state, &started(sequence, app_id, pid)).expect("event applies")
}

#[test]
fn empty_state_has_no_indicators() {
    let state = IndicatorState::empty();
    assert_eq!(state.sequence(), -1);
    assert!(indicator_ids(&state).is_empty());
    assert!(!has_indicator(&state, "nemo"));
    assert_eq!(running_pid_count(&state, "nemo"), 0);
}

#[test]
fn start_creates_indicator_and_exit_removes_it() {
    let state = app(&IndicatorState::empty(), 0, "nemo", 101);
    assert_eq!(indicator_ids(&state), vec!["nemo"]);
    assert!(has_indicator(&state, "nemo"));
    let state = apply_event(&state, &exited(1, "nemo", 101)).expect("event applies");
    assert!(indicator_ids(&state).is_empty());
}

#[test]
fn multiple_processes_keep_indicator_until_last_exit() {
    let state = apply_events(
        &IndicatorState::empty(),
        &[started(0, "firefox", 200), started(1, "firefox", 201)],
    )
    .expect("batch applies");
    assert_eq!(running_pid_count(&state, "firefox"), 2);
    let state = apply_event(&state, &exited(2, "firefox", 200)).expect("event applies");
    assert!(has_indicator(&state, "firefox"));
    let state = apply_event(&state, &exited(3, "firefox", 201)).expect("event applies");
    assert!(!has_indicator(&state, "firefox"));
}

#[test]
fn out_of_order_events_are_ignored() {
    let state = app(&IndicatorState::empty(), 5, "nemo", 101);
    let earlier = apply_event(&state, &exited(4, "nemo", 101)).expect("event applies");
    assert_eq!(earlier, state);
    assert!(has_indicator(&state, "nemo"));
}

#[test]
fn duplicate_sequence_and_start_are_idempotent() {
    let state = app(&IndicatorState::empty(), 3, "nemo", 101);
    let duplicate = apply_event(&state, &started(3, "nemo", 101)).expect("event applies");
    assert_eq!(duplicate, state);
    let repeated = apply_event(&state, &started(4, "nemo", 101)).expect("event applies");
    assert_eq!(repeated.sequence(), 4);
    assert_eq!(running_pid_count(&repeated, "nemo"), 1);
}

#[test]
fn pid_reuse_transfers_ownership() {
    let state = apply_events(
        &IndicatorState::empty(),
        &[started(0, "nemo", 777), started(1, "terminal", 777)],
    )
    .expect("batch applies");
    assert_eq!(indicator_ids(&state), vec!["terminal"]);
    assert_eq!(running_pid_count(&state, "nemo"), 0);
}

#[test]
fn stale_exit_cannot_clear_new_pid_owner() {
    let state = apply_events(
        &IndicatorState::empty(),
        &[
            started(0, "nemo", 777),
            started(1, "terminal", 777),
            exited(2, "nemo", 777),
        ],
    )
    .expect("batch applies");
    assert_eq!(indicator_ids(&state), vec!["terminal"]);
    assert_eq!(state.sequence(), 2);
}

#[test]
fn unknown_owner_exit_is_ignored_but_advances_sequence() {
    let state = apply_events(
        &IndicatorState::empty(),
        &[started(0, "nemo", 101), exited(1, "terminal", 101)],
    )
    .expect("batch applies");
    assert_eq!(indicator_ids(&state), vec!["nemo"]);
    assert_eq!(state.sequence(), 1);
}

#[test]
fn indicator_ids_are_sorted_and_unique() {
    let state = apply_events(
        &IndicatorState::empty(),
        &[
            started(0, "terminal", 2),
            started(1, "nemo", 1),
            started(2, "terminal", 3),
        ],
    )
    .expect("batch applies");
    assert_eq!(indicator_ids(&state), vec!["nemo", "terminal"]);
}

#[test]
fn per_app_pid_cap_is_bounded() {
    let events: Vec<AppEvent> = (0..MAX_PIDS_PER_APP + 2)
        .map(|index| started(index as i64, "nemo", 100 + index as i64))
        .collect();
    let state = apply_events(&IndicatorState::empty(), &events).expect("batch applies");
    assert_eq!(running_pid_count(&state, "nemo"), MAX_PIDS_PER_APP);
    assert_eq!(state.sequence(), events.last().expect("events").sequence());
}

#[test]
fn app_cap_is_bounded() {
    let events: Vec<AppEvent> = (0..MAX_APPS + 4)
        .map(|index| started(index as i64, &format!("app-{index}"), 1000 + index as i64))
        .collect();
    let state = apply_events(&IndicatorState::empty(), &events).expect("batch applies");
    assert_eq!(indicator_ids(&state).len(), MAX_APPS);
}

#[test]
fn state_is_immutable() {
    let state = app(&IndicatorState::empty(), 0, "nemo", 101);
    let next = app(&state, 1, "nemo", 101);
    assert_eq!(state.sequence(), 0);
    assert_eq!(next.sequence(), 1);
}

#[test]
fn event_validation_is_bounded() {
    // The reference accepts `AppStarted(-1, "", 0)` and refuses it inside
    // `apply_event`; the port refuses it when the event is built, so the same
    // inputs never reach the state machine.
    assert_eq!(
        AppStarted::new(-1, "nemo", 101),
        Err(IndicatorError::NegativeSequence)
    );
    assert_eq!(
        AppStarted::new(0, "", 101),
        Err(IndicatorError::InvalidAppId)
    );
    assert_eq!(
        AppStarted::new(0, &"x".repeat(MAX_ID_LENGTH + 1), 101),
        Err(IndicatorError::InvalidAppId)
    );
    assert_eq!(
        AppStarted::new(0, "nemo", 0),
        Err(IndicatorError::InvalidPid)
    );
    assert_eq!(
        AppStarted::new(0, "nemo", MAX_PID + 1),
        Err(IndicatorError::InvalidPid)
    );
    assert_eq!(
        AppExited::new(0, "nemo", -3),
        Err(IndicatorError::InvalidPid)
    );
    assert!(AppStarted::new(0, "nemo", MAX_PID).is_ok());
    // `AppStarted(True, ...)` and `apply_event(state, object())` have no Rust
    // counterpart: the sequence is an `i64` and the argument is an `AppEvent`.
}

#[test]
fn batches_are_bounded() {
    let events = vec![started(0, "nemo", 101); MAX_EVENTS + 1];
    assert_eq!(
        apply_events(&IndicatorState::empty(), &events),
        Err(IndicatorError::TooManyEvents(MAX_EVENTS + 1))
    );
    // `"not-a-batch"` cannot be passed: the argument is `&[AppEvent]`.
}

#[test]
fn duplicate_owner_pids_are_rejected() {
    for owners in [
        vec![(101, "nemo".to_owned()), (101, "nemo".to_owned())],
        vec![(101, "nemo".to_owned()), (101, "mail".to_owned())],
        vec![
            (101, "nemo".to_owned()),
            (101, "nemo".to_owned()),
            (101, "nemo".to_owned()),
        ],
    ] {
        assert_eq!(
            IndicatorState::new(7, owners.clone()),
            Err(IndicatorError::DuplicateOwnerPid),
            "{owners:?} must be refused"
        );
    }
    // `dataclasses.replace(state, owners=(...))` re-runs `__post_init__`; the
    // Rust equivalent is rebuilding through the validating constructor.
    let state = app(&IndicatorState::empty(), 0, "nemo", 101);
    assert_eq!(
        IndicatorState::new(
            state.sequence(),
            vec![(101, "nemo".into()), (101, "nemo".into())]
        ),
        Err(IndicatorError::DuplicateOwnerPid)
    );
}

#[test]
fn absent_pid_is_not_a_duplicate() {
    let state = IndicatorState::new(7, vec![(101, "nemo".into()), (102, "mail".into())])
        .expect("unique pids");
    assert_eq!(running_pid_count(&state, "nemo"), 1);
}

#[test]
fn distinct_pids_same_app_still_approved_by_count() {
    let state = apply_events(
        &IndicatorState::empty(),
        &[started(0, "nemo", 101), started(1, "nemo", 102)],
    )
    .expect("batch applies");
    assert_eq!(running_pid_count(&state, "nemo"), 2);
}

#[test]
fn corrupt_snapshots_cannot_be_built() {
    // The reference has to re-check `owners` in every public reader because a
    // caller can `object.__setattr__` a duplicate in. The port's fields are
    // private and `owners` is typed, so the invariant holds by construction and
    // there is nothing for a reader to re-check.
    let state = app(&IndicatorState::empty(), 0, "nemo", 101);
    assert_eq!(state.owners(), &[(101, "nemo".to_owned())]);
    assert_eq!(indicator_ids(&state), vec!["nemo"]);
    assert!(has_indicator(&state, "nemo"));
    assert_eq!(running_pid_count(&state, "nemo"), 1);
}

// --------------------------------------------------------------------------
// Differential matrix
// --------------------------------------------------------------------------

#[test]
fn differential_matrix_matches_the_python_reference() {
    const FIXTURE: &str = include_str!("vectors/running_indicators_differential.tsv");
    let rows = support::rows(FIXTURE);
    assert_eq!(rows.len(), 3000, "the matrix is pinned at 3,000 rows");

    let mut compared = 0usize;
    for (line_number, line) in rows.iter().enumerate() {
        let fields = support::fields(line);
        assert_eq!(fields.len(), 7, "row {line_number} has 7 fields");
        let owners = support::parse_owners(fields[1]);
        let state = IndicatorState::new(fields[0].parse().expect("sequence"), owners)
            .unwrap_or_else(|error| panic!("row {line_number}: state refused: {error}"));
        let events = support::parse_events(fields[2]);
        let result = apply_events(&state, &events)
            .unwrap_or_else(|error| panic!("row {line_number}: batch refused: {error}"));

        assert_eq!(
            result.sequence().to_string(),
            fields[3],
            "row {line_number}: sequence diverged"
        );
        assert_eq!(
            result.owners(),
            support::parse_owners(fields[4]).as_slice(),
            "row {line_number}: owners diverged: {} | {}",
            fields[1],
            fields[2]
        );
        let ids = indicator_ids(&result);
        let expected_ids = support::parse_ids(fields[5]);
        assert_eq!(
            ids.iter().map(|id| (*id).to_owned()).collect::<Vec<_>>(),
            expected_ids,
            "row {line_number}: indicator ids diverged"
        );
        if fields[6] != "-" {
            for pair in fields[6].split(',') {
                let (app_id, count) = pair.split_once('=').expect("app=count");
                assert_eq!(
                    running_pid_count(&result, app_id).to_string(),
                    count,
                    "row {line_number}: count for {app_id} diverged"
                );
            }
        }
        compared += 1;
    }
    assert_eq!(compared, 3000);
}
