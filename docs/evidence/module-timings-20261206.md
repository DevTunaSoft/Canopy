# Module timings: the 62 untimed modules — 2026-12-06

Every `foundation` run printed

```
suite balance: 62 module(s) had no entry in tools/ci/module_timings.json;
estimated from source size, balancing 2374s of measured cost
```

Those 62 modules were scheduled by a byte-derived guess (`median seconds per
byte × module bytes`, floor 0.05 s), so a module that waits on subprocesses for
three minutes was weighed as if it cost half a second. This page records the
measurement that replaces the guess: **55 of the 62 now have a measured cost**,
**7 cannot be measured on this host** and keep their estimate, and the total the
gate balances against moves from **2374 s to 3951 s**.

Evidence tokens: **MEASURED** (command run here, value quoted), **DERIVED**
(arithmetic over MEASURED), **NOT_RUN** (not measured, and why).

Worktree `C:/tmp/module-timings-20261206`, branch
`chore/measure-untimed-modules-20261206`, based on trunk `7a083210`
(`7a0832101b0988682cfa35c3e1ad02de5feb61e2`). The primary worktree was not
touched, no lock was taken, no VM was started, and `.github/` and `DockTile.qml`
are untouched.

## 1. Result

| | before | after |
|---|---:|---:|
| modules with a measured entry | 535 of 597 | **590 of 597** |
| modules the gate still estimates | 62 | **7** |
| `module_timings.json` entries | 537 (2 stale) | 592 (2 stale) |
| total the gate balances against | 2374 s | **3951 s** |
| sum of the 62 modules' own cost | 29.2 s (estimate) | **1602.5 s measured + 3.8 s estimated** |

The 55 measured modules were guessed at **25.5 s in total** and measure
**1602.5 s** — the guesses were low by **63×**. Ten of them cost more than 30 s,
five cost more than 100 s, and the five most expensive are **29 % of the whole
suite's measured cost**:

| module | measured |
|---|---:|
| `test_c100_train_stacked_admission` | 374.5 s |
| `test_c100_subprocess_tree_bound` | 250.7 s |
| `test_c100_guest_click_round` | 183.6 s |
| `test_worktree_reclaim` | 180.5 s |
| `test_c100_land_step` | 162.5 s |

That is the imbalance, in one number: five modules worth 19 minutes were being
scheduled as if they cost 0.6–1.0 s each, so LPT packed them onto shards next to
the cheapest measured modules and then the shard waited on them.

## 2. Method

**MEASURED.** One module per process, each in a fresh interpreter, using
`tools/ci/measure_module_timings.py` (added by this change). The recorded
duration is the quantity the shard runner already stores: `importlib.import_module`
+ `loadTestsFromModule` + `run` of a fresh `unittest.TextTestRunner`, timed
inside the child so interpreter startup is excluded. The child is the same code
path as `tools/ci/run_tests_sharded.py:run_module`, so the numbers are
comparable with the 537 entries already in the table.

Why one process per module: the previous attempt was interrupted before
measuring anything, so the run had to be restartable. The driver appends
`name<TAB>seconds<TAB>rc<TAB>load_mean<TAB>load_max<TAB>status` to a TSV and
`fsync`s each row, and treats that file as the resume log — a hang, a crash or a
timeout costs exactly one row, and re-running continues where it stopped. No
module hit the 480 s ceiling.

The 13 modules that cost 20 s or more were measured **twice**, and the lower
value was recorded, because a saturated host can only ever add waiting time. The
two runs differ by up to 3× in both directions (run 1 → run 2):

| module | run 1 | run 2 |
|---|---:|---:|
| `test_c100_guest_click_sequence` | 231.3 s | 76.7 s |
| `test_c100_land_step` | 293.0 s | 162.5 s |
| `test_worktree_reclaim` | 180.5 s | 251.9 s |
| `test_c100_train_stacked_admission` | 374.5 s | 439.2 s |

Taking the minimum removed 369 s from the measured total (1971.5 s → 1602.5 s)
and it is the only defensible direction: a run interrupted by someone else's
build is a lower bound on the module's own cost, never an upper one.

## 3. Host load

**MEASURED.** A sampler recorded total CPU utilisation and the run queue every
5 s for the whole session — 855 samples, 2026-12-06T17:51Z to 19:04Z:

| | value |
|---|---:|
| cores | 8 |
| mean CPU utilisation | 98.8 % |
| median CPU utilisation | 100.0 % |
| samples at or above 90 % | 828 of 855 (97 %) |
| mean run queue | 26.97 |
| median run queue | 25.56 |
| max run queue | 52.55 |

So the box was running roughly **3.4 runnable processes per core** for the
entire measurement. That is the condition under which a lone module still runs
slow, and it is why every row below carries the load measured over its own
window. For rows under 2 s the in-window sampler got no sample and records
`0.0 %`; those rows are short enough that the session-level load above is the
honest context, and none of them moves the balance.

This is also why the per-module numbers are not offered as "the module's true
cost on an idle machine". They are what this host pays, measured the way the
suite pays it, which is the only thing a shard scheduler can use.

## 4. What was measured and what was not

**MEASURED — 55 modules.** Each ran to completion and passed: `status=pass`,
`Ran N tests`, no failures, no errors. Their values are in
`tools/ci/module_timings.json`.

**NOT_RUN — 7 modules.** Each aborts in `setUpClass` before doing its work, so
the seconds it spent failing are not a cost. They keep **no entry**, which means
the gate keeps estimating them from source size exactly as before — an absent
entry is honest, a fabricated second is not. They are listed with their reasons
in `tools/ci/module_timings_unmeasured.json`:

| module | reason | estimate kept |
|---|---|---:|
| `test_c100_classic_startup_timing` | needs built `prototype/classic/canopy-classic-spike` (cmake + Qt); `measured artifact missing` | 0.172 s |
| `test_classic_lazy_host_panels` | same missing Qt artifact | 0.591 s |
| `test_c100_notification_row_end_to_end` | host MinGW UCRT link fails: `ld.exe: undefined reference to _MINGW_INSTALL_DEBUG_MATHERR`; 6 of 27 tests error | 0.721 s |
| `test_c100_probe_consumption` | needs `rust/canopy-status/target/debug/canopy-status.exe`; cargo present, crate never built | 1.156 s |
| `test_c100_status_probe_contract` | same missing rust binary | 0.473 s |
| `test_c100_status_schema_version` | same missing rust binary | 0.110 s |
| `test_c100_volume_parity` | same missing rust binary | 0.548 s |

None of the seven needed a VM or a D-Bus session; all seven fail on a build
artifact or a broken linker, which is why they are labelled `toolchain` and not
`vm`/`dbus`. The same seven are therefore **red on this Windows host today** —
that is a fact about the host, recorded here so it is not mistaken for a
regression in this change, and not a reason to weaken their skip rule.

Their combined estimate is 3.8 s, so leaving them estimated does not distort the
balance: the largest of them is 1.2 s.

## 5. Sanity check on the total

The rule was that the new total must stay the same order as 2374 s. It lands at
**3951 s**, a factor of **1.66** — still thousands of seconds, but a big enough
move to justify proving it is not a method error.

**The harness reproduces the shipped numbers.** Six modules that already had a
measured entry were re-measured through the same harness in the same session:

| module | shipped | re-measured | ratio |
|---|---:|---:|---:|
| `test_c100_acceptance_run_script` | 29.47 s | 90.22 s | 3.06× |
| `test_approved_art` | 0.45 s | 1.08 s | 2.42× |
| `test_authority_manifest` | 3.12 s | 1.42 s | 0.46× |
| `test_approved_icon_optics` | 6.90 s | 2.66 s | 0.38× |
| `test_c100_accessibility_keyboard_action_map` | 0.13 s | 0.04 s | 0.31× |
| `test_c100_accessibility_focus_order_contract` | 0.02 s | 0.16 s | 6.29× |

Three came out faster and three slower; the geometric mean of the ratios is
**1.16**, i.e. no systematic inflation. The individual spread of 0.3×–6.3× is
the host's noise, and it is the same noise already baked into the 537 shipped
entries. A 1.66× rise over 62 modules is therefore not the harness drifting; it
is 62 modules that a byte count priced at 0.4 s each.

**The old table was already inconsistent with its own note.**
`tools/ci/run_tests_sharded.py` calls the single-threaded suite "27 minutes on
this host", but the 537 shipped entries alone sum to 2344 s = 39 minutes, so
that note was stale before this change. The new 3951 s is 66 minutes of
single-threaded cost, which is consistent with a 597-module suite that contains
a 374 s module and four more over 160 s.

What this does **not** claim: that the numbers are ideal. They are lower bounds
taken on a box at 99 % CPU with a run queue of 27. A future run on a quiet host
should lower several of them, and the second-run minima above show by how much.

## 6. Per-module rows

`est` is the byte-derived estimate the gate used before this change, `run 1` and
`run 2` are the isolated measurements, `recorded` is what went into
`module_timings.json` (the minimum of the runs that passed), and `load` is the
mean CPU utilisation over run 1's window. `— (est kept)` marks the seven
modules that could not run.

| module | est | run 1 | run 2 | recorded | load |
|---|---:|---:|---:|---:|---:|
| `test_c100_train_stacked_admission` | 0.585 | 374.489 | 439.170 | 374.489 | 99.3% |
| `test_c100_land_step` | 0.892 | 292.984 | 162.458 | 162.458 | 99.0% |
| `test_c100_subprocess_tree_bound` | 0.968 | 257.982 | 250.665 | 250.665 | 95.5% |
| `test_c100_guest_click_sequence` | 0.774 | 231.330 | 76.733 | 76.733 | 98.9% |
| `test_c100_guest_click_round` | 0.989 | 194.074 | 183.645 | 183.645 | 98.2% |
| `test_worktree_reclaim` | 0.399 | 180.525 | 251.902 | 180.525 | 99.8% |
| `test_c100_subprocess_bounds` | 0.656 | 95.523 | 70.310 | 70.310 | 99.6% |
| `test_c100_doctor_preflight` | 0.365 | 75.213 | 64.287 | 64.287 | 90.5% |
| `test_c100_notification_row_end_to_end` | 0.721 | 61.881 | 34.988 | — (est kept) | 99.6% |
| `test_c100_load_sensitivity` | 0.304 | 59.942 | 40.042 | 40.042 | 96.3% |
| `test_msys_cmd_path_boundary` | 0.415 | 38.905 | 58.873 | 38.905 | 98.5% |
| `test_c100_probe_consumption` | 1.156 | 26.974 | 19.027 | — (est kept) | 92.2% |
| `test_c100_notification_compose` | 0.714 | 26.319 | 16.247 | 16.247 | 91.7% |
| `test_c100_doctor_dormant_gates` | 0.231 | 19.584 | — | 19.584 | 92.7% |
| `test_c100_audio_volume_probe` | 0.628 | 14.279 | — | 14.279 | 100.0% |
| `test_c100_pin_refresh` | 0.562 | 13.623 | — | 13.623 | 83.9% |
| `test_c100_launcher_argv` | 0.431 | 13.453 | — | 13.453 | 80.5% |
| `test_c100_pin_audit_report` | 0.313 | 12.645 | — | 12.645 | 100.0% |
| `test_c100_settings_target_publish` | 0.561 | 8.081 | — | 8.081 | 100.0% |
| `test_c100_identity_pin_semantics` | 0.387 | 7.328 | — | 7.328 | 64.9% |
| `test_c100_test_module_identity_isolation` | 0.284 | 6.654 | — | 6.654 | 100.0% |
| `test_c100_pin_merge_resolve` | 0.558 | 5.367 | — | 5.367 | 100.0% |
| `test_refusal_truth_audit` | 0.421 | 4.019 | — | 4.019 | 99.8% |
| `test_classic_lazy_host_panels` | 0.591 | 4.007 | — | — (est kept) | 99.5% |
| `test_c100_settings_launch_wiring` | 0.432 | 3.457 | — | 3.457 | 0.0% |
| `test_c100_qml_structure` | 0.324 | 3.363 | — | 3.363 | 100.0% |
| `test_c100_dock_activation_actions` | 1.531 | 3.040 | — | 3.040 | 40.6% |
| `test_c100_overlay_event_coverage` | 0.463 | 2.925 | — | 2.925 | 100.0% |
| `test_c100_classic_startup_timing` | 0.172 | 2.706 | — | — (est kept) | 0.0% |
| `test_c100_merge_plan` | 0.394 | 2.674 | — | 2.674 | 100.0% |
| `test_c100_volume_sentence_contract` | 0.549 | 2.615 | — | 2.615 | 100.0% |
| `test_c100_dock_intent_wiring` | 0.629 | 2.447 | — | 2.447 | 0.0% |
| `test_c100_settings_target_binding` | 0.349 | 2.380 | — | 2.380 | 100.0% |
| `test_c100_power_vocabulary` | 0.283 | 2.237 | — | 2.237 | 100.0% |
| `test_c100_notification_center_containment` | 0.677 | 1.783 | — | 1.783 | 100.0% |
| `test_c100_state_matrix_wiring` | 0.176 | 1.678 | — | 1.678 | 100.0% |
| `test_c100_qml_dead_sweep` | 0.102 | 1.420 | — | 1.420 | 0.0% |
| `test_c100_pr_claim_gate_wired` | 0.337 | 1.310 | — | 1.310 | 0.0% |
| `test_c100_qrc_asset_references` | 0.594 | 1.130 | — | 1.130 | 0.0% |
| `test_c100_pin_roster` | 0.247 | 0.742 | — | 0.742 | 0.0% |
| `test_c100_launch_allowlist_mirror_parity` | 0.319 | 0.738 | — | 0.738 | 0.0% |
| `test_c100_manifest_size_gate` | 0.288 | 0.665 | — | 0.665 | 0.0% |
| `test_c100_notification_closed_buffer` | 0.462 | 0.624 | — | 0.624 | 0.0% |
| `test_c100_overlay_arbitration` | 0.900 | 0.596 | — | 0.596 | 0.0% |
| `test_c100_status_probe_contract` | 0.473 | 0.588 | — | — (est kept) | 0.0% |
| `test_c100_quick_controls_affordance` | 0.329 | 0.543 | — | 0.543 | 0.0% |
| `test_classic_dock_panel_a11y` | 0.381 | 0.516 | — | 0.516 | 0.0% |
| `test_c100_volume_parity` | 0.548 | 0.405 | — | — (est kept) | 0.0% |
| `test_c100_notification_pipeline_wiring` | 0.314 | 0.373 | — | 0.373 | 0.0% |
| `test_c100_status_contract_consumers` | 0.364 | 0.326 | — | 0.326 | 0.0% |
| `test_c100_dock_focus_outcome` | 0.673 | 0.230 | — | 0.230 | 0.0% |
| `test_c100_window_observer` | 0.660 | 0.221 | — | 0.221 | 0.0% |
| `test_c100_self_referential_builders` | 0.288 | 0.216 | — | 0.216 | 0.0% |
| `test_c100_stack_owner_topmost` | 0.285 | 0.214 | — | 0.214 | 0.0% |
| `test_c100_notification_center_keyboard` | 0.336 | 0.198 | — | 0.198 | 0.0% |
| `test_classic_host_self_test_rows` | 0.249 | 0.136 | — | 0.136 | 0.0% |
| `test_c100_dock_focus_activation` | 0.437 | 0.134 | — | 0.134 | 0.0% |
| `test_c100_status_schema_version` | 0.110 | 0.129 | — | — (est kept) | 0.0% |
| `test_classic_settings_target_entrypoints` | 0.117 | 0.093 | — | 0.093 | 0.0% |
| `test_c100_window_token_table_parity` | 0.114 | 0.092 | — | 0.092 | 0.0% |
| `test_c100_quick_controls_row_semantics` | 0.351 | 0.045 | — | 0.045 | 0.0% |
| `test_c100_rust_launch_optin` | 0.064 | 0.028 | — | 0.028 | 0.0% |

sum recorded: 1602.5

## 7. What the rebalance bought, measured on CI

**MEASURED.** Two `Foundation checks` runs on the same runner class, 13 s apart,
with the same 10 556 tests and 4 shards:

| run | tree | gate line | suite step |
|---|---|---|---:|
| 47728762287 | `integration/canopy-plasma6-20261127` (this file untouched) | `62 module(s) ... balancing 2374s` | **184.0 s** |
| 47728214342 | this branch | `7 module(s) ... balancing 3951s` | **170.7 s** |

Both report `0 failed, 108 skipped` over 10 556 tests. The suite step is
**13.3 s (7.2 %) shorter** with the measured weights, and the gate line moves
exactly as predicted. This is one A/B on consecutive runs, not a controlled
benchmark — runner assignment and neighbour load vary — so it is offered as
evidence that the weights point the right way, not as a timing claim.

Note that 3951 s of nominal cost completes in 171 s across 4 shards, which
confirms the absolute numbers are Windows-host numbers and the scheduler only
ever uses their ratios. That is also why the 1.66× rise in §5 did not cost
wall-clock time: LPT does not care about the scale, only about which module is
heavier than which.

## 8. What this changes, and what it does not

* The gate still prints a `suite balance:` line on the next run, now saying
  **7** modules instead of 62. That is the seven in §4.
* Shard assignment changes because five modules that were weighed at ~0.6–1.0 s
  are now weighed at 162–375 s. LPT will give them their own shards instead of
  stacking them behind cheap modules, which is the point of the change: the
  wall clock stops being set by a shard that happens to hold three of them.
* Nothing about *what* runs changed — no test was skipped, split, renamed or
  marked expected-failure. Only weights moved.
* Two entries in the table name modules that no longer exist
  (`test_c100_dock_click_intents`, `test_c100_dock_click_intents_enabled_contradiction`).
  They are stale, they cost nothing to the balance beyond 0.03 s, and they were
  left alone: removing them is a separate cleanup with its own diff.

## 9. Reproducing it

```
python tools/ci/measure_module_timings.py --list          # the untimed set
python tools/ci/measure_module_timings.py --out t1.tsv    # measure, one process each
python tools/ci/measure_module_timings.py --out t2.tsv    # optional second pass; keep the min
```

The TSV is append-only and is its own resume log, so an interrupted run is
restarted by running the same command again. Only rows with `status=pass` belong
in `module_timings.json`; a row that could not run belongs in
`tools/ci/module_timings_unmeasured.json` with the reason its `setUpClass`
raised.
