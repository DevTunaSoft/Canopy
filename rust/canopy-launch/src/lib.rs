//! A shadow of the Classic dock launch allowlist and its refusal sentences.
//! Not product code yet, and not a source of truth.
//!
//! This crate is the smallest honest slice of the question: *can the Classic
//! dock's launch allowlist and its refusal sentences live in Rust as the one
//! source?*
//!
//! **What this crate is today.** A shadow. The authoritative table is still
//! `prototype/classic/SystemAppLauncher.cpp` and the authoritative sentences are
//! still `prototype/classic/DockRefusalText.cpp`. The opt-in build reads the
//! table through the C face; no product caller consumes `decide()` or
//! `launch_plan()` yet. `tests/parity.rs`
//! parses those two C++ files and fails when this crate disagrees with them, so
//! the shadow cannot drift and cannot be mistaken for the original: it is
//! mechanically pinned *to* the original, not beside it.
//!
//! The point of writing it is not to have a Rust copy. It is to find out what a
//! migration would cost, by building the thing that would have to exist and then
//! measuring what it takes to make anything actually call it. That measurement is
//! in `README.md`; the short version is that there is no FFI boundary in this
//! repository at all, and creating one is the whole cost.
//!
//! Delete this crate, or promote it — do not leave it here.

#![forbid(unsafe_code)]
#![deny(missing_docs)]
#![deny(missing_debug_implementations)]

pub mod activation;
pub mod allowlist;
pub mod decide;
pub mod plan;
pub mod refusal;

pub use activation::{
    activation_plan, addressable_window, is_running, resolve_intent, surface, ActivationError,
    ActivationFacts, ActivationPlan, Backend, Cause, Intent, LaunchAttempt, PreviewState,
    PreviewVisibility, Raise, ReadBack, Resolution, Surface, Verification, WindowFact,
    ACTIVATION_TILES, MAX_FACT_LINES, MAX_FACT_LINE_BYTES, MAX_TILE_BYTES, MAX_WINDOW_ID,
};
pub use allowlist::{candidates, dock_tiles, CANDIDATE_IDS};
pub use decide::{decide, Availability, Decision, Presence};
pub use plan::{
    launch_plan, parse_presence, LaunchPlan, PlanError, PresenceKind, PresenceLine, MAX_ID_BYTES,
    MAX_LABEL_BYTES, MAX_PRESENCE_LINES,
};
pub use refusal::{focus_sentence, launch_sentence, token, FocusRefusal, Refusal};
