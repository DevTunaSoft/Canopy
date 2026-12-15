//! Properties of the activation fold, stated over every world rather than over
//! one example per arm.
//!
//! `src/activation.rs` names the eleven documented rows and
//! `tests/activation_parity.rs` pins this table to the Python one. Neither
//! states what has to be true for *every* combination of facts, which is the
//! gap a branch change slips through: folding `hidden` into `not installed`
//! leaves every example that names a visible entry correct.
//!
//! These assertions are the contract that survives the migration. When the
//! Python table is deleted, the parity test goes with it; what a reader still
//! needs is the guarantee, and that is what lives here.

use canopy_launch::{activation_plan, Backend, Intent, Verification, ACTIVATION_TILES};

const PRESENCES: [&str; 3] = ["absent", "hidden", "visible"];
const BOOLS: [&str; 2] = ["yes", "no"];
const BACKENDS: [&str; 3] = ["xcb", "wayland", "headless"];
const RAISES: [&str; 3] = ["unattempted", "accepted", "refused"];
const READ_BACKS: [&str; 3] = ["unobserved", "matched", "mismatched"];
const LAUNCHES: [&str; 3] = ["unattempted", "accepted", "refused"];
const OBSERVATIONS: [&str; 4] = ["unobserved", "started", "ended", "unobservable"];

/// Every bare outcome and every refusal token the grammar allows.
const BARE: [&str; 5] = ["launched", "requested", "focused", "preview", "panel"];
const REASONS: [&str; 12] = [
    "unavailable",
    "hidden",
    "launch_unverified",
    "intent_ignore",
    "intent_reject",
    "no_preview",
    "no_target",
    "no_trash_location",
    "no_grant",
    "unsupported",
    "no_window",
    "raise_failed",
];

/// The application tiles: the ones that reach the intent gate.
const APP_TILES: [&str; 6] = ["Browser", "Mail", "Calendar", "Photos", "Music", "Terminal"];

/// A plan with its borrowed tile rendered away, so a corpus can outlive the
/// sheet each plan was built from. Nothing is recomputed here: every field is
/// read off the plan.
#[derive(Debug)]
struct Rendered {
    intent: Intent,
    token: &'static str,
    reason: Option<&'static str>,
    refused: bool,
    window_id: u32,
    verification: Option<Verification>,
    detail: Option<&'static str>,
    sentence: String,
    line: String,
    focus_log: String,
}

fn render(tile: &'static str, sheet: &str) -> Result<Rendered, String> {
    let plan = activation_plan(tile, sheet).map_err(|err| err.to_string())?;
    Ok(Rendered {
        intent: plan.intent(),
        token: plan.token(),
        reason: plan.reason(),
        refused: plan.refused(),
        window_id: plan.window_id(),
        verification: plan.verification(),
        detail: plan.detail(),
        sentence: plan.sentence(),
        line: plan.line(),
        focus_log: plan.focus_log(),
    })
}

/// One sheet from the stated parts.
fn sheet(lines: &[(&str, &str)]) -> String {
    lines
        .iter()
        .map(|(key, value)| format!("{key}={value}"))
        .collect::<Vec<_>>()
        .join("\n")
}

/// The window worlds: none, the tile's own, another app's, both, and two of the
/// tile's own so "lowest id wins" has something to choose between.
fn window_worlds(tile: &str) -> Vec<String> {
    vec![
        String::new(),
        format!("window=7:{tile}"),
        "window=9:Settings".to_string(),
        format!("window=7:{tile}\nwindow=9:Settings"),
        format!("window=40:{tile}\nwindow=3:{tile}"),
    ]
}

/// Every world the application branch can be handed, with the sheet that states
/// it.
fn every_app_world() -> Vec<(&'static str, String, Result<Rendered, String>)> {
    let mut worlds = Vec::new();
    for tile in APP_TILES {
        for presence in PRESENCES {
            for running in BOOLS {
                for backend in BACKENDS {
                    for authorised in BOOLS {
                        for launcher in ["on", "off"] {
                            for raise in RAISES {
                                for read_back in READ_BACKS {
                                    for launch in LAUNCHES {
                                        for observation in OBSERVATIONS {
                                            for window in window_worlds(tile) {
                                                let mut text = sheet(&[
                                                    ("presence", presence),
                                                    ("running", running),
                                                    ("backend", backend),
                                                    ("authorised", authorised),
                                                    ("launcher", launcher),
                                                    ("raise", raise),
                                                    ("read_back", read_back),
                                                    ("launch", launch),
                                                    ("launch_observation", observation),
                                                ]);
                                                if !window.is_empty() {
                                                    text.push('\n');
                                                    text.push_str(&window);
                                                }
                                                let outcome = render(tile, &text);
                                                worlds.push((tile, text, outcome));
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    worlds
}

#[test]
fn every_token_is_in_the_documented_grammar() {
    let worlds = every_app_world();
    assert!(worlds.len() > 50_000, "the enumeration collapsed");
    for (tile, text, outcome) in worlds {
        let Ok(plan) = outcome else { continue };
        let token = plan.token;
        let legal = BARE.contains(&token)
            || token
                .strip_prefix("refused:")
                .is_some_and(|reason| REASONS.contains(&reason));
        assert!(
            legal,
            "{tile} {text:?} answered the undocumented token {token:?}"
        );
        assert_eq!(
            plan.refused,
            token.starts_with("refused:"),
            "{tile} {text:?}: refused() disagrees with the token"
        );
        assert_eq!(
            plan.reason.is_some(),
            plan.refused,
            "{tile} {text:?}: a reason exists exactly when the token refuses"
        );
        if !plan.refused {
            assert_eq!(
                plan.sentence, "",
                "{tile} {text:?}: a success carried a refusal sentence"
            );
        }
    }
}

#[test]
fn a_running_app_never_resolves_to_launched() {
    // Liveness is absolute: whatever the window, grant or backend state, a tile
    // the shell observed running can never start a second instance by clicking.
    for tile in APP_TILES {
        for backend in BACKENDS {
            for authorised in BOOLS {
                for window in window_worlds(tile) {
                    let mut text = sheet(&[
                        ("presence", "visible"),
                        ("running", "yes"),
                        ("backend", backend),
                        ("authorised", authorised),
                        ("launch", "accepted"),
                    ]);
                    if !window.is_empty() {
                        text.push('\n');
                        text.push_str(&window);
                    }
                    if let Ok(plan) = render(tile, &text) {
                        assert_ne!(
                            plan.token, "launched",
                            "{tile} {text:?} started a second instance"
                        );
                    }
                }
            }
        }
    }
}

#[test]
fn a_stopped_app_never_reports_focused() {
    // The focus branch is unreachable without liveness evidence: a stopped app
    // owns no window, so no raise can be reported for it.
    for tile in APP_TILES {
        for presence in PRESENCES {
            for authorised in BOOLS {
                for raise in RAISES {
                    for read_back in READ_BACKS {
                        let text = sheet(&[
                            ("presence", presence),
                            ("running", "no"),
                            ("authorised", authorised),
                            ("raise", raise),
                            ("read_back", read_back),
                            ("launch", "refused"),
                        ]);
                        if let Ok(plan) = render(tile, &text) {
                            assert_ne!(
                                plan.token, "focused",
                                "{tile} {text:?} reported a raise it cannot have made"
                            );
                        }
                    }
                }
            }
        }
    }
}

#[test]
fn only_the_tiles_own_window_is_liveness_or_an_address() {
    for tile in APP_TILES {
        // A foreign window alone leaves the tile stopped: LAUNCH, not FOCUS.
        let foreign = render(
            tile,
            &sheet(&[
                ("presence", "visible"),
                ("window", "9:Settings"),
                ("launch", "accepted"),
                ("launch_observation", "started"),
            ]),
        )
        .expect("a foreign window is a legal fact");
        assert_eq!(
            foreign.intent,
            Intent::Launch,
            "{tile}: another app's window raised liveness"
        );
        assert_eq!(foreign.token, "launched");
        assert_eq!(
            foreign.window_id, 0,
            "{tile}: a foreign window was addressed"
        );

        // The tile's own window is both.
        let owned = render(
            tile,
            &format!(
                "presence=visible\nrunning=yes\nauthorised=yes\nraise=accepted\nwindow=40:{tile}"
            ),
        )
        .expect("the tile's own window is legal");
        assert_eq!(owned.token, "focused");
        assert_eq!(owned.window_id, 40, "{tile}: the tile owns window 40");

        // Two of its own: the lowest id is the address, never the first row.
        let two = render(
            tile,
            &format!(
                "presence=visible\nrunning=yes\nauthorised=yes\nraise=accepted\nwindow=40:{tile}\nwindow=3:{tile}"
            ),
        )
        .expect("two owned windows are legal");
        assert_eq!(
            two.window_id, 3,
            "{tile}: the lowest owned id is the address"
        );
    }
}

#[test]
fn every_refusal_names_the_tile_it_refused() {
    let worlds = every_app_world();
    for (tile, text, outcome) in worlds {
        let Ok(plan) = outcome else { continue };
        if plan.refused {
            assert!(
                plan.sentence.starts_with(&format!("{tile} ")),
                "{tile} {text:?}: {:?} does not name its tile",
                plan.sentence
            );
            assert!(!plan.sentence.starts_with("CANOPY_DOCK_ACTIVATED"));
        }
    }
}

#[test]
fn a_click_never_writes_a_second_activation_line() {
    let worlds = every_app_world();
    for (tile, text, outcome) in worlds {
        let Ok(plan) = outcome else { continue };
        assert_eq!(
            plan.line.matches("CANOPY_DOCK_ACTIVATED").count(),
            1,
            "{tile} {text:?}: {:?}",
            plan.line
        );
        assert!(
            plan.line
                .starts_with(&format!("CANOPY_DOCK_ACTIVATED \"{tile}\" ")),
            "{tile} {text:?}: the line does not open with the quoted tile"
        );
        assert!(
            !plan.focus_log.starts_with("CANOPY_DOCK_ACTIVATED"),
            "{tile} {text:?}: the companion line is a second activation line"
        );
    }
}

#[test]
fn only_focused_carries_a_verification_and_only_preview_a_direction() {
    let worlds = every_app_world();
    for (tile, text, outcome) in worlds {
        let Ok(plan) = outcome else { continue };
        assert_eq!(
            plan.verification.is_some(),
            plan.token == "focused",
            "{tile} {text:?}: only a focused click has a verification basis"
        );
        assert_eq!(
            plan.detail.is_some(),
            plan.token == "preview",
            "{tile} {text:?}: only a preview names a view state"
        );
        assert_eq!(
            plan.window_id != 0,
            plan.token == "focused" || plan.token == "refused:raise_failed",
            "{tile} {text:?}: only a raise names the window it addressed"
        );
    }
}

#[test]
fn the_surface_tiles_never_reach_the_intent_gate() {
    // Files, Settings and Trash keep one action each: the launcher state, the
    // running state and the grant change nothing about what the click does.
    for launcher in ["on", "off"] {
        for running in BOOLS {
            for authorised in BOOLS {
                let files = render(
                    "Files",
                    &sheet(&[
                        ("preview", "opened"),
                        ("launcher", launcher),
                        ("running", running),
                        ("authorised", authorised),
                    ]),
                )
                .expect("a preview tile has no gate");
                assert_eq!(files.intent, Intent::Preview);
                assert_eq!(files.token, "preview");

                let settings = render(
                    "Settings",
                    &sheet(&[
                        ("launcher", launcher),
                        ("running", running),
                        ("authorised", authorised),
                    ]),
                )
                .expect("a panel tile has no gate");
                assert_eq!(settings.intent, Intent::Panel);
                assert_eq!(settings.token, "panel");

                let trash = render(
                    "Trash",
                    &sheet(&[
                        ("preview", "closed"),
                        ("launcher", launcher),
                        ("running", running),
                        ("authorised", authorised),
                    ]),
                )
                .expect("a location tile has no gate");
                assert_eq!(trash.intent, Intent::Preview);
                assert_eq!(trash.token, "preview");
            }
        }
    }
}

#[test]
fn every_declared_tile_answers_an_unavailable_surface() {
    // One row per tile, so a tile that was added to the list without a branch is
    // a red test rather than an unknown-tile surprise at runtime.
    for tile in ACTIVATION_TILES {
        let unavailable = render(tile, "surface=unavailable")
            .expect("an unavailable surface is a legal fact for every tile");
        assert!(
            unavailable.refused || unavailable.token == "panel",
            "{tile}: an unavailable surface answered {:?}",
            unavailable.token
        );
        assert_eq!(
            unavailable.window_id, 0,
            "{tile}: an unavailable surface addressed a window"
        );
    }
}

#[test]
fn the_backend_outranks_the_window_and_the_raise() {
    // Wayland cannot address another client's surface, so the click is refused
    // as unsupported even when a window id is known and the raise "succeeded".
    for tile in APP_TILES {
        for backend in [Backend::Wayland, Backend::Headless] {
            let name = match backend {
                Backend::Wayland => "wayland",
                Backend::Headless => "headless",
                Backend::Xcb => "xcb",
            };
            let plan = render(
                tile,
                &format!(
                    "presence=visible\nrunning=yes\nauthorised=yes\nbackend={name}\nraise=accepted\nwindow=7:{tile}"
                ),
            )
            .expect("legal facts");
            assert_eq!(plan.token, "refused:unsupported");
            assert_eq!(plan.window_id, 0, "{tile}: no window was addressed");
            assert_eq!(
                plan.focus_log,
                format!("CANOPY_DOCK_FOCUS_RAISE_FAILED \"{tile}\" unsupported-backend")
            );
        }
    }
}

#[test]
fn a_read_back_is_reported_beside_the_focused_claim() {
    for tile in APP_TILES {
        let unobserved = render(
            tile,
            &format!(
                "presence=visible\nrunning=yes\nauthorised=yes\nraise=accepted\nread_back=unobserved\nwindow=7:{tile}"
            ),
        )
        .expect("legal facts");
        assert_eq!(unobserved.token, "focused");
        assert_eq!(unobserved.verification, Some(Verification::Request));
        assert_eq!(
            unobserved.line,
            format!("CANOPY_DOCK_ACTIVATED \"{tile}\" focused requested=7 observed=0 active=not_observed")
        );

        let matched = render(
            tile,
            &format!(
                "presence=visible\nrunning=yes\nauthorised=yes\nraise=accepted\nread_back=matched\nwindow=7:{tile}"
            ),
        )
        .expect("legal facts");
        assert_eq!(matched.token, "focused");
        assert_eq!(matched.verification, Some(Verification::ReadBack));
        assert_eq!(
            matched.line,
            format!(
                "CANOPY_DOCK_ACTIVATED \"{tile}\" focused requested=7 observed=7 active=active"
            )
        );

        let mismatched = render(
            tile,
            &format!(
                "presence=visible\nrunning=yes\nauthorised=yes\nraise=accepted\nread_back=mismatched\nwindow=7:{tile}"
            ),
        )
        .expect("legal facts");
        assert_eq!(
            mismatched.token, "focused",
            "{tile}: an observation never changes the token"
        );
        assert_eq!(mismatched.verification, Some(Verification::ReadBack));
        assert_eq!(
            mismatched.window_id, 7,
            "{tile}: the attempted window is still named"
        );
        assert_eq!(
            mismatched.sentence, "",
            "{tile}: a disagreement opens no card"
        );
        assert_eq!(
            mismatched.line,
            format!("CANOPY_DOCK_ACTIVATED \"{tile}\" focused requested=7 observed=0 active=other_active")
        );
        assert_eq!(
            mismatched.focus_log,
            format!("CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"{tile}\" 7")
        );
    }
}
