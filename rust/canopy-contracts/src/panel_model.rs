//! Pure join of host snapshot rows and remembered dismissals.
//!
//! Port of `canopy_features/notifications/panel_model.py`, the Python source
//! of truth for the Classic notification centre's panel model. The module
//! joins one bounded snapshot with the facts one dismissal store has already
//! decided — which identities it remembers, and what state it reports — and
//! returns exactly the rows the panel should draw. It touches no file,
//! socket, clock, process, environment, Qt object or QML.
//!
//! # What this module does NOT do
//!
//! * It does not persist a dismissal and it does not prune the store. The
//!   Python model's `dismiss()` half and its one prune at construction are
//!   host-side effects over a live store handle; here they stay with the
//!   caller. This module answers the render question only: given the rows,
//!   the store facts and the dismissed set, which rows render, with which
//!   identity, and with Dismiss available or a named reason why not.
//! * It does not read a snapshot in any of the Python shapes. A caller
//!   extracts the row sequence first and passes [`SnapshotRow`] values; see
//!   the divergence note on [`render_panel`].
//! * It does not draw pixels, wire QML, connect a daemon or claim visual
//!   acceptance. Those remain separate host-owned steps, exactly as in the
//!   reference.
//!
//! # Identity
//!
//! [`panel_identity`] is the single identity derivation, byte for byte the
//! reference's: the SHA-256 hex digest (64 lowercase hex characters) of the
//! domain-tagged, length-framed host id —
//! `sha256(b"canopy.notification.panel.v1\0" || decimal(len) || b":" || raw)`.
//! Text fields, timestamps and sequence numbers never enter the digest, so a
//! re-delivery or a sender text edit keeps the same identity and a dismissed
//! row stays dismissed. The digest is computed by the in-tree SHA-256 below,
//! in the same FIPS 180-4 shape `canopy-evidence` uses: this crate has no
//! dependencies, and adding one would be a supply-chain decision, not a
//! convenience. A byte-different digest here would silently resurrect every
//! dismissed row, so the unit tests pin the reference's published digests as
//! literals and the matrix test replays them through the public surface.
//!
//! # Where the port is narrower than the reference
//!
//! Python validates values at run time, so it can refuse a non-`str` id, a
//! non-`bool` writable flag, a store handle missing a member, a getter that
//! raises, a hostile mapping whose `get` raises, a `bool` where an `int`
//! arrival was required, or a snapshot of an unrecognised shape. Rust's
//! types make most of those unrepresentable, so they have no runtime
//! counterpart here; the same callers are refused one layer earlier, at the
//! decoding boundary, by the type system instead of inside the join. The
//! facts that have no typed home — above all "asking the store raised" —
//! arrive on the sheet as stated facts ([`StoreFacts`], [`RenderContext`])
//! and the join follows the reference's branches on them verbatim. Each
//! such fact is named where it is declared.
//!
//! This is a validated shadow with no product caller yet: the compiled
//! panel still renders through its inert bridge stub, and the Python model
//! remains authoritative until a host wires this join in. Until then this
//! module exists so the shipped semantics have one testable owner beside
//! the Python.

use std::collections::HashSet;

/// Maximum rows considered from one snapshot, in snapshot order.
pub const MAX_ROWS: usize = 200;

/// Maximum host id length, counted in chars.
pub const MAX_ID_CHARS: usize = 64;

/// Maximum host id length, counted in UTF-8 bytes. Both bounds apply: an id
/// of 33 two-byte chars passes the char bound and fails this one.
pub const MAX_ID_BYTES: usize = 64;

/// Maximum display length of the app field, counted in chars.
pub const MAX_APP_CHARS: usize = 64;

/// Maximum display length of the summary field, counted in chars.
pub const MAX_SUMMARY_CHARS: usize = 120;

/// Maximum display length of the body field, counted in chars.
pub const MAX_BODY_CHARS: usize = 280;

/// Maximum display length of the topic field, counted in chars.
pub const MAX_TOPIC_CHARS: usize = 64;

/// Maximum accepted arrival, an epoch second (`2100-01-01` UTC).
pub const MAX_ARRIVAL: i64 = 4_102_444_800;

/// The identity domain prefix, including its trailing NUL byte.
pub const IDENTITY_DOMAIN: &[u8] = b"canopy.notification.panel.v1\0";

/// Reason token when Dismiss is available: the empty string.
pub const REASON_NONE: &str = "";
/// Reason token when a structured row's id cannot identify it.
pub const REASON_IDENTITY_UNAVAILABLE: &str = "identity-unavailable";
/// Reason token when the row is not a structured row at all.
pub const REASON_MALFORMED_ROW: &str = "malformed-row";
/// Reason token when the store state makes dismissal unavailable.
pub const REASON_STORE_DEGRADED: &str = "store-degraded";

/// Why Dismiss is unavailable on one rendered row.
///
/// The variants carry the reference's `REASON_*` tokens; `Available` carries
/// the empty token, exactly like the reference.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Reason {
    /// Dismiss is available; the token is the empty string.
    Available,
    /// The row is structured but its id cannot identify a notification.
    IdentityUnavailable,
    /// The row is not a mapping or a record object at all.
    MalformedRow,
    /// The store's state makes dismissal unavailable for every row.
    StoreDegraded,
}

impl Reason {
    /// The reference's reason token for this outcome.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Reason::Available => REASON_NONE,
            Reason::IdentityUnavailable => REASON_IDENTITY_UNAVAILABLE,
            Reason::MalformedRow => REASON_MALFORMED_ROW,
            Reason::StoreDegraded => REASON_STORE_DEGRADED,
        }
    }
}

/// The dismissal store's reported state, after the reference's probe.
///
/// The reference reports the raw handle state; the probe normalises a
/// healthy `missing` document to `ok`, and every unrecognised or malformed
/// report to `error`. Only `Ok` renders with dismissal available.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum StoreStatus {
    /// A usable store: `ok`, or the healthy empty `missing` document.
    Ok,
    /// The dismissal store is corrupt.
    Corrupt,
    /// The dismissal store file is too large.
    Oversized,
    /// The dismissal store could not be read.
    Unreadable,
    /// The dismissal store uses a newer schema.
    UnsupportedVersion,
    /// The dismissal store is read-only.
    ReadOnly,
    /// No dismissal store is connected.
    Unavailable,
    /// The store is unusable: an unrecognised state, a missing member, a
    /// non-boolean writable flag, a failed prune, or a raised query.
    Error,
}

impl StoreStatus {
    /// The reference's status token for this state.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            StoreStatus::Ok => "ok",
            StoreStatus::Corrupt => "corrupt",
            StoreStatus::Oversized => "oversized",
            StoreStatus::Unreadable => "unreadable",
            StoreStatus::UnsupportedVersion => "unsupported_version",
            StoreStatus::ReadOnly => "read_only",
            StoreStatus::Unavailable => "unavailable",
            StoreStatus::Error => "error",
        }
    }

    /// The one ASCII status line for a degraded state; empty when healthy.
    #[must_use]
    pub const fn status_line(self) -> &'static str {
        match self {
            StoreStatus::Ok => "",
            StoreStatus::Corrupt => "Dismissals unavailable - the dismissal store is corrupt",
            StoreStatus::Oversized => {
                "Dismissals unavailable - the dismissal store file is too large"
            }
            StoreStatus::Unreadable => {
                "Dismissals unavailable - the dismissal store could not be read"
            }
            StoreStatus::UnsupportedVersion => {
                "Dismissals unavailable - the dismissal store uses a newer schema"
            }
            StoreStatus::ReadOnly => "Dismissals unavailable - the dismissal store is read-only",
            StoreStatus::Unavailable => "Dismissals unavailable - no dismissal store is connected",
            StoreStatus::Error => "Dismissals unavailable - the dismissal store is unusable",
        }
    }

    /// The state a raw reported token normally denotes, if it denotes one.
    ///
    /// A healthy `missing` document normalises to `Ok`, as the probe does.
    /// `ReadOnly` is not reachable this way: the reference derives it from
    /// the writable flag, never from the status token, so a store reporting
    /// the token `read_only` is unrecognised and probes as `Error`.
    #[must_use]
    pub fn from_raw_token(token: &str) -> Option<StoreStatus> {
        match token {
            "ok" | "missing" => Some(StoreStatus::Ok),
            "corrupt" => Some(StoreStatus::Corrupt),
            "oversized" => Some(StoreStatus::Oversized),
            "unreadable" => Some(StoreStatus::Unreadable),
            "unsupported_version" => Some(StoreStatus::UnsupportedVersion),
            "unavailable" => Some(StoreStatus::Unavailable),
            "error" => Some(StoreStatus::Error),
            _ => None,
        }
    }
}

/// Whether this value is a structured row or not a row at all.
///
/// The reference decides this by shape: a mapping is structured, a record
/// object carrying at least one of the row fields (`id`, `title`, `body`,
/// `source`, `topic`) is structured, and plain scalars (including `str`,
/// whose `title` method would otherwise masquerade as a field) are not.
/// That shape verdict has no typed counterpart; the caller states it here.
///
/// The verdict selects only the reason token when the row's id cannot
/// identify it (`malformed-row` versus `identity-unavailable`). It does
/// not gate field reading: the reference reads every stated field for
/// every row through `_safe_field` (`panel_model.py:343-350`), and a
/// malformed record can still carry renderable `app`/`arrival` values
/// (`panel_model.py:496-504`). A plain scalar used as a row states every
/// field absent, so it still renders empty.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum RowKind {
    /// A mapping or record row; its fields are read as stated.
    Structured,
    /// Not a row at all; only the reason token differs, fields still read.
    Malformed,
}

/// One snapshot row as stated facts.
///
/// `None` for a text field means the field was absent or not text; the join
/// renders it empty, exactly as the reference's non-`str` branch does. The
/// one place absence is observable beyond rendering empty is the app field:
/// only a non-`str` app (here, `None`) falls back to `source`; a legitimately
/// empty app string never falls back. Every stated field is read for every
/// row, structured or malformed alike, mirroring `_safe_field`
/// (`panel_model.py:343-350`) as `render` applies it (`panel_model.py:496-504`).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SnapshotRow<'a> {
    /// Whether this value is a structured row at all.
    pub kind: RowKind,
    /// The host event id; the only identity input, when present.
    pub id: Option<&'a str>,
    /// The display sender, when the row carries it in `app`.
    pub app: Option<&'a str>,
    /// The display sender fallback, when `app` is absent or not text.
    pub source: Option<&'a str>,
    /// The summary text.
    pub title: Option<&'a str>,
    /// The body text.
    pub body: Option<&'a str>,
    /// The topic text.
    pub topic: Option<&'a str>,
    /// The arrival epoch second, when the row carries a valid one.
    pub arrival: Option<i64>,
}

impl<'a> SnapshotRow<'a> {
    /// A value that is not a structured row at all.
    #[must_use]
    pub const fn malformed() -> Self {
        SnapshotRow {
            kind: RowKind::Malformed,
            id: None,
            app: None,
            source: None,
            title: None,
            body: None,
            topic: None,
            arrival: None,
        }
    }
}

/// The store facts the join branches on, stated by the caller.
///
/// The reference reads these from a live handle and records one init state
/// at construction. Here each fact is a field, because a Rust caller has
/// already crossed the boundary where the reference's failure shapes —
/// a missing handle, a missing member, a raised prune — can still be
/// observed and stated. The probe in [`render_panel`] applies the
/// reference's order: no store, then a failed prune, then the reported
/// status, then the writable flag.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StoreFacts {
    /// Whether any store handle is connected at all.
    pub present: bool,
    /// Whether the one prune at construction raised.
    pub prune_failed: bool,
    /// The reported status token; `None` when the handle has no usable
    /// string status, which the probe treats as the `error` state.
    pub raw_status: Option<String>,
    /// The writable flag; `None` when it was not a boolean, which the probe
    /// treats as the `error` state.
    pub writable: Option<bool>,
    /// Whether the handle exposes a callable `is_dismissed` at all.
    pub has_is_dismissed: bool,
}

impl StoreFacts {
    /// Facts for a connected, usable store reporting `status`.
    #[must_use]
    pub fn usable(status: &str) -> Self {
        StoreFacts {
            present: true,
            prune_failed: false,
            raw_status: Some(status.to_owned()),
            writable: Some(true),
            has_is_dismissed: true,
        }
    }

    /// Facts for no connected store handle.
    #[must_use]
    pub const fn absent() -> Self {
        StoreFacts {
            present: false,
            prune_failed: false,
            raw_status: None,
            writable: None,
            has_is_dismissed: false,
        }
    }

    fn probe(&self) -> (StoreStatus, bool) {
        if !self.present {
            return (StoreStatus::Unavailable, false);
        }
        if self.prune_failed {
            return (StoreStatus::Error, false);
        }
        let Some(raw) = self.raw_status.as_deref() else {
            return (StoreStatus::Error, false);
        };
        match StoreStatus::from_raw_token(raw) {
            Some(StoreStatus::UnsupportedVersion) => (StoreStatus::UnsupportedVersion, false),
            Some(
                state @ (StoreStatus::Corrupt | StoreStatus::Oversized | StoreStatus::Unreadable),
            ) => (state, false),
            Some(StoreStatus::Ok) => match self.writable {
                Some(true) => {
                    if self.has_is_dismissed {
                        (StoreStatus::Ok, true)
                    } else {
                        (StoreStatus::Error, false)
                    }
                }
                Some(false) => (StoreStatus::ReadOnly, false),
                None => (StoreStatus::Error, false),
            },
            _ => (StoreStatus::Error, false),
        }
    }
}

/// The remaining sheet facts for one render: the remembered dismissals and
/// whether asking the store about them raised.
///
/// The dismissed set holds the 64-hex identities the store remembers,
/// exactly as `is_dismissed` would have answered `True` for them. The
/// reference discards every answer the moment one query raises and degrades
/// the whole view, so `query_failed` states that event; it only has an
/// effect when the reference would actually have queried, i.e. the store
/// probed usable and at least one candidate carried an identity.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RenderContext {
    /// The identities the store remembers as dismissed.
    pub dismissed: Vec<String>,
    /// Whether querying the store raised.
    pub query_failed: bool,
}

impl RenderContext {
    /// A context whose queries all answered: the given dismissed identities.
    #[must_use]
    pub fn new(dismissed: Vec<String>) -> Self {
        RenderContext {
            dismissed,
            query_failed: false,
        }
    }

    /// A context whose store queries raised.
    #[must_use]
    pub fn query_failed(dismissed: Vec<String>) -> Self {
        RenderContext {
            dismissed,
            query_failed: true,
        }
    }
}

/// One row the notification centre may draw.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PanelRow {
    /// The 64-hex dismissal identity, or `None` when it could not be
    /// computed from the row's id.
    pub identity: Option<String>,
    /// The clamped display sender.
    pub app: String,
    /// The clamped display summary.
    pub summary: String,
    /// The clamped display body.
    pub body: String,
    /// The clamped display topic.
    pub topic: String,
    /// The valid epoch-second arrival, or `None`.
    pub arrival: Option<i64>,
    /// Whether Dismiss may be offered for this row.
    pub dismiss_available: bool,
    /// Why Dismiss is unavailable; empty exactly when it is available.
    pub reason: Reason,
}

/// The whole rendered panel: ordered rows plus one store status line.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PanelView {
    /// The rows to draw, in snapshot order.
    pub rows: Vec<PanelRow>,
    /// The probed store state.
    pub status: StoreStatus,
    /// The one status line; empty exactly when the store is healthy.
    pub status_line: &'static str,
    /// Whether the view is degraded (any state other than `Ok`).
    pub degraded: bool,
    /// Whether the snapshot held more than [`MAX_ROWS`] rows.
    pub truncated: bool,
}

/// Returns the canonical 64-hex dismissal identity for one host row id.
///
/// `None` means the id cannot identify a notification — empty, over
/// [`MAX_ID_CHARS`] chars, over [`MAX_ID_BYTES`] UTF-8 bytes, or holding a
/// control character (`U+0000`–`U+001F`, `U+007F`) — and is a refusal, not
/// an alternative digest. Length-prefixing keeps the encoding injective, so
/// no id value can forge a component boundary.
#[must_use]
pub fn panel_identity(host_id: &str) -> Option<String> {
    if host_id.is_empty() || host_id.chars().count() > MAX_ID_CHARS {
        return None;
    }
    if host_id.chars().any(is_unsafe_char) {
        return None;
    }
    let raw = host_id.as_bytes();
    if raw.is_empty() || raw.len() > MAX_ID_BYTES {
        return None;
    }
    let mut payload: Vec<u8> = Vec::with_capacity(IDENTITY_DOMAIN.len() + raw.len() + 4);
    payload.extend_from_slice(IDENTITY_DOMAIN);
    payload.extend_from_slice(format!("{}:", raw.len()).as_bytes());
    payload.extend_from_slice(raw);
    Some(sha256_hex(&payload))
}

/// Whether `value` is exactly 64 lowercase hex characters.
///
/// This is the validity test the reference applies before offering a
/// dismissal: an uppercase digest, a short string, or a non-hex character
/// is not an identity it will act on.
#[must_use]
pub fn is_valid_identity(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

/// Joins one snapshot with the store facts and returns the rows to draw.
///
/// This is the reference's `render()` with the store handle replaced by its
/// stated facts ([`StoreFacts`], [`RenderContext`]); the branch order is the
/// reference's:
///
/// * at most the first [`MAX_ROWS`] rows are considered, in snapshot order;
/// * a row whose identity was already seen renders only at its first
///   occurrence; identity-less rows are never deduplicated;
/// * every stated field is read for every row, structured or malformed
///   alike — the shape verdict selects only the reason token, mirroring
///   `_safe_field` (`panel_model.py:343-350`) applied unconditionally in
///   `render` (`panel_model.py:496-504`);
/// * against a usable store, rows whose identity is in the dismissed set
///   are excluded; against a degraded store nothing is excluded and no
///   query is treated as having happened — except that a query failure the
///   caller states discards every answer and degrades the view, but only
///   when a query would actually have been made;
/// * a row's reason is the empty token when Dismiss is available, its own
///   identity failure when it has no identity, and `store-degraded`
///   otherwise.
///
/// Display strings are cleaned (control characters removed) and then
/// clamped to the model bounds; identity never depends on display text.
#[must_use]
pub fn render_panel(
    rows: &[SnapshotRow<'_>],
    store: &StoreFacts,
    ctx: &RenderContext,
) -> PanelView {
    let truncated = rows.len() > MAX_ROWS;
    let considered = &rows[..rows.len().min(MAX_ROWS)];

    let mut candidates: Vec<Candidate> = Vec::new();
    let mut seen: HashSet<String> = HashSet::new();
    for row in considered {
        // `panel_model.py:496-504`: every stated field is read for every
        // row; the shape verdict (`row.kind`) selects only the reason token
        // below, exactly as `structured` does at `panel_model.py:487-488`.
        // A malformed record can still carry renderable `app`/`arrival`.
        let identity = row.id.and_then(panel_identity);
        if let Some(identity_text) = identity.as_ref() {
            if !seen.insert(identity_text.clone()) {
                continue;
            }
        }
        let reason = if identity.is_some() {
            Reason::Available
        } else if row.kind == RowKind::Malformed {
            Reason::MalformedRow
        } else {
            Reason::IdentityUnavailable
        };
        let app_value = match row.app {
            Some(app) => Some(app),
            None => row.source,
        };
        candidates.push(Candidate {
            identity,
            app: clean_text(app_value, MAX_APP_CHARS),
            summary: clean_text(row.title, MAX_SUMMARY_CHARS),
            body: clean_text(row.body, MAX_BODY_CHARS),
            topic: clean_text(row.topic, MAX_TOPIC_CHARS),
            arrival: valid_arrival(row.arrival),
            reason,
        });
    }

    let (mut state, mut usable) = store.probe();
    let mut dismissed: HashSet<String> = HashSet::new();
    if usable {
        let queried_any = candidates.iter().any(|c| c.identity.is_some());
        if ctx.query_failed && queried_any {
            state = StoreStatus::Error;
            usable = false;
        } else {
            for candidate in &candidates {
                if let Some(identity) = candidate.identity.as_deref() {
                    if ctx.dismissed.iter().any(|d| d == identity) {
                        dismissed.insert(identity.to_owned());
                    }
                }
            }
        }
    }

    let mut rendered: Vec<PanelRow> = Vec::new();
    for candidate in candidates {
        if let Some(identity) = candidate.identity.as_deref() {
            if dismissed.contains(identity) {
                continue;
            }
        }
        let available = usable && candidate.identity.is_some();
        let reason = if available {
            Reason::Available
        } else if candidate.identity.is_none() {
            candidate.reason
        } else {
            Reason::StoreDegraded
        };
        rendered.push(PanelRow {
            identity: candidate.identity,
            app: candidate.app,
            summary: candidate.summary,
            body: candidate.body,
            topic: candidate.topic,
            arrival: candidate.arrival,
            dismiss_available: available,
            reason,
        });
    }

    let degraded = state != StoreStatus::Ok;
    PanelView {
        rows: rendered,
        status: state,
        status_line: if degraded {
            state.status_line()
        } else {
            REASON_NONE
        },
        degraded,
        truncated,
    }
}

#[derive(Debug, Clone)]
struct Candidate {
    identity: Option<String>,
    app: String,
    summary: String,
    body: String,
    topic: String,
    arrival: Option<i64>,
    reason: Reason,
}

fn is_unsafe_char(character: char) -> bool {
    matches!(character, '\u{0}'..='\u{1f}' | '\u{7f}')
}

fn clean_text(value: Option<&str>, limit: usize) -> String {
    let Some(value) = value else {
        return String::new();
    };
    if value.is_empty() || limit == 0 {
        return String::new();
    }
    let mut out = String::new();
    let mut kept = 0usize;
    for character in value.chars() {
        if is_unsafe_char(character) {
            continue;
        }
        if kept >= limit {
            break;
        }
        out.push(character);
        kept += 1;
    }
    out
}

fn valid_arrival(value: Option<i64>) -> Option<i64> {
    match value {
        Some(arrival) if (0..=MAX_ARRIVAL).contains(&arrival) => Some(arrival),
        _ => None,
    }
}

// ---------------------------------------------------------------------------
// In-tree SHA-256 (FIPS 180-4), the same shape `canopy-evidence` carries.
// One-shot over the short identity payload; incremental state is not needed
// here. It is not constant-time and must not be used for secrets.
// ---------------------------------------------------------------------------

const SHA256_K: [u32; 64] = [
    0x428a_2f98,
    0x7137_4491,
    0xb5c0_fbcf,
    0xe9b5_dba5,
    0x3956_c25b,
    0x59f1_11f1,
    0x923f_82a4,
    0xab1c_5ed5,
    0xd807_aa98,
    0x1283_5b01,
    0x2431_85be,
    0x550c_7dc3,
    0x72be_5d74,
    0x80de_b1fe,
    0x9bdc_06a7,
    0xc19b_f174,
    0xe49b_69c1,
    0xefbe_4786,
    0x0fc1_9dc6,
    0x240c_a1cc,
    0x2de9_2c6f,
    0x4a74_84aa,
    0x5cb0_a9dc,
    0x76f9_88da,
    0x983e_5152,
    0xa831_c66d,
    0xb003_27c8,
    0xbf59_7fc7,
    0xc6e0_0bf3,
    0xd5a7_9147,
    0x06ca_6351,
    0x1429_2967,
    0x27b7_0a85,
    0x2e1b_2138,
    0x4d2c_6dfc,
    0x5338_0d13,
    0x650a_7354,
    0x766a_0abb,
    0x81c2_c92e,
    0x9272_2c85,
    0xa2bf_e8a1,
    0xa81a_664b,
    0xc24b_8b70,
    0xc76c_51a3,
    0xd192_e819,
    0xd699_0624,
    0xf40e_3585,
    0x106a_a070,
    0x19a4_c116,
    0x1e37_6c08,
    0x2748_774c,
    0x34b0_bcb5,
    0x391c_0cb3,
    0x4ed8_aa4a,
    0x5b9c_ca4f,
    0x682e_6ff3,
    0x748f_82ee,
    0x78a5_636f,
    0x84c8_7814,
    0x8cc7_0208,
    0x90be_fffa,
    0xa450_6ceb,
    0xbef9_a3f7,
    0xc671_78f2,
];

const SHA256_INITIAL: [u32; 8] = [
    0x6a09_e667,
    0xbb67_ae85,
    0x3c6e_f372,
    0xa54f_f53a,
    0x510e_527f,
    0x9b05_688c,
    0x1f83_d9ab,
    0x5be0_cd19,
];

fn sha256_hex(data: &[u8]) -> String {
    let mut state = SHA256_INITIAL;
    let bit_length = (data.len() as u64).wrapping_mul(8);
    let mut padded: Vec<u8> = Vec::with_capacity(data.len() + 72);
    padded.extend_from_slice(data);
    padded.push(0x80);
    while padded.len() % 64 != 56 {
        padded.push(0);
    }
    padded.extend_from_slice(&bit_length.to_be_bytes());
    for chunk in padded.chunks_exact(64) {
        let mut block = [0_u8; 64];
        block.copy_from_slice(chunk);
        sha256_compress(&mut state, &block);
    }
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(64);
    for word in state.iter() {
        for byte in word.to_be_bytes() {
            out.push(char::from(DIGITS[usize::from(byte >> 4)]));
            out.push(char::from(DIGITS[usize::from(byte & 0x0f)]));
        }
    }
    out
}

fn sha256_compress(state: &mut [u32; 8], block: &[u8; 64]) {
    let mut schedule = [0_u32; 64];
    for (index, chunk) in block.chunks_exact(4).enumerate() {
        let mut word = [0_u8; 4];
        word.copy_from_slice(chunk);
        schedule[index] = u32::from_be_bytes(word);
    }
    for index in 16..64 {
        let s0 = schedule[index - 15].rotate_right(7)
            ^ schedule[index - 15].rotate_right(18)
            ^ (schedule[index - 15] >> 3);
        let s1 = schedule[index - 2].rotate_right(17)
            ^ schedule[index - 2].rotate_right(19)
            ^ (schedule[index - 2] >> 10);
        schedule[index] = schedule[index - 16]
            .wrapping_add(s0)
            .wrapping_add(schedule[index - 7])
            .wrapping_add(s1);
    }
    let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h] = *state;
    for index in 0..64 {
        let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
        let choice = (e & f) ^ ((!e) & g);
        let temp1 = h
            .wrapping_add(s1)
            .wrapping_add(choice)
            .wrapping_add(SHA256_K[index])
            .wrapping_add(schedule[index]);
        let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
        let majority = (a & b) ^ (a & c) ^ (b & c);
        let temp2 = s0.wrapping_add(majority);
        h = g;
        g = f;
        f = e;
        e = d.wrapping_add(temp1);
        d = c;
        c = b;
        b = a;
        a = temp1.wrapping_add(temp2);
    }
    let added = [a, b, c, d, e, f, g, h];
    for (value, addition) in state.iter_mut().zip(added.iter()) {
        *value = value.wrapping_add(*addition);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn row(id: Option<&str>) -> SnapshotRow<'_> {
        SnapshotRow {
            kind: RowKind::Structured,
            id,
            app: None,
            source: None,
            title: None,
            body: None,
            topic: None,
            arrival: None,
        }
    }

    #[test]
    fn known_identity_vectors() {
        assert_eq!(
            panel_identity("a").as_deref(),
            Some("f149257f04f9170376948bdb0d2a2df03c91e3bc0ed991fdfb7078b6ca0e3236")
        );
        assert_eq!(
            panel_identity("b").as_deref(),
            Some("ad8bdf1c01243985f7d21564ec04621275fbd81808338f3a88b244ef800efa2f")
        );
        assert_eq!(
            panel_identity("c").as_deref(),
            Some("5dda971d9224cc6af379c90cd070b94705cd593d260526894f9d7318d9ea9c06")
        );
        assert_eq!(
            panel_identity("d").as_deref(),
            Some("0ee83673cc6ce0c177ce336d329321a13f536b7286a5d96b3a52f2db5e21eefb")
        );
        assert_eq!(
            panel_identity("stable-id").as_deref(),
            Some("4492bfe40b6f11e7718e3bf0f62f410b3516bae5d3c497c1acb0e2542b399089")
        );
        assert_eq!(
            sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
        assert_eq!(
            sha256_hex(b""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
    }

    #[test]
    fn identity_refusals_match_the_reference_bounds() {
        assert_eq!(panel_identity(""), None);
        assert_eq!(panel_identity(&"x".repeat(65)), None);
        assert!(panel_identity(&"x".repeat(64)).is_some());
        // 32 two-byte chars: 32 chars, 64 bytes — accepted.
        assert!(panel_identity(&"é".repeat(32)).is_some());
        // 33 two-byte chars: 33 chars, 66 bytes — refused on bytes.
        assert_eq!(panel_identity(&"é".repeat(33)), None);
        assert_eq!(panel_identity("a\u{0}b"), None);
        assert_eq!(panel_identity("a\nb"), None);
        assert_eq!(panel_identity("a\u{7f}b"), None);
    }

    #[test]
    fn identity_validity_is_lowercase_hex_only() {
        let valid = "f149257f04f9170376948bdb0d2a2df03c91e3bc0ed991fdfb7078b6ca0e3236";
        assert!(is_valid_identity(valid));
        assert!(!is_valid_identity("abc"));
        assert!(!is_valid_identity(&"A".repeat(64)));
        assert!(!is_valid_identity(&"g".repeat(64)));
        assert!(!is_valid_identity(&"a".repeat(63)));
    }

    #[test]
    fn clean_text_removes_controls_then_truncates_by_chars() {
        assert_eq!(clean_text(Some("a\u{0}b\nc"), 120), "abc");
        assert_eq!(clean_text(Some("x\u{7f}y"), 120), "xy");
        assert_eq!(clean_text(None, 120), "");
        assert_eq!(clean_text(Some(""), 120), "");
        // Filter first, then truncate: the leading control is gone before
        // the limit is measured, so ten kept chars fit a limit of five.
        assert_eq!(clean_text(Some("\u{0}AAAAAAAAAA"), 5), "AAAAA");
        // Truncation counts chars, not bytes.
        let clamped = clean_text(Some(&"é".repeat(10)), 4);
        assert_eq!(clamped.chars().count(), 4);
    }

    #[test]
    fn probe_order_matches_the_reference() {
        let healthy = StoreFacts {
            present: true,
            prune_failed: false,
            raw_status: Some("missing".to_owned()),
            writable: Some(true),
            has_is_dismissed: true,
        };
        assert_eq!(healthy.probe(), (StoreStatus::Ok, true));

        let mut prune_failed = healthy.clone();
        prune_failed.prune_failed = true;
        prune_failed.raw_status = Some("corrupt".to_owned());
        assert_eq!(prune_failed.probe(), (StoreStatus::Error, false));

        let mut damaged = healthy.clone();
        damaged.raw_status = Some("unsupported_version".to_owned());
        assert_eq!(damaged.probe(), (StoreStatus::UnsupportedVersion, false));

        let mut unknown = healthy.clone();
        unknown.raw_status = Some("exploded".to_owned());
        assert_eq!(unknown.probe(), (StoreStatus::Error, false));

        let mut read_only = healthy.clone();
        read_only.raw_status = Some("ok".to_owned());
        read_only.writable = Some(false);
        assert_eq!(read_only.probe(), (StoreStatus::ReadOnly, false));

        let mut no_flag = healthy.clone();
        no_flag.writable = None;
        assert_eq!(no_flag.probe(), (StoreStatus::Error, false));

        let mut no_member = healthy.clone();
        no_member.has_is_dismissed = false;
        assert_eq!(no_member.probe(), (StoreStatus::Error, false));

        assert_eq!(
            StoreFacts::absent().probe(),
            (StoreStatus::Unavailable, false)
        );
    }

    #[test]
    fn render_dedupes_dismisses_and_keeps_order() {
        let rows = [
            row(Some("a")),
            row(Some("b")),
            row(Some("a")),
            row(Some("c")),
            row(Some("d")),
        ];
        let dismissed = match panel_identity("b") {
            Some(identity) => vec![identity],
            None => vec![],
        };
        let view = render_panel(
            &rows,
            &StoreFacts::usable("ok"),
            &RenderContext::new(dismissed),
        );
        let identities: Vec<Option<&str>> =
            view.rows.iter().map(|r| r.identity.as_deref()).collect();
        assert_eq!(
            identities,
            vec![
                Some("f149257f04f9170376948bdb0d2a2df03c91e3bc0ed991fdfb7078b6ca0e3236"),
                Some("5dda971d9224cc6af379c90cd070b94705cd593d260526894f9d7318d9ea9c06"),
                Some("0ee83673cc6ce0c177ce336d329321a13f536b7286a5d96b3a52f2db5e21eefb"),
            ]
        );
        assert!(view.rows.iter().all(|r| r.dismiss_available));
        assert_eq!(view.status, StoreStatus::Ok);
        assert_eq!(view.status_line, "");
        assert!(!view.degraded);
        assert!(!view.truncated);
    }

    #[test]
    fn query_failure_only_degrades_when_a_query_would_happen() {
        let with_identity = [row(Some("a"))];
        let view = render_panel(
            &with_identity,
            &StoreFacts::usable("ok"),
            &RenderContext::query_failed(vec![]),
        );
        assert_eq!(view.status, StoreStatus::Error);
        assert!(view.degraded);
        assert_eq!(view.rows.len(), 1);
        assert_eq!(view.rows[0].reason, Reason::StoreDegraded);
        assert!(!view.rows[0].dismiss_available);

        let malformed_only = [SnapshotRow::malformed(), SnapshotRow::malformed()];
        let view = render_panel(
            &malformed_only,
            &StoreFacts::usable("ok"),
            &RenderContext::query_failed(vec![]),
        );
        assert_eq!(view.status, StoreStatus::Ok);
        assert!(!view.degraded);
        assert_eq!(view.rows.len(), 2);
        assert!(view.rows.iter().all(|r| r.reason == Reason::MalformedRow));
    }

    #[test]
    fn status_vocabulary_and_lines_are_exact() {
        let cases = [
            (StoreStatus::Ok, "ok", ""),
            (
                StoreStatus::Corrupt,
                "corrupt",
                "Dismissals unavailable - the dismissal store is corrupt",
            ),
            (
                StoreStatus::Oversized,
                "oversized",
                "Dismissals unavailable - the dismissal store file is too large",
            ),
            (
                StoreStatus::Unreadable,
                "unreadable",
                "Dismissals unavailable - the dismissal store could not be read",
            ),
            (
                StoreStatus::UnsupportedVersion,
                "unsupported_version",
                "Dismissals unavailable - the dismissal store uses a newer schema",
            ),
            (
                StoreStatus::ReadOnly,
                "read_only",
                "Dismissals unavailable - the dismissal store is read-only",
            ),
            (
                StoreStatus::Unavailable,
                "unavailable",
                "Dismissals unavailable - no dismissal store is connected",
            ),
            (
                StoreStatus::Error,
                "error",
                "Dismissals unavailable - the dismissal store is unusable",
            ),
        ];
        for (state, token, line) in cases {
            assert_eq!(state.as_str(), token);
            assert_eq!(state.status_line(), line);
            assert!(!line.contains('\n'));
        }
        assert_eq!(Reason::Available.as_str(), "");
        assert_eq!(Reason::IdentityUnavailable.as_str(), "identity-unavailable");
        assert_eq!(Reason::MalformedRow.as_str(), "malformed-row");
        assert_eq!(Reason::StoreDegraded.as_str(), "store-degraded");
    }
}
