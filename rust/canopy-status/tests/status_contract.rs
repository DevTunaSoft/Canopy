//! Contract tests for the status document. Every test reads a fixture tree.

mod common;

use std::io::{self, Read};
use std::path::Path;

use canopy_status::read::{read_bounded, ReadError};
use canopy_status::{
    probe, read_bounded_from, Environment, HostPaths, PowerState, Reason, SessionType, State,
    SCHEMA,
};
use common::{battery, default_route, no_default_route, Fixture, CARDS};

fn assert_reason_text(reason: Reason) {
    assert!(
        !reason.as_str().is_empty(),
        "reason token must not be empty"
    );
    assert!(
        reason.as_str().len() <= 24,
        "reason token must stay bounded: {}",
        reason.as_str()
    );
}

#[test]
fn network_default_route_is_present() {
    let fixture = Fixture::new("net-route");
    fixture.file("proc/net/route", &default_route("wlan0"));
    let status = fixture.probe();
    assert_eq!(status.network.state, State::Present);
    assert_eq!(status.network.reason, Reason::Ok);
    assert_eq!(status.network.connected, Some(true));
    assert_eq!(status.network.interface.as_deref(), Some("wlan0"));
    assert_eq!(status.network.signal.map(|s| s.as_str()), Some("route"));
}

#[test]
fn network_no_default_route_is_disconnected_not_absent() {
    let fixture = Fixture::new("net-no-default");
    fixture.file("proc/net/route", &no_default_route("eth0"));
    let status = fixture.probe();
    assert_eq!(status.network.state, State::Present);
    assert_eq!(status.network.connected, Some(false));
    assert_eq!(status.network.interface, None);
}

#[test]
fn network_malformed_route_is_unrecognised() {
    let fixture = Fixture::new("net-malformed");
    fixture.file("proc/net/route", "this is not a route table\n");
    let status = fixture.probe();
    assert_eq!(status.network.state, State::Unrecognised);
    assert_eq!(status.network.reason, Reason::MalformedContent);
    assert_eq!(status.network.connected, None);
}

#[test]
fn network_route_absent_falls_back_to_operstate() {
    let fixture = Fixture::new("net-operstate");
    fixture.file("sys/class/net/lo/operstate", "unknown\n");
    fixture.file("sys/class/net/enp3s0/operstate", "up\n");
    let status = fixture.probe();
    assert_eq!(status.network.state, State::Present);
    assert_eq!(status.network.connected, Some(true));
    assert_eq!(status.network.interface.as_deref(), Some("enp3s0"));
    assert_eq!(status.network.signal.map(|s| s.as_str()), Some("operstate"));
}

#[test]
fn network_operstate_all_down_is_disconnected() {
    let fixture = Fixture::new("net-down");
    fixture.file("sys/class/net/enp3s0/operstate", "down\n");
    let status = fixture.probe();
    assert_eq!(status.network.state, State::Present);
    assert_eq!(status.network.connected, Some(false));
    assert_eq!(status.network.interface, None);
}

#[test]
fn network_all_inputs_absent_is_absent() {
    let fixture = Fixture::new("net-absent");
    let status = fixture.probe();
    assert_eq!(status.network.state, State::Absent);
    assert_eq!(status.network.reason, Reason::FileAbsent);
    assert_eq!(status.network.connected, None);
    assert_eq!(status.network.interface, None);
}

#[test]
fn network_route_over_the_byte_bound_is_truncated() {
    let fixture = Fixture::new("net-truncated");
    fixture.file("proc/net/route", &"x".repeat(9000));
    let status = fixture.probe();
    assert_eq!(status.network.state, State::Truncated);
    assert_eq!(status.network.reason, Reason::FileTooLarge);
}

#[test]
fn power_reports_all_five_kernel_statuses() {
    let cases = [
        ("Charging\n", PowerState::Charging, "charging"),
        ("Discharging\n", PowerState::Discharging, "discharging"),
        ("Full\n", PowerState::Full, "full"),
        ("Not charging\n", PowerState::NotCharging, "not-charging"),
        ("Unknown\n", PowerState::Unknown, "unknown"),
    ];
    for (raw, expected, token) in cases {
        let fixture = Fixture::new("power-five");
        battery(&fixture, "BAT0", "64\n", raw);
        let status = fixture.probe();
        assert_eq!(status.power.state, State::Present);
        assert_eq!(status.power.status, Some(expected));
        assert_eq!(
            status.power.status.map(|s| s.as_str()),
            Some(token),
            "status word {raw:?}"
        );
        assert_eq!(status.power.percent, Some(64));
        assert!(status.power.notes.is_empty(), "notes for {raw:?}");
    }
}

#[test]
fn power_absent_without_a_supply_directory() {
    let fixture = Fixture::new("power-absent");
    let status = fixture.probe();
    assert_eq!(status.power.state, State::Absent);
    assert_eq!(status.power.reason, Reason::NoBattery);
    assert_eq!(status.power.percent, None);
    assert_eq!(status.power.status, None);
}

#[test]
fn power_unrecognised_status_keeps_the_raw_detail() {
    let fixture = Fixture::new("power-unrecognised");
    battery(&fixture, "BAT0", "12\n", "Overheating\n");
    let status = fixture.probe();
    assert_eq!(status.power.state, State::Present);
    assert_eq!(status.power.status, Some(PowerState::Unknown));
    assert_eq!(status.power.detail.as_deref(), Some("Overheating"));
    assert!(status.power.notes.contains(&Reason::UnrecognisedStatus));
}

#[test]
fn power_capacity_out_of_range_is_null_with_a_reason() {
    let fixture = Fixture::new("power-range");
    battery(&fixture, "BAT0", "150\n", "Charging\n");
    let status = fixture.probe();
    assert_eq!(status.power.state, State::Present);
    assert_eq!(status.power.percent, None);
    assert!(status.power.notes.contains(&Reason::OutOfRange));
}

#[test]
fn power_capacity_malformed_is_null_with_a_reason() {
    let fixture = Fixture::new("power-malformed");
    battery(&fixture, "BAT0", "lots\n", "Charging\n");
    let status = fixture.probe();
    assert_eq!(status.power.percent, None);
    assert!(status.power.notes.contains(&Reason::MalformedContent));
}

#[test]
fn power_ignores_devices_that_are_not_batteries() {
    let fixture = Fixture::new("power-mains");
    fixture.file("sys/class/power_supply/AC0/type", "Mains\n");
    fixture.file("sys/class/power_supply/AC0/online", "1\n");
    let status = fixture.probe();
    assert_eq!(status.power.state, State::Absent);
    assert_eq!(status.power.reason, Reason::NoBattery);
}

#[test]
fn power_entry_overflow_is_truncated_not_no_battery() {
    let fixture = Fixture::new("power-overflow");
    for index in 0..70 {
        fixture.dir(&format!("sys/class/power_supply/DEV{index}"));
    }
    let status = fixture.probe();
    assert_eq!(status.power.state, State::Truncated);
    assert_eq!(status.power.reason, Reason::FileTooLarge);
}

#[test]
fn audio_present_with_default_sink() {
    let fixture = Fixture::new("audio-present");
    fixture.file("proc/asound/cards", CARDS);
    fixture.file("run/canopy/default-sink", "alsa_output.pci-0000_00_1f.3\n");
    let status = fixture.probe();
    assert_eq!(status.audio.state, State::Present);
    assert_eq!(status.audio.card_index, Some(0));
    assert_eq!(status.audio.card_name.as_deref(), Some("PCH"));
    assert_eq!(
        status.audio.default_sink.as_deref(),
        Some("alsa_output.pci-0000_00_1f.3")
    );
    assert!(status.audio.notes.is_empty());
}

#[test]
fn audio_missing_card_file_is_absent() {
    let fixture = Fixture::new("audio-absent");
    let status = fixture.probe();
    assert_eq!(status.audio.state, State::Absent);
    assert_eq!(status.audio.reason, Reason::NoAudioCards);
    assert_eq!(status.audio.card_name, None);
}

#[test]
fn audio_cards_without_a_sink_carry_a_note() {
    let fixture = Fixture::new("audio-no-sink");
    fixture.file("proc/asound/cards", CARDS);
    let status = fixture.probe();
    assert_eq!(status.audio.state, State::Present);
    assert_eq!(status.audio.default_sink, None);
    assert!(status.audio.notes.contains(&Reason::NoDefaultSink));
}

#[test]
fn audio_card_file_without_a_card_line_is_absent() {
    let fixture = Fixture::new("audio-no-line");
    fixture.file("proc/asound/cards", "--- no soundcards ---\n");
    let status = fixture.probe();
    assert_eq!(status.audio.state, State::Absent);
    assert_eq!(status.audio.reason, Reason::NoAudioCards);
}

#[test]
fn session_x11_is_not_reported_as_tty() {
    let fixture = Fixture::new("session-x11");
    let status = fixture.probe_env(&[
        ("XDG_SESSION_TYPE", "x11"),
        ("DISPLAY", ":0"),
        ("XDG_SEAT", "seat0"),
    ]);
    assert_eq!(status.session.state, State::Present);
    assert_eq!(status.session.session_type, Some(SessionType::X11));
    assert_ne!(status.session.session_type, Some(SessionType::Tty));
}

#[test]
fn session_tty_is_reported_only_when_declared() {
    let fixture = Fixture::new("session-tty");
    let status = fixture.probe_env(&[("XDG_SESSION_TYPE", "tty")]);
    assert_eq!(status.session.session_type, Some(SessionType::Tty));
}

#[test]
fn session_unset_is_absent_and_never_tty() {
    let fixture = Fixture::new("session-unset");
    // A graphical X11 environment with no XDG_SESSION_TYPE: the defect this
    // port exists to prevent is calling that a tty.
    let status = fixture.probe_env(&[("DISPLAY", ":0"), ("XDG_CURRENT_DESKTOP", "KDE")]);
    // A real desktop fact keeps the domain present, but the type itself is
    // absent and stays null rather than becoming `tty`.
    assert_eq!(status.session.state, State::Present);
    assert_eq!(status.session.reason, Reason::Ok);
    assert_eq!(status.session.session_type, None);
    assert!(status.session.notes.contains(&Reason::SessionUnset));
    assert!(status.session.desktop.is_some());
}

#[test]
fn session_with_no_facts_at_all_is_absent() {
    let fixture = Fixture::new("session-empty");
    let status = fixture.probe();
    assert_eq!(status.session.state, State::Absent);
    assert_eq!(status.session.reason, Reason::SessionUnset);
    assert_eq!(status.session.session_type, None);
}

#[test]
fn session_seat_and_lock_are_separate_fields() {
    let fixture = Fixture::new("session-seat");
    fixture.file("run/canopy/session.lock", "locked\n");
    let status = fixture.probe_env(&[
        ("XDG_SESSION_TYPE", "wayland"),
        ("XDG_SEAT", "seat0"),
        ("XDG_CURRENT_DESKTOP", "KDE:Plasma"),
    ]);
    assert_eq!(status.session.session_type, Some(SessionType::Wayland));
    assert_eq!(status.session.seat.as_deref(), Some("seat0"));
    assert_eq!(status.session.desktop.as_deref(), Some("KDE"));
    assert_eq!(status.session.locked, Some(true));
}

#[test]
fn session_unknown_type_is_unrecognised() {
    let fixture = Fixture::new("session-unknown");
    let status = fixture.probe_env(&[("XDG_SESSION_TYPE", "XWaylandZ")]);
    assert_eq!(status.session.state, State::Unrecognised);
    assert_eq!(status.session.reason, Reason::MalformedContent);
    assert_eq!(status.session.session_type, None);
}

#[test]
fn audio_unreadable_input_is_unreadable() {
    let fixture = Fixture::new("audio-unreadable");
    // A directory where the card list belongs: unreadable as a file on every
    // platform (open failure or non-regular target), but always a defined state.
    fixture.dir("proc/asound/cards");
    let status = fixture.probe();
    assert_eq!(status.audio.state, State::Unreadable);
    assert!(matches!(
        status.audio.reason,
        Reason::FileUnreadable | Reason::NotRegularFile
    ));
    assert_eq!(status.audio.card_name, None);
}

#[test]
fn session_missing_env_file_is_reported_and_still_total() {
    let fixture = Fixture::new("session-env-missing");
    let environment = Environment::from_file(&fixture.path("run/canopy/env"));
    let paths = HostPaths::rooted(fixture.path("")).expect("root");
    let status = probe(&paths, &environment);
    assert_eq!(status.session.state, State::Absent);
    assert_eq!(status.session.reason, Reason::SessionUnset);
    assert!(status.session.notes.contains(&Reason::FileAbsent));
    assert!(!status.to_json().contains("\"\""));
}

#[test]
fn session_reads_a_declared_env_file() {
    let fixture = Fixture::new("session-env-file");
    fixture.file(
        "run/canopy/env",
        "XDG_SESSION_TYPE=x11\nXDG_SEAT=seat1\nXDG_CURRENT_DESKTOP=GNOME\n",
    );
    let environment = Environment::from_file(&fixture.path("run/canopy/env"));
    let paths = HostPaths::rooted(fixture.path("")).expect("root");
    let status = probe(&paths, &environment);
    assert_eq!(status.session.session_type, Some(SessionType::X11));
    assert_eq!(status.session.seat.as_deref(), Some("seat1"));
}

#[test]
fn json_has_a_stable_schema_and_every_field() {
    let fixture = Fixture::new("json-shape");
    fixture.file("proc/net/route", &default_route("eth0"));
    fixture.file("proc/asound/cards", CARDS);
    fixture.file("run/canopy/default-sink", "sink0\n");
    battery(&fixture, "BAT0", "50\n", "Charging\n");
    let json = fixture
        .probe_env(&[("XDG_SESSION_TYPE", "x11"), ("XDG_SEAT", "seat0")])
        .to_json();

    assert!(json.starts_with(&format!("{{\"schema\":\"{SCHEMA}\",\"domains\":{{")));
    for key in [
        "\"domain\":\"network\"",
        "\"domain\":\"audio\"",
        "\"domain\":\"power\"",
        "\"domain\":\"session\"",
        "\"connected\":true",
        "\"interface\":\"eth0\"",
        "\"card_index\":0",
        "\"card_name\":\"PCH\"",
        "\"default_sink\":\"sink0\"",
        "\"status\":\"charging\"",
        "\"detail\":\"Charging\"",
        "\"percent\":50",
        "\"device\":\"BAT0\"",
        "\"session_type\":\"x11\"",
        "\"seat\":\"seat0\"",
        "\"notes\":[]",
    ] {
        assert!(json.contains(key), "missing {key} in {json}");
    }
    assert_eq!(json.matches("\"state\":").count(), 4);
    assert_eq!(json.matches("\"reason\":").count(), 4);
    assert!(json.ends_with('}'));
}

#[test]
fn json_never_contains_an_empty_string() {
    let fixture = Fixture::new("json-empty");
    let absent = fixture.probe().to_json();
    assert!(!absent.contains("\"\""), "absent document: {absent}");
    fixture.file("proc/net/route", &default_route("eth0"));
    let present = fixture.probe().to_json();
    assert!(!present.contains("\"\""), "present document: {present}");
}

#[test]
fn json_is_deterministic_for_the_same_tree() {
    let fixture = Fixture::new("json-deterministic");
    fixture.file("proc/net/route", &default_route("eth0"));
    assert_eq!(fixture.probe().to_json(), fixture.probe().to_json());
}

#[test]
fn empty_root_reports_every_domain_as_total() {
    let fixture = Fixture::new("empty-root");
    let status = fixture.probe();
    assert_eq!(status.network.state, State::Absent);
    assert_eq!(status.audio.state, State::Absent);
    assert_eq!(status.power.state, State::Absent);
    assert_eq!(status.session.state, State::Absent);
    for reason in [
        status.network.reason,
        status.audio.reason,
        status.power.reason,
        status.session.reason,
    ] {
        assert_reason_text(reason);
    }
    assert!(!status.to_json().contains("\"\""));
}

#[test]
fn read_rejects_a_parent_component_before_opening() {
    let fixture = Fixture::new("read-parent");
    let hostile = fixture.path("proc/net").join("..").join("route");
    assert_eq!(read_bounded(&hostile, 32), Err(ReadError::Unreadable));
}

#[test]
fn read_truncates_a_real_oversized_file() {
    let fixture = Fixture::new("read-oversized");
    fixture.file("proc/net/route", &"y".repeat(4096));
    assert_eq!(
        read_bounded(&fixture.path("proc/net/route"), 32),
        Err(ReadError::TooLarge)
    );
}

/// A sysfs attribute reports 4096 bytes of `st_size` and five bytes of content.
struct SysfsAttribute {
    payload: &'static [u8],
}

impl Read for SysfsAttribute {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        let count = self.payload.len().min(buffer.len());
        buffer[..count].copy_from_slice(&self.payload[..count]);
        self.payload = &self.payload[count..];
        Ok(count)
    }
}

#[test]
fn stat_size_4096_with_five_bytes_of_content_is_accepted() {
    // The C++ defect compared st_size (4096) against the limit before reading,
    // rejecting a value that was really five bytes. A byte bound reads the
    // five and only fails on the sixth byte.
    let mut attribute = SysfsAttribute { payload: b"up\r\n" };
    assert_eq!(
        read_bounded_from(&mut attribute, 32),
        Ok("up\r\n".to_string())
    );

    let mut short = SysfsAttribute { payload: b"1" };
    assert_eq!(read_bounded_from(&mut short, 5), Ok("1".to_string()));
}

#[test]
fn path_validation_refuses_the_root_itself_as_relative() {
    assert!(HostPaths::rooted(Path::new("relative/root")).is_err());
}
