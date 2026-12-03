//! The safe URI open gate: a pure policy decision for one URI.
//!
//! Port of `canopy_features/apps/safe_uri_open.py`, the Python source of truth
//! for the Classic Qt `SafeUriOpen` gate. The accept/refuse set, the stable
//! reason codes and the normalised output are the same; the checks run in the
//! same order, because the order is observable (a URI with both a NUL and a
//! disallowed scheme is refused as `ControlCharacter`, exactly as in Python).
//!
//! The parser mirrors `urllib.parse.urlsplit` for the parts the gate inspects:
//! scheme detection, the `//authority` split, bracket structure, bracketed-host
//! validation (IPv6 with an optional zone, IPvFuture with a case-insensitive
//! `v`), the NFKC-delimiter check and the port. Percent escapes are *not*
//! decoded for output; only the traversal check decodes, at most twice.
//!
//! # What this module does NOT do
//!
//! * No I/O of any kind: it never contacts a portal, spawns a process, opens a
//!   socket, reads the filesystem, resolves DNS or follows a symlink.
//! * It does not accept or reject on the basis of remote state, certificates,
//!   reputation lists, proxies or environment variables.
//! * It does not decode or re-encode the URI: an allowed `normalized` string is
//!   the caller's text with only the scheme lowercased, so `%2F` stays `%2F`.
//! * It does not IDNA/punycode-encode a host and does not validate that the
//!   host exists; an IDN host is passed through unchanged.
//! * It does not enforce a policy of its own: the caller supplies the scheme
//!   allowlist, and only the script-bearing schemes are refused unconditionally.
//! * It cannot represent the Python refusals `invalid_type` and
//!   `invalid_encoding`: a `&str` is always valid UTF-8 and always a string, so
//!   those inputs are rejected at the FFI/decoding boundary instead.

use core::fmt;

/// Maximum accepted URI length, counted both in code points and in UTF-8 bytes.
///
/// The reference applies the limit twice: `len(uri)` counts code points, then
/// the strict UTF-8 encoding is measured. Both checks are kept, so a 4096-code-
/// point string of four-byte characters is `TooLong` even though its code-point
/// count passes.
pub const MAX_URI_BYTES: usize = 4096;

/// Maximum number of distinct entries in a caller-supplied scheme allowlist.
pub const MAX_ALLOWED_SCHEMES: usize = 16;

/// The reference's default allowlist (`http`, `https`, `mailto`).
pub const DEFAULT_ALLOWED_SCHEMES: &[&str] = &["http", "https", "mailto"];

/// Schemes that stay refused even when a caller lists them.
const SCRIPT_SCHEMES: &[&str] = &["javascript", "vbscript", "data"];

/// Code points whose NFKC form introduces at least one of `/ ? # @ :`.
///
/// `urlsplit` refuses a non-ASCII authority whose NFKC form gains a delimiter,
/// because IDNA compares names under NFKC. Rust's `std` has no Unicode
/// normalisation table, so the port refuses exactly the code points that change
/// into a delimiter under NFKC and nothing else. The set was derived from the
/// Unicode 16.0 NFKC data (`unicodedata.normalize("NFKC", chr(cp))` for every
/// code point) and is exhaustive for those five delimiters; it is a superset of
/// the reference's behaviour only for contrived multi-code-point sequences whose
/// composition could produce a delimiter, which never widen the gate.
const NFKC_DELIMITER_CODE_POINTS: [char; 19] = [
    '\u{2047}', '\u{2048}', '\u{2049}', '\u{2100}', '\u{2101}', '\u{2105}', '\u{2106}', '\u{2a74}',
    '\u{fe13}', '\u{fe16}', '\u{fe55}', '\u{fe56}', '\u{fe5f}', '\u{fe6b}', '\u{ff03}', '\u{ff0f}',
    '\u{ff1a}', '\u{ff1f}', '\u{ff20}',
];

/// Why a URI was refused.
///
/// The string form ([`RefusalReason::as_str`]) is the reference's reason code
/// and is part of the contract: log lines and tests pin it.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum RefusalReason {
    /// The input was empty.
    Empty,
    /// The input exceeded [`MAX_URI_BYTES`].
    TooLong,
    /// The input contained a C0 control (U+0000..=U+001F) or DEL (U+007F).
    ControlCharacter,
    /// The input contained a Unicode white-space code point.
    Whitespace,
    /// The input contained a literal backslash.
    Backslash,
    /// A `%` was not followed by two hexadecimal digits.
    InvalidPercentEncoding,
    /// The authority is structurally invalid: bracket layout, bracketed host
    /// (IPv6/IPvFuture), or an NFKC form that gains a URI delimiter.
    Malformed,
    /// No scheme could be parsed before the first colon.
    MissingScheme,
    /// The scheme is script-bearing or absent from the caller's allowlist.
    SchemeNotAllowed,
    /// The authority carried userinfo, i.e. contained `@`.
    Credentials,
    /// An `http`/`https` URI had an empty authority or an empty host.
    InvalidAuthority,
    /// The port was not a decimal number in `0..=65535`.
    InvalidPort,
    /// A path segment was `..` before or after at most two percent decodings.
    PathTraversal,
}

impl RefusalReason {
    /// The reference's stable reason code, e.g. `"path_traversal"`.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Empty => "empty",
            Self::TooLong => "too_long",
            Self::ControlCharacter => "control_character",
            Self::Whitespace => "whitespace",
            Self::Backslash => "backslash",
            Self::InvalidPercentEncoding => "invalid_percent_encoding",
            Self::Malformed => "malformed",
            Self::MissingScheme => "missing_scheme",
            Self::SchemeNotAllowed => "scheme_not_allowed",
            Self::Credentials => "credentials",
            Self::InvalidAuthority => "invalid_authority",
            Self::InvalidPort => "invalid_port",
            Self::PathTraversal => "path_traversal",
        }
    }
}

impl fmt::Display for RefusalReason {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// A refusal: the stable reason plus the scheme that was parsed, if any.
///
/// `scheme` is `None` whenever the refusal happened before a scheme could be
/// parsed, which includes every parse-time `Malformed` refusal: the reference
/// raises inside `urlsplit` before `parts.scheme` is readable. The C++ gate
/// instead reports the scheme text it managed to scan there (documented
/// divergence M4 in the Python matrix); the Rust port follows the reference.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Refusal {
    /// Why the URI was refused.
    pub reason: RefusalReason,
    /// The case-folded scheme, when the parser had already identified one.
    pub scheme: Option<String>,
}

/// The gate's answer for one URI.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Decision {
    /// The URI may be handed to the opener, unchanged apart from the scheme.
    Allow {
        /// The case-folded scheme that was allowed.
        scheme: String,
        /// The caller's URI with only the scheme lowercased.
        normalized: String,
    },
    /// The URI must not be opened.
    Refuse(Refusal),
}

impl Decision {
    /// `true` for [`Decision::Allow`].
    #[must_use]
    pub fn is_allowed(&self) -> bool {
        matches!(self, Self::Allow { .. })
    }

    /// The refusal reason, or `None` when the URI was allowed.
    #[must_use]
    pub fn reason(&self) -> Option<RefusalReason> {
        match self {
            Self::Allow { .. } => None,
            Self::Refuse(refusal) => Some(refusal.reason),
        }
    }

    /// The string that may be opened, or `None` for a refusal.
    ///
    /// A refusal never carries URI text, so callers can log a decision without
    /// copying attacker-controlled content.
    #[must_use]
    pub fn normalized(&self) -> Option<&str> {
        match self {
            Self::Allow { normalized, .. } => Some(normalized),
            Self::Refuse(_) => None,
        }
    }

    /// The case-folded scheme, or `None` when none could be parsed.
    #[must_use]
    pub fn scheme(&self) -> Option<&str> {
        match self {
            Self::Allow { scheme, .. } => Some(scheme),
            Self::Refuse(refusal) => refusal.scheme.as_deref(),
        }
    }
}

/// A caller-supplied scheme allowlist that the gate cannot use.
///
/// The reference raises `TypeError`/`ValueError` here rather than returning a
/// refusal, because a broken policy is a programming error, not a hostile URI.
/// In Rust the same mistake is a typed error rather than a panic.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PolicyError {
    /// The allowlist was empty.
    Empty,
    /// The allowlist held more than [`MAX_ALLOWED_SCHEMES`] distinct entries.
    TooManySchemes,
    /// An entry was not an RFC 3986 scheme name (`[A-Za-z][A-Za-z0-9+.-]*`).
    InvalidSchemeName,
}

impl PolicyError {
    /// A stable, lower-case description of the policy error.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Empty => "allowed_schemes must hold 1 to 16 entries",
            Self::TooManySchemes => "allowed_schemes must hold 1 to 16 entries",
            Self::InvalidSchemeName => "allowed_schemes entries must be valid scheme names",
        }
    }
}

impl fmt::Display for PolicyError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

impl std::error::Error for PolicyError {}

/// Decides whether `uri` may be opened under the reference's default allowlist.
///
/// Shorthand for [`validate_open_uri`] with [`DEFAULT_ALLOWED_SCHEMES`].
#[must_use]
pub fn validate_default(uri: &str) -> Decision {
    decide(uri, DEFAULT_ALLOWED_SCHEMES)
}

/// Decides whether one URI may be handed to a portal opener.
///
/// `allowed_schemes` is the caller's trust decision: distinct entries only,
/// 1 to [`MAX_ALLOWED_SCHEMES`] of them, each a valid scheme name. Entries are
/// compared case-insensitively. Script-bearing schemes (`javascript`,
/// `vbscript`, `data`) are refused even when listed.
///
/// Returns `Ok` for every URI, hostile or not; `Err` only for a malformed
/// allowlist, mirroring the reference's split between request answers and
/// caller errors.
///
/// # What this function does NOT do
///
/// It does not open, fetch, resolve, decode or canonicalise anything, does not
/// consult DNS, the filesystem, the environment or a blocklist service, and
/// does not remember earlier calls. It is not a sandbox: an allowed `file:` URI
/// (when the caller lists `file`) is still subject to whatever the opener does
/// with it.
///
/// # Examples
///
/// ```
/// use canopy_core::uri_gate::{validate_default, RefusalReason};
///
/// let decision = validate_default("HTTPS://Example.COM/Path");
/// assert!(decision.is_allowed());
/// assert_eq!(decision.normalized(), Some("https://Example.COM/Path"));
///
/// let decision = validate_default("https://example.com/../etc/passwd");
/// assert_eq!(decision.reason(), Some(RefusalReason::PathTraversal));
/// ```
pub fn validate_open_uri(uri: &str, allowed_schemes: &[&str]) -> Result<Decision, PolicyError> {
    let allowed = normalise_policy(allowed_schemes)?;
    let allowed: Vec<&str> = allowed.iter().map(String::as_str).collect();
    Ok(decide(uri, &allowed))
}

/// The gate proper, over an allowlist that is already validated and lowercased.
fn decide(uri: &str, allowed: &[&str]) -> Decision {
    if uri.is_empty() {
        return refuse(RefusalReason::Empty, None);
    }
    // Code points first, then UTF-8 bytes, exactly as the reference does.
    if uri.chars().count() > MAX_URI_BYTES || uri.len() > MAX_URI_BYTES {
        return refuse(RefusalReason::TooLong, None);
    }
    if uri.chars().any(|c| c < '\u{20}' || c == '\u{7f}') {
        return refuse(RefusalReason::ControlCharacter, None);
    }
    if uri.chars().any(char::is_whitespace) {
        return refuse(RefusalReason::Whitespace, None);
    }
    if uri.contains('\\') {
        return refuse(RefusalReason::Backslash, None);
    }
    if has_invalid_percent_escape(uri) {
        return refuse(RefusalReason::InvalidPercentEncoding, None);
    }

    // Everything below mirrors `urlsplit` followed by the reference's checks.
    let Some(parts) = split(uri) else {
        return refuse(RefusalReason::Malformed, None);
    };
    let Some(raw_scheme) = parts.scheme else {
        return refuse(RefusalReason::MissingScheme, None);
    };
    let scheme = raw_scheme.to_ascii_lowercase();
    if SCRIPT_SCHEMES.contains(&scheme.as_str()) || !allowed.contains(&scheme.as_str()) {
        return refuse(RefusalReason::SchemeNotAllowed, Some(&scheme));
    }
    if parts.netloc.is_some_and(|netloc| netloc.contains('@')) {
        return refuse(RefusalReason::Credentials, Some(&scheme));
    }
    if matches!(scheme.as_str(), "http" | "https") {
        let host = parts.netloc.map_or("", hostname);
        if host.is_empty() {
            return refuse(RefusalReason::InvalidAuthority, Some(&scheme));
        }
    }
    if let Some(port) = parts.netloc.and_then(port_text) {
        if !valid_port(port) {
            return refuse(RefusalReason::InvalidPort, Some(&scheme));
        }
    }
    if has_traversal(parts.path) {
        return refuse(RefusalReason::PathTraversal, Some(&scheme));
    }

    Decision::Allow {
        normalized: format!("{scheme}{}", &uri[raw_scheme.len()..]),
        scheme,
    }
}

/// The parts of a URI that the gate inspects.
struct Parts<'a> {
    scheme: Option<&'a str>,
    netloc: Option<&'a str>,
    path: &'a str,
}

fn refuse(reason: RefusalReason, scheme: Option<&str>) -> Decision {
    Decision::Refuse(Refusal {
        reason,
        scheme: scheme.map(ToOwned::to_owned),
    })
}

/// Validates the allowlist and returns it case-folded, preserving reference
/// semantics: exact duplicates collapse before the 16-entry limit is applied.
fn normalise_policy(allowed_schemes: &[&str]) -> Result<Vec<String>, PolicyError> {
    let mut distinct: Vec<&str> = Vec::with_capacity(allowed_schemes.len());
    for candidate in allowed_schemes {
        if !distinct.contains(candidate) {
            distinct.push(candidate);
        }
    }
    if distinct.is_empty() {
        return Err(PolicyError::Empty);
    }
    if distinct.len() > MAX_ALLOWED_SCHEMES {
        return Err(PolicyError::TooManySchemes);
    }
    if !distinct.iter().all(|name| is_scheme_name(name)) {
        return Err(PolicyError::InvalidSchemeName);
    }
    Ok(distinct
        .iter()
        .map(|name| name.to_ascii_lowercase())
        .collect())
}

/// RFC 3986 scheme name: an ASCII letter followed by letters, digits, `+`, `-`
/// or `.`.
fn is_scheme_name(name: &str) -> bool {
    let mut bytes = name.bytes();
    match bytes.next() {
        Some(first) if first.is_ascii_alphabetic() => {}
        _ => return false,
    }
    bytes.all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'-' | b'.'))
}

/// Mirrors `urlsplit` for the components the gate reads, returning `None` where
/// `urlsplit` would raise (the reference maps that to `Malformed`).
fn split(uri: &str) -> Option<Parts<'_>> {
    let colon = scheme_end(uri);
    let (scheme, rest) = match colon {
        Some(index) => (Some(&uri[..index]), &uri[index + 1..]),
        None => (None, uri),
    };

    let (netloc, remainder) = match rest.strip_prefix("//") {
        Some(after_slashes) => {
            let end = after_slashes
                .find(['/', '?', '#'])
                .unwrap_or(after_slashes.len());
            (Some(&after_slashes[..end]), &after_slashes[end..])
        }
        None => (None, rest),
    };
    if let Some(authority) = netloc {
        check_brackets(authority)?;
        check_nfkc_delimiters(authority)?;
    }

    let path_end = remainder.find(['?', '#']).unwrap_or(remainder.len());
    Some(Parts {
        scheme,
        netloc,
        path: &remainder[..path_end],
    })
}

/// Index of the colon ending a valid scheme, mirroring `urlsplit`'s rule: the
/// first character must be an ASCII letter and every character before the colon
/// must be a scheme character.
fn scheme_end(uri: &str) -> Option<usize> {
    let bytes = uri.as_bytes();
    if !bytes.first().is_some_and(u8::is_ascii_alphabetic) {
        return None;
    }
    let colon = uri.find(':')?;
    if bytes[..colon]
        .iter()
        .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'-' | b'.'))
    {
        Some(colon)
    } else {
        None
    }
}

/// `urlsplit` refuses a netloc with an unmatched bracket, then validates any
/// bracketed host; both raise before the reference sees the scheme.
fn check_brackets(netloc: &str) -> Option<()> {
    let has_open = netloc.contains('[');
    let has_close = netloc.contains(']');
    if has_open != has_close {
        return None;
    }
    if has_open {
        check_bracketed_netloc(netloc)?;
    }
    Some(())
}

/// Mirrors `_check_bracketed_netloc`: userinfo is dropped, nothing may precede
/// `[`, nothing but `:port` may follow `]`, and the bracketed text must be a
/// valid IPv6 literal (with optional zone) or an IPvFuture literal.
fn check_bracketed_netloc(netloc: &str) -> Option<()> {
    let host_port = netloc.rsplit_once('@').map_or(netloc, |(_, host)| host);
    // `urlsplit` validates the host even when the bracket was in the userinfo:
    // the text after the last `@` is then validated as if it were bracketed.
    let (host, after) = match host_port.split_once('[') {
        Some((before, bracketed)) => {
            if !before.is_empty() {
                return None;
            }
            bracketed.split_once(']').unwrap_or((bracketed, ""))
        }
        None => (host_port.split_once(':').map_or(host_port, |(h, _)| h), ""),
    };
    if !after.is_empty() && !after.starts_with(':') {
        return None;
    }
    validate_bracketed_host(host)
}

/// IPv6 (optional `%zone`) or IPvFuture (`v`/`V`, hex version, `.`, suffix).
fn validate_bracketed_host(host: &str) -> Option<()> {
    if host.starts_with(['v', 'V']) {
        let dot = host.find('.')?;
        // One or more hex digits between the marker and the dot, and at least
        // one character after it, exactly like `\A[vV][a-fA-F0-9]+\..+\z`.
        if dot < 2 || dot + 1 >= host.len() {
            return None;
        }
        if !host.as_bytes()[1..dot].iter().all(u8::is_ascii_hexdigit) {
            return None;
        }
        return Some(());
    }
    let (address, zone) = host
        .split_once('%')
        .map_or((host, None), |(a, z)| (a, Some(z)));
    if !is_ipv6(address) {
        return None;
    }
    if let Some(zone) = zone {
        if zone.is_empty() || zone.contains('%') {
            return None;
        }
    }
    Some(())
}

/// Strict IPv6 check, matching `ipaddress.IPv6Address`: at most 45 characters,
/// exactly one `::`, at most four hex digits per hextet, and a strict dotted-quad
/// tail when the last group contains a dot.
fn is_ipv6(address: &str) -> bool {
    if address.is_empty() || address.len() > 45 {
        return false;
    }
    let mut parts: Vec<&str> = address.split(':').collect();
    if parts.len() < 3 {
        return false;
    }
    if parts.last().is_some_and(|last| last.contains('.')) {
        let Some(tail) = parts.pop() else {
            return false;
        };
        if !is_ipv4(tail) {
            return false;
        }
        // The dotted quad occupies the last two hextets.
        parts.push("0");
        parts.push("0");
    }
    if parts.len() > 9 {
        return false;
    }

    let mut skip: Option<usize> = None;
    for (index, part) in parts.iter().enumerate().take(parts.len() - 1).skip(1) {
        if part.is_empty() {
            if skip.is_some() {
                return false;
            }
            skip = Some(index);
        }
    }

    let (head, tail) = match skip {
        Some(index) => {
            let mut head = index;
            let mut tail = parts.len() - index - 1;
            if parts[0].is_empty() {
                head -= 1;
                if head != 0 {
                    return false;
                }
            }
            if parts[parts.len() - 1].is_empty() {
                tail -= 1;
                if tail != 0 {
                    return false;
                }
            }
            if 8usize.saturating_sub(head + tail) < 1 {
                return false;
            }
            (head, tail)
        }
        None => {
            if parts.len() != 8 || parts[0].is_empty() || parts[parts.len() - 1].is_empty() {
                return false;
            }
            (parts.len(), 0)
        }
    };

    parts[..head].iter().all(|part| is_hextet(part))
        && parts[parts.len() - tail..]
            .iter()
            .all(|part| is_hextet(part))
}

/// Strict dotted quad: four decimal octets, no leading zeros, each `0..=255`.
fn is_ipv4(text: &str) -> bool {
    let octets: Vec<&str> = text.split('.').collect();
    if octets.len() != 4 {
        return false;
    }
    octets.iter().all(|octet| {
        if octet.is_empty() || octet.len() > 3 || !octet.bytes().all(|b| b.is_ascii_digit()) {
            return false;
        }
        if octet.len() > 1 && octet.starts_with('0') {
            return false;
        }
        octet.parse::<u16>().is_ok_and(|value| value <= 255)
    })
}

/// One to four ASCII hex digits.
fn is_hextet(part: &str) -> bool {
    !part.is_empty() && part.len() <= 4 && part.bytes().all(|b| b.is_ascii_hexdigit())
}

/// Mirrors `_checknetloc`: refuse an authority that NFKC would turn into one that
/// gains a URI delimiter.
fn check_nfkc_delimiters(netloc: &str) -> Option<()> {
    if netloc
        .chars()
        .any(|c| NFKC_DELIMITER_CODE_POINTS.contains(&c))
    {
        return None;
    }
    Some(())
}

/// Hostname as `urlsplit` computes it: after the last `@`, between `[` and `]`
/// when bracketed, otherwise up to the first `:`.
fn hostname(netloc: &str) -> &str {
    let host_port = netloc.rsplit_once('@').map_or(netloc, |(_, host)| host);
    match host_port.split_once('[') {
        Some((_, bracketed)) => bracketed
            .split_once(']')
            .map_or(bracketed, |(host, _)| host),
        None => host_port
            .split_once(':')
            .map_or(host_port, |(host, _)| host),
    }
}

/// Port text as `urlsplit` computes it: an empty port is no port at all.
fn port_text(netloc: &str) -> Option<&str> {
    let host_port = netloc.rsplit_once('@').map_or(netloc, |(_, host)| host);
    match host_port.split_once('[') {
        Some((_, bracketed)) => {
            let after = bracketed.split_once(']').map_or("", |(_, after)| after);
            after.strip_prefix(':').filter(|port| !port.is_empty())
        }
        None => match host_port.split_once(':') {
            Some((_, port)) if !port.is_empty() => Some(port),
            _ => None,
        },
    }
}

/// ASCII decimal digits only, value in `0..=65535`; longer strings saturate so
/// no arithmetic can overflow. An empty string is not a port (the reference
/// treats an empty port as absent, which `port_text` already handles).
fn valid_port(text: &str) -> bool {
    if text.is_empty() {
        return false;
    }
    let mut value: u32 = 0;
    for byte in text.bytes() {
        if !byte.is_ascii_digit() {
            return false;
        }
        value = value
            .saturating_mul(10)
            .saturating_add(u32::from(byte - b'0'));
    }
    value <= 65535
}

/// True when some `%` does not start a two-hex-digit escape.
fn has_invalid_percent_escape(uri: &str) -> bool {
    let bytes = uri.as_bytes();
    let mut index = 0;
    while let Some(offset) = uri[index..].find('%') {
        let at = index + offset;
        let hex = bytes.get(at + 1).is_some_and(u8::is_ascii_hexdigit)
            && bytes.get(at + 2).is_some_and(u8::is_ascii_hexdigit);
        if !hex {
            return true;
        }
        index = at + 1;
        if index >= bytes.len() {
            break;
        }
    }
    false
}

/// True when a `/`- or `\`-delimited segment is `..` before or after at most two
/// rounds of percent decoding.
fn has_traversal(path: &str) -> bool {
    let once = percent_decode(path);
    let twice = percent_decode(&once);
    contains_parent_segment(path)
        || contains_parent_segment(&once)
        || contains_parent_segment(&twice)
}

fn contains_parent_segment(candidate: &str) -> bool {
    candidate.split(['/', '\\']).any(|segment| segment == "..")
}

/// Lenient percent decoding, as `urllib.parse.unquote`: valid escapes become
/// their byte, invalid ones stay literal. The result is decoded as UTF-8 with
/// replacement characters, which cannot affect the `..` segment test.
fn percent_decode(input: &str) -> String {
    let bytes = input.as_bytes();
    let mut decoded: Vec<u8> = Vec::with_capacity(bytes.len());
    let mut index = 0;
    while index < bytes.len() {
        let byte = bytes[index];
        if byte == b'%' && index + 2 < bytes.len() {
            let high = (bytes[index + 1] as char).to_digit(16);
            let low = (bytes[index + 2] as char).to_digit(16);
            if let (Some(high), Some(low)) = (high, low) {
                decoded.push((high * 16 + low) as u8);
                index += 3;
                continue;
            }
        }
        decoded.push(byte);
        index += 1;
    }
    String::from_utf8_lossy(&decoded).into_owned()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ipv6_accepts_compressed_and_full_forms() {
        for address in [
            "::",
            "::1",
            "1::",
            "1:2:3:4:5:6:7:8",
            "::ffff:127.0.0.1",
            "fe80::1",
            "1:2:3:4:5:6::8",
        ] {
            assert!(is_ipv6(address), "{address} should parse");
        }
    }

    #[test]
    fn ipv6_rejects_malformed_forms() {
        for address in [
            "",
            ":",
            ":::",
            "1::2::3",
            "1:2:3:4:5:6:7",
            "1:2:3:4:5:6:7:8:9",
            "12345::",
            "::ffff:127.0.0.01",
            "::ffff:127.0.0.256",
            "g::1",
        ] {
            assert!(!is_ipv6(address), "{address} must not parse");
        }
    }

    #[test]
    fn percent_decode_is_lenient() {
        assert_eq!(percent_decode("%2e%2E"), "..");
        assert_eq!(percent_decode("%zz"), "%zz");
        assert_eq!(percent_decode("%"), "%");
        assert_eq!(percent_decode("a%2"), "a%2");
    }

    #[test]
    fn scheme_names_follow_rfc3986() {
        for name in ["http", "x-app.v1+beta", "A1"] {
            assert!(is_scheme_name(name), "{name} should be a scheme");
        }
        for name in ["", "1http", "ht_tp", "ht tp", "héllo", "+x"] {
            assert!(!is_scheme_name(name), "{name} must not be a scheme");
        }
    }

    #[test]
    fn ports_are_bounded() {
        for port in ["0", "08", "65535", "0000000000000080"] {
            assert!(valid_port(port), "{port} should be a port");
        }
        for port in [
            "",
            "65536",
            "99999999999999999999",
            "+80",
            "-1",
            "1e3",
            "８",
        ] {
            assert!(!valid_port(port), "{port} must not be a port");
        }
    }
}
