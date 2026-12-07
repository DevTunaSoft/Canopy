//! The `--self-test` fixture: a complete tree in a temporary directory, so the
//! check runs with no real `/sys` or `/proc` and leaves nothing behind.

use std::fs;
use std::path::{Path, PathBuf};

use crate::model::{Reason, State};
use crate::{probe, Environment, HostPaths};

const ROUTE: &str =
    "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n\
eth0\t00000000\t0102A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n\
eth0\t0002A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n";
const CARDS: &str = " 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n                      HDA Intel PCH at 0xf7f10000 irq 30\n";

fn write(root: &Path, relative: &str, contents: &str) -> Result<(), String> {
    let path = root.join(relative.replace('/', std::path::MAIN_SEPARATOR_STR));
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .map_err(|error| format!("mkdir {}: {error}", parent.display()))?;
    }
    fs::write(&path, contents).map_err(|error| format!("write {}: {error}", path.display()))
}

fn check(condition: bool, message: &str) -> Result<usize, String> {
    if condition {
        Ok(1)
    } else {
        Err(format!("self-test failed: {message}"))
    }
}

pub(crate) fn run() -> Result<usize, String> {
    let root: PathBuf = std::env::temp_dir().join(format!(
        "canopy-status-selftest-{}-{:?}",
        std::process::id(),
        std::thread::current().id()
    ));
    let _ = fs::remove_dir_all(&root);
    let outcome = run_in(&root);
    let _ = fs::remove_dir_all(&root);
    outcome
}

fn run_in(root: &Path) -> Result<usize, String> {
    fs::create_dir_all(root).map_err(|error| format!("mkdir {}: {error}", root.display()))?;
    write(root, "proc/net/route", ROUTE)?;
    write(root, "proc/asound/cards", CARDS)?;
    write(root, "sys/class/power_supply/BAT0/type", "Battery\n")?;
    write(root, "sys/class/power_supply/BAT0/capacity", "87\n")?;
    write(root, "sys/class/power_supply/BAT0/status", "Discharging\n")?;
    write(
        root,
        "run/canopy/default-sink",
        "alsa_output.pci-0000_00_1f.3\n",
    )?;
    write(root, "run/canopy/session.lock", "unlocked\n")?;

    let paths = HostPaths::rooted(root).map_err(|error| error.to_string())?;
    let environment = Environment::from_pairs([
        ("XDG_SESSION_TYPE", "x11"),
        ("XDG_SEAT", "seat0"),
        ("XDG_CURRENT_DESKTOP", "X-Cinnamon"),
    ]);
    let status = probe(&paths, &environment);
    let json = status.to_json();

    let mut checks = 0usize;
    checks += check(
        json.contains(&format!("\"schema\":\"{}\"", crate::SCHEMA)),
        "the document carries the schema string",
    )?;
    for domain in crate::DOMAINS {
        checks += check(
            json.contains(&format!("\"domain\":\"{domain}\"")),
            "every domain is present",
        )?;
    }
    checks += check(!json.contains("\"\""), "no empty string on the wire")?;
    checks += check(
        json.len() <= crate::MAX_JSON_BYTES,
        "the document stays bounded",
    )?;

    checks += check(
        status.network.state == State::Present
            && status.network.connected == Some(true)
            && status.network.interface.as_deref() == Some("eth0"),
        "the default route answers as connected",
    )?;
    checks += check(
        status.audio.state == State::Present && status.audio.card_index == Some(0),
        "the ALSA card list answers",
    )?;
    checks += check(
        status.power.state == State::Present
            && status.power.percent == Some(87)
            && status.power.status.map(|state| state.as_str()) == Some("discharging"),
        "the battery answers with charge and status",
    )?;
    checks += check(
        status.session.state == State::Present
            && status.session.session_type.map(|kind| kind.as_str()) == Some("x11")
            && status.session.seat.as_deref() == Some("seat0")
            && status.session.locked == Some(false),
        "the session answers x11 / seat0 / unlocked",
    )?;
    checks += check(
        status.session.session_type.map(|kind| kind.as_str()) != Some("tty"),
        "an X11 session is never labelled tty",
    )?;

    // And the other end of the contract: an empty root is total, not empty.
    let empty_root = root.join("empty");
    fs::create_dir_all(&empty_root).map_err(|error| format!("mkdir: {error}"))?;
    let empty_paths = HostPaths::rooted(&empty_root).map_err(|error| error.to_string())?;
    let empty = probe(&empty_paths, &Environment::empty());
    let empty_json = empty.to_json();
    checks += check(
        empty.network.state == State::Absent && empty.network.reason == Reason::FileAbsent,
        "an empty root reports network absent",
    )?;
    checks += check(
        empty.power.state == State::Absent && empty.power.reason == Reason::NoBattery,
        "an empty root reports no battery rather than 0%",
    )?;
    checks += check(
        empty.session.state == State::Absent
            && empty.session.reason == Reason::SessionUnset
            && empty.session.session_type.is_none(),
        "an empty root never invents a session type",
    )?;
    checks += check(
        !empty_json.contains("\"\""),
        "absent fields are null, not empty",
    )?;
    Ok(checks)
}
