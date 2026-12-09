# canopy-launch

The Classic dock's launch allowlist, its decision order, its refusal sentences
and one validated launch plan, written in Rust.

**Which table is live is the CMake option's choice, not this crate's.**
`CANOPY_RUST_LAUNCH` is ON by default: it defines `CANOPY_RUST_LAUNCH` for
`canopy-classic-spike`, links the staticlib from `../canopy-launch-capi`, and
`SystemAppLauncher::candidatesFor()` reads this crate's table through the C
face; the C++ literal is not compiled into that build. `CANOPY_RUST_LAUNCH=OFF`
compiles `prototype/classic/SystemAppLauncher.cpp`'s literal instead, and this
crate is only a checked mirror.

Both arrangements are held to one table:

* `tests/parity.rs` parses `SystemAppLauncher.cpp` and `DockRefusalText.cpp`
  and fails when this crate's table, tokens or sentences disagree;
* `tests/test_rust_launch_table_parity.py` parses both table files in both
  directions, so an id added to either file alone is red;
* `prototype/classic/tests/RustLaunchTableProbe.cpp` prints what the shipped
  launcher answers, and its ON and OFF dumps must be byte-identical.

It is its own workspace root: the shared `rust/Cargo.toml` workspace is pinned by
`.github/workflows/rust.yml`'s dependency allowlist, and admitting a new member
needs a `.github/` change. So `cargo test --workspace` in `rust/` never sees this
crate. The gate that does run it is the CMake build: `CANOPY_RUST_LAUNCH` is ON
by default, and with it the classic CMake tree registers `cargo test --locked`
for this crate and for `../canopy-launch-capi` as the CTest tests
`canopy-rust-launch-crate-tests` and `canopy-rust-launch-capi-crate-tests`.
`tools/ci/run_qt_tests.sh` builds the two probes and asks ctest for both names,
so `cargo test --workspace` is not the only thing that runs these tests. Run the
same tests by hand from this directory:

```
cargo test --locked      # 29 tests: 11 decision matrix, 8 plan, 5 presence properties, 5 source-parity
```

The plan module (`src/plan.rs`, C entry `canopy_launch_plan()`) is the one
entry that carries a decision, its id, its token and the sentence that refusal
earns. It takes a single presence sheet - `+<desktop-id>` for a shown entry,
`-<desktop-id>` for a present-but-hidden one - so the two-list hybrid that can
pass `NULL` for `hidden` has no spelling here: one id stated twice is a
`PlanError`, not a "visibility wins" answer. An id outside the label's closed
row is refused too, and a plan whose id or sentence does not fit its buffer is
`-1` rather than half an answer. `tests/parity.rs` pins the sentences to
`DockRefusalText.cpp`; the plan module's own test pins the hidden sentence to
`LauncherOverlay.qml` and `dock_activation_outcome.py`, and
`prototype/classic/tests/RustLaunchProbe.cpp` drives the C entry.

`rust/canopy-launch-capi` compiles these modules into a `staticlib` and is what
the `CANOPY_RUST_LAUNCH` CMake option builds; it also holds its own C-face tests
for `canopy_launch_candidates()`, run by the same gate as
`canopy-rust-launch-capi-crate-tests`.

To build the table probe without the option, for the ON/OFF comparison, compile
the same source against the same translation unit with no definition:

```
c++ -std=c++17 -I prototype/classic $(pkg-config --cflags Qt6Core) \
    prototype/classic/tests/RustLaunchTableProbe.cpp \
    prototype/classic/SystemAppLauncher.cpp prototype/classic/SafeUriOpen.cpp \
    $(pkg-config --libs Qt6Core) -o table-probe-off
```

Deleting the C++ literal is a later PR, after a fake-GIO subject can prove the
ON build's launches end to end; this one keeps both tables and proves they
agree.
