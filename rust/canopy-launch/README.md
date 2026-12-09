# canopy-launch

The Classic dock's launch allowlist, its decision order and its refusal
sentences, written in Rust.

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
cargo test --locked      # 21 tests: 11 decision matrix, 5 presence properties, 5 source-parity
```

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
