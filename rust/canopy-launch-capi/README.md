# canopy-launch-capi

The `extern "C"` face of `../canopy-launch`, built as a `staticlib` for the
opt-in `CANOPY_RUST_LAUNCH` CMake step in `prototype/classic/`.

**This crate is not a second allowlist.** `src/lib.rs` pulls the table, the
decision procedure and the refusal sentences out of `../canopy-launch/src/`
with `#[path]`, so both crates read the same bytes. `canopy-launch` keeps
`#![forbid(unsafe_code)]`; the `unsafe` lives here and only here, because every
pointer at this boundary is one.

It is its own workspace root, like `rust/canopy-status`, so the shared
workspace's `cargo test --all-targets` does not build a staticlib for tests
that do not use one. It has no dependencies and nothing links it unless the
CMake option is ON; `canopy-classic-spike` does not link it.

The header the C++ side compiles against is `include/canopy_launch.h`, kept
beside the implementation so the two are reviewed together.

Known gap: a Rust panic in the crate would abort the process. `decide()` is
allocation-free and cannot panic today, but a future edit could, and this
boundary does not yet `catch_unwind`.
