//! The Classic dock's launch table and its activation fold.
//!
//! # Who reads this crate
//!
//! Three entries are on the product path in the default
//! (`CANOPY_RUST_LAUNCH=ON`) build, and each has exactly one C++ caller:
//!
//! * [`candidates`] — through `canopy_launch_candidates()`, called by
//!   `SystemAppLauncher::candidatesFor()` (`prototype/classic/SystemAppLauncher.cpp`).
//!   The C++ literal beside it is not compiled into an ON build.
//! * [`launch_plan`] — through `canopy_launch_plan()`, called by
//!   `canopy::launch::refuse()` (`prototype/classic/DockLaunchRefusal.cpp`),
//!   which `SystemAppLauncher::refusalFor()` calls for every refusal the dock
//!   asks about. The C++ fold is compiled only in an OFF build, and only into
//!   the probe that compares the two (`SystemAppLauncherRefusalMirror.cpp`).
//! * [`activation_plan`] — through `canopy_launch_activation_plan()`, called by
//!   `canopy::dock::decide()` (`prototype/classic/DockActivation.cpp`), which
//!   `main.cpp` calls for every dock click. The C++ mirror is compiled only in
//!   an OFF build.
//!
//! Everything else here is either reached from one of those three entries or a
//! **validated shadow with no product caller yet**.
//! That is a stated state, not an accident: `tests/export_callers.rs` reads
//! `canopy_launch.h` and the product C++ and fails when an export has neither a
//! product caller nor a documented entry in its `PROBE_ONLY` list, so a new
//! export cannot arrive unclassified and a deleted caller cannot leave one
//! behind. Each entry in that list names the caller it is waiting for.
//!
//! The plan module ([`launch_plan`], C entry `canopy_launch_plan()`) models the
//! whole question `SystemAppLauncher::refusalFor()` asks: one sheet carries the
//! label's closed row and the entries the desktop registry offers for the tile's
//! kind ([`crate::plan::CapabilityFact`]), so the capability fallback that makes
//! the Calendar tile work is part of the answer rather than a second owner
//! beside it.
//!
//! The refusal renderers ([`launch_sentence`], [`focus_sentence`], [`token`])
//! are pinned sentence-for-sentence to `prototype/classic/DockRefusalText.cpp`
//! by `tests/parity.rs`. The launch family is now read from this crate on the
//! product path, so that file is the OFF build's renderer for it; the intent
//! gate's family is still composed there and this crate mirrors it.

#![forbid(unsafe_code)]
#![deny(missing_docs)]
#![deny(missing_debug_implementations)]

pub mod activation;
pub mod allowlist;
pub mod decide;
pub mod plan;
/// Launcher search ranking: a validated shadow with no product caller yet.
///
/// [`rank`](crate::rank::rank) reproduces the shipped overlay's browse/
/// search tiers (`LauncherOverlay.qml` `filteredApps`); the host bridge
/// that would consume it does not expose ranking today, so the overlay
/// still computes the order itself. Module docs live in `rank.rs`.
pub mod rank;
pub mod refusal;

pub use activation::{
    activation_plan, addressable_window, is_running, surface, ActivationError, ActivationFacts,
    ActivationPlan, Backend, Cause, Intent, LaunchAttempt, PreviewState, PreviewVisibility, Raise,
    ReadBack, Resolution, Surface, Verification, WindowFact, ACTIVATION_TILES, MAX_FACT_LINES,
    MAX_FACT_LINE_BYTES, MAX_TILE_BYTES, MAX_WINDOW_ID,
};
pub use allowlist::{candidates, capability, dock_tiles, Capability, CANDIDATE_IDS, CAPABILITIES};
pub use decide::{
    decide, decide_with_capabilities, Availability, CapabilityFact, Decision, Presence,
};
pub use plan::{
    launch_plan, parse_sheet, LaunchPlan, PlanError, PresenceKind, PresenceLine, Sheet,
    MAX_CAPABILITY_FIELD_BYTES, MAX_ID_BYTES, MAX_LABEL_BYTES, MAX_PRESENCE_LINES,
};
pub use rank::{match_tier, rank, Tier, MAX_NAME_CHARS, MAX_QUERY_CHARS};
pub use refusal::{focus_sentence, launch_sentence, token, token_c, FocusRefusal, Refusal};
