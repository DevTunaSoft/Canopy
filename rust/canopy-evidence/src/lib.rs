//! Verifies a Canopy acceptance manifest as data, not as a claim.
//!
//! The manifest is the record `tools/qa/capture_classic_acceptance.sh` writes
//! after it drives a guest through the Classic acceptance states. This crate
//! answers one question about such a record: *does it agree with the bytes on
//! this disk?* It says `verified` only when the JSON is strict and bounded, the
//! build is pinned to a commit and a binary digest, every state exists, every
//! screenshot is a complete PNG whose SHA-256 matches the manifest, and no path
//! leaves the manifest's own directory. Otherwise it returns one named
//! [`Refusal`], so a caller can branch on the reason.
//!
//! It also refuses a manifest that claims owner visual approval or release
//! approval. A machine can compare hashes; it cannot look at a frame and decide
//! that it is acceptable, and it cannot decide that a release may ship. Those
//! are owner decisions. Encoding that refusal in the verifier keeps the
//! distinction from eroding into a green check mark.
//!
//! # Shape
//!
//! * [`json`] — a strict, bounded JSON parser written for hostile input. No
//!   `serde`: duplicate keys, lone surrogates, deep nesting and trailing data
//!   are refusals, not conveniences.
//! * [`manifest`] — the closed schema of the capture manifest, as typed data.
//! * [`sha256`] — SHA-256 in-tree, so the digest the manifest names is computed
//!   by code this crate owns.
//! * [`png`] — a chunk-table walk with CRC checks, so a truncated screenshot is
//!   refused even when the manifest hashed the truncated bytes.
//! * [`verify`] — the rules, the [`Verdict`] and the [`Refusal`] names.
//!
//! The crate is `std`-only and has no dependencies. It forbids `unsafe`, denies
//! missing docs, and its parser and verifier cannot panic on any input; the
//! guarantee is exercised by a generated corpus in `tests/no_panic_corpus.rs`.
//!
//! # What the manifest cannot express yet
//!
//! The capture script landed in #849/#852 writes no image digest per state, so
//! this crate defines `states[].image_sha256` and refuses a manifest that lacks
//! it. Without that field there is nothing to compare the file to, and
//! "verified" would mean only "a file with this name exists".
//!
//! The format also cannot express: which commit the *screenshots* were taken at
//! beyond `build.git_sha` (the guest could have been dirty — the script does not
//! record `git status` or the binary's mtime); the display geometry and scale
//! factor (two captures at different sizes hash differently but both look
//! "valid"); an acceptable image *diff* against a previously accepted baseline
//! (only identity is expressible); and a per-state hash of the window list, so
//! a window list could be edited without breaking any digest. Those are named
//! here rather than guessed at in code.
//!
//! # Examples
//!
//! ```
//! use canopy_evidence::json::parse_str;
//! use canopy_evidence::verify::Verdict;
//!
//! let manifest = parse_str(r#"{"states": []}"#).unwrap();
//! assert!(manifest.as_object().is_some());
//!
//! let verdict = Verdict::Refused(canopy_evidence::Refusal::NoStates);
//! assert_eq!(verdict.code(), "no_states");
//! ```

#![forbid(unsafe_code)]
#![deny(missing_docs)]
#![deny(missing_debug_implementations)]

pub mod json;
pub mod manifest;
pub mod png;
pub mod sha256;
pub mod verify;

pub use json::{JsonError, Value};
pub use manifest::{Artifacts, Build, Guest, Manifest, ManifestError, State, MAX_STATES, SCHEMA};
pub use verify::{verify_bytes, verify_dir, Refusal, Verdict, MAX_IMAGE_BYTES, MAX_MANIFEST_BYTES};
