# canopy-launch-capi

The `extern "C"` face of `../canopy-launch`, built as a `staticlib` for the
opt-in `CANOPY_RUST_LAUNCH` CMake step in `prototype/classic/`.

**This crate is not a second allowlist.** `src/lib.rs` pulls the table, the
decision procedure and the refusal sentences out of `../canopy-launch/src/`
with `#[path]`, so both crates read the same bytes. `canopy-launch` keeps
`#![forbid(unsafe_code)]`; the `unsafe` lives here and only here, because every
pointer at this boundary is one.

Three entry points:

* `canopy_launch_decide(label, enabled, supported, installed, hidden, out,
  id_out, id_cap)` — the whole decision, with the desktop database supplied as
  two newline-separated lists. `installed` is what GIO materialised for this
  session; `hidden` is the ids whose `.desktop` file exists but whose own
  `[Desktop Entry]` group says it is not shown (`Hidden`, `NoDisplay`, an
  excluding `OnlyShowIn`/`NotShowIn`). The split exists because GIO cannot
  answer the second question - `g_desktop_app_info_new()` returns NULL for a
  `Hidden=true` entry, exactly like a missing file - so a single list would
  make *present but hidden* indistinguishable from *absent* at this boundary.
  An id in both lists is visible, because that is the answer `decide()` acted
  on. `hidden` may not be NULL: passing NULL answers `-1`/`invalid` rather than
  guessing "nothing is hidden", so a caller that forgets it cannot silently
  reinstate the conflation;
* `canopy_launch_candidates(label, out, out_cap)` — the table row for one
  label, in launch order. `SystemAppLauncher::candidatesFor()` calls this when
  the CMake option is ON; `-1` means "no answer" (bad pointer, non-UTF-8 label,
  row did not fit, or a caught panic) and never "no ids";
* `canopy_launch_last_error()` — the panic's own text for the last failing call
  on this thread, or `NULL` when that call produced an answer;
* `canopy_launch_candidates_reads()` — how many times this thread has entered
  `canopy_launch_candidates()`. Not part of the launch path: it exists so
  `RustLaunchTableProbe.cpp` can prove the ON build asked Rust instead of
  inferring it from a table that happens to match. The counter lives in the
  archive, so C++ answering from its own literal cannot move it.

It is its own workspace root, like `rust/canopy-status`, so the shared
workspace's `cargo test --all-targets` does not build a staticlib for tests
that do not use one. It has no dependencies. Nothing links it unless the CMake
option is ON: with the option OFF `canopy-classic-spike` does not link it, and
with the option ON it links it for the table only.

The header the C++ side compiles against is `include/canopy_launch.h`, kept
beside the implementation so the two are reviewed together.

## Panics stop here

`decide()` is allocation-free today, but a future edit could panic, and a panic
that leaves an `extern "C"` frame aborts the process - one bad `unwrap()` would
take the whole shell down with no message a user could act on. So every
exported entry point runs its body under `catch_unwind` - `canopy_launch_decide`
and `canopy_launch_candidates` alike:

* the decision returns `-1` with `out = {-1, "invalid"}`, the same fail-closed
  shape bad input already used - never `0` and never a refusal that claims a
  fact about the machine;
* the table returns `-1` with the first byte of its buffer NUL, so a caller
  that ignores the count still sees no ids rather than half a row;
* both out-parameters are overwritten, so a panic *after* a partial success
  cannot be read as `available` or as a launchable id;
* the panic payload's own text is copied into `canopy_launch_last_error()`,
  bounded to 512 bytes, so the C++ side can print why instead of just that it
  failed.

`cargo test` proves all of that, including the old behaviour: a panic that
leaves an `extern "C"` frame still aborts, which is why that control test runs
in a child process rather than in the runner.
