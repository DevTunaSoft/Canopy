# Tautology repairs, batch 2 — 2026-12-04

Second and final pass over [`tools/qa/unfalsifiable_helpers.py`](../../tools/qa/unfalsifiable_helpers.py).
Base: `test/tautology-repairs-20261204` @ `95b3c366` (PR #1076), which repaired
ten findings and left **24 tautologies in 23 files**. This change repairs the
remaining 24. Test-only; no product file is edited.

## Selection

The base scanner output is the selection: every remaining `tautology` finding,
one assertion each. No finding was skipped and no `self-referential` finding
remained at the base.

```bash
python tools/qa/unfalsifiable_helpers.py tests
# base: tautology=24, self-referential=0, legitimate=1
```

## Repairs

Each row replaces a self-comparison with the literal the contract specifies.
"Can now catch" names the product value whose mutation was demonstrated to turn
the test RED (throw-away controls, not committed). **None of the 24 exposed a
wrong product value**: on `95b3c366` every observed value equals its literal,
so all 24 were inert, exactly as a tautology is expected to be. The value they
carried was protection against future drift, not a present defect.

| # | Site | Test | Was | Now compares against | Mutation that turns it RED |
| --- | --- | --- | --- | --- | --- |
| 1 | `tests/test_c100_mint_guest_acceptance_summary.py:216` | `test_composition_is_deterministic` | `compose(all_pass())` vs itself | Full literal summary: `status AUTOMATED_GATES_PASS`, 5 passed gates in order, empty failed/skipped/missing, `guest_execution COMMAND_RESULT_RECEIVED`, the four `remaining_acceptance_gates`, and both negative acceptance tokens | prepend a char to the gate status token |
| 2 | `tests/test_c100_perf_snapshot_digest_verify.py:95` | `test_deterministic_bytes` | `verify_json(text).as_dict()` vs itself (serialized) | Literal report `{status: MATCH, schema: 1}` plus all five negative approval keys `False` | make a matching pin report `MISMATCH` |
| 3 | `tests/test_c100_performance_launch_latency.py:111` | `test_empty_and_all_excluded_are_null_and_deterministic` | `summarize(all_bad)` vs itself | Full literal summary: both kinds `count 0` / null statistics, `sample_count 2`, `included_count 0`, `excluded_count 2`, both exclusion records (`backward_clock_jump`, `missing_timestamp`) and both `no_*_samples` warnings | change `SCHEMA` |
| 4 | `tests/test_c100_pr_dependency_gate.py:155` | `test_deterministic_bytes` | `evaluate(snap)` vs itself (serialized) | Full literal report: `MERGE_ORDER_COMPUTED`, `pr_count 2`/`held 1`/`ready 1`, `held_pr_numbers (377,)`, `merge_order (375,)`, `hold_reasons (DEPENDENCY_HOLD,)`, all six negative claims | change the status token |
| 5 | `tests/test_c100_quick_controls_host_status.py:665` | `test_snapshot_is_frozen_bounded_and_deterministic` | `first.to_json_bytes()` vs itself | Exact 654-byte JSON literal: schema, all four domains, the `PCH` card, `wlan0` route, `BAT0 87% discharging`, and the bounded notes | change the provider `SCHEMA` token |
| 6 | `tests/test_c100_windows_switcher_state.py:114` | `test_same_operations_produce_same_snapshots` | `run()` vs `run()` | Literal six-step `(active, current, selected, order)` sequence across `begin,next,next,previous,confirm` | make `_step` advance two windows |
| 7 | `tests/test_config_schema_migration.py:236` | `test_migration_plan_is_bounded_and_deterministic` | `migration_plan(0)` vs itself | Literal `("flat_preferences_to_v1",)` (and the existing literal `()` for version 1) | rename the registered step |
| 8 | `tests/test_pe082_screen_reader_metadata_completeness.py:100` | `test_validation_is_pure` | `first` vs a second `validate_metadata(elements)` | Literal `[("elements[1]", "missing-label")]` (element 0 is explicitly ignored) | change `MISSING_LABEL` |
| 9 | `tests/test_stale_base_gate.py:101` | `test_mixed_findings_are_sorted_and_deterministic` | `evaluate(snap)` vs the earlier `report` | Full literal report, including the three sorted findings and counts, `head_current False`, `verdict FAIL`, and all four false approvals | invert the verdict |
| 10 | `tests/test_c100_host_shell_readiness_snapshot.py:137` | `test_deterministic_bytes` | `compose_ok(rec)` vs itself (serialized) | Full literal readiness document: 5 component tokens in order and all nine negative claims | change the status token |
| 11 | `tests/test_c100_installer_plan_snapshot.py:146` | `test_deterministic_bytes` | `compose(rec)` vs itself (serialized) | Full literal plan document: three status tokens, `ownership_file_count 1`, and all eight negative claims | change the status token |
| 12 | `tests/test_c100_launcher_focus_announcement.py:147` | `test_deterministic` | `compose()` vs itself | Literal `(status, reason, tokens, result_count, focus_position, claims)` — the four sorted tokens and six sorted claims | change `STATUS_ANNOUNCE` |
| 13 | `tests/test_c100_quick_controls_host_status.py:72` | `test_bytes_are_deterministic_bounded_and_ascii` | `first` vs a second `_compose().to_json_bytes()` | Exact producer bytes literal (`battery_charging false`, `network_connected true`, `volume_percent 42`, the topic and provenance) | change the JSON separators |
| 14 | `tests/test_c100_reliability_recovery_readiness_snapshot.py:113` | `test_deterministic_bytes_for_equal_inputs` | `_encode(_compose_clean())` vs itself | Full literal snapshot: `OK`, `NOT_ESTABLISHED`/`NOT_PERFORMED`, the startup view, the active session view, and all eleven delivery counters | change `STATUS_OK` |
| 15 | `tests/test_c100_reliability_session_lifecycle_snapshot.py:102` | `test_deterministic_bytes_for_equal_inputs` | `_encode(_compose_clean())` vs itself | Full literal snapshot: session/theme/focus views incl. `single_owner True` and `event_observation NOT_PERFORMED` | change `STATUS_OK` |
| 16 | `tests/test_c100_security_decision_snapshot.py:152` | `test_deterministic_bytes` | `compose(rec)` vs itself (serialized) | Full literal document: `PERMITTED`/`ALLOWED`/`SAFE`, `metadata_capability_count 2` and all seven negative claims | change the status token |
| 17 | `tests/test_c100_windows_boot_backend_snapshot.py:82` | `test_deterministic_bytes` | `_enc(_clean())` vs itself | Full literal boot document: startup, portal (usable `remote_desktop, screen_cast`), negotiation (`minimize`), acceptance/observation | change `STATUS_OK` |
| 18 | `tests/test_c100_windows_close_lifecycle_snapshot.py:130` | `test_deterministic_bytes_for_equal_inputs` | `_encode(_compose_clean())` vs itself | Full literal close document: `CLOSED` intent, switcher `10/20/30`, focus `GRANTED`, status `ATTENTION` | change `STATUS_ATTENTION` |
| 19 | `tests/test_c100_windows_display_focus_map_snapshot.py:103` | `test_deterministic_bytes_for_equal_inputs` | `_encode(_compose_clean())` vs itself | Full literal display/workspace/focus document incl. `eDP-1` and the three action kinds | change `STATUS_ATTENTION` |
| 20 | `tests/test_c100_windows_focus_decision_snapshot.py:120` | `test_deterministic_bytes_for_equal_inputs` | `_encode(_compose_clean())` vs itself | Full literal focus decision document incl. `target_apps ('files',)` and the empty reason | change `STATUS_ATTENTION` |
| 21 | `tests/test_c100_windows_theme_display_readiness_snapshot.py:106` | `test_deterministic_bytes_for_equal_inputs` | `_encode(_compose_clean())` vs itself | Full literal theme/portal/display document incl. `state IDLE`, empty abandoned set, status `OK` | change `STATUS_OK` |
| 22 | `tests/test_c100_windows_window_session_snapshot.py:129` | `test_deterministic_bytes_for_equal_inputs` | `_encode(_compose_clean())` vs itself | Full literal window-session document incl. `capability_count 2` and the three granted features | change `STATUS_OK` |
| 23 | `tests/test_c100_windows_workspace_reconciliation_snapshot.py:118` | `test_deterministic_bytes_for_equal_inputs` | `_encode(_compose_clean())` vs itself | Full literal workspace diff (`added beta`, `renamed alpha`), display and close views, status `ATTENTION` | change `STATUS_ATTENTION` |
| 24 | `tests/test_core_shell_host_capability_report.py:193` | `test_deterministic` | `report()` vs itself (serialized) | Full literal capability report: 8 component tokens in order, `has_active_pack False`, `needs_recovery False`, all eleven negative claims | change the status token |

## Run result

All 23 affected modules pass (638 tests):

```bash
python -m unittest \
  tests.test_c100_mint_guest_acceptance_summary \
  tests.test_c100_perf_snapshot_digest_verify \
  tests.test_c100_performance_launch_latency \
  tests.test_c100_pr_dependency_gate \
  tests.test_c100_quick_controls_host_status \
  tests.test_c100_windows_switcher_state \
  tests.test_config_schema_migration \
  tests.test_pe082_screen_reader_metadata_completeness \
  tests.test_stale_base_gate \
  tests.test_c100_host_shell_readiness_snapshot \
  tests.test_c100_installer_plan_snapshot \
  tests.test_c100_launcher_focus_announcement \
  tests.test_c100_security_decision_snapshot \
  tests.test_c100_windows_boot_backend_snapshot \
  tests.test_c100_windows_close_lifecycle_snapshot \
  tests.test_c100_windows_display_focus_map_snapshot \
  tests.test_c100_windows_focus_decision_snapshot \
  tests.test_c100_windows_theme_display_readiness_snapshot \
  tests.test_c100_windows_window_session_snapshot \
  tests.test_c100_windows_workspace_reconciliation_snapshot \
  tests.test_c100_reliability_recovery_readiness_snapshot \
  tests.test_c100_reliability_session_lifecycle_snapshot \
  tests.test_core_shell_host_capability_report
Ran 638 tests ... OK
```

## Falsifiability

Every one of the 24 repaired assertions was checked with a throw-away negative
control: one targeted product edit, run the single repaired method, confirm
RED, restore the file. **24 of 24 turned RED.** No survivor needed an
"unfalsifiable by construction" justification. The mutations are listed in the
last column above.

## Defects exposed

**None.** Unlike a repair that reveals a wrong product value, each literal
here matched the observed value on `95b3c366` and the documented derivation in
the product module (status rules, gate order, sorting, negative claims). The
24 were inert cover, not bug cover. Nothing was deleted or weakened: the same
24 assertions exist, now with independent oracles.

## Assertion count

`self.assert*` calls in the 23 changed files: **1391 before, 1391 after**
(24 self-comparisons replaced one-for-one; no assertion added, removed or
relaxed).

## Final scanner state

```
$ python tools/qa/unfalsifiable_helpers.py tests
summary: legitimate=1
```

**0 `tautology`, 0 `self-referential`, 1 `legitimate`** (the auditable
round-trip exclusion in `test_c100_perf_snapshot_digest_verify`).
