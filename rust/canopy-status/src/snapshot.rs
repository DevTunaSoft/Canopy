//! `canopy-status probe`: the aggregate status document the panels already read.
//!
//! The wire shape is `StatusSnapshot.to_dict()` from
//! `canopy_features/quick_controls/status_contracts.py`, byte for byte:
//! `{"domains":{...},"source":"..."}` with exactly six keys per domain —
//! `domain`, `status`, `status_label`, `observed`, `detail_kind`,
//! `detail_value` — and nothing else. An extra key would be a contract field
//! no consumer reads, so this module emits only what `StatusRecord.to_dict()`
//! serializes.
//!
//! Every input is read whole, under a byte ceiling, through
//! [`crate::read::read_bounded`]: a read that returns more than its ceiling is
//! refused **by name** (`truncated`) instead of being parsed as a prefix. That
//! is the `#1070` defect — a truncated route table reported the host offline —
//! fixed where it belongs rather than in the C++ shell.
//!
//! Four refusals are named and never collapsed: `file-absent`, `truncated`,
//! `unreadable`, `unparseable`. A refused domain is `status: unknown` with
//! `observed: false`; it is never a confident wrong answer. The name travels on
//! stderr ([`Snapshot::diagnostics`]) because the JSON shape has no field for
//! it and this module will not invent one.
//!
//! # Schema versions
//!
//! The document declares the contract version that produced it, exactly once,
//! as the top-level integer `schema` ([`SCHEMA_VERSION`]). It is not repeated
//! per row: a row's shape is fixed by the version, and three copies of one
//! number would let a document disagree with itself.
//!
//! A consumer reads `schema` **before** any row and applies [`accept_schema`].
//! Three values are refused, each by name:
//!
//! * [`SchemaRefusal::Absent`] (`schema-absent`) — the document has no
//!   `schema` member. It was written before versioning, so its row vocabulary
//!   is not this reader's; an unknown row cannot be told from a missing one.
//! * [`SchemaRefusal::Older`] (`schema-older`) — the document declares a
//!   version older than this reader implements.
//! * [`SchemaRefusal::Newer`] (`schema-newer`) — the document declares a
//!   version this reader does not implement yet.
//!
//! Refusing is the same honesty rule `#1104` applied to absence: a consumer
//! that meets a document it cannot fully understand serves its own fallback
//! and says so, rather than applying the rows it recognises and guessing at
//! the rest. A partially-read document is a document that can report a status
//! no producer measured.
//!
//! A `schema` member that is not a non-negative integer is not a version at
//! all; the consumer's own JSON shape check refuses that document before this
//! gate sees it, so [`accept_schema`] only has to distinguish "declared" from
//! "absent". The gate is deliberately one function with one meaning: the
//! version this reader implements is the only value that returns `Ok`.
//!
//! Audio is card presence plus, when a caller threads one through, the
//! mixer's own reading. `status_contracts.KNOWN_STATUSES["audio"]` is
//! `{muted, unmuted, unknown}`, and neither mute state can be observed by
//! reading kernel files. [`probe`] therefore reports `unknown` with
//! `pending=volume` — the refusal to invent a state `#1078` recorded — and
//! [`probe_with`] may promote the row to `muted`/`unmuted` only from a
//! [`MixerClient`] reading that measured the sink. Card presence alone still
//! never produces a mute claim.

use std::path::Path;

use crate::model::PowerState;
use crate::parse::{parse_card, parse_power_status, parse_route, RouteParse};
use crate::read::{self, ListError, ReadError};
use crate::serialize::escape;
use crate::volume::{MixerClient, VolumeReading, VolumeState};
use crate::{
    HostPaths, MAX_CARDS_BYTES, MAX_DIR_ENTRIES, MAX_NET_INTERFACES, MAX_OPERSTATE_BYTES,
    MAX_POWER_DEVICES, MAX_ROUTE_BYTES, MAX_STATUS_BYTES, MAX_TYPE_BYTES,
};

/// Trusted provenance token, from `host_status_producer.TRUSTED_SOURCES`.
///
/// The probe is the host-side producer of this document; `host-status-file` is
/// the existing token that names a trusted host-produced status document. No
/// new token is added, because the Python allowlist is not this change's to
/// widen.
pub const SOURCE: &str = "host-status-file";

/// Domain order fixed by `status_contracts.DOMAINS`.
pub const DOMAINS: [&str; 3] = ["audio", "network", "power"];

/// Contract version of the probe document.
///
/// Bumped only when a row's meaning changes. `1` is the row contract `#1104`
/// shipped: the rows, their keys and their tokens are exactly the ones
/// `StatusRecord.to_dict()` has always serialized. The version member itself is
/// new and changes no row. A consumer must refuse a document whose `schema` is
/// not exactly this value — see [`accept_schema`] and the module documentation.
pub const SCHEMA_VERSION: u8 = 1;

/// Why a consumer refused a document before reading any row.
///
/// Every variant is a refusal: there is no "read it anyway" outcome, because
/// a document a consumer only partly understands is a document that can
/// report a status no producer measured.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SchemaRefusal {
    /// No `schema` member: the document predates versioning.
    Absent,
    /// The declared version is older than [`SCHEMA_VERSION`].
    Older,
    /// The declared version is newer than [`SCHEMA_VERSION`].
    Newer,
}

impl SchemaRefusal {
    /// Stable token a consumer names the refusal with.
    pub const fn as_str(self) -> &'static str {
        match self {
            SchemaRefusal::Absent => "schema-absent",
            SchemaRefusal::Older => "schema-older",
            SchemaRefusal::Newer => "schema-newer",
        }
    }
}

impl std::fmt::Display for SchemaRefusal {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(self.as_str())
    }
}

/// Admit or refuse a document by the version it declares.
///
/// This is the whole reader contract: the only accepted value is
/// [`SCHEMA_VERSION`]. `declared` is the document's `schema` member as the
/// consumer's JSON parser read it; `None` means the member is absent, which is
/// itself a refusal. A consumer calls this **before** it reads a row.
pub fn accept_schema(declared: Option<u64>) -> Result<(), SchemaRefusal> {
    match declared {
        None => Err(SchemaRefusal::Absent),
        Some(version) if version == u64::from(SCHEMA_VERSION) => Ok(()),
        Some(version) if version > u64::from(SCHEMA_VERSION) => Err(SchemaRefusal::Newer),
        Some(_) => Err(SchemaRefusal::Older),
    }
}

/// Byte cap matching `status_contracts.MAX_JSON_BYTES`.
pub const MAX_JSON_BYTES: usize = 4096;

/// Byte ceiling for `/proc/net/dev`.
///
/// Header plus one line per interface; a host with more than ~160 interfaces
/// would exceed it, and then the read is refused rather than truncated.
pub const MAX_DEV_BYTES: usize = 16 * 1024;

/// Why a domain's input was refused. Every name is a closed wire token.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Refusal {
    /// Nothing exists at the declared path.
    FileAbsent,
    /// The input was larger than its ceiling; the prefix was not parsed.
    Truncated,
    /// The input exists but could not be opened, or is not a regular file.
    Unreadable,
    /// The input was read whole but does not match the accepted shape.
    Unparseable,
}

impl Refusal {
    /// Stable token used on stderr.
    pub const fn as_str(self) -> &'static str {
        match self {
            Refusal::FileAbsent => "file-absent",
            Refusal::Truncated => "truncated",
            Refusal::Unreadable => "unreadable",
            Refusal::Unparseable => "unparseable",
        }
    }
}

impl From<ReadError> for Refusal {
    fn from(error: ReadError) -> Self {
        match error {
            ReadError::Absent => Refusal::FileAbsent,
            // A symlink, directory or device is an unreadable input here: the
            // contract has no separate name for "wrong kind of object".
            ReadError::Unreadable | ReadError::NotRegular => Refusal::Unreadable,
            ReadError::TooLarge => Refusal::Truncated,
            ReadError::Malformed => Refusal::Unparseable,
        }
    }
}

impl From<ListError> for Refusal {
    fn from(error: ListError) -> Self {
        match error {
            ListError::Absent => Refusal::FileAbsent,
            ListError::Unreadable => Refusal::Unreadable,
        }
    }
}

/// The status vocabulary of `status_contracts.KNOWN_STATUSES` plus `unknown`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Status {
    /// Network: a default route was found.
    Connected,
    /// Network: the whole route table was read and carries no default route.
    Disconnected,
    /// Audio: reserved for a real mute observation; this probe cannot emit it.
    Muted,
    /// Audio: reserved for a real mute observation; this probe cannot emit it.
    Unmuted,
    /// Power: the kernel said `Charging`.
    Charging,
    /// Power: the kernel said `Discharging`.
    Discharging,
    /// Power: the kernel said `Full` — plugged in and topped off.
    Full,
    /// Power: the kernel said `Not charging` — on mains, held below full.
    NotCharging,
    /// No trusted status token was observed.
    Unknown,
}

impl Status {
    /// Stable wire token.
    pub const fn as_str(self) -> &'static str {
        match self {
            Status::Connected => "connected",
            Status::Disconnected => "disconnected",
            Status::Muted => "muted",
            Status::Unmuted => "unmuted",
            Status::Charging => "charging",
            Status::Discharging => "discharging",
            Status::Full => "full",
            Status::NotCharging => "not_charging",
            Status::Unknown => "unknown",
        }
    }

    /// Fixed label from `quick_controls_state.STATUS_LABELS`. Never composed.
    pub const fn label(self) -> &'static str {
        match self {
            Status::Connected => "Connected",
            Status::Disconnected => "Not connected",
            Status::Muted => "Muted",
            Status::Unmuted => "Sound on",
            Status::Charging => "Charging",
            Status::Discharging => "On battery",
            Status::Full => "Fully charged",
            Status::NotCharging => "Plugged in, not charging",
            Status::Unknown => "Unknown \u{2014} no host status",
        }
    }

    /// True only when a real status token was observed.
    pub const fn observed(self) -> bool {
        !matches!(self, Status::Unknown)
    }
}

/// What the probe actually established for one domain.
///
/// [`DomainReport`] derives [`Status`] from this, so a refusal can never be
/// paired with a positive status.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Outcome {
    /// A contract status was observed.
    Status(Status),
    /// The read was refused; the status is `unknown`.
    Refused(Refusal),
    /// Audio: a card exists, but mute/volume is not observable from a file.
    PendingVolume,
    /// Audio: the card list was read whole and names no card.
    NoCard,
    /// Audio: a mixer was threaded through and named this outcome.
    ///
    /// `muted`/`unmuted` are the only variants that carry a measured
    /// percentage; every other name is a gap and leaves both detail fields
    /// null.
    Volume(VolumeState),
    /// Power: the kernel said `Unknown`.
    KernelUnknown,
}

impl Outcome {
    /// The `class=token` half of this domain's stderr diagnostic line.
    pub fn diagnostic(self) -> String {
        match self {
            Outcome::Status(Status::Connected) => "status=connected".to_string(),
            Outcome::Status(Status::Disconnected) => "status=disconnected".to_string(),
            Outcome::Status(Status::Muted) => "status=muted".to_string(),
            Outcome::Status(Status::Unmuted) => "status=unmuted".to_string(),
            Outcome::Status(Status::Charging) => "status=charging".to_string(),
            Outcome::Status(Status::Discharging) => "status=discharging".to_string(),
            Outcome::Status(Status::Full) => "status=full".to_string(),
            Outcome::Status(Status::NotCharging) => "status=not_charging".to_string(),
            Outcome::Status(Status::Unknown) => "unobserved=none".to_string(),
            Outcome::Refused(Refusal::FileAbsent) => "refused=file-absent".to_string(),
            Outcome::Refused(Refusal::Truncated) => "refused=truncated".to_string(),
            Outcome::Refused(Refusal::Unreadable) => "refused=unreadable".to_string(),
            Outcome::Refused(Refusal::Unparseable) => "refused=unparseable".to_string(),
            Outcome::PendingVolume => "pending=volume".to_string(),
            Outcome::NoCard => "unobserved=no-card".to_string(),
            Outcome::Volume(state) => format!("volume={}", state.as_str()),
            Outcome::KernelUnknown => "unobserved=kernel-unknown".to_string(),
        }
    }

    fn status(self) -> Status {
        match self {
            Outcome::Status(status) => status,
            Outcome::Volume(VolumeState::Muted) => Status::Muted,
            Outcome::Volume(VolumeState::Unmuted) => Status::Unmuted,
            _ => Status::Unknown,
        }
    }
}

/// One domain row: its name, the status the contract sees, why, and the one
/// detail pair the contract allows (`volume` plus a 0..=100 percentage).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct DomainReport {
    domain: &'static str,
    status: Status,
    outcome: Outcome,
    detail_kind: Option<&'static str>,
    detail_value: Option<u8>,
}

impl DomainReport {
    fn new(domain: &'static str, outcome: Outcome) -> Self {
        DomainReport {
            domain,
            status: outcome.status(),
            outcome,
            detail_kind: None,
            detail_value: None,
        }
    }

    /// An audio row carrying a measured volume.
    ///
    /// The detail fields are set only for `muted`/`unmuted`, where the mixer
    /// actually reported a percentage; every gap leaves both `null`, so the
    /// row degrades to the card fact instead of inventing `Volume 0%`.
    fn audio(reading: VolumeReading) -> Self {
        let outcome = Outcome::Volume(reading.state);
        DomainReport {
            domain: "audio",
            status: outcome.status(),
            outcome,
            detail_kind: reading.detail_kind(),
            detail_value: reading.detail_value(),
        }
    }

    /// Contract domain name.
    pub const fn domain(&self) -> &'static str {
        self.domain
    }

    /// The status this row carries on the wire.
    pub const fn status(&self) -> Status {
        self.status
    }

    /// Why the row carries that status.
    pub const fn outcome(&self) -> Outcome {
        self.outcome
    }

    /// `Some("volume")` only when a mixer measured a percentage.
    pub const fn detail_kind(&self) -> Option<&'static str> {
        self.detail_kind
    }

    /// The measured percentage, or `None`. A gap never publishes a number.
    pub const fn detail_value(&self) -> Option<u8> {
        self.detail_value
    }
}

/// One contract document: `source` plus exactly three ordered domain rows.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Snapshot {
    source: &'static str,
    records: [DomainReport; 3],
}

impl Snapshot {
    /// Assemble the three rows in the contract's fixed order.
    pub fn new(audio: DomainReport, network: DomainReport, power: DomainReport) -> Self {
        debug_assert_eq!(audio.domain(), DOMAINS[0]);
        debug_assert_eq!(network.domain(), DOMAINS[1]);
        debug_assert_eq!(power.domain(), DOMAINS[2]);
        Snapshot {
            source: SOURCE,
            records: [audio, network, power],
        }
    }

    /// Provenance token carried on the wire.
    pub const fn source(&self) -> &'static str {
        self.source
    }

    /// The contract version this document declares, once, at the top level.
    pub const fn schema(&self) -> u8 {
        SCHEMA_VERSION
    }

    /// The three rows, in contract order.
    pub fn records(&self) -> &[DomainReport; 3] {
        &self.records
    }

    /// One row for `domain`, if the name is in the contract.
    pub fn record(&self, domain: &str) -> Option<&DomainReport> {
        self.records.iter().find(|record| record.domain == domain)
    }

    /// Serialize the document exactly as `StatusSnapshot.to_json_bytes()` does,
    /// plus the leading `schema` member this contract version adds: compact,
    /// sorted keys, ASCII-only.
    pub fn to_json(&self) -> String {
        let mut out = String::from("{\"schema\":");
        out.push_str(&self.schema().to_string());
        out.push_str(",\"domains\":{");
        for (index, record) in self.records.iter().enumerate() {
            if index > 0 {
                out.push(',');
            }
            // Sorted key order: detail_kind, detail_value, domain, observed,
            // status, status_label. A detail value exists only when a mixer
            // measured it; a row without one emits both fields as literal
            // null, because a value no probe measured is the `#1078` defect.
            out.push('"');
            out.push_str(record.domain);
            out.push_str("\":{\"detail_kind\":");
            out.push_str(&detail_kind(record.detail_kind));
            out.push_str(",\"detail_value\":");
            out.push_str(&detail_value(record.detail_value));
            out.push_str(",\"domain\":\"");
            out.push_str(record.domain);
            out.push_str("\",\"observed\":");
            out.push_str(if record.status.observed() {
                "true"
            } else {
                "false"
            });
            out.push_str(",\"status\":\"");
            out.push_str(record.status.as_str());
            out.push_str("\",\"status_label\":\"");
            out.push_str(&escape(record.status.label()));
            out.push_str("\"}");
        }
        out.push_str("},\"source\":\"");
        out.push_str(&escape(self.source));
        out.push_str("\"}");
        out
    }

    /// One stderr diagnostic line per domain, in contract order.
    ///
    /// The contract JSON has no field for a refusal name, so the name is
    /// reported here instead of being dropped or invented as a wire field.
    pub fn diagnostics(&self) -> Vec<String> {
        self.records
            .iter()
            .map(|record| format!("probe {} {}", record.domain, record.outcome.diagnostic()))
            .collect()
    }
}

/// The `detail_kind` JSON value: a quoted token, or `null`.
fn detail_kind(value: Option<&'static str>) -> String {
    match value {
        Some(kind) => format!("\"{}\"", escape(kind)),
        None => "null".to_string(),
    }
}

/// The `detail_value` JSON value: a bare integer, or `null`.
fn detail_value(value: Option<u8>) -> String {
    match value {
        Some(value) => value.to_string(),
        None => "null".to_string(),
    }
}

/// Read audio, network and power once each, independently.
///
/// This is the no-mixer document: audio is card presence only, so a card that
/// exists reports `pending=volume` and never a mute state (`#1078`). It is the
/// one entry point trunk's callers use; [`probe_with`] is the same pipeline
/// with an explicit mixer supplied.
pub fn probe(paths: &HostPaths) -> Snapshot {
    probe_with(paths, None)
}

/// The same probe with an explicit mixer.
///
/// `mixer` is `None` for the no-mixer path [`probe`] takes. `Some` consults
/// the client at most once, and only when a card exists; only a real
/// `muted`/`unmuted` reading sets the `volume` detail, and every gap leaves
/// both detail fields null. A mixer that did not measure the sink can never
/// produce a mute claim, so `#1078` still holds on this path.
pub fn probe_with(paths: &HostPaths, mixer: Option<&mut MixerClient>) -> Snapshot {
    Snapshot::new(
        probe_audio(paths, mixer),
        probe_network(paths),
        probe_power(paths),
    )
}

fn probe_audio(paths: &HostPaths, mixer: Option<&mut MixerClient>) -> DomainReport {
    match read::read_bounded(&paths.proc_asound_cards(), MAX_CARDS_BYTES) {
        Ok(text) => {
            let stripped = text.trim();
            // A real, empty list or the kernel's own no-cards marker is the
            // kernel's "no cards" answer, not a broken file.
            if stripped.is_empty() || stripped.eq_ignore_ascii_case("--- no soundcards ---") {
                return match mixer {
                    Some(_) => {
                        DomainReport::new("audio", Outcome::Volume(VolumeState::NoAudioCards))
                    }
                    None => DomainReport::new("audio", Outcome::NoCard),
                };
            }
            if parse_card(&text).is_some() {
                match mixer {
                    Some(mixer) => DomainReport::audio(mixer.read()),
                    None => DomainReport::new("audio", Outcome::PendingVolume),
                }
            } else {
                DomainReport::new("audio", Outcome::Refused(Refusal::Unparseable))
            }
        }
        // No card list at all is a refusal, not an observed "no cards": the
        // refusal names itself rather than being turned into a fact.
        Err(error) => DomainReport::new("audio", Outcome::Refused(Refusal::from(error))),
    }
}

fn probe_network(paths: &HostPaths) -> DomainReport {
    match read::read_bounded(&paths.proc_route(), MAX_ROUTE_BYTES) {
        Ok(text) => match parse_route(&text) {
            RouteParse::Default(_) => {
                DomainReport::new("network", Outcome::Status(Status::Connected))
            }
            RouteParse::NoDefault => {
                DomainReport::new("network", Outcome::Status(Status::Disconnected))
            }
            RouteParse::Malformed => {
                DomainReport::new("network", Outcome::Refused(Refusal::Unparseable))
            }
        },
        // `#1070`: a route table over its ceiling is refused, never parsed as a
        // prefix and never replaced by a weaker signal that would still answer
        // "connected" or "offline" from an input the probe did not read whole.
        Err(ReadError::TooLarge) => {
            DomainReport::new("network", Outcome::Refused(Refusal::Truncated))
        }
        Err(error) => {
            // No usable route table. `/proc/net/dev` must at least exist before
            // an interface state can be consulted, so a host with no `/proc/net`
            // at all is `file-absent` rather than an interface scan over nothing.
            match read::read_bounded(&paths.proc_net_dev(), MAX_DEV_BYTES) {
                Ok(_) => network_from_operstate(paths),
                Err(dev) => {
                    let named = if error == ReadError::Absent {
                        dev
                    } else {
                        error
                    };
                    DomainReport::new("network", Outcome::Refused(Refusal::from(named)))
                }
            }
        }
    }
}

fn network_from_operstate(paths: &HostPaths) -> DomainReport {
    let (mut names, truncated) = match read::list_bounded(&paths.sys_class_net(), MAX_DIR_ENTRIES) {
        Ok(listing) => listing,
        Err(error) => return DomainReport::new("network", Outcome::Refused(Refusal::from(error))),
    };
    if truncated {
        return DomainReport::new("network", Outcome::Refused(Refusal::Truncated));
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
            return DomainReport::new("network", Outcome::Status(Status::Connected));
        }
    }
    if readable == 0 {
        // Every interface state was unreadable: no fact, not "disconnected".
        return DomainReport::new("network", Outcome::Refused(Refusal::Unreadable));
    }
    DomainReport::new("network", Outcome::Status(Status::Disconnected))
}

fn probe_power(paths: &HostPaths) -> DomainReport {
    let (mut names, truncated) =
        match read::list_bounded(&paths.sys_power_supply(), MAX_DIR_ENTRIES) {
            Ok(listing) => listing,
            Err(error) => {
                return DomainReport::new("power", Outcome::Refused(Refusal::from(error)))
            }
        };
    // Entries exist beyond the bound, so "no battery" would be a guess.
    if truncated {
        return DomainReport::new("power", Outcome::Refused(Refusal::Truncated));
    }
    names.sort();
    let candidates: Vec<&String> = names
        .iter()
        .filter(|name| read::is_token(name, 32))
        .collect();
    if candidates.len() > MAX_POWER_DEVICES {
        return DomainReport::new("power", Outcome::Refused(Refusal::Truncated));
    }

    let mut unreadable_type = false;
    for name in candidates {
        let base = paths.sys_power_supply().join(name);
        // `/sys/class/power_supply/BAT0` is a symlink on a real host, so the
        // link is followed — but only while its target stays inside the
        // declared root, which keeps a hostile fixture from escaping it.
        if !read::is_within(paths.root(), &base) {
            continue;
        }
        let kind = match read::read_bounded(&base.join("type"), MAX_TYPE_BYTES) {
            Ok(kind) => kind,
            Err(_) => {
                unreadable_type = true;
                continue;
            }
        };
        if !kind.trim().eq_ignore_ascii_case("battery") {
            continue;
        }
        return battery_reading(&base);
    }
    if unreadable_type {
        // A candidate whose type could not be read is not "no battery".
        return DomainReport::new("power", Outcome::Refused(Refusal::Unreadable));
    }
    DomainReport::new("power", Outcome::Refused(Refusal::FileAbsent))
}

fn battery_reading(base: &Path) -> DomainReport {
    match read::read_bounded(&base.join("status"), MAX_STATUS_BYTES) {
        Ok(raw) => {
            let (state, note) = parse_power_status(&raw);
            let outcome = match (state, note) {
                (PowerState::Charging, _) => Outcome::Status(Status::Charging),
                (PowerState::Discharging, _) => Outcome::Status(Status::Discharging),
                // `Full` and `Not charging` are real kernel facts, so they
                // are named on the wire rather than folded into `unknown`.
                (PowerState::Full, _) => Outcome::Status(Status::Full),
                (PowerState::NotCharging, _) => Outcome::Status(Status::NotCharging),
                (PowerState::Unknown, None) => Outcome::KernelUnknown,
                // An unlisted or unprintable word, or a malformed attribute.
                (PowerState::Unknown, Some(_)) => Outcome::Refused(Refusal::Unparseable),
            };
            DomainReport::new("power", outcome)
        }
        Err(error) => DomainReport::new("power", Outcome::Refused(Refusal::from(error))),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_status_label_is_the_python_label() {
        for (status, label) in [
            (Status::Connected, "Connected"),
            (Status::Disconnected, "Not connected"),
            (Status::Muted, "Muted"),
            (Status::Unmuted, "Sound on"),
            (Status::Charging, "Charging"),
            (Status::Discharging, "On battery"),
            (Status::Full, "Fully charged"),
            (Status::NotCharging, "Plugged in, not charging"),
            (Status::Unknown, "Unknown \u{2014} no host status"),
        ] {
            assert_eq!(status.label(), label);
        }
    }

    #[test]
    fn only_a_real_status_token_is_observed() {
        assert!(Status::Connected.observed());
        assert!(Status::Discharging.observed());
        assert!(!Status::Unknown.observed());
    }

    #[test]
    fn a_refusal_always_carries_unknown() {
        for refusal in [
            Refusal::FileAbsent,
            Refusal::Truncated,
            Refusal::Unreadable,
            Refusal::Unparseable,
        ] {
            let report = DomainReport::new("power", Outcome::Refused(refusal));
            assert_eq!(report.status(), Status::Unknown);
            assert_eq!(
                report.outcome().diagnostic(),
                format!("refused={}", refusal.as_str()).as_str()
            );
        }
    }

    #[test]
    fn read_errors_map_to_the_four_names() {
        assert_eq!(Refusal::from(ReadError::Absent), Refusal::FileAbsent);
        assert_eq!(Refusal::from(ReadError::TooLarge), Refusal::Truncated);
        assert_eq!(Refusal::from(ReadError::Unreadable), Refusal::Unreadable);
        assert_eq!(Refusal::from(ReadError::NotRegular), Refusal::Unreadable);
        assert_eq!(Refusal::from(ReadError::Malformed), Refusal::Unparseable);
    }

    fn sample_snapshot() -> Snapshot {
        Snapshot::new(
            DomainReport::new("audio", Outcome::NoCard),
            DomainReport::new("network", Outcome::Status(Status::Connected)),
            DomainReport::new("power", Outcome::Refused(Refusal::FileAbsent)),
        )
    }

    #[test]
    fn the_document_declares_its_schema_once_and_first() {
        let document = sample_snapshot().to_json();
        assert!(
            document.starts_with("{\"schema\":1,\"domains\":{"),
            "the version leads the document: {document}"
        );
        // Once at the top level, never repeated per row.
        assert_eq!(document.matches("\"schema\"").count(), 1);
    }

    #[test]
    fn the_declared_version_is_a_stable_positive_integer() {
        // A version is a fixed point on the wire, not a computed value.
        assert_eq!(SCHEMA_VERSION, 1);
        assert_eq!(sample_snapshot().schema(), SCHEMA_VERSION);
    }

    #[test]
    fn only_the_implemented_version_is_admitted() {
        assert_eq!(accept_schema(Some(u64::from(SCHEMA_VERSION))), Ok(()));
        assert_eq!(accept_schema(Some(0)), Err(SchemaRefusal::Older));
        assert_eq!(accept_schema(Some(2)), Err(SchemaRefusal::Newer));
        assert_eq!(accept_schema(Some(u64::MAX)), Err(SchemaRefusal::Newer));
    }

    #[test]
    fn an_unversioned_document_is_refused_as_schema_absent() {
        // The document `#1104` shipped carries no `schema` member at all.
        let legacy = "{\"domains\":{},\"source\":\"host-status-file\"}";
        assert!(!legacy.contains("\"schema\""));
        let refusal = accept_schema(None).expect_err("an absent version is a refusal");
        assert_eq!(refusal, SchemaRefusal::Absent);
        assert_eq!(refusal.as_str(), "schema-absent");
        assert_eq!(refusal.to_string(), "schema-absent");
    }

    #[test]
    fn a_newer_document_is_refused_as_schema_newer() {
        let newer = u64::from(SCHEMA_VERSION) + 1;
        let refusal = accept_schema(Some(newer)).expect_err("a future version is a refusal");
        assert_eq!(refusal, SchemaRefusal::Newer);
        assert_eq!(refusal.as_str(), "schema-newer");
        // The two causes are never collapsed into one name.
        assert_ne!(refusal.as_str(), SchemaRefusal::Absent.as_str());
        assert_ne!(SchemaRefusal::Newer.as_str(), SchemaRefusal::Older.as_str());
    }

    #[test]
    fn every_schema_refusal_has_a_distinct_wire_token() {
        let tokens: Vec<&str> = [
            SchemaRefusal::Absent,
            SchemaRefusal::Older,
            SchemaRefusal::Newer,
        ]
        .iter()
        .map(|refusal| refusal.as_str())
        .collect();
        assert_eq!(
            tokens,
            vec!["schema-absent", "schema-older", "schema-newer"]
        );
        let mut unique = tokens.clone();
        unique.sort_unstable();
        unique.dedup();
        assert_eq!(unique.len(), tokens.len());
    }
}
