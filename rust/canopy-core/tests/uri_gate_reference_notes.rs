//! Pins the places where the Rust port deliberately tracks the Python reference
//! instead of the C++ gate, and the reason codes Rust cannot produce.
//!
//! These are not "known defects": each one is a decision, and the test fails if
//! the port silently moves to the other side of it.

use canopy_core::uri_gate::{validate_default, RefusalReason};

#[test]
fn zone_ids_may_carry_a_bracket_like_the_python_reference() {
    // The C++ gate refuses both of these and the Python suite pins that refusal
    // as a fail-closed over-refusal (`SafeUriOpenResidualOverRefusalTests`).
    // `urlsplit()` splits the authority at the *first* `]` and `ipaddress`
    // accepts the remaining scope id, so the reference allows them; the port
    // follows the reference, which is the stated source of truth.
    for uri in ["https://[fe80::1%25a[b]/", "https://[V1.a[b]/"] {
        assert!(
            validate_default(uri).is_allowed(),
            "{uri} must stay allowed: the reference allows it"
        );
    }
}

#[test]
fn malformed_refusals_carry_no_scheme_like_the_reference() {
    // `urlsplit` raises before the scheme is readable, so the reference reports
    // `scheme == ""`. The C++ gate reports the scheme it scanned (divergence M4
    // in the Python matrix); the port reports `None`.
    for uri in [
        "https://[::1]x/",
        "http://[::1/",
        "https://[a[b]/",
        "https://ex\u{ff1a}mple.com/",
    ] {
        let decision = validate_default(uri);
        assert_eq!(decision.reason(), Some(RefusalReason::Malformed), "{uri}");
        assert_eq!(decision.scheme(), None, "{uri}");
        assert_eq!(decision.normalized(), None, "{uri}");
    }
}

#[test]
fn refusals_that_need_ill_typed_input_have_no_counterpart() {
    // The reference answers `invalid_type` for non-str input and
    // `invalid_encoding` for lone surrogates. A `&str` cannot carry either, so
    // neither code exists in the Rust vocabulary and neither is silently reused
    // for a different condition.
    let codes: Vec<&str> = [
        RefusalReason::Empty,
        RefusalReason::TooLong,
        RefusalReason::ControlCharacter,
        RefusalReason::Whitespace,
        RefusalReason::Backslash,
        RefusalReason::InvalidPercentEncoding,
        RefusalReason::Malformed,
        RefusalReason::MissingScheme,
        RefusalReason::SchemeNotAllowed,
        RefusalReason::Credentials,
        RefusalReason::InvalidAuthority,
        RefusalReason::InvalidPort,
        RefusalReason::PathTraversal,
    ]
    .iter()
    .map(|reason| reason.as_str())
    .collect();
    assert!(!codes.contains(&"invalid_type"));
    assert!(!codes.contains(&"invalid_encoding"));
    assert_eq!(codes.len(), 13);
}
