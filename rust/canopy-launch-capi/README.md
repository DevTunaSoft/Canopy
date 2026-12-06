# canopy-launch-capi

The `extern "C"` face of `../canopy-launch`, built as a `staticlib` for the
opt-in `CANOPY_RUST_LAUNCH` CMake step in `prototype/classic/`.

**This crate is not a second allowlist.** `src/lib.rs` pulls the table, the
decision procedure and the refusal sentences out of `../canopy-launch/src/`
with `#[path]`, so both crates read the same bytes. `canopy-launch` keeps
`#![forbid(unsafe_code)]`; the `unsafe` lives here and only here, because every
pointer at this boundary is one.

Two entry points:

* `canopy_launch_decide(label, enabled, supported, installed, out, id_out,
  id_cap)` — the whole decision, with the desktop database supplied as a list;
* `canopy_launch_candidates(label, out, out_cap)` — the table row for one
  label, in launch order. `SystemAppLauncher::candidatesFor()` calls this when
  the CMake option is ON; `-1` means "no answer" (bad pointer, non-UTF-8 label,
  row did not fit) and never "no ids".

It is its own workspace root, like `rust/canopy-status`, so the shared
workspace's `cargo test --all-targets` does not build a staticlib for tests
that do not use one. It has no dependencies. Nothing links it unless the CMake
option is ON: with the option OFF `canopy-classic-spike` does not link it, and
with the option ON it links it for the table only.

The header the C++ side compiles against is `include/canopy_launch.h`, kept
beside the implementation so the two are reviewed together.

Known gap: a Rust panic in the crate would abort the process. `decide()` is
allocation-free and cannot panic today, but a future edit could, and this
boundary does not yet `catch_unwind`.
