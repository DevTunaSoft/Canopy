//! The four phases, as pure functions returning data.
//!
//! Nothing here touches the filesystem. `prepare` compares a declared manifest
//! with a caller-supplied inventory, `apply` returns the operations that would
//! install the pack, `verify` compares an installed inventory with the manifest
//! and `rollback` returns the inverse operations for the paths the caller
//! journalled as written.
//!
//! Every phase revalidates the [`PreparedPack`] it is given. The fields are
//! public so a caller can construct or transport one without this crate, which
//! means a forged or mutated value must not be able to bypass the trust policy,
//! the API gate or the path rules; the revalidation order mirrors the Python
//! `_prepared_failure` exactly.

use std::collections::{BTreeMap, BTreeSet};

use crate::manifest::{is_digest, is_safe_relative_path, Manifest, ManifestFile};
use crate::{
    EntryFact, EntryKind, Operation, OperationKind, Refusal, RefusalReason, Trust, MAX_FILES,
    MAX_FILE_BYTES, MAX_INVENTORY_ENTRIES, MAX_TOTAL_BYTES,
};

/// Validated inputs bound to the roots the caller supplied.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PreparedPack {
    /// The validated manifest.
    pub manifest: Manifest,
    /// Absolute, normalised source root.
    pub pack_root: String,
    /// Absolute, normalised destination root.
    pub install_root: String,
    /// The host API maximum the pack was checked against.
    pub host_api_max: u32,
}

fn fail(reason: RefusalReason, message: impl core::fmt::Display) -> Refusal {
    Refusal::new(reason, message)
}

/// Validate a declared pack against observed bytes and the host API.
///
/// `pack_entries` is the caller's inventory of the pack tree; each digest and
/// size must have been read from disk. This function only compares the data and
/// returns a [`PreparedPack`]; it reads nothing itself.
///
/// # Errors
///
/// Returns the same [`RefusalReason`] the Python loader returns for the same
/// inputs, in the same order: host API, roots, manifest schema, API minimum,
/// executable-QML policy, pack inventory, then per-file size and digest.
pub fn prepare(
    raw_manifest: &[u8],
    host_api_max: u32,
    pack_root: &str,
    install_root: &str,
    pack_entries: &[EntryFact],
) -> Result<PreparedPack, Refusal> {
    if !(1..=10_000).contains(&host_api_max) {
        return Err(fail(
            RefusalReason::HostApiInvalid,
            "host_api_max must be an integer from 1 to 10000",
        ));
    }
    let root = normalise_root(pack_root).ok_or_else(|| {
        fail(
            RefusalReason::RootInvalid,
            "pack root must be an absolute clean path",
        )
    })?;
    let destination = normalise_root(install_root).ok_or_else(|| {
        fail(
            RefusalReason::RootInvalid,
            "install root must be an absolute clean path",
        )
    })?;
    if inside(&destination, &root) {
        return Err(fail(
            RefusalReason::RootInvalid,
            "install root must not be inside the pack root",
        ));
    }

    let manifest = crate::parse_manifest(raw_manifest)?;

    if manifest.api_minimum > host_api_max {
        return Err(fail(
            RefusalReason::ApiTooNew,
            format!(
                "pack needs API {} but host maximum is {host_api_max}",
                manifest.api_minimum
            ),
        ));
    }

    for declared in &manifest.files {
        if is_executable_qml(declared) && !manifest.is_first_party() {
            return Err(fail(
                RefusalReason::ExecutableQmlUntrusted,
                format!("{} is executable QML in an untrusted pack", declared.path),
            ));
        }
    }

    let facts = normalise_entries(pack_entries)?;

    for (path, fact) in &facts {
        if fact.kind == EntryKind::Symlink {
            return Err(fail(
                RefusalReason::PackSymlink,
                format!("pack contains symlink {path}"),
            ));
        }
        if fact.kind == EntryKind::Other {
            return Err(fail(
                RefusalReason::PackEntryNotRegular,
                format!("pack contains non-regular entry {path}"),
            ));
        }
    }

    let mut total: u64 = 0;
    for declared in &manifest.files {
        let fact = facts.get(&declared.path).copied();
        let fact = match fact {
            None => {
                return Err(fail(
                    RefusalReason::PackFileMissing,
                    format!("pack is missing declared file {}", declared.path),
                ));
            }
            Some(fact) if fact.kind == EntryKind::Directory => {
                return Err(fail(
                    RefusalReason::PackFileMissing,
                    format!("pack is missing declared file {}", declared.path),
                ));
            }
            Some(fact) => fact,
        };
        if fact.kind != EntryKind::File {
            return Err(fail(
                RefusalReason::PackEntryNotRegular,
                format!("declared path {} is not a regular file", declared.path),
            ));
        }
        if fact.size > MAX_FILE_BYTES {
            return Err(fail(
                RefusalReason::PackFileTooLarge,
                format!("{} exceeds {MAX_FILE_BYTES} bytes", declared.path),
            ));
        }
        let digest = fact.sha256.as_ref().ok_or_else(|| {
            fail(
                RefusalReason::InventoryInvalid,
                format!("inventory has no digest for {}", declared.path),
            )
        })?;
        if digest != &declared.sha256 {
            return Err(fail(
                RefusalReason::DigestMismatch,
                format!("digest mismatch for {}", declared.path),
            ));
        }
        total = total.saturating_add(fact.size);
    }

    if total > MAX_TOTAL_BYTES {
        return Err(fail(
            RefusalReason::PackTooLarge,
            format!("pack totals {total} bytes, above {MAX_TOTAL_BYTES}"),
        ));
    }

    Ok(PreparedPack {
        manifest,
        pack_root: root,
        install_root: destination,
        host_api_max,
    })
}

/// Compute the exact install operations as immutable data.
///
/// Directories are created parent-first, then files are written in lexical path
/// order. [`Operation::source`] is the pack file to read; [`Operation::path`] is
/// the destination. Nothing is executed here.
///
/// # Errors
///
/// Revalidates `prepared` first, so a forged or mutated value cannot bypass the
/// trust policy, API gate or path rules.
pub fn apply(prepared: &PreparedPack) -> Result<Vec<Operation>, Refusal> {
    revalidate(prepared)?;
    let mut directories: BTreeSet<String> = BTreeSet::new();
    for declared in &prepared.manifest.files {
        for directory in parent_directories(&declared.path) {
            directories.insert(directory);
        }
    }

    let mut ordered: Vec<&String> = directories.iter().collect();
    ordered.sort_by(|left, right| directory_key(left.as_str()).cmp(&directory_key(right.as_str())));

    let mut operations = Vec::with_capacity(ordered.len() + prepared.manifest.files.len());
    for directory in ordered {
        operations.push(Operation {
            kind: OperationKind::CreateDirectory,
            path: join(&prepared.install_root, directory),
            source: None,
            sha256: None,
            mode: None,
        });
    }

    let mut files: Vec<&ManifestFile> = prepared.manifest.files.iter().collect();
    files.sort_by(|left, right| left.path.cmp(&right.path));
    for declared in files {
        operations.push(Operation {
            kind: OperationKind::WriteFile,
            path: join(&prepared.install_root, &declared.path),
            source: Some(join(&prepared.pack_root, &declared.path)),
            sha256: Some(declared.sha256.clone()),
            mode: Some(declared.mode),
        });
    }
    Ok(operations)
}

/// Compare an installed tree against the manifest, failing closed.
///
/// An installed entry the manifest does not own (other than a directory) is an
/// [`RefusalReason::InstallVerifyExtra`] refusal. Missing files, changed
/// digests, changed permission bits, symlinks and non-regular entries are each
/// their own refusal.
///
/// # Errors
///
/// Revalidates `prepared` first, then refuses in sorted path order.
pub fn verify(prepared: &PreparedPack, installed_entries: &[EntryFact]) -> Result<(), Refusal> {
    revalidate(prepared)?;
    let facts = normalise_entries(installed_entries)?;
    let owned: BTreeMap<&str, &ManifestFile> = prepared
        .manifest
        .files
        .iter()
        .map(|declared| (declared.path.as_str(), declared))
        .collect();

    for (path, fact) in &facts {
        if owned.contains_key(path.as_str()) || fact.kind == EntryKind::Directory {
            continue;
        }
        return Err(fail(
            RefusalReason::InstallVerifyExtra,
            format!("installed tree has unowned entry {path}"),
        ));
    }

    for (path, declared) in &owned {
        let Some(fact) = facts.get(*path).copied() else {
            return Err(fail(
                RefusalReason::InstallVerifyMissing,
                format!("installed file is missing: {path}"),
            ));
        };
        if fact.kind == EntryKind::Symlink {
            return Err(fail(
                RefusalReason::InstallVerifySymlink,
                format!("installed path is a symlink: {path}"),
            ));
        }
        if fact.kind != EntryKind::File {
            return Err(fail(
                RefusalReason::InstallVerifyKind,
                format!("installed path is not a regular file: {path}"),
            ));
        }
        if fact.sha256.as_deref() != Some(declared.sha256.as_str()) {
            return Err(fail(
                RefusalReason::InstallVerifyDigest,
                format!("installed digest differs: {path}"),
            ));
        }
        let mode = fact.mode.ok_or_else(|| {
            fail(
                RefusalReason::InstallVerifyMode,
                format!("installed mode differs: {path}"),
            )
        })?;
        if (mode & 0o7777) != declared.mode {
            return Err(fail(
                RefusalReason::InstallVerifyMode,
                format!("installed mode differs: {path}"),
            ));
        }
    }
    Ok(())
}

/// Compute the inverse of an apply plan without deleting unowned data.
///
/// `applied_paths` is the caller's journal of pack-relative paths the apply
/// phase actually wrote. Every path must be owned by the manifest; otherwise the
/// whole rollback is refused with [`RefusalReason::RollbackUnownedPath`]. A file
/// whose installed digest no longer matches the manifest is refused with
/// [`RefusalReason::RollbackModifiedFile`]. Unrelated installed files are never
/// included in the returned operations.
///
/// # Errors
///
/// Revalidates `prepared` first, then checks the journal in the order given.
pub fn rollback(
    prepared: &PreparedPack,
    applied_paths: &[String],
    installed_entries: &[EntryFact],
) -> Result<Vec<Operation>, Refusal> {
    revalidate(prepared)?;
    let owned: BTreeMap<&str, &ManifestFile> = prepared
        .manifest
        .files
        .iter()
        .map(|declared| (declared.path.as_str(), declared))
        .collect();

    let mut journal: BTreeSet<&str> = BTreeSet::new();
    for path in applied_paths {
        if !is_safe_relative_path(path) {
            return Err(fail(
                RefusalReason::PathEscape,
                "applied path is not a contained relative path",
            ));
        }
        if !owned.contains_key(path.as_str()) {
            return Err(fail(
                RefusalReason::RollbackUnownedPath,
                format!("rollback would delete unowned path {path}"),
            ));
        }
        journal.insert(path.as_str());
    }

    let facts = normalise_entries(installed_entries)?;

    let mut present: Vec<&str> = Vec::with_capacity(journal.len());
    for path in &journal {
        let Some(fact) = facts.get(*path).copied() else {
            continue;
        };
        let declared = owned[*path];
        if fact.kind != EntryKind::File {
            return Err(fail(
                RefusalReason::RollbackModifiedFile,
                format!("installed path is not the file that was written: {path}"),
            ));
        }
        if fact.sha256.as_deref() != Some(declared.sha256.as_str()) {
            return Err(fail(
                RefusalReason::RollbackModifiedFile,
                format!("installed file changed after apply: {path}"),
            ));
        }
        present.push(path);
    }

    let mut operations = Vec::with_capacity(present.len() + journal.len());
    for path in present.iter().rev() {
        operations.push(Operation {
            kind: OperationKind::RemoveFile,
            path: join(&prepared.install_root, path),
            source: None,
            sha256: None,
            mode: None,
        });
    }

    let mut directories: BTreeSet<String> = BTreeSet::new();
    for path in &journal {
        for directory in parent_directories(path) {
            directories.insert(directory);
        }
    }
    let mut ordered: Vec<&String> = directories.iter().collect();
    ordered.sort_by(|left, right| directory_key(left.as_str()).cmp(&directory_key(right.as_str())));
    for directory in ordered.iter().rev() {
        operations.push(Operation {
            kind: OperationKind::RemoveDirectory,
            path: join(&prepared.install_root, directory.as_str()),
            source: None,
            sha256: None,
            mode: None,
        });
    }

    Ok(operations)
}

/// The executable-QML rule: a `.qml` suffix with any execute bit.
fn is_executable_qml(declared: &ManifestFile) -> bool {
    declared.path.to_ascii_lowercase().ends_with(".qml") && declared.mode & 0o111 != 0
}

/// Sort key for directory creation and removal: shallower first, then lexical.
fn directory_key(path: &str) -> (usize, &str) {
    (path.matches('/').count(), path)
}

/// Every parent directory of a relative path, shallowest first.
fn parent_directories(path: &str) -> Vec<String> {
    let parts: Vec<&str> = path.split('/').collect();
    let mut directories = Vec::with_capacity(parts.len().saturating_sub(1));
    for length in 1..parts.len() {
        directories.push(parts.get(..length).unwrap_or_default().join("/"));
    }
    directories
}

/// Validate an absolute pack or install root and use forward slashes.
///
/// Mirrors `_normalise_root`: absolute POSIX or drive path, forward slashes,
/// no `..`, `.` or empty component after the first, no trailing slash except
/// for the root itself and a bare drive root.
fn normalise_root(value: &str) -> Option<String> {
    if value.is_empty() || value.chars().count() > 4_096 {
        return None;
    }
    if !value.chars().all(root_printable) {
        return None;
    }
    let mut text = value.replace('\\', "/");
    if text.starts_with("//") {
        return None;
    }
    if !(text == "/" || text.starts_with('/') || drive_prefix(&text)) {
        return None;
    }
    if is_drive_root(&text) {
        return Some(text);
    }
    if text == "/" {
        return Some(text);
    }
    if text.ends_with('/') {
        text.pop();
    }
    let parts: Vec<&str> = text.split('/').collect();
    for part in parts.iter().skip(1) {
        if part.is_empty() || *part == "." || *part == ".." {
            return None;
        }
    }
    Some(text)
}

fn drive_prefix(text: &str) -> bool {
    let bytes = text.as_bytes();
    bytes.len() >= 3
        && bytes.first().is_some_and(u8::is_ascii_alphabetic)
        && bytes.get(1) == Some(&b':')
        && bytes.get(2) == Some(&b'/')
}

fn is_drive_root(text: &str) -> bool {
    text.len() == 3 && drive_prefix(text)
}

/// `str.isprintable()` approximation for a root path.
fn root_printable(ch: char) -> bool {
    ch == ' ' || (!ch.is_control() && !ch.is_whitespace())
}

/// True when `destination` is `root` or lies inside it.
fn inside(destination: &str, root: &str) -> bool {
    let root = root.trim_end_matches('/');
    destination == root || destination.starts_with(&format!("{root}/"))
}

/// Join a normalised root with a relative path, keeping one separator.
fn join(root: &str, relative: &str) -> String {
    if root.ends_with('/') {
        format!("{root}{relative}")
    } else {
        format!("{root}/{relative}")
    }
}

/// Validate a caller inventory without leaking built-in exceptions.
fn normalise_entries(entries: &[EntryFact]) -> Result<BTreeMap<String, &EntryFact>, Refusal> {
    if entries.len() > MAX_INVENTORY_ENTRIES {
        return Err(fail(
            RefusalReason::InventoryInvalid,
            format!("inventory exceeds {MAX_INVENTORY_ENTRIES} entries"),
        ));
    }
    let mut facts: BTreeMap<String, &EntryFact> = BTreeMap::new();
    for fact in entries {
        if !is_safe_relative_path(&fact.path) {
            return Err(fail(
                RefusalReason::PathEscape,
                "inventory path is not a contained relative path",
            ));
        }
        if let Some(digest) = &fact.sha256 {
            if !is_digest(digest) {
                return Err(fail(
                    RefusalReason::InventoryInvalid,
                    "inventory digest is not lowercase SHA-256",
                ));
            }
        }
        if let Some(mode) = fact.mode {
            if mode > 0xFFFF {
                return Err(fail(
                    RefusalReason::InventoryInvalid,
                    "inventory mode is not a permission-bit integer",
                ));
            }
        }
        if facts.contains_key(&fact.path) {
            return Err(fail(
                RefusalReason::InventoryInvalid,
                format!("inventory repeats path {}", fact.path),
            ));
        }
        facts.insert(fact.path.clone(), fact);
    }
    Ok(facts)
}

/// Re-validate a [`PreparedPack`] at every public phase boundary.
///
/// Public fields can be set by a caller. A forged or mutated prepared value
/// must not bypass the trust policy, API gate or path rules.
fn revalidate(prepared: &PreparedPack) -> Result<(), Refusal> {
    let manifest = &prepared.manifest;
    if !(1..=10_000).contains(&manifest.api_minimum) {
        return Err(fail(
            RefusalReason::ApiMinimumInvalid,
            "prepared api_minimum is invalid",
        ));
    }
    if !(1..=10_000).contains(&prepared.host_api_max) {
        return Err(fail(
            RefusalReason::HostApiInvalid,
            "prepared host_api_max is invalid",
        ));
    }
    if manifest.api_minimum > prepared.host_api_max {
        return Err(fail(
            RefusalReason::ApiTooNew,
            format!(
                "prepared pack needs API {} but host maximum is {}",
                manifest.api_minimum, prepared.host_api_max
            ),
        ));
    }
    let Some(root) = normalise_root(&prepared.pack_root) else {
        return Err(fail(
            RefusalReason::RootInvalid,
            "prepared roots must be absolute clean paths",
        ));
    };
    let Some(destination) = normalise_root(&prepared.install_root) else {
        return Err(fail(
            RefusalReason::RootInvalid,
            "prepared roots must be absolute clean paths",
        ));
    };
    if root != prepared.pack_root || destination != prepared.install_root {
        return Err(fail(
            RefusalReason::RootInvalid,
            "prepared roots are not in normal form",
        ));
    }
    if inside(&destination, &root) {
        return Err(fail(
            RefusalReason::RootInvalid,
            "install root must not be inside the pack root",
        ));
    }

    let files = &manifest.files;
    if files.is_empty() || files.len() > MAX_FILES {
        return Err(fail(
            RefusalReason::FilesInvalid,
            "prepared files must be a non-empty bounded tuple",
        ));
    }
    let mut seen: BTreeSet<&str> = BTreeSet::new();
    for declared in files {
        if !is_safe_relative_path(&declared.path) {
            return Err(fail(
                RefusalReason::PathEscape,
                "prepared file path is not contained by the pack root",
            ));
        }
        if !seen.insert(declared.path.as_str()) {
            return Err(fail(
                RefusalReason::DuplicatePath,
                format!("prepared files repeat path {}", declared.path),
            ));
        }
        if !is_digest(&declared.sha256) {
            return Err(fail(
                RefusalReason::DigestInvalid,
                "prepared sha256 is not 64 lowercase hex characters",
            ));
        }
        if declared.mode > 0o777 {
            return Err(fail(
                RefusalReason::ModeInvalid,
                "prepared mode is not a permission value",
            ));
        }
        if is_executable_qml(declared) && manifest.trust != Trust::FirstParty {
            return Err(fail(
                RefusalReason::ExecutableQmlUntrusted,
                format!("{} is executable QML in an untrusted pack", declared.path),
            ));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::{inside, join, normalise_root};

    #[test]
    fn roots_are_normalised_without_guessing() {
        assert_eq!(
            normalise_root("/packs/demo").as_deref(),
            Some("/packs/demo")
        );
        assert_eq!(
            normalise_root("/packs/demo/").as_deref(),
            Some("/packs/demo")
        );
        assert_eq!(
            normalise_root("C:\\packs\\demo").as_deref(),
            Some("C:/packs/demo")
        );
        assert_eq!(normalise_root("C:/").as_deref(), Some("C:/"));
        assert_eq!(normalise_root("/").as_deref(), Some("/"));
        for bad in [
            "",
            "relative/path",
            "//server/share",
            "/a/../b",
            "/a//b",
            "/a/./b",
            "C://packs",
            "C:",
        ] {
            assert_eq!(normalise_root(bad), None, "{bad:?}");
        }
    }

    #[test]
    fn containment_and_joining_match_the_reference() {
        assert!(!inside("/state/demo", "/packs/demo"));
        assert!(inside("/packs/demo/installed", "/packs/demo"));
        assert!(inside("/packs/demo", "/packs/demo"));
        assert!(!inside("/packs/demolition", "/packs/demo"));
        assert_eq!(join("/state/demo", "ui"), "/state/demo/ui");
        assert_eq!(join("/", "ui"), "/ui");
        assert_eq!(join("C:/", "ui"), "C:/ui");
    }
}
