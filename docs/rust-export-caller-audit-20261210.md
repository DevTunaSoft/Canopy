# Rust export caller audit — 2026-12-10

Base: `f53762eb` (`integration/canopy-plasma6-20261127`).

Every `pub fn` / `pub extern "C"` reachable from
`rust/canopy-launch-capi/include/canopy_launch.h` and every public module item
of `rust/canopy-launch` and `rust/canopy-launch-capi`, with the caller the
audit found. "Product" means a `.cpp`/`.h` under `prototype/classic/` that is
compiled into `canopy-classic-spike`; tests and probes do not count.

The classification is now enforced: `rust/canopy-launch/tests/export_callers.rs`
reads the header and the shipped C++ and fails when an export is unclassified,
when a `PRODUCT` entry loses its caller, or when the allowlist names an entry the
header no longer declares.

## C ABI — `canopy_launch.h`

| Symbol | Caller | Verdict | Action |
| --- | --- | --- | --- |
| `canopy_launch_candidates` | `SystemAppLauncher.cpp:191` (`candidatesFor()`) | called by product | keep |
| `canopy_launch_activation_plan` | `DockActivation.cpp:219` (`canopy::dock::decide()`) ← `main.cpp:989,1026` | called by product | keep |
| `canopy_launch_last_error` | `DockActivation.cpp:255` (`lastError()`) ← `main.cpp:927` | called by product | keep |
| `canopy_launch_activation_reads` | `DockActivation.cpp:250` (`decisions()`) | called by product, but only to serve the probe | keep; the shim is stated as probe-serving in `tests/export_callers.rs` |
| `canopy_launch_decide_with_hidden` | `tests/RustLaunchProbe.cpp:35` only | called only by a probe | keep + reason (superseded as a product shape by the plan entry; same unblock) |
| `canopy_launch_plan` | `DockLaunchRefusal.cpp:88` (`canopy::launch::refuse()`), called by `SystemAppLauncher::refusalFor()` / `tileOffered()` / `launch()` / `launchUri()` / `refusalSentence()` | **called by product; the launch-refusal decision's one owner** | keep; see "one owner" below |
| `canopy_launch_candidates_reads` | `tests/RustLaunchTableProbe.cpp:62` only | called only by a probe, by design | keep + reason (observability proof) |
| `canopy_launch_decide` | `tests/RustLaunchProbe.cpp:35` only | **called by nothing else; fully subsumed** | **deleted** — `canopy_launch_decide_with_hidden(…, NULL, …)` is the same call |

## Rust public items — `canopy-launch`

| Symbol | Caller | Verdict | Action |
| --- | --- | --- | --- |
| `activation_plan` | `canopy_launch_activation_plan()` (`capi.rs`) | called by product through the C face | keep |
| `candidates` | `canopy_launch_candidates()` (`capi.rs`) | called by product through the C face | keep |
| `surface` | `ActivationFacts::parse`, `fold` (in-crate); `tests/activation_parity.rs` | in-crate + one test | keep (the fold applies it; the parity test needs it to derive tile→surface) |
| `is_running` | `app_intent`, `fold` (in-crate) | in-crate | keep |
| `addressable_window` | `focus_outcome` (in-crate) | in-crate | keep |
| `decide` | `crate::decide::decide` in `canopy_launch_decide_with_hidden()`; `plan.rs` | one probe + in-crate | keep with the plan entry |
| `launch_plan` | `canopy_launch_plan()` (`capi.rs`) | called by product through the C face | keep |
| `parse_sheet` | `launch_plan` | reached only from `launch_plan` | keep with the plan entry |
| `capability`, `CAPABILITIES`, `Capability` | `decide.rs`, `parse_sheet`, `tests/parity.rs` | in-crate + one parity test | keep: the closed capability vocabulary the sheet is parsed against |
| `launch_sentence` | `LaunchPlan::sentence()` | reached only from the plan entry | keep with the plan entry |
| `token` | `LaunchPlan::token()` | reached only from the plan entry | keep with the plan entry |
| `dock_tiles` | `tests/parity.rs`, `tests/decision_matrix.rs` | called only by tests | keep + one-line comment: the tests' subject, not an API promise |
| `focus_sentence` | `tests/parity.rs`, `tests/decision_matrix.rs` | called only by tests | keep + one-line comment: a pinned mirror of `DockRefusalText.cpp`, delete with it |
| `resolve_intent` | **nothing** — not product, not test, not the C face | **called by nothing** | **deleted** |

`resolve_intent` was the one export with no caller of any kind: `fold()` reaches
`app_intent()` directly, so the public wrapper was a second, unused entrance to
the same gate.

## What closed the blocker: the capability channel

The blocker was that `canopy_launch_plan` modelled a strictly smaller question
than `refusalFor()` asked. `refusalFor()` answers from two sources — the label's
approved ids, and `capabilityCandidates()`, entries discovered through the MIME
registry that are **not in the table row** (the Calendar case) — and
`parse_presence()` rejected exactly those ids as `PlanError::IdOutsideRow`.

The sheet now has a second line shape for them. A capability clause is

    @<+|-><mime>;<categories>;<out|row>;<id>

where the marker is the session's visibility for that entry and the categories
are the ones the entry itself declares. `parse_sheet()` checks the MIME against
the label's one declared capability (`allowlist::capability()`), refuses a clause
whose id *is* in the row (the row channel already states it, and one id may be
stated once), and hands both channels to `decide_with_capabilities()`. The fold
is unchanged in shape: row ids in table order first, then capability entries in
sheet order, hidden-and-row is `HiddenEntry`, hidden-and-capability is filtered
exactly as `capabilityCandidates()` filtered it (see below), and first destination
wins.

That asymmetry is deliberate and now written down in `decide.rs` and in the OFF
build's mirror: a hidden **row** id is presence the session excludes, while a
hidden **capability** entry never reached the old fold at all, because the gatherer
dropped it. Preserving the old answer mattered more than making the two channels
symmetric, and a future change to that is a decision with a test, not a tidy-up.

## The launch-refusal decision now has one owner

| Copy | Where | Status |
| --- | --- | --- |
| Rust (live) | `plan.rs` / `canopy_launch_plan()` ← `DockLaunchRefusal.cpp` (`canopy::launch::refuse()`) ← `SystemAppLauncher::refusalFor()`/`tileOffered()`/`launch()`/`launchUri()`/`refusalSentence()` | compiled into the ship, and the only copy that decides |
| C++ (compiled out) | `SystemAppLauncherRefusalMirror.cpp` | added to `canopy-classic-spike` **only** under `if(NOT CANOPY_RUST_LAUNCH)`, and compiled into `canopy-rust-launch-refusal-probe` so the comparison exists |

`SystemAppLauncher.cpp` no longer decides anything: it gathers the row ids it can
resolve and the registry's entries for the tile's kind into one sheet, and asks.
The probe proves it over 14,205 sheets — every presence assignment of every table
row × both availability arms × both support arms, every capability world a label
with an intent can be handed, and one unapproved label — comparing code, token
and chosen id (the sentence is composed after the fold, so it is asserted
non-empty rather than compared), and it scans the shipped
source for the two properties that make this an ownership swap: the four refusal
bodies contain no token or sentence literal, and the shipped target's source list
does not name the mirror.

Both oracles that already existed keep their counts: the activation probe still
reports 19,512 worlds and 19,525 reads through `canopy_launch_activation_plan`,
and `tests/parity.rs` still parses every table, sentence and token. The launch
refusal's own new oracle is `canopy-rust-launch-refusal-probe` at 14,205 worlds,
plus the capability-shaped cases added to the C face's probe and to the crate's
presence guarantees. Nothing was removed to make room, and no Python test was
added: three assertions in two Python modules that pinned the deleted C++ fold
were rewritten to pin the new boundary, for **+0 counted statements**.

## C++ / Rust double computation

Named, per the audit rule. One is a legitimate mirror, one is a defect that this
lane reports rather than fixes.

### Activation: one owner, verified

`canopy::dock::decide()` (`DockActivation.cpp`) delegates to
`canopy_launch_activation_plan()` when `CANOPY_RUST_LAUNCH` is defined.
`DockActivationMirror.cpp` is compiled **only** when the option is OFF.

Verified by configuring the classic tree at this head and reading its
`build.ninja`: the `canopy-classic-spike` link rule contains
`DockActivation.cpp.obj` and **no** `DockActivationMirror.cpp.obj`; the only
target that compiles the mirror is `canopy-rust-launch-activation-probe`. The
#1305 claim holds.

### Launch refusal: one owner, verified

`SystemAppLauncher::refusalFor()`, `tileOffered()`, `launch()`, `launchUri()` and
`refusalSentence()` all call `canopy::launch::refuse()` (`DockLaunchRefusal.cpp`),
which calls `canopy_launch_plan()`. The old C++ fold survives as
`SystemAppLauncherRefusalMirror.cpp`, added to `canopy-classic-spike` **only**
inside `if(NOT CANOPY_RUST_LAUNCH)`, and compiled into
`canopy-rust-launch-refusal-probe` so the comparison still exists.

Verified three ways, none of which restates the rule:

* `canopy-rust-launch-refusal-probe` drives `refuse()` and `mirrorAnswer()` over
  14,205 sheets and requires identical code, token and chosen id, and a
  non-empty sentence from every answer the plan produced;
* it also reads `SystemAppLauncher.cpp` and fails if any of the four refusal
  bodies names a token or a sentence, or stops calling the plan, and reads the
  CMake source lists and fails if the mirror escapes the OFF branch;
* `tests/export_callers.rs` fails if `canopy_launch_plan` loses its product
  caller or if the header declares an unclassified export.

The `#1305`-style requirement is satisfied in the same way it was for activation:
the mirror is not in the shipped target's source list, and the probe that
compiles it is a different target.

### Dock click tokens: still composed in `main.cpp`

`main.cpp` still hand-composes the `CANOPY_DOCK_ACTIVATED` line for the LAUNCH /
PREVIEW / PANEL arms through `logDockActivated()` (`main.cpp:401`), with literal
tokens (`"launched"`, `"refused:unavailable"`, `"refused:hidden"`,
`"refused:no_grant"`, `"preview"`, `"panel"`). Only the FOCUS family and the
running-tile refusal go through `dock::decide()`. Some of those literals are
adapter-only causes the fold does not model (`no_terminal`, `no_target`,
`no_trash_location`, `no_files_view`, `files_view_rejected`, `no_preview`); the
rest duplicate fold tokens. Routing them needs the click-path end-to-end
witness, which this lane does not own. Reported, not changed.
