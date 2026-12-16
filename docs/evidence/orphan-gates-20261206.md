# Orphan gates — inventory, 2026-12-06

Trunk: `integration/canopy-plasma6-20261127` — audited at `5b81429be7b8a530f15018725b024dd28089be16`,
rebased onto `62bfd80b4b09b7cf18762cf0bdfee5487281388b`. The intervening merge touched 30 test
files, two of them cited here (`test_c100_notification_compose.py`, whose skip guards moved to
`:616` and `:668`, and `test_c100_window_activation_producer.py`); no verdict changed.
Read-only inventory. No gate was fixed, wired, renamed or deleted by this pass.

## Verdict

Six self-declared gates and three contract runners are executed by nothing: no workflow
job, no `tools/ci/` gate, no tool that CI runs, and no test module that actually executes.
A further 10 test modules — including every compiled-probe module that touches the
launcher, the dock and the notification centre — carry skip-gated compiled tests that never
execute on either CI job, so the suite reports `OK (skipped=N)` and nothing shows the loss.

The dock keyboard path is the most expensive silence. `tools/qa/classic_keyboard_accessibility_gate.py`
claims an eleven-step keyboard-only path over the compiled Classic app, including
`dock_tab_focus`, `dock_arrow_next` (dock tile → `Right` → "Browser preview") and
`dock_return_activate`. No workflow runs the gate. The five test modules that import it
assert its tables, its parser and its report schema against a stand-in binary
(`tests/test_c100_classic_keyboard_accessibility.py:354,386`), so a change that broke the
real dock keyboard path would keep the suite green.

Refusal text is **not** an orphan: `classic-qt.yml:188` → `tools/ci/run_qt_tests.sh:276`
(ctest) → `prototype/classic/CMakeLists.txt:138` (`canopy-dock-refusal-text-test`) executes
the dock refusal sentence truth table on every Qt job. Window activation is likewise covered
by the suite (`tests/test_c100_dock_focus_activation.py:127-196`,
`tests/test_c100_window_activation_producer.py`). Neither appears in the ranking below.

## Method, and how to falsify it

* **Gate** is the definition the repository already uses: a file under `tools/` whose name
  contains `gate|check|verify|validate|guard|audit`, or whose own text declares
  `Exit codes:` / `--fail-on` (`tools/doctor.py:45-53`). That yields 46 files at this head.
  Three contract runners that fail closed but do not name themselves a gate
  (`tools/qa/acceptance_run.sh`, `tools/build/classic_release_build.py`,
  `tools/stability/run_native_soak.sh`) are listed separately rather than smuggled in.
* **Executes** means a real subprocess/import from one of: a `.github/workflows/*.yml` step,
  `tools/ci/*`, `tools/check_foundation.py`, a tool that CI reaches, or a `tests/test_*.py`
  module that runs on the CI matrix. A docstring, a README, a comment or an
  `AUDITED_GATES` entry does not execute anything.
* **Reachability** was taken from `python tools/doctor.py --json` (gate inventory, caller
  sets, transitive tool chains) and then checked by hand for every verdict below, because
  the doctor's `tests` bucket counts a test *reference* as enforcement and cannot see a
  skip. The doctor's own numbers are reproduced in the count table; its six FAIL rows
  survive that check.
* Suite discovery is `tests/` only, `test*.py` (`tools/run_tests.py:48,668`;
  `tools/check_foundation.py:549-553`). Anything under `tools/**/tests/`,
  `tools/session_recovery/`, or `canopy_features/**/tests/` is invisible to CI.

## Counts

| Bucket | Count |
|---|---|
| `tests/test_*.py` modules discovered by the foundation suite | 596 |
| … that execute on the CI matrix | 586 |
| … whose compiled coverage never executes on CI (Qt-gated; no Qt job runs them) | 10 |
| Self-declared gates under `tools/` | 46 |
| … reached from a workflow job (`foundation`, `pins`, `classic-qt`, `classic-launch-fixture`, `classic-user-menu`, `review-supervisor`) | 14 |
| … reached only from a test (not on any product path) | 26 |
| … executed by nothing | 6 |
| Contract runners executed by nothing | 3 |
| Orphan test modules outside discovery | 6 |

`python tools/doctor.py --json` at this head: `FAIL (7 failed, 4 warning(s))`, where the 7 is
6 gate rows plus the `gates` summary row; 26 gates are WARN (tests-only).

## Table 1 — gates a workflow actually executes (14)

| Gate | Executed by | Line |
|---|---|---|
| `tools/check_foundation.py` | `.github/workflows/foundation.yml` | `foundation.yml:25` |
| `tools/check_foss_evidence.py` | `check_foundation` step `foss-evidence` | `check_foundation.py:513` |
| `tools/protected_asset_guard.py` | `check_foundation` steps `asset-pins` + `asset-pin-selftest` | `check_foundation.py:519-520` |
| `tools/qa/state_matrix_verify.py` | `check_foundation.validate_state_matrix()` | `check_foundation.py:178`, called at `:1210` |
| `tools/qa/state_matrix.py` | `state_matrix_verify` enumeration engine | `state_matrix_verify.py:4` |
| `tools/qa/pr_claim_check.py` | `check_foundation.check_pr_claims()` | `check_foundation.py:448` |
| `tools/qa/pin_audit.py` | `.github/workflows/pins.yml` step | `pins.yml:82` |
| `tools/check_wallpaper.py` | `pin_audit` protected-file table | `tools/qa/pin_audit.py:84` |
| `tools/check_five_dock_centering.py` | `classic-qt.yml` (identity + activation + frozen identity) | `classic-qt.yml:222,421,474,482` |
| `tools/validate_five_production_icons.py` | `classic-qt.yml` staging + reproducibility | `classic-qt.yml:214,218` |
| `tools/check_screenshot.py` | `classic-qt.yml` (four screenshot assertions) | `classic-qt.yml:432,453,455,457,477` |
| `tools/check_classic_icon_frame_diff.py` | imported and called by `check_five_dock_centering` | `check_five_dock_centering.py:48` |
| `tools/audit_approved_icon_optics.py` | PNG decoder behind `check_classic_icon_frame_diff` | `check_classic_icon_frame_diff.py:16` |
| `tools/qa/fake_gio_evidence_gate.py` | `classic-launch-fixture.yml` step | `classic-launch-fixture.yml:56` |

CI runners that are not self-declared gates but are executed on every relevant job:
`tools/ci/run_qt_tests.sh` (`classic-qt.yml:188`), `tools/qa/fake_gio_launch_fixture/run_fixture.sh`
(`classic-launch-fixture.yml:48`), `tools/qt_smoke.py` (`classic-qt.yml:443`),
`tools/measure_qt.py` (`classic-qt.yml:494`), `tools/register_classic_preview.py`
(`classic-user-menu.yml:45-66`), `tools/review_supervisor.py` (`review-supervisor.yml:47`),
`tools/run_tests.py` (`check_foundation.py:551`), `tools/ci/build_status_probe.py`
(`check_foundation.py:544`), `tools/qa/integrator_lock.py` (`check_foundation.py:975`).

## Table 2 — gates reached only from a test (26, not orphans)

Each of these has at least one `tests/test_*.py` caller that executes in the foundation
suite. They enforce their invariant only through their own unit tests, never against real
product evidence — that is a weaker claim than Table 1, but it is not silence.

| Gate | Test that executes it |
|---|---|
| `tools/check_art_asset.py` | `tests/test_original_art.py` |
| `tools/check_authority_manifest.py` | `tests/test_authority_manifest.py` |
| `tools/check_icon_set.py` | `tests/test_icon_set.py` |
| `tools/check_provenance_links.py` | `tests/test_provenance_links.py` |
| `tools/check_shell_pack.py` | `tests/test_c100_registry_symlink_ancestor.py`, `tests/test_c100_identity_pin_semantics.py` |
| `tools/check_visual_lock.py` | `tests/test_check_visual_lock.py`, `tests/test_ci_fault_injection_regressions.py` |
| `tools/check_visual_region_identity.py` | `tests/test_check_visual_region_identity.py` |
| `tools/mint_acceptance_report_gate.py` | `tests/test_mint_acceptance_report_gate.py` |
| `tools/lacos_software_center/check_pointers.py` | `tests/test_software_center_pointer_consumer.py` |
| `tools/native/templates/verify.sh` | `tests/test_c100_shellpack_loader.py` |
| `tools/qa/canopy_release_gate.py` | `tests/test_c100_canopy_release_gate.py` |
| `tools/qa/classic_keyboard_accessibility_gate.py` | 5 modules — see Table 3, O1 (tests cover the tables, not the run) |
| `tools/qa/frame_measure.py` | `tests/test_c100_frame_measure.py` |
| `tools/qa/launcher_state_probe.py` | `tests/test_c100_launcher_state_probe.py` |
| `tools/qa/mint_acceptance_gate_type_tests.py` | `tests/test_mint_acceptance_gate_type.py` |
| `tools/qa/mint_smoke_type_guard_tests.py` | `tests/test_mint_smoke_type_guard.py` |
| `tools/qa/perf_artifact_bundle_gate.py` | `tests/test_c100_perf_artifact_bundle_gate.py` |
| `tools/qa/perf_evidence_gate.py` | `tests/test_c100_perf_evidence_gate_huge_int.py` |
| `tools/qa/perf_snapshot_compare_gate.py` | `tests/test_c100_perf_snapshot_compare_gate.py` |
| `tools/qa/perf_snapshot_digest_verify.py` | `tests/test_c100_perf_snapshot_digest_verify.py` |
| `tools/qa/pr_dependency_gate.py` | `tests/test_c100_pr_dependency_gate.py` |
| `tools/qa/size_gate_sweep.py` | `tests/test_c100_size_gate_sweep.py` |
| `tools/qa/stale_base_gate.py` | `tests/test_stale_base_gate.py` |
| `tools/qa/visual_gate.py` | `tests/test_c100_visual_gate.py` |
| `tools/qa/acceptance_bundle.py` | tests + `acceptance_run.sh`, which nothing runs — counted as O2 |
| `tools/qa/classic_build_gate.py` | `tests/test_classic_build_gate.py:7` mirrors `tools/build/tests/test_classic_build_gate.py` — gate covered, driver not (O9) |

## Table 3 — executed by nothing (6 gates + 3 runners)

| # | Path | Invariant it claims | Verdict | Covered elsewhere? |
|---|---|---|---|---|
| O1 | `tools/qa/classic_keyboard_accessibility_gate.py` | Eleven pinned keyboard-only steps over the compiled app: launcher open/tab/arrow/escape/reopen, Files preview search, then dock `Tab` → `Right` (`dock_arrow_next`, `:109-112`) → `Return`, with focus-border widths, accessible names and activation-without-false-focus; refuses Mint/screen-reader/visual claims | **orphan-gate** | Source needles are pinned by `tests/test_classic_dock_panel_a11y.py:218-223` and `tests/test_classic_dock_interaction.py:78-95`; the compiled run is covered by nothing. `dock_arrow_next`'s whole evidence is a centering marker (`:190`), not a key event |
| O2 | `tools/qa/acceptance_run.sh` and its chain (the step→tool map at `acceptance_run.sh:231-235` wires `tools/doctor.py`, `tools/qa/vm_preflight.py`, `tools/qa/guest_launch.sh`, `tools/qa/capture_classic_acceptance.sh`, `tools/qa/acceptance_bundle.py`; the bundle reaches `tools/qa/startup_report.py` and `tools/qa/visual_gate.py`) | One end-to-end acceptance record: host doctor, VM fit, one real launch, per-state capture, bundle that names every missing step as missing | **orphan-gate** | Nothing. `grep -n acceptance_run .github/` is empty. The chain is also stale: it still describes `startup_report.py` and `visual_gate.py` as "absent at this head" (`acceptance_bundle.py:52-55,170,177,502`) although both exist |
| O3 | `tools/lacos_app_isolation/run_contract_checks.py` (+ `test_app_isolation_contract.py`) | App-isolation policy/portal confinement contract over synthetic fixtures, `SYNTHETIC`/`NOT_RUN` labelled | **orphan-gate** | No `tests/` module imports `canopy_features.app_isolation`; the runner is its only caller |
| O4 | `tools/lacos_atomic_updates/fixture_gate.py` | Every committed atomic-update fixture's expected decision equals the decision the contract computes | **orphan-gate** | `canopy_features/atomic_updates/tests/test_contract.py` and `test_fixture.py` cover the pieces but live outside discovery; no `tests/` module imports `atomic_updates.contract` |
| O5 | `tools/lacos_software_center/check_center.py` | The five P0 Software Center cards render and verify from committed fixtures | **orphan-gate** | Sibling `check_pointers.py` is covered; the card/verify half is not |
| O6 | `tools/lacos_sources/check_sources.py` | Source manifest pin + probe verify with negative controls | **orphan-gate** (narrow) | `canopy_features.software_sources.capability_manifest` is covered by `tests/test_lacos_immutable_install_executor.py:29` and `tests/test_software_center_pointer_consumer.py:18`; the fixture-pin `verify` is not |
| O7 | `tools/kinoite/validate_evidence.py` | Kinoite foundation evidence: upstream 200+digest, verbatim quote per claim, dry-run plan, runtime `NOT_RUN` | **orphan-gate** (docs-only) | Nothing references it outside `tools/kinoite/README.md`; no test, no workflow |
| O8 | `tools/build/classic_release_build.py` | One deterministic Classic release build/verification entry point (MSYS2 UCRT64) | **orphan-gate** | The gate it drives (`tools/qa/classic_build_gate.py`) is suite-covered via `tests/test_classic_build_gate.py:7`; the build recipe itself is only exercised by CI's own ad-hoc `cmake` path (`classic-qt.yml:109`) |
| O9 | `tools/stability/run_native_soak.sh` | Bounded native soak with sampled RSS/wakeups on a guest | **orphan-gate** | Helper parsers covered by `tests/test_native_soak_remediation.py`; no soak is run by CI or a gate |

Checked and **not** orphans, despite the shape: `tools/lacos_backup_recovery/run_contract_checks.py`
is `covered-elsewhere` — `canopy_features.backup_recovery.contract` is imported and exercised by
`tests/test_lacos_filesystem_snapshot.py:31`, `tests/test_lacos_immutable_install_executor.py:20-22`
and `tests/test_lacos_source_health_executor.py:24`; the runner only re-emits the same decisions as
an evidence file. `tools/shell_packs/roundtrip_harness.py` is `covered-elsewhere` for the same reason
(`tests/test_lacos_shell_pack_switch_transaction.py`). `tools/perf/*`, `tools/qa/ci_cancellation.py`,
`tools/qa/ci_capacity.py` and `tools/qa/merge_*` are measurement or merge-train machinery, not gates,
and are excluded rather than ranked.

## Table 4 — test modules that never execute on CI (10)

The foundation job has no Qt (`foundation.yml` installs only Python; `:14-25`) and
`classic-qt.yml` runs a fixed list of Python modules that excludes all ten
(`classic-qt.yml:399,402,436`). Each module below is therefore discovered, then skipped.
Per-module counts are test methods in the skip-gated unit / test methods in the module.

| Module | Gated tests | Module total | Skip site |
|---|---|---|---|
| `tests/test_c100_notification_state_probe.py` | 12 | 25 | `:509` |
| `tests/test_c100_launcher_state_probe.py` | 5 | 22 | `:288` |
| `tests/test_classic_launcher_search.py` | 2 | 7 | `:253` |
| `tests/test_c100_launcher_runtime_catalog.py` | 1 | 6 | `:188` |
| `tests/test_classic_launcher_grid.py` | 1 | 7 | `:333` |
| `tests/test_nd038_compiled_catalog_refresh.py` | 1 | 3 | `:236` |
| `tests/test_c100_classic_startup_timing.py` | 5 (whole class) | 5 | `:74-81` |
| `tests/test_classic_lazy_host_panels.py` | 3 | 9 | `:565-569` (class `CompiledLazyPanelTests`) |
| `tests/test_c100_notification_compose.py` | 5 | 25 | `:616`, `:668` |
| `tests/test_c100_notification_row_end_to_end.py` | 4 | 30 | `:335`, `:396` |

Re-anchored at the exact integration head (`7a777aa3`): the two module totals are AST
method counts re-derived from the HEAD blobs (25 and 30), and the skip sites are the
`unittest.SkipTest` raises ("Qt 6 C++ toolchain not available") at those lines — `:659-661`
is `tearDownModule` and `:364-366` is payload parsing. The "Gated tests" column and the rest
of this 2026-12-06 inventory remain the original snapshot. The "no workflow executes"
disposition is stale for these two modules: `foundation.yml` runs `check_foundation.py`,
whose suite step uses `tools/run_tests.py`'s discovery-root shards (the same modules as
`python -m unittest discover -s tests`). No test run or CI verdict is claimed here.

The last two skip only their probe-backed tests (5 of 25, 4 of 30 at the re-anchored head); the rest of those two
modules executes against source. The eight above them lose their compiled half entirely.

All ten share `tests/qt_toolchain_support.py` (its own docstring counts seven modules on the
shared probe). The skip is honest — `unittest.SkipTest`, not a silent pass — but the aggregate
line is `OK (skipped=N)`, and no job makes the skip visible as a failure.

Six further modules exist outside discovery and are executed by nothing:
`tools/session_recovery/test_contracts.py`, `tools/native/tests/test_baseline_common.py`,
`tools/native/artifact/tests/test_build_dev_artifact.py`,
`tools/lacos_backup_recovery/test_backup_recovery_contract.py`,
`tools/lacos_app_isolation/test_app_isolation_contract.py`,
`canopy_features/atomic_updates/tests/test_contract.py` + `test_fixture.py`.
`tests/test_classic_build_gate.py` and `tests/test_repro_build_helper.py` are mirrors that keep the
`tools/build/tests/` cases visible; `tests/test_native_display_response.py` mirrors
`tools/display_response/test_display_response.py`.

## Ranking — what the silence would cost

Ordered by user-visible damage if the invariant regressed and nobody noticed.

1. **O1, `classic_keyboard_accessibility_gate`** — the dock and the keyboard path. A keyboard-only
   user reaches every surface through these eleven steps; the gate is the only artifact that names
   them, and its dock steps are backed by a centering marker, not a key event. Highest cost, lowest
   evidence.
2. **O2, the acceptance chain** — the only composition of doctor → VM fit → launch → capture →
   bundle. If it rots, "accepted" is an opinion. Its own member list is already stale about two
   gates that exist.
3. **O8, `classic_release_build`** — the shipped binary is built by CI's ad-hoc `cmake` line, not by
   the documented release entry point, so the two recipes can drift without a signal.
4. **O9, native soak** — the stability/wakeup claim users feel on a laptop; only a manual run backs it.
5. **O4, atomic-update fixtures** — a wrong update decision is data loss. The contract is partly
   covered, the fixture truth table is not.
6. **O3, app isolation** — confinement/sandbox claim; nothing executes it, so the claim is unverified
   rather than false.
7. **O5, Software Center cards** — presentation correctness; visible, recoverable.
8. **O6, source manifest pins** — supply-chain hygiene; the manifest logic is covered, the pin is not.
9. **O7, Kinoite evidence** — distribution documentation; lowest cost, and the only one whose subject
   is not the shipped desktop.

## Same defect class, but not orphans

* **`pr_claim_check` executes and can still check nothing.** `check_foundation.py:471-476` returns
  `SKIP` when `claims>0` but `match==0`, and only `FAIL` aborts the gate (`:1236`). On a PR job the
  input is required, but a body whose every claim is unverifiable prints `SKIP` inside a green
  foundation run. That is a verdict-logic gap, not a missing executor — it is listed here so it is
  not mistaken for an orphan.
* **The gate that knows about orphans is itself uncalled.** `tools/doctor.py` builds the inventory
  and fails on an uncalled gate, but it is excluded from its own caller map (`doctor.py:526-528`)
  and its only caller is `acceptance_run.sh:231`, which nothing runs. It has no workflow step.
* **`AUDITED_GATES` is now wrong in both directions.** `doctor.py:60-70` still lists
  `pr_claim_check.py` as having no foundation caller (it has one, `check_foundation.py:448`) and
  `state_matrix.py` as having only a unit test (it is reached through `state_matrix_verify`). A
  stale allow-list is how the next orphan gets blessed.

## Not in scope

The merge train (`tools/qa/merge_train.py`, `land_step.py`, `merge_plan.py`, `integrator_*`),
measurement harnesses (`tools/perf/*`, `tools/measure_qt.py`, `tools/measure-memory.sh`) and
the LacOS runtime probes are not product gates; they are covered by tests or run deliberately.
`.github/` and `prototype/classic/DockTile.qml` were read, never modified.
