//! Strict RFC 8259 JSON reader used by [`crate::parse_manifest`].
//!
//! The reference implementation calls CPython's `json.loads` with two hooks:
//! `object_pairs_hook` refuses a repeated object key, and `parse_constant`
//! refuses `NaN`, `Infinity` and `-Infinity`. Both behaviours are part of the
//! manifest contract, so this module implements the same reader by hand: the
//! crate has no dependencies and the document grammar is small.
//!
//! The reader is deliberately stricter than a "best effort" parser and
//! deliberately narrower than CPython in one respect: a JSON string may not
//! encode a lone UTF-16 surrogate, because a Rust `String` cannot hold one.
//! `parse_manifest` reports that input as malformed; the Python loader would
//! carry the surrogate through to field validation. This is the only input
//! class where the two readers disagree on the refusal code, and it is
//! documented in the crate README.
//!
//! Numbers are classified, not converted:
//!
//! * [`Value::Int`] — an integer literal that fits `i64`.
//! * [`Value::BigInt`] — an integer literal outside `i64`. The manifest schema
//!   has no integer that large, so every consumer treats it as "not a valid
//!   integer in range", exactly as Python's arbitrary-precision `int` would be
//!   treated by the `1 <= api_minimum <= 10000` check.
//! * [`Value::Float`] — a literal with a fraction or exponent. The schema never
//!   accepts a float where an integer is required, matching `type(x) is int`.

/// Maximum nesting depth accepted by the reader.
///
/// CPython's scanner raises `RecursionError` near its interpreter limit and the
/// loader maps that to `MANIFEST_MALFORMED`. A fixed bound keeps this reader
/// stack-safe; a document nested deeper than this is refused as malformed.
pub(crate) const MAX_DEPTH: usize = 256;

/// One parsed JSON value.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) enum Value {
    /// `null`.
    Null,
    /// `true` or `false`.
    Bool(bool),
    /// An integer that fits `i64`.
    Int(i64),
    /// An integer too large for `i64`; only classification is retained.
    BigInt,
    /// A number with a fraction or exponent; only classification is retained.
    Float,
    /// A string, with escapes decoded.
    Str(String),
    /// An array, in document order.
    Array(Vec<Value>),
    /// An object, in document order, with no repeated keys.
    Object(Vec<(String, Value)>),
}

impl Value {
    /// The string payload, when this is a string.
    pub(crate) fn as_str(&self) -> Option<&str> {
        match self {
            Self::Str(text) => Some(text),
            _ => None,
        }
    }

    /// The integer payload, when this is a small integer.
    pub(crate) fn as_int(&self) -> Option<i64> {
        match self {
            Self::Int(value) => Some(*value),
            _ => None,
        }
    }

    /// The array payload, when this is an array.
    pub(crate) fn as_array(&self) -> Option<&[Value]> {
        match self {
            Self::Array(values) => Some(values),
            _ => None,
        }
    }

    /// The members, when this is an object.
    pub(crate) fn as_object(&self) -> Option<&[(String, Value)]> {
        match self {
            Self::Object(members) => Some(members),
            _ => None,
        }
    }
}

/// Why a document could not be read.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) enum Error {
    /// The document is not valid JSON (bad token, trailing data, too deep, or a
    /// string with an unpaired surrogate escape).
    Syntax,
    /// An object repeated a key; carries the first repeated key.
    Duplicate(String),
    /// The document used `NaN`, `Infinity` or `-Infinity`.
    NonJsonConstant,
}

/// Read exactly one JSON value from `text`, allowing surrounding whitespace.
pub(crate) fn parse(text: &str) -> Result<Value, Error> {
    let mut parser = Parser {
        text,
        bytes: text.as_bytes(),
        pos: 0,
        depth: 0,
    };
    parser.skip_whitespace();
    let value = parser.value()?;
    parser.skip_whitespace();
    if parser.pos == parser.bytes.len() {
        Ok(value)
    } else {
        Err(Error::Syntax)
    }
}

struct Parser<'a> {
    text: &'a str,
    bytes: &'a [u8],
    pos: usize,
    depth: usize,
}

impl Parser<'_> {
    fn peek(&self) -> Option<u8> {
        self.bytes.get(self.pos).copied()
    }

    fn bump(&mut self) -> Option<u8> {
        let byte = self.peek()?;
        self.pos += 1;
        Some(byte)
    }

    fn skip_whitespace(&mut self) {
        while let Some(byte) = self.peek() {
            if matches!(byte, b' ' | b'\t' | b'\n' | b'\r') {
                self.pos += 1;
            } else {
                break;
            }
        }
    }

    fn expect(&mut self, byte: u8) -> Result<(), Error> {
        if self.bump() == Some(byte) {
            Ok(())
        } else {
            Err(Error::Syntax)
        }
    }

    fn value(&mut self) -> Result<Value, Error> {
        match self.peek().ok_or(Error::Syntax)? {
            b'{' => self.object(),
            b'[' => self.array(),
            b'"' => self.string().map(Value::Str),
            b't' => {
                self.literal("true")?;
                Ok(Value::Bool(true))
            }
            b'f' => {
                self.literal("false")?;
                Ok(Value::Bool(false))
            }
            b'n' => {
                self.literal("null")?;
                Ok(Value::Null)
            }
            b'N' | b'I' => Err(Error::NonJsonConstant),
            b'-' if self.bytes.get(self.pos + 1) == Some(&b'I') => Err(Error::NonJsonConstant),
            b'-' | b'0'..=b'9' => self.number(),
            _ => Err(Error::Syntax),
        }
    }

    fn literal(&mut self, word: &str) -> Result<(), Error> {
        let end = self.pos.checked_add(word.len()).ok_or(Error::Syntax)?;
        if self.bytes.get(self.pos..end) == Some(word.as_bytes()) {
            self.pos = end;
            Ok(())
        } else {
            Err(Error::Syntax)
        }
    }

    fn enter(&mut self) -> Result<(), Error> {
        self.depth += 1;
        if self.depth > MAX_DEPTH {
            Err(Error::Syntax)
        } else {
            Ok(())
        }
    }

    fn leave(&mut self) {
        self.depth = self.depth.saturating_sub(1);
    }

    fn object(&mut self) -> Result<Value, Error> {
        self.enter()?;
        self.expect(b'{')?;
        let mut members: Vec<(String, Value)> = Vec::new();
        self.skip_whitespace();
        if self.peek() == Some(b'}') {
            self.pos += 1;
            self.leave();
            return Ok(Value::Object(members));
        }
        loop {
            self.skip_whitespace();
            let key = self.string()?;
            if members.iter().any(|(existing, _)| existing == &key) {
                return Err(Error::Duplicate(key));
            }
            self.skip_whitespace();
            self.expect(b':')?;
            self.skip_whitespace();
            let value = self.value()?;
            members.push((key, value));
            self.skip_whitespace();
            match self.bump() {
                Some(b',') => continue,
                Some(b'}') => {
                    self.leave();
                    return Ok(Value::Object(members));
                }
                _ => return Err(Error::Syntax),
            }
        }
    }

    fn array(&mut self) -> Result<Value, Error> {
        self.enter()?;
        self.expect(b'[')?;
        let mut values = Vec::new();
        self.skip_whitespace();
        if self.peek() == Some(b']') {
            self.pos += 1;
            self.leave();
            return Ok(Value::Array(values));
        }
        loop {
            self.skip_whitespace();
            values.push(self.value()?);
            self.skip_whitespace();
            match self.bump() {
                Some(b',') => continue,
                Some(b']') => {
                    self.leave();
                    return Ok(Value::Array(values));
                }
                _ => return Err(Error::Syntax),
            }
        }
    }

    fn string(&mut self) -> Result<String, Error> {
        self.expect(b'"')?;
        let mut out = String::new();
        loop {
            let byte = self.bump().ok_or(Error::Syntax)?;
            match byte {
                b'"' => return Ok(out),
                b'\\' => self.escape(&mut out)?,
                0x00..=0x1f => return Err(Error::Syntax),
                0x20..=0x7f => out.push(char::from(byte)),
                _ => {
                    // The input is a `&str`, so any non-ASCII byte begins a
                    // valid UTF-8 sequence at `self.pos - 1`. Decode that whole
                    // character and advance past it.
                    let start = self.pos - 1;
                    let ch = self.text.get(start..).and_then(|rest| rest.chars().next());
                    let ch = ch.ok_or(Error::Syntax)?;
                    out.push(ch);
                    self.pos = start + ch.len_utf8();
                }
            }
        }
    }

    fn escape(&mut self, out: &mut String) -> Result<(), Error> {
        match self.bump().ok_or(Error::Syntax)? {
            b'"' => out.push('"'),
            b'\\' => out.push('\\'),
            b'/' => out.push('/'),
            b'b' => out.push('\u{0008}'),
            b'f' => out.push('\u{000c}'),
            b'n' => out.push('\n'),
            b'r' => out.push('\r'),
            b't' => out.push('\t'),
            b'u' => {
                let first = self.hex4()?;
                let scalar = if (0xd800..=0xdbff).contains(&first) {
                    if self.bump() != Some(b'\\') || self.bump() != Some(b'u') {
                        return Err(Error::Syntax);
                    }
                    let second = self.hex4()?;
                    if !(0xdc00..=0xdfff).contains(&second) {
                        return Err(Error::Syntax);
                    }
                    0x1_0000 + ((first - 0xd800) << 10) + (second - 0xdc00)
                } else if (0xdc00..=0xdfff).contains(&first) {
                    return Err(Error::Syntax);
                } else {
                    first
                };
                let ch = char::from_u32(scalar).ok_or(Error::Syntax)?;
                out.push(ch);
            }
            _ => return Err(Error::Syntax),
        }
        Ok(())
    }

    fn hex4(&mut self) -> Result<u32, Error> {
        let mut value: u32 = 0;
        for _ in 0..4 {
            let byte = self.bump().ok_or(Error::Syntax)?;
            let digit = match byte {
                b'0'..=b'9' => u32::from(byte - b'0'),
                b'a'..=b'f' => u32::from(byte - b'a') + 10,
                b'A'..=b'F' => u32::from(byte - b'A') + 10,
                _ => return Err(Error::Syntax),
            };
            value = value * 16 + digit;
        }
        Ok(value)
    }

    fn number(&mut self) -> Result<Value, Error> {
        let start = self.pos;
        if self.peek() == Some(b'-') {
            self.pos += 1;
        }
        match self.peek() {
            Some(b'0') => {
                self.pos += 1;
                if matches!(self.peek(), Some(b'0'..=b'9')) {
                    return Err(Error::Syntax);
                }
            }
            Some(b'1'..=b'9') => {
                self.pos += 1;
                while matches!(self.peek(), Some(b'0'..=b'9')) {
                    self.pos += 1;
                }
            }
            _ => return Err(Error::Syntax),
        }
        let mut integral = true;
        if self.peek() == Some(b'.') {
            integral = false;
            self.pos += 1;
            if !matches!(self.peek(), Some(b'0'..=b'9')) {
                return Err(Error::Syntax);
            }
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.pos += 1;
            }
        }
        if matches!(self.peek(), Some(b'e' | b'E')) {
            integral = false;
            self.pos += 1;
            if matches!(self.peek(), Some(b'+' | b'-')) {
                self.pos += 1;
            }
            if !matches!(self.peek(), Some(b'0'..=b'9')) {
                return Err(Error::Syntax);
            }
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.pos += 1;
            }
        }
        let literal = self.text.get(start..self.pos).ok_or(Error::Syntax)?;
        if integral {
            match literal.parse::<i64>() {
                Ok(value) => Ok(Value::Int(value)),
                Err(_) => Ok(Value::BigInt),
            }
        } else {
            Ok(Value::Float)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::{parse, Error, Value};

    #[test]
    fn integer_classification_survives_overflow() {
        assert_eq!(parse("0"), Ok(Value::Int(0)));
        assert_eq!(parse("-0"), Ok(Value::Int(0)));
        assert_eq!(parse("9223372036854775807"), Ok(Value::Int(i64::MAX)));
        assert_eq!(parse("9223372036854775808"), Ok(Value::BigInt));
        assert_eq!(parse("1e3"), Ok(Value::Float));
        assert_eq!(parse("1.0"), Ok(Value::Float));
    }

    #[test]
    fn duplicate_keys_are_refused_with_the_key() {
        assert_eq!(
            parse(r#"{"a":1,"a":2}"#),
            Err(Error::Duplicate("a".to_string()))
        );
        assert_eq!(
            parse(r#"[{"a":1,"a":2}]"#),
            Err(Error::Duplicate("a".to_string()))
        );
    }

    #[test]
    fn non_json_constants_are_distinguished_from_syntax_errors() {
        assert_eq!(parse("NaN"), Err(Error::NonJsonConstant));
        assert_eq!(parse("Infinity"), Err(Error::NonJsonConstant));
        assert_eq!(parse("-Infinity"), Err(Error::NonJsonConstant));
        assert_eq!(parse("nul"), Err(Error::Syntax));
    }

    #[test]
    fn strings_decode_escapes_and_refuse_lone_surrogates() {
        assert_eq!(
            parse(r#""\ud83d\ude00""#),
            Ok(Value::Str("\u{1f600}".to_string()))
        );
        assert_eq!(parse(r#""\ud800""#), Err(Error::Syntax));
        assert_eq!(parse(r#""\udc00""#), Err(Error::Syntax));
        assert_eq!(parse("\"a\u{0}b\""), Err(Error::Syntax));
        assert_eq!(parse("É"), Err(Error::Syntax), "bare scalars are not JSON");
        assert_eq!(parse("\"É\""), Ok(Value::Str("É".to_string())));
    }

    #[test]
    fn syntax_is_strict_about_numbers_and_trailing_data() {
        for bad in ["01", "+1", "1.", ".5", "1e", "--1", "1 2", "{", "[1,]"] {
            assert_eq!(parse(bad), Err(Error::Syntax), "{bad:?}");
        }
        assert_eq!(parse("  null  "), Ok(Value::Null));
    }

    #[test]
    fn depth_is_bounded_without_panicking() {
        let deep = "[".repeat(super::MAX_DEPTH + 1);
        assert_eq!(parse(&deep), Err(Error::Syntax));
    }
}
