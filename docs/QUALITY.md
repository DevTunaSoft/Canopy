# Quality gates: what each one proves

This page is checked by `tests/test_c100_quality_page_truth.py`. Every figure
in a table comes from the command in its own row; a cell that says
`unmeasured` means no command in this tree produces that figure, and the page
refuses to carry a remembered one. The gate inventory is generated from the
`gates` array of `python tools/doctor.py --json`, not from prose.

## Measured inventory

| Measure | Value | Command |
|---|---:|---|
| gates under tools/ | 43 | `python tools/doctor.py --json` → `len(.gates)` |
| gates reached from check_foundation.py | 0 | `python tools/doctor.py --json` → `gates` with a non-empty `foundation` list |
| gates reached from a workflow | 8 | `python tools/doctor.py --json` → `gates` with a non-empty `workflow` list |
| gates reached through a CI-run tool | 3 | `python tools/doctor.py --json` → `status=PASS` with no direct workflow or foundation caller |
| gates reached only from tests | 20 | `python tools/doctor.py --json` → `status=WARN`, `tests` non-empty, `tools` empty |
| gates reached only from a tool nothing runs | 6 | `python tools/doctor.py --json` → `status=WARN`, `tools` non-empty |
| gates with no caller | 6 | `python tools/doctor.py --json` → `status=FAIL` |
| reachable shell states | 524 | `python tools/qa/state_matrix.py --format matrix --only missing` → `rows` |
| shell states with a claim | 0 | same command → `COVERED` |
| shell states a command cannot reach | 756 | same command → `IMPOSSIBLE` |
| required PR contexts | unmeasured | no command in this tree reads GitHub branch protection |

`check_foundation.py` calls no gate: it is itself a gate, run by
`foundation.yml`. "Reached from a workflow" counts gates a workflow invokes
directly; "through a CI-run tool" counts gates whose only caller is a tool that
a workflow runs.

## What a verdict means

| Verdict | Meaning | What it does not mean |
|---|---|---|
| PASS | `check_foundation.py`, a workflow, or a tool chain one of those runs references the gate | that the gate passes when executed, or that it covers the defect class it was written for. The doctor reads callers; it does not run them |
| WARN | only tests reference the gate, or only a tool nothing runs does | that the gate is worthless. A test that invokes a gate does enforce it, but only on the tests' fixtures |
| FAIL | no file in `check_foundation.py`, `.github/workflows/`, `tools/**` or `tests/**` references the gate | nothing. The gate is a comment with an exit code |

## The gate inventory

Caller counts come from reading files: an import or a command string. A
mention in a docstring or in this page does not count, because documentation
cannot run a gate.

| Gate | `check_foundation.py` | Workflow | Tool callers | Test callers | Verdict |
|---|---:|---:|---:|---:|---|
| `tools/audit_approved_icon_optics.py` | 0 | 0 | 3 | 1 | PASS |
| `tools/check_art_asset.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/check_authority_manifest.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/check_classic_icon_frame_diff.py` | 0 | 0 | 1 | 3 | PASS |
| `tools/check_five_dock_centering.py` | 0 | 1 | 0 | 1 | PASS |
| `tools/check_foss_evidence.py` | 0 | 1 | 0 | 2 | PASS |
| `tools/check_foundation.py` | 0 | 1 | 0 | 3 | PASS |
| `tools/check_icon_set.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/check_provenance_links.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/check_screenshot.py` | 0 | 1 | 0 | 1 | PASS |
| `tools/check_shell_pack.py` | 0 | 0 | 0 | 12 | WARN |
| `tools/check_visual_lock.py` | 0 | 0 | 0 | 2 | WARN |
| `tools/check_visual_region_identity.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/check_wallpaper.py` | 0 | 0 | 1 | 3 | PASS |
| `tools/mint_acceptance_report_gate.py` | 0 | 0 | 1 | 1 | WARN |
| `tools/protected_asset_guard.py` | 0 | 1 | 1 | 4 | PASS |
| `tools/validate_five_production_icons.py` | 0 | 1 | 1 | 2 | PASS |
| `tools/kinoite/validate_evidence.py` | 0 | 0 | 0 | 0 | FAIL |
| `tools/lacos_app_isolation/run_contract_checks.py` | 0 | 0 | 0 | 0 | FAIL |
| `tools/lacos_atomic_updates/fixture_gate.py` | 0 | 0 | 0 | 0 | FAIL |
| `tools/lacos_backup_recovery/run_contract_checks.py` | 0 | 0 | 0 | 0 | FAIL |
| `tools/lacos_software_center/check_center.py` | 0 | 0 | 0 | 0 | FAIL |
| `tools/lacos_software_center/check_pointers.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/lacos_sources/check_sources.py` | 0 | 0 | 0 | 0 | FAIL |
| `tools/native/templates/verify.sh` | 0 | 0 | 4 | 3 | WARN |
| `tools/qa/acceptance_bundle.py` | 0 | 0 | 1 | 4 | WARN |
| `tools/qa/canopy_release_gate.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/classic_build_gate.py` | 0 | 0 | 1 | 0 | WARN |
| `tools/qa/classic_keyboard_accessibility_gate.py` | 0 | 0 | 0 | 4 | WARN |
| `tools/qa/fake_gio_evidence_gate.py` | 0 | 1 | 0 | 1 | PASS |
| `tools/qa/frame_measure.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/mint_acceptance_gate_type_tests.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/mint_smoke_type_guard_tests.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/perf_artifact_bundle_gate.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/perf_evidence_gate.py` | 0 | 0 | 1 | 3 | WARN |
| `tools/qa/perf_snapshot_compare_gate.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/perf_snapshot_digest_verify.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/pin_audit.py` | 0 | 1 | 0 | 3 | PASS |
| `tools/qa/pr_claim_check.py` | 0 | 0 | 0 | 2 | WARN |
| `tools/qa/pr_dependency_gate.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/stale_base_gate.py` | 0 | 0 | 0 | 2 | WARN |
| `tools/qa/state_matrix.py` | 0 | 0 | 0 | 2 | WARN |
| `tools/qa/visual_gate.py` | 0 | 0 | 1 | 1 | WARN |

## What the wired gates prove

| Gate | What it proves | What it does not prove |
|---|---|---|
| `check_foundation.py` | the required documents exist and are non-empty, local Markdown links resolve, and the README tagline is present | that any code compiles or runs |
| `check_foss_evidence.py` | the required licence and SBOM evidence files exist, are non-empty, and carry no `UNKNOWN` marker | that every dependency licence is known |
| `protected_asset_guard.py` | the bytes and byte counts of the pinned Classic assets equal their recorded SHA-256 values | that the art is approved, original, licensed or good |
| `check_wallpaper.py` | the default wallpaper bytes equal the pinned approved image | that the image looks right on a real panel |
| `validate_five_production_icons.py` | exactly the five production icon names exist at three densities with pinned digests, and the three frozen names are absent | that a QML file which references an icon finds it |
| `check_screenshot.py` | a capture has the expected dimensions and a valid PNG structure | that the frame shows the state it claims |
| `check_five_dock_centering.py` | the five dock icons are pixel-identical to the frozen frames except where the v3 pack is allowed to differ | that a click on a dock tile launches anything |
| `check_classic_icon_frame_diff.py` | the frozen dock is pixel-identical and the launcher changes only its icons | that the change is optically better |
| `audit_approved_icon_optics.py` | an edge-energy heuristic over the approved PNG masters, recomputed from bytes | that the art is visually approved; the tool itself says it is a heuristic |
| `pin_audit.py` | every discovered visual and asset pin recomputes to its recorded value, and stale pins are reported | why a pin moved, or that the new value was reviewed |
| `fake_gio_evidence_gate.py` | the SYNTHETIC fake-GIO fixture logs match the contracted cases, mappings, refusals and production source hashes | that a real GIO launch, or any installed application, works |

## Gates with no caller

These gates present themselves as gates and nothing runs them. Most are LacOS /
Kinoite contract checks whose product surface this trunk does not build. A
reader who finds one of their names in a PR description has found a statement
no CI job enforces.

| Gate | What it claims to check |
|---|---|
| `tools/kinoite/validate_evidence.py` | Kinoite fetch digests and verbatim quote evidence |
| `tools/lacos_app_isolation/run_contract_checks.py` | synthetic app-isolation contract and evidence file |
| `tools/lacos_atomic_updates/fixture_gate.py` | atomic-update fixtures against the read-only contract |
| `tools/lacos_backup_recovery/run_contract_checks.py` | synthetic backup and recovery contract checks |
| `tools/lacos_software_center/check_center.py` | Software Center presentation and wiring checks |
| `tools/lacos_sources/check_sources.py` | P0 source manifests and fixture pins |

## Defect classes this project has shipped, and what catches each

The classes below are the ones this tree actually produced, not a taxonomy.
`nothing` means no gate on this trunk catches the class; the cost column says
what a reader should assume is unchecked.

| Defect class | Where it bit | Catcher on this trunk | Cost when nothing catches it |
|---|---|---|---|
| A row sentence contradicting its own badge | quick-controls and settings status rows that read one state while the badge beside them showed another | `nothing` for the class. Each fixed row has its own regression test (for example `tests/test_pe099_quick_controls_status_contracts.py`); a new row gets none | the page a user trusts states the opposite of the badge next to it, and CI stays green |
| A state unreachable in the product | #1066 demoted claims whose probe read a child of a hidden root, so the "covered" state never appeared | `nothing`. `tools/qa/state_matrix.py` enumerates declared dimensions; it cannot see that a claim's probe is true while the surface is hidden. The verifier that would demote such claims is in open PR #1066 | the coverage count includes states no user can reach, and their defects stay invisible |
| A declared intent with no handler | top-bar buttons that highlighted on click and painted no menu (PR #889); tile actions whose click opens nothing | `nothing` enumerates declared intents. Tests cover intents that already have a test, not the intent declarations | the control is clickable and does nothing, while a green suite says it was exercised |
| A gate with no caller | every FAIL row above | `tools/doctor.py` `gates` check. It is itself reached only by the acceptance script, which no workflow runs, so the class is caught when a human runs the doctor | a gate reads as enforced in review and fails nothing; every FAIL row above is in that state |
| A test that cannot fail | assertions that restate source text, or read a flag that is true while the thing under test is hidden (#1066) | `nothing`. A tautology is syntactically a test | a green suite proves the code contains the string it contains |
| A test that requires the bug | `tests/test_classic_quick_controls_state.py:730` asserts `return disclosureFor(domain)` is present, so removing the defect fails the suite (PR #1055) | `nothing`; the bug-pinning audit is in open PR #1050 | fixing the bug turns CI red, so the bug is preserved |
| A pin repaired after CI failed | a visual or blob pin refreshed to match the author's own diff, turning the gate into a rubber stamp | `nothing` for provenance. `tools/qa/pin_audit.py check` recomputes every pin and reports drift, and a coordinated refresh passes it | an approved pixel or asset changes without review, and the pin records the new value as if it were the old one |
| An asset referenced but not bundled | a QML `source:` or icon name pointing at a file absent from the built pack | `nothing`. `tools/validate_five_production_icons.py` verifies the PNGs that are present and rejects extras; it does not resolve every reference | a control renders blank at runtime and every asset gate is green |

## The visual gate: measured, and not wired to a workflow

`tools/qa/visual_gate.py` compares two PNG captures on a 64-column grid of mean
luminance and alpha, then applies a thin-defect rule. Constants and fixture
results below come from running it on this tree:

| Constant | Value | What it measures |
|---|---:|---|
| `cell_delta` | 6.0 | a cell changes when mean luminance or alpha moves more than 6 units on 0..255 |
| `max_mean_delta` | 1.0 | mean absolute delta across all cells |
| `max_changed_ratio` | 0.004 | fraction of cells allowed to change |
| `hard_cell_delta` | 32.0 | any single cell above this fails, however few cells changed |
| `min_changed_pixels` | 24 | changed pixels needed before the thin-defect rule fires |
| `pixel_delta` | 8.0 | per-channel or alpha difference that counts a pixel as changed |

| Fixture | Frame | Mean delta | Changed cells | Changed pixels | Verdict |
|---|---|---:|---:|---:|---|
| `thin_line_before/after.png` | 1920x1080 | 0.055556 | 8 | 480 | REGRESSED (`min_changed_pixels`) |
| `block_before/after.png` | 320x180 | 24.479167 | 240 | 6000 | REGRESSED |
| `alpha_before/after.png` | 64x64 | 7.9375 | 256 | 256 | REGRESSED |
| `identical_before/after.png` | 320x180 | 0.0 | 0 | 0 | PASS |

The two-pixel-wide line passes the cell-ratio rule (eight cells of 2304 is
0.003472, under 0.004), the mean limit and the hard-cell limit; only the
thin-defect rule fails it. That rule lives in `visual_gate.py`, not in
`visual_regression.py`, and the gate is invoked only by
`tests/test_c100_visual_gate.py`. So the rule is real and the gate still fails
nothing at merge time. The gate measures pixels, not meaning: it can say two
frames differ, never that either one shows the state the run claimed.

## A green check is not approval

1. A green context says that check ran at that SHA. It does not say the change
   should merge, that a visual is approved, or that a release is authorised.
   Which contexts are required is a GitHub setting this tree cannot read, so
   this page does not name a number of them.
2. A passing offscreen self-test is not evidence that a click works.
   `--self-test-*` invokes the app's own code path under Xvfb; it does not
   deliver a pointer event through the scene, and it cannot see a popup painted
   at zero size.
3. A pin moving is a decision, not a chore. Each pin records a reviewed visual
   input, asset or count; updating it to match your own diff turns the gate into
   a rubber stamp. The PR body should name the pin, its file, the old value, the
   new value and the reason. No gate checks that it did.

## What changed on this page

The history is kept so a reader can tell a correction from a regression.

| Date | Change | PR |
|---|---|---|
| 2026-12-03 | Page rewritten as a hand-counted gate inventory; the count and several rows were prose, not commands | #1055 |
| 2026-12-04 | Doctor gained the reachability audit and the `--json` `gates` array; the page still carried its own smaller list | #1077 |
| 2026-12-04 | State-matrix coverage recounted with the verifier; the page's figure came from a document, not the enumerator | #1066 (open) |
| 2026-12-04 | This rewrite: inventory generated from `doctor.py --json`, every figure carries its command, `unmeasured` where none exists, defect-class table added, and `tests/test_c100_quality_page_truth.py` now fails when a number drifts | this PR |
