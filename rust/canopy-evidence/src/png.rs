//! A structural PNG check, so a truncated image is refused even when its
//! bytes hash to exactly what the manifest claims.
//!
//! A hash proves *identity*, not *validity*: a manifest could be written over a
//! file that was cut short during capture, and the digest would agree with the
//! damaged bytes because the manifest was written after the damage. The capture
//! tool is `VBoxManage ... screenshotpng`, so every legitimate image is a PNG;
//! walking the chunk table is therefore a cheap, honest additional gate.
//!
//! The walk checks the signature, every chunk's declared length against the
//! bytes that remain, every chunk CRC (CRC-32 as PNG defines it), that the first
//! chunk is a 13-byte `IHDR`, that the last chunk is an empty `IEND`, and that
//! nothing follows `IEND`.
//!
//! # What this module does NOT do
//!
//! * It does not decode the image: no zlib inflate, no pixel checks, no size
//!   limits beyond the file size the caller already bounded.
//! * It does not reject a semantically odd but well-formed image (for example a
//!   palette index out of range); that is a renderer's job.
//! * It does not accept JPEG or any other format; the manifest format is
//!   PNG-only by construction.

use core::fmt;

/// The eight-byte PNG signature.
pub const SIGNATURE: [u8; 8] = [0x89, b'P', b'N', b'G', 0x0d, 0x0a, 0x1a, 0x0a];

/// Why a file is not a structurally complete PNG.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PngError {
    /// Shorter than the eight-byte signature.
    TooShort {
        /// The file's length.
        bytes: usize,
    },
    /// The signature bytes did not match [`SIGNATURE`].
    BadSignature,
    /// The file ended inside a chunk header or body.
    TruncatedChunk {
        /// Offset where the incomplete chunk started.
        offset: usize,
    },
    /// A chunk type was not four ASCII letters.
    InvalidChunkType {
        /// Offset of the chunk length field.
        offset: usize,
    },
    /// A chunk declared a length the PNG specification does not allow.
    ChunkTooLarge {
        /// Offset of the chunk length field.
        offset: usize,
        /// The declared length.
        length: u32,
    },
    /// A chunk's CRC did not match its type and data.
    CrcMismatch {
        /// The chunk type, when it was readable.
        chunk: String,
        /// The CRC stored in the file.
        stored: u32,
        /// The CRC computed over the chunk.
        computed: u32,
    },
    /// The first chunk was not `IHDR`.
    MissingIhdr,
    /// `IHDR` did not declare a 13-byte body.
    IhdrLength {
        /// The declared length.
        length: u32,
    },
    /// The file ended without an `IEND` chunk.
    MissingIend,
    /// `IEND` carried a body.
    IendNotEmpty {
        /// The declared length.
        length: u32,
    },
    /// Bytes followed the `IEND` chunk.
    TrailingData {
        /// Offset of the first trailing byte.
        offset: usize,
    },
}

impl PngError {
    /// A stable, lower-case reason code for logs and tests.
    #[must_use]
    pub const fn code(&self) -> &'static str {
        match self {
            Self::TooShort { .. } => "png_too_short",
            Self::BadSignature => "png_bad_signature",
            Self::TruncatedChunk { .. } => "png_truncated_chunk",
            Self::InvalidChunkType { .. } => "png_invalid_chunk_type",
            Self::ChunkTooLarge { .. } => "png_chunk_too_large",
            Self::CrcMismatch { .. } => "png_crc_mismatch",
            Self::MissingIhdr => "png_missing_ihdr",
            Self::IhdrLength { .. } => "png_ihdr_length",
            Self::MissingIend => "png_missing_iend",
            Self::IendNotEmpty { .. } => "png_iend_not_empty",
            Self::TrailingData { .. } => "png_trailing_data",
        }
    }
}

impl fmt::Display for PngError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::TooShort { bytes } => {
                write!(f, "file is {bytes} bytes, shorter than a PNG signature")
            }
            Self::BadSignature => f.write_str("missing PNG signature"),
            Self::TruncatedChunk { offset } => {
                write!(f, "file ends inside the chunk starting at offset {offset}")
            }
            Self::InvalidChunkType { offset } => {
                write!(f, "chunk at offset {offset} has a non-letter type")
            }
            Self::ChunkTooLarge { offset, length } => {
                write!(
                    f,
                    "chunk at offset {offset} declares an impossible length {length}"
                )
            }
            Self::CrcMismatch {
                chunk,
                stored,
                computed,
            } => write!(
                f,
                "chunk {chunk} CRC mismatch: stored {stored:#010x}, computed {computed:#010x}"
            ),
            Self::MissingIhdr => f.write_str("first chunk is not IHDR"),
            Self::IhdrLength { length } => {
                write!(f, "IHDR declares {length} bytes instead of 13")
            }
            Self::MissingIend => f.write_str("file ends without an IEND chunk"),
            Self::IendNotEmpty { length } => {
                write!(f, "IEND declares {length} bytes instead of 0")
            }
            Self::TrailingData { offset } => {
                write!(f, "bytes follow IEND at offset {offset}")
            }
        }
    }
}

impl std::error::Error for PngError {}

/// The CRC-32 used by PNG (reflected, polynomial `0xedb88320`).
#[must_use]
pub fn crc32(data: &[u8]) -> u32 {
    let mut crc = 0xffff_ffff_u32;
    for &byte in data {
        crc ^= u32::from(byte);
        for _ in 0..8 {
            let mask = (crc & 1).wrapping_neg();
            crc = (crc >> 1) ^ (0xedb8_8320 & mask);
        }
    }
    !crc
}

/// Checks that `file` is a complete, well-formed PNG container.
///
/// # Errors
///
/// Any [`PngError`]: wrong signature, a chunk shorter than its declared length,
/// a bad CRC, a missing `IHDR`/`IEND`, or trailing bytes.
///
/// # Examples
///
/// ```
/// use canopy_evidence::png::{check, PngError};
///
/// assert_eq!(check(b"no").unwrap_err(), PngError::TooShort { bytes: 2 });
/// assert_eq!(
///     check(b"not a png").unwrap_err(),
///     PngError::BadSignature
/// );
/// ```
pub fn check(file: &[u8]) -> Result<(), PngError> {
    if file.len() < SIGNATURE.len() {
        return Err(PngError::TooShort { bytes: file.len() });
    }
    if file[..SIGNATURE.len()] != SIGNATURE {
        return Err(PngError::BadSignature);
    }

    let mut offset = SIGNATURE.len();
    let mut first = true;
    loop {
        if offset == file.len() {
            return Err(PngError::MissingIend);
        }
        if file.len() - offset < 8 {
            return Err(PngError::TruncatedChunk { offset });
        }
        let length = u32::from_be_bytes([
            file[offset],
            file[offset + 1],
            file[offset + 2],
            file[offset + 3],
        ]);
        // PNG caps chunk length at 2^31 - 1.
        if length > 0x7fff_ffff {
            return Err(PngError::ChunkTooLarge { offset, length });
        }
        let length = usize::try_from(length).map_err(|_| PngError::ChunkTooLarge {
            offset,
            length: u32::MAX,
        })?;
        if file.len() - offset < 12 + length {
            return Err(PngError::TruncatedChunk { offset });
        }
        let chunk_type = &file[offset + 4..offset + 8];
        if !chunk_type.iter().all(u8::is_ascii_alphabetic) {
            return Err(PngError::InvalidChunkType { offset });
        }
        let chunk_name = String::from_utf8_lossy(chunk_type).into_owned();
        let stored = u32::from_be_bytes([
            file[offset + 8 + length],
            file[offset + 8 + length + 1],
            file[offset + 8 + length + 2],
            file[offset + 8 + length + 3],
        ]);
        let computed = crc32(&file[offset + 4..offset + 8 + length]);
        if stored != computed {
            return Err(PngError::CrcMismatch {
                chunk: chunk_name,
                stored,
                computed,
            });
        }

        if first {
            if chunk_type != b"IHDR" {
                return Err(PngError::MissingIhdr);
            }
            if length != 13 {
                return Err(PngError::IhdrLength {
                    length: length as u32,
                });
            }
            first = false;
        }

        offset += 12 + length;

        if chunk_type == b"IEND" {
            if length != 0 {
                return Err(PngError::IendNotEmpty {
                    length: length as u32,
                });
            }
            if offset != file.len() {
                return Err(PngError::TrailingData { offset });
            }
            return Ok(());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A 1x1 RGB PNG produced independently of this crate (Python `zlib`).
    const VALID: &[u8] = &[
        0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44,
        0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00, 0x00, 0x90,
        0x77, 0x53, 0xde, 0x00, 0x00, 0x00, 0x0c, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9c, 0x63, 0x60,
        0x60, 0x60, 0x00, 0x00, 0x00, 0x04, 0x00, 0x01, 0xf6, 0x17, 0x38, 0x55, 0x00, 0x00, 0x00,
        0x00, 0x49, 0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82,
    ];

    #[test]
    fn crc32_matches_the_check_value() {
        assert_eq!(crc32(b"123456789"), 0xcbf4_3926);
        assert_eq!(crc32(b""), 0);
    }

    #[test]
    fn a_real_png_passes() {
        assert_eq!(check(VALID), Ok(()));
    }

    #[test]
    fn truncated_files_are_refused() {
        for cut in [0, 4, 8, 12, 33, 45, 60, 68] {
            let error = check(&VALID[..cut]).unwrap_err();
            assert!(
                matches!(
                    error,
                    PngError::TooShort { .. }
                        | PngError::TruncatedChunk { .. }
                        | PngError::MissingIend
                ),
                "cut {cut}: {error:?}"
            );
        }
    }

    #[test]
    fn a_corrupted_byte_is_a_crc_mismatch() {
        let mut damaged = VALID.to_vec();
        damaged[40] ^= 0x01;
        assert!(matches!(check(&damaged), Err(PngError::CrcMismatch { .. })));
    }

    #[test]
    fn trailing_bytes_are_refused() {
        let mut extended = VALID.to_vec();
        extended.push(0);
        assert_eq!(check(&extended), Err(PngError::TrailingData { offset: 69 }));
    }

    #[test]
    fn a_non_png_is_refused() {
        assert_eq!(
            check(b"GIF89a").unwrap_err(),
            PngError::TooShort { bytes: 6 }
        );
        assert_eq!(
            check(b"not a png at all").unwrap_err(),
            PngError::BadSignature
        );
    }
}
