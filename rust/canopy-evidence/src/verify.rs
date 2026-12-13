//! Verification of an acceptance manifest, and the named reasons it can be
//! refused.
//!
//! [`verify_dir`] reads `manifest.json` from a capture directory and checks it
//! against the bytes on disk. [`verify_bytes`] does the same for a manifest a
//! caller already holds. Both return a [`Verdict`]: either the number of states
//! that were checked, or one [`Refusal`] naming the first rule that failed.
//!
//! The rules, in the order they are applied:
//!
//! 1. the manifest directory exists and `manifest.json` is a regular file no
//!    larger than [`MAX_MANIFEST_BYTES`];
//! 2. the bytes are strict JSON ([`crate::json`]);
//! 3. no member anywhere claims owner or release approval — a machine cannot
//!    grant either, so such a manifest is refused before it is otherwise read;
//! 4. the document is the expected schema ([`crate::manifest`]);
//! 5. the capture is `complete` and its `exit_code` is zero;
//! 6. `build.git_sha` is 40 hex digits and `build.binary_sha256` is 64;
//! 7. there is at least one state, `state_count` matches, names are unique and
//!    filename-safe;
//! 8. each state's `screenshot` path stays inside the manifest directory, the
//!    file exists and is a complete PNG; when the state also declares
//!    `image_sha256`, that digest must be 64 hex digits and match the bytes;
//! 9. `artifacts.run_log`, when declared, stays inside the directory and exists.
//!
//! # What a Verdict does NOT prove
//!
//! * It does not prove the screenshots show the right pixels. A digest proves
//!   identity to a manifest, and the manifest is written by the same tool after
//!   capture; whether the frame is visually acceptable is the owner's call.
//!   That is exactly why approval claims are refused.
//! * It cannot prove byte identity when the manifest declares no digest, and
//!   the capture script as it exists declares none. In that case the check is
//!   existence plus PNG structure (signature, chunk lengths, CRCs), which
//!   catches truncation and damaged bytes but not a valid PNG swapped for
//!   another valid PNG. [`Verdict::Verified`] reports how many states actually
//!   carried a digest so a caller can distinguish the two cases.
//! * It does not hash the guest binary: `build.binary` and `build.workdir` name
//!   paths on the guest, and the guest is deliberately out of scope. Only the
//!   declared digest's *shape* is checked, so a manifest cannot claim a binary
//!   digest it did not format as SHA-256.
//! * It does not check timestamps, VM names, SSH hosts or window lists for
//!   truth; those are capture metadata, not evidence this host can reproduce.
//! * It does not follow a screenshot path through a symlink: if the file
//!   exists, its canonical path must stay under the canonical manifest
//!   directory, so a link that points outside is refused.

use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

use crate::json::{self, JsonError, Value};
use crate::manifest::{self, ManifestError};
use crate::png::{self, PngError};
use crate::sha256;

/// Maximum accepted size of `manifest.json`, in bytes.
pub const MAX_MANIFEST_BYTES: u64 = 8 * 1024 * 1024;

/// Maximum accepted size of one screenshot, in bytes.
///
/// Screenshots are a single frame at the guest's resolution; 64 MiB is far above
/// any real capture and bounds what a hostile manifest can make the verifier
/// read.
pub const MAX_IMAGE_BYTES: u64 = 64 * 1024 * 1024;

/// Maximum accepted length of a path taken from the manifest, in bytes.
pub const MAX_PATH_BYTES: usize = 4096;

/// Maximum accepted length of a state name, in bytes.
pub const MAX_STATE_NAME_BYTES: usize = 128;

impl core::fmt::Display for Verdict {
    fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
        match self {
            Self::Verified {
                states,
                declared_digests,
            } => write!(
                f,
                "verified {states} states ({declared_digests} declared image digests matched)"
            ),
            Self::Refused(refusal) => write!(f, "refused: {refusal}"),
        }
    }
}

/// The result of verifying one manifest.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Verdict {
    /// Every rule held.
    Verified {
        /// How many states were checked.
        states: usize,
        /// How many of those states declared an `image_sha256` that matched the
        /// file's bytes. Zero means the manifest declared no digests — the
        /// capture script's normal output — so identity rests on the PNG
        /// structure check alone.
        declared_digests: usize,
    },
    /// The first rule that failed.
    Refused(Refusal),
}

impl Verdict {
    /// Returns `true` for [`Verdict::Verified`].
    #[must_use]
    pub const fn is_verified(&self) -> bool {
        matches!(self, Self::Verified { .. })
    }

    /// The refusal, when the verdict is [`Verdict::Refused`].
    #[must_use]
    pub const fn refusal(&self) -> Option<&Refusal> {
        match self {
            Self::Verified { .. } => None,
            Self::Refused(refusal) => Some(refusal),
        }
    }

    /// A stable reason code: `"verified"` or the refusal's code.
    #[must_use]
    pub fn code(&self) -> &'static str {
        match self {
            Self::Verified { .. } => "verified",
            Self::Refused(refusal) => refusal.code(),
        }
    }
}

/// Why a manifest was refused.
///
/// Each variant names one rule, so a caller can branch on the reason instead of
/// parsing prose. Variants that describe a claim carry the offending field; the
/// `Display` text says what a machine cannot do about it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Refusal {
    /// The bytes were not strict JSON.
    MalformedJson(JsonError),
    /// The document was JSON but not a manifest of the expected schema.
    InvalidManifest(ManifestError),
    /// A member claims owner visual approval.
    OwnerApprovalClaimed {
        /// Dotted path of the claiming member.
        field: String,
    },
    /// A member claims release approval.
    ReleaseApprovalClaimed {
        /// Dotted path of the claiming member.
        field: String,
    },
    /// The capture did not complete, or it exited non-zero.
    CaptureIncomplete {
        /// The manifest's `complete` flag.
        complete: bool,
        /// The manifest's `exit_code`.
        exit_code: i64,
    },
    /// The manifest holds no states.
    NoStates,
    /// `state_count` does not equal the number of `states`.
    StateCountMismatch {
        /// The declared count.
        declared: usize,
        /// The number of entries actually present.
        actual: usize,
    },
    /// Two states share a name.
    DuplicateState {
        /// The repeated name.
        name: String,
    },
    /// A state name is empty, over-long, or not filename-safe.
    InvalidStateName {
        /// The offending name.
        name: String,
        /// Why it was refused: `empty`, `too_long`, `nul`, `slash`,
        /// `backslash`, `dot_segment` or `control_character`.
        reason: &'static str,
    },
    /// `build.git_sha` is not a 40-hex commit id.
    InvalidBuildSha {
        /// The offending value.
        value: String,
    },
    /// `build.binary_sha256` is not a 64-hex digest.
    InvalidBinarySha256 {
        /// The offending value.
        value: String,
    },
    /// A state's `image_sha256` is not a 64-hex digest.
    InvalidImageSha256 {
        /// The state name.
        state: String,
        /// The offending value.
        value: String,
    },
    /// A manifest path is absolute, carries `..`, or resolves outside the
    /// manifest directory.
    PathEscape {
        /// Dotted path of the field, for example `states[2].screenshot`.
        field: String,
        /// The offending text.
        path: String,
        /// Why it was refused: `empty`, `too_long`, `nul`, `backslash`,
        /// `absolute`, `drive_prefix`, `parent_segment` or `outside_root`.
        reason: &'static str,
    },
    /// A state's screenshot file is absent or not a regular file.
    MissingImage {
        /// The state name.
        state: String,
        /// The manifest path.
        path: String,
        /// The OS error kind, for diagnostics.
        detail: String,
    },
    /// A declared artifact is absent or not a regular file.
    MissingArtifact {
        /// The manifest path.
        path: String,
        /// The OS error kind, for diagnostics.
        detail: String,
    },
    /// A screenshot exceeds [`MAX_IMAGE_BYTES`].
    ImageTooLarge {
        /// The state name.
        state: String,
        /// The file's size.
        bytes: u64,
        /// The applied limit.
        limit: u64,
    },
    /// A screenshot is not a structurally complete PNG.
    ImageNotPng {
        /// The state name.
        state: String,
        /// The structural failure.
        detail: String,
    },
    /// A screenshot's bytes do not hash to the manifest's digest.
    ImageHashMismatch {
        /// The state name.
        state: String,
        /// The digest the manifest claims.
        expected: String,
        /// The digest computed from the file.
        actual: String,
    },
    /// Reading the directory or a file failed.
    Io {
        /// The path involved.
        path: String,
        /// The OS error, for diagnostics.
        detail: String,
    },
    /// The manifest root is not a directory.
    NotADirectory {
        /// The path involved.
        path: String,
    },
    /// `manifest.json` exceeds [`MAX_MANIFEST_BYTES`].
    ManifestTooLarge {
        /// The file's size.
        bytes: u64,
        /// The applied limit.
        limit: u64,
    },
}

impl Refusal {
    /// A stable, lower-case reason code for logs and tests.
    #[must_use]
    pub const fn code(&self) -> &'static str {
        match self {
            Self::MalformedJson(_) => "malformed_json",
            Self::InvalidManifest(_) => "invalid_manifest",
            Self::OwnerApprovalClaimed { .. } => "owner_approval_claimed",
            Self::ReleaseApprovalClaimed { .. } => "release_approval_claimed",
            Self::CaptureIncomplete { .. } => "capture_incomplete",
            Self::NoStates => "no_states",
            Self::StateCountMismatch { .. } => "state_count_mismatch",
            Self::DuplicateState { .. } => "duplicate_state",
            Self::InvalidStateName { .. } => "invalid_state_name",
            Self::InvalidBuildSha { .. } => "invalid_build_sha",
            Self::InvalidBinarySha256 { .. } => "invalid_binary_sha256",
            Self::InvalidImageSha256 { .. } => "invalid_image_sha256",
            Self::PathEscape { .. } => "path_escape",
            Self::MissingImage { .. } => "missing_image",
            Self::MissingArtifact { .. } => "missing_artifact",
            Self::ImageTooLarge { .. } => "image_too_large",
            Self::ImageNotPng { .. } => "image_not_png",
            Self::ImageHashMismatch { .. } => "image_hash_mismatch",
            Self::Io { .. } => "io_error",
            Self::NotADirectory { .. } => "not_a_directory",
            Self::ManifestTooLarge { .. } => "manifest_too_large",
        }
    }

    /// Returns `true` when this refusal exists because a machine cannot grant an
    /// approval.
    #[must_use]
    pub const fn is_approval_claim(&self) -> bool {
        matches!(
            self,
            Self::OwnerApprovalClaimed { .. } | Self::ReleaseApprovalClaimed { .. }
        )
    }
}

impl core::fmt::Display for Refusal {
    fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
        match self {
            Self::MalformedJson(error) => write!(f, "manifest is not strict JSON: {error}"),
            Self::InvalidManifest(error) => write!(f, "manifest is invalid: {error}"),
            Self::OwnerApprovalClaimed { field } => write!(
                f,
                "manifest claims owner visual approval at {field:?}; a machine cannot grant \
                 owner visual approval, only the owner's eyes can"
            ),
            Self::ReleaseApprovalClaimed { field } => write!(
                f,
                "manifest claims release approval at {field:?}; a machine cannot grant release \
                 approval, which is an owner decision"
            ),
            Self::CaptureIncomplete {
                complete,
                exit_code,
            } => write!(
                f,
                "capture is incomplete (complete={complete}, exit_code={exit_code})"
            ),
            Self::NoStates => f.write_str("manifest holds zero states"),
            Self::StateCountMismatch { declared, actual } => write!(
                f,
                "manifest declares state_count={declared} but holds {actual} states"
            ),
            Self::DuplicateState { name } => {
                write!(f, "manifest repeats state name {name:?}")
            }
            Self::InvalidStateName { name, reason } => {
                write!(f, "state name {name:?} is not usable: {reason}")
            }
            Self::InvalidBuildSha { value } => {
                write!(f, "build.git_sha {value:?} is not a 40-hex commit id")
            }
            Self::InvalidBinarySha256 { value } => {
                write!(f, "build.binary_sha256 {value:?} is not a 64-hex digest")
            }
            Self::InvalidImageSha256 { state, value } => write!(
                f,
                "state {state:?} has image_sha256 {value:?}, which is not a 64-hex digest"
            ),
            Self::PathEscape {
                field,
                path,
                reason,
            } => write!(
                f,
                "{field} path {path:?} escapes the manifest directory ({reason})"
            ),
            Self::MissingImage {
                state,
                path,
                detail,
            } => write!(
                f,
                "state {state:?} screenshot {path:?} is not a readable file ({detail})"
            ),
            Self::MissingArtifact { path, detail } => write!(
                f,
                "declared artifact {path:?} is not a readable file ({detail})"
            ),
            Self::ImageTooLarge {
                state,
                bytes,
                limit,
            } => write!(
                f,
                "state {state:?} screenshot is {bytes} bytes, over the {limit}-byte limit"
            ),
            Self::ImageNotPng { state, detail } => {
                write!(
                    f,
                    "state {state:?} screenshot is not a complete PNG: {detail}"
                )
            }
            Self::ImageHashMismatch {
                state,
                expected,
                actual,
            } => write!(
                f,
                "state {state:?} screenshot hashes to {actual}, but the manifest claims {expected}"
            ),
            Self::Io { path, detail } => write!(f, "cannot read {path:?}: {detail}"),
            Self::NotADirectory { path } => {
                // ``verify_dir`` reaches this variant both for a root that
                // exists and is not a directory and for one that does not
                // exist at all (``Path::is_dir`` is false for both), so the
                // sentence names both checked possibilities rather than
                // asserting a property of a path that is not there.
                write!(
                    f,
                    "manifest root {path:?} is not a directory or does not exist"
                )
            }
            Self::ManifestTooLarge { bytes, limit } => write!(
                f,
                "manifest.json is {bytes} bytes, over the {limit}-byte limit"
            ),
        }
    }
}

impl std::error::Error for Refusal {}

/// Verifies `dir/manifest.json` against the files in `dir`.
///
/// # Examples
///
/// ```
/// use canopy_evidence::verify::verify_dir;
///
/// let verdict = verify_dir(std::path::Path::new("no-such-capture-directory"));
/// assert!(!verdict.is_verified());
/// ```
#[must_use]
pub fn verify_dir(dir: &Path) -> Verdict {
    let manifest_path = dir.join("manifest.json");
    let metadata = match fs::metadata(&manifest_path) {
        Ok(metadata) => metadata,
        Err(error) => {
            return Verdict::Refused(if dir.is_dir() {
                Refusal::Io {
                    path: manifest_path.display().to_string(),
                    detail: error.to_string(),
                }
            } else {
                Refusal::NotADirectory {
                    path: dir.display().to_string(),
                }
            })
        }
    };
    if !metadata.is_file() {
        return Verdict::Refused(Refusal::NotADirectory {
            path: manifest_path.display().to_string(),
        });
    }
    if metadata.len() > MAX_MANIFEST_BYTES {
        return Verdict::Refused(Refusal::ManifestTooLarge {
            bytes: metadata.len(),
            limit: MAX_MANIFEST_BYTES,
        });
    }
    match fs::read(&manifest_path) {
        Ok(bytes) => verify_bytes(dir, &bytes),
        Err(error) => Verdict::Refused(Refusal::Io {
            path: manifest_path.display().to_string(),
            detail: error.to_string(),
        }),
    }
}

/// Verifies `manifest_bytes` against the files in `dir`.
///
/// `dir` is the capture directory the manifest describes: every path in the
/// manifest is resolved relative to it, and nothing may resolve outside it.
#[must_use]
pub fn verify_bytes(dir: &Path, manifest_bytes: &[u8]) -> Verdict {
    match verify_inner(dir, manifest_bytes) {
        Ok((states, declared_digests)) => Verdict::Verified {
            states,
            declared_digests,
        },
        Err(refusal) => Verdict::Refused(refusal),
    }
}

fn verify_inner(dir: &Path, manifest_bytes: &[u8]) -> Result<(usize, usize), Refusal> {
    let directory = fs::metadata(dir).map_err(|error| Refusal::Io {
        path: dir.display().to_string(),
        detail: error.to_string(),
    })?;
    if !directory.is_dir() {
        return Err(Refusal::NotADirectory {
            path: dir.display().to_string(),
        });
    }
    if manifest_bytes.len() as u64 > MAX_MANIFEST_BYTES {
        return Err(Refusal::ManifestTooLarge {
            bytes: manifest_bytes.len() as u64,
            limit: MAX_MANIFEST_BYTES,
        });
    }

    let value = json::parse(manifest_bytes).map_err(Refusal::MalformedJson)?;

    if let Some(claim) = scan_approval(&value) {
        return Err(match claim.kind {
            ApprovalKind::Owner => Refusal::OwnerApprovalClaimed { field: claim.field },
            ApprovalKind::Release => Refusal::ReleaseApprovalClaimed { field: claim.field },
        });
    }

    let manifest = manifest::from_value(&value).map_err(Refusal::InvalidManifest)?;

    if !manifest.complete || manifest.exit_code != 0 {
        return Err(Refusal::CaptureIncomplete {
            complete: manifest.complete,
            exit_code: manifest.exit_code,
        });
    }
    if !is_git_sha(&manifest.build.git_sha) {
        return Err(Refusal::InvalidBuildSha {
            value: manifest.build.git_sha.clone(),
        });
    }
    if !sha256::is_hex_digest(&manifest.build.binary_sha256) {
        return Err(Refusal::InvalidBinarySha256 {
            value: manifest.build.binary_sha256.clone(),
        });
    }
    if manifest.states.is_empty() {
        return Err(Refusal::NoStates);
    }
    if manifest.state_count != manifest.states.len() {
        return Err(Refusal::StateCountMismatch {
            declared: manifest.state_count,
            actual: manifest.states.len(),
        });
    }

    let root = dir.canonicalize().map_err(|error| Refusal::Io {
        path: dir.display().to_string(),
        detail: error.to_string(),
    })?;

    let mut seen: BTreeSet<&str> = BTreeSet::new();
    let mut declared_digests = 0;
    for (index, state) in manifest.states.iter().enumerate() {
        if !seen.insert(state.name.as_str()) {
            return Err(Refusal::DuplicateState {
                name: state.name.clone(),
            });
        }
        check_state_name(&state.name)?;
        if verify_state(&root, index, state)? {
            declared_digests += 1;
        }
    }

    if let Some(artifacts) = &manifest.artifacts {
        if let Some(run_log) = &artifacts.run_log {
            let path = resolve_under(&root, "artifacts.run_log", run_log)?;
            match fs::metadata(&path) {
                Ok(metadata) if metadata.is_file() => {}
                Ok(_) => {
                    return Err(Refusal::MissingArtifact {
                        path: run_log.clone(),
                        detail: "not a regular file".to_string(),
                    })
                }
                Err(error) => {
                    return Err(Refusal::MissingArtifact {
                        path: run_log.clone(),
                        detail: error.kind().to_string(),
                    })
                }
            }
        }
    }

    Ok((manifest.states.len(), declared_digests))
}

/// Checks one state's screenshot. Returns whether a declared digest was
/// compared, so the caller can report how much was actually attested.
fn verify_state(root: &Path, index: usize, state: &manifest::State) -> Result<bool, Refusal> {
    let field = format!("states[{index}].screenshot");
    let path = resolve_under(root, &field, &state.screenshot)?;
    if let Some(declared) = &state.image_sha256 {
        if !sha256::is_hex_digest(declared) {
            return Err(Refusal::InvalidImageSha256 {
                state: state.name.clone(),
                value: declared.clone(),
            });
        }
    }
    let metadata = fs::metadata(&path).map_err(|error| Refusal::MissingImage {
        state: state.name.clone(),
        path: state.screenshot.clone(),
        detail: error.to_string(),
    })?;
    if !metadata.is_file() {
        return Err(Refusal::MissingImage {
            state: state.name.clone(),
            path: state.screenshot.clone(),
            detail: "not a regular file".to_string(),
        });
    }
    if metadata.len() > MAX_IMAGE_BYTES {
        return Err(Refusal::ImageTooLarge {
            state: state.name.clone(),
            bytes: metadata.len(),
            limit: MAX_IMAGE_BYTES,
        });
    }
    let bytes = fs::read(&path).map_err(|error| Refusal::Io {
        path: path.display().to_string(),
        detail: error.to_string(),
    })?;
    png::check(&bytes).map_err(|error: PngError| Refusal::ImageNotPng {
        state: state.name.clone(),
        detail: format!("{} ({})", error, error.code()),
    })?;
    let Some(expected) = &state.image_sha256 else {
        // The manifest makes no byte-identity claim; structure is all we can
        // honestly check, and the verdict says so.
        return Ok(false);
    };
    let actual = sha256::hex_digest(&bytes);
    if !sha256::hex_digests_equal(&actual, expected) {
        return Err(Refusal::ImageHashMismatch {
            state: state.name.clone(),
            expected: expected.clone(),
            actual,
        });
    }
    Ok(true)
}

fn check_state_name(name: &str) -> Result<(), Refusal> {
    let reason = if name.is_empty() {
        Some("empty")
    } else if name.len() > MAX_STATE_NAME_BYTES {
        Some("too_long")
    } else if name.contains('\0') {
        Some("nul")
    } else if name.contains('/') {
        Some("slash")
    } else if name.contains('\\') {
        Some("backslash")
    } else if name == "." || name == ".." {
        Some("dot_segment")
    } else if name.chars().any(char::is_control) {
        Some("control_character")
    } else {
        None
    };
    match reason {
        None => Ok(()),
        Some(reason) => Err(Refusal::InvalidStateName {
            name: name.to_string(),
            reason,
        }),
    }
}

fn resolve_under(root: &Path, field: &str, raw: &str) -> Result<PathBuf, Refusal> {
    let escape = |reason: &'static str| Refusal::PathEscape {
        field: field.to_string(),
        path: raw.to_string(),
        reason,
    };
    if raw.is_empty() {
        return Err(escape("empty"));
    }
    if raw.len() > MAX_PATH_BYTES {
        return Err(escape("too_long"));
    }
    if raw.contains('\0') {
        return Err(escape("nul"));
    }
    if raw.contains('\\') {
        return Err(escape("backslash"));
    }
    if raw.starts_with('/') {
        return Err(escape("absolute"));
    }
    let bytes = raw.as_bytes();
    if bytes.len() >= 2 && bytes[1] == b':' && bytes[0].is_ascii_alphabetic() {
        return Err(escape("drive_prefix"));
    }
    if raw.split('/').any(|component| component == "..") {
        return Err(escape("parent_segment"));
    }

    let joined = root.join(raw);
    match joined.canonicalize() {
        Ok(real) if real.starts_with(root) => Ok(real),
        Ok(_) => Err(escape("outside_root")),
        Err(_) => Ok(joined),
    }
}

fn is_git_sha(text: &str) -> bool {
    text.len() == 40 && text.bytes().all(|byte| byte.is_ascii_hexdigit())
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum ApprovalKind {
    Owner,
    Release,
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct ApprovalClaim {
    kind: ApprovalKind,
    field: String,
}

/// Looks for a member that claims an approval a machine cannot grant.
///
/// The scan is deliberately broad about *shape*: any key that is `approved`,
/// ends in `_approval` or `_approved`, ends in `_sign_off`, or is an `approvals`
/// object counts. The value must be truthy, because `"owner_visual_approval":
/// false` is not a claim.
fn scan_approval(value: &Value) -> Option<ApprovalClaim> {
    let mut stack: Vec<(&Value, String)> = vec![(value, String::new())];
    while let Some((value, path)) = stack.pop() {
        match value {
            Value::Object(members) => {
                for (key, child) in members {
                    let child_path = if path.is_empty() {
                        key.clone()
                    } else {
                        format!("{path}.{key}")
                    };
                    if let Some(kind) = approval_kind(key, child) {
                        return Some(ApprovalClaim {
                            kind,
                            field: child_path,
                        });
                    }
                    stack.push((child, child_path));
                }
            }
            Value::Array(items) => {
                for (index, child) in items.iter().enumerate() {
                    stack.push((child, format!("{path}[{index}]")));
                }
            }
            _ => {}
        }
    }
    None
}

fn approval_kind(key: &str, value: &Value) -> Option<ApprovalKind> {
    let lower = key.to_ascii_lowercase();
    if lower == "approvals" {
        let Some(members) = value.as_object() else {
            return if is_truthy(value) {
                Some(ApprovalKind::Owner)
            } else {
                None
            };
        };
        for (inner_key, inner) in members {
            if !is_truthy(inner) {
                continue;
            }
            return Some(if inner_key.to_ascii_lowercase().contains("release") {
                ApprovalKind::Release
            } else {
                ApprovalKind::Owner
            });
        }
        return None;
    }
    let shaped = lower == "approved"
        || lower.ends_with("_approval")
        || lower.ends_with("_approved")
        || lower.ends_with("_sign_off")
        || lower == "signoff";
    if !shaped || !is_truthy(value) {
        return None;
    }
    Some(if lower.contains("release") {
        ApprovalKind::Release
    } else {
        ApprovalKind::Owner
    })
}

fn is_truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(value) => *value,
        Value::Number(raw) => raw.parse::<f64>().is_ok_and(|number| number != 0.0),
        Value::String(text) => !text.is_empty(),
        Value::Array(items) => !items.is_empty(),
        Value::Object(members) => !members.is_empty(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::json::parse_str;

    #[test]
    fn approval_scan_finds_top_level_and_nested_claims() {
        let value = parse_str(r#"{"owner_visual_approval": true}"#).unwrap();
        let claim = scan_approval(&value).unwrap();
        assert_eq!(claim.kind, ApprovalKind::Owner);
        assert_eq!(claim.field, "owner_visual_approval");

        let value = parse_str(r#"{"build": {"release_approved": true}}"#).unwrap();
        let claim = scan_approval(&value).unwrap();
        assert_eq!(claim.kind, ApprovalKind::Release);
        assert_eq!(claim.field, "build.release_approved");

        let value = parse_str(r#"{"states": [{"signed_off": false}]}"#).unwrap();
        assert!(scan_approval(&value).is_none());

        let value = parse_str(r#"{"approvals": {"release": true}}"#).unwrap();
        let claim = scan_approval(&value).unwrap();
        assert_eq!(claim.kind, ApprovalKind::Release);
        assert_eq!(claim.field, "approvals");
    }

    #[test]
    fn approval_scan_ignores_false_and_empty_claims() {
        for text in [
            r#"{"owner_visual_approval": false}"#,
            r#"{"owner_visual_approval": ""}"#,
            r#"{"owner_visual_approval": 0}"#,
            r#"{"owner_visual_approval": []}"#,
            r#"{"owner_visual_approval": {}}"#,
            r#"{"approvals": {"owner_visual": false}}"#,
        ] {
            let value = parse_str(text).unwrap();
            assert!(scan_approval(&value).is_none(), "{text}");
        }
    }

    #[test]
    fn path_jail_refuses_escapes_before_touching_the_filesystem() {
        let root = Path::new("/tmp/capture");
        for (raw, reason) in [
            ("", "empty"),
            ("/etc/passwd", "absolute"),
            ("../escape.png", "parent_segment"),
            ("a/../../escape.png", "parent_segment"),
            ("..\\escape.png", "backslash"),
            ("C:/Windows/win.ini", "drive_prefix"),
            ("a\0b", "nul"),
        ] {
            match resolve_under(root, "states[0].screenshot", raw) {
                Err(Refusal::PathEscape { reason: got, .. }) => assert_eq!(got, reason, "{raw:?}"),
                other => panic!("{raw:?} -> {other:?}"),
            }
        }
        assert!(resolve_under(root, "states[0].screenshot", "sub/frame.png").is_ok());
    }

    #[test]
    fn state_names_are_filename_safe() {
        assert!(check_state_name("06-quick-controls").is_ok());
        for (name, reason) in [
            ("", "empty"),
            (".", "dot_segment"),
            ("..", "dot_segment"),
            ("a/b", "slash"),
            ("a\\b", "backslash"),
            ("a\u{7}b", "control_character"),
            ("a\0b", "nul"),
        ] {
            match check_state_name(name) {
                Err(Refusal::InvalidStateName { reason: got, .. }) => {
                    assert_eq!(got, reason, "{name:?}")
                }
                other => panic!("{name:?} -> {other:?}"),
            }
        }
        assert_eq!(
            check_state_name(&"n".repeat(MAX_STATE_NAME_BYTES + 1)),
            Err(Refusal::InvalidStateName {
                name: "n".repeat(MAX_STATE_NAME_BYTES + 1),
                reason: "too_long"
            })
        );
    }

    #[test]
    fn git_shas_and_codes_are_stable() {
        assert!(is_git_sha("0123456789abcdef0123456789abcdef01234567"));
        assert!(is_git_sha("0123456789ABCDEF0123456789ABCDEF01234567"));
        assert!(!is_git_sha("0123456789abcdef0123456789abcdef0123456"));
        assert!(!is_git_sha("0123456789abcdef0123456789abcdef0123456g"));
        assert_eq!(
            Refusal::OwnerApprovalClaimed {
                field: "x".to_string()
            }
            .code(),
            "owner_approval_claimed"
        );
        assert!(Verdict::Verified {
            states: 8,
            declared_digests: 8
        }
        .is_verified());
        assert_eq!(
            Verdict::Verified {
                states: 8,
                declared_digests: 8
            }
            .code(),
            "verified"
        );
        assert_eq!(Verdict::Refused(Refusal::NoStates).code(), "no_states");
    }
}
