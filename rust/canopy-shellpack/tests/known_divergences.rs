//! The named divergences from the Python reference, pinned as tests.
//!
//! Everything here is a case where the port deliberately answers differently,
//! either because a Rust type cannot represent the Python input or because
//! `std` has no Unicode category tables. Each test states the Python verdict in
//! its comment; the crate README collects the same list.

use canopy_shellpack::{
    parse_manifest, prepare, EntryFact, EntryKind, RefusalReason, MAX_MESSAGE_CHARS,
};

const DIGEST: &str = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";

fn base_manifest() -> String {
    format!(
        concat!(
            r#"{{"id":"org.example.shell.demo","version":"1.0.0","api_minimum":1,"#,
            r#""trust":"third-party","files":["#,
            r#"{{"path":"ui/Main.qml","sha256":"{DIGEST}","mode":"0644"}}]}}"#
        ),
        DIGEST = DIGEST
    )
}

fn entry(path: &str) -> EntryFact {
    EntryFact {
        path: path.to_string(),
        kind: EntryKind::File,
        size: 22,
        sha256: Some(DIGEST.to_string()),
        mode: Some(0o644),
    }
}

/// Python's `json.loads` materialises a lone surrogate escape into the field
/// value and then refuses the field (`ID_INVALID`). Rust's `String` cannot hold
/// a lone surrogate, so the document is refused as malformed at the reader.
#[test]
fn lone_surrogate_escape_is_malformed_not_id_invalid() {
    let raw = base_manifest().replace("shell", "sh\\ud800ll");
    let refused = parse_manifest(raw.as_bytes()).expect_err("surrogate is not a string");
    assert_eq!(refused.reason(), RefusalReason::ManifestMalformed);
}

/// Python parses arrays nested ~900 deep and only then refuses the unknown
/// field (`UNKNOWN_FIELD`). The Rust reader's fixed depth bound (256) is
/// stack-safe and refuses the document earlier as malformed.
#[test]
fn nesting_past_the_depth_bound_is_malformed() {
    let mut raw = base_manifest();
    let nested = format!("{}{}{}", "[".repeat(300), "0", "]".repeat(300));
    raw.truncate(raw.rfind('}').expect("manifest has a closing brace"));
    raw.push_str(&format!(",\"deep\":{nested}}}"));
    let refused = parse_manifest(raw.as_bytes()).expect_err("nested document is refused");
    assert_eq!(refused.reason(), RefusalReason::ManifestMalformed);
}

/// `str.isprintable()` is false for Unicode format characters. `std` has no
/// category tables, so these roots are accepted by Rust where Python refuses
/// `ROOT_INVALID`. The path rules never accept non-ASCII, and a root is
/// caller-supplied, so this does not widen what a pack can declare.
#[test]
fn format_character_roots_are_accepted_where_python_refuses_them() {
    for root in ["/packs/\u{200b}demo", "/packs/\u{00ad}demo"] {
        let prepared = prepare(
            base_manifest().as_bytes(),
            2,
            root,
            "/state/demo",
            &[entry("ui/Main.qml")],
        );
        assert!(prepared.is_ok(), "root {root:?} was refused");
    }
}

/// Unicode whitespace is refused by both implementations: Python via
/// `isprintable`, Rust via `char::is_whitespace`.
#[test]
fn unicode_whitespace_roots_are_refused_by_both() {
    let refused = prepare(
        base_manifest().as_bytes(),
        2,
        "/packs/\u{00a0}demo",
        "/state/demo",
        &[entry("ui/Main.qml")],
    )
    .expect_err("non-breaking space is not printable");
    assert_eq!(refused.reason(), RefusalReason::RootInvalid);
}

/// Printable non-ASCII is accepted by both implementations.
#[test]
fn printable_non_ascii_roots_are_accepted_by_both() {
    for root in ["/packs/édemo", "/packs/😀demo"] {
        assert!(
            prepare(
                base_manifest().as_bytes(),
                2,
                root,
                "/state/demo",
                &[entry("ui/Main.qml")]
            )
            .is_ok(),
            "root {root:?} was refused"
        );
    }
}

/// Messages are wording-compatible but not byte-identical: Python formats a
/// field name with `%r` (single quotes), Rust uses `{:?}` (double quotes).
/// Only the code is contractual, and the sentence stays bounded and printable.
#[test]
fn messages_are_bounded_but_not_byte_identical() {
    let key = "k".repeat(300);
    let mut raw = base_manifest();
    raw.truncate(raw.rfind('}').expect("manifest has a closing brace"));
    raw.push_str(&format!(",\"{key}\":1}}"));
    let refused = parse_manifest(raw.as_bytes()).expect_err("unknown field is refused");
    assert_eq!(refused.reason(), RefusalReason::UnknownField);
    assert!(refused.message().chars().count() <= MAX_MESSAGE_CHARS);
    assert!(refused.message().starts_with("manifest has unknown field"));
    assert!(refused.to_string().starts_with("UNKNOWN_FIELD: "));
}
