//! Contract tests for `canopy-status volume` and the audio row's volume detail.
//!
//! Everything here drives the real binary against a fixture tree plus a fixture
//! mixer directory: no test reads `/proc`, `/sys` or the host's `PATH`, and no
//! `wpctl`/`pactl` is executed. The fork count on each path is measured from
//! the binary's own `launches=` diagnostic, which is the same number
//! [`canopy_status::volume::MixerClient::launches`] tracks.

mod common;

use std::process::Command;

use common::{Answer, Fixture, Mixer, CARDS};

fn binary() -> Command {
    Command::new(env!("CARGO_BIN_EXE_canopy-status"))
}

fn run(fixture: &Fixture, mixer: &Mixer, subcommand: &str) -> (String, String, i32) {
    let output = binary()
        .arg(subcommand)
        .arg("--root")
        .arg(fixture.path(""))
        .arg("--mixer-fixture")
        .arg(mixer.root())
        .output()
        .expect("run the binary");
    (
        String::from_utf8_lossy(&output.stdout)
            .trim_end()
            .to_string(),
        String::from_utf8_lossy(&output.stderr).to_string(),
        output.status.code().unwrap_or(-1),
    )
}

fn volume(mixer: &Mixer) -> (String, String) {
    let output = binary()
        .arg("volume")
        .arg("--mixer-fixture")
        .arg(mixer.root())
        .output()
        .expect("run volume");
    assert_eq!(output.status.code(), Some(0), "a gap is a valid document");
    assert_eq!(
        String::from_utf8_lossy(&output.stdout).lines().count(),
        1,
        "volume emits one document"
    );
    (
        String::from_utf8_lossy(&output.stdout)
            .trim_end()
            .to_string(),
        String::from_utf8_lossy(&output.stderr).to_string(),
    )
}

fn audio_row(fixture: &Fixture, mixer: &Mixer) -> String {
    let (document, _, code) = run(fixture, mixer, "probe");
    assert_eq!(code, 0);
    let start = document.find("\"audio\":{").expect("an audio row");
    let rest = &document[start..];
    let end = rest.find("},\"network\"").expect("the row ends");
    rest[..end + 1].to_string()
}

/// The audio row of a host with one card and the answer queued on `mixer`.
fn row_for(mixer: &Mixer) -> String {
    let fixture = Fixture::new("cli-volume-row");
    fixture.file("proc/asound/cards", CARDS);
    audio_row(&fixture, mixer)
}

const PACTL_UNMUTED: &str =
    "Volume: front-left: 26214 /  40% / -23.88 dB,   front-right: 27525 /  42% / -23.85 dB\n";

// ---- the document --------------------------------------------------------

#[test]
fn a_wpctl_host_reports_its_volume_in_one_fork() {
    let mixer = Mixer::absent("wpctl-one")
        .install("wpctl")
        .answer(0, &Answer::answered("Volume: 0.42\n"));
    let (document, stderr) = volume(&mixer);
    assert_eq!(
        document,
        "{\"client\":\"wpctl\",\"percent\":42,\"state\":\"unmuted\"}"
    );
    assert!(
        stderr.contains("state=unmuted client=wpctl launches=1"),
        "stderr: {stderr}"
    );
}

#[test]
fn a_pactl_only_host_costs_two_forks() {
    let mixer = Mixer::absent("pactl-two")
        .install("pactl")
        .answer(0, &Answer::answered(PACTL_UNMUTED))
        .answer(1, &Answer::answered("Mute: yes\n"));
    let (document, stderr) = volume(&mixer);
    assert_eq!(
        document,
        "{\"client\":\"pactl\",\"percent\":42,\"state\":\"muted\"}"
    );
    assert!(
        stderr.contains("state=muted client=pactl launches=2"),
        "stderr: {stderr}"
    );
}

#[test]
fn both_clients_installed_still_forks_wpctl_once() {
    let mixer = Mixer::absent("both")
        .install("wpctl")
        .install("pactl")
        .answer(0, &Answer::answered("Volume: 0.10\n"));
    let (_, stderr) = volume(&mixer);
    assert!(
        stderr.contains("client=wpctl launches=1"),
        "the preferred client answers in one fork: {stderr}"
    );
}

#[test]
fn no_client_at_all_forks_nothing() {
    let mixer = Mixer::absent("none");
    let (document, stderr) = volume(&mixer);
    assert_eq!(
        document,
        "{\"client\":\"\",\"percent\":null,\"state\":\"no-mixer\"}"
    );
    assert!(stderr.contains("launches=0"), "stderr: {stderr}");
}

#[test]
fn a_missing_fixture_directory_is_a_usage_error() {
    let output = binary()
        .arg("volume")
        .arg("--mixer-fixture")
        .arg("/no/such/mixer/fixture")
        .output()
        .expect("run volume");
    assert_eq!(output.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&output.stderr).contains("mixer fixture"));
}

#[test]
fn volume_refuses_human_output() {
    let output = binary()
        .arg("volume")
        .arg("--human")
        .output()
        .expect("run volume");
    assert_eq!(output.status.code(), Some(2));
}

#[test]
fn the_v2_status_document_refuses_a_mixer_fixture() {
    // The v2 document reads files only; accepting the flag would promise an
    // effect it does not have.
    let output = binary()
        .arg("--json")
        .arg("--mixer-fixture")
        .arg("/tmp/mixer")
        .output()
        .expect("run status");
    assert_eq!(output.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&output.stderr).contains("--mixer-fixture is for probe"));
}

// ---- the row -------------------------------------------------------------

#[test]
fn an_unmuted_row_carries_volume_and_its_percentage() {
    let mixer = Mixer::absent("row-unmuted")
        .install("wpctl")
        .answer(0, &Answer::answered("Volume: 0.42\n"));
    let row = row_for(&mixer);
    assert!(row.contains("\"status\":\"unmuted\""), "{row}");
    assert!(row.contains("\"status_label\":\"Sound on\""), "{row}");
    assert!(row.contains("\"detail_kind\":\"volume\""), "{row}");
    assert!(row.contains("\"detail_value\":42"), "{row}");
    assert!(row.contains("\"observed\":true"), "{row}");
}

#[test]
fn a_muted_row_says_muted_and_keeps_the_percentage() {
    let mixer = Mixer::absent("row-muted")
        .install("pactl")
        .answer(0, &Answer::answered(PACTL_UNMUTED))
        .answer(1, &Answer::answered("Mute: yes\n"));
    let row = row_for(&mixer);
    assert!(row.contains("\"status\":\"muted\""), "{row}");
    assert!(row.contains("\"status_label\":\"Muted\""), "{row}");
    assert!(row.contains("\"detail_value\":42"), "{row}");
}

#[test]
fn every_gap_leaves_the_row_without_a_volume() {
    for (tag, answer, name) in [
        ("no-mixer", None, "no-mixer"),
        (
            "no-sink",
            Some(Answer::failed(1, "Failure: No such entity\n")),
            "no-default-sink",
        ),
        ("error", Some(Answer::failed(2, "boom\n")), "mixer-error"),
        ("timeout", Some(Answer::timed_out()), "mixer-timeout"),
        (
            "too-large",
            Some(Answer::oversized("Volume: 0.42\n")),
            "volume-too-large",
        ),
        (
            "unparsable",
            Some(Answer::answered("hello\n")),
            "volume-unparsable",
        ),
        (
            "out-of-range",
            Some(Answer::answered("Volume: 100000 / 153% / 6.00 dB\n")),
            "volume-out-of-range",
        ),
    ] {
        let fixture = Fixture::new(&format!("gap-{tag}"));
        fixture.file("proc/asound/cards", CARDS);
        let mut mixer = Mixer::absent(&format!("gap-{tag}"));
        if let Some(answer) = answer {
            mixer = mixer.install("pactl").answer(0, &answer);
        }
        let (document, stderr, code) = run(&fixture, &mixer, "probe");
        assert_eq!(code, 0, "{tag}");
        let start = document.find("\"audio\":{").expect("an audio row");
        let rest = &document[start..];
        let end = rest.find("},\"network\"").expect("the row ends");
        let row = &rest[..end + 1];
        assert!(row.contains("\"status\":\"unknown\""), "{tag}: {row}");
        assert!(row.contains("\"detail_kind\":null"), "{tag}: {row}");
        assert!(row.contains("\"detail_value\":null"), "{tag}: {row}");
        assert!(row.contains("\"observed\":false"), "{tag}: {row}");
        assert!(
            stderr.contains(&format!("probe audio volume={name}")),
            "{tag}: {stderr}"
        );
    }
}

#[test]
fn a_host_without_cards_names_no_audio_cards_and_forks_nothing() {
    let fixture = Fixture::new("cli-no-cards");
    fixture.file("proc/asound/cards", "--- no soundcards ---\n");
    let mixer = Mixer::absent("cli-no-cards").install("wpctl");
    let (document, stderr, code) = run(&fixture, &mixer, "probe");
    assert_eq!(code, 0);
    assert!(document.contains("\"detail_value\":null"));
    assert!(
        stderr.contains("probe audio volume=no-audio-cards"),
        "stderr: {stderr}"
    );
}

#[test]
fn the_probe_never_looks_at_the_host_path_when_a_fixture_is_declared() {
    // The fixture has no `bin/` entries, so a host mixer on PATH must not be
    // consulted: the row is `no-mixer`, not this machine's audio.
    let fixture = Fixture::new("cli-hermetic");
    fixture.file("proc/asound/cards", CARDS);
    let mixer = Mixer::absent("cli-hermetic");
    let (_, stderr, _) = run(&fixture, &mixer, "probe");
    assert!(stderr.contains("probe audio volume=no-mixer"), "{stderr}");
}

#[test]
fn a_measured_volume_never_reaches_the_v2_document() {
    // The v2 `status` document is a different producer: its audio row is the
    // card fact and carries no detail pair. Volume belongs to `probe`.
    let fixture = Fixture::new("cli-v2");
    fixture.file("proc/asound/cards", CARDS);
    let output = binary()
        .arg("--root")
        .arg(fixture.path(""))
        .output()
        .expect("run status");
    assert_eq!(output.status.code(), Some(0));
    let document = String::from_utf8_lossy(&output.stdout);
    assert!(!document.contains("\"detail_kind\""));
    assert!(document.contains("\"card_name\":\"PCH\""));
}
