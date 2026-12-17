# Desktop feature status matrix — evidence-based (2026-12-11)

Trunk point: `integration/canopy-plasma6-20261127` at short sha `4774fc8e`
(verified: remote ref advertisement equals the local trunk object).
Method: EVIDENCE ONLY. A feature is LANDED only if its files are present on
that trunk object and reachable in trunk git history. IN-PR means an open,
non-draft pull request against the same base whose added files are NOT on
trunk (checked with `git ls-tree`). VERDICT-ONLY means the only evidence is a
verdict/evidence document. GAP means no trunk code, no open PR, and no
verdict evidence was found for that aspect. Open PRs on the base at check
time: 19 (only the relevant ones are cited below).

## Matrix

| # | Feature area | Status | Trunk evidence (file:line / short sha) | PR evidence | Verdict / other evidence |
|---|---|---|---|---|---|
| 1 | Launcher / dock (Python feature layer + classic launcher) | LANDED (increments IN-PR) | `canopy_features/launcher/app_search_ranking.py:46` (`RankedMatch`), trunk commit `d1aaf79a`; `tests/test_c100_launcher_app_search_ranking.py:23` (`AppSearchRankingTests`), `:24`. Dock: `tests/test_c100_dock_autohide_state.py:9` (`AutohideStateTests`), `:10`, trunk commit `bfab5672`. 53 `tests/test_c100_launcher_*.py` and 43 `tests/test_c100_dock_*.py` files on trunk. Classic launcher backend also landed separately: commit `cf4ba3ad` (`prototype/classic/LauncherBackend.cpp` present on trunk). | #871 OPEN `feat(classic): launch the application a launcher tile names` (non-draft; its own `LauncherBackend` version differs from the trunk `cf4ba3ad` one — treat as increment, not the original landing). #1003 OPEN `feat(classic): make the dock badge registration live` — `tests/test_c100_badge_registration_wiring.py` NOT on trunk. #1252 OPEN `fix(classic): a Hidden=true entry reports hidden, not "not installed"`. | `docs/dock-activation-verdict-20261211.md` on trunk; `docs/evidence/dock-calendar-capability-20261210/VERDICT`-family files on trunk. |
| 2 | Shell packs | LANDED | `canopy_features/shellpack/loader.py:90` (`RefusalReason`, file is 1119 lines); trunk commit `55f9d7d9` (inventory refactor). `tests/test_shell_pack.py:29` (`ShellPackContractTests`), `:54` (`test_checked_in_starter_is_valid`); `tests/test_c100_shellpack_loader.py` / `_cli` / `_host` / `_installer` / `_inventory` import `shellpack` on trunk. Docs: `docs/NATIVE_SHELL_PACKS.md`, `docs/SHELL_PACK_ARCHITECTURE.md`, `docs/decisions/ADR-0002-shellpack-trust.md` on trunk. | None found among open PRs on the base. | No verdict-only dependency found. |
| 3 | Mint install | LANDED (planning/dry-run) + GAP (real guest install run) | `tests/test_c100_installer_mint_dependency_contract.py:23` (`MintDependencyContractTests`), `:29`, trunk commit `bd7e9a06`. `tests/test_mint_install_recovery_plan.py:63` (`test_install_plan_is_pure_dry_run_and_labels_guest_not_run`) — the trunk test itself labels the guest side not-run. `canopy_features/immutable_install/executor.py` on trunk, commit `56aa9150`. | #821 OPEN `feat(mint): five probe normalisers ...` — `canopy_features/mint/compiler_capabilities.py` and `release_detect.py` NOT on trunk. | `docs/archive/DO_NOT_USE_HISTORICAL_ONLY/MINT_*` files on trunk are marked historical-only; do not treat as current evidence. Scratch verdict `ta11-verdict.md` records guest-live harness inventory only (no guest run). |
| 4 | Session recovery | LANDED (contracts) + IN-PR #1353; GAP: direct trunk tests for logind/upower parsers | `canopy_features/session_recovery/contracts.py:260` (`Verdict`), `:282` (`RecoverySnapshot`); trunk commits `43792968`, `07d2dd7b`, `6d54c706`. `tests/test_c100_reliability_session_lifecycle_snapshot.py:37` (`SessionLifecycleSnapshotTests`), `:38`. Backup/recovery: `canopy_features/backup_recovery/restore.py` on trunk, imported by `tests/test_lacos_filesystem_snapshot.py` etc. | #1353 OPEN `test(session-recovery): pin verdict precedence and parser fault edges in CI` — adds `tests/test_c100_session_recovery_fault_boundaries.py`, NOT on trunk. | GAP detail: `canopy_features/session_recovery/logind_upower.py:133` (`parse_logind_show_session`), `:153` (`parse_upower_info`), `:174` (`parse_plasma_state`) and `native_integration.py` have NO test file importing them on trunk (grep over `tests/` returns none). |
| 5 | Acceptance records | LANDED (summary/bundle) + IN-PR #979 | `canopy_features/mint/guest_acceptance_summary.py:66` (`SummaryError`), trunk commit `5263d5fa`. `tests/test_c100_acceptance_bundle.py:63` (`BundleFixture`), `:182` (`CleanBundleTests`); `tests/test_c100_mint_guest_acceptance_summary.py` on trunk. | #979 OPEN `feat(qa): record guest acceptance runs that cannot overstate` — `tools/qa/acceptance_record.py` and `tests/test_c100_acceptance_record.py` NOT on trunk. | Trunk evidence records: `docs/evidence/accept-20261204/RECORD.json`, `docs/evidence/click-acceptance-20261208/VERDICT` and sibling `VERDICT` files on trunk. |
| 6 | Classic lifecycle | LANDED (increments IN-PR) | `tests/test_classic_launcher_lifecycle_contract.py:56` (`LauncherLifecycleSource`), `:66`, trunk commit `496181f5`. 60 `tests/test_classic_*.py` files on trunk; `prototype/classic/` tree on trunk (HEAD touches it at `14937351` merge train). | #1010 OPEN `fix(classic): make quick controls usable and closable by keyboard`. #876 OPEN `feat(classic): apply stored theme and reduced-motion preferences`. #898 OPEN `feat(quick-controls): session row reports X11/Wayland, seat and SSH scope` — `tests/test_qc_session_domain_probe.py` NOT on trunk. | `docs/CLASSIC_FIVE_DOCK_PRODUCTION_ACCEPTANCE.md` on trunk; scratch verdicts `te1-verdict.md` (stress/fault, host-only lane) and `td2-verdict.md` (long-command determinism) are verdict evidence, not trunk code. |
| 7 | Fake-gio launch | LANDED (fixture + evidence gate) + IN-PR #1137 | `tools/qa/fake_gio_launch_fixture/run_fixture.sh` (195 lines) and `tools/qa/fake_gio_evidence_gate.py` on trunk; trunk commits `84b3781e`, `6a70799c`. `tests/test_fake_gio_evidence_gate.py:64` (`test_valid_logs_give_synthetic_not_mint_evidence`) — trunk explicitly treats fixture logs as synthetic, not Mint evidence. | #1137 OPEN `GIO launches: observe a process, so the card is shown only when the launch really failed` — `prototype/classic/LaunchObservation.cpp` NOT on trunk. | `docs/evidence/gio-refusal-guest-20261210/` on trunk (guest refusal evidence set, includes `README.md` and before/after acceptance text files). |
| 8 | Performance measurement | LANDED (host modules) + GAP (guest-live measurement run) | `canopy_features/performance/cold_warm_benchmark.py:52` (`BenchmarkError`), trunk commit `12d92f6b`. `tests/test_c100_performance_cold_warm_benchmark.py:59` (`SummarizeTests`), `:60`. Perf snapshot/gate tests on trunk (`tests/test_c100_perf_*`). Docs on trunk: `docs/NATIVE_PERF_BASELINE.md`, `docs/QT_PERFORMANCE_EVIDENCE_GATE.md`, `docs/evidence/module-timings-20261206.md`. | None found among open PRs on the base for the measurement modules themselves. | Guest-live perf numbers are not established by trunk tests; treat any guest-side claim as VERDICT-ONLY until a recorded guest run exists. |

## Reading notes

- "LANDED" above means present on the trunk object at the trunk point
  stated at the top and reachable in its history. It does NOT mean the
  feature was exercised live on a Mint guest. Rows 3 and 8 carry an explicit
  GAP for the guest-live half.
- Where a PR head adds a file whose path also exists on trunk (row 1, #871),
  the PR is recorded as an increment/delta, not as the landing evidence.
- DRAFT pull requests on the base (#796, #781, #778, #135) are evidence of
  nothing for landing purposes and are not cited as IN-PR increments.

## Next code slice (ONE smallest verifiable slice)

**Slice:** host-runnable unit tests for the currently untested pure text
parsers in `canopy_features/session_recovery/logind_upower.py`
(`parse_logind_show_session` at line 133, `parse_upower_info` at line 153,
`parse_plasma_state` at line 174). Rationale: these are pure functions over
text fixtures — no guest, no DBus, no VM — and trunk grep shows no test
file imports this module today, while #1353 (open) covers verdict
precedence / fault boundaries in contracts rather than these parsers. If
#1353 lands first and already covers these parsers, drop this slice;
re-check with grep before starting.

**Acceptance test (named):** new file
`tests/test_c100_session_recovery_logind_parsers.py` with test methods
covering, per parser: a well-formed sample, an empty sample, and a
malformed/hostile sample (wrong types, surrogate labels, truncated lines),
asserting fail-closed behaviour consistent with the contracts in
`canopy_features/session_recovery/contracts.py:260` (`Verdict`).

**Run plan (foreground only, one at a time, no VM):**

```
bash C:/Users/X1/canopy-work/onlyone.sh --wait 2400 python -m unittest tests.test_c100_session_recovery_logind_parsers -v
```

Quote the resulting run summary line verbatim in the PR body as a claim only
after the run, and measure `tools/qa/suite_growth.py` against the trunk
base before pushing; the slice adds one test module and must stay within
the suite-growth limit in force, with any excess reclaimed by folding, not
by widening ceilings.

## Superseded point-in-time statements

- SUPERSEDED_POINT_IN_TIME: rows 3 and 5 record a 2026-12-11 point-in-time reading in which Mint install/acceptance artifacts were on trunk. Those Mint-named active modules and tools have since been retired; the old evidence is preserved in docs/archive/DO_NOT_USE_HISTORICAL_ONLY/ and must not be read as current Plasma 6 acceptance.
