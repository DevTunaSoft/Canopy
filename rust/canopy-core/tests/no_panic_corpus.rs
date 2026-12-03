//! A hostile-input corpus: a few thousand generated strings must not panic.
//!
//! The corpus is generated from a fixed seed, so a failure is reproducible and
//! CI needs no fixtures. The assertions are deliberately stronger than "did not
//! panic": every accepted answer must also hold the module's invariants, so a
//! generator that only replays harmless input cannot make this test vacuous.

use canopy_core::path_jail::{is_contained, join_within, normalize_absolute, MAX_PATH_BYTES};
use canopy_core::uri_gate::{
    validate_default, validate_open_uri, Decision, PolicyError, MAX_URI_BYTES,
};

/// xorshift64*: small, deterministic, and enough to shuffle an alphabet.
struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        self.0 = x;
        x.wrapping_mul(0x2545_f491_4f6c_dd1d)
    }

    fn below(&mut self, bound: usize) -> usize {
        if bound == 0 {
            return 0;
        }
        (self.next() % bound as u64) as usize
    }

    fn pick<'a, T>(&mut self, choices: &'a [T]) -> &'a T {
        &choices[self.below(choices.len())]
    }
}

/// Code points that have hurt a URI parser before: delimiters, brackets,
/// escapes, controls, compatibility forms, non-BMP characters.
const ALPHABET: &[char] = &[
    'a',
    'Z',
    '0',
    '9',
    ':',
    '/',
    '?',
    '#',
    '@',
    '[',
    ']',
    '%',
    '.',
    '-',
    '+',
    '\\',
    ' ',
    '\0',
    '\u{7f}',
    '\u{1f}',
    '\u{85}',
    '\u{a0}',
    '\u{200b}',
    '\u{2028}',
    '\u{ff0f}',
    '\u{ff1a}',
    '\u{ff20}',
    '\u{2100}',
    '\u{2047}',
    '\u{fe55}',
    '\u{301}',
    '\u{e9}',
    '\u{65e5}',
    '\u{1f600}',
    '\u{10ffff}',
    'v',
    'V',
    'x',
];

const SEEDS: &[&str] = &[
    "https://example.com/",
    "http://[::1]:8080/x",
    "https://[V1.foo]/",
    "https://[fe80::1%25eth0]/",
    "mailto:user@example.com?subject=x",
    "file:///etc/passwd",
    "javascript:alert(1)",
    "https://user:pass@example.com/",
    "https://example.com/../etc/shadow",
    "https://example.com/%2e%2e/%2f",
    "x-custom+app.v1:open",
];

fn generated_string(rng: &mut Rng) -> String {
    let mut text = String::new();
    match rng.below(3) {
        0 => {
            let seed = rng.pick(SEEDS);
            let at = rng.below(seed.len() + 1);
            text.push_str(&seed[..at]);
            text.push(*rng.pick(ALPHABET));
            text.push_str(&seed[at..]);
            for _ in 0..rng.below(4) {
                let at = rng.below(text.len() + 1);
                if text.is_char_boundary(at) {
                    text.insert(at, *rng.pick(ALPHABET));
                }
            }
        }
        1 => {
            for _ in 0..rng.below(48) {
                text.push(*rng.pick(ALPHABET));
            }
        }
        _ => {
            let base = rng.pick(SEEDS);
            for _ in 0..rng.below(3) {
                text.push_str(base);
                text.push(*rng.pick(ALPHABET));
            }
        }
    }
    text
}

#[test]
fn uri_gate_never_panics_and_keeps_its_invariants() {
    let mut rng = Rng(0x5eed_1234_9abc_def1);
    let policies: &[&[&str]] = &[
        &["http", "https", "mailto"],
        &["file"],
        &["x-app.v1+beta"],
        &["HTTPS", "http", "https"],
        &["http", "https", "mailto", "file"],
    ];

    for index in 0..3000 {
        let uri = generated_string(&mut rng);
        let policy = *rng.pick(policies);

        let decision = validate_open_uri(&uri, policy).expect("generated policies are valid");
        match &decision {
            Decision::Allow { scheme, normalized } => {
                assert!(
                    policy
                        .iter()
                        .any(|allowed| allowed.eq_ignore_ascii_case(scheme)),
                    "case {index}: {uri:?} allowed under a policy that lacks {scheme:?}"
                );
                assert!(!normalized.chars().any(char::is_whitespace), "case {index}");
                assert!(
                    !normalized.chars().any(|c| c < '\u{20}' || c == '\u{7f}'),
                    "case {index}"
                );
                assert!(!normalized.contains('\\'), "case {index}");
                assert!(normalized.len() <= MAX_URI_BYTES, "case {index}");
                // The gate only lowercases the scheme; everything after the
                // colon is the caller's text, byte for byte.
                let colon = uri.find(':').expect("an allowed URI carries a scheme");
                assert_eq!(
                    normalized.len(),
                    scheme.len() + uri.len() - colon,
                    "case {index}"
                );
            }
            Decision::Refuse(refusal) => {
                assert!(refusal.reason.as_str().is_ascii(), "case {index}");
            }
        }

        // The convenience entry point must be the explicit default policy.
        assert_eq!(
            validate_default(&uri),
            validate_open_uri(&uri, &["http", "https", "mailto"]).expect("valid policy"),
            "case {index}: validate_default diverged"
        );
    }
}

#[test]
fn invalid_policies_are_errors_not_panics() {
    assert_eq!(
        validate_open_uri("https://example.com", &[]),
        Err(PolicyError::Empty)
    );
    assert_eq!(
        validate_open_uri("https://example.com", &[""]),
        Err(PolicyError::InvalidSchemeName)
    );
    assert_eq!(
        validate_open_uri("https://example.com", &["a b"]),
        Err(PolicyError::InvalidSchemeName)
    );
    let seventeen: Vec<&str> = (0..17).map(|_| "x").collect();
    // Exact duplicates collapse, so seventeen copies of one name are one entry.
    assert!(validate_open_uri("https://example.com", &seventeen).is_ok());
    let distinct: Vec<String> = (0..17).map(|n| format!("s{n}")).collect();
    let distinct: Vec<&str> = distinct.iter().map(String::as_str).collect();
    assert_eq!(
        validate_open_uri("https://example.com", &distinct),
        Err(PolicyError::TooManySchemes)
    );
}

#[test]
fn uri_length_boundary_is_exact() {
    let prefix = "https://example.com/";
    let exactly = format!("{prefix}{}", "a".repeat(MAX_URI_BYTES - prefix.len()));
    assert_eq!(exactly.len(), MAX_URI_BYTES);
    assert!(validate_default(&exactly).is_allowed());

    let one_more = format!("{prefix}{}", "a".repeat(MAX_URI_BYTES - prefix.len() + 1));
    assert_eq!(
        validate_default(&one_more).reason(),
        Some(canopy_core::uri_gate::RefusalReason::TooLong)
    );

    // 4096 code points, more than 4096 bytes: the byte limit also applies.
    let multibyte = format!("{prefix}{}", "\u{20ac}".repeat(MAX_URI_BYTES));
    assert_eq!(
        validate_default(&multibyte).reason(),
        Some(canopy_core::uri_gate::RefusalReason::TooLong)
    );
}

#[test]
fn every_control_and_space_code_point_is_refused() {
    // C0 controls and DEL are `control_character`; Unicode separators are
    // `whitespace`; neither may ever be allowed.
    let mut code_points: Vec<char> = (0x00u32..0x20).filter_map(char::from_u32).collect();
    code_points.push('\u{7f}');
    for cp in code_points {
        let uri = format!("https://example.com/a{cp}b");
        assert_eq!(
            validate_default(&uri).reason().map(|r| r.as_str()),
            Some("control_character"),
            "U+{:04X}",
            cp as u32
        );
    }
    for cp in [
        '\u{20}', '\u{85}', '\u{a0}', '\u{1680}', '\u{2000}', '\u{200a}', '\u{2028}', '\u{2029}',
        '\u{202f}', '\u{205f}', '\u{3000}',
    ] {
        let uri = format!("https://example.com/a{cp}b");
        assert_eq!(
            validate_default(&uri).reason().map(|r| r.as_str()),
            Some("whitespace"),
            "U+{:04X}",
            cp as u32
        );
    }
}

#[test]
fn path_jail_never_panics_and_keeps_its_invariants() {
    let mut rng = Rng(0x0bad_c0de_1234_5678);
    let roots = ["/home/alice", "/", "/srv/../x", "relative", ""];

    for index in 0..3000 {
        let candidate = generated_string(&mut rng);
        let root = *rng.pick(&roots);

        match join_within(root, &candidate) {
            Ok(joined) => {
                assert!(joined.starts_with('/'), "case {index}: {joined:?}");
                assert!(joined.len() <= MAX_PATH_BYTES, "case {index}");
                assert!(
                    !joined.split('/').any(|part| part == ".."),
                    "case {index}: {joined:?}"
                );
                assert!(
                    is_contained(&joined, &normalize_absolute(root).unwrap(), true),
                    "case {index}: {joined:?} escaped {root:?}"
                );
            }
            Err(error) => {
                assert!(!error.as_str().is_empty(), "case {index}");
                assert!(error.as_str().is_ascii(), "case {index}");
            }
        }

        // Normalising an arbitrary string must never turn a relative input into
        // a confident absolute answer.
        match normalize_absolute(&candidate) {
            Ok(absolute) => {
                assert!(absolute.starts_with('/'), "case {index}");
                assert!(
                    !absolute.split('/').any(|part| part == ".."),
                    "case {index}"
                );
            }
            Err(error) => assert!(error.as_str().is_ascii(), "case {index}"),
        }
    }
}

#[test]
fn every_single_and_double_code_point_is_survivable() {
    for &first in ALPHABET {
        let one = first.to_string();
        let _ = validate_default(&one);
        let _ = join_within("/home/alice", &one);
        let _ = normalize_absolute(&one);
        for &second in ALPHABET {
            let pair: String = [first, second].iter().collect();
            let _ = validate_default(&pair);
            let _ = join_within("/home/alice", &pair);
            let _ = normalize_absolute(&pair);
        }
    }
}
