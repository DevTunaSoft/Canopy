//! The decision, exercised by a set standing in for the desktop database.
//!
//! These are the cases the compiled launcher's own tests assert against a C++
//! fixture; here they are pure folds over a set, which is why they can run in CI
//! without GIO, a desktop session or a launch.

use canopy_launch::{decide, Availability, FocusRefusal, Refusal};
use std::collections::HashSet;

fn installed(ids: &[&str]) -> HashSet<String> {
    ids.iter().map(|id| (*id).to_string()).collect()
}

fn decide_with(
    label: &str,
    availability: Availability,
    set: &HashSet<String>,
) -> (Refusal, Option<&'static str>) {
    let decision = decide(label, availability, |id| set.contains(id));
    assert_eq!(
        decision.desktop_id.is_some(),
        decision.refusal == Refusal::None,
        "desktop_id and refusal must agree"
    );
    assert_eq!(decision.may_launch(), decision.refusal == Refusal::None);
    (decision.refusal, decision.desktop_id)
}

#[test]
fn an_installed_first_choice_launches_and_names_the_id() {
    let set = installed(&["firefox.desktop"]);
    let (refusal, id) = decide_with("Browser", Availability::Enabled, &set);
    assert_eq!(refusal, Refusal::None);
    assert_eq!(id, Some("firefox.desktop"));
}

#[test]
fn table_order_decides_the_id_not_the_order_the_machine_reports() {
    // Both present: the earlier table entry wins, exactly as the C++ loop does.
    let set = installed(&["org.mozilla.firefox.desktop", "firefox.desktop"]);
    let (_, id) = decide_with("Browser", Availability::Enabled, &set);
    assert_eq!(id, Some("firefox.desktop"));

    // Only the later one present: it is still reachable.
    let set = installed(&["org.mozilla.firefox.desktop"]);
    let (_, id) = decide_with("Browser", Availability::Enabled, &set);
    assert_eq!(id, Some("org.mozilla.firefox.desktop"));
}

#[test]
fn the_snap_id_satisfies_browser_and_mail() {
    let set = installed(&["firefox_firefox.desktop"]);
    assert_eq!(
        decide_with("Browser", Availability::Enabled, &set).0,
        Refusal::None
    );
    let set = installed(&["thunderbird_thunderbird.desktop"]);
    assert_eq!(
        decide_with("Mail", Availability::Enabled, &set).0,
        Refusal::None
    );
}

#[test]
fn the_kde_entry_satisfies_music_and_photos() {
    let set = installed(&["org.kde.elisa.desktop"]);
    let (refusal, id) = decide_with("Music", Availability::Enabled, &set);
    assert_eq!(refusal, Refusal::None);
    assert_eq!(id, Some("org.kde.elisa.desktop"));

    let set = installed(&["org.kde.gwenview.desktop"]);
    let (refusal, id) = decide_with("Photos", Availability::Enabled, &set);
    assert_eq!(refusal, Refusal::None);
    assert_eq!(id, Some("org.kde.gwenview.desktop"));
}

#[test]
fn nothing_installed_is_not_installed() {
    let set = installed(&[]);
    for tile in canopy_launch::dock_tiles() {
        let (refusal, id) = decide_with(tile, Availability::Enabled, &set);
        assert_eq!(refusal, Refusal::NotInstalled, "tile {tile}");
        assert_eq!(id, None);
    }
}

#[test]
fn an_unapproved_label_is_never_resolved_even_when_the_machine_has_it() {
    let set = installed(&["firefox.desktop", "nemo.desktop"]);
    for label in ["Trash", "Firefox", "browser", "", "Browser\n"] {
        let (refusal, id) = decide_with(label, Availability::Enabled, &set);
        assert_eq!(refusal, Refusal::NotInstalled, "label {label:?}");
        assert_eq!(id, None);
    }
}

#[test]
fn disabled_is_answered_before_the_database_is_consulted() {
    // The #1163 defect: a launcher that was merely not opted in said
    // "is not installed" about a program that was in fact installed.
    let set = installed(&["firefox.desktop"]);
    let (refusal, id) = decide_with("Browser", Availability::Disabled, &set);
    assert_eq!(refusal, Refusal::Disabled);
    assert_eq!(id, None);

    let probe_called = std::cell::Cell::new(false);
    let _ = decide("Browser", Availability::Disabled, |_| {
        probe_called.set(true);
        true
    });
    assert!(
        !probe_called.get(),
        "a disabled launcher must make no desktop-database call at all"
    );
}

#[test]
fn unsupported_is_answered_before_anything_else() {
    let set = installed(&["firefox.desktop"]);
    for label in ["Browser", "Trash", ""] {
        let (refusal, id) = decide_with(label, Availability::Unsupported, &set);
        assert_eq!(refusal, Refusal::Unsupported, "label {label:?}");
        assert_eq!(id, None);
    }
    // Unsupported outranks Disabled: the build cannot see an entry either way.
    let (refusal, _) = decide_with("Browser", Availability::Unsupported, &set);
    assert_eq!(refusal, Refusal::Unsupported);
}

#[test]
fn a_missing_program_never_reached_the_launcher() {
    // The decision and the sentence come from one answer, so a tile the
    // decision refused cannot be described as launchable by the card.
    let set = installed(&[]);
    let decision = decide("Music", Availability::Enabled, |id| set.contains(id));
    assert!(!decision.may_launch());
    let sentence = canopy_launch::launch_sentence("Music", decision.refusal);
    assert_eq!(sentence, "Music is not installed on this system");
}

#[test]
fn every_sentence_names_its_tile_and_no_sentence_is_empty() {
    for tile in canopy_launch::dock_tiles() {
        for refusal in [
            Refusal::None,
            Refusal::NotInstalled,
            Refusal::Disabled,
            Refusal::Unsupported,
        ] {
            let sentence = canopy_launch::launch_sentence(tile, refusal);
            assert!(!sentence.is_empty());
            assert!(
                sentence.starts_with(tile),
                "{sentence:?} does not name {tile:?}"
            );
        }
        for refusal in [
            FocusRefusal::StateUnavailable,
            FocusRefusal::FocusUnavailable,
            FocusRefusal::LauncherDisabled,
            FocusRefusal::CouldNotLaunch,
        ] {
            let sentence = canopy_launch::focus_sentence(tile, refusal);
            assert!(!sentence.is_empty());
            assert!(sentence.starts_with(tile));
        }
    }
}
