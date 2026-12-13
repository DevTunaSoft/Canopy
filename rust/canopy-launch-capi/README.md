# canopy-launch-capi

The `extern "C"` face of `../canopy-launch`, built as a `staticlib` for the
opt-in `CANOPY_RUST_LAUNCH` CMake step in `prototype/classic/`.

**This crate is not a second allowlist.** `src/lib.rs` pulls the table, the
decision procedure and the refusal sentences out of `../canopy-launch/src/`
with `#[path]`, so both crates read the same bytes. `canopy-launch` keeps
`#![forbid(unsafe_code)]`; the `unsafe` lives here and only here, because every
pointer at this boundary is one.

Six entry points:

* `canopy_launch_decide_with_hidden(label, enabled, supported, installed,
  hidden, out, id_out, id_cap)` — the whole decision, with the desktop database
  supplied as two lists: `installed` for the entries the session shows, and
  `hidden` for the ones it resolved but does not show, which is the only way a
  C caller reaches `CANOPY_LAUNCH_HIDDEN` (`4`). There is deliberately no
  second list-less entry: `NULL` for `hidden` **is** EMPTY here — the plain
  label-only call — because an entry that answers both shapes cannot be
  forgotten by a caller that already knows which one it means. A caller that
  states hidden entries states them from the desktop file itself: `hidden`
  names ids whose `.desktop` file exists but whose own `[Desktop Entry]`
  group says the session does not show them (`Hidden`, `NoDisplay`, an
  excluding `OnlyShowIn`/`NotShowIn`), because `g_desktop_app_info_new()`
  returns `NULL` for a `Hidden=true` entry exactly like a missing file, so
  a single list would make *present but hidden* indistinguishable from
  *absent* at this boundary. An id in both lists is visible, because that
  is the answer `decide()` acted on;
* `canopy_launch_plan(label, enabled, supported, presence, out, id_out,
  id_cap, sentence_out, sentence_cap)` — the same decision, id and token, plus
  the sentence that refusal earns, from **one** presence sheet:
  `+<desktop-id>` for a shown entry and `-<desktop-id>` for a present-but-hidden
  one. This is the entry that cannot express the two-list hybrid: there is no
  second list to pass `NULL` to, and an id stated twice is a failure rather
  than a "visibility wins" answer. A sheet that names an id outside the label's
  row, or an answer that does not fit its buffer, is `-1`; nothing partial is
  returned;
* `canopy_launch_activation_plan(tile, facts, out, line_out, line_cap,
  sentence_out, sentence_cap, focus_log_out, focus_cap)` — one dock click
  resolved from **one** fact sheet: the intent, the token, the exact
  `CANOPY_DOCK_ACTIVATED` line, the refusal sentence, the companion
  `CANOPY_DOCK_FOCUS_*` line and the window it named. The sheet is `key=value`
  per line from a closed vocabulary; the four nullable facts the Python table
  takes are closed sets whose unknown member is spelled
  (`raise=unattempted`, `read_back=unobserved`, `launch=unattempted`,
  `preview=unobserved`), so there is no argument a caller can pass `NULL` for
  "I did not look". Presence is one value (`absent|hidden|visible`), so "not
  installed but hidden" has no spelling. A rejected sheet, or a rendered string
  that does not fit its buffer, is `-1` with every output cleared;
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
exported entry point runs its body under `catch_unwind` -
`canopy_launch_decide_with_hidden`, `canopy_launch_plan`,
`canopy_launch_activation_plan` and `canopy_launch_candidates` alike:

* the decision returns `-1` with `out = {-1, "invalid"}`, the same fail-closed
  shape bad input already used - never `0` and never a refusal that claims a
  fact about the machine;
* the plan does the same and clears the first byte of both the id and sentence
  buffers, so a panic after a partial success cannot be read as a complete
  answer;
* the activation entry does the same and clears the first byte of all three of
  its buffers, and resets the outcome struct to `{-1, -1, 0, 0, "invalid"}`, so
  neither half of a partial outcome survives;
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
