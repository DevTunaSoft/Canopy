//! Dependency-free contract kernels shared by Canopy components.
//!
//! The crate is deliberately small and std-only. Every module here is a port of
//! a contract that already exists and is test-pinned in the Python tree, so the
//! Rust answer must be the same answer, not a re-interpretation of it:
//!
//! * [`uri_gate`] ports `canopy_features/apps/safe_uri_open.py`.
//! * [`path_jail`] ports the lexical path rules of
//!   `canopy_features/security/path_jail_checks.py` and
//!   `canopy_features/installer/xdg_user_paths.py`.
//!
//! Both modules are pure: no I/O, no global state, no threads, no clock, and no
//! allocation failure paths beyond normal `String` growth. Both are safe Rust;
//! `unsafe` is forbidden crate-wide. Neither module can panic on any `&str`
//! input; a caller that needs proof can run the corpus in
//! `tests/no_panic_corpus.rs`.
//!
//! Where a port cannot be byte-for-byte identical to Python, the module
//! documentation says so at the exact function, and the crate's README lists
//! every named divergence.

#![forbid(unsafe_code)]
#![deny(missing_docs)]
#![deny(missing_debug_implementations)]

pub mod path_jail;
pub mod uri_gate;
