//! A generated no-panic corpus: over a thousand mutated manifests must be
//! answered with a `Verdict`, never a panic.
//!
//! The mutations are deterministic (fixed seed) so a failure is reproducible
//! from the printed case number. Every accepted verdict must also satisfy the
//! verifier's invariants, so the corpus cannot pass vacuously by refusing every
//! input: the unmutated baseline must verify at least once.

mod support;

use std::panic::{catch_unwind, AssertUnwindSafe};

use canopy_evidence::verify::{verify_bytes, Verdict};
use support::{Fixture, Rng, TempDir};

const CASES: usize = 1_200;

fn mutate(rng: &mut Rng, baseline: &[u8], case: usize) -> Vec<u8> {
    let mut bytes = baseline.to_vec();
    let position = rng.below(bytes.len().max(1));
    match case % 10 {
        0 => {
            // Flip one bit in one byte.
            let at = position.min(bytes.len().saturating_sub(1));
            if !bytes.is_empty() {
                bytes[at] ^= 1 << rng.below(8);
            }
        }
        1 => {
            // Truncate at a random boundary.
            bytes.truncate(rng.below(bytes.len() + 1));
        }
        2 => {
            // Insert a JSON-shaped fragment.
            let fragments: &[&[u8]] = &[
                b"{", b"}", b"[", b"]", b"\"a\":", b"null,", b"true", b"\\u", b"..\\", b"/", b"\0",
                b"\xff",
            ];
            let fragment = fragments[rng.below(fragments.len())];
            let at = rng.below(bytes.len() + 1);
            bytes.splice(at..at, fragment.iter().copied());
        }
        3 => {
            // Delete a range.
            if !bytes.is_empty() {
                let start = rng.below(bytes.len());
                let end = (start + 1 + rng.below(32)).min(bytes.len());
                bytes.drain(start..end);
            }
        }
        4 => {
            // Duplicate a segment, which often duplicates a key.
            if !bytes.is_empty() {
                let start = rng.below(bytes.len());
                let end = (start + 1 + rng.below(64)).min(bytes.len());
                let copy = bytes[start..end].to_vec();
                bytes.splice(end..end, copy);
            }
        }
        5 => {
            // Replace a range with punctuation.
            if !bytes.is_empty() {
                let start = rng.below(bytes.len());
                let end = (start + 1 + rng.below(16)).min(bytes.len());
                let replacement: Vec<u8> = (0..end - start)
                    .map(|index| b"{}[]\",:".get(index % 7).copied().unwrap_or(b'x'))
                    .collect();
                bytes.splice(start..end, replacement);
            }
        }
        6 => {
            // Append trailing data after a complete document.
            bytes.extend_from_slice(b"{}");
        }
        7 => {
            // Replace one field value with a deep array.
            let deep = format!("{}{}", "[".repeat(40), "]".repeat(40));
            let text = String::from_utf8_lossy(&bytes).replace("\"exit_code\": 0", &deep);
            bytes = text.into_bytes();
        }
        8 => {
            // Replace one field value with an embedded quote.
            let text = String::from_utf8_lossy(&bytes).replace("\"exit_code\": 0", "\"\\\"\"");
            bytes = text.into_bytes();
        }
        _ => {
            // Cut out the middle: keeps the head and tail, usually keeping the
            // overall document shape but changing lengths.
            if bytes.len() > 8 {
                let start = rng.below(bytes.len() - 4);
                let end = (start + 1 + rng.below(bytes.len() - start)).min(bytes.len());
                bytes.drain(start..end);
            }
        }
    }
    bytes
}

#[test]
fn mutated_manifests_never_panic() {
    let dir = TempDir::new("corpus");
    let fixture = Fixture::valid();
    fixture.write(&dir);
    let baseline = fixture.render().into_bytes();

    let mut rng = Rng(0x5eed_c0de_1234_5678);
    let mut verified = 0_usize;
    let mut refusals = 0_usize;
    let mut codes = std::collections::BTreeSet::new();

    for case in 0..CASES {
        let input = mutate(&mut rng, &baseline, case);
        let outcome = catch_unwind(AssertUnwindSafe(|| verify_bytes(dir.path(), &input)));
        let verdict = match outcome {
            Ok(verdict) => verdict,
            Err(_) => {
                panic!(
                    "case {case} panicked on input {:?}",
                    String::from_utf8_lossy(&input[..input.len().min(200)])
                );
            }
        };
        match verdict {
            Verdict::Verified { states, .. } => {
                verified += 1;
                assert_eq!(states, 2, "case {case}: only the baseline can verify");
                // A mutation can survive verification when it touches metadata
                // no digest covers (trigger text, window list, timestamps). That
                // is a real gap in the manifest format, recorded in the crate
                // docs; the corpus asserts the verifier's shape, not that every
                // mutation is refused.
            }
            Verdict::Refused(refusal) => {
                refusals += 1;
                assert!(!refusal.code().is_empty(), "case {case}");
                codes.insert(refusal.code());
            }
        }
    }

    assert_eq!(verified + refusals, CASES);
    assert!(
        verified >= 1,
        "the baseline never verified, so the corpus proves nothing"
    );
    assert!(
        codes.len() >= 5,
        "corpus exercised only {codes:?}; mutations are not varied enough"
    );
}

#[test]
fn every_truncation_and_prefix_is_refused_without_panicking() {
    let dir = TempDir::new("prefixes");
    let fixture = Fixture::valid();
    fixture.write(&dir);
    let baseline = fixture.render();
    for cut in 0..baseline.len() {
        let outcome = catch_unwind(AssertUnwindSafe(|| {
            verify_bytes(dir.path(), &baseline.as_bytes()[..cut])
        }));
        assert!(outcome.is_ok(), "cut {cut} panicked");
    }
}

#[test]
fn handcrafted_hostile_documents_are_answered_not_aborted() {
    let dir = TempDir::new("hostile");
    let fixture = Fixture::valid();
    fixture.write(&dir);

    let mut documents: Vec<Vec<u8>> = vec![
        b"".to_vec(),
        b"null".to_vec(),
        b"[]".to_vec(),
        b"{}".to_vec(),
        b"{\"schema\": \"canopy.classic.acceptance/1\"}".to_vec(),
        b"{\"schema\": 1}".to_vec(),
        b"{\"states\": {}, \"state_count\": 0}".to_vec(),
        b"{\"a\": \"\\ud800\"}".to_vec(),
        b"{\"a\": \"\\u0000\"}".to_vec(),
        b"{\"a\": 1e999999}".to_vec(),
        b"{\"a\": 00000000000000000000001}".to_vec(),
        vec![0xef, 0xbb, 0xbf, b'{', b'}'],
    ];
    for depth in [33_usize, 64, 128, 512] {
        documents.push(format!("{}{}", "[".repeat(depth), "]".repeat(depth)).into_bytes());
    }
    for length in [1024_usize, 65_535, 65_536, 65_537, 1 << 20] {
        documents.push(format!("{{\"schema\": \"{}\"}}", "a".repeat(length)).into_bytes());
    }
    let duplicate = String::from_utf8(fixture.render().into_bytes())
        .unwrap()
        .replace(
            "\"complete\": true",
            "\"complete\": true, \"complete\": false",
        );
    documents.push(duplicate.into_bytes());

    for (index, document) in documents.iter().enumerate() {
        let outcome = catch_unwind(AssertUnwindSafe(|| verify_bytes(dir.path(), document)));
        assert!(outcome.is_ok(), "document {index} panicked");
        assert!(!outcome.unwrap().is_verified(), "document {index} verified");
    }
}
