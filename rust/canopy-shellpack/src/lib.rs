//! Dependency-free Rust port of the Canopy Shell Pack loader decision engine.
//!
//! The Python source of truth is `canopy_features/shellpack/loader.py` (merged
//! as change #861). This crate answers the same questions, with the same
//! verdicts and the same stable refusal codes, and it is just as pure: no
//! file is opened, created, hashed, chmodded or removed; no QML is imported;
//! no shell, subprocess, clock, socket or random source is used. A caller reads
//! the pack bytes, supplies an inventory of what it observed, and executes the
//! returned [`Operation`] list itself.
//!
//! # Surface
//!
//! | Phase | Function | Input | Output |
//! | --- | --- | --- | --- |
//! | parse | [`parse_manifest`] | manifest bytes | [`Manifest`] |
//! | prepare | [`prepare`] | manifest bytes, host API maximum, roots, pack inventory | [`PreparedPack`] |
//! | apply | [`apply`] | prepared pack | ordered [`Operation`] list |
//! | verify | [`verify`] | prepared pack, installed inventory | `Ok(())` or [`Refusal`] |
//! | rollback | [`rollback`] | prepared pack, applied-path journal, installed inventory | inverse [`Operation`] list |
//!
//! Every refusal is a [`RefusalReason`] plus one printable sentence of at most
//! [`MAX_MESSAGE_CHARS`] characters. [`RefusalReason::as_str`] is the stable
//! code a caller should log; the code, not the sentence, is the contract.
//!
//! # Trust policy
//!
//! An executable QML file is accepted only when the manifest declares
//! `trust: "first-party"`. That declaration is not proof: authenticating it
//! (a signature or an equivalent provenance check) is the caller's job before
//! it hands the document to [`parse_manifest`] or [`prepare`]. The policy is
//! re-applied at every phase, so a caller-constructed [`PreparedPack`] cannot
//! smuggle executable QML past [`apply`], [`verify`] or [`rollback`].
//!
//! `api_minimum` above the caller's host maximum is [`RefusalReason::ApiTooNew`];
//! a path outside the pack root is [`RefusalReason::PathEscape`]; mode bits are
//! validated as an octal string during parsing and as a permission value during
//! phase revalidation.
//!
//! # Guarantees
//!
//! * `#![forbid(unsafe_code)]`, no dependencies, std only.
//! * No input can panic: every index, slice and arithmetic step is checked or
//!   bounded, and the hostile corpus in `tests/no_panic_corpus.rs` exercises
//!   generated mutants.
//! * The four phases are total functions over their typed inputs.
//!
//! Where the port cannot be identical to Python, the crate README lists every
//! divergence by name. The differential test
//! (`src/differential.rs`) replays all 42 decision vectors from
//! `tests/test_c100_shellpack_loader.py` and requires the same verdict for each.

#![forbid(unsafe_code)]
#![deny(missing_docs)]
#![deny(missing_debug_implementations)]

mod json;
pub mod manifest;
pub mod phase;

pub use manifest::{parse_manifest, parse_manifest_str, Manifest, ManifestFile};
pub use phase::{apply, prepare, rollback, verify, PreparedPack};

use core::fmt;

/// Largest accepted manifest document (UTF-8 bytes).
pub const MAX_MANIFEST_BYTES: usize = 65_536;
/// Largest number of files a single pack may install.
pub const MAX_FILES: usize = 256;
/// Largest accepted size for one installed file.
pub const MAX_FILE_BYTES: u64 = 1_048_576;
/// Largest accepted total installed size for one pack.
pub const MAX_TOTAL_BYTES: u64 = 8_388_608;
/// Largest accepted number of observed entries in one caller inventory.
pub const MAX_INVENTORY_ENTRIES: usize = 4_096;
/// Every refusal sentence is truncated to this many characters.
pub const MAX_MESSAGE_CHARS: usize = 160;

/// Closed set of reasons a phase can refuse a pack or a transition.
///
/// [`RefusalReason::as_str`] is the reference's stable code, identical to the
/// Python `RefusalReason` value. Formatting a refusal must never be the only
/// record of why something was refused: log the code.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum RefusalReason {
    /// The manifest document exceeded [`MAX_MANIFEST_BYTES`].
    ManifestTooLarge,
    /// The manifest was not one valid UTF-8 JSON object.
    ManifestMalformed,
    /// A JSON object repeated a field.
    DuplicateField,
    /// A required schema field was absent.
    MissingField,
    /// A field outside the schema was present.
    UnknownField,
    /// An unknown field's name claimed a capability, permission or execution.
    CapabilityFieldClaim,
    /// `id` was not a lowercase reverse-DNS name.
    IdInvalid,
    /// `version` was not numeric `MAJOR.MINOR.PATCH`.
    VersionInvalid,
    /// `api_minimum` was not an integer from 1 to 10000.
    ApiMinimumInvalid,
    /// `trust` was not `first-party` or `third-party`.
    TrustInvalid,
    /// `files` was not a non-empty bounded array.
    FilesInvalid,
    /// A file entry was not one object with the exact schema.
    FileEntryInvalid,
    /// Two entries declared the same path.
    DuplicatePath,
    /// A declared or observed path was not a contained relative path.
    PathEscape,
    /// A file entry had no `sha256` member, or it was `null`.
    DigestMissing,
    /// A digest was not 64 lowercase hexadecimal characters.
    DigestInvalid,
    /// An observed digest differed from the declared digest.
    DigestMismatch,
    /// A file mode was not an octal string such as `0644`, or was out of range.
    ModeInvalid,
    /// A `.qml` file carried an execute bit in an untrusted pack.
    ExecutableQmlUntrusted,
    /// The pack's `api_minimum` exceeded the host's maximum.
    ApiTooNew,
    /// The caller's `host_api_max` was outside 1..=10000.
    HostApiInvalid,
    /// A pack or install root was not an absolute clean path.
    RootInvalid,
    /// The pack inventory contained a symlink.
    PackSymlink,
    /// The pack inventory contained an entry that is neither file nor directory.
    PackEntryNotRegular,
    /// A declared file was absent from the pack inventory.
    PackFileMissing,
    /// One pack file exceeded [`MAX_FILE_BYTES`].
    PackFileTooLarge,
    /// The pack's declared files exceeded [`MAX_TOTAL_BYTES`].
    PackTooLarge,
    /// A caller inventory was malformed, repeated a path, or had a bad field.
    InventoryInvalid,
    /// An installed file was missing.
    InstallVerifyMissing,
    /// The installed tree contained an entry the manifest does not own.
    InstallVerifyExtra,
    /// An installed file's digest differed from the manifest.
    InstallVerifyDigest,
    /// An installed file's permission bits differed from the manifest.
    InstallVerifyMode,
    /// An installed path was a symlink.
    InstallVerifySymlink,
    /// An installed path was not a regular file.
    InstallVerifyKind,
    /// Rollback was asked to delete a path the manifest does not own.
    RollbackUnownedPath,
    /// An installed file changed after apply, so rollback refused to delete it.
    RollbackModifiedFile,
}

impl RefusalReason {
    /// Every reason in the closed set, in declaration order.
    pub const ALL: [Self; 36] = [
        Self::ManifestTooLarge,
        Self::ManifestMalformed,
        Self::DuplicateField,
        Self::MissingField,
        Self::UnknownField,
        Self::CapabilityFieldClaim,
        Self::IdInvalid,
        Self::VersionInvalid,
        Self::ApiMinimumInvalid,
        Self::TrustInvalid,
        Self::FilesInvalid,
        Self::FileEntryInvalid,
        Self::DuplicatePath,
        Self::PathEscape,
        Self::DigestMissing,
        Self::DigestInvalid,
        Self::DigestMismatch,
        Self::ModeInvalid,
        Self::ExecutableQmlUntrusted,
        Self::ApiTooNew,
        Self::HostApiInvalid,
        Self::RootInvalid,
        Self::PackSymlink,
        Self::PackEntryNotRegular,
        Self::PackFileMissing,
        Self::PackFileTooLarge,
        Self::PackTooLarge,
        Self::InventoryInvalid,
        Self::InstallVerifyMissing,
        Self::InstallVerifyExtra,
        Self::InstallVerifyDigest,
        Self::InstallVerifyMode,
        Self::InstallVerifySymlink,
        Self::InstallVerifyKind,
        Self::RollbackUnownedPath,
        Self::RollbackModifiedFile,
    ];

    /// The reference's stable refusal code, e.g. `"EXECUTABLE_QML_UNTRUSTED"`.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::ManifestTooLarge => "MANIFEST_TOO_LARGE",
            Self::ManifestMalformed => "MANIFEST_MALFORMED",
            Self::DuplicateField => "DUPLICATE_FIELD",
            Self::MissingField => "MISSING_FIELD",
            Self::UnknownField => "UNKNOWN_FIELD",
            Self::CapabilityFieldClaim => "CAPABILITY_FIELD_CLAIM",
            Self::IdInvalid => "ID_INVALID",
            Self::VersionInvalid => "VERSION_INVALID",
            Self::ApiMinimumInvalid => "API_MINIMUM_INVALID",
            Self::TrustInvalid => "TRUST_INVALID",
            Self::FilesInvalid => "FILES_INVALID",
            Self::FileEntryInvalid => "FILE_ENTRY_INVALID",
            Self::DuplicatePath => "DUPLICATE_PATH",
            Self::PathEscape => "PATH_ESCAPE",
            Self::DigestMissing => "DIGEST_MISSING",
            Self::DigestInvalid => "DIGEST_INVALID",
            Self::DigestMismatch => "DIGEST_MISMATCH",
            Self::ModeInvalid => "MODE_INVALID",
            Self::ExecutableQmlUntrusted => "EXECUTABLE_QML_UNTRUSTED",
            Self::ApiTooNew => "API_TOO_NEW",
            Self::HostApiInvalid => "HOST_API_INVALID",
            Self::RootInvalid => "ROOT_INVALID",
            Self::PackSymlink => "PACK_SYMLINK",
            Self::PackEntryNotRegular => "PACK_ENTRY_NOT_REGULAR",
            Self::PackFileMissing => "PACK_FILE_MISSING",
            Self::PackFileTooLarge => "PACK_FILE_TOO_LARGE",
            Self::PackTooLarge => "PACK_TOO_LARGE",
            Self::InventoryInvalid => "INVENTORY_INVALID",
            Self::InstallVerifyMissing => "INSTALL_VERIFY_MISSING",
            Self::InstallVerifyExtra => "INSTALL_VERIFY_EXTRA",
            Self::InstallVerifyDigest => "INSTALL_VERIFY_DIGEST",
            Self::InstallVerifyMode => "INSTALL_VERIFY_MODE",
            Self::InstallVerifySymlink => "INSTALL_VERIFY_SYMLINK",
            Self::InstallVerifyKind => "INSTALL_VERIFY_KIND",
            Self::RollbackUnownedPath => "ROLLBACK_UNOWNED_PATH",
            Self::RollbackModifiedFile => "ROLLBACK_MODIFIED_FILE",
        }
    }
}

/// The manifest's declared provenance class.
///
/// The value is a declaration, not proof. A caller must authenticate a
/// `FirstParty` declaration before it trusts the pack; see the crate docs.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Trust {
    /// The manifest declares `first-party`; executable QML is allowed.
    FirstParty,
    /// The manifest declares `third-party`; executable QML is refused.
    ThirdParty,
}

impl Trust {
    /// The manifest text for this trust class.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::FirstParty => "first-party",
            Self::ThirdParty => "third-party",
        }
    }
}

/// Observed kind of one pack or installed-tree entry.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum EntryKind {
    /// A regular file.
    File,
    /// A directory.
    Directory,
    /// A symbolic link.
    Symlink,
    /// Anything else: device, FIFO, socket, unknown.
    Other,
}

/// Closed set of filesystem operations a caller may execute.
///
/// This crate never runs an operation; it returns them as data.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum OperationKind {
    /// Create one directory.
    CreateDirectory,
    /// Write one file from `source` to `path` with `mode`.
    WriteFile,
    /// Remove one file.
    RemoveFile,
    /// Remove one directory, only when empty.
    RemoveDirectory,
}

impl OperationKind {
    /// The stable operation code, e.g. `"WRITE_FILE"`.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::CreateDirectory => "CREATE_DIRECTORY",
            Self::WriteFile => "WRITE_FILE",
            Self::RemoveFile => "REMOVE_FILE",
            Self::RemoveDirectory => "REMOVE_DIRECTORY",
        }
    }
}

/// One caller-observed entry, relative to a pack or install root.
///
/// `sha256` is required for regular files and ignored otherwise. `mode` holds
/// permission bits; a full `stat` mode is accepted and verification masks it to
/// `0o7777`, exactly as the reference does.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EntryFact {
    /// Pack- or install-relative, canonical, contained path.
    pub path: String,
    /// Observed kind.
    pub kind: EntryKind,
    /// Observed size in bytes; meaningful only for regular files.
    pub size: u64,
    /// Observed lowercase SHA-256 for a regular file.
    pub sha256: Option<String>,
    /// Observed permission bits, optionally including file-type bits.
    pub mode: Option<u32>,
}

/// One exact filesystem operation, as data. This crate never runs it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Operation {
    /// What to do.
    pub kind: OperationKind,
    /// Absolute destination path (or the directory to create/remove).
    pub path: String,
    /// Absolute source path for [`OperationKind::WriteFile`].
    pub source: Option<String>,
    /// Expected digest for [`OperationKind::WriteFile`].
    pub sha256: Option<String>,
    /// Permission bits for [`OperationKind::WriteFile`].
    pub mode: Option<u32>,
}

/// A refusal: one closed-set reason plus one bounded printable sentence.
///
/// The sentence is for humans and is deliberately not a stable contract; use
/// [`Refusal::reason`] or [`Refusal::code`] for logging and comparisons.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Refusal {
    reason: RefusalReason,
    message: String,
}

impl Refusal {
    pub(crate) fn new(reason: RefusalReason, message: impl fmt::Display) -> Self {
        Self {
            reason,
            message: bounded(&message.to_string()),
        }
    }

    /// The closed-set reason.
    #[must_use]
    pub const fn reason(&self) -> RefusalReason {
        self.reason
    }

    /// The stable code for this reason, e.g. `"PATH_ESCAPE"`.
    #[must_use]
    pub const fn code(&self) -> &'static str {
        self.reason.as_str()
    }

    /// The bounded, printable explanation.
    #[must_use]
    pub fn message(&self) -> &str {
        &self.message
    }
}

impl fmt::Display for Refusal {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(formatter, "{}: {}", self.code(), self.message)
    }
}

impl std::error::Error for Refusal {}

/// Fold a message to one printable line and enforce the length bound.
fn bounded(message: &str) -> String {
    let folded: String = message
        .chars()
        .map(|ch| if is_printable(ch) { ch } else { ' ' })
        .collect();
    let collapsed = folded.split_whitespace().collect::<Vec<_>>().join(" ");
    if collapsed.chars().count() > MAX_MESSAGE_CHARS {
        let kept: String = collapsed.chars().take(MAX_MESSAGE_CHARS - 3).collect();
        format!("{}...", kept.trim_end())
    } else {
        collapsed
    }
}

/// `str.isprintable()` for the ASCII text this crate emits.
///
/// Python also refuses Unicode format, surrogate, private-use and unassigned
/// code points; `std` has no category tables, so the port refuses control
/// characters and Unicode whitespace and keeps other printable characters.
fn is_printable(ch: char) -> bool {
    ch == ' ' || (!ch.is_control() && !ch.is_whitespace())
}

#[cfg(test)]
mod differential;
