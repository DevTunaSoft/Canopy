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
| `canopy_launch_plan` | `tests/RustLaunchProbe.cpp:69` only | called only by a probe | keep + reason (migration target; blocked, see below) |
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
| `decide` | `crate::decide::decide` in `canopy_launch_decide_with_hidden()`; `plan.rs` | reaches a probe only | keep with the plan entry |
| `launch_plan` | `canopy_launch_plan()` (`capi.rs`) | called only by a probe | keep + reason documented on the item |
| `parse_presence` | `launch_plan` | reached only from `launch_plan` | keep with the plan entry |
| `launch_sentence` | `LaunchPlan::sentence()` | reached only from the plan entry | keep with the plan entry |
| `token` | `LaunchPlan::token()` | reached only from the plan entry | keep with the plan entry |
| `dock_tiles` | `tests/parity.rs`, `tests/decision_matrix.rs` | called only by tests | keep + one-line comment: the tests' subject, not an API promise |
| `focus_sentence` | `tests/parity.rs`, `tests/decision_matrix.rs` | called only by tests | keep + one-line comment: a pinned mirror of `DockRefusalText.cpp`, delete with it |
| `resolve_intent` | **nothing** — not product, not test, not the C face | **called by nothing** | **deleted** |

`resolve_intent` was the one export with no caller of any kind: `fold()` reaches
`app_intent()` directly, so the public wrapper was a second, unused entrance to
the same gate.

## Why `canopy_launch_plan` is kept rather than wired

It is the intended owner of `SystemAppLauncher::refusalFor()`, and it cannot
take that job yet:

* `refusalFor()` (`SystemAppLauncher.cpp:360`) answers from two sources — the
  label's approved ids, and `capabilityCandidates()`, entries discovered through
  the MIME registry that are **not in the table row**.
* `parse_presence()` (`plan.rs:267`) rejects exactly those ids:
  `PlanError::IdOutsideRow`.

So the plan entry models a strictly smaller question than the product asks.
Wiring it today would either drop the capability fallback or require widening the
sheet — the work the crate's README already assigns to the fake-GIO subject PR.
Until then the probe is the only caller, and that is stated in the item's doc, in
`lib.rs`, and in the enforced allowlist.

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

### Launch refusal: still two copies

| Copy | Where | Status |
| --- | --- | --- |
| C++ (live) | `SystemAppLauncher::refusalFor()` + `DockRefusalText.cpp` | compiled into the ship, and the only copy that runs |
| Rust (shadow) | `plan.rs` / `canopy_launch_plan()` | no product caller; pinned to the C++ by `tests/parity.rs` |

This is a real double computation, not a mirror compiled out of the ship: the
C++ copy is what the shipped binary runs. It is **not** removed here — the Rust
copy cannot express the capability fallback (above), so removing the C++ copy
would be a behaviour change with no end-to-end witness, and this lane has no VM.
The unblocking PR is the fake-GIO subject one; until it lands, the state is
recorded here and enforced as `PROBE_ONLY` rather than left implied.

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
