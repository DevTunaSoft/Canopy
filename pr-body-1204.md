Makes `CANOPY_RUST_LAUNCH=ON` mean what it says: the shipped launcher reads the
Rust table, and the option OFF build is the build it was.

Head: `576b9e5c2bc13c31426683f7ab39c0f78afa66d7` — the
`integration/canopy-plasma6-20261127` tip merged twice with no conflicts, so the
branch is `MERGEABLE` against the base.

## What changed

- `rust/canopy-launch-capi` gains `canopy_launch_candidates(label, out, out_cap)`:
  the table row for one label, `\n`-separated, in launch order. `-1` means "no
  answer" (null pointer, non-UTF-8, row did not fit, or a panic caught at the C
  boundary) and never "no ids"; on `-1` the first byte is NUL, so a caller that
  ignores the return value sees no ids rather than half a row.
- It also gains `canopy_launch_candidates_reads()`, a per-thread count of table
  reads. It changes no answer; it exists so the ON build can be shown to have
  asked Rust instead of being assumed to.
- `SystemAppLauncher::candidatesFor()` gets one `#ifdef CANOPY_RUST_LAUNCH`
  branch that calls the C face and fails closed (empty list -> refusal) on `-1`
  or on a count mismatch. The C++ literal is the `#else` branch and is **not
  compiled** in the ON build; it is not a runtime fallback.
- CMake: inside the existing `if(CANOPY_RUST_LAUNCH)` block, the classic target
  gets `CANOPY_RUST_LAUNCH=1` and links `canopy_rust_launch`. Outside the block,
  nothing exists - no define, no link line, no cargo, no archive.
- The decision order, the GIO lookup and the refusal sentences stay in
  C++/`decide()`, so the option cannot change what a refusal means.
- `candidatesFor()` moves to the public section so the probe can ask the shipped
  launcher rather than a copy of it.

## Parity: the two tables are one table

`tests/test_rust_launch_table_parity.py` parses `SystemAppLauncher.cpp` and
`allowlist.rs` with its own regexes - not a shared parser - and compares per
label and in order: every C++ id in Rust, every Rust row in C++, equal length
and order. Today the two files carry 8 labels and 35 ids each and compare equal.
The module also refuses to pass if either parser saw fewer id literals than its
file contains, so a parser bug cannot vouch for itself.

`rust/canopy-launch/tests/parity.rs` is the same claim on the Rust side,
executed: it reads the C++ source at test time and asserts
`CANDIDATE_IDS` equals it, so adding an app to the C++ file and forgetting the
crate is a red test rather than a silent divergence.

Executed here: `python -m unittest tests.test_rust_launch_table_parity
tests.test_c100_rust_launch_optin` -> 8 tests passed. `cargo test` in
`rust/canopy-launch` -> 15 tests passed, 5 of them in `parity.rs`.

**What parity does not prove.** Two identical tables agree whether the launcher
read Rust or its own literal. A dump comparison is evidence of agreement, not of
provenance; before this change the probe could only show agreement.

## Opt-in: how "the Rust path was taken" is observable

The probe reads `canopy_launch_candidates_reads()` before and after every
`SystemAppLauncher::candidatesFor()` call and fails unless it advanced by
exactly one; it prints `rust table reads: 9 (wanted 9)` (eight tiles plus the
`Trash` refusal). The counter is compiled into the Rust archive, so a C++
literal answering on its own cannot move it. With the option OFF the check is
`#ifdef`'d out and the dump is the literal's, which is what keeps the two dumps
a fair comparison instead of one side grading itself.

The mechanism is executed, not just declared: a scratch C witness (no Qt)
linked against the release `libcanopy_launch_capi.a` called the C face for the
eight labels plus `Trash` and asserted the same +1 rule - 8 rows, 9 of 9 calls
moved the counter, `Browser` -> 7 ids starting `firefox.desktop`, `Trash` -> 0.

`tests/test_rust_launch_table_parity.py` pins the mechanism as a source
contract: the counter must bracket the launcher call, and it must be the
function the crate exports. That is a contract, not a run.

## Compiled vs skipped on this host

| module | result |
| --- | --- |
| `rust/canopy-launch` | built, `cargo test` 15 passed |
| `rust/canopy-launch-capi` | built, `cargo test` 15 passed; release staticlib built |
| `prototype/classic` Qt app + `canopy-rust-launch-table-probe` | **SKIPPED** - no Qt toolchain here (`qmake6` absent; `find_package(Qt6)` cannot configure). Neither the app link nor the probe was compile-checked |
| `tests/test_rust_launch_table_parity.py`, `tests/test_c100_rust_launch_optin.py` | 8 passed |
| dependent Python modules (allowlist mirror, window tokens, launcher argv, fake-GIO gate, refusal audit, conflict markers) | 111 passed |
| `tests.test_cmake_target_membership`, `tests.test_classic_window_activation_host` | 17 passed |
| fake-GIO fixture | source digests refreshed and matching; the fixture itself was **not** re-run here (Linux-only) |

## Suite budget

Measured at this head with `collect_suite_cost`: **95,828 code lines /
10,629 methods** against the ceiling 95,884 / 10,630 - 56 lines and 1 method of
slack. The base measured 95,716 / 10,624 before the last merge; no baseline was
raised. Three redundant test methods were folded into neighbours (assertions
kept, only the method count changed) rather than lifting the cap.

## Mergeability

`MERGEABLE` against `integration/canopy-plasma6-20261127`, base merged twice.
Not a draft. No `.github/` change, no `DockTile.qml` change, and the option
stays OFF by default, so the default configure is unchanged.

## Removal plan for the C++ table (measured, not done here)

The literal stays in this PR. Measured at this tip:

- `SystemAppLauncher.cpp` table: **76 lines** (lines 56-131), **80 lines**
  including the `// Exact dock labels only` marker and the `#endif` that closes
  the OFF branch. The frozen `candidatesFor()` shell and the decision stay.
- Mirror surface that exists only to restate that table: **289 lines** -
  `canopy_features/system/launch_allowlist.py` (240, a parser of the C++ file)
  plus `main.cpp`'s compiled `kClassTokens` (28) and `kExecutableTokens` (21).
  The five derivation modules (`SETTINGS_CANDIDATES`, `TERMINAL_DESKTOP_IDS`,
  `DEFAULT_OWNER_TILES`, `APPROVED_DOCK_NAMES`, `APP_CLASSES`/`APP_EXECUTABLES`)
  are one-liners over the table and are re-pointed, not deleted.
- Order: a new fake-GIO subject first. The current fixture proves launches from
  the C++ source it pins; after deletion there is no C++ source to pin, so the
  subject must be an ON-built binary driven against the fake-GIO shim, with its
  own digest of the Rust table and a run at the tip. Only then can the literal
  and the parser go.

## Risk

Option stays OFF by default; no `.github/` change; `DockTile.qml` untouched.
`candidatesFor()` visibility changed but its body and semantics did not.
The OFF-vs-ON byte identity of the app binary was recorded at an earlier head
and is **not** reproduced here, because this host has no Qt toolchain; treat CI
with the option ON as the first full check of that claim.
