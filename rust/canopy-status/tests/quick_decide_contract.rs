//! Contract tests for the quick-controls decision table.
//!
//! The provider side (Python `QuickControlsState.decide`) is not a caller
//! here; these tests pin the Rust table against literal expectations
//! restated from `_decision()` in
//! `canopy_features/system/quick_controls_state.py` (:335-362), including
//! the unknown-domain/action clamp. The full-grid enumeration lives in
//! the `quick_decide` unit tests; this file pins the public re-exports.

use canopy_status::quick_decide::{self};
use canopy_status::{decide, DecisionReason, HostInterfaces};

#[test]
fn public_surface_is_the_module_surface() {
    let interfaces = HostInterfaces::default();
    let via_root = decide(&interfaces, &[], "power", "suspend");
    let via_module = quick_decide::decide(&interfaces, &[], "power", "suspend");
    assert_eq!(via_root, via_module);
    assert!(!via_root.allowed);
    assert_eq!(via_root.reason, DecisionReason::PrivilegedHostChange);
    assert_eq!(via_root.reason.as_str(), "privileged-host-change");
}

#[test]
fn unknown_inputs_clamp_fail_closed() {
    let interfaces = HostInterfaces {
        settings_bridge: true,
        network_control_bridge: true,
        audio_control_bridge: true,
    };
    let grants: &[(&str, &[&str])] = &[("network", &["toggle_wifi", "suspend"])];
    assert_eq!(
        decide(&interfaces, grants, "bluetooth", "toggle_wifi").reason,
        DecisionReason::InvalidDomain
    );
    assert_eq!(
        decide(&interfaces, grants, "network", "reboot").reason,
        DecisionReason::InvalidAction
    );
    assert_eq!(
        decide(&interfaces, grants, "bluetooth", "lock").reason,
        DecisionReason::InvalidDomain
    );
}

#[test]
fn settings_bridge_needs_no_grant() {
    let interfaces = HostInterfaces {
        settings_bridge: true,
        ..HostInterfaces::default()
    };
    for domain in ["network", "audio", "power", "session"] {
        let decision = decide(&interfaces, &[], domain, "open_settings");
        assert!(decision.allowed, "{domain} open_settings must be allowed");
        assert_eq!(decision.disclosure(), "Available");
    }
    let off = decide(&HostInterfaces::default(), &[], "network", "open_settings");
    assert_eq!(off.reason, DecisionReason::BridgeDisabled);
}
