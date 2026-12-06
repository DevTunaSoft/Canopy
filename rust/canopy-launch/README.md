# canopy-launch

A shadow of the Classic dock's launch allowlist, its decision order and its
refusal sentences, written in Rust so the question "what would one source cost?"
stops being an estimate.

**It is not a source of truth.** `prototype/classic/SystemAppLauncher.cpp` holds
the authoritative table and `prototype/classic/DockRefusalText.cpp` holds the
authoritative sentences. `tests/parity.rs` parses both files and fails when this
crate disagrees, so the shadow is pinned *to* the C++, not beside it. Nothing in
the product reads this crate.

It is its own workspace root: the shared `rust/Cargo.toml` workspace is pinned by
`.github/workflows/rust.yml`'s dependency allowlist, and admitting a new member
needs a `.github/` change. Run its tests from this directory:

```
cargo test --locked      # 15 tests: 10 decision matrix, 5 source-parity
```

`rust/canopy-launch-capi` compiles these modules into a `staticlib` and is what
the opt-in `CANOPY_RUST_LAUNCH` CMake option builds. This crate itself is never
linked into `canopy-classic-spike`.
