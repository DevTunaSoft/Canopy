# The launch-refusal decision has one owner — 2026-12-10

Base `5b8dc016`. Branch `fix/classic-launch-refusal-owner-20261210`.

The export audit named the last rule with two owners: the Classic dock's
launch-refusal decision was computed in C++ (`SystemAppLauncher::refusalFor()` +
`DockRefusalText`) and again in Rust (`plan.rs`), and the Rust entry could not
take the job because it modelled a strictly smaller question — `parse_presence()`
refused the ids `capabilityCandidates()` contributed, so wiring it would have
silently dropped the Calendar tile's fallback.

This lane closes that gap and then removes the C++ copy from the ship.

## What Rust owns now

* The refusal itself: `canopy_launch_plan()` decides from one sheet.
* The token: spelled once, in `refusal::token_c()`, as a NUL-terminated byte
  string; `token()` is the same bytes without the NUL. The C face's
  `code_and_token()` returns `(code, token_c(refusal))`, so the string a C caller
  branches on, the string the shell logs and the string the compiled-out fold is
  compared against cannot be three strings.
* The sentence: `LaunchPlan::sentence()`, so the card and the log read one
  answer.

The sheet has two line shapes:

    +<id>                                   a table row id the session resolved, shown
    -<id>                                   the same id, resolved and not shown
    @<+|-><mime>;<categories>;<out|row>;<id> an entry the registry offers, no row

A capability clause names the role MIME type the label declares (`text/calendar`
for Calendar), the categories the entry itself declares, whether GIO says this
session may show it, and whether the id has a row (`out` — always `out` in
practice, because a row id stated again is refused as a second fact about one
id).

## What C++ keeps, and why

| Kept | Reason |
| --- | --- |
| the candidate table in `candidatesFor()` | it is this image's knowledge — which vendor ids ship here. Rust reads it through `canopy_launch_candidates()` in an ON build and pins the literal in `tests/parity.rs`. |
| the capability table in `kCapabilityIntents[]` | same: which category names this kind of program in this image's registry. Pinned by `parity.rs` to the Rust table and to the mirror's copy. |
| `observeCapability()` / `sheetFor()` | they are GIO calls. Only this process can see which entries resolve and which are hidden. |
| `DockRefusalText.cpp` | the OFF build's renderer; the ON build's sentence is the plan's. Pinned to the Rust sentences by `parity.rs`. |
| `SystemAppLauncherRefusalMirror.cpp` | the old fold, compiled **only** where the Rust entry is absent. |

The asymmetry the old fold had is preserved rather than tidied: a *row* id that
resolves and is hidden answers `hidden` (presence the session excludes), while a
*hidden capability* entry is filtered before it counts, exactly as
`capabilityCandidates()` filtered it, and answers `not-installed`. That is the
answer the shipped dock gives today, and it is now stated in `decide.rs`, in the
mirror's header, and in a documented row of the probe.

## The evidence

### Membership: the mirror is not in the ship

`build.ninja` at this head compiles `SystemAppLauncherRefusalMirror.cpp.obj` into
`canopy-rust-launch-refusal-probe` (the comparison arm) and
`canopy-safe-uri-open-test` (which compiles `SystemAppLauncher.cpp` without
`CANOPY_RUST_LAUNCH` to test the OFF arm) — never into `canopy-classic-spike`.
The probe reads the CMake source lists itself and fails if the shipped target
names the mirror or the `if(NOT CANOPY_RUST_LAUNCH)` branch loses it.

### Parity: 14,205 sheets compared, four fields each

`canopy-rust-launch-refusal-probe` (see `refusal-probe.txt`) drives
`canopy::launch::refuse()` and the compiled-out `mirrorAnswer()` over

* every presence assignment of every table row — 3^7 = 2,187 for Browser down to
  3^2 = 9 for Calendar, 3,546 row worlds in total, each in both availability
  arms and both support arms (3,546 × 4 = 14,184);
* six capability worlds for every label that may resolve by capability, in the
  same four arms: a destination that declares the tile's category, one of the
  wrong kind, one that declares no category, one found under another MIME type,
  one the session hides, and the empty sheet (24);
* one sheet for a label the table does not name;

and requires identical code, token and chosen id in every one — 14,205 worlds
compared. The four worlds whose capability clause names a MIME type the tile
never asks for are not compared: the plan **refuses the sheet** rather than
reading round a clause it cannot use, and that refusal is the assertion for
them. Both counts are printed and the target fails on any disagreement, so a
loop that silently stopped enumerating is red.

The sentence is not part of the comparison, because the mirror folds the rule
and stops at the code while the boundary composes the rendering afterwards. It
is still asserted: an answer that produced a verdict must carry a non-empty
sentence, or a tile would have nothing to show.

The activation probe is untouched and still reports 19,512 worlds and 19,525
reads (`canopy-rust-launch-activation-probe`). The C face's own probe
(`canopy-rust-launch-probe`) grew five plan checks: a capability destination, the
wrong kind, a hidden capability entry, a clause that restates a row id (refused),
and a clause for a label with no capability (refused) — 30 checks.

### One owner, proved by moving one character

`flip-rust.txt`: one token in Rust's `not-installed` literal.

* `cargo test --locked` in `rust/canopy-launch` fails: 34 passed, 1 failed —
  `plan::tests::an_unsatisfied_capability_is_the_refusal_the_old_entry_answered`
  expects `not-installed` and reads `not_installed`.
* `canopy-rust-launch-refusal-probe`, rebuilt against the flip, fails with
  **13 disagreements** over 14,205 worlds, exit 1.

`flip-cpp.txt`: the compiled-out mirror's category test accepts every category.

* The same probe fails — **1 disagreement**, the capability entry that declares
  another category. That is the only world whose answer depends on the test, so
  it is also the arm that stops the comparison being decorative.
* Nothing in the product changes: the file is not in `canopy-classic-spike`'s
  source list, which is the membership assertion above.

### Build honesty

* The GIO arm of `SystemAppLauncher.cpp` cannot be compiled on this Windows host:
  `gio-unix-2.0` and `<gio/gdesktopappinfo.h>` are not installed. It was checked
  with `g++ -fsyntax-only -DCANOPY_HAVE_GIO` against a stub header that declares
  only the fifteen GIO symbols the file calls
  (`scratch`-local, not committed). That check found a real defect — two
  definitions of `desktopIdOf()` left by an earlier edit, invisible on Windows
  because both sat inside `#ifdef CANOPY_HAVE_GIO` — which is fixed here. It is
  a syntax and type check, not a run: the GIO path still needs the Linux gate.
* The OFF semantics are exercised on this host by `canopy-safe-uri-open-test` and
  `canopy-rust-launch-refusal-probe`, both of which compile
  `SystemAppLauncher.cpp` with the Rust entry absent.

## Suite budget

`git diff --stat` touches no Python test except three assertions that pinned the
deleted C++ fold (two in `tests/test_c100_dock_activation_actions.py`, one in
`tests/test_c100_window_observer.py`) and one refreshed source digest in
`tests/test_native_display_response.py`. Statement count, measured by parsing
both revisions: **+0**, and no test method was added or removed.
`tools/qa/suite_growth.py --base HEAD --limit 0` reports
`+0 statements, +0 test methods`.

## Commands

    cd rust/canopy-launch        && cargo test --locked && cargo clippy --all-targets --locked -- -D warnings && cargo fmt --check
    cd rust/canopy-launch-capi   && cargo test --locked && cargo clippy --all-targets --locked -- -D warnings && cargo fmt --check
    cd build/classic             && cmake --build . && ctest -R canopy-rust-launch --output-on-failure
    cd build/classic             && ctest -R "dock-refusal|safe-uri" --output-on-failure
    python -m unittest tests.test_c100_dock_activation_actions tests.test_c100_window_observer tests.test_native_display_response
    python tools/qa/suite_growth.py --base HEAD --limit 0
