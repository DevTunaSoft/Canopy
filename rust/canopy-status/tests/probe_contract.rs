//! Contract tests for `canopy-status probe`: one JSON document in the exact
//! shape of `StatusSnapshot.to_dict()`, with every refusal named and never
//! turned into a positive status.
//!
//! Every fixture is a throwaway tree passed with `HostPaths::rooted`; no test
//! reads a real `/sys`, `/proc` or `/run`.

mod common;

use canopy_status::read::is_within;
use canopy_status::snapshot::{self, Refusal, Status};
use canopy_status::{HostPaths, MAX_CARDS_BYTES, MAX_ROUTE_BYTES};
use common::{battery, default_route, no_default_route, Fixture, CARDS};

const UNKNOWN_LABEL: &str = "Unknown \\u2014 no host status";

/// One domain row exactly as `StatusRecord.to_dict()` serializes it.
fn record(domain: &str, status: &str, label: &str) -> String {
    format!(
        "{{\"detail_kind\":null,\"detail_value\":null,\"domain\":\"{domain}\",\
         \"observed\":{},\"status\":\"{status}\",\"status_label\":\"{label}\"}}",
        status != "unknown"
    )
}

/// A whole document with sorted keys and compact separators.
fn document(network: (&str, &str), audio: (&str, &str), power: (&str, &str)) -> String {
    format!(
        "{{\"domains\":{{\"audio\":{},\"network\":{},\"power\":{}}},\
         \"source\":\"host-status-file\"}}",
        record("audio", audio.0, audio.1),
        record("network", network.0, network.1),
        record("power", power.0, power.1),
    )
}

/// A tree where every domain answers: route, card list and a discharging battery.
fn healthy(tag: &str) -> Fixture {
    let fixture = Fixture::new(tag);
    fixture.file("proc/net/route", &default_route("wlan0"));
    fixture.file("proc/net/dev", "Inter-|   Receive  |  Transmit\n");
    fixture.file("proc/asound/cards", CARDS);
    battery(&fixture, "BAT0", "87\n", "Discharging\n");
    fixture
}

fn status_of(fixture: &Fixture, domain: &str) -> (Status, String) {
    let snapshot = fixture.snapshot();
    let record = snapshot.record(domain).expect("domain is in the contract");
    (
        record.status(),
        snapshot
            .diagnostics()
            .into_iter()
            .find(|line| line.starts_with(&format!("probe {domain} ")))
            .expect("a diagnostic line per domain"),
    )
}

// ---- shape ---------------------------------------------------------------

#[test]
fn document_matches_the_contract_bytes_exactly() {
    let fixture = healthy("shape-bytes");
    assert_eq!(
        fixture.snapshot().to_json(),
        document(
            ("connected", "Connected"),
            ("unknown", UNKNOWN_LABEL),
            ("discharging", "On battery"),
        )
    );
}

#[test]
fn no_field_outside_the_contract_appears() {
    let document = healthy("shape-fields").snapshot().to_json();
    for invented in [
        "schema",
        "state",
        "reason",
        "notes",
        "interface",
        "percent",
        "device",
        "card_name",
        "session",
        "availability",
        "control",
    ] {
        assert!(
            !document.contains(&format!("\"{invented}\"")),
            "document carries an unread contract field: {invented}"
        );
    }
    assert_eq!(document.matches("\"detail_kind\":null").count(), 3);
    assert_eq!(document.matches("\"detail_value\":null").count(), 3);
}

#[test]
fn records_follow_the_contract_domain_order() {
    let snapshot = healthy("shape-order").snapshot();
    let domains: Vec<&str> = snapshot
        .records()
        .iter()
        .map(|record| record.domain())
        .collect();
    assert_eq!(domains, vec!["audio", "network", "power"]);
    assert_eq!(snapshot.source(), "host-status-file");
}

#[test]
fn the_document_is_ascii_and_under_the_cap() {
    let document = healthy("shape-cap").snapshot().to_json();
    assert!(document.is_ascii(), "document must be ASCII-only");
    assert!(document.len() <= snapshot::MAX_JSON_BYTES);
    assert!(!document.contains("\"\""));
}

#[test]
fn detail_fields_are_never_invented() {
    // `#1078`: a volume detail no probe can emit is the defect this refuses.
    let document = healthy("shape-detail").snapshot().to_json();
    assert!(!document.contains("\"volume\""));
    assert!(!document.contains("detail_kind\":\""));
}

// ---- network -------------------------------------------------------------

#[test]
fn a_default_route_is_connected() {
    let fixture = healthy("net-connected");
    let (status, line) = status_of(&fixture, "network");
    assert_eq!(status, Status::Connected);
    assert_eq!(line, "probe network status=connected");
}

#[test]
fn a_complete_table_with_no_default_route_is_disconnected() {
    let fixture = Fixture::new("net-no-default");
    fixture.file("proc/net/route", &no_default_route("eth0"));
    let (status, line) = status_of(&fixture, "network");
    assert_eq!(status, Status::Disconnected);
    assert_eq!(line, "probe network status=disconnected");
}

#[test]
fn a_missing_route_table_is_refused_by_name() {
    let fixture = Fixture::new("net-absent");
    let (status, line) = status_of(&fixture, "network");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe network refused=file-absent");
}

#[test]
fn a_truncated_route_table_is_refused_not_parsed() {
    // `#1070`: a prefix of a valid table must never become "offline".
    let fixture = Fixture::new("net-truncated");
    fixture.file(
        "proc/net/route",
        &format!("{}{}", default_route("eth0"), "x".repeat(MAX_ROUTE_BYTES)),
    );
    let (status, line) = status_of(&fixture, "network");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe network refused=truncated");
}

#[test]
fn a_truncated_route_table_does_not_fall_back_to_an_up_interface() {
    let fixture = Fixture::new("net-truncated-fallback");
    fixture.file(
        "proc/net/route",
        &format!("{}{}", default_route("eth0"), "x".repeat(MAX_ROUTE_BYTES)),
    );
    fixture.file("proc/net/dev", "Inter-|   Receive  |  Transmit\n");
    fixture.file("sys/class/net/eth0/operstate", "up\n");
    let (status, _) = status_of(&fixture, "network");
    assert_eq!(
        status,
        Status::Unknown,
        "a refused route table must not be replaced by a weaker positive signal"
    );
}

#[test]
fn an_unreadable_route_table_is_refused_by_name() {
    let fixture = Fixture::new("net-unreadable");
    // A directory at the file path opens but is not a regular file.
    fixture.dir("proc/net/route");
    let (status, line) = status_of(&fixture, "network");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe network refused=unreadable");
}

#[test]
fn a_malformed_route_table_is_unparseable_not_disconnected() {
    let fixture = Fixture::new("net-malformed");
    fixture.file("proc/net/route", "Iface\tDestination\tGateway\n");
    let (status, line) = status_of(&fixture, "network");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe network refused=unparseable");
}

#[test]
fn operstate_answers_only_when_the_route_table_is_absent() {
    let fixture = Fixture::new("net-operstate");
    fixture.file("proc/net/dev", "Inter-|   Receive  |  Transmit\n");
    fixture.file("sys/class/net/eth0/operstate", "up\n");
    let (status, line) = status_of(&fixture, "network");
    assert_eq!(status, Status::Connected);
    assert_eq!(line, "probe network status=connected");
}

#[test]
fn an_interface_scan_with_no_readable_state_is_refused() {
    let fixture = Fixture::new("net-operstate-unreadable");
    fixture.file("proc/net/dev", "Inter-|   Receive  |  Transmit\n");
    fixture.dir("sys/class/net/eth0/operstate");
    let (status, line) = status_of(&fixture, "network");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe network refused=unreadable");
}

// ---- audio ---------------------------------------------------------------

#[test]
fn a_card_is_pending_volume_not_a_mute_status() {
    // `#1078`: card presence is not an unmuted fact.
    let fixture = healthy("audio-card");
    let snapshot = fixture.snapshot();
    let record = snapshot.record("audio").expect("audio is in the contract");
    assert_eq!(record.status(), Status::Unknown);
    assert_eq!(
        snapshot.diagnostics().first().expect("audio line is first"),
        "probe audio pending=volume"
    );
}

#[test]
fn a_missing_card_list_is_refused_by_name() {
    let fixture = Fixture::new("audio-absent");
    let (status, line) = status_of(&fixture, "audio");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe audio refused=file-absent");
}

#[test]
fn a_card_list_read_whole_with_no_card_is_unobserved() {
    let fixture = Fixture::new("audio-empty");
    fixture.file("proc/asound/cards", "\n");
    let (status, line) = status_of(&fixture, "audio");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe audio unobserved=no-card");
}

#[test]
fn a_truncated_card_list_is_refused_not_parsed() {
    let fixture = Fixture::new("audio-truncated");
    fixture.file(
        "proc/asound/cards",
        &format!("{}{}", CARDS, "x".repeat(MAX_CARDS_BYTES)),
    );
    let (status, line) = status_of(&fixture, "audio");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe audio refused=truncated");
}

#[test]
fn a_card_list_without_a_card_line_is_unparseable() {
    let fixture = Fixture::new("audio-garbage");
    fixture.file("proc/asound/cards", " 0 [not a card\n");
    let (status, line) = status_of(&fixture, "audio");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe audio refused=unparseable");
}

#[test]
fn an_unreadable_card_list_is_refused_by_name() {
    let fixture = Fixture::new("audio-unreadable");
    fixture.dir("proc/asound/cards");
    let (status, line) = status_of(&fixture, "audio");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe audio refused=unreadable");
}

// ---- power ---------------------------------------------------------------

#[test]
fn charging_maps_to_charging() {
    let fixture = Fixture::new("power-charging");
    battery(&fixture, "BAT0", "42\n", "Charging\n");
    let (status, line) = status_of(&fixture, "power");
    assert_eq!(status, Status::Charging);
    assert_eq!(line, "probe power status=charging");
}

#[test]
fn discharging_maps_to_discharging() {
    let fixture = Fixture::new("power-discharging");
    battery(&fixture, "BAT0", "87\n", "Discharging\n");
    let (status, line) = status_of(&fixture, "power");
    assert_eq!(status, Status::Discharging);
    assert_eq!(line, "probe power status=discharging");
}

#[test]
fn full_is_fully_charged_not_unknown() {
    let fixture = Fixture::new("power-full");
    battery(&fixture, "BAT0", "100\n", "Full\n");
    let (status, line) = status_of(&fixture, "power");
    assert_eq!(status, Status::Full);
    assert_eq!(status.label(), "Fully charged");
    assert_eq!(line, "probe power status=full");
}

#[test]
fn not_charging_is_named_not_unknown() {
    let fixture = Fixture::new("power-not-charging");
    battery(&fixture, "BAT0", "79\n", "Not charging\n");
    let (status, line) = status_of(&fixture, "power");
    assert_eq!(status, Status::NotCharging);
    assert_eq!(status.label(), "Plugged in, not charging");
    assert_eq!(line, "probe power status=not_charging");
}

#[test]
fn kernel_unknown_is_unknown_and_named() {
    let fixture = Fixture::new("power-kernel-unknown");
    battery(&fixture, "BAT0", "55\n", "Unknown\n");
    let (status, line) = status_of(&fixture, "power");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe power unobserved=kernel-unknown");
}

#[test]
fn an_unlisted_kernel_word_is_unparseable() {
    let fixture = Fixture::new("power-unlisted");
    battery(&fixture, "BAT0", "55\n", "Overheating\n");
    let (status, line) = status_of(&fixture, "power");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe power refused=unparseable");
}

#[test]
fn a_host_without_a_battery_is_file_absent() {
    let fixture = Fixture::new("power-ac-only");
    fixture.file("sys/class/power_supply/AC/type", "Mains\n");
    let (status, line) = status_of(&fixture, "power");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe power refused=file-absent");
}

#[test]
fn a_truncated_power_listing_is_refused_not_no_battery() {
    let fixture = Fixture::new("power-listing-overflow");
    for index in 0..65 {
        fixture.dir(&format!("sys/class/power_supply/PS{index:02}"));
    }
    let (status, line) = status_of(&fixture, "power");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe power refused=truncated");
}

#[test]
fn a_battery_status_over_the_ceiling_is_refused() {
    let fixture = Fixture::new("power-status-truncated");
    battery(&fixture, "BAT0", "42\n", &format!("{}\n", "x".repeat(64)));
    let (status, line) = status_of(&fixture, "power");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe power refused=truncated");
}

#[test]
fn a_battery_whose_type_cannot_be_read_is_refused_not_no_battery() {
    let fixture = Fixture::new("power-type-unreadable");
    fixture.dir("sys/class/power_supply/BAT0/type");
    let (status, line) = status_of(&fixture, "power");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe power refused=unreadable");
}

// ---- invariants ----------------------------------------------------------

#[test]
fn every_refusal_is_unknown_and_never_a_positive_status() {
    let cases: Vec<(&str, Fixture)> = vec![
        ("truncated-route", {
            let fixture = Fixture::new("inv-truncated");
            fixture.file(
                "proc/net/route",
                &format!("{}{}", default_route("eth0"), "x".repeat(MAX_ROUTE_BYTES)),
            );
            fixture
        }),
        ("missing-everything", Fixture::new("inv-empty")),
        ("no-battery", {
            let fixture = Fixture::new("inv-ac");
            fixture.file("sys/class/power_supply/AC/type", "Mains\n");
            fixture
        }),
        ("full-battery", {
            let fixture = Fixture::new("inv-full");
            battery(&fixture, "BAT0", "100\n", "Full\n");
            fixture
        }),
    ];
    for (tag, fixture) in cases {
        let snapshot = fixture.snapshot();
        for record in snapshot.records() {
            if record.status().observed() {
                continue;
            }
            let line = snapshot
                .diagnostics()
                .into_iter()
                .find(|line| line.contains(record.domain()))
                .expect("a named outcome for every domain");
            assert!(
                line.contains("refused=")
                    || line.contains("unobserved=")
                    || line.contains("pending="),
                "{tag}: unknown status without a named outcome: {line}"
            );
        }
    }
}

#[test]
fn diagnostics_carry_one_line_per_domain_in_order() {
    let snapshot = healthy("diag-order").snapshot();
    assert_eq!(
        snapshot.diagnostics(),
        vec![
            "probe audio pending=volume".to_string(),
            "probe network status=connected".to_string(),
            "probe power status=discharging".to_string(),
        ]
    );
}

#[test]
fn a_device_link_inside_the_root_is_inside() {
    let fixture = Fixture::new("link-inside");
    fixture.dir("devices/BAT0");
    let paths = HostPaths::rooted(fixture.path("")).expect("root fixture");
    assert!(is_within(paths.root(), &fixture.path("devices/BAT0")));
}

#[test]
fn a_device_path_that_does_not_resolve_is_not_inside() {
    let fixture = Fixture::new("link-dangling");
    let paths = HostPaths::rooted(fixture.path("")).expect("root fixture");
    assert!(!is_within(paths.root(), &fixture.path("devices/BAT0")));
}

#[cfg(unix)]
#[test]
fn a_device_link_that_escapes_the_root_is_refused() {
    let fixture = Fixture::new("link-escape");
    let outside = Fixture::new("link-escape-target");
    battery(&outside, "BAT0", "42\n", "Charging\n");
    fixture.dir("sys/class/power_supply");
    std::os::unix::fs::symlink(
        outside.path("sys/class/power_supply/BAT0"),
        fixture.path("sys/class/power_supply/BAT0"),
    )
    .expect("create escaping link");
    let (status, line) = status_of(&fixture, "power");
    assert_eq!(status, Status::Unknown);
    assert_eq!(line, "probe power refused=file-absent");
}

#[cfg(unix)]
#[test]
fn a_device_link_into_the_root_is_followed() {
    // `/sys/class/power_supply/BAT0` is a symlink on a real host.
    let fixture = Fixture::new("link-follow");
    battery(&fixture, "BAT1", "42\n", "Charging\n");
    fixture.dir("sys/class/power_supply");
    std::os::unix::fs::symlink(
        fixture.path("sys/class/power_supply/BAT1"),
        fixture.path("sys/class/power_supply/BAT0"),
    )
    .expect("create in-root link");
    let (status, _) = status_of(&fixture, "power");
    assert_eq!(status, Status::Charging);
}

#[test]
fn every_refusal_name_is_the_closed_wire_token() {
    assert_eq!(Refusal::FileAbsent.as_str(), "file-absent");
    assert_eq!(Refusal::Truncated.as_str(), "truncated");
    assert_eq!(Refusal::Unreadable.as_str(), "unreadable");
    assert_eq!(Refusal::Unparseable.as_str(), "unparseable");
}
