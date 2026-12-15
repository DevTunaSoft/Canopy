//! Pure parsers for the four input formats. No I/O, no clock, no globals.

use crate::model::{PowerState, Reason};

/// What a route table said.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RouteParse {
    /// A default route through this interface.
    Default(String),
    /// A parseable table with no default route.
    NoDefault,
    /// Not one parseable data row.
    Malformed,
}

/// True when `text` is exactly eight hexadecimal digits.
fn is_hex32(text: &str) -> bool {
    text.len() == 8 && text.bytes().all(|b| b.is_ascii_hexdigit())
}

/// Parse `/proc/net/route` and return the first default route.
///
/// A file with no parseable data row is `Malformed`, never "disconnected": an
/// empty or hostile table must not become a negative fact.
pub fn parse_route(text: &str) -> RouteParse {
    let mut default: Option<String> = None;
    let mut rows = 0usize;
    for line in text.lines() {
        let fields: Vec<&str> = line.split_whitespace().collect();
        if fields.len() != 11 {
            continue;
        }
        let (interface, destination, flags, mask) = (fields[0], fields[1], fields[3], fields[7]);
        if destination.eq_ignore_ascii_case("destination") {
            continue;
        }
        if !is_hex32(destination) || !is_hex32(mask) {
            continue;
        }
        rows += 1;
        if destination != "00000000" || mask != "00000000" {
            continue;
        }
        let Ok(flag_bits) = u32::from_str_radix(flags, 16) else {
            continue;
        };
        if flag_bits & 0x1 == 0 {
            continue;
        }
        if !crate::read::is_token(interface, 15) {
            continue;
        }
        if default.is_none() {
            default = Some(interface.to_string());
        }
    }
    if rows == 0 {
        return RouteParse::Malformed;
    }
    match default {
        Some(interface) => RouteParse::Default(interface),
        None => RouteParse::NoDefault,
    }
}

/// Parse the first `N [name]: ...` line of `/proc/asound/cards`.
pub fn parse_card(text: &str) -> Option<(u8, String)> {
    for line in text.lines() {
        let rest = line.trim_start();
        let digits: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
        if digits.is_empty() || digits.len() > 3 {
            continue;
        }
        let Some(after_digits) = rest.get(digits.len()..) else {
            continue;
        };
        let after_digits = after_digits.trim_start();
        let Some(after_open) = after_digits.strip_prefix('[') else {
            continue;
        };
        let Some(close) = after_open.find(']') else {
            continue;
        };
        let name = &after_open[..close];
        if name.is_empty() || name.len() > 64 {
            continue;
        }
        let tail = after_open[close + 1..].trim_start();
        if !tail.starts_with(':') {
            continue;
        }
        let trimmed = name.trim();
        if trimmed.is_empty() || !crate::read::is_printable_ascii(trimmed) {
            continue;
        }
        let Ok(index) = digits.parse::<u16>() else {
            continue;
        };
        if index > 255 {
            continue;
        }
        return Some((index as u8, trimmed.to_string()));
    }
    None
}

/// Parse a `capacity` body into a percentage, or explain why it is not one.
pub fn parse_capacity(raw: &str) -> (Option<u8>, Option<Reason>) {
    let trimmed = raw.trim();
    let candidate = trimmed.strip_prefix('-').unwrap_or(trimmed);
    if trimmed.is_empty()
        || trimmed.len() > 4
        || candidate.is_empty()
        || candidate.len() > 3
        || !candidate.bytes().all(|b| b.is_ascii_digit())
    {
        return (None, Some(Reason::MalformedContent));
    }
    match trimmed.parse::<i32>() {
        Ok(value) if (0..=100).contains(&value) => (Some(value as u8), None),
        Ok(_) => (None, Some(Reason::OutOfRange)),
        Err(_) => (None, Some(Reason::MalformedContent)),
    }
}

/// Normalize a kernel status word and map it to one of the five statuses.
///
/// Returns the status plus a note when the word was outside the vocabulary.
/// An unrecognised word keeps `Unknown` as its status so the five-token
/// contract holds; the raw spelling is preserved separately by the caller.
pub fn parse_power_status(raw: &str) -> (PowerState, Option<Reason>) {
    let trimmed = raw.trim();
    if trimmed.is_empty() || !crate::read::is_printable_ascii(trimmed) {
        return (PowerState::Unknown, Some(Reason::MalformedContent));
    }
    let normalized = trimmed
        .split_whitespace()
        .map(|part| part.to_ascii_lowercase())
        .collect::<Vec<_>>()
        .join(" ");
    match normalized.as_str() {
        "charging" => (PowerState::Charging, None),
        "discharging" => (PowerState::Discharging, None),
        "full" => (PowerState::Full, None),
        "not charging" => (PowerState::NotCharging, None),
        "unknown" => (PowerState::Unknown, None),
        _ => (PowerState::Unknown, Some(Reason::UnrecognisedStatus)),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn five_status_words_map() {
        assert_eq!(parse_power_status("Charging").0, PowerState::Charging);
        assert_eq!(
            parse_power_status("Discharging\n").0,
            PowerState::Discharging
        );
        assert_eq!(parse_power_status("Full").0, PowerState::Full);
        assert_eq!(
            parse_power_status("Not charging").0,
            PowerState::NotCharging
        );
        assert_eq!(parse_power_status("Unknown").0, PowerState::Unknown);
    }

    #[test]
    fn capacity_bounds() {
        assert_eq!(parse_capacity("87\n"), (Some(87), None));
        assert_eq!(parse_capacity("150"), (None, Some(Reason::OutOfRange)));
        assert_eq!(parse_capacity(""), (None, Some(Reason::MalformedContent)));
    }

    #[test]
    fn route_requires_a_data_row() {
        assert_eq!(
            parse_route("Iface Destination Gateway\n"),
            RouteParse::Malformed
        );
    }
}
