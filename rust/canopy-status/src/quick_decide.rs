//! Quick-controls `decide()`: may this row offer its control, and why not.
//!
//! A faithful port of `QuickControlsState._decision` / `.decide`
//! (`canopy_features/system/quick_controls_state.py`, lines 335-362): a pure,
//! closed table over 4 domains x 5 actions. No I/O, no clock, no execution —
//! deciding is not executing, and the caller owns any action.
//!
//! Check order (exactly Python's): domain, then action, then the settings
//! bridge, then privileged actions, then the domain grant, then the
//! per-action bridge. Unknown domain/action inputs clamp to the empty
//! string first (Python `decide()`), so they land on `invalid-domain` /
//! `invalid-action` in that order — an unknown domain is reported even when
//! the action is unknown or privileged too.
//!
//! Scope boundary, stated explicitly: this answers Python's `decide()`
//! question only. The shipped click gate additionally requires a live
//! `actionBridge.request` — `canControl()` in
//! `prototype/classic/QuickControlsOverlay.qml` (:748) conjoins bridge
//! presence with the decision — and that conjunct stays caller-owned. A
//! caller that offers a control on `allowed` alone answers a different
//! question than the click asks. Adapter/view precedence (host state ->
//! context object -> controller -> probe -> fallback) is likewise not
//! policy and stays in QML.
//!
//! Notification render-join is out of scope here; per
//! `docs/notification-join-decision-20261211.md` (#1329) the host-side join
//! stays and is not folded into Rust in this wave.

use crate::model::DOMAINS;

/// The one non-privileged app-bridge action (Python `SETTINGS_ACTION`).
pub const SETTINGS_ACTION: &str = "open_settings";

/// Closed action vocabulary (Python `ACTIONS`).
pub const ACTIONS: [&str; 5] = [
    "open_settings",
    "toggle_wifi",
    "toggle_mute",
    "suspend",
    "lock",
];

/// Privileged actions (Python `_PRIVILEGED_ACTIONS`): no grant here can
/// authorize this module to perform them, so they are always refused.
pub const PRIVILEGED_ACTIONS: [&str; 2] = ["suspend", "lock"];

/// One direct control per domain, in `DOMAINS` order (Python
/// `DOMAIN_CONTROL`). The privileged ones are never executable here.
pub const DOMAIN_CONTROL: [(&str, &str); 4] = [
    ("network", "toggle_wifi"),
    ("audio", "toggle_mute"),
    ("power", "suspend"),
    ("session", "lock"),
];

/// Why a decision refused (or the `ok` token when it allowed).
///
/// Only the six tokens `Python _decision()` can emit. The remaining Python
/// `DISCLOSURES` keys belong to the observation/view layer, not to this
/// table.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DecisionReason {
    /// The action may be offered.
    Ok,
    /// No grant for this domain covers this action.
    NoHostInterface,
    /// The host control bridge for this action is disabled.
    BridgeDisabled,
    /// Suspend/lock change the host session; never performed here.
    PrivilegedHostChange,
    /// The domain is not in the closed vocabulary.
    InvalidDomain,
    /// The action is not in the closed vocabulary.
    InvalidAction,
}

impl DecisionReason {
    /// Stable reason token (Python `REASON_*` values).
    pub const fn as_str(self) -> &'static str {
        match self {
            DecisionReason::Ok => "ok",
            DecisionReason::NoHostInterface => "no-host-interface",
            DecisionReason::BridgeDisabled => "bridge-disabled",
            DecisionReason::PrivilegedHostChange => "privileged-host-change",
            DecisionReason::InvalidDomain => "invalid-domain",
            DecisionReason::InvalidAction => "invalid-action",
        }
    }

    /// Fixed, caller-independent disclosure (Python `DISCLOSURES`).
    /// Hostile caller strings can never reach the UI through here.
    pub const fn disclosure(self) -> &'static str {
        match self {
            DecisionReason::Ok => "Available",
            DecisionReason::NoHostInterface => "Unavailable — no host control interface",
            DecisionReason::BridgeDisabled => "Unavailable — host control bridge disabled",
            DecisionReason::PrivilegedHostChange => {
                "Unavailable — privileged host changes are not performed"
            }
            DecisionReason::InvalidDomain => "Unavailable — unknown control domain",
            DecisionReason::InvalidAction => "Unavailable — unknown control action",
        }
    }
}

/// Whether a presentation may offer an action, and why (Python `Decision`).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Decision {
    /// True only when the closed table allows the action.
    pub allowed: bool,
    /// Stable reason token; `Ok` iff `allowed`.
    pub reason: DecisionReason,
}

impl Decision {
    /// The fixed disclosure text for this decision's reason.
    pub const fn disclosure(self) -> &'static str {
        self.reason.disclosure()
    }

    const fn allowed_ok() -> Self {
        Decision {
            allowed: true,
            reason: DecisionReason::Ok,
        }
    }

    const fn denied(reason: DecisionReason) -> Self {
        Decision {
            allowed: false,
            reason,
        }
    }
}

/// Explicit, trusted host bridge flags. All default to unavailable
/// (Python `HostInterfaces`).
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct HostInterfaces {
    /// The existing GIO app bridge ("Settings" target), declared enabled
    /// by the host after `canLaunch("Settings")`; never guessed here.
    pub settings_bridge: bool,
    /// Host bridge behind the `toggle_wifi` action.
    pub network_control_bridge: bool,
    /// Host bridge behind the `toggle_mute` action.
    pub audio_control_bridge: bool,
}

/// Explicit per-domain action grants (Python `Grant`).
///
/// Caller-validated like Python's `Grant` + `QuickControlsState`: each
/// domain is in `DOMAINS`, each action is in `ACTIONS`, and there is at
/// most one entry per domain. Entries outside that contract simply never
/// match a valid domain/action pair; if a domain repeats, the last entry
/// wins (Python dict-assignment order).
pub type Grants<'a> = &'a [(&'a str, &'a [&'a str])];

/// Fail-closed decision for one domain/action pair; never executes.
///
/// Mirrors Python `decide()`: inputs outside the closed vocabulary clamp
/// to `""` and are then refused by `decision()` in domain-then-action
/// order.
pub fn decide(
    interfaces: &HostInterfaces,
    grants: Grants<'_>,
    domain: &str,
    action: &str,
) -> Decision {
    let domain = if DOMAINS.contains(&domain) {
        domain
    } else {
        ""
    };
    let action = if ACTIONS.contains(&action) {
        action
    } else {
        ""
    };
    decision(interfaces, grants, domain, action)
}

/// The closed table itself (Python `_decision()`), in Python's exact order:
/// domain -> action -> settings bridge -> privileged -> grant -> bridge.
fn decision(
    interfaces: &HostInterfaces,
    grants: Grants<'_>,
    domain: &str,
    action: &str,
) -> Decision {
    if !DOMAINS.contains(&domain) {
        return Decision::denied(DecisionReason::InvalidDomain);
    }
    if !ACTIONS.contains(&action) {
        return Decision::denied(DecisionReason::InvalidAction);
    }
    if action == SETTINGS_ACTION {
        // The settings bridge is the only non-privileged interface this
        // table can honestly offer for every domain; no grant is consulted.
        return if interfaces.settings_bridge {
            Decision::allowed_ok()
        } else {
            Decision::denied(DecisionReason::BridgeDisabled)
        };
    }
    if PRIVILEGED_ACTIONS.contains(&action) {
        // Suspend/lock change the host session. No grant here can
        // authorize this module to perform them.
        return Decision::denied(DecisionReason::PrivilegedHostChange);
    }
    if !is_granted(grants, domain, action) {
        return Decision::denied(DecisionReason::NoHostInterface);
    }
    let bridge_enabled = match action {
        "toggle_wifi" => interfaces.network_control_bridge,
        "toggle_mute" => interfaces.audio_control_bridge,
        // Unreachable for a valid action: settings and privileged were
        // handled above, leaving only the two bridged controls. Python
        // looks the bridge up in a map that has exactly these keys.
        _ => return Decision::denied(DecisionReason::NoHostInterface),
    };
    if bridge_enabled {
        Decision::allowed_ok()
    } else {
        Decision::denied(DecisionReason::BridgeDisabled)
    }
}

/// Is `action` granted for `domain`? Last entry for the domain wins.
fn is_granted(grants: Grants<'_>, domain: &str, action: &str) -> bool {
    grants
        .iter()
        .rev()
        .find(|(entry_domain, _)| *entry_domain == domain)
        .map(|(_, actions)| actions.contains(&action))
        .unwrap_or(false)
}

#[cfg(test)]
mod tests {
    use super::*;

    // Vocabulary spelled out literally in the tests, so a wrong constant
    // above cannot silently agree with itself.
    const T_DOMAINS: [&str; 6] = ["network", "audio", "power", "session", "bluetooth", ""];
    const T_ACTIONS: [&str; 7] = [
        "open_settings",
        "toggle_wifi",
        "toggle_mute",
        "suspend",
        "lock",
        "reboot",
        "",
    ];
    const T_VALID_DOMAINS: [&str; 4] = ["network", "audio", "power", "session"];
    const T_VALID_ACTIONS: [&str; 5] = [
        "open_settings",
        "toggle_wifi",
        "toggle_mute",
        "suspend",
        "lock",
    ];

    fn control_for(domain: &str) -> &'static str {
        match domain {
            "network" => "toggle_wifi",
            "audio" => "toggle_mute",
            "power" => "suspend",
            "session" => "lock",
            _ => "",
        }
    }

    /// Grant slice for one parity config, per queried domain.
    /// Configs: 0 none, 1 all actions everywhere, 2 control-only,
    /// 3 settings-only, 4 cross-domain grants.
    fn grants_for(config: u8, domain: &str) -> Vec<(&'static str, &'static [&'static str])> {
        match config {
            0 => Vec::new(),
            1 => T_VALID_DOMAINS
                .iter()
                .map(|d| (*d, &T_VALID_ACTIONS[..]))
                .collect(),
            2 => T_VALID_DOMAINS
                .iter()
                .map(|d| {
                    (*d, {
                        let c: &'static [&'static str] = Box::leak(Box::new([control_for(d)]));
                        c
                    })
                })
                .collect(),
            3 => T_VALID_DOMAINS
                .iter()
                .map(|d| (*d, &["open_settings"][..]))
                .collect(),
            _ => {
                let _ = domain;
                vec![
                    ("network", &["toggle_mute"][..]),
                    ("audio", &["toggle_wifi"][..]),
                    ("power", &["toggle_wifi", "toggle_mute"][..]),
                    ("session", &["open_settings", "suspend", "lock"][..]),
                ]
            }
        }
    }

    /// The spec restated as an oracle for the enumerated grid: Python's
    /// check order applied to literal vocabulary. The pinned rows below
    /// and the external parity probe guard against a shared misreading.
    fn expected(
        interfaces: &HostInterfaces,
        grants: &[(&str, &[&str])],
        domain: &str,
        action: &str,
    ) -> (bool, &'static str) {
        if !T_VALID_DOMAINS.contains(&domain) {
            return (false, "invalid-domain");
        }
        if !T_VALID_ACTIONS.contains(&action) {
            return (false, "invalid-action");
        }
        if action == "open_settings" {
            return if interfaces.settings_bridge {
                (true, "ok")
            } else {
                (false, "bridge-disabled")
            };
        }
        if action == "suspend" || action == "lock" {
            return (false, "privileged-host-change");
        }
        let granted = grants
            .iter()
            .rev()
            .find(|(d, _)| *d == domain)
            .map(|(_, actions)| actions.contains(&action))
            .unwrap_or(false);
        if !granted {
            return (false, "no-host-interface");
        }
        let bridge = match action {
            "toggle_wifi" => interfaces.network_control_bridge,
            "toggle_mute" => interfaces.audio_control_bridge,
            _ => false,
        };
        if bridge {
            (true, "ok")
        } else {
            (false, "bridge-disabled")
        }
    }

    #[test]
    fn full_grid_matches_the_closed_table() {
        let mut rows = 0usize;
        let mut allowed_rows = 0usize;
        for domain in T_DOMAINS {
            for action in T_ACTIONS {
                for settings_bridge in [false, true] {
                    for network_bridge in [false, true] {
                        for audio_bridge in [false, true] {
                            let interfaces = HostInterfaces {
                                settings_bridge,
                                network_control_bridge: network_bridge,
                                audio_control_bridge: audio_bridge,
                            };
                            for config in 0u8..5 {
                                // decide() clamps unknown inputs to ""
                                // before the table; mirror that here.
                                let safe_domain = if T_VALID_DOMAINS.contains(&domain) {
                                    domain
                                } else {
                                    ""
                                };
                                let safe_action = if T_VALID_ACTIONS.contains(&action) {
                                    action
                                } else {
                                    ""
                                };
                                let grants = grants_for(config, safe_domain);
                                let want = expected(&interfaces, &grants, safe_domain, safe_action);
                                let got = decide(&interfaces, &grants, domain, action);
                                assert_eq!(
                                    (got.allowed, got.reason.as_str()),
                                    want,
                                    "domain={domain:?} action={action:?} \
                                     bridges=({settings_bridge},{network_bridge},{audio_bridge}) \
                                     config={config}"
                                );
                                rows += 1;
                                if got.allowed {
                                    allowed_rows += 1;
                                }
                            }
                        }
                    }
                }
            }
        }
        assert_eq!(rows, 6 * 7 * 8 * 5);
        assert!(allowed_rows > 0, "the grid must contain allowed cells");
    }

    fn assert_decision(
        interfaces: &HostInterfaces,
        grants: Grants<'_>,
        domain: &str,
        action: &str,
        want: (bool, DecisionReason),
    ) {
        let got = decide(interfaces, grants, domain, action);
        assert_eq!(
            (got.allowed, got.reason),
            want,
            "decide({domain:?}, {action:?})"
        );
    }

    #[test]
    fn pinned_rows_from_the_python_suite() {
        use DecisionReason as R;
        let empty = HostInterfaces::default();
        // Empty state: network control has no grant; power/session
        // controls are privileged outright.
        assert_decision(
            &empty,
            &[],
            "network",
            "toggle_wifi",
            (false, R::NoHostInterface),
        );
        assert_decision(
            &empty,
            &[],
            "audio",
            "toggle_mute",
            (false, R::NoHostInterface),
        );
        assert_decision(
            &empty,
            &[],
            "power",
            "suspend",
            (false, R::PrivilegedHostChange),
        );
        assert_decision(
            &empty,
            &[],
            "session",
            "lock",
            (false, R::PrivilegedHostChange),
        );
        assert_decision(
            &empty,
            &[],
            "network",
            "open_settings",
            (false, R::BridgeDisabled),
        );

        // Settings bridge alone: open_settings allowed for every domain,
        // direct controls still denied.
        let settings_only = HostInterfaces {
            settings_bridge: true,
            ..HostInterfaces::default()
        };
        for domain in T_VALID_DOMAINS {
            assert_decision(&settings_only, &[], domain, "open_settings", (true, R::Ok));
        }
        assert_decision(
            &settings_only,
            &[],
            "network",
            "toggle_wifi",
            (false, R::NoHostInterface),
        );

        // Direct control needs the grant first, then its own bridge.
        let net_grant: &[(&str, &[&str])] = &[("network", &["toggle_wifi"])];
        assert_decision(
            &empty,
            net_grant,
            "network",
            "toggle_wifi",
            (false, R::BridgeDisabled),
        );
        let net_bridge = HostInterfaces {
            network_control_bridge: true,
            ..HostInterfaces::default()
        };
        assert_decision(
            &net_bridge,
            net_grant,
            "network",
            "toggle_wifi",
            (true, R::Ok),
        );
        assert_decision(
            &net_bridge,
            net_grant,
            "audio",
            "toggle_mute",
            (false, R::NoHostInterface),
        );
        let audio_grant: &[(&str, &[&str])] = &[("audio", &["toggle_mute"])];
        let audio_bridge = HostInterfaces {
            audio_control_bridge: true,
            ..HostInterfaces::default()
        };
        assert_decision(
            &audio_bridge,
            audio_grant,
            "audio",
            "toggle_mute",
            (true, R::Ok),
        );

        // Privileged actions are refused even with every bridge on and an
        // explicit grant for the action.
        let all_on = HostInterfaces {
            settings_bridge: true,
            network_control_bridge: true,
            audio_control_bridge: true,
        };
        assert_decision(
            &all_on,
            &[("power", &["suspend"])],
            "power",
            "suspend",
            (false, R::PrivilegedHostChange),
        );
        assert_decision(
            &all_on,
            &[("session", &["lock"])],
            "session",
            "lock",
            (false, R::PrivilegedHostChange),
        );
    }

    #[test]
    fn unknown_inputs_clamp_in_domain_then_action_order() {
        use DecisionReason as R;
        let all_on = HostInterfaces {
            settings_bridge: true,
            network_control_bridge: true,
            audio_control_bridge: true,
        };
        let grants: &[(&str, &[&str])] = &[("network", &T_VALID_ACTIONS[..])];
        assert_decision(
            &all_on,
            grants,
            "bluetooth",
            "toggle_wifi",
            (false, R::InvalidDomain),
        );
        assert_decision(
            &all_on,
            grants,
            "network",
            "reboot",
            (false, R::InvalidAction),
        );
        // Domain is checked before action — and before privileged.
        assert_decision(
            &all_on,
            grants,
            "bluetooth",
            "reboot",
            (false, R::InvalidDomain),
        );
        assert_decision(
            &all_on,
            grants,
            "bluetooth",
            "lock",
            (false, R::InvalidDomain),
        );
        assert_decision(
            &all_on,
            grants,
            "",
            "open_settings",
            (false, R::InvalidDomain),
        );
        assert_decision(&all_on, grants, "network", "", (false, R::InvalidAction));
        assert_decision(&all_on, grants, "", "", (false, R::InvalidDomain));
        // Case is not folded: the vocabulary is exact.
        assert_decision(
            &all_on,
            grants,
            "Network",
            "toggle_wifi",
            (false, R::InvalidDomain),
        );
        assert_decision(
            &all_on,
            grants,
            "network",
            "Toggle_Wifi",
            (false, R::InvalidAction),
        );
    }

    #[test]
    fn grants_are_domain_scoped_but_bridges_are_action_scoped() {
        use DecisionReason as R;
        // Python Grant accepts any valid action for any domain, and the
        // bridge follows the action, not the domain.
        let cross: &[(&str, &[&str])] =
            &[("network", &["toggle_mute"]), ("audio", &["toggle_wifi"])];
        let audio_bridge = HostInterfaces {
            audio_control_bridge: true,
            ..HostInterfaces::default()
        };
        assert_decision(
            &audio_bridge,
            cross,
            "network",
            "toggle_mute",
            (true, R::Ok),
        );
        assert_decision(
            &audio_bridge,
            cross,
            "network",
            "toggle_wifi",
            (false, R::NoHostInterface),
        );
        let net_bridge = HostInterfaces {
            network_control_bridge: true,
            ..HostInterfaces::default()
        };
        assert_decision(&net_bridge, cross, "audio", "toggle_wifi", (true, R::Ok));
        assert_decision(
            &empty_interfaces(),
            cross,
            "audio",
            "toggle_wifi",
            (false, R::BridgeDisabled),
        );
    }

    fn empty_interfaces() -> HostInterfaces {
        HostInterfaces::default()
    }

    #[test]
    fn reason_vocabulary_and_disclosures_are_exact() {
        let cases = [
            (DecisionReason::Ok, "ok", "Available"),
            (
                DecisionReason::NoHostInterface,
                "no-host-interface",
                "Unavailable — no host control interface",
            ),
            (
                DecisionReason::BridgeDisabled,
                "bridge-disabled",
                "Unavailable — host control bridge disabled",
            ),
            (
                DecisionReason::PrivilegedHostChange,
                "privileged-host-change",
                "Unavailable — privileged host changes are not performed",
            ),
            (
                DecisionReason::InvalidDomain,
                "invalid-domain",
                "Unavailable — unknown control domain",
            ),
            (
                DecisionReason::InvalidAction,
                "invalid-action",
                "Unavailable — unknown control action",
            ),
        ];
        for (reason, token, disclosure) in cases {
            assert_eq!(reason.as_str(), token);
            assert_eq!(reason.disclosure(), disclosure);
            assert_eq!(
                Decision {
                    allowed: false,
                    reason
                }
                .disclosure(),
                disclosure
            );
        }
    }

    #[test]
    fn domain_control_names_each_domains_direct_action() {
        assert_eq!(
            DOMAIN_CONTROL,
            [
                ("network", "toggle_wifi"),
                ("audio", "toggle_mute"),
                ("power", "suspend"),
                ("session", "lock"),
            ]
        );
        assert_eq!(SETTINGS_ACTION, "open_settings");
        assert_eq!(PRIVILEGED_ACTIONS, ["suspend", "lock"]);
    }
}
