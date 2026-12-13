//! Dependency-free ports of the focus-order and dock contracts.
//!
//! Every module here is a port of a contract that already exists and is
//! test-pinned in the Python tree, so the Rust answer must be the same answer,
//! not a re-interpretation of it:
//!
//! * [`focus_order`] ports `canopy_features/accessibility/focus_order_contract.py`.
//! * [`pinned_items`] ports `canopy_features/dock/dock_pinned_items.py`.
//! * [`running_indicators`] ports
//!   `canopy_features/dock/dock_running_indicators.py`.
//! * [`panel_model`] ports `canopy_features/notifications/panel_model.py`:
//!   the render join only (snapshot rows + stated store facts → panel rows).
//!   Persistence and the construction-time prune stay host-side; see the
//!   module docs.
//!
//! All four are pure: no I/O, no global state, no threads, no clock and no
//! randomness. All four are safe Rust; `unsafe` is forbidden crate-wide. None
//! of them can panic on any input a caller can construct: every value type is
//! validated before it exists and every fallible transition returns a typed
//! error (the panel join is total and has no fallible transition). A caller
//! that needs proof can run the corpora in `tests/no_panic_corpus.rs`.
//!
//! Where a port cannot be identical to Python, the module documentation says so
//! at the exact function and `rust/README.md` lists every named divergence.
//! The usual reason is a Python input the Rust type system cannot represent:
//! a non-`str` name, a non-`bool` flag, a `(view, index)` pair of the wrong
//! shape, or an unassigned Unicode code point whose general category `std`
//! does not know.

#![forbid(unsafe_code)]
#![deny(missing_docs)]
#![deny(missing_debug_implementations)]

pub mod focus_order;
pub mod panel_model;
pub mod pinned_items;
pub mod running_indicators;
