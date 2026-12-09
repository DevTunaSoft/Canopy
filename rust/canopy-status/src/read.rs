//! Bounded, read-only byte access.
//!
//! The only rule that matters here: a read is bounded by the bytes **actually
//! read**, with a one-byte probe past the limit to prove truncation. Nothing in
//! this module consults a file's `st_size`. sysfs reports 4 KiB for nearly every
//! attribute while returning a handful of bytes, so a stat-size comparison both
//! rejects honest values and accepts lying ones.

use std::io::{self, Read};
use std::path::{Component, Path};

/// Why a bounded read did not produce text.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ReadError {
    /// Nothing exists at the path.
    Absent,
    /// The path exists but could not be opened or read.
    Unreadable,
    /// The target is a symlink, directory or other non-regular object.
    NotRegular,
    /// More than `limit` bytes were available.
    TooLarge,
    /// The bytes were not printable-ASCII text.
    Malformed,
}

impl ReadError {
    /// Stable wire token for this error.
    pub const fn as_str(self) -> &'static str {
        match self {
            ReadError::Absent => "file-absent",
            ReadError::Unreadable => "file-unreadable",
            ReadError::NotRegular => "not-regular-file",
            ReadError::TooLarge => "file-too-large",
            ReadError::Malformed => "malformed-content",
        }
    }
}

/// Absolute maximum byte length of any path this crate will open.
pub const MAX_PATH_BYTES: usize = 4096;

/// Validate a path shape before any file is opened.
///
/// A path must be absolute, contain no `.`/`..`/empty components and no control
/// characters. Validating the root once means every derived read path inherits
/// the same guarantee.
pub fn validate_path(path: &Path) -> Result<(), String> {
    if !path.is_absolute() {
        return Err("path must be absolute".to_string());
    }
    let text = path.to_str().ok_or("path is not valid UTF-8")?;
    if text.is_empty() || text.len() > MAX_PATH_BYTES {
        return Err("path exceeds its byte bound".to_string());
    }
    if text.chars().any(|c| c.is_control()) {
        return Err("path contains a control character".to_string());
    }
    for component in path.components() {
        match component {
            Component::CurDir => return Err("path contains a '.' component".to_string()),
            Component::ParentDir => return Err("path contains a '..' component".to_string()),
            _ => {}
        }
    }
    Ok(())
}

/// Read at most `limit` bytes from `reader` and return them as ASCII text.
///
/// The reader is asked for `limit + 1` bytes: exactly one byte past the
/// allowance, which is enough to distinguish "the value is `limit` bytes" from
/// "the value continues". No size metadata is used, by construction.
pub fn read_bounded_from<R: Read + ?Sized>(
    reader: &mut R,
    limit: usize,
) -> Result<String, ReadError> {
    let mut collected = Vec::new();
    // `take` caps the request, so a device that never reaches EOF still cannot
    // make this loop unbounded.
    let allowed = u64::try_from(limit).unwrap_or(u64::MAX).saturating_add(1);
    reader
        .take(allowed)
        .read_to_end(&mut collected)
        .map_err(|_| ReadError::Unreadable)?;
    if collected.len() > limit {
        return Err(ReadError::TooLarge);
    }
    if collected.iter().any(|byte| !byte.is_ascii()) {
        return Err(ReadError::Malformed);
    }
    // ASCII check above makes this infallible.
    String::from_utf8(collected).map_err(|_| ReadError::Malformed)
}

/// Open `path` read-only and read at most `limit` bytes of ASCII text.
///
/// Absence, non-regular targets, oversized content and non-ASCII bytes are
/// distinct outcomes. The final path component is refused when it is a symlink,
/// which is the portable stand-in for `O_NOFOLLOW`.
pub fn read_bounded(path: &Path, limit: usize) -> Result<String, ReadError> {
    validate_path(path).map_err(|_| ReadError::Unreadable)?;
    let link_meta = std::fs::symlink_metadata(path).map_err(|error| {
        if error.kind() == io::ErrorKind::NotFound {
            ReadError::Absent
        } else {
            ReadError::Unreadable
        }
    })?;
    if link_meta.file_type().is_symlink() {
        return Err(ReadError::NotRegular);
    }
    let mut file = std::fs::File::open(path).map_err(|error| {
        if error.kind() == io::ErrorKind::NotFound {
            ReadError::Absent
        } else {
            ReadError::Unreadable
        }
    })?;
    // Metadata comes from the opened descriptor, never from a path lookup that
    // a rename could race.
    let meta = file.metadata().map_err(|_| ReadError::Unreadable)?;
    if !meta.is_file() {
        return Err(ReadError::NotRegular);
    }
    read_bounded_from(&mut file, limit)
}

/// True when `path`, with every symlink resolved, still lives under `root`.
///
/// `/sys/class/power_supply/BAT0` and `/sys/class/net/eth0` are symlinks on a
/// real Linux host, so a device directory must be followed. A fixture root may
/// also hold a symlink that escapes it; that target is refused. A dangling link
/// resolves to nothing and is refused too.
pub fn is_within(root: &Path, path: &Path) -> bool {
    let (Ok(root), Ok(candidate)) = (std::fs::canonicalize(root), std::fs::canonicalize(path))
    else {
        return false;
    };
    candidate.starts_with(root)
}

/// Failure to list a directory under its entry bound.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ListError {
    /// The directory does not exist.
    Absent,
    /// The directory exists but cannot be read.
    Unreadable,
}

impl ListError {
    /// Stable wire token for this error.
    pub const fn as_str(self) -> &'static str {
        match self {
            ListError::Absent => "file-absent",
            ListError::Unreadable => "file-unreadable",
        }
    }
}

/// List at most `limit` entry names, reporting whether more were visible.
///
/// The scan stops as soon as `limit + 1` entries have been seen, so a hostile
/// directory cannot make this unbounded. The returned names are unsorted; the
/// caller decides on ordering.
pub fn list_bounded(dir: &Path, limit: usize) -> Result<(Vec<String>, bool), ListError> {
    validate_path(dir).map_err(|_| ListError::Unreadable)?;
    let entries = std::fs::read_dir(dir).map_err(|error| {
        if error.kind() == io::ErrorKind::NotFound {
            ListError::Absent
        } else {
            ListError::Unreadable
        }
    })?;
    let mut names = Vec::new();
    for entry in entries {
        let entry = entry.map_err(|_| ListError::Unreadable)?;
        names.push(entry.file_name().to_string_lossy().into_owned());
        if names.len() > limit {
            names.truncate(limit);
            return Ok((names, true));
        }
    }
    Ok((names, false))
}

/// True when `name` is a bounded printable-ASCII token.
///
/// The same character class the Python provider used, without pulling in a
/// regex engine: alphanumerics plus `_`, `.`, `:`, `-`.
pub fn is_token(name: &str, max_bytes: usize) -> bool {
    !name.is_empty()
        && name.len() <= max_bytes
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b':' | b'-'))
}

/// True when every byte is printable ASCII (0x20..=0x7e).
pub fn is_printable_ascii(text: &str) -> bool {
    text.bytes().all(|b| (0x20..=0x7e).contains(&b))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Models a sysfs attribute: metadata claims 4096 bytes, but `read()` hands
    /// back five. A stat-size bound rejects this; a byte bound must accept it.
    struct SysfsAttribute {
        payload: &'static [u8],
        declared_len: u64,
    }

    impl Read for SysfsAttribute {
        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            let n = self.payload.len().min(buf.len());
            buf[..n].copy_from_slice(&self.payload[..n]);
            self.payload = &self.payload[n..];
            Ok(n)
        }
    }

    #[test]
    fn stat_size_4096_with_five_bytes_of_content_is_read() {
        let mut attribute = SysfsAttribute {
            payload: b"1\n",
            declared_len: 4096,
        };
        assert_eq!(attribute.declared_len, 4096);
        assert_eq!(read_bounded_from(&mut attribute, 32), Ok("1\n".to_string()));
    }
}
