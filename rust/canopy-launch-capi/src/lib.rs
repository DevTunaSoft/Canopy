//! The `extern "C"` face of `canopy-launch`, and nothing else.
//!
//! The three modules below are included by path from `../canopy-launch/src/`,
//! so this crate holds no table, no decision order and no sentence of its own.
//! `canopy-launch` is `#![forbid(unsafe_code)]`; this crate is where the one
//! unavoidable `unsafe` boundary lives, and it is also where unwinding stops:
//! every exported entry point catches a panic and turns it into a refusal, so a
//! bug in the table cannot abort the shell.
#![allow(unsafe_code)]
// The exported signatures are fixed by include/canopy_launch.h; grouping the
// pointer/capacity pairs into a struct would change the C ABI, not the risk.
#![allow(clippy::too_many_arguments)]
#![deny(missing_docs)]

#[path = "../../canopy-launch/src/allowlist.rs"]
pub mod allowlist;

#[path = "../../canopy-launch/src/refusal.rs"]
pub mod refusal;

#[path = "../../canopy-launch/src/decide.rs"]
pub mod decide;

#[path = "../../canopy-launch/src/plan.rs"]
pub mod plan;

#[path = "../../canopy-launch/src/rank.rs"]
pub mod rank;

#[path = "../../canopy-launch/src/activation.rs"]
pub mod activation;

mod capi;

pub use capi::{
    canopy_launch_activation_plan, canopy_launch_candidates, canopy_launch_candidates_reads,
    canopy_launch_decide_with_hidden, canopy_launch_last_error, canopy_launch_plan,
    canopy_launch_rank, canopy_launch_rank_reads, CanopyActivationOutcome,
    CanopyLaunchRefusal,
};
