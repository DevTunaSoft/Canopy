//! The Classic dock's launch table and its activation fold.
//!
//! # Who reads this crate
//!
//! Two entries are on the product path in the default (`CANOPY_RUST_LAUNCH=ON`)
//! build, and each has exactly one C++ caller:
//!
//! * [`candidates`] — through `canopy_launch_candidates()`, called by
//!   `SystemAppLauncher::candidatesFor()` (`prototype/classic/SystemAppLauncher.cpp`).
//!   The C++ literal beside it is not compiled into an ON build.
//! * [`activation_plan`] — through `canopy_launch_activation_plan()`, called by
//!   `canopy::dock::decide()` (`prototype/classic/DockActivation.cpp`), which
//!   `main.cpp` calls for every dock click. The C++ mirror is compiled only in
//!   an OFF build.
//!
//! Everything else here is a **validated shadow with no product caller yet**.
//! That is a stated state, not an accident: `tests/export_callers.rs` reads
//! `canopy_launch.h` and the product C++ and fails when an export has neither a
//! product caller nor a documented entry in its `PROBE_ONLY` list, so a new
//! export cannot arrive unclassified and a deleted caller cannot leave one
//! behind. Each entry in that list names the caller it is waiting for.
//!
//! The plan module ([`launch_plan`], C entry `canopy_launch_plan()`) is the
//! migration target for `SystemAppLauncher::refusalFor()`. It cannot take that
//! job today: `parse_presence` refuses an id outside the label's closed table
//! row ([`PlanError::IdOutsideRow`]), and the product's answer also admits
//! capability entries discovered through the MIME registry, which have no row.
//! The fake-GIO subject PR that widens the sheet to capability ids is its
//! caller; until then the probe is the only caller and the allowlist in
//! `tests/export_callers.rs` says so.
//!
//! The refusal renderers ([`launch_sentence`], [`focus_sentence`], [`token`])
//! are pinned sentence-for-sentence to `prototype/classic/DockRefusalText.cpp`
//! by `tests/parity.rs`; that file is the product's composer for the launch
//! path, so these are mirrors by construction rather than an independent truth.
//!
//! Deleting the C++ mirror is the last step, not a step this crate may take by
//! itself.

#![forbid(unsafe_code)]
#![deny(missing_docs)]
#![deny(missing_debug_implementations)]

pub mod activation;
pub mod allowlist;
pub mod decide;
pub mod plan;
pub mod refusal;

pub use activation::{
    activation_plan, addressable_window, is_running, surface, ActivationError, ActivationFacts,
    ActivationPlan, Backend, Cause, Intent, LaunchAttempt, PreviewState, PreviewVisibility, Raise,
    ReadBack, Resolution, Surface, Verification, WindowFact, ACTIVATION_TILES, MAX_FACT_LINES,
    MAX_FACT_LINE_BYTES, MAX_TILE_BYTES, MAX_WINDOW_ID,
};
pub use allowlist::{candidates, dock_tiles, CANDIDATE_IDS};
pub use decide::{decide, Availability, Decision, Presence};
pub use plan::{
    launch_plan, parse_presence, LaunchPlan, PlanError, PresenceKind, PresenceLine, MAX_ID_BYTES,
    MAX_LABEL_BYTES, MAX_PRESENCE_LINES,
};
pub use refusal::{focus_sentence, launch_sentence, token, FocusRefusal, Refusal};
