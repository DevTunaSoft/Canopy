# Untested surface, by reference analysis — 2026-12-06

Base commit: `06b0880a` (merge of #1195, `fix/orphan-compiled-tests-20261206`).
Worktree: `C:/tmp/untested-surface-20261206`, branch `docs/untested-surface-20261206`.
No merge, no lander, no lock, no VM; `.github/` and `DockTile.qml` untouched.

## Method, and what it is not

Three signals over the shipped tree, in increasing strength:

1. **filename** — `<Name>.qml`, `<name>.py`, `<crate>` mentioned in any
   `tests/test_*.py` (the only modules `tools/ci/run_tests_sharded.py:73-84`
   and `python -m unittest discover -s tests` discover).
2. **inner symbol** — a QML `id`, `objectName` or `function` declared *inside*
   the file, or a Python module path (`canopy_features.pkg.mod`) appearing in a
   test.
3. **import reachability** — parse every `import` / `from … import` in
   `tests/`, then transitively through `canopy_features/`, `canopy_core/` and
   `tools/`; a module is test-reachable when a `tests/test_*.py` root reaches
   it. Relative imports are resolved against the importing package here, so
   re-exports in `__init__.py` count as references.

**A textual reference is not coverage.** A test that names a file may only
assert its presence in a `.qrc` or that a deleted function stays deleted; a
module reached through an import may have one of its forty functions executed.
Signal 3 is the strongest thing available without instrumentation, and it still
proves reachability, not execution. Nothing in this document claims executed
line coverage.

## Counts

| Surface | Files | Referenced by filename or import | Reachable from the discovered suite | No reference at all |
|---|---|---|---|---|
| `prototype/classic/*.qml` | 14 | 14 | 14 (every file is loaded by `Main.qml` or `main.cpp`) | 0 |
| `canopy_features/**/*.py` | 238 (224 not `__init__`) | 235 shipped modules | **222** | **3** |
| `rust/*/Cargo.toml` | 6 crates | 6 | **5** (in-crate `tests/` targets) | 0 |

Suite-wide: 598 discovered modules (plus 30 non-test support modules under
`tests/`), carrying 891 `canopy_features.` mentions.
`rust/canopy-launch-capi` is the one crate with no test target of any kind:
`src/capi.rs`, the `extern "C"` boundary, exists only in that crate and is
built only when `CANOPY_RUST_LAUNCH=ON` (`prototype/classic/CMakeLists.txt:131`),
which is OFF by default. It is listed, not ranked, because it is not shipped by
default.

Per-file QML reference strength (`tests` naming the file / naming an inner
symbol), weakest first — this is the QML risk ordering, not a coverage figure:

| QML | file refs | inner-symbol refs | lines |
|---|---|---|---|
| `WindowActivationIndicators.qml` | 4 | **0** | 26 |
| `Theme.qml` | 14 | **0** (declares no id/objectName) | 23 |
| `FolderTile.qml` | 4 | 3 | 60 |
| `ClockLabel.qml` | 5 | 4 | 60 |
| `Wallpaper.qml` | 7 | 7 | 125 |
| `ShellMenuBar.qml` | 9 | 9 | 140 |
| `ShellMenuPopupSet.qml` | 13 | 9 | 490 |
| `PreviewWindow.qml` | 16 | 13 | 764 |
| `SettingsPanel.qml` | 26 | 25 | 1254 |
| `DockTile.qml` | 32 | 25 | 78 |
| `NotificationCenter.qml` | 27 | 27 | 1274 |
| `QuickControlsOverlay.qml` | 30 | 30 | 1270 |
| `LauncherOverlay.qml` | 35 | 33 | 882 |
| `Main.qml` | 80 | 72 | 631 |

`WindowActivationIndicators.qml` is the weakest shipped QML: its four tests
assert that removed projections are still absent (`tests/test_c100_qml_dead_sweep.py:80-110`)
and that its qrc line exists; no test asserts a value it projects. It is not
closed here — the three Python modules below are worse.

## Ranked untested, with why

Risk axes: **U** appears in a user-visible path (click target / shortcut /
panel), **S** holds state, **T** parses untrusted input. A file scores high only
if nothing in the discovered suite would notice it breaking.

| # | File | Lines | U | S | T | In-suite callers | Why it ranks here |
|---|---|---|---|---|---|---|---|
| 1 | `canopy_features/launcher/native_launcher_search.py` | 191 | launcher search panel (`canopyLauncherSearch`) | no | **yes** — TSV wire, desktop ids, titles, hostile scalars | **none** | Its ranking decides which row the user clicks and therefore which binary launches. Zero references anywhere in `tests/`; the only exercise is `scratch/native_launcher/verify_native_launcher_search.py` (7 methods), which no discovery run reaches, and `docs/NATIVE_LAUNCHER_SEARCH.md:61` reports its result as a test count. |
| 2 | `canopy_features/notifications/daemon_owner.py` | 195 | notification center availability | **yes** (probe budget, established owner) | **yes** — host-supplied `Mapping` | **none** | The only thing between a foreign `org.freedesktop.Notifications` owner and a "single upstream owner" claim. Zero refs in `tests/`; its 7 methods (`DaemonOwnerProofTests`) sit in `scratch/native_notifications/tests/test_m3_contracts.py`, which is not discovered. |
| 3 | `canopy_features/notifications/tray_interaction.py` | 173 | tray `OPEN_CENTER` / `DISMISS` / `ACTIVATE` | **yes** (accepted/refused counters, last action) | **yes** — host-supplied `Mapping` | **none** | Allowlist gate for tray actions. Same shape as #2; its 6 methods (`TrayInteractionTests`) sit in the same undiscovered module. |
| 4 | `canopy_features/app_isolation/{contract,policy,upstream}.py` | 436/137/141 | sandbox launch decision | no | **yes** — isolation descriptors | `tools/lacos_app_isolation` only | Highest stakes on the list (privileged/home-write refusals), but a real 187-line contract test exists in `tools/lacos_app_isolation/test_app_isolation_contract.py`; the hole is discovery, not the test. Already recorded as **O3** in `docs/evidence/orphan-gates-20261206.md:137`. |
| 5 | `canopy_features/session_recovery/{contracts,logind_upower,native_integration}.py` | 367/184/189 | suspend/resume recovery state | **yes** | **yes** | `tools/session_recovery` only | Read-only recovery contract; exercised by `tools/session_recovery/test_contracts.py`, outside discovery. |
| 6 | `canopy_features/atomic_updates/fixture.py` | 221 | no | no | committed fixtures | `tools/lacos_atomic_updates` only | Fixture gate; **O4** in the same doc. |
| 7 | `canopy_features/immutable_install/__init__.py` | 29 | no | no | no | n/a | Re-export only; the executor it names is tested by `tests/test_lacos_immutable_install_executor.py`. No behaviour to test. |
| 8 | `rust/canopy-launch-capi/src/capi.rs` | 110 (crate 131) | dock launch (when `CANOPY_RUST_LAUNCH=ON`) | no | C strings | none | No test target in the crate and no test names it. Opt-in build, OFF by default, so not shipped. |

Rows 4–6 are **orphan gates**: the suite is green because nothing in it imports
the module, and the only test lives in a directory discovery never visits. Rows
1–3 had no test anywhere, in or out of the suite — that is the `files_escape`
shape: a shipped file that is unreachable *and* unobserved at the same time.

## What I closed

`tests/test_c100_untested_surface_contracts.py` — three tests, one per row 1–3,
each asserting the one refusal that makes the module safe plus the value it
returns when it accepts. No smoke imports, no "asserts nothing".

| Test | Asserts | Mutation that makes it fail (applied, run, reverted) |
|---|---|---|
| `test_search_refuses_a_forged_app_id_and_keeps_the_catalog_index` | `../../bin/sh.desktop` is refused; a matching row reports its **catalog** index | `if DESKTOP_ID.fullmatch(app_id) is None:` → `if False:` → `AssertionError: NativeSearchError not raised` |
| `test_owner_proof_refuses_a_second_owner_and_never_echoes_the_report` | first owner accepted → `single_upstream_owner`; a second owner refused; a hostile `owner_comm` never reaches `state()` | `if owner is None or (self._established and owner != self._owner):` → `if owner is None:` → `AssertionError: 'accept' != 'refused'` |
| `test_tray_requires_exact_true_acknowledgement_and_bounds_the_budget` | `acknowledged: 1` is refused (identity, not truthiness); the second observation is refused by the budget; counters are `(1, 2)` | `if seen["acknowledged"] is not True:` → `if not seen["acknowledged"]:` → `AssertionError: 'accept' != 'refused'` |

Verification, all at `06b0880a` + this module:

```
python -m unittest tests.test_c100_untested_surface_contracts      # Ran 3 tests, OK
python -m unittest tests.test_c100_suite_duration_budget tests.test_c100_pin_audit   # Ran 47, OK
python -m unittest tests.test_c100_load_sensitivity                 # Ran 27, OK
```

Counted cost (`tests/test_c100_suite_duration_budget.py`'s own AST measure):
**30 code lines, 3 test methods**. The suite went 95,769 → 95,799 of 95,884
(115 → 85 lines of headroom) and 10,544 → 10,547 of 10,630 methods. The task
brief assumed ~15 lines of headroom; at this commit the measured headroom was
115, so the three tests fit without reclaiming anything. No pin was touched:
`python tools/qa/pin_audit.py check` reports `6 pin kind(s), 48 pin(s)`, 48
`MATCH`, zero mismatch (its three `unverified` and one `rendered-half-sha256`
gap classes pre-date this change), and `test_c100_pin_audit` passes.

## Not closed, in the order they should be

1. `WindowActivationIndicators.qml` — one test that asserts a projected value
   (`runningApps`/`activeApps` under a trusted vs untrusted state object) would
   cover the 0-inner-symbol hole; it needs a QML harness, not more source grep.
2. `app_isolation`, `session_recovery`, `atomic_updates/fixture` — not new
   tests but **discovery**: move or link their `tools/` contract modules under
   `tests/test_*.py`, or extend `run_tests_sharded.py` to a second root. That
   is the honest fix for rows 4–6 and it costs a path, not a budget.
3. `rust/canopy-launch-capi` — one `tests/capi.rs` that round-trips a decision
   through the C ABI. It needs the crate built by default or by CI, which is a
   separate decision from adding the test.
