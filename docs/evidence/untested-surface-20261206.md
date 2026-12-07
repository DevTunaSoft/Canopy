# Untested surface, by reference analysis — 2026-12-06

Base commit: `a32503bc` (`Merge pull request #1217`), the trunk this lands on.
The analysis was first written against `06b0880a`; every count below was
re-derived on `a32503bc` on 2026-12-07 in a worktree with trunk merged in and
only this change applied. The last section lists each figure that moved, the
command that produced it, and what could not be re-run here.

No merge, no lander, no lock, no VM; `.github/` and `DockTile.qml` untouched.

## Method, and what it is not

Three signals over the shipped tree, in increasing strength:

1. **filename** — `<Name>.qml`, `<name>.py`, `<crate>` mentioned in any
   `tests/test_*.py` (the only modules `tools/ci/run_tests_sharded.py:73-84`
   and `python -m unittest discover -s tests` discover).
2. **inner symbol** — a QML `id`, `objectName` or `function` declared *inside*
   the file, counted in a test that also names the file; for Python, the
   module path (`canopy_features.pkg.mod`) appearing in a test.
3. **import reachability** — parse every `import` / `from … import` in
   `tests/`, then transitively through `canopy_features/`, `canopy_core/` and
   `tools/`; a module is test-reachable when a `tests/test_*.py` root reaches
   it. Relative imports are resolved against the importing package here, so
   re-exports in `__init__.py` count as references. Suites that a test loads by
   path (`loader.discover` on a `tools/` directory) are *not* followed: that is
   a runtime entry, not an import edge, and it is why signal 3 understates
   reachability for the bridge-covered directories — see rows 4–6.

**A textual reference is not coverage.** A test that names a file may only
assert its presence in a `.qrc` or that a deleted function stays deleted; a
module reached through an import may have one of its forty functions executed.
Signal 3 is the strongest thing available without instrumentation, and it still
proves reachability, not execution. Nothing in this document claims executed
line coverage.

## Counts

Numbers are for `a32503bc` **without** this change's new module, so they
describe the surface it was written to close.

| Surface | Files | Named in a test | Import-reachable from `tests/` | Zero reference at all |
|---|---|---|---|---|
| `prototype/classic/*.qml` | 14 | 14 | 14 (every file is in the classic target's `QML_FILES`, `prototype/classic/CMakeLists.txt:17`) | 0 |
| `canopy_features/**/*.py` | 238 (224 not `__init__`, 14 packages) | 233 | **228** | **5**, of which **3 are unobserved** |
| `rust/*/Cargo.toml` | 6 crates | 6 | **5** (in-crate `tests/` targets) | 0 |

The 238 files split exactly: 228 import-reachable + 5 named-but-not-imported
+ 5 with no reference = 238. The five with no reference are
`launcher/native_launcher_search`, `notifications/daemon_owner`,
`notifications/tray_interaction`, `session_recovery/logind_upower` and
`session_recovery/native_integration`. The last two are exercised on trunk by
`tools/session_recovery/test_contracts.py`, which the orphan bridge now loads,
so only the first three are unobserved as well as unimported — those are the
three this change covers.

Suite-wide: 609 discovered modules before this module, 610 with it; 13 non-test
support modules sit beside them under `tests/`; the suite carries 890
`canopy_features.` mentions before this module and 893 after.
`rust/canopy-launch-capi` is the one crate with no test target of any kind:
`src/capi.rs`, the `extern "C"` boundary, exists only in that crate and is
built only when `CANOPY_RUST_LAUNCH=ON`
(`prototype/classic/CMakeLists.txt:132`), which is OFF by default. It is
listed, not ranked, because it is not shipped by default.

Per-file QML reference strength (`tests` naming the file / of those, naming an
inner `id`, `objectName` or `function`), weakest first — this is the QML risk
ordering, not a coverage figure:

| QML | file refs | inner-symbol refs | lines |
|---|---|---|---|
| `WindowActivationIndicators.qml` | 4 | **0** | 26 |
| `Theme.qml` | 14 | **0** (declares no id/objectName) | 23 |
| `FolderTile.qml` | 4 | 3 | 60 |
| `ClockLabel.qml` | 5 | 4 | 60 |
| `Wallpaper.qml` | 7 | 7 | 125 |
| `ShellMenuBar.qml` | 9 | 9 | 140 |
| `ShellMenuPopupSet.qml` | 13 | 9 | 490 |
| `PreviewWindow.qml` | 23 | 19 | 836 |
| `DockTile.qml` | 32 | 21 | 78 |
| `SettingsPanel.qml` | 26 | 25 | 1256 |
| `NotificationCenter.qml` | 27 | 26 | 1274 |
| `QuickControlsOverlay.qml` | 30 | 29 | 1274 |
| `LauncherOverlay.qml` | 36 | 34 | 888 |
| `Main.qml` | 80 | 70 | 631 |

`WindowActivationIndicators.qml` is the weakest shipped QML: its four tests
assert that removed projections are still absent
(`tests/test_c100_qml_dead_sweep.py:80-110`) and that its qrc line exists; no
test asserts a value it projects. It is not closed here — the three Python
modules below are worse.

## Ranked untested, with why

Risk axes: **U** appears in a user-visible path (click target / shortcut /
panel), **S** holds state, **T** parses untrusted input. A file scores high only
if nothing in the discovered suite would notice it breaking.

| # | File | Lines | U | S | T | In-suite callers | Why it ranks here |
|---|---|---|---|---|---|---|---|
| 1 | `canopy_features/launcher/native_launcher_search.py` | 191 | launcher search panel (`canopyLauncherSearch`) | no | **yes** — TSV wire, desktop ids, titles, hostile scalars | **none** | Its ranking decides which row the user clicks and therefore which binary launches. Zero references anywhere in `tests/`; the only exercise is `scratch/native_launcher/verify_native_launcher_search.py` (7 methods), which no discovery run reaches, and `docs/NATIVE_LAUNCHER_SEARCH.md:61` reports its result as a test count. |
| 2 | `canopy_features/notifications/daemon_owner.py` | 195 | notification center availability | **yes** (probe budget, established owner) | **yes** — host-supplied `Mapping` | **none** | The only thing between a foreign `org.freedesktop.Notifications` owner and a "single upstream owner" claim. Zero refs in `tests/`; its 7 methods (`DaemonOwnerProofTests`) sit in `scratch/native_notifications/tests/test_m3_contracts.py`, which is not discovered. |
| 3 | `canopy_features/notifications/tray_interaction.py` | 173 | tray `OPEN_CENTER` / `DISMISS` / `ACTIVATE` | **yes** (accepted/refused counters, last action) | **yes** — host-supplied `Mapping` | **none** | Allowlist gate for tray actions. Same shape as #2; its 6 methods (`TrayInteractionTests`) sit in the same undiscovered module. |
| 4 | `canopy_features/app_isolation/{contract,policy,upstream}.py` | 436/137/141 | sandbox launch decision | no | **yes** — isolation descriptors | the orphan bridge, since it landed | **Closed by discovery.** Highest stakes on the list (privileged/home-write refusals), but a real 187-line contract test exists in `tools/lacos_app_isolation/test_app_isolation_contract.py`; the hole was discovery, not the test. **O3** in `docs/evidence/orphan-gates-20261206.md:137`; the bridge closes it on trunk. |
| 5 | `canopy_features/session_recovery/{contracts,logind_upower,native_integration}.py` | 367/184/189 | suspend/resume recovery state | **yes** | **yes** | the same bridge | Read-only recovery contract; exercised by `tools/session_recovery/test_contracts.py`, which the bridge now discovers. |
| 6 | `canopy_features/atomic_updates/fixture.py` | 221 | no | no | committed fixtures | the same bridge | Fixture gate; **O4** in the same doc. Discovered by the bridge. |
| 7 | `canopy_features/immutable_install/__init__.py` | 29 | no | no | no | n/a | Re-export only; the executor it names is tested by `tests/test_lacos_immutable_install_executor.py`. No behaviour to test. |
| 8 | `rust/canopy-launch-capi/src/capi.rs` | 110 (crate 131) | dock launch (when `CANOPY_RUST_LAUNCH=ON`) | no | C strings | none | No test target in the crate and no test names it. Opt-in build, OFF by default, so not shipped. |

Rows 4–6 were written as **orphan gates**: the suite was green because nothing
in it imported the module, and the only test lived in a directory discovery
never visits. On `a32503bc` that is no longer true — the wave-2 change landed
`tests/test_c100_orphan_contract_bridge.py`, which discovers all three suites
by path (`python -m unittest tests.test_c100_orphan_contract_bridge` → `Ran 87
tests, OK`; see `docs/evidence/untested-surface-wave2-20261206.md`). They stay
in the table for the ordering, not as open holes. Rows 1–3 still have no test
anywhere, in or out of the suite — that is the `files_escape` shape: a shipped
file that is unreachable *and* unobserved at the same time, and the reason this
module exists.

## What I closed

`tests/test_c100_untested_surface_contracts.py` — three tests, one per row 1–3,
each asserting the one refusal that makes the module safe plus the value it
returns when it accepts. No smoke imports, no "asserts nothing".

| Test | Asserts | Mutation that makes it fail (applied, run, reverted) |
|---|---|---|
| `test_search_refuses_a_forged_app_id_and_keeps_the_catalog_index` | `../../bin/sh.desktop` is refused; a matching row reports its **catalog** index | `if DESKTOP_ID.fullmatch(app_id) is None:` → `if False:` → `AssertionError: NativeSearchError not raised` |
| `test_owner_proof_refuses_a_second_owner_and_never_echoes_the_report` | first owner accepted → `single_upstream_owner`; a second owner refused; a hostile `owner_comm` never reaches `state()` | `if owner is None or (self._established and owner != self._owner):` → `if owner is None:` → `AssertionError: 'accept' != 'refused'` |
| `test_tray_requires_exact_true_acknowledgement_and_bounds_the_budget` | `acknowledged: 1` is refused (identity, not truthiness); the second observation is refused by the budget; counters are `(1, 2)` | `if seen["acknowledged"] is not True:` → `if not seen["acknowledged"]:` → `AssertionError: 'accept' != 'refused'` |

Verification, all at `a32503bc` + this module, one command at a time:

```
python -m unittest tests.test_c100_untested_surface_contracts      # Ran 3 tests, OK
python -m unittest tests.test_c100_suite_duration_budget tests.test_c100_pin_audit   # Ran 47, OK
python -m unittest tests.test_c100_pin_audit_live                  # Ran 17, OK
python -m unittest tests.test_c100_pin_kind_contract               # Ran 9, OK
python -m unittest tests.test_c100_load_sensitivity                 # Ran 27, OK
```

Counted cost (`tests/test_c100_suite_duration_budget.py`'s own AST measure,
`ModuleCost(name='test_c100_untested_surface_contracts.py', test_methods=3,
code_lines=30)`): **30 code lines, 3 test methods**. At `a32503bc` the suite was
95,819 / 95,884 lines and 10,625 / 10,630 methods, i.e. **65 lines and 5
methods** of headroom; with this module it is 95,849 / 95,884 and 10,628 /
10,630, i.e. **35 lines and 2 methods** left. The 30 lines sit inside the 65,
so nothing was reclaimed to make room.

No pin was touched: `python tools/qa/pin_audit.py check` reports `6 pin kind(s),
50 pin(s)`, **50 match, 0 stale, 0 source-missing**, and `test_c100_pin_audit`
passes. The wider inventory is 74 pins: 50 recomputed by the audit and 24
rostered as not recomputed in `tests/test_c100_pin_audit_live.py` (2 git-blob,
16 sha256, 2 text-sha256, 3 unverified, 1 rendered-half-sha256). Every one of
those gaps pre-dates this change.

## Not closed, in the order they should be

1. `WindowActivationIndicators.qml` — one test that asserts a projected value
   (`runningApps`/`activeApps` under a trusted vs untrusted state object) would
   cover the 0-inner-symbol hole; it needs a QML harness, not more source grep.
2. `rust/canopy-launch-capi` — one `tests/capi.rs` that round-trips a decision
   through the C ABI. It needs the crate built by default or by CI, which is a
   separate decision from adding the test.
3. `session_recovery/logind_upower` and `native_integration` — observed, but
   only through the path-loaded bridge suite, so a plain `discover -s tests`
   run without `load_tests` still does not import them. Worth a direct
   `tests/test_*.py` import if the bridge is ever removed.

## What was re-derived at `a32503bc`

The left column is what the original analysis recorded on `06b0880a`; the right
column is measured today on `a32503bc`, with this change applied where noted.

| figure | at `06b0880a` | at `a32503bc` | command |
|---|---|---|---|
| discovered test modules | **597** | **609** (610 with this module) | `ls tests/test_*.py \| wc -l` |
| non-test support modules under `tests/` | **12** | **13** | `ls tests/*.py \| grep -vc '^test_'` |
| `canopy_features.` mentions in tests | **888** | **890** (893 with this module) | `grep -rho 'canopy_features\.' tests \| wc -l` |
| `canopy_features/**/*.py` files | **238 (224 not `__init__`)** | **238 (224 not `__init__`, 14 packages)** | `find canopy_features -name '*.py' \| wc -l` |
| import-reachable / zero-reference | **223 / 7** | **228 / 5 (3 unobserved)** | one-off `ast` walker implementing section 1; not committed, see the note below the table |
| QML files | 14 | **14** | `ls prototype/classic/*.qml \| wc -l` |
| `PreviewWindow.qml` lines | 764 | **836** | `wc -l` + 1 |
| `LauncherOverlay.qml` lines | 882 | **888** | same |
| `SettingsPanel.qml` lines | 1254 | **1256** | same |
| `QuickControlsOverlay.qml` lines | 1270 | **1274** | same |
| `CANOPY_RUST_LAUNCH` option line | 131 | **132** | `grep -n CANOPY_RUST_LAUNCH prototype/classic/CMakeLists.txt` |
| suite lines | 95,769 / 95,884 | **95,819 → 95,849 / 95,884** | `collect_suite_cost()` |
| suite methods | 10,544 / 10,630 | **10,625 → 10,628 / 10,630** | same |
| new module cost | 30 lines / 3 methods | **30 lines / 3 methods** (unchanged) | `ModuleCost` from `collect_suite_cost()` |
| pin kinds / pins | 6 / 48 | **6 / 50, 50 match** | `python tools/qa/pin_audit.py check` |
| bridge-covered orphan suites | not discovered | **discovered, `Ran 87 tests, OK`** | `python -m unittest tests.test_c100_orphan_contract_bridge` |

Row line counts are `wc -l` plus one, the same convention the original table
used, so the numbers stay comparable.

Four figures in the 2026-12-06 draft did not survive re-measurement on its own
base: it reported 598 discovered modules (the tree has 597), 30 non-test
support modules (12), 891 `canopy_features.` mentions (888) and 222 reachable
modules (223 by the rule in section 1). The corrections are in the left column
above; the ranking they support — rows 1–3 with no reference anywhere — is
unchanged.

The reachability figure comes from a one-off script, not from a shipped tool:
`ast.parse` every `tests/test_*.py`, take `Import`/`ImportFrom` targets, resolve
each dotted name to `canopy_features/<path>.py` or `<pkg>/__init__.py`, follow
those files' imports transitively, and intersect the closure with the module
universe. It is not committed because it is analysis scaffolding, and the
budget counts `tests/` only — the definition above is enough to rebuild it in
fifty lines.

The inner-symbol column is measured as: test modules whose text contains the
file's basename **and** at least one identifier declared in the file as `id:`,
`objectName:` or `function`. It replaces an earlier column whose rule could not
be reproduced exactly; the ordering is unchanged at the weak end, which is where
the document draws its conclusion.

**NOT_RUN, and why:**

* the three mutation rows above were applied, run and reverted on the original
  worktree, not re-run here: the product sources they patch
  (`DESKTOP_ID.fullmatch`, `DaemonOwnerProof.observe`, the tray acknowledgement
  branch) are byte-identical to the ones measured, so the recorded
  `AssertionError`s carry over. Re-running them means editing product modules,
  which this landing task keeps out of the diff.
* Qt runtime / QML harness — no Qt 6 C++ toolchain on this host; every QML
  number here is a source-reading number.
* guest VM — excluded by the directive.
