//! Bounded, total host-status reader for Canopy quick controls.
//!
//! This crate is the Rust successor to
//! `canopy_features/quick_controls/host_status_provider.py`. It keeps the
//! provider's *decided* semantics — one independent reading per domain, a
//! closed reason vocabulary, no invented values — and fixes the two defects
//! that motivated the port:
//!
//! * every read is bounded by the bytes actually read, asking for `limit + 1`
//!   to prove truncation, and never by a `stat` size (sysfs reports 4 KiB for a
//!   five-byte attribute);
//! * a session type is never inferred. An unset `XDG_SESSION_TYPE` is reported
//!   as absent, not as `tty`, so an X11 session cannot be labelled a console.
//!
//! Every field is total: `present`, `absent`, `unreadable`, `unrecognised` and
//! `truncated` each have a defined wire value and a non-empty reason token.
//! Unknown values are JSON `null`; this crate never emits an empty string.
//!
//! The crate performs no writes and opens no socket. It does not read a clock
//! to decide a fact; the only clock it consults is the mixer deadline.
//! [`volume::MixerClient`] is the one place that starts a child: at most one
//! `wpctl` fork (two `pactl` forks on a host without `wpctl`) per refresh, with
//! a hard deadline, a captured-output cap, and a cached absence. Every other
//! read goes through [`read::read_bounded`], so `probe` and `--self-test` run
//! against a fixture tree with no real `/sys` or `/proc`.

#![forbid(unsafe_code)]
#![deny(missing_docs)]
#![deny(missing_debug_implementations)]

pub mod model;
pub mod parse;
pub mod quick_decide;
pub mod read;
mod selftest;
mod serialize;
pub mod snapshot;
pub mod volume;

pub use model::{
    AudioStatus, HostStatus, NetworkStatus, PowerState, PowerStatus, Reason, SessionStatus,
    SessionType, Signal, State, DOMAINS, SCHEMA,
};
pub use quick_decide::{
    decide, Decision, DecisionReason, HostInterfaces, ACTIONS, DOMAIN_CONTROL, PRIVILEGED_ACTIONS,
    SETTINGS_ACTION,
};
pub use read::{list_bounded, read_bounded, read_bounded_from, ListError, ReadError};
pub use volume::{MixerClient, VolumeReading, VolumeState};

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use model::push_note;
use parse::{parse_capacity, parse_card, parse_power_status, parse_route, RouteParse};

/// Maximum bytes read from `/proc/net/route`.
pub const MAX_ROUTE_BYTES: usize = 8192;
/// Maximum bytes read from `/proc/asound/cards`.
pub const MAX_CARDS_BYTES: usize = 4096;
/// Maximum bytes read from a network interface's `operstate`.
pub const MAX_OPERSTATE_BYTES: usize = 32;
/// Maximum bytes read from a power supply's `type`.
pub const MAX_TYPE_BYTES: usize = 32;
/// Maximum bytes read from a power supply's `capacity`.
pub const MAX_CAPACITY_BYTES: usize = 16;
/// Maximum bytes read from a power supply's `status`.
pub const MAX_STATUS_BYTES: usize = 32;
/// Maximum bytes read from the declared default-sink file.
pub const MAX_SINK_BYTES: usize = 256;
/// Maximum bytes read from the declared lock-signal file.
pub const MAX_LOCK_BYTES: usize = 32;
/// Maximum bytes accepted for one environment value.
pub const MAX_ENV_BYTES: usize = 64;
/// Maximum bytes read from the declared environment file.
pub const MAX_ENV_FILE_BYTES: usize = 4096;
/// Maximum directory entries inspected before a listing counts as truncated.
pub const MAX_DIR_ENTRIES: usize = 64;
/// Maximum network interfaces inspected for `operstate`.
pub const MAX_NET_INTERFACES: usize = 32;
/// Maximum power-supply devices inspected for a battery.
pub const MAX_POWER_DEVICES: usize = 8;
/// Maximum bytes of the emitted JSON document.
pub const MAX_JSON_BYTES: usize = 8192;

/// A configuration problem, before any file is opened.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ConfigError(String);

impl std::fmt::Display for ConfigError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.0)
    }
}

impl std::error::Error for ConfigError {}

/// Declared read-only inputs, rooted at one directory.
///
/// In production the root is `/`, so the paths are the real kernel locations.
/// A test or `--self-test` passes a fixture root and the crate reads only that
/// tree. The optional sink and lock inputs live at fixed relative locations
/// (`run/canopy/default-sink`, `run/canopy/session.lock`) so a caller never has
/// to guess where a trusted host placed them.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HostPaths {
    root: PathBuf,
}

impl HostPaths {
    /// Root the declared inputs at `root`, which must be an absolute path.
    pub fn rooted(root: impl Into<PathBuf>) -> Result<Self, ConfigError> {
        let root = root.into();
        read::validate_path(&root).map_err(ConfigError)?;
        Ok(HostPaths { root })
    }

    /// The root every derived path is joined onto.
    pub fn root(&self) -> &Path {
        &self.root
    }

    /// `/proc/net/route` under the root.
    pub fn proc_route(&self) -> PathBuf {
        self.root.join("proc").join("net").join("route")
    }

    /// `/proc/net/dev` under the root.
    pub fn proc_net_dev(&self) -> PathBuf {
        self.root.join("proc").join("net").join("dev")
    }

    /// `/sys/class/net` under the root.
    pub fn sys_class_net(&self) -> PathBuf {
        self.root.join("sys").join("class").join("net")
    }

    /// `/proc/asound/cards` under the root.
    pub fn proc_asound_cards(&self) -> PathBuf {
        self.root.join("proc").join("asound").join("cards")
    }

    /// `/sys/class/power_supply` under the root.
    pub fn sys_power_supply(&self) -> PathBuf {
        self.root.join("sys").join("class").join("power_supply")
    }

    /// Declared default-sink file under the root.
    pub fn default_sink(&self) -> PathBuf {
        self.root.join("run").join("canopy").join("default-sink")
    }

    /// Declared lock-signal file under the root.
    pub fn lock_signal(&self) -> PathBuf {
        self.root.join("run").join("canopy").join("session.lock")
    }
}

/// An explicit environment: either the process environment or a declared file.
///
/// Session facts are never read from the process unless the caller asks for it.
/// `from_file` keeps the load outcome as a note, so a missing declared file is
/// distinguishable from an empty one.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Environment {
    values: BTreeMap<String, String>,
    notes: Vec<Reason>,
}

impl Environment {
    /// An environment with no values and no load notes.
    pub fn empty() -> Self {
        Environment::default()
    }

    /// Build from explicit pairs. Later duplicates win.
    pub fn from_pairs<I, K, V>(pairs: I) -> Self
    where
        I: IntoIterator<Item = (K, V)>,
        K: Into<String>,
        V: Into<String>,
    {
        Environment {
            values: pairs
                .into_iter()
                .map(|(key, value)| (key.into(), value.into()))
                .collect(),
            notes: Vec::new(),
        }
    }

    /// Copy the `XDG_*` variables from the current process.
    ///
    /// `std::env::vars()` panics when any variable is not valid Unicode, so
    /// this walks `vars_os` instead: a variable whose name cannot be decoded
    /// cannot start with `XDG_` and is skipped, and an `XDG_*` value that
    /// cannot be decoded is preserved as a malformed note rather than
    /// aborting the whole document.
    pub fn from_process() -> Self {
        let mut environment = Environment::default();
        absorb_pairs(&mut environment, std::env::vars_os());
        environment
    }

    /// Load a `KEY=VALUE` file. A load failure is preserved as a note.
    pub fn from_file(path: &Path) -> Self {
        let mut environment = Environment::default();
        match read::read_bounded(path, MAX_ENV_FILE_BYTES) {
            Ok(text) => {
                for line in text.lines() {
                    let line = line.trim();
                    if line.is_empty() || line.starts_with('#') {
                        continue;
                    }
                    if let Some((key, value)) = line.split_once('=') {
                        environment
                            .values
                            .insert(key.trim().to_string(), value.trim().to_string());
                    }
                }
            }
            Err(error) => push_note(&mut environment.notes, Reason::from(error)),
        }
        environment
    }

    /// Look up one variable.
    pub fn get(&self, key: &str) -> Option<&str> {
        self.values.get(key).map(String::as_str)
    }

    /// Load problems, in discovery order.
    pub fn notes(&self) -> &[Reason] {
        &self.notes
    }
}

/// Copy decodable `XDG_*` pairs into `environment`, noting undecodable values.
fn absorb_pairs<I>(environment: &mut Environment, pairs: I)
where
    I: IntoIterator<Item = (std::ffi::OsString, std::ffi::OsString)>,
{
    for (key, value) in pairs {
        // A key that is not valid Unicode cannot be an `XDG_*` name, so it is
        // irrelevant rather than an error.
        let Some(key) = key.to_str() else {
            continue;
        };
        if !key.starts_with("XDG_") {
            continue;
        }
        match value.into_string() {
            Ok(value) => {
                environment.values.insert(key.to_string(), value);
            }
            // The session still has to answer. An undecodable declared value
            // is a malformed input, and the document already has a token for
            // that; it must not become a panic.
            Err(_) => push_note(&mut environment.notes, Reason::MalformedContent),
        }
    }
}

fn network_unavailable(reason: Reason) -> NetworkStatus {
    NetworkStatus {
        state: reason.state(),
        reason,
        connected: None,
        interface: None,
        signal: None,
        notes: Vec::new(),
    }
}

fn audio_unavailable(reason: Reason) -> AudioStatus {
    AudioStatus {
        state: reason.state(),
        reason,
        card_index: None,
        card_name: None,
        default_sink: None,
        notes: Vec::new(),
    }
}

fn power_unavailable(reason: Reason) -> PowerStatus {
    PowerStatus {
        state: reason.state(),
        reason,
        status: None,
        detail: None,
        percent: None,
        device: None,
        notes: Vec::new(),
    }
}

/// Read the four domains once, independently.
///
/// No domain can suppress another: a missing route table downgrades `network`
/// only, and every field in every domain is still emitted.
pub fn probe(paths: &HostPaths, environment: &Environment) -> HostStatus {
    HostStatus {
        network: probe_network(paths),
        audio: probe_audio(paths),
        power: probe_power(paths),
        session: probe_session(paths, environment),
    }
}

fn probe_network(paths: &HostPaths) -> NetworkStatus {
    match read::read_bounded(&paths.proc_route(), MAX_ROUTE_BYTES) {
        Ok(text) => match parse_route(&text) {
            RouteParse::Default(interface) => NetworkStatus {
                state: State::Present,
                reason: Reason::Ok,
                connected: Some(true),
                interface: Some(interface),
                signal: Some(Signal::Route),
                notes: Vec::new(),
            },
            RouteParse::NoDefault => NetworkStatus {
                state: State::Present,
                reason: Reason::Ok,
                connected: Some(false),
                interface: None,
                signal: Some(Signal::Route),
                notes: Vec::new(),
            },
            RouteParse::Malformed => network_unavailable(Reason::MalformedContent),
        },
        Err(ReadError::Absent) | Err(ReadError::Unreadable) | Err(ReadError::NotRegular) => {
            network_from_operstate(paths)
        }
        Err(other) => network_unavailable(Reason::from(other)),
    }
}

fn network_from_operstate(paths: &HostPaths) -> NetworkStatus {
    let (mut names, truncated) = match read::list_bounded(&paths.sys_class_net(), MAX_DIR_ENTRIES) {
        Ok(listing) => listing,
        Err(error) => return network_unavailable(Reason::from(error)),
    };
    if truncated {
        return network_unavailable(Reason::FileTooLarge);
    }
    names.sort();
    let mut readable = 0usize;
    for name in names
        .iter()
        .filter(|name| name.as_str() != "lo" && read::is_token(name, 15))
        .take(MAX_NET_INTERFACES)
    {
        let operstate = paths.sys_class_net().join(name).join("operstate");
        let Ok(state) = read::read_bounded(&operstate, MAX_OPERSTATE_BYTES) else {
            continue;
        };
        readable += 1;
        if state.trim() == "up" {
            return NetworkStatus {
                state: State::Present,
                reason: Reason::Ok,
                connected: Some(true),
                interface: Some(name.clone()),
                signal: Some(Signal::Operstate),
                notes: Vec::new(),
            };
        }
    }
    if readable == 0 {
        return network_unavailable(Reason::FileUnreadable);
    }
    NetworkStatus {
        state: State::Present,
        reason: Reason::Ok,
        connected: Some(false),
        interface: None,
        signal: Some(Signal::Operstate),
        notes: Vec::new(),
    }
}

fn probe_audio(paths: &HostPaths) -> AudioStatus {
    let text = match read::read_bounded(&paths.proc_asound_cards(), MAX_CARDS_BYTES) {
        Ok(text) => text,
        Err(ReadError::Absent) => return audio_unavailable(Reason::NoAudioCards),
        Err(other) => return audio_unavailable(Reason::from(other)),
    };
    let Some((card_index, card_name)) = parse_card(&text) else {
        return audio_unavailable(Reason::NoAudioCards);
    };
    let mut notes = Vec::new();
    let default_sink = match read::read_bounded(&paths.default_sink(), MAX_SINK_BYTES) {
        Ok(raw) => {
            let candidate = raw.trim();
            if read::is_token(candidate, 96) {
                Some(candidate.to_string())
            } else {
                push_note(&mut notes, Reason::MalformedContent);
                None
            }
        }
        Err(ReadError::Absent) => {
            push_note(&mut notes, Reason::NoDefaultSink);
            None
        }
        Err(other) => {
            push_note(&mut notes, Reason::from(other));
            None
        }
    };
    AudioStatus {
        state: State::Present,
        reason: Reason::Ok,
        card_index: Some(card_index),
        card_name: Some(card_name),
        default_sink,
        notes,
    }
}

fn probe_power(paths: &HostPaths) -> PowerStatus {
    let (mut names, truncated) =
        match read::list_bounded(&paths.sys_power_supply(), MAX_DIR_ENTRIES) {
            Ok(listing) => listing,
            Err(ListError::Absent) => return power_unavailable(Reason::NoBattery),
            Err(error) => return power_unavailable(Reason::from(error)),
        };
    names.sort();
    let candidates: Vec<&String> = names
        .iter()
        .filter(|name| read::is_token(name, 32))
        .collect();
    let over_candidates = candidates.len() > MAX_POWER_DEVICES;
    for name in candidates.iter().take(MAX_POWER_DEVICES) {
        let base = paths.sys_power_supply().join(name);
        // `/sys/class/power_supply/BAT0` is a symlink on a real host, so it is
        // followed while its target stays inside the declared tree; a fixture
        // link that escapes the root is skipped.
        if !read::is_within(paths.root(), &base) {
            continue;
        }
        let kind = match read::read_bounded(&base.join("type"), MAX_TYPE_BYTES) {
            Ok(kind) => kind,
            Err(_) => continue,
        };
        if !kind.trim().eq_ignore_ascii_case("battery") {
            continue;
        }
        return battery_reading(&base, name);
    }
    if truncated || over_candidates {
        // Entries exist beyond the bound, so "no battery" would be a guess.
        return power_unavailable(Reason::FileTooLarge);
    }
    power_unavailable(Reason::NoBattery)
}

fn battery_reading(base: &Path, device: &str) -> PowerStatus {
    let mut notes = Vec::new();
    let percent = match read::read_bounded(&base.join("capacity"), MAX_CAPACITY_BYTES) {
        Ok(raw) => {
            let (percent, note) = parse_capacity(&raw);
            if let Some(note) = note {
                push_note(&mut notes, note);
            }
            percent
        }
        Err(error) => {
            push_note(&mut notes, Reason::from(error));
            None
        }
    };
    let (status, detail) = match read::read_bounded(&base.join("status"), MAX_STATUS_BYTES) {
        Ok(raw) => {
            let (status, note) = parse_power_status(&raw);
            if let Some(note) = note {
                push_note(&mut notes, note);
            }
            let trimmed = raw.trim();
            let detail = if trimmed.is_empty() {
                None
            } else {
                Some(trimmed.to_string())
            };
            (status, detail)
        }
        Err(error) => {
            push_note(&mut notes, Reason::from(error));
            (PowerState::Unknown, None)
        }
    };
    PowerStatus {
        state: State::Present,
        reason: Reason::Ok,
        status: Some(status),
        detail,
        percent,
        device: Some(device.to_string()),
        notes,
    }
}

fn env_value<'a>(
    environment: &'a Environment,
    key: &str,
    notes: &mut Vec<Reason>,
) -> Option<&'a str> {
    let value = environment.get(key)?;
    if value.is_empty() {
        return None;
    }
    if value.len() > MAX_ENV_BYTES {
        push_note(notes, Reason::MalformedContent);
        return None;
    }
    if value.chars().any(|c| c.is_control()) {
        push_note(notes, Reason::MalformedContent);
        return None;
    }
    Some(value)
}

fn probe_session(paths: &HostPaths, environment: &Environment) -> SessionStatus {
    let mut notes = environment.notes().to_vec();

    let raw_type = env_value(environment, "XDG_SESSION_TYPE", &mut notes);
    let session_type = raw_type.and_then(|raw| {
        // A declared type is used verbatim or not at all: no trimming, no
        // guessing. Crucially, an unset type is never turned into `tty`.
        if raw.trim() != raw {
            push_note(&mut notes, Reason::MalformedContent);
            return None;
        }
        match SessionType::parse(&raw.to_ascii_lowercase()) {
            Some(kind) => Some(kind),
            None => {
                push_note(&mut notes, Reason::MalformedContent);
                None
            }
        }
    });

    if raw_type.is_none() {
        push_note(&mut notes, Reason::SessionUnset);
    }

    let seat = match env_value(environment, "XDG_SEAT", &mut notes) {
        Some(raw) if read::is_token(raw, 32) => Some(raw.to_string()),
        Some(_) => {
            push_note(&mut notes, Reason::MalformedContent);
            None
        }
        None => {
            push_note(&mut notes, Reason::SeatUnset);
            None
        }
    };

    let desktop = match env_value(environment, "XDG_CURRENT_DESKTOP", &mut notes) {
        Some(raw) => {
            let first = raw.split(':').next().unwrap_or(raw);
            if read::is_token(first, 32) {
                Some(first.to_string())
            } else {
                push_note(&mut notes, Reason::MalformedContent);
                None
            }
        }
        None => None,
    };

    let locked = match read::read_bounded(&paths.lock_signal(), MAX_LOCK_BYTES) {
        Ok(raw) => match raw.trim().to_ascii_lowercase().as_str() {
            "locked" => Some(true),
            "unlocked" => Some(false),
            _ => {
                push_note(&mut notes, Reason::MalformedContent);
                None
            }
        },
        Err(ReadError::Absent) => {
            push_note(&mut notes, Reason::NoLockSignal);
            None
        }
        Err(other) => {
            push_note(&mut notes, Reason::from(other));
            None
        }
    };

    let (state, reason) = match (raw_type, session_type) {
        (Some(_), Some(_)) => (State::Present, Reason::Ok),
        (Some(_), None) => (State::Unrecognised, Reason::MalformedContent),
        (None, _) => {
            // Nothing declared a type. If some other session fact is real, the
            // document still carries it, but the type stays null.
            let has_other = seat.is_some() || desktop.is_some() || locked.is_some();
            if has_other {
                (State::Present, Reason::Ok)
            } else {
                (State::Absent, Reason::SessionUnset)
            }
        }
    };

    SessionStatus {
        state,
        reason,
        session_type,
        seat,
        desktop,
        locked,
        notes,
    }
}

/// Run the built-in fixture check with no real `/sys` or `/proc`.
///
/// Builds a temporary tree, probes it, verifies the invariants that matter on
/// the wire and removes the tree. Returns the number of checks performed.
pub fn self_test() -> Result<usize, String> {
    selftest::run()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// An `OsString` this platform cannot decode as Unicode.
    fn undecodable() -> std::ffi::OsString {
        #[cfg(unix)]
        {
            use std::os::unix::ffi::OsStringExt;
            std::ffi::OsString::from_vec(vec![0xff, 0xfe])
        }
        #[cfg(windows)]
        {
            use std::os::windows::ffi::OsStringExt;
            // An unpaired surrogate is never valid UTF-16.
            std::ffi::OsString::from_wide(&[0xd800])
        }
    }

    #[test]
    fn an_undecodable_xdg_value_is_a_note_not_a_panic() {
        let mut environment = Environment::default();
        absorb_pairs(
            &mut environment,
            [(std::ffi::OsString::from("XDG_SESSION_TYPE"), undecodable())],
        );
        assert_eq!(environment.get("XDG_SESSION_TYPE"), None);
        assert_eq!(environment.notes(), &[Reason::MalformedContent]);
    }

    #[test]
    fn only_decodable_xdg_values_are_copied() {
        let mut environment = Environment::default();
        absorb_pairs(
            &mut environment,
            [
                (
                    std::ffi::OsString::from("XDG_SESSION_TYPE"),
                    std::ffi::OsString::from("wayland"),
                ),
                (
                    std::ffi::OsString::from("EDITOR"),
                    std::ffi::OsString::from("vi"),
                ),
            ],
        );
        assert_eq!(environment.get("XDG_SESSION_TYPE"), Some("wayland"));
        assert_eq!(environment.get("EDITOR"), None);
        assert!(environment.notes().is_empty());
    }
}
