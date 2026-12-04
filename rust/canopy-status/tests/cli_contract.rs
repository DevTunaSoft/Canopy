//! CLI contract: `--help`, `--json` and `--self-test` behave without any real
//! `/sys` or `/proc`.

mod common;

use std::process::Command;

use canopy_status::SCHEMA;
use common::{battery, default_route, Fixture};

fn binary() -> Command {
    Command::new(env!("CARGO_BIN_EXE_canopy-status"))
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
