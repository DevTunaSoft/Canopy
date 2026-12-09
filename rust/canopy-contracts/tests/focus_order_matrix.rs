//! The Python focus-order tests, replayed against the Rust port.
//!
//! Every test in `tests/test_c100_accessibility_focus_order_contract.py` has a
//! counterpart here, plus the differential matrix: 3,000 generated scenarios
//! whose expected traces were produced by running
//! `canopy_features/accessibility/focus_order_contract.py` itself. The matrix is
//! checked in, so CI proves parity without Python.

mod support;

use canopy_contracts::focus_order::{
    active_view, classic_focus_views, close_view, current_target, deterministic_trace, escape,
    focus_initial, focus_next, focus_previous, is_printable, open_view, set_base, step_focus,
    verify_focus_order, Command, FocusContractError, FocusSession, FocusTarget, FocusView,
    APPROVED_APPS, CONTRACT_VERSION, MAX_COMMANDS, MAX_NAME_LENGTH, MAX_STACK_DEPTH, MENU_NAMES,
};

fn target(name: &str) -> FocusTarget {
    FocusTarget::new(name).expect("name is printable")
}

fn three_ring(wraps: bool, modal: bool) -> FocusView {
    FocusView::new(
        "ring",
        vec![target("one"), target("two"), target("three")],
        Some("two"),
        wraps,
        modal,
    )
    .expect("ring is valid")
}

fn ring_session() -> FocusSession {
    let session = FocusSession::new(vec![three_ring(true, false)]).expect("views are valid");
    set_base(&session, "ring").expect("ring exists")
}

fn focus(session: &FocusSession) -> (String, String) {
    let (view, target) = current_target(session).expect("a target has focus");
    (view.to_owned(), target.to_owned())
}

#[test]
fn initial_target_and_forward_wrap() {
    let mut session = ring_session();
    assert_eq!(focus(&session), ("ring".into(), "two".into()));
    session = focus_next(&session).expect("step");
    assert_eq!(focus(&session), ("ring".into(), "three".into()));
    session = focus_next(&session).expect("step");
    assert_eq!(focus(&session), ("ring".into(), "one".into()));
    session = focus_next(&session).expect("step");
    assert_eq!(focus(&session), ("ring".into(), "two".into()));
}

#[test]
fn backward_wrap_from_initial() {
    let mut session = ring_session();
    session = focus_previous(&session).expect("step");
    assert_eq!(focus(&session), ("ring".into(), "one".into()));
    session = focus_previous(&session).expect("step");
    assert_eq!(focus(&session), ("ring".into(), "three".into()));
}

#[test]
fn missing_initial_defaults_to_first_enabled() {
    // initial = "two" is declared disabled: focus must not land on it.
    let view = FocusView::new(
        "ring",
        vec![target("one"), target("two").disabled(), target("three")],
        Some("two"),
        true,
        false,
    )
    .expect("ring is valid");
    let session = set_base(
        &FocusSession::new(vec![view]).expect("views are valid"),
        "ring",
    )
    .expect("ring exists");
    assert_eq!(focus(&session), ("ring".into(), "one".into()));
    let session = focus_next(&session).expect("step");
    // A disabled target is never focused; the ring closes over it.
    assert_eq!(focus(&session), ("ring".into(), "three".into()));
}

#[test]
fn non_wrapping_ring_clamps() {
    let session = set_base(
        &FocusSession::new(vec![three_ring(false, false)]).expect("views are valid"),
        "ring",
    )
    .expect("ring exists");
    let mut session = session;
    for _ in 0..6 {
        session = focus_next(&session).expect("step");
    }
    assert_eq!(focus(&session), ("ring".into(), "three".into()));
    for _ in 0..6 {
        session = focus_previous(&session).expect("step");
    }
    assert_eq!(focus(&session), ("ring".into(), "one".into()));
}

#[test]
fn empty_view_has_no_focus_and_is_stable() {
    let empty = FocusView::new("launcher_grid", Vec::new(), None, true, false)
        .expect("empty view is valid");
    let session = open_view(
        &FocusSession::new(vec![empty]).expect("views are valid"),
        "launcher_grid",
    )
    .expect("view exists");
    assert_eq!(current_target(&session), None);
    let stepped = focus_next(&session).expect("step");
    assert_eq!(current_target(&stepped), None);
    assert_eq!(stepped, session);
}

#[test]
fn transitions_do_not_mutate_their_input() {
    let session = ring_session();
    let before = session.clone();
    let _ = focus_next(&session).expect("step");
    assert_eq!(session, before);
    assert_eq!(focus(&session), ("ring".into(), "two".into()));
}

#[test]
fn modal_overlay_keeps_navigation_inside_itself() {
    let views = vec![
        three_ring(true, false),
        FocusView::new("overlay", vec![target("only")], Some("only"), true, true)
            .expect("overlay is valid"),
    ];
    let session =
        set_base(&FocusSession::new(views).expect("views are valid"), "ring").expect("ring exists");
    let mut session = open_view(&session, "overlay").expect("overlay exists");
    assert_eq!(active_view(&session).map(FocusView::name), Some("overlay"));
    for _ in 0..5 {
        session = focus_next(&session).expect("step");
        assert_eq!(focus(&session), ("overlay".into(), "only".into()));
    }
}

#[test]
fn set_base_is_refused_while_modal_open() {
    let views = vec![
        three_ring(true, false),
        FocusView::new("overlay", vec![target("only")], None, true, true)
            .expect("overlay is valid"),
    ];
    let session =
        set_base(&FocusSession::new(views).expect("views are valid"), "ring").expect("ring exists");
    let session = open_view(&session, "overlay").expect("overlay exists");
    assert_eq!(
        set_base(&session, "ring"),
        Err(FocusContractError::ModalBlocksBase)
    );
}

#[test]
fn escape_closes_overlay_and_restores_base_cursor() {
    let views = vec![
        three_ring(true, false),
        FocusView::new("overlay", vec![target("only")], Some("only"), true, true)
            .expect("overlay is valid"),
    ];
    let mut session = set_base(
        &FocusSession::new(views.clone()).expect("views are valid"),
        "ring",
    )
    .expect("ring exists");
    session = focus_next(&session).expect("step");
    assert_eq!(focus(&session), ("ring".into(), "three".into()));
    session = open_view(&session, "overlay").expect("overlay exists");
    assert_eq!(focus(&session), ("overlay".into(), "only".into()));
    session = escape(&session);
    assert_eq!(focus(&session), ("ring".into(), "three".into()));
    // Escape on an empty stack is a no-op, not an error.
    let empty = FocusSession::new(views).expect("views are valid");
    assert!(escape(&empty).stack().is_empty());
}

#[test]
fn unknown_view_is_refused() {
    let session = FocusSession::new(vec![three_ring(true, false)]).expect("views are valid");
    assert!(matches!(
        open_view(&session, "missing"),
        Err(FocusContractError::UnknownView(_))
    ));
    assert!(matches!(
        set_base(&session, "missing"),
        Err(FocusContractError::UnknownView(_))
    ));
}

#[test]
fn duplicate_targets_and_views_are_refused() {
    assert!(matches!(
        FocusView::new(
            "ring",
            vec![target("one"), target("one")],
            None,
            true,
            false
        ),
        Err(FocusContractError::DuplicateTarget(_))
    ));
    assert_eq!(
        FocusSession::new(vec![three_ring(true, false), three_ring(true, false)]),
        Err(FocusContractError::DuplicateView)
    );
}

#[test]
fn bad_shapes_are_refused() {
    assert_eq!(
        FocusView::new("  ", Vec::new(), None, true, false),
        Err(FocusContractError::EmptyName("view name"))
    );
    let session = FocusSession::new(vec![three_ring(true, false)]).expect("views are valid");
    assert_eq!(step_focus(&session, 0), Err(FocusContractError::ZeroDelta));
    // Stack depth is bounded: 16 pushes, the 17th is refused.
    let mut stacked = session;
    for _ in 0..MAX_STACK_DEPTH {
        stacked = open_view(&stacked, "ring").expect("push under the bound");
    }
    assert_eq!(
        open_view(&stacked, "ring"),
        Err(FocusContractError::StackTooDeep)
    );
}

#[test]
fn declared_rings_are_valid() {
    let views = classic_focus_views(&APPROVED_APPS).expect("declared rings are valid");
    assert_eq!(views.len(), MENU_NAMES.len() + 3);
    for view in &views {
        assert_eq!(verify_focus_order(view), Vec::<&'static str>::new());
    }
}

#[test]
fn launcher_and_menus_are_modal_traps() {
    let views = classic_focus_views(&APPROVED_APPS).expect("declared rings are valid");
    let launcher = views
        .iter()
        .find(|view| view.name() == "launcher")
        .expect("launcher exists");
    assert!(launcher.modal());
    assert_eq!(launcher.initial(), Some("canopyLauncherSearch"));
    for name in MENU_NAMES {
        let menu_name = format!("menu_{}", name.to_lowercase());
        let menu = views
            .iter()
            .find(|view| view.name() == menu_name)
            .expect("menu exists");
        assert!(menu.modal());
        assert_eq!(menu.initial(), Some(menu.targets()[0].name()));
    }
    let menu_bar = views
        .iter()
        .find(|view| view.name() == "menu_bar")
        .expect("menu bar exists");
    assert_eq!(menu_bar.initial(), Some("File menu"));
    let grid = views
        .iter()
        .find(|view| view.name() == "launcher_grid")
        .expect("grid exists");
    assert!(!grid.modal());
}

#[test]
fn empty_catalogue_models_no_matching_applications() {
    let views = classic_focus_views(&[]).expect("empty catalogue is valid");
    let grid = views
        .iter()
        .find(|view| view.name() == "launcher_grid")
        .expect("grid exists");
    assert!(grid.targets().is_empty());
    assert_eq!(verify_focus_order(grid), Vec::<&'static str>::new());
}

#[test]
fn broken_initial_is_reported() {
    let missing = FocusView::new("ring", vec![target("one")], Some("two"), true, false)
        .expect("ring is valid");
    assert_eq!(verify_focus_order(&missing), vec!["initial target missing"]);
    let disabled = FocusView::new(
        "ring",
        vec![target("one").disabled()],
        Some("one"),
        true,
        false,
    )
    .expect("ring is valid");
    assert_eq!(
        verify_focus_order(&disabled),
        vec!["initial target disabled"]
    );
}

#[test]
fn menu_order_matches_menu_bar_declaration() {
    let views = classic_focus_views(&APPROVED_APPS).expect("declared rings are valid");
    let names: Vec<&str> = views[0].targets().iter().map(FocusTarget::name).collect();
    let expected: Vec<String> = MENU_NAMES
        .iter()
        .map(|name| format!("{name} menu"))
        .collect();
    assert_eq!(names, expected);
}

#[test]
fn replay_is_identical_across_runs() {
    let commands = [
        Command::SetBase("menu_bar"),
        Command::Next,
        Command::Next,
        Command::Previous,
        Command::Push("menu_file"),
        Command::Next,
        Command::Pop,
    ];
    let views = classic_focus_views(&APPROVED_APPS).expect("declared rings are valid");
    let first = deterministic_trace(views.clone(), &commands).expect("trace");
    let second = deterministic_trace(views, &commands).expect("trace");
    assert_eq!(first, second);
    let expected = [
        ("menu_bar", "File menu"),
        ("menu_bar", "Edit menu"),
        ("menu_bar", "View menu"),
        ("menu_bar", "Edit menu"),
        ("menu_file", "canopyMenuFileOpen"),
        ("menu_file", "canopyMenuFileClose"),
        ("menu_bar", "Edit menu"),
    ];
    let rendered: Vec<(&str, &str)> = first
        .iter()
        .map(|item| match item {
            Some((view, target)) => (view.as_str(), target.as_str()),
            None => ("", ""),
        })
        .collect();
    assert_eq!(rendered, expected);
}

#[test]
fn oversized_commands_are_refused() {
    let views = classic_focus_views(&APPROVED_APPS).expect("declared rings are valid");
    let commands = vec![Command::Next; MAX_COMMANDS + 1];
    assert_eq!(
        deterministic_trace(views, &commands),
        Err(FocusContractError::TooManyCommands(MAX_COMMANDS + 1))
    );
}

#[test]
fn contract_version_and_bounds_match_the_reference() {
    assert_eq!(CONTRACT_VERSION, 1);
    assert_eq!(MAX_NAME_LENGTH, 128);
    assert_eq!(MAX_STACK_DEPTH, 16);
    assert_eq!(MAX_COMMANDS, 256);
    assert_eq!(MENU_NAMES.len(), 6);
}

#[test]
fn names_are_bounded_and_printable() {
    let too_long = "x".repeat(MAX_NAME_LENGTH + 1);
    assert_eq!(
        FocusTarget::new(&too_long),
        Err(FocusContractError::NameTooLong("name"))
    );
    for blank in ["", " ", " \t ", "\u{1c}"] {
        assert!(matches!(
            FocusTarget::new(blank),
            Err(FocusContractError::EmptyName(_))
        ));
    }
    for bad in [
        "a\u{0}b",
        "a\u{7f}b",
        "a\u{200b}b",
        "a\u{202e}b",
        "a\u{a0}b",
        "a\u{e000}b",
    ] {
        assert_eq!(
            FocusTarget::new(bad),
            Err(FocusContractError::NonPrintable("name")),
            "{bad:?} must be non-printable"
        );
    }
    assert!(FocusTarget::new("a b").is_ok());
    // The port accepts an unassigned code point (general category Cn) because
    // std has no category table; this is the one named widening.
    assert!(is_printable('\u{0378}'));
    assert!(FocusTarget::new("a\u{0378}b").is_ok());
}

#[test]
fn cursor_state_is_validated() {
    let session = ring_session();
    assert_eq!(
        session.with_cursor("missing", Some(0)),
        Err(FocusContractError::UnknownView("missing".into()))
    );
    let moved = session.with_cursor("ring", Some(2)).expect("known view");
    assert_eq!(focus(&moved), ("ring".into(), "three".into()));
    // The original session is untouched: cursors are copied, never mutated.
    assert_eq!(session.cursor("ring"), Some(1));
    // A cursor that names an undeclared view cannot be built.
    assert_eq!(
        FocusSession::from_parts(
            vec![three_ring(true, false)],
            Vec::new(),
            vec![("missing".into(), Some(0))]
        ),
        Err(FocusContractError::CursorNamesMustBeKnown)
    );
    // Neither can two cursors for one view.
    assert_eq!(
        FocusSession::from_parts(
            vec![three_ring(true, false)],
            Vec::new(),
            vec![("ring".into(), None), ("ring".into(), Some(1))]
        ),
        Err(FocusContractError::CursorNamesMustBeKnown)
    );
}

#[test]
fn close_view_on_an_empty_stack_is_a_no_op() {
    let session = FocusSession::new(vec![three_ring(true, false)]).expect("views are valid");
    assert_eq!(close_view(&session), session);
    assert_eq!(focus_initial(&session), Ok(session.clone()));
}

// --------------------------------------------------------------------------
// Differential matrix
// --------------------------------------------------------------------------

#[test]
fn differential_matrix_matches_the_python_reference() {
    const FIXTURE: &str = include_str!("vectors/focus_order_differential.tsv");
    let rows = support::rows(FIXTURE);
    assert_eq!(rows.len(), 3000, "the matrix is pinned at 3,000 rows");

    let mut compared = 0usize;
    let mut refusals = 0usize;
    for (line_number, line) in rows.iter().enumerate() {
        let fields = support::fields(line);
        assert_eq!(fields.len(), 3, "row {line_number} has 3 fields");
        let views = support::parse_views(fields[0])
            .unwrap_or_else(|error| panic!("row {line_number}: shape refused: {error}"));
        let commands = support::parse_commands(fields[1]);
        match deterministic_trace(views, &commands) {
            Ok(trace) => {
                assert_ne!(
                    fields[2], "ERR",
                    "row {line_number}: Rust accepted, Python refused"
                );
                assert_eq!(
                    trace,
                    support::parse_trace(fields[2]),
                    "row {line_number} diverged: {} | {}",
                    fields[0],
                    fields[1]
                );
                compared += 1;
            }
            Err(_) => {
                assert_eq!(
                    fields[2], "ERR",
                    "row {line_number}: Rust refused, Python accepted"
                );
                refusals += 1;
            }
        }
    }
    assert_eq!(compared + refusals, 3000);
    assert_eq!(refusals, 377, "the refusal count is pinned with the matrix");
}
