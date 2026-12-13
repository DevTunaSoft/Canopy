//! The purity claim, checked against the crate's own source.
//!
//! A port that quietly grows an `fs::read`, a `SystemTime` or a `panic!` would
//! still pass the behaviour tests, so the source is scanned here as well. This
//! is the Rust counterpart of the Python tree's `HygieneTests` / `PurityTests`,
//! which assert that the reference imports nothing but `dataclasses`.

const LIB: &str = include_str!("../src/lib.rs");
const FOCUS: &str = include_str!("../src/focus_order.rs");
const PINS: &str = include_str!("../src/pinned_items.rs");
const INDICATORS: &str = include_str!("../src/running_indicators.rs");
const PANEL: &str = include_str!("../src/panel_model.rs");

#[test]
fn the_crate_is_std_only() {
    // The manifest is the supply-chain contract: an empty `[dependencies]`.
    const MANIFEST: &str = include_str!("../Cargo.toml");
    let dependencies = MANIFEST
        .split("[dependencies]")
        .nth(1)
        .expect("the manifest has a [dependencies] section");
    assert!(
        dependencies.trim().is_empty(),
        "canopy-contracts must have no dependencies: {dependencies:?}"
    );
}

#[test]
fn no_module_reaches_for_io_time_or_threads() {
    for (name, source) in [
        ("focus_order", FOCUS),
        ("pinned_items", PINS),
        ("running_indicators", INDICATORS),
        ("panel_model", PANEL),
    ] {
        for token in [
            "std::fs",
            "std::net",
            "std::process",
            "std::time",
            "std::thread",
            "std::env",
            "SystemTime",
            "Instant",
            "thread::spawn",
            "File::",
            "TcpStream",
            "rand::",
        ] {
            assert!(
                !source.contains(token),
                "{name} must stay pure, found {token:?}"
            );
        }
    }
}

#[test]
fn no_module_has_a_panic_path() {
    for (name, source) in [
        ("focus_order", FOCUS),
        ("pinned_items", PINS),
        ("running_indicators", INDICATORS),
        ("panel_model", PANEL),
    ] {
        for token in [
            "panic!",
            ".unwrap()",
            ".expect(",
            "unreachable!",
            "todo!",
            "unsafe {",
        ] {
            assert!(
                !source.contains(token),
                "{name} must not be able to panic, found {token:?}"
            );
        }
    }
}

#[test]
fn unsafe_is_forbidden_at_the_crate_root() {
    assert!(LIB.contains("#![forbid(unsafe_code)]"));
    assert!(LIB.contains("#![deny(missing_docs)]"));
    assert!(LIB.contains("#![deny(missing_debug_implementations)]"));
}

#[test]
fn every_module_names_its_python_source() {
    assert!(FOCUS.contains("canopy_features/accessibility/focus_order_contract.py"));
    assert!(PINS.contains("canopy_features/dock/dock_pinned_items.py"));
    assert!(INDICATORS.contains("canopy_features/dock/dock_running_indicators.py"));
    assert!(PANEL.contains("canopy_features/notifications/panel_model.py"));
}
