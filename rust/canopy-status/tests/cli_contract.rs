//! CLI contract: `--help`, `--json` and `--self-test` behave without any real
//! `/sys` or `/proc`.

mod common;

use std::ffi::OsString;
use std::fs;
use std::process::{Command, Stdio};

use canopy_status::SCHEMA;
use common::{battery, default_route, Fixture, Mixer};

fn binary() -> Command {
    Command::new(env!("CARGO_BIN_EXE_canopy-status"))
}

/// An `OsString` this platform cannot decode as Unicode.
fn undecodable() -> OsString {
    #[cfg(unix)]
    {
        use std::os::unix::ffi::OsStringExt;
        OsString::from_vec(vec![0xff, 0xfe])
    }
    #[cfg(windows)]
    {
        use std::os::windows::ffi::OsStringExt;
        // An unpaired surrogate is never valid UTF-16.
        OsString::from_wide(&[0xd800])
    }
}

#[test]
fn cli_help_lists_the_contract_flags() {
    let output = binary().arg("--help").output().expect("run --help");
    assert!(output.status.success());
    let text = String::from_utf8_lossy(&output.stdout);
    for flag in ["--json", "--self-test", "--root", "--env-file"] {
        assert!(text.contains(flag), "help is missing {flag}");
    }
}

#[test]
fn cli_self_test_runs_without_sys_or_proc() {
    let output = binary().arg("--self-test").output().expect("run self-test");
    assert!(
        output.status.success(),
        "self-test failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    let text = String::from_utf8_lossy(&output.stdout);
    assert!(text.contains("self-test: PASS"));
}

#[test]
fn cli_json_is_the_default_document() {
    let fixture = Fixture::new("cli-json");
    fixture.file("proc/net/route", &default_route("eth0"));
    battery(&fixture, "BAT0", "42\n", "Discharging\n");
    fixture.file("run/canopy/env", "XDG_SESSION_TYPE=x11\nXDG_SEAT=seat0\n");

    let output = binary()
        .arg("--root")
        .arg(fixture.path(""))
        .arg("--env-file")
        .arg(fixture.path("run/canopy/env"))
        .output()
        .expect("run status");
    assert!(output.status.success());
    let text = String::from_utf8_lossy(&output.stdout);
    assert!(text.starts_with(&format!("{{\"schema\":\"{SCHEMA}\"")));
    assert!(text.contains("\"connected\":true"));
    assert!(text.contains("\"percent\":42"));
    assert!(text.contains("\"session_type\":\"x11\""));
    assert!(!text.contains("\"\""));
}

#[test]
fn cli_human_output_has_one_line_per_domain() {
    let fixture = Fixture::new("cli-human");
    fixture.file("proc/net/route", &default_route("eth0"));
    let output = binary()
        .arg("--human")
        .arg("--root")
        .arg(fixture.path(""))
        .output()
        .expect("run status");
    assert!(output.status.success());
    let text = String::from_utf8_lossy(&output.stdout);
    for domain in ["network", "audio", "power", "session"] {
        assert!(text.contains(domain), "human output is missing {domain}");
    }
    assert_eq!(text.lines().count(), 4);
}

#[test]
fn cli_root_env_var_is_honoured() {
    let fixture = Fixture::new("cli-root-env");
    fixture.file("proc/net/route", &default_route("env0"));
    let output = binary()
        .env("CANOPY_STATUS_ROOT", fixture.path(""))
        .output()
        .expect("run status");
    assert!(output.status.success());
    let text = String::from_utf8_lossy(&output.stdout);
    assert!(text.contains("\"interface\":\"env0\""));
}

#[test]
fn cli_rejects_an_unknown_argument() {
    let output = binary().arg("--nonsense").output().expect("run status");
    assert!(!output.status.success());
    assert_eq!(output.status.code(), Some(2));
}

#[test]
fn cli_help_lists_the_probe_subcommand() {
    let output = binary().arg("--help").output().expect("run --help");
    assert!(output.status.success());
    let text = String::from_utf8_lossy(&output.stdout);
    assert!(text.contains("probe"));
    assert!(text.contains("StatusSnapshot"));
}

#[test]
fn cli_probe_emits_the_contract_document() {
    let fixture = Fixture::new("cli-probe");
    fixture.file("proc/net/route", &default_route("eth0"));
    fixture.file("proc/asound/cards", common::CARDS);
    battery(&fixture, "BAT0", "42\n", "Discharging\n");

    let output = binary()
        .arg("probe")
        .arg("--root")
        .arg(fixture.path(""))
        .output()
        .expect("run probe");
    assert!(output.status.success());
    let text = String::from_utf8_lossy(&output.stdout);
    assert!(text.starts_with("{\"schema\":1,\"domains\":{\"audio\":"));
    assert!(text.contains("\"source\":\"host-status-file\""));
    assert!(text.contains("\"status\":\"connected\""));
    assert!(text.contains("\"status\":\"discharging\""));
    assert_eq!(text.lines().count(), 1, "probe emits one document");
}

#[test]
fn cli_probe_names_a_refusal_on_stderr_and_still_exits_zero() {
    let fixture = Fixture::new("cli-probe-refused");
    // No route table, no card list, no power supply: three named refusals.
    // The mixer fixture is empty, so the probe cannot touch this host.
    let mixer = Mixer::absent("cli-refused");
    let output = binary()
        .arg("probe")
        .arg("--root")
        .arg(fixture.path(""))
        .arg("--mixer-fixture")
        .arg(mixer.root())
        .output()
        .expect("run probe");
    assert_eq!(output.status.code(), Some(0));
    let stdout = String::from_utf8_lossy(&output.stdout);
    assert!(stdout.contains("\"status\":\"unknown\""));
    assert!(!stdout.contains("\"status\":\"disconnected\""));
    let stderr = String::from_utf8_lossy(&output.stderr);
    for domain in ["audio", "network", "power"] {
        assert!(
            stderr.contains(&format!("probe {domain} refused=file-absent")),
            "stderr is missing the {domain} refusal: {stderr}"
        );
    }
}

#[test]
fn cli_probe_refuses_human_output() {
    let output = binary()
        .arg("probe")
        .arg("--human")
        .output()
        .expect("run probe");
    assert_eq!(output.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&output.stderr).contains("--human"));
}

#[test]
fn cli_probe_rejects_an_unknown_argument() {
    let output = binary()
        .arg("probe")
        .arg("--nonsense")
        .output()
        .expect("run probe");
    assert_eq!(output.status.code(), Some(2));
}

#[test]
fn cli_refuses_an_undecodable_argument_with_a_reason() {
    let output = binary()
        .arg(undecodable())
        .output()
        .expect("run an undecodable argument");
    assert_eq!(output.status.code(), Some(2));
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(
        stderr.contains("an argument is not valid UTF-8; canopy-status cannot read it"),
        "stderr is missing the argument refusal: {stderr}"
    );
}

#[test]
fn cli_refuses_a_closed_stdout_with_a_reason() {
    let fixture = Fixture::new("cli-closed-stdout");
    let sink_path = fixture.path("read-only-stdout");
    fs::write(&sink_path, b"").expect("create the stdout sink");
    let sink = fs::File::open(&sink_path).expect("open the sink read-only");

    let output = binary()
        .arg("probe")
        .arg("--root")
        .arg(fixture.path(""))
        .stdout(Stdio::from(sink))
        .output()
        .expect("run probe with a closed stdout");

    assert_eq!(output.status.code(), Some(2));
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(
        stderr.contains("could not write to stdout"),
        "stderr is missing the write refusal: {stderr}"
    );
}

#[test]
fn cli_survives_an_undecodable_session_variable() {
    let fixture = Fixture::new("cli-undecodable-env");
    let output = binary()
        .env("XDG_SESSION_TYPE", undecodable())
        .arg("--root")
        .arg(fixture.path(""))
        .output()
        .expect("run status with an undecodable XDG value");

    assert_eq!(output.status.code(), Some(0));
    let stdout = String::from_utf8_lossy(&output.stdout);
    assert!(
        stdout.contains("\"malformed-content\""),
        "the session row did not note the malformed value: {stdout}"
    );
}
