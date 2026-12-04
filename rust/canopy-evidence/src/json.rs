//! A strict, bounded JSON parser for acceptance manifests.
//!
//! `serde` is deliberately absent: a verifier that must refuse hostile input
//! should not inherit a parser whose forgiving corners (duplicate keys, lone
//! surrogates, unbounded nesting) are exactly what an attacker reaches for.
//! This parser accepts one JSON value and refuses everything else:
//!
//! * input must be valid UTF-8 — an invalid byte is
//!   [`JsonError::InvalidUtf8`], never replacement characters;
//! * containers may nest at most [`MAX_DEPTH`] deep;
//! * a string may decode to at most [`MAX_STRING_BYTES`];
//! * an array may hold at most [`MAX_ARRAY_ELEMENTS`] elements;
//! * an object may not repeat a key, at any depth;
//! * a number must match the JSON grammar exactly (no `+1`, `01`, `1.`, `.5`);
//! * nothing may follow the single top-level value except whitespace.
//!
//! The parser is pure: it takes bytes, allocates only for the values it keeps,
//! and cannot panic on any input. A caller that wants proof can run
//! `tests/no_panic_corpus.rs`.
//!
//! # What this module does NOT do
//!
//! * It does not interpret the document. Field names, required members and
//!   cross-field rules belong to [`crate::manifest`].
//! * It does not normalise numbers: `1`, `1.0` and `1e0` are three distinct
//!   [`Value::Number`] raws. [`Value::as_i64`] accepts only integer syntax.
//! * It does not resolve `\u` escapes into anything but scalar values; a lone
//!   surrogate is refused rather than turned into `U+FFFD`.
//! * It does not accept comments, trailing commas, BOMs, `NaN`, `Infinity` or
//!   duplicate keys, all of which some JSON libraries tolerate.

use core::fmt;
use std::collections::BTreeMap;

/// Maximum number of nested arrays/objects accepted.
///
/// The top-level value is depth 0. A 33rd nested container is refused. The
/// bound exists so a hostile document cannot exhaust the stack; it is far above
/// anything the manifest format needs (the real shape is 3 deep).
pub const MAX_DEPTH: usize = 32;

/// Maximum decoded length of a single JSON string, in bytes.
///
/// A 1 MiB string is refused instead of being carried around: no manifest field
/// has a legitimate need for it.
pub const MAX_STRING_BYTES: usize = 64 * 1024;

/// Maximum byte length of a number token.
///
/// Manifest numbers are counts, ports and exit codes. The bound refuses
/// megabyte-long digit strings before any conversion is attempted.
pub const MAX_NUMBER_BYTES: usize = 64;

/// Maximum number of elements accepted in one JSON array.
///
/// The real manifest's longest array is a window list of a few dozen strings.
/// A ten-thousand-element bound refuses a document that would make the verifier
/// build an unbounded vector, while staying far above anything the format
/// needs.
pub const MAX_ARRAY_ELEMENTS: usize = 10_000;

/// Maximum number of values (scalars and containers) in one document.
pub const MAX_VALUES: usize = 250_000;

/// Why a document was not JSON this crate will parse.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum JsonError {
    /// The input was not valid UTF-8.
    InvalidUtf8,
    /// The input ended inside a value, string or escape.
    UnexpectedEof,
    /// A byte appeared where the JSON grammar does not allow it.
    Unexpected {
        /// Byte offset of the offending byte.
        offset: usize,
        /// The offending byte.
        found: u8,
    },
    /// Containers nested deeper than [`MAX_DEPTH`].
    DepthExceeded {
        /// The applied limit.
        limit: usize,
    },
    /// A decoded string exceeded [`MAX_STRING_BYTES`].
    StringTooLong {
        /// The applied limit.
        limit: usize,
    },
    /// An object repeated a key.
    DuplicateKey {
        /// The repeated key, as decoded.
        key: String,
    },
    /// An unescaped control character appeared inside a string.
    ControlCharacter {
        /// Byte offset of the control character.
        offset: usize,
    },
    /// A backslash was followed by an unknown escape.
    InvalidEscape {
        /// Byte offset of the backslash.
        offset: usize,
    },
    /// A `\u` escape was malformed, or encoded a lone surrogate.
    InvalidUnicodeEscape {
        /// Byte offset of the `\u` escape.
        offset: usize,
    },
    /// A number did not match the JSON grammar, or was over [`MAX_NUMBER_BYTES`].
    InvalidNumber {
        /// Byte offset where the number started.
        offset: usize,
    },
    /// Non-whitespace bytes followed the top-level value.
    TrailingData {
        /// Byte offset of the first trailing byte.
        offset: usize,
    },
    /// The document held more than [`MAX_VALUES`] values.
    TooManyValues {
        /// The applied limit.
        limit: usize,
    },
    /// One array held more than [`MAX_ARRAY_ELEMENTS`] elements.
    TooManyArrayElements {
        /// The applied limit.
        limit: usize,
    },
}

impl JsonError {
    /// A stable, lower-case reason code for logs and tests.
    #[must_use]
    pub const fn code(&self) -> &'static str {
        match self {
            Self::InvalidUtf8 => "invalid_utf8",
            Self::UnexpectedEof => "unexpected_eof",
            Self::Unexpected { .. } => "unexpected_byte",
            Self::DepthExceeded { .. } => "depth_exceeded",
            Self::StringTooLong { .. } => "string_too_long",
            Self::DuplicateKey { .. } => "duplicate_key",
            Self::ControlCharacter { .. } => "control_character",
            Self::InvalidEscape { .. } => "invalid_escape",
            Self::InvalidUnicodeEscape { .. } => "invalid_unicode_escape",
            Self::InvalidNumber { .. } => "invalid_number",
            Self::TrailingData { .. } => "trailing_data",
            Self::TooManyValues { .. } => "too_many_values",
            Self::TooManyArrayElements { .. } => "too_many_array_elements",
        }
    }
}

impl fmt::Display for JsonError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidUtf8 => f.write_str("input is not valid UTF-8"),
            Self::UnexpectedEof => f.write_str("unexpected end of input"),
            Self::Unexpected { offset, found } => {
                write!(f, "unexpected byte 0x{found:02x} at offset {offset}")
            }
            Self::DepthExceeded { limit } => {
                write!(f, "containers nest deeper than the limit of {limit}")
            }
            Self::StringTooLong { limit } => {
                write!(f, "string decodes longer than {limit} bytes")
            }
            Self::DuplicateKey { key } => write!(f, "duplicate object key {key:?}"),
            Self::ControlCharacter { offset } => {
                write!(f, "unescaped control character at offset {offset}")
            }
            Self::InvalidEscape { offset } => write!(f, "invalid escape at offset {offset}"),
            Self::InvalidUnicodeEscape { offset } => {
                write!(f, "invalid unicode escape at offset {offset}")
            }
            Self::InvalidNumber { offset } => write!(f, "invalid number at offset {offset}"),
            Self::TrailingData { offset } => {
                write!(f, "trailing data after the value at offset {offset}")
            }
            Self::TooManyValues { limit } => write!(f, "document holds more than {limit} values"),
            Self::TooManyArrayElements { limit } => {
                write!(f, "array holds more than {limit} elements")
            }
        }
    }
}

impl std::error::Error for JsonError {}

/// A parsed JSON value.
///
/// Objects are [`BTreeMap`]s, so iteration order is deterministic and duplicate
/// keys were already refused during parsing.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Value {
    /// `null`.
    Null,
    /// `true` or `false`.
    Bool(bool),
    /// A number, kept as its exact source text.
    Number(String),
    /// A string, with escapes decoded.
    String(String),
    /// An array.
    Array(Vec<Value>),
    /// An object.
    Object(BTreeMap<String, Value>),
}

impl Value {
    /// The JSON type name, for diagnostics.
    #[must_use]
    pub const fn kind(&self) -> &'static str {
        match self {
            Self::Null => "null",
            Self::Bool(_) => "boolean",
            Self::Number(_) => "number",
            Self::String(_) => "string",
            Self::Array(_) => "array",
            Self::Object(_) => "object",
        }
    }

    /// The object members, or `None` for any other type.
    #[must_use]
    pub fn as_object(&self) -> Option<&BTreeMap<String, Value>> {
        match self {
            Self::Object(members) => Some(members),
            _ => None,
        }
    }

    /// The array items, or `None` for any other type.
    #[must_use]
    pub fn as_array(&self) -> Option<&[Value]> {
        match self {
            Self::Array(items) => Some(items),
            _ => None,
        }
    }

    /// The string contents, or `None` for any other type.
    #[must_use]
    pub fn as_str(&self) -> Option<&str> {
        match self {
            Self::String(text) => Some(text),
            _ => None,
        }
    }

    /// The boolean value, or `None` for any other type.
    #[must_use]
    pub const fn as_bool(&self) -> Option<bool> {
        match self {
            Self::Bool(value) => Some(*value),
            _ => None,
        }
    }

    /// The number as an `i64`, or `None` when it is not integer syntax or does
    /// not fit.
    ///
    /// `1e3` and `1.0` parse as numbers but are not integers here, matching the
    /// strictness the manifest fields rely on.
    #[must_use]
    pub fn as_i64(&self) -> Option<i64> {
        match self {
            Self::Number(raw) => raw.parse::<i64>().ok(),
            _ => None,
        }
    }

    /// The number as a `u64`, or `None` when it is not a non-negative integer
    /// that fits.
    #[must_use]
    pub fn as_u64(&self) -> Option<u64> {
        match self {
            Self::Number(raw) => raw.parse::<u64>().ok(),
            _ => None,
        }
    }
}

/// Parses exactly one JSON value from `input`.
///
/// # Errors
///
/// Any [`JsonError`]: invalid UTF-8, malformed syntax, nesting or string length
/// over the bounds, a duplicate key, or trailing data.
///
/// # Examples
///
/// ```
/// use canopy_evidence::json::{parse_str, JsonError, Value};
///
/// let value = parse_str(r#"{"complete": true, "states": []}"#).unwrap();
/// assert_eq!(value.as_object().unwrap().len(), 2);
/// assert_eq!(
///     parse_str(r#"{"a": 1, "a": 2}"#).unwrap_err(),
///     JsonError::DuplicateKey { key: "a".to_string() }
/// );
/// ```
pub fn parse(input: &[u8]) -> Result<Value, JsonError> {
    let text = core::str::from_utf8(input).map_err(|_| JsonError::InvalidUtf8)?;
    let mut parser = Parser {
        bytes: input,
        text,
        offset: 0,
        values: 0,
    };
    parser.skip_whitespace();
    if parser.offset == input.len() {
        return Err(JsonError::UnexpectedEof);
    }
    let value = parser.parse_value(0)?;
    parser.skip_whitespace();
    if parser.offset != input.len() {
        return Err(JsonError::TrailingData {
            offset: parser.offset,
        });
    }
    Ok(value)
}

/// Parses exactly one JSON value from a `str`.
///
/// # Errors
///
/// Any [`JsonError`] except [`JsonError::InvalidUtf8`], which a `str` cannot
/// trigger.
pub fn parse_str(input: &str) -> Result<Value, JsonError> {
    parse(input.as_bytes())
}

struct Parser<'a> {
    bytes: &'a [u8],
    text: &'a str,
    offset: usize,
    values: usize,
}

impl Parser<'_> {
    fn peek(&self) -> Option<u8> {
        self.bytes.get(self.offset).copied()
    }

    fn skip_whitespace(&mut self) {
        while matches!(self.peek(), Some(b' ' | b'\t' | b'\n' | b'\r')) {
            self.offset += 1;
        }
    }

    fn count_value(&mut self) -> Result<(), JsonError> {
        self.values += 1;
        if self.values > MAX_VALUES {
            return Err(JsonError::TooManyValues { limit: MAX_VALUES });
        }
        Ok(())
    }

    fn parse_value(&mut self, depth: usize) -> Result<Value, JsonError> {
        self.count_value()?;
        match self.peek() {
            None => Err(JsonError::UnexpectedEof),
            Some(b'{') => self.parse_object(depth),
            Some(b'[') => self.parse_array(depth),
            Some(b'"') => Ok(Value::String(self.parse_string()?)),
            Some(b't') => {
                self.expect_literal(b"true")?;
                Ok(Value::Bool(true))
            }
            Some(b'f') => {
                self.expect_literal(b"false")?;
                Ok(Value::Bool(false))
            }
            Some(b'n') => {
                self.expect_literal(b"null")?;
                Ok(Value::Null)
            }
            Some(b'-' | b'0'..=b'9') => self.parse_number(),
            Some(found) => Err(JsonError::Unexpected {
                offset: self.offset,
                found,
            }),
        }
    }

    fn expect_literal(&mut self, literal: &[u8]) -> Result<(), JsonError> {
        if self.bytes[self.offset..].starts_with(literal) {
            self.offset += literal.len();
            Ok(())
        } else {
            Err(JsonError::Unexpected {
                offset: self.offset,
                found: self.peek().unwrap_or(0),
            })
        }
    }

    fn parse_object(&mut self, depth: usize) -> Result<Value, JsonError> {
        if depth >= MAX_DEPTH {
            return Err(JsonError::DepthExceeded { limit: MAX_DEPTH });
        }
        self.offset += 1; // '{'
        let mut members = BTreeMap::new();
        self.skip_whitespace();
        if self.peek() == Some(b'}') {
            self.offset += 1;
            return Ok(Value::Object(members));
        }
        loop {
            self.skip_whitespace();
            if self.peek() != Some(b'"') {
                return Err(match self.peek() {
                    None => JsonError::UnexpectedEof,
                    Some(found) => JsonError::Unexpected {
                        offset: self.offset,
                        found,
                    },
                });
            }
            let key = self.parse_string()?;
            self.skip_whitespace();
            if self.peek() != Some(b':') {
                return Err(match self.peek() {
                    None => JsonError::UnexpectedEof,
                    Some(found) => JsonError::Unexpected {
                        offset: self.offset,
                        found,
                    },
                });
            }
            self.offset += 1;
            self.skip_whitespace();
            let value = self.parse_value(depth + 1)?;
            if members.insert(key.clone(), value).is_some() {
                return Err(JsonError::DuplicateKey { key });
            }
            self.skip_whitespace();
            match self.peek() {
                Some(b',') => self.offset += 1,
                Some(b'}') => {
                    self.offset += 1;
                    return Ok(Value::Object(members));
                }
                None => return Err(JsonError::UnexpectedEof),
                Some(found) => {
                    return Err(JsonError::Unexpected {
                        offset: self.offset,
                        found,
                    })
                }
            }
        }
    }

    fn parse_array(&mut self, depth: usize) -> Result<Value, JsonError> {
        if depth >= MAX_DEPTH {
            return Err(JsonError::DepthExceeded { limit: MAX_DEPTH });
        }
        self.offset += 1; // '['
        let mut items = Vec::new();
        self.skip_whitespace();
        if self.peek() == Some(b']') {
            self.offset += 1;
            return Ok(Value::Array(items));
        }
        loop {
            self.skip_whitespace();
            if items.len() >= MAX_ARRAY_ELEMENTS {
                return Err(JsonError::TooManyArrayElements {
                    limit: MAX_ARRAY_ELEMENTS,
                });
            }
            items.push(self.parse_value(depth + 1)?);
            self.skip_whitespace();
            match self.peek() {
                Some(b',') => self.offset += 1,
                Some(b']') => {
                    self.offset += 1;
                    return Ok(Value::Array(items));
                }
                None => return Err(JsonError::UnexpectedEof),
                Some(found) => {
                    return Err(JsonError::Unexpected {
                        offset: self.offset,
                        found,
                    })
                }
            }
        }
    }

    fn parse_string(&mut self) -> Result<String, JsonError> {
        self.offset += 1; // opening quote
        let mut out = String::new();
        loop {
            let start = self.offset;
            while let Some(byte) = self.peek() {
                if byte == b'"' || byte == b'\\' || byte < 0x20 {
                    break;
                }
                self.offset += 1;
            }
            if self.offset > start {
                // Runs end only at ASCII delimiters, so this slice is on char
                // boundaries even when it contains multi-byte characters.
                let run = &self.text[start..self.offset];
                if out.len() + run.len() > MAX_STRING_BYTES {
                    return Err(JsonError::StringTooLong {
                        limit: MAX_STRING_BYTES,
                    });
                }
                out.push_str(run);
            }
            match self.peek() {
                None => return Err(JsonError::UnexpectedEof),
                Some(b'"') => {
                    self.offset += 1;
                    return Ok(out);
                }
                Some(b'\\') => {
                    let at = self.offset;
                    self.offset += 1;
                    self.parse_escape(at, &mut out)?;
                }
                Some(_) => {
                    return Err(JsonError::ControlCharacter {
                        offset: self.offset,
                    })
                }
            }
        }
    }

    fn parse_escape(&mut self, at: usize, out: &mut String) -> Result<(), JsonError> {
        let Some(escaped) = self.peek() else {
            return Err(JsonError::UnexpectedEof);
        };
        self.offset += 1;
        match escaped {
            b'"' => out.push('"'),
            b'\\' => out.push('\\'),
            b'/' => out.push('/'),
            b'b' => out.push('\u{8}'),
            b'f' => out.push('\u{c}'),
            b'n' => out.push('\n'),
            b'r' => out.push('\r'),
            b't' => out.push('\t'),
            b'u' => {
                let first = self.parse_hex4(at)?;
                let code = match first {
                    0xd800..=0xdbff => {
                        if self.peek() != Some(b'\\') {
                            return Err(JsonError::InvalidUnicodeEscape { offset: at });
                        }
                        self.offset += 1;
                        if self.peek() != Some(b'u') {
                            return Err(JsonError::InvalidUnicodeEscape { offset: at });
                        }
                        self.offset += 1;
                        let second = self.parse_hex4(at)?;
                        if !(0xdc00..=0xdfff).contains(&second) {
                            return Err(JsonError::InvalidUnicodeEscape { offset: at });
                        }
                        0x1_0000 + ((first - 0xd800) << 10) + (second - 0xdc00)
                    }
                    0xdc00..=0xdfff => return Err(JsonError::InvalidUnicodeEscape { offset: at }),
                    other => other,
                };
                let Some(character) = char::from_u32(code) else {
                    return Err(JsonError::InvalidUnicodeEscape { offset: at });
                };
                out.push(character);
            }
            _ => return Err(JsonError::InvalidEscape { offset: at }),
        }
        if out.len() > MAX_STRING_BYTES {
            return Err(JsonError::StringTooLong {
                limit: MAX_STRING_BYTES,
            });
        }
        Ok(())
    }

    fn parse_hex4(&mut self, at: usize) -> Result<u32, JsonError> {
        let mut value = 0_u32;
        for _ in 0..4 {
            let Some(byte) = self.peek() else {
                return Err(JsonError::UnexpectedEof);
            };
            let digit = match byte {
                b'0'..=b'9' => byte - b'0',
                b'a'..=b'f' => byte - b'a' + 10,
                b'A'..=b'F' => byte - b'A' + 10,
                _ => return Err(JsonError::InvalidUnicodeEscape { offset: at }),
            };
            value = value * 16 + u32::from(digit);
            self.offset += 1;
        }
        Ok(value)
    }

    fn parse_number(&mut self) -> Result<Value, JsonError> {
        let start = self.offset;
        if self.peek() == Some(b'-') {
            self.offset += 1;
        }
        match self.peek() {
            Some(b'0') => {
                self.offset += 1;
                // JSON forbids a leading zero: `01` is not `0` followed by `1`.
                if matches!(self.peek(), Some(b'0'..=b'9')) {
                    return Err(JsonError::InvalidNumber { offset: start });
                }
            }
            Some(b'1'..=b'9') => {
                while matches!(self.peek(), Some(b'0'..=b'9')) {
                    self.offset += 1;
                }
            }
            _ => return Err(JsonError::InvalidNumber { offset: start }),
        }
        if self.peek() == Some(b'.') {
            self.offset += 1;
            if !matches!(self.peek(), Some(b'0'..=b'9')) {
                return Err(JsonError::InvalidNumber { offset: start });
            }
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.offset += 1;
            }
        }
        if matches!(self.peek(), Some(b'e' | b'E')) {
            self.offset += 1;
            if matches!(self.peek(), Some(b'+' | b'-')) {
                self.offset += 1;
            }
            if !matches!(self.peek(), Some(b'0'..=b'9')) {
                return Err(JsonError::InvalidNumber { offset: start });
            }
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.offset += 1;
            }
        }
        let raw = &self.text[start..self.offset];
        if raw.len() > MAX_NUMBER_BYTES {
            return Err(JsonError::InvalidNumber { offset: start });
        }
        Ok(Value::Number(raw.to_string()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn parse_ok(text: &str) -> Value {
        parse_str(text).expect("valid JSON")
    }

    #[test]
    fn scalars_parse() {
        assert_eq!(parse_ok("null"), Value::Null);
        assert_eq!(parse_ok(" true "), Value::Bool(true));
        assert_eq!(parse_ok("false"), Value::Bool(false));
        assert_eq!(parse_ok("-12"), Value::Number("-12".to_string()));
        assert_eq!(parse_ok("1.5e-3"), Value::Number("1.5e-3".to_string()));
        assert_eq!(parse_ok("\"x\""), Value::String("x".to_string()));
    }

    #[test]
    fn numbers_must_match_the_grammar() {
        for bad in ["+1", "01", "1.", ".5", "1e", "1e+", "-", "--1"] {
            assert!(
                matches!(
                    parse_str(bad),
                    Err(JsonError::InvalidNumber { .. } | JsonError::Unexpected { .. })
                ),
                "{bad}"
            );
        }
        assert!(parse_str("NaN").is_err());
        assert!(parse_str("Infinity").is_err());
        assert_eq!(parse_ok("0").as_i64(), Some(0));
        assert_eq!(parse_ok("-0").as_i64(), Some(0));
        assert_eq!(parse_ok("1.0").as_i64(), None);
        assert_eq!(parse_ok("1e3").as_i64(), None);
        assert_eq!(parse_ok("-1").as_u64(), None);
    }

    #[test]
    fn strings_decode_every_escape() {
        let value = parse_ok(r#""\"\\\/\b\f\n\r\t\u0041\u00e9""#);
        assert_eq!(value.as_str(), Some("\"\\/\u{8}\u{c}\n\r\tA\u{e9}"));
    }

    #[test]
    fn surrogate_pairs_become_one_scalar() {
        assert_eq!(parse_ok(r#""\ud83d\ude00""#).as_str(), Some("\u{1f600}"));
        assert_eq!(
            parse_str(r#""\ud800""#),
            Err(JsonError::InvalidUnicodeEscape { offset: 1 })
        );
        assert_eq!(
            parse_str(r#""\udc00""#),
            Err(JsonError::InvalidUnicodeEscape { offset: 1 })
        );
        assert_eq!(
            parse_str(r#""\ud800\u0041""#),
            Err(JsonError::InvalidUnicodeEscape { offset: 1 })
        );
    }

    #[test]
    fn raw_control_characters_are_refused() {
        assert_eq!(
            parse_str("\"a\tb\""),
            Err(JsonError::ControlCharacter { offset: 2 })
        );
        assert_eq!(
            parse_str("\"a\nb\""),
            Err(JsonError::ControlCharacter { offset: 2 })
        );
    }

    #[test]
    fn duplicate_keys_are_refused_at_any_depth() {
        assert_eq!(
            parse_str(r#"{"a": 1, "a": 1}"#),
            Err(JsonError::DuplicateKey {
                key: "a".to_string()
            })
        );
        assert_eq!(
            parse_str(r#"{"outer": {"x": 1, "x": 2}}"#),
            Err(JsonError::DuplicateKey {
                key: "x".to_string()
            })
        );
        assert!(parse_str(r#"{"a": 1, "b": 1}"#).is_ok());
    }

    #[test]
    fn trailing_data_is_refused() {
        assert_eq!(
            parse_str("{} {}"),
            Err(JsonError::TrailingData { offset: 3 })
        );
        assert_eq!(
            parse_str("truex"),
            Err(JsonError::TrailingData { offset: 4 })
        );
        assert!(parse_str("{} \n\t ").is_ok());
    }

    #[test]
    fn empty_and_truncated_inputs_are_refused() {
        assert_eq!(parse_str(""), Err(JsonError::UnexpectedEof));
        assert_eq!(parse_str(" \n "), Err(JsonError::UnexpectedEof));
        assert_eq!(parse_str("{"), Err(JsonError::UnexpectedEof));
        assert_eq!(parse_str("[1,"), Err(JsonError::UnexpectedEof));
        assert_eq!(parse_str("\"abc"), Err(JsonError::UnexpectedEof));
    }

    #[test]
    fn trailing_commas_are_refused() {
        assert!(matches!(
            parse_str("[1,]"),
            Err(JsonError::Unexpected { .. })
        ));
        assert!(matches!(
            parse_str(r#"{"a": 1,}"#),
            Err(JsonError::Unexpected { .. })
        ));
    }

    #[test]
    fn invalid_utf8_is_refused_before_parsing() {
        assert_eq!(parse(&[0xff, 0xfe]), Err(JsonError::InvalidUtf8));
        assert_eq!(parse(b"\"\xc3\x28\""), Err(JsonError::InvalidUtf8));
    }

    #[test]
    fn depth_is_bounded_at_thirty_two() {
        let ok = format!("{}{}", "[".repeat(MAX_DEPTH), "]".repeat(MAX_DEPTH));
        assert!(parse_str(&ok).is_ok());
        let too_deep = format!("{}{}", "[".repeat(MAX_DEPTH + 1), "]".repeat(MAX_DEPTH + 1));
        assert_eq!(
            parse_str(&too_deep),
            Err(JsonError::DepthExceeded { limit: MAX_DEPTH })
        );
    }

    #[test]
    fn two_hundred_levels_are_refused_not_overflowed() {
        let deep = format!(
            "{}{}",
            "{\"a\":".repeat(200),
            "1".to_string() + &"}".repeat(200)
        );
        assert_eq!(
            parse_str(&deep),
            Err(JsonError::DepthExceeded { limit: MAX_DEPTH })
        );
    }

    #[test]
    fn one_mib_string_is_refused() {
        let huge = format!("\"{}\"", "a".repeat(1024 * 1024));
        assert_eq!(
            parse_str(&huge),
            Err(JsonError::StringTooLong {
                limit: MAX_STRING_BYTES
            })
        );
        let escaped = format!("\"{}\"", "\\u0041".repeat(MAX_STRING_BYTES + 1));
        assert_eq!(
            parse_str(&escaped),
            Err(JsonError::StringTooLong {
                limit: MAX_STRING_BYTES
            })
        );
    }

    #[test]
    fn string_at_the_limit_is_accepted() {
        let exact = format!("\"{}\"", "a".repeat(MAX_STRING_BYTES));
        assert!(parse_str(&exact).is_ok());
    }

    #[test]
    fn unknown_escapes_are_refused() {
        assert_eq!(
            parse_str(r#""\q""#),
            Err(JsonError::InvalidEscape { offset: 1 })
        );
        assert_eq!(
            parse_str(r#""\u12""#),
            Err(JsonError::InvalidUnicodeEscape { offset: 1 })
        );
        assert_eq!(parse_str("\"\\u12"), Err(JsonError::UnexpectedEof));
    }

    #[test]
    fn an_object_key_must_be_a_string() {
        assert!(matches!(
            parse_str("{1: 2}"),
            Err(JsonError::Unexpected { .. })
        ));
    }

    #[test]
    fn value_count_is_bounded() {
        // One flat array would hit the per-array bound first, so reach the
        // document bound with many arrays that are each individually legal.
        let row = format!("[{}]", "1,".repeat(MAX_ARRAY_ELEMENTS - 1) + "1");
        let many = format!("[{}]", vec![row.as_str(); 26].join(","));
        assert_eq!(
            parse_str(&many),
            Err(JsonError::TooManyValues { limit: MAX_VALUES })
        );
    }

    #[test]
    fn one_array_is_bounded_at_ten_thousand_elements() {
        let at_limit = format!("[{}]", "1,".repeat(MAX_ARRAY_ELEMENTS - 1) + "1");
        assert!(parse_str(&at_limit).is_ok());
        let over = format!("[{}]", "1,".repeat(MAX_ARRAY_ELEMENTS) + "1");
        assert_eq!(
            parse_str(&over),
            Err(JsonError::TooManyArrayElements {
                limit: MAX_ARRAY_ELEMENTS
            })
        );
    }

    #[test]
    fn object_and_array_accessors_report_the_right_types() {
        let value = parse_ok(r#"{"a": [1, "two", true]}"#);
        assert_eq!(value.kind(), "object");
        let array = value.as_object().unwrap().get("a").unwrap();
        assert_eq!(array.kind(), "array");
        assert_eq!(array.as_array().unwrap().len(), 3);
        assert_eq!(array.as_str(), None);
        assert_eq!(array.as_bool(), None);
    }
}
