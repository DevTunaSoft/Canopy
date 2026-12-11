//! Schema-exact manifest parsing and validation.
//!
//! The document grammar is fixed: exactly `id`, `version`, `api_minimum`,
//! `trust` and `files` at the top level, and exactly `path`, `sha256` and
//! `mode` inside each file entry. Unknown names are refused, and a name that
//! claims a capability (`capabilities`, `exec`, `hooks`, ...) gets its own
//! refusal so a caller's audit log can distinguish an attack from a typo.
//!
//! Structural parsing stops at the trust boundary: `api_minimum` against a
//! host and executable-QML policy against observed bytes are applied by
//! [`crate::prepare`].

use crate::json::{self, Value};
use crate::{Refusal, RefusalReason, Trust, MAX_FILES, MAX_MANIFEST_BYTES};

/// One file declared by the manifest.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ManifestFile {
    /// Canonical, contained, relative path.
    pub path: String,
    /// Lowercase SHA-256 of the file.
    pub sha256: String,
    /// Permission bits, 0..=0o777.
    pub mode: u32,
}

/// A fully validated, immutable manifest.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Manifest {
    /// Lowercase reverse-DNS pack identifier.
    pub pack_id: String,
    /// Numeric `MAJOR.MINOR.PATCH` version.
    pub version: String,
    /// Lowest host API level the pack needs.
    pub api_minimum: u32,
    /// Declared provenance class.
    pub trust: Trust,
    /// Declared files, in manifest order.
    pub files: Vec<ManifestFile>,
}

impl Manifest {
    /// Whether the manifest declares first-party provenance.
    #[must_use]
    pub fn is_first_party(&self) -> bool {
        self.trust == Trust::FirstParty
    }
}

/// Top-level schema names, in the order the reference reports them as missing.
const TOP_FIELDS: [&str; 5] = ["api_minimum", "files", "id", "trust", "version"];

/// File-entry schema names.
const FILE_FIELDS: [&str; 3] = ["mode", "path", "sha256"];

/// Field-name tokens that assert a capability, permission or execution path.
///
/// Kept identical to the Python set: a name is folded to `snake_case`, split on
/// `_`, and any token in this set makes the field a capability claim.
const CAPABILITY_TOKENS: [&str; 37] = [
    "capability",
    "capabilities",
    "permission",
    "permissions",
    "privilege",
    "privileges",
    "exec",
    "execute",
    "executable",
    "command",
    "commands",
    "cmd",
    "script",
    "scripts",
    "hook",
    "hooks",
    "process",
    "spawn",
    "shell",
    "network",
    "socket",
    "mount",
    "sandbox",
    "signature",
    "signing",
    "key",
    "secret",
    "password",
    "token",
    "env",
    "environment",
    "launch",
    "binary",
    "payload",
    "eval",
    "import",
    "module",
];

fn fail(reason: RefusalReason, message: impl core::fmt::Display) -> Refusal {
    Refusal::new(reason, message)
}

/// Parse and schema-validate a manifest document from bytes.
///
/// Structural validation only; `api_minimum` against a host and trust policy
/// against observed bytes are applied by [`crate::prepare`].
///
/// # Errors
///
/// Returns the same [`RefusalReason`] the Python loader returns for the same
/// bytes. Invalid UTF-8 and oversized input are refused before parsing.
pub fn parse_manifest(raw: &[u8]) -> Result<Manifest, Refusal> {
    if raw.len() > MAX_MANIFEST_BYTES {
        return Err(fail(
            RefusalReason::ManifestTooLarge,
            format!("manifest exceeds {MAX_MANIFEST_BYTES} bytes"),
        ));
    }
    let text = core::str::from_utf8(raw).map_err(|_| {
        fail(
            RefusalReason::ManifestMalformed,
            "manifest must be UTF-8 text or bytes",
        )
    })?;
    parse_text(text)
}

/// Parse and schema-validate a manifest document from text.
///
/// # Errors
///
/// Returns the same [`RefusalReason`] the Python loader returns for the same
/// text. The byte length is checked exactly as the bytes entry point checks it.
pub fn parse_manifest_str(raw: &str) -> Result<Manifest, Refusal> {
    if raw.len() > MAX_MANIFEST_BYTES {
        return Err(fail(
            RefusalReason::ManifestTooLarge,
            format!("manifest exceeds {MAX_MANIFEST_BYTES} bytes"),
        ));
    }
    parse_text(raw)
}

fn parse_text(text: &str) -> Result<Manifest, Refusal> {
    let document = match json::parse(text) {
        Ok(value) => value,
        Err(json::Error::Duplicate(key)) => {
            return Err(fail(
                RefusalReason::DuplicateField,
                format!("manifest repeats field {key:?}"),
            ));
        }
        Err(json::Error::NonJsonConstant) => {
            return Err(fail(
                RefusalReason::ManifestMalformed,
                "manifest contains a non-JSON numeric constant",
            ));
        }
        Err(json::Error::Syntax) => {
            return Err(fail(
                RefusalReason::ManifestMalformed,
                "manifest is not valid JSON",
            ));
        }
    };
    let members = match document.as_object() {
        Some(members) => members,
        None => {
            return Err(fail(
                RefusalReason::ManifestMalformed,
                "manifest must be one JSON object",
            ));
        }
    };

    let missing: Vec<&str> = TOP_FIELDS
        .iter()
        .copied()
        .filter(|name| !has_field(members, name))
        .collect();
    if !missing.is_empty() {
        return Err(fail(
            RefusalReason::MissingField,
            format!("manifest is missing {}", missing.join(", ")),
        ));
    }

    let mut extra: Vec<&str> = members
        .iter()
        .map(|(key, _)| key.as_str())
        .filter(|key| !TOP_FIELDS.contains(key))
        .collect();
    extra.sort_unstable();
    if let Some(key) = extra.iter().copied().find(|key| claims_capability(key)) {
        return Err(fail(
            RefusalReason::CapabilityFieldClaim,
            format!("manifest field {key:?} claims a capability"),
        ));
    }
    if let Some(key) = extra.first() {
        return Err(fail(
            RefusalReason::UnknownField,
            format!("manifest has unknown field {key:?}"),
        ));
    }

    let pack_id = match field(members, "id").and_then(Value::as_str) {
        Some(value) if value.chars().count() <= 128 && is_pack_id(value) => value,
        _ => {
            return Err(fail(
                RefusalReason::IdInvalid,
                "id must be a lowercase reverse-DNS name",
            ));
        }
    };

    let version = match field(members, "version").and_then(Value::as_str) {
        Some(value) if value.chars().count() <= 32 && is_version(value) => value,
        _ => {
            return Err(fail(
                RefusalReason::VersionInvalid,
                "version must be numeric MAJOR.MINOR.PATCH",
            ));
        }
    };

    let api_minimum = match field(members, "api_minimum").and_then(Value::as_int) {
        Some(value) if (1..=10_000).contains(&value) => value as u32,
        _ => {
            return Err(fail(
                RefusalReason::ApiMinimumInvalid,
                "api_minimum must be an integer from 1 to 10000",
            ));
        }
    };

    let trust = match field(members, "trust").and_then(Value::as_str) {
        Some("first-party") => Trust::FirstParty,
        Some("third-party") => Trust::ThirdParty,
        _ => {
            return Err(fail(
                RefusalReason::TrustInvalid,
                "trust must be first-party or third-party",
            ));
        }
    };

    let declared = match field(members, "files").and_then(Value::as_array) {
        Some(values) if !values.is_empty() => values,
        _ => {
            return Err(fail(
                RefusalReason::FilesInvalid,
                "files must be a non-empty JSON array",
            ));
        }
    };
    if declared.len() > MAX_FILES {
        return Err(fail(
            RefusalReason::FilesInvalid,
            format!("files exceeds {MAX_FILES} entries"),
        ));
    }

    let mut files = Vec::with_capacity(declared.len());
    let mut seen: Vec<&str> = Vec::with_capacity(declared.len());
    for (index, item) in declared.iter().enumerate() {
        let item = match item.as_object() {
            Some(members) => members,
            None => {
                return Err(fail(
                    RefusalReason::FileEntryInvalid,
                    format!("files[{index}] must be one JSON object"),
                ));
            }
        };
        if !has_field(item, "sha256") {
            return Err(fail(
                RefusalReason::DigestMissing,
                format!("files[{index}] has no sha256 digest"),
            ));
        }
        if !has_field(item, "mode") {
            return Err(fail(
                RefusalReason::ModeInvalid,
                format!("files[{index}] has no file mode"),
            ));
        }
        if !has_field(item, "path") {
            return Err(fail(
                RefusalReason::FileEntryInvalid,
                format!("files[{index}] is missing path"),
            ));
        }

        let mut extra: Vec<&str> = item
            .iter()
            .map(|(key, _)| key.as_str())
            .filter(|key| !FILE_FIELDS.contains(key))
            .collect();
        extra.sort_unstable();
        if let Some(key) = extra.iter().copied().find(|key| claims_capability(key)) {
            return Err(fail(
                RefusalReason::CapabilityFieldClaim,
                format!("files[{index}] field {key:?} claims a capability"),
            ));
        }
        if let Some(key) = extra.first() {
            return Err(fail(
                RefusalReason::UnknownField,
                format!("files[{index}] has unknown field {key:?}"),
            ));
        }

        let path = match field(item, "path").and_then(Value::as_str) {
            Some(path) if is_safe_relative_path(path) => path,
            _ => {
                return Err(fail(
                    RefusalReason::PathEscape,
                    format!("files[{index}] path is not contained by the pack root"),
                ));
            }
        };
        if seen.contains(&path) {
            return Err(fail(
                RefusalReason::DuplicatePath,
                format!("files repeat path {path}"),
            ));
        }
        seen.push(path);

        let digest = match field(item, "sha256") {
            Some(Value::Null) | None => {
                return Err(fail(
                    RefusalReason::DigestMissing,
                    format!("files[{index}] has no sha256 digest"),
                ));
            }
            Some(Value::Str(text)) if is_digest(text) => text,
            Some(_) => {
                return Err(fail(
                    RefusalReason::DigestInvalid,
                    format!("files[{index}] sha256 is not 64 lowercase hex characters"),
                ));
            }
        };

        let mode = match field(item, "mode")
            .and_then(Value::as_str)
            .and_then(parse_mode)
        {
            Some(mode) => mode,
            None => {
                return Err(fail(
                    RefusalReason::ModeInvalid,
                    format!("files[{index}] mode must be an octal string such as 0644"),
                ));
            }
        };

        files.push(ManifestFile {
            path: path.to_string(),
            sha256: digest.clone(),
            mode,
        });
    }

    Ok(Manifest {
        pack_id: pack_id.to_string(),
        version: version.to_string(),
        api_minimum,
        trust,
        files,
    })
}

fn has_field(members: &[(String, Value)], name: &str) -> bool {
    members.iter().any(|(key, _)| key == name)
}

fn field<'a>(members: &'a [(String, Value)], name: &str) -> Option<&'a Value> {
    members
        .iter()
        .find_map(|(key, value)| (key == name).then_some(value))
}

/// True only for a canonical, relative, contained, printable-ASCII path.
///
/// Mirrors `_safe_relative_path`: at most 240 characters, every character in
/// `!`..=`~`, no backslash or colon, no leading or trailing slash, no empty or
/// dot component, and every component fits `[A-Za-z0-9_][A-Za-z0-9._-]{0,63}`.
#[must_use]
pub fn is_safe_relative_path(value: &str) -> bool {
    if value.is_empty() || value.chars().count() > 240 {
        return false;
    }
    if !value.chars().all(|ch| ('!'..='~').contains(&ch)) {
        return false;
    }
    if value.contains('\\') || value.contains(':') {
        return false;
    }
    if value.starts_with('/') || value.ends_with('/') {
        return false;
    }
    let mut parts = value.split('/');
    parts.all(|part| !matches!(part, "" | "." | "..") && is_path_part(part))
}

fn is_path_part(part: &str) -> bool {
    let mut chars = part.chars();
    let Some(first) = chars.next() else {
        return false;
    };
    if !(first.is_ascii_alphanumeric() || first == '_') {
        return false;
    }
    let mut length = 1;
    for ch in chars {
        if !(ch.is_ascii_alphanumeric() || matches!(ch, '_' | '.' | '-')) {
            return false;
        }
        length += 1;
        if length > 64 {
            return false;
        }
    }
    true
}

/// True for exactly 64 lowercase hexadecimal characters.
#[must_use]
pub fn is_digest(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

/// Parse the reference's octal-string mode, `0[0-7]{3}`.
fn parse_mode(value: &str) -> Option<u32> {
    let bytes = value.as_bytes();
    if bytes.len() != 4 || bytes.first() != Some(&b'0') {
        return None;
    }
    let mut mode: u32 = 0;
    for byte in bytes.iter().skip(1) {
        if !(b'0'..=b'7').contains(byte) {
            return None;
        }
        mode = mode * 8 + u32::from(byte - b'0');
    }
    Some(mode)
}

/// A lowercase reverse-DNS name: at least three dot-separated labels, each
/// starting with a lowercase letter and ending alphanumeric.
fn is_pack_id(value: &str) -> bool {
    let labels: Vec<&str> = value.split('.').collect();
    labels.len() >= 3 && labels.iter().all(|label| is_pack_label(label))
}

fn is_pack_label(label: &str) -> bool {
    let chars: Vec<char> = label.chars().collect();
    let Some((first, rest)) = chars.split_first() else {
        return false;
    };
    if !first.is_ascii_lowercase() || chars.len() > 63 {
        return false;
    }
    if !rest
        .iter()
        .all(|ch| ch.is_ascii_lowercase() || ch.is_ascii_digit() || *ch == '-')
    {
        return false;
    }
    match chars.last() {
        Some(last) => last.is_ascii_lowercase() || last.is_ascii_digit(),
        None => false,
    }
}

/// Numeric `MAJOR.MINOR.PATCH`: three components, no leading zeros, six digits
/// at most.
fn is_version(value: &str) -> bool {
    let parts: Vec<&str> = value.split('.').collect();
    parts.len() == 3 && parts.iter().all(|part| is_version_part(part))
}

fn is_version_part(part: &str) -> bool {
    if part == "0" {
        return true;
    }
    let bytes = part.as_bytes();
    match bytes.first() {
        Some(b'1'..=b'9') => {}
        _ => return false,
    }
    bytes.len() <= 6 && bytes.iter().all(u8::is_ascii_digit)
}

/// Fold a field name with the reference's two camel-case insertions and one
/// separator collapse.
fn normalise_key(key: &str) -> String {
    let chars: Vec<char> = key.chars().collect();
    let mut folded = String::with_capacity(key.len() + 4);
    for (index, ch) in chars.iter().copied().enumerate() {
        if let Some(next) = chars.get(index + 1) {
            let boundary =
                (ch.is_ascii_lowercase() || ch.is_ascii_digit()) && next.is_ascii_uppercase();
            if boundary {
                folded.push(ch);
                folded.push('_');
                continue;
            }
        }
        folded.push(ch);
    }

    let chars: Vec<char> = folded.chars().collect();
    let mut acronym = String::with_capacity(folded.len() + 4);
    for (index, ch) in chars.iter().copied().enumerate() {
        if let (Some(next), Some(after)) = (chars.get(index + 1), chars.get(index + 2)) {
            if ch.is_ascii_uppercase() && next.is_ascii_uppercase() && after.is_ascii_lowercase() {
                acronym.push(ch);
                acronym.push('_');
                continue;
            }
        }
        acronym.push(ch);
    }

    let mut separated = String::with_capacity(acronym.len());
    let mut in_separator = false;
    for ch in acronym.chars() {
        if ch.is_ascii_alphanumeric() {
            separated.push(ch.to_ascii_lowercase());
            in_separator = false;
        } else if !in_separator {
            separated.push('_');
            in_separator = true;
        }
    }
    separated.trim_matches('_').to_string()
}

/// Whether a field name asserts a capability, permission or execution path.
#[must_use]
pub fn claims_capability(key: &str) -> bool {
    normalise_key(key)
        .split('_')
        .filter(|token| !token.is_empty())
        .any(|token| CAPABILITY_TOKENS.contains(&token))
}

#[cfg(test)]
mod tests {
    use super::{
        claims_capability, is_digest, is_pack_id, is_safe_relative_path, is_version, normalise_key,
        parse_manifest, parse_manifest_str, RefusalReason, MAX_MANIFEST_BYTES,
    };

    const DIGEST: &str = "4f6f2e4b0d1f5f9d6a1e4c9b8f3a2d7e6c5b4a39281706f5e4d3c2b1a0918273";

    #[test]
    fn relative_paths_match_the_reference_shape() {
        assert!(is_safe_relative_path("ui/Main.qml"));
        assert!(is_safe_relative_path("a"));
        assert!(is_safe_relative_path(&format!("{}/x", "a".repeat(60))));
        for bad in [
            "",
            "/etc/passwd",
            "../escape.qml",
            "ui/./Main.qml",
            "ui\\Main.qml",
            "C:/Windows/Main.qml",
            "ui//Main.qml",
            "ui/",
            "ui/Main.qml ",
            "üi/Main.qml",
            "ui/Main.qml\n",
            &"a".repeat(241),
            &format!("{}/x", "a".repeat(65)),
        ] {
            assert!(!is_safe_relative_path(bad), "{bad:?}");
        }
    }

    #[test]
    fn digests_and_modes_are_exact() {
        assert!(is_digest(DIGEST));
        assert!(!is_digest(&DIGEST.to_uppercase()));
        assert!(!is_digest(&DIGEST[..63]));
        assert!(!is_digest(&format!("{DIGEST}0")));
    }

    #[test]
    fn ids_and_versions_follow_the_closed_grammar() {
        assert!(is_pack_id("org.example.shell.demo"));
        assert!(is_pack_id("a.b.c"));
        assert!(!is_pack_id("org.example"));
        assert!(!is_pack_id("Org.example.demo"));
        assert!(!is_pack_id("org.example.demo-"));
        assert!(is_version("1.0.0"));
        assert!(is_version("999999.0.123456"));
        assert!(!is_version("01.0.0"));
        assert!(!is_version("1.0"));
        assert!(!is_version("1.0.0.0"));
    }

    #[test]
    fn capability_names_fold_like_the_reference() {
        assert!(claims_capability("capabilities"));
        assert!(claims_capability("exec"));
        assert!(claims_capability("execHook"));
        assert!(claims_capability("EXEC"));
        assert!(claims_capability("my_permissions"));
        assert!(!claims_capability("XMLHttpRequest"));
        assert!(claims_capability("x-socket"));
        assert!(!claims_capability("author"));
        assert!(!claims_capability(""));
        assert!(!claims_capability("toolkit"));
        assert_eq!(normalise_key("execHook"), "exec_hook");
        assert_eq!(normalise_key("XMLHttp"), "xml_http");
    }

    #[test]
    fn oversized_input_is_too_large_before_it_is_parsed() {
        let raw = vec![b' '; MAX_MANIFEST_BYTES + 1];
        let refused = parse_manifest(&raw).unwrap_err();
        assert_eq!(refused.reason(), RefusalReason::ManifestTooLarge);
        let text = " ".repeat(MAX_MANIFEST_BYTES + 1);
        let refused = parse_manifest_str(&text).unwrap_err();
        assert_eq!(refused.reason(), RefusalReason::ManifestTooLarge);
    }

    #[test]
    fn invalid_utf8_is_malformed() {
        let refused = parse_manifest(&[0xff, 0xfe]).unwrap_err();
        assert_eq!(refused.reason(), RefusalReason::ManifestMalformed);
    }
}
