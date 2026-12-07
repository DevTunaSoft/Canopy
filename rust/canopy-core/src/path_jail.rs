//! The lexical path jail: joins a caller-supplied relative path under a root
//! without ever letting it escape.
//!
//! Port of the lexical rules in `canopy_features/security/path_jail_checks.py`
//! and `canopy_features/installer/xdg_user_paths.py` (`validate`, `target`,
//! `is_contained`). Only the *text* contract is ported: the Python modules also
//! resolve symlinks and `..` on the real filesystem, which needs I/O and cannot
//! be done by a pure function. That part is named in "What this module does NOT
//! do" below and in `rust/README.md`.
//!
//! The rules are the same ones the installer relies on:
//!
//! * a relative input must really be relative;
//! * no component may be `..`, at any position, in any spelling;
//! * NUL is refused instead of being silently truncated (Windows `pathlib`
//!   truncates at NUL, which is how a jail becomes a suggestion);
//! * the joined result is length-bounded;
//! * containment is decided component-wise, so `/home/alice2` is never inside
//!   `/home/alice`, and normalisation can only remove `.` and empty segments.
//!
//! # What this module does NOT do
//!
//! * No filesystem access at all: no `stat`, no `readlink`, no `realpath`, no
//!   existence check, no symlink following, no `canonicalize`.
//! * It therefore cannot prove that a path stays inside the root after the OS
//!   resolves symlinks; callers that need that must resolve first and then use
//!   [`is_contained`] on the canonical result, exactly like the Python code.
//! * It does not expand `~`, `$VARS`, globs or Windows short names, and does not
//!   interpret drive letters (`C:`) or UNC prefixes: a path is POSIX-shaped and
//!   a backslash is refused rather than guessed at.
//! * It does not create directories, and it does not check permissions, owners
//!   or the file type of the target.
//! * It does not normalise Unicode: two visually identical names in different
//!   normal forms are different components, which is what the filesystem does.

use core::fmt;

/// Maximum accepted path length in bytes, for the root, the relative input and
/// the joined result.
///
/// The Python modules set no explicit bound (they inherit `ENAMETOOLONG` from
/// the OS). The Rust port bounds the text so a caller cannot build an unbounded
/// string from hostile input; this can only refuse more, never less.
pub const MAX_PATH_BYTES: usize = 4096;

/// Why a path was refused.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum PathJailError {
    /// The path contains a NUL byte.
    Nul,
    /// The path exceeds [`MAX_PATH_BYTES`].
    TooLong,
    /// The root was not absolute.
    NotAbsolute,
    /// A relative path was required but the input was absolute.
    Absolute,
    /// A component was `..`.
    ParentSegment,
    /// The path contains a backslash, whose meaning differs per platform.
    Backslash,
    /// The joined path failed the final containment guard.
    OutsideRoot,
}

impl PathJailError {
    /// A stable, lower-case reason code for logs and tests.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Nul => "nul",
            Self::TooLong => "too_long",
            Self::NotAbsolute => "not_absolute",
            Self::Absolute => "absolute",
            Self::ParentSegment => "parent_segment",
            Self::Backslash => "backslash",
            Self::OutsideRoot => "outside_root",
        }
    }
}

impl fmt::Display for PathJailError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

impl std::error::Error for PathJailError {}

/// Returns `true` when `path` is absolute in the POSIX sense (starts with `/`).
///
/// Purely textual: a Windows drive prefix is not absolute here, and this
/// function does not ask the OS for its convention.
#[must_use]
pub fn is_absolute(path: &str) -> bool {
    path.starts_with('/')
}

/// Lexically normalises an absolute path: drops empty and `.` components,
/// collapses repeated slashes, and refuses `..` rather than resolving it.
///
/// # What this function does NOT do
///
/// It does not touch the filesystem, resolve symlinks or `..`, expand `~`, or
/// merge components that a filesystem might treat as equal.
///
/// # Errors
///
/// [`PathJailError::Nul`], [`PathJailError::Backslash`],
/// [`PathJailError::TooLong`], [`PathJailError::NotAbsolute`] or
/// [`PathJailError::ParentSegment`].
pub fn normalize_absolute(path: &str) -> Result<String, PathJailError> {
    check_text(path)?;
    if !is_absolute(path) {
        return Err(PathJailError::NotAbsolute);
    }
    let mut out = String::with_capacity(path.len());
    for component in components(path) {
        if component == ".." {
            return Err(PathJailError::ParentSegment);
        }
        out.push('/');
        out.push_str(component);
    }
    if out.is_empty() {
        out.push('/');
    }
    Ok(out)
}

/// Joins `relative` under `root` and returns the lexical result, or refuses.
///
/// This is the safe entry point: it is the Rust counterpart of
/// `xdg_user_paths.target()` plus `resolve_within()`'s containment check, with
/// the filesystem resolution removed.
///
/// An empty `relative` (or one made only of `.` and slashes) yields the root
/// itself, matching `resolve_within(root, "")`.
///
/// # What this function does NOT do
///
/// It does not check that the result exists, is a directory, or is free of
/// symlinked components; it does not create anything; it does not resolve `..`
/// by walking upwards (it refuses it), so a caller cannot use it to climb out
/// and back in. It returns a `String`, not a `PathBuf`, so the answer does not
/// change with the host's path syntax.
///
/// # Errors
///
/// Any [`PathJailError`]: NUL, too long, backslash, a non-absolute root, an
/// absolute `relative`, or a `..` component. [`PathJailError::OutsideRoot`] is
/// the final guard and is unreachable unless the component logic itself is
/// wrong.
///
/// # Examples
///
/// ```
/// use canopy_core::path_jail::{join_within, PathJailError};
///
/// assert_eq!(
///     join_within("/home/alice", "notes/today.txt").unwrap(),
///     "/home/alice/notes/today.txt"
/// );
/// assert_eq!(
///     join_within("/home/alice", "a/../../etc/shadow").unwrap_err(),
///     PathJailError::ParentSegment
/// );
/// ```
pub fn join_within(root: &str, relative: &str) -> Result<String, PathJailError> {
    let root = normalize_absolute(root)?;
    check_text(relative)?;
    if is_absolute(relative) {
        return Err(PathJailError::Absolute);
    }

    let mut out = String::with_capacity(root.len() + 1 + relative.len());
    out.push_str(&root);
    for component in components(relative) {
        if component == ".." {
            return Err(PathJailError::ParentSegment);
        }
        if out.len() + 1 + component.len() > MAX_PATH_BYTES {
            return Err(PathJailError::TooLong);
        }
        if !out.ends_with('/') {
            out.push('/');
        }
        out.push_str(component);
    }

    if !is_contained(&out, &root, true) {
        return Err(PathJailError::OutsideRoot);
    }
    Ok(out)
}

/// Returns `true` when `candidate` equals `root` or lies below it.
///
/// Comparison is component-wise, never a string prefix: `/home/alice2` is not
/// contained in `/home/alice`. With `case_sensitive == false`, each component is
/// compared under a simple one-code-point case fold so that `/HOME/ALICE` is
/// contained in `/home/alice`.
///
/// # What this function does NOT do
///
/// It does not canonicalise either argument, resolve symlinks or `..`, or check
/// existence; it is only meaningful on absolute, already-normalised paths (it
/// returns `false` for anything else). It does not fold Unicode normal forms,
/// and it does not use the Windows OS case table: a character that changes length
/// under case mapping (`ß`, `İ`) is compared literally.
///
/// # Examples
///
/// ```
/// use canopy_core::path_jail::is_contained;
///
/// assert!(is_contained("/home/alice/a.txt", "/home/alice", true));
/// assert!(!is_contained("/home/alice2/a.txt", "/home/alice", true));
/// assert!(is_contained("/HOME/ALICE/a.txt", "/home/alice", false));
/// ```
#[must_use]
pub fn is_contained(candidate: &str, root: &str, case_sensitive: bool) -> bool {
    if candidate.contains('\0') || root.contains('\0') {
        return false;
    }
    if !is_absolute(candidate) || !is_absolute(root) {
        return false;
    }
    let candidate: Vec<&str> = components(candidate).collect();
    let root: Vec<&str> = components(root).collect();
    if candidate.len() < root.len() {
        return false;
    }
    candidate
        .iter()
        .zip(root.iter())
        .all(|(left, right)| match case_sensitive {
            true => left == right,
            false => folded_eq(left, right),
        })
}

/// Rejects inputs no path in this module may carry: NUL, backslash, over-length.
fn check_text(path: &str) -> Result<(), PathJailError> {
    if path.contains('\0') {
        return Err(PathJailError::Nul);
    }
    if path.contains('\\') {
        return Err(PathJailError::Backslash);
    }
    if path.len() > MAX_PATH_BYTES {
        return Err(PathJailError::TooLong);
    }
    Ok(())
}

/// Non-empty components with `.` and empty segments removed. `..` is kept so
/// callers can refuse it explicitly.
fn components(path: &str) -> impl Iterator<Item = &str> {
    path.split('/')
        .filter(|component| !component.is_empty() && *component != ".")
}

/// Equality under a *simple* case fold: one code point maps to one code point.
///
/// A character whose lowercase form expands (`ß` -> `ss`) or does not round-trip
/// under uppercase is compared literally, so two distinct names never compare
/// equal. That is the same conservatism as the Python module's non-Windows
/// branch; it can only make the jail stricter.
fn folded_eq(left: &str, right: &str) -> bool {
    let mut right = right.chars();
    for left in left.chars() {
        let Some(other) = right.next() else {
            return false;
        };
        if fold(left) != fold(other) {
            return false;
        }
    }
    right.next().is_none()
}

fn fold(character: char) -> char {
    let mut lowered = character.to_lowercase();
    let Some(first) = lowered.next() else {
        return character;
    };
    // A lowercase form that expands (İ -> i + combining dot) is not a simple
    // fold; the name is compared literally.
    if lowered.next().is_some() {
        return character;
    }
    // Only a stable fold counts: `k`.upper() == `K`, but `k`.upper() != `K`
    // (KELVIN SIGN), so the two names stay distinct, as on NTFS.
    if first.to_uppercase().eq(std::iter::once(character)) {
        first
    } else {
        character
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn components_drop_dot_and_empty_segments() {
        assert_eq!(
            components("/a//b/./c").collect::<Vec<_>>(),
            vec!["a", "b", "c"]
        );
        assert_eq!(components("..").collect::<Vec<_>>(), vec![".."]);
        assert!(components("/").next().is_none());
    }

    #[test]
    fn fold_keeps_expanding_characters_literal() {
        assert_eq!(fold('A'), 'a');
        assert_eq!(fold('ß'), 'ß');
        assert_eq!(fold('İ'), 'İ');
        // KELVIN SIGN lowercases to `k`, but `k` uppercases to `K`, so the
        // compatibility letter is a distinct name and stays literal.
        assert_eq!(fold('\u{212a}'), '\u{212a}');
    }

    #[test]
    fn folded_eq_is_component_local() {
        assert!(folded_eq("ALICE", "alice"));
        assert!(!folded_eq("ß", "ss"));
        assert!(!folded_eq("abc", "ab"));
    }
}
