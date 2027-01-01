# Quality gates: which one catches what you are about to write

45 gates can fail a Canopy change at this tip. This page says, for each
one, what edit it stops, where it lives, what evidence it reads, and the
defect that put it there. Start from the row that matches your change; a
gate you cannot find here will not protect you.

## Measured inventory

This table is generated from the `gates` array of `python tools/doctor.py --json`, not from prose. `tests/test_c100_quality_page_truth.py` compares every row with the tool and fails when they disagree; `unmeasured` means no command in this tree produces the figure.

| Measure | Value | Command |
|---|---:|---|
| gates under tools/ | 45 | `python tools/doctor.py --json` |
| gates reached from check_foundation.py | 9 | `python tools/doctor.py --json` |
| gates reached from a workflow | 6 | `python tools/doctor.py --json` |
| gates reached through a CI-run tool | 4 | `python tools/doctor.py --json` |
| gates reached only from tests | 20 | `python tools/doctor.py --json` |
| gates reached only from a tool nothing runs | 5 | `python tools/doctor.py --json` |
| gates with no caller | 1 | `python tools/doctor.py --json` |
| required PR contexts | unmeasured | no command in this tree reads branch protection |

## Gate inventory

One row per gate reported by `python tools/doctor.py --json`. Caller columns are the lengths of that gate's lists; the verdict is its status. A `FAIL` gate has no caller anywhere in the tree and must appear here.
SUPERSEDED_POINT_IN_TIME: the Mint acceptance report gate and its QA tools were retired in CDX-IMPL-CORE10B;
their rows are removed from this live inventory and their archived evidence is preserved unchanged.
The disposition is recorded in the architecture table; no archived blob was edited.

| Gate | check_foundation.py | Workflow | Tool callers | Test callers | Verdict |
|---|---:|---:|---:|---:|---|
| `tools/audit_approved_icon_optics.py` | 0 | 0 | 3 | 1 | PASS |
| `tools/check_art_asset.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/check_authority_manifest.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/check_classic_icon_frame_diff.py` | 0 | 0 | 1 | 3 | PASS |
| `tools/check_five_dock_centering.py` | 0 | 1 | 0 | 1 | PASS |
| `tools/check_foss_evidence.py` | 1 | 0 | 1 | 4 | PASS |
| `tools/check_foundation.py` | 0 | 1 | 1 | 11 | PASS |
| `tools/check_icon_set.py` | 0 | 0 | 0 | 2 | WARN |
| `tools/check_provenance_links.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/check_screenshot.py` | 0 | 1 | 0 | 2 | PASS |
| `tools/check_shell_pack.py` | 0 | 0 | 0 | 13 | WARN |
| `tools/check_visual_lock.py` | 0 | 0 | 0 | 2 | WARN |
| `tools/check_visual_region_identity.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/check_wallpaper.py` | 0 | 0 | 1 | 4 | PASS |
| `tools/lacos_app_isolation/run_contract_checks.py` | 1 | 0 | 1 | 1 | PASS |
| `tools/lacos_atomic_updates/fixture_gate.py` | 1 | 0 | 1 | 1 | PASS |
| `tools/lacos_backup_recovery/run_contract_checks.py` | 1 | 0 | 1 | 1 | PASS |
| `tools/lacos_multi_ecosystem/check_multi_ecosystem.py` | 0 | 0 | 0 | 0 | FAIL |
| `tools/lacos_software_center/check_center.py` | 1 | 0 | 1 | 1 | PASS |
| `tools/lacos_software_center/check_pointers.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/lacos_sources/check_sources.py` | 1 | 0 | 1 | 1 | PASS |
| `tools/native/templates/verify.sh` | 0 | 0 | 4 | 6 | WARN |
| `tools/protected_asset_guard.py` | 1 | 0 | 4 | 10 | PASS |
| `tools/qa/acceptance_bundle.py` | 0 | 0 | 1 | 4 | WARN |
| `tools/qa/canopy_release_gate.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/classic_build_gate.py` | 0 | 0 | 1 | 0 | WARN |
| `tools/qa/classic_ime_facility_probe.py` | 0 | 0 | 0 | 2 | WARN |
| `tools/qa/classic_keyboard_accessibility_gate.py` | 0 | 0 | 0 | 6 | WARN |
| `tools/qa/classic_state_gap_probe.py` | 0 | 0 | 0 | 2 | WARN |
| `tools/qa/fake_gio_evidence_gate.py` | 0 | 1 | 0 | 2 | PASS |
| `tools/qa/frame_measure.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/launcher_state_probe.py` | 0 | 0 | 0 | 2 | WARN |
| `tools/qa/perf_artifact_bundle_gate.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/perf_evidence_gate.py` | 0 | 0 | 1 | 3 | WARN |
| `tools/qa/perf_snapshot_compare_gate.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/perf_snapshot_digest_verify.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/pin_audit.py` | 0 | 1 | 2 | 7 | PASS |
| `tools/qa/pr_claim_check.py` | 1 | 0 | 2 | 5 | PASS |
| `tools/qa/pr_dependency_gate.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/size_gate_sweep.py` | 0 | 0 | 0 | 1 | WARN |
| `tools/qa/stale_base_gate.py` | 0 | 0 | 0 | 2 | WARN |
| `tools/qa/state_matrix.py` | 0 | 0 | 2 | 5 | PASS |
| `tools/qa/state_matrix_verify.py` | 1 | 0 | 1 | 1 | PASS |
| `tools/qa/visual_gate.py` | 0 | 0 | 1 | 1 | WARN |
| `tools/validate_five_production_icons.py` | 0 | 1 | 1 | 2 | PASS |

---


Verified against `integration/canopy-plasma6-20261127` `6424af24`, merged into
this branch on 2026-12-08. Every path below resolves at that commit, and every
named constant, command and test module was read there. The **Checked** column
says how far the row was re-derived:

- `tree` — every path and named symbol was read at this commit.
- `tree+run` — the tool was also executed against this tree while writing the
  page, and the numbers it printed are the ones below.
- `wiring` — the workflow text was read; the job itself was not executed here,
  because this change runs no Qt build and no VM.
- `unverified` — the gate exists on the tree, but nothing in this tree runs it
  over the repository, so it cannot fail a change yet. The row says what is
  missing rather than implying protection.

A **gate** here means a check that can fail a pull request or a contributor's
run. A green check is not approval: only `foundation`, `qt-evidence` and
`fake-gio-launch-fixture` are required contexts, and green at a SHA only says
those checks ran there.

**Evidence class** is the column that says what a gate can and cannot see:

| Class | The gate judges | It cannot see |
|---|---|---|
| `source text` | the bytes or AST of a file in this tree | whether the code runs |
| `digest` | a recorded hash against a recomputation | whether the pinned thing is right |
| `fixture` | a checked-in input with a known answer | production input |
| `artifact` | a file some earlier step produced | whether that step was honest |
| `compiled` | a binary this job built and ran | a real desktop or a real click |
| `host` | the machine you are on | the product |

## Group 1 — pure source text

No compiler, no network, no VM. These read files and compare bytes, ASTs or
hashes. They are the gates you can run before you commit.

The suite these run inside is 618 `tests/test_*.py` modules (663 files under
`tests/`). Timing is not re-measured here: the suite's wall clock is printed by
the gate on its `STEP suite` line, and any figure on this page is a historical
note, not a measurement at `6424af24`.

| Gate | Prevents | Lives in | Reads | Motivated by | Checked |
|---|---|---|---|---|---|
| Foundation contract | a required doc deleted or emptied, a relative Markdown link that points at a moved file or escapes the repo root, the README tagline lost, a state-matrix figure that disagrees with the tool, a PR body that contradicts GitHub, or any suite failure | `tools/check_foundation.py` — `python tools/check_foundation.py` | source text: the five required files (`README.md`, `AGENTS.md`, `docs/ARCHITECTURE.md`, `docs/QUALITY.md`, `docs/ROADMAP.md`) and every non-image link, then the suite through `tools/run_tests.py`'s shards plus the FOSS, asset-pin, fault-injection, state-matrix and claim checks | the tool once printed `PASS` while the `foundation` job was red, because it checked only files, tagline and links; `PASS` now requires the suite report and a named failure for every shape it cannot account for | tree |
| FOSS evidence | an edited licence text passing as the real one, a missing NOTICE/SBOM, an SBOM entry marked known without a verified licence | `tools/check_foss_evidence.py`, `tests/test_foss_evidence.py` | source text + digest: file presence, SHA-256 of the verbatim licence texts, JSON `UNKNOWN` markers | added with the FOSS licence, NOTICE and SBOM evidence; the licence texts are pinned by digest so a reworded GPL-2.0 cannot pass as canonical | tree |
| Tools smoke | a tracked tool that does not compile (Python) or parse (shell), a CRLF shell script, a tool with neither a `__main__` guard nor a test | `tests/test_c100_tools_smoke.py` | source text: `compile()` for `.py`, bytes + `bash -n` for `.sh`, the git index for discovery | `tools/qa/guest_launch.sh` landed with CRLF and shebang `#!/usr/bin/env bash\r`; GNU bash died at the first function with `\r: command not found`, while MSYS bash on this host passed it. The gate rejects CRLF rather than trusting `bash -n` | tree |
| Conflict markers | a tracked file left behind as an unresolved merge document, including a workflow GitHub cannot parse at all | `tests/test_c100_no_conflict_markers.py` | source text: column-0 `<<<<<<<` / `>>>>>>>`, and `=======` only while an opener is open | `.github/workflows/rust.yml` carried unresolved markers into the trunk; GitHub reported the lane as a 0 s workflow error, so the job never existed and the Rust gate could not run | tree |
| Pin audit | a pin refreshed in one table but not another, a pin computed with the wrong function, a source that vanished under a pin | `tools/qa/pin_audit.py check` (Pins job, which fails closed if either pin tool is absent) | digest: **6 kinds, 50 pins**, recomputed with the owning test's own function; undeclared gaps are printed as a roster, not silently skipped | one QML or asset edit can invalidate pins in four modules computed four different ways; a refresh was guesswork and a raw digest landed in a projection table. At this tree the tool prints `6 pin kind(s), 50 pin(s)` and exits 0 | tree+run |
| Pin-kind contract | a digest pasted into a table that computes a different kind, and two tables disagreeing about one file | `tests/test_c100_pin_kind_contract.py` (Pins job) | digest: discovers every path-keyed digest table by AST and recomputes each entry with its own function | the wrong-kind mistake "has been made repeatedly: a raw file hash pasted into a projection table, or a projection pasted into a raw table" — either looks like a valid 64-hex digest | tree |
| Protected asset guard | replaced, shortened or symlinked owner artwork, or an unexpected file added to a protected directory | `tools/protected_asset_guard.py verify --root .` and `selftest` (Foundation) | digest: **12 literal** SHA-256 + byte-count pins for two wallpapers, eight icon masters, `DockTile.qml`, `Theme.qml` | a mutable manifest is not proof that the bytes are the approved ones, so the guard compares against literals inside itself and may move only on an owner decision (`docs/PIN_WORKFLOW.md`) | tree |
| Git blob pins | a committed blob changed for the approved manifest, eight approved PNGs, three wallpaper copies or `DockTile.qml` | `tests/test_classic_qt_source.py`, `tests/test_classic_dock_frozen.py` | digest: SHA-1 of `git show HEAD:<path>`, not the working tree | `tests/test_classic_dock_frozen.py` pins the settled dock while launcher work continued; reading `HEAD:` means an uncommitted local edit cannot stand in for the approved blob | tree |
| Visual projection pins | a rendered byte moving in five Classic QML panels | `tests/test_classic_status_a11y.py` — `BASE_VISUAL_PROJECTION_SHA256`, computed by `visual_projection()` | digest: the five files with every `Accessible.*` line and the A11Y-ANNOUNCE block removed, then SHA-256 | an accessibility-only edit must be provably invisible, so the projection strips the a11y lines before hashing; an accessibility change is deliberately outside this pin | tree |
| Rendered-half pins | geometry, colour, label or order moving below the first `visible: opened` line in the two status panels | `tests/test_nd041_native_settings_controls_wiring.py` — `RENDERED_VISUAL_SHA256`, computed by `rendered_visual_half()` | digest: `SettingsPanel.qml` and `QuickControlsOverlay.qml` from `visible: opened` to EOF | the two panels were being wired to host controllers; the pin proves the rendered half stayed byte-identical while the wiring above the boundary changed | tree |
| Overlay order contract | a second stacking authority: a tie, a per-file `z`, a competing rank, a third QML file with a literal rank, or an id that names no QML item | `tests/test_c100_overlay_order_source.py`, plus `test_classic_overlay_order.py`, `test_classic_overlay_focus.py`, `test_c100_overlay_unbound_claims.py`, `test_c100_overlay_event_coverage.py` | source text: parses `classicOverlayOrder()` and `classicOverlayZ()` in `main.cpp`, re-derives the five z values, scans QML for a literal rank | the top-bar menus opened two pixels wide and the button highlighted while nothing appeared; `menuPopupSize()` skipped entries that stay `visible: false` until mapping, and overlays carried their own z and Escape ranks | tree |
| Overlay registry gate | a fifth overlay, or a second declaration of stacking, outside `classicOverlayOrder()` | `tests/test_c100_overlay_registry_gate.py` | source text: the one registry list in `prototype/classic/main.cpp`, checked against every QML overlay that declares rank | the quick controls panel was opened by a QML tree walk that never found `canopyQuickControlsOverlay`, while the C++ bridge found it by name in one call — two quiet, different maps of the same scene | tree |
| Overlay arbitration | two overlays claiming the same stack: a peer-close that stacks instead, a rank that reorders, a tie with no rule | `tests/test_c100_overlay_arbitration.py` | source text: `claimOverlayFocus()` and each overlay's registered `{priority, open}` entry | four overlays share one focus stack (launcher 2, quick controls 3, settings 4, notifications 5); the gate names the arbitration rules as the base implements them, not as they ought to be | tree |
| Runbook flag inventory | the acceptance runbook telling a person to type a flag a tool no longer accepts, or a tool flag nobody documented | `tests/test_c100_runbook_flags.py` | source text: parses `docs/ACCEPTANCE_RUNBOOK.md` and each tool's `add_argument` / `--flag)` arms | a flag was renamed in a script while the runbook kept printing the old one; the audit had been done once by hand and nothing noticed the drift | tree |
| Bug-pinning audit | a test assertion that requires the current implementation line, so the correct fix turns the suite red | `tools/qa/bug_pinning_tests.py`, `tests/test_c100_bug_pinning_audit.py` | source text: the AST of a test module, classified `source-shape`, `literal-presence`, `mirror-of-mirror` or `legitimate` | a regression test asserted `assertIn("return disclosureFor(domain)", sentence)`, and another encoded `3 < bestPriority`; the classifier exists to name those shapes before they block a fix | **unverified** — the classifier is contract-tested on synthetic fragments, and no workflow, tool or test runs it over `tests/`, so it cannot fail a change yet |
| Size-gate sweep | a `st_size` / `QFileInfo::size()` comparison treated as a content bound, ranked by what it actually protects | `tools/qa/size_gate_sweep.py`, `tests/test_c100_size_gate_sweep.py` | source text: AST of size comparisons plus comments and lengths already in hand | a sysfs attribute reports `st_size` 4096 while holding five bytes, and a file can change between the `stat` and the read; several product sites still decide before reading (see the metadata-size section) | **unverified** — the sweep is contract-tested on synthetic fragments; no caller runs it over `canopy_features/` or `prototype/` |
| Size gates on the read path | a healthy file refused because its *reported* size overstates its content: an autostart entry recorded unmanaged, a favorites document deleted as empty, an owner-icon pack falling back wholesale, a plan file refused before its bytes are read | `tests/test_c100_autostart_consent_gate.py`, `tests/test_c100_favorites_size_gate.py`, `tests/test_c100_manifest_size_gate.py`, `tests/test_c100_dock_icon_size_gate.py` | source text + fixture: the bytes read under a fixed bound, never `st_size`; a read failure carries its own reason | `autostart_consent.py` recorded `safe=False` with a zero digest and reconciliation then saw a file the user has as unmanaged; `launcher_favorites.py` returned empty state and the next mutation persisted it, deleting valid favorites (#1037) | tree |
| Unfalsifiable-helper audit | an assertion that compares a value with itself, or a helper whose result cannot change | `tools/qa/unfalsifiable_helpers.py`, `tests/test_c100_unfalsifiable_helpers.py`, `tests/test_c100_self_referential_builders.py` | source text: AST of helper and assertion shapes | an equality that is true by construction passes every time and proves nothing; the same shape appears in builders that generate their own expected value | **unverified** — the audit is contract-tested on synthetic shapes; nothing runs it over `tests/` |
| Refusal truth audit | a refusal sentence shown while the cause it names is false | `tests/test_refusal_truth_audit.py` | source text + fixture: the C++ `DockRefusalText` table, the QML sentences executed under `node` against a stubbed launcher, and the cleared surfaces | the Mail tile said "could not be launched" for a program that launches from a shell, because the sentence came from `canLaunch()` — false for three different facts; Photos said "not installed" for an installed program whose launcher was merely not opted in | tree |
| PR claim check | a PR body claiming *N tests*, all-checks-green, a commit or a guest run that GitHub does not support | `tools/qa/pr_claim_check.py`, called by `tools/check_foundation.py` | artifact + network: the PR body, `headRefOid`, check-run counts and job logs | three bodies claimed a full suite when only a targeted module ran, one said every check was green while `qt-evidence` was pending, one described a guest run nobody performed | tree |
| State matrix coverage | an interactive state that no test claims, an inflated coverage count, or a docs figure that drifts from the tool | `tools/qa/state_matrix.py` enumerates; `tools/qa/state_matrix_verify.py` audits every claim in `tools/qa/state_claims.json`; `tools/check_foundation.py` fails when the table below disagrees | fixture: a claims ledger; every cell is COVERED, MISSING or IMPOSSIBLE with a named claimant, and a claim is honest only when its cited test drives the transition and asserts something false while the state is off | a menu that never opened, an overlay opened underneath another, Escape closing nothing — each a state the author did not have in mind; the ledger now proves one covered state and calls the rest missing | tree+run |
| Shell Pack manifest and trust | a manifest of the wrong shape, a path escaping the pack, a symlink, a digest or mode mismatch, an executable untrusted QML, a rollback that would delete unowned content | `tools/check_shell_pack.py`, `tests/test_check_shell_pack.py`, `tests/test_c100_shellpack_loader.py` | source text + manifest JSON: declared entrypoint, permissions, digests, modes | the pack contract is a trust *declaration*; the checker refuses shape and path tricks before anything is installed and never executes pack code | tree |
| Feature contract modules | a behaviour regression in one subsystem (dock, launcher, notifications, settings, accessibility, windows, security) | `tests/test_*.py` — 618 modules | source text, plus a fixture where the module needs one | each module's docstring names its own defect and the pull request that fixed it; this page does not restate 618 rows | tree |

## Group 2 — fixture or artifact

These need something produced first: a shim log, a PNG, a capture manifest, a
disposable XDG home, a synthetic fault log, or the host itself.

Nothing in CI runs an acceptance capture: it needs the VM, SSH and a guest. The
remaining costs in this group are historical notes, not measurements at this tip.

| Gate | Prevents | Lives in | Reads | Motivated by | Checked |
|---|---|---|---|---|---|
| Fake-GIO launch fixture | a desktop-id mapping or a GIO refusal changing silently, the no-GIO build launching, or the tested production source not being the pinned source | `.github/workflows/classic-launch-fixture.yml`; `tools/qa/fake_gio_launch_fixture/run_fixture.sh`; `tools/qa/fake_gio_evidence_gate.py` | fixture: **an 11-case core group, 5 capability cases and 1 no-GIO refusal** (seventeen total, one log per group), six mappings, five capability cases including the present-but-`Hidden=true` entry whose file exists but GIO returns NULL for it, four core refusals, SHA-256 of `SystemAppLauncher.cpp/.h`; the gate reads each group against its own count, so the core group's eleven cases stay eleven | a shim's mappings and refusals are not exercised by a real GIO run in CI, so the fixture pins them case by case; the gate labels its output SYNTHETIC and pins the production source hashes it compiled against | tree |
| Classic user menu | a registration that cannot be reversed, an invalid desktop entry, a modified-file overwrite | `.github/workflows/classic-user-menu.yml`; `tests/test_classic_preview_menu.py`; `tools/register_classic_preview.py` | artifact: a real executable in a disposable XDG home, then `desktop-file-validate` and `install` / `status` / `uninstall` | a preview registration writes into the user's XDG home, so the gate proves the remove leg and refuses a modified file instead of overwriting it | tree |
| Acceptance capture contract | the capture script losing a flag's fail-closed check, a state trigger disappearing, a screenshot whose bytes do not match the manifest digest, or the manifest's harness digest being absent, not a sha256, or a digest of a different capture script | `tools/qa/capture_classic_acceptance.sh`; `tests/test_c100_acceptance_script_contract.py`, `…_capture.py`, `…_guest.py`; `tests/acceptance_script_contract_support.py` | artifact: a manifest with per-state `screenshot_sha256` over eight named states, recomputed by the script's own `verify` mode, and `capture_script_sha256` compared with the digest of the script running the check | a capture could be described in a report without the frames being the named states; the manifest records a digest per state and `verify` recomputes it, and it also carries the capture script's own digest — which `verify` now compares instead of printing | tree |
| Acceptance bundle | a report turning an absent or failed part into "verified" | `tools/qa/acceptance_bundle.py`; `tests/test_c100_acceptance_bundle.py`; called by `tools/qa/acceptance_run.sh` | artifact: manifest, startup log, before/after PNGs, build SHA — each optional, each named `missing` when absent; `parts.capture_manifest.capture_script` reports `match` / `mismatch` / `stale` / `absent_from_manifest` with both digests | "six verified behaviours" survived a run where four parts failed or were never produced; the bundle has no code path that synthesises a part. No workflow runs `acceptance_run.sh` | tree |
| Visual gate (real frames) | a changed frame passing because the area thresholds are blind to a thin defect | `tools/qa/visual_gate.py`; `tests/fixtures/visual_gate/`; `tests/test_c100_visual_gate.py` | fixture: committed PNG pairs, a 64-column grid, `MIN_CHANGED_PIXELS = 24` at `PIXEL_DELTA = 8.0` | the two-pixel-wide popup edge: 480 pixels change, all by more than 8 units, and all three merged area thresholds still pass. Re-running the fixture here prints `changed_pixels = 480`, `changed_cells = 8`, `changed_ratio = 0.003472`, `mean_delta = 0.055556`, `max_cell_delta = 16`: the merged thresholds PASS and only `min_changed_pixels` fails | tree+run |
| Screenshot dimension check | a capture of the wrong size or a truncated PNG being filed as evidence | `tools/check_screenshot.py`, `tests/test_check_screenshot_content.py` (inside `qt-evidence`) | artifact: PNG IHDR/chunk walk, no Pillow | the CI capture has to prove 1920x1080, 1200x750 and 760x500 frames are real PNGs; a wrong-size frame is a failed run, not a smaller picture | tree |
| Fault-injection regressions | a host-contention failure being classified as a product failure, or a classifier that reports PASS on a failure log | `tests/test_ci_fault_injection_regressions.py` (Foundation step `fault-injection`) | fixture: synthetic logs around Windows child-start `0xC0000142` | the 2026-11-28 full-suite failure: 22 failures and 18 errors from child-process start under host contention, triaged as a product defect | tree |
| Shell Pack roundtrip | a pack switch that loses state or leaves the previous pack installed after an A→B→A switch | `tools/shell_packs/roundtrip_harness.py` | fixture: the eight built-in packs, inert presenters, N rounds | transactional switching needed a deterministic A→B→A proof; the harness is labelled SYNTHETIC and runs no pack QML | tree |
| Host doctor | a run starting on a broken host: `pip` from another interpreter, a live build lock, a pruned VM key, no Rust toolchain, an unelevated shell | `tools/doctor.py`, `tests/test_c100_doctor.py` | host: **14 checks** (python, git, tree, gates, cmake, ninja, compiler, qt, rust, disk, lock, vm key, vm, elevation), each timeout-bounded and read-only | the runbook's step zero exists because each of those traps had already cost a session; the exit code is about the machine, not about the run | tree |
| Doctor dormant-gate audit | a gate file that no workflow, tool, foundation step or test calls, and which therefore cannot fail anything | `tools/doctor.py` — `gate_inventory()` / `check_gates()`; `tests/test_c100_doctor_dormant_gates.py` | source text: a scan of `tools/`, `.github/workflows/`, `tools/check_foundation.py` and `tests/`, with doc mentions deliberately not counted as callers | an orphan gate reads like protection in a directory listing; the audit names the file and fails the row. The three gates this page calls `unverified` are exactly its target class | **unverified** — `tools/doctor.py` is not run by any workflow, so the inventory is a local tool and its own audit cannot fail a PR |

## Digests in the acceptance record: compared or recorded

A field named `*_sha256` invites a reader to assume something checked it. Three
of the four digests an acceptance run records are compared; one cannot be here.
The difference is written down because a verification-shaped field that is never
verified is worse than an absent one — it reads as a gate and is only a note.

| Recorded digest | Compared with | Verdict when it disagrees |
|---|---|---|
| `states[].screenshot_sha256` | the PNG on disk, re-hashed by `--verify` and by `acceptance_bundle.py` | `screenshot_sha256_mismatch` (fails) |
| `capture_script_sha256` | the digest of `tools/qa/capture_classic_acceptance.sh` at the moment of the check, named in the failure as `script=` | `capture_script_digest_mismatch` (the value is not a sha256), `capture_script_digest_stale` (a real digest of a different script), `capture_script_digest_missing` (not recorded); each fails and prints the recorded and actual values |
| `build.binary_sha256` | nothing on this host: the binary is on the guest, so only the manifest's value and the startup log's value are compared with each other | `binary_sha256_disagrees` in `acceptance_bundle.py`; otherwise recorded only |
| `build.git_sha` | `--build-sha`, when the caller supplies it | `build_sha_disagrees`, or `build_sha_not_recorded_in_any_artifact` when nothing corroborates it |

`capture_script_sha256` was the field that was written and printed but never
compared: a manifest claiming `deadbeef` verified `OK`, so runbook step 45's
"repeat after any change" had no gate behind it. It is now compared in both
places that read a manifest, and the two guest-side digests are labelled
informational in the code that writes them instead of being left to look
checked.

## Group 3 — compiled build

These need Qt 6, CMake, Ninja and a C++ compiler, and the Rust rows need cargo.
A job that cannot get them must fail closed, never report a skip as a pass.
This change ran no build, so every row in this group is verified as **wiring**
only: the workflow text was read at `6424af24`, not executed here.

| Gate | Prevents | Lives in | Reads | Motivated by | Checked |
|---|---|---|---|---|---|
| Configure and compile | a C++/QML change that source contracts accept but the compiler rejects | `.github/workflows/classic-qt.yml` — `cmake -S prototype/classic -B build/classic -G Ninja`, then `cmake --build` | compiled: the real Qt 6 build | a QML property and a C++ caller can agree in text and still not compile; the build is the only gate that links them | wiring |
| Compiled Qt tests and SafeUriOpen matrix | a registered ctest name that never ran, a skipped test, or the SafeUriOpen behaviour matrix skipping because the toolchain was absent | `tools/ci/run_qt_tests.sh` — four ctest names (`canopy-safe-uri-open-test`, `canopy_single_instance_guard`, `canopy-dock-refusal-text-test`, `canopy-file-manager-backend-test`), the `ctest -N` set must equal the executed set, then the matrix with zero skips, `--require-toolchain` | compiled behaviour: the built test binaries, then JUnit parsing | "PR #832 changed SafeUriOpen and nothing in CI executed it": the binaries were compiled and thrown away. `canopy-dock-refusal-text-test` and `canopy-file-manager-backend-test` were wired for the same reason | wiring |
| Compiled runtime evidence | the five-icon pack falling back or mismatching, a launcher marker absent, no window under Xvfb, a screenshot of the wrong size, frozen-icon pixels moving, an idle sample failing | `.github/workflows/classic-qt.yml` — staged v3 pack, real-GIO markers, `tools/qt_smoke.py`, three `--self-test-screenshot` captures checked by `tools/check_screenshot.py`, frozen-icon identity, `tools/measure_qt.py … --seconds 300` | compiled + artifact: a running binary, marker files, PNGs, a 300 s idle sample | the top-bar menu self-test was green while a real click painted nothing; an offscreen self-test is not a click and Xvfb is not a desktop | wiring |
| Rust lane | compiler drift from `rust/rust-toolchain.toml`, a third-party dependency, a fmt or clippy failure, a failing test | `.github/workflows/rust.yml` — toolchain check, `cargo tree --locked`, `cargo fmt --check`, `cargo clippy -D warnings`, `cargo test --all-targets`, `cargo test --doc` | compiled: the Rust workspace (`canopy-core`, `canopy-contracts`, `canopy-evidence`, `canopy-shellpack`); `canopy-launch`, `canopy-launch-capi` and `canopy-status` are outside it | the workspace is dependency-free by contract; the gate checks the resolved tree, not just `Cargo.toml`. At `6424af24` the workflow parses again — the markers an earlier revision carried are gone, and `tests/test_c100_no_conflict_markers.py` now guards that class | wiring |

## The foundation gate: fast, and how it stays honest

`foundation.yml` runs one command, `python tools/check_foundation.py`, under a
5-minute job timeout; the shape checks and every step below run from the same
root. `--shape-only` prints `SHAPE PASS (suite not run)` and can never be
mistaken for the full verdict.

The suite step goes through `tools/run_tests.py`'s shards, with the same
discovery, loader, modules and test ids as `python -m unittest discover`. Speed
is only worth having if the verdict is unchanged, so the rules are explicit:

* `PASS` requires the suite report, not the runner's exit status alone. A shard
  that writes no verdict, a shard that times out, a runner exit that names no
  problem, and a report with fewer executed ids than discovery holds are each a
  failure, and each is named.
* An executed-id count is checked against a discovery pass run by unittest's own
  loader. The ids a `setUpClass` skip removes are counted and reported as
  excused; any other missing id fails the gate by name.
* A run that executes zero tests, or skips every test, is not a pass.
* A module that measures an external artifact must fail when the artifact is
  absent, not skip. The gate builds the Rust status probe with
  `tools/ci/build_status_probe.py` before the suite, so the status-probe and
  volume-parity contracts exercise the real binary; only a host with no cargo at
  all may skip, and that skip names every path searched for it.
* The gate holds `tools/qa/integrator_lock.py` — the merge train's lock — for its
  whole run, and refuses to start beside another gate, naming the holder. Nine
  suite modules use a machine-wide resource (a fixed temp path, a bound port,
  the git state), so two gates on one host would collide.
* A unit whose outcome depends on host load is named by the gate and reported as
  `LOAD_SENSITIVE`: neither a pass nor a product failure. The production table is
  currently empty; the units that used to flip now wait for a child's exit or
  output under a stated deadline (`tests/load_safety.py`), which a slow host
  reaches and a wedged child does not.

The gate's own wall clock and shard count are printed on the `STEP suite` line,
so a slow host is visible in the output rather than inferred from a timeout.

### Claims it cannot check are named, not passed

`pr-claim-check` follows the same rule: a body it cannot read is a `SKIP` on a
developer host and a `FAIL` on the `pull_request` gate. A body it *can* read but
cannot compare with an observation is a fourth case, neither pass nor skip:
`UNVERIFIABLE: pr-claim-check: claims=N checked=0` names every claim the job
could not observe, an Actions warning annotation and the job-summary section
repeat it, and the report is written to `$RUNNER_TEMP/pr-claim-report.json`
(`PR_CLAIM_CHECK_RECORD` overrides the path). A required check that verified none
of the body's claims must not be indistinguishable from one that verified them.

That verdict only means something if the job actually looked, and the CI job
did not: `foundation.yml` grants `contents: read` only and exports no token to a
step, so every `gh api` call the checker can make is uncalled. What a job inside
its own run can observe is bounded, and the gate now says which case it is in:

* a **named** check's verdict, once that check has finished (`checks: read`);
* the suite count, which CI prints only as the sharded runner's `N tests run`
  line in a finished job's log (`actions: read`) — never as `Ran N tests`; a
  module's `Ran 9 tests` from another job is not the suite's total and cannot
  refute it;
* **not** the aggregate `all checks pass`: the gate's own check run is still in
  flight and the other workflows' checks do not exist yet, so that claim is
  `UNVERIFIABLE` with the number of unsettled checks, never `CONTRADICTED`.

`docs/evidence/claim-gate-ci-observables.patch` is the owner-gated workflow
change (permissions, `GITHUB_TOKEN`, and a `claims` job after the suite that
runs `--claims-only`); it is not applied. Until it is, the gate prints the
refusal it got — no token, no `gh`, or `HTTP 403` — rather than implying the
head has no checks.

## State matrix coverage

The shell state matrix is enumerated by `tools/qa/state_matrix.py`; every claim in
`tools/qa/state_claims.json` is audited by `tools/qa/state_matrix_verify.py`. The
audit rejects a claim whose cited test is true while the state is off, so a
covered state names a test that drives the transition, not one that merely reads
the QML text.

`tools/check_foundation.py` runs this check in the `foundation` job and fails when
the table below disagrees with the tool.

| total | reachable | impossible | covered | missing | command |
|---:|---:|---:|---:|---:|---|
| 1280 | 524 | 756 | 3 | 521 | `python tools/qa/state_matrix_verify.py --claims tools/qa/state_claims.json` |

The three covered states are `launcher/none/idle/overlays/unlocked/none`,
`notifications/none/idle/overlays/unlocked/none` and
`settings/none/idle/overlays/unlocked/none`. The quick-controls claim was
missing before #1009 because no test drove the transition; the claim now cites
`tests/test_c100_state_claims_quick_controls.py::QuickControlsBridgeCompiledTests::test_bridge_open_transitions_the_real_overlay`,
which extracts the real `QuickControlsBridge` from `prototype/classic/main.cpp`,
loads the real `QuickControlsOverlay.qml` offscreen and reads `BRIDGE_OPENED`.

The cited test needs a compiled artifact; `--execute` reports `SKIP` with the
missing artifact named and never reports `PASS` for a skipped run.

## The visual gate: what its thresholds miss

`tools/qa/visual_gate.py` compares a capture with an approved baseline by
reducing both to a 64-column grid of mean luminance and mean alpha; rows follow
the aspect ratio, so a 1920x1080 frame gives 64x36 (2304 cells) and a square
64x64 frame gives 64x64 (4096 cells).

| Constant | Value | What it measures |
|---|---|---|
| `CELL_DELTA` | 6.0 | a cell counts as changed above 6 units on a 0..255 scale; it feeds the ratio |
| `MAX_MEAN_DELTA` | 1.0 | mean absolute delta across all cells; a uniform one-unit drift passes exactly at the limit |
| `MAX_CHANGED_RATIO` | 0.004 | of 2304 cells, nine pass (0.003906) and ten fail (0.004340) |
| `HARD_CELL_DELTA` | 32.0 | any single cell above 32 units fails, however few cells changed |
| `MIN_CHANGED_PIXELS` | 24 | at `PIXEL_DELTA = 8.0`, this many pixels differing by more than 8 units fails the comparison |

The thin-line fixture re-run here: `changed_pixels = 480`, `changed_cells = 8`,
`changed_ratio = 0.003472`, `mean_delta = 0.055556`, `max_cell_delta = 16`. The
three merged area thresholds all pass; `min_changed_pixels` is the rule that
fails it. That rule is a merged default in `visual_gate.py`, not a proposal.

`tools/qa/visual_regression.py` is the older gate: same grid, no pixel-count
rule, and no workflow or acceptance script runs it. It still passes the same
thin line. Its decoder and comparison do run under Foundation through
`tests/test_c100_visual_regression_gate.py`.

**What the rule still cannot close.** A two-pixel change confined to one cell of
a uniform background stays under 24 changed pixels, so the supplementary rule
narrows the gap rather than closing it. And area thresholds are frame-size
dependent: the 100x60 block fails on a 320x180 frame and passes two of three
thresholds on 1920x1080, where only `HARD_CELL_DELTA` fires. A fixture that
fails on a quarter-screen frame does not prove the same defect fails on the
frame we ship.

## The shapes that keep biting

Each of these *looks* like a passing check. This is what the trunk catches today
— not what a branch promises.

### 1. A test that requires the bug

A regression test asserts the *current implementation line* instead of the
behaviour, so the correct fix turns the suite red and the author "fixes" the
test. The two live examples this page used to name are gone from the product
tests: the `assertIn("return disclosureFor(domain)", sentence)` line no longer
exists, and `3 < bestPriority` now appears only as a synthetic fixture inside
`tests/test_c100_bug_pinning_audit.py`.

What exists: `tools/qa/bug_pinning_tests.py` classifies assertions as
`source-shape`, `literal-presence`, `mirror-of-mirror` or `legitimate`, and
`tests/test_c100_bug_pinning_audit.py` proves the classifier on synthetic
fragments. What does not exist: a caller that runs it over `tests/`. So the
defect class is **understood and detectable but not enforced** — a new bug pin
can land today. The only defence is still review: an assertion whose subject is
a line of implementation is a bug pin, not a contract.

### 2. A metadata size treated as content

`stat().st_size` is a filesystem claim about a file, not what a read returns. A
sysfs attribute reports `st_size` 4096 while holding five bytes; a file can also
change between the `stat` and the read.

Fixed at this tip: `canopy_features/installer/autostart_consent.py` no longer
consults `st_size` (its module comment states the rule), the favorites,
owner-icon manifest and dock-icon packs each have a byte-judged gate, and the
C++ reader now delegates its bound: `readBounded()` at `main.cpp:6739` opens the
path and hands the open device to `readDeviceBounded()`, which reads
`limit + 1` bytes and decides on the bytes returned. `tools/qa/doctor_preflight.py`'s
`read-bound` gate follows that one delegation and reports PASS at `:6739`.

Still live:

- `canopy_features/mint/install_recovery_plan.py:589` returns
  `unsafe_plan_file` for a regular file whose `st_size` is over the cap, before
  reading the bytes that would prove otherwise. The same file uses `st_size` for
  its `OVERSIZE` classification at `:140`.
- `canopy_features/installer/rollback_ownership.py:105`,
  `canopy_features/notifications/badge_document.py:549`,
  `canopy_features/settings/preferences_store.py:528` and
  `canopy_features/settings/wallpaper_selection.py:255` still compare a
  `stat().st_size` against a cap before or instead of deciding on bytes.

`tools/qa/size_gate_sweep.py` can rank these, but nothing calls it. The class is
**partly caught, site by site**, not swept.

### 3. Two authorities for one fact

Two places state the same fact, and only one is recomputed. Pins and overlay
stacking are now covered three ways:

- **Pins.** `tests/test_c100_pin_kind_contract.py` fails when two digest tables
  disagree about one file, unless the divergence is explicitly annotated.
- **Overlay order.** `tests/test_c100_overlay_order_source.py` derives every z
  from one list and fails a per-file `z`, a tie, or a third file with a literal
  rank.
- **Overlay registry and arbitration.** `tests/test_c100_overlay_registry_gate.py`
  fails a fifth overlay or a second declaration of stacking, and
  `tests/test_c100_overlay_arbitration.py` pins the peer-close, rank and tie
  rules to the one implementation.

Not covered: a *test* that restates the value. The old `3 < bestPriority`
assertion is gone, but nothing prevents the next one, and the pin-kind contract
does not read test bodies. The bug-pinning audit would find it — if anything ran
the audit.

### 4. A refusal blaming the wrong cause

A refusal collapses several causes into one message, so the reader debugs the
wrong thing. `prototype/classic/main.cpp:8632` still logs
`TERMINAL_REFINEMENT_FAIL: unsafe or missing PNG` for a candidate that is
missing, is not a regular file, is a symlink, or whose byte size falls outside
256..5,000,000 — those checks share one `if`, and `candidate.size()` is metadata
read before the file. The pixel and corner failures now have their own sentences
(`expected square 256-2048px PNG` at `:8641`, `image lacks transparent corners`
at `:8651`), so only the metadata fold remains.

What changed: `tests/test_refusal_truth_audit.py` gates the QML refusal
sentences and the shared C++ `DockRefusalText` table by constructing the
condition that would make each stated cause false, and `SystemAppLauncher` now
answers `Refusal::HiddenEntry` (token `hidden`) for an entry that resolves but
that GIO hides, so a hidden `.desktop` file is not reported as `not-installed`.
The audit does **not** cover the `main.cpp` path above. So the class is caught on
the shell surfaces and still live in one CLI diagnostic.

### 5. A claim that a state was reached when it was not

A report says "eight states captured", "full suite passed", "click opens the
menu", and the evidence supports none of it.

Now wired: `tools/qa/pr_claim_check.py` runs inside `tools/check_foundation.py`
(a body whose claims cannot be observed prints `UNVERIFIABLE: … claims=N
checked=0`, not green). `tools/qa/state_matrix_verify.py` plus
`tools/qa/state_claims.json` run in the foundation job, and the docs figure is
compared with the tool on every run.

Still not wired: `tools/qa/acceptance_bundle.py` refuses to synthesise a missing
part, but it is called only by `tools/qa/acceptance_run.sh`, which no CI job
runs. And the capture manifest records a `screenshot_sha256` per state that
`verify` recomputes, so a swapped or truncated frame fails — that proves the
bytes match the manifest, not that the frame shows the named state.

## Test integrity

Three rules about tests, each learned from a defect a green run did not catch.
They hold for every file under `tests/` and for any `tools/` check that reports
pass or fail. The compiled-test gate in `tools/ci/run_qt_tests.sh` already fails
a skipped ctest; these rules are how that standard survives review in the files
that gate does not run.

### 1. A test that cannot run must say so

**Prevents:** absence reported as `OK`. A module that defines its classes after
`if __name__ == "__main__": unittest.main()` never runs as a script and still
exits 0; an `except ImportError: return` turns a missing toolchain into a pass;
a skip placed after an early `return` is never seen.

**Write instead:** a named skip at the point of absence, with the reason and
what would make it run, e.g.
`@unittest.skipUnless(has_qt6_test(), "Qt6Test not found; install qt6-base-dev")`.
Skip the case, not the module, and keep the `main()` guard last in the file.
Never `return`, `pass` or swallow an import to mean "unavailable", and never
let a module-level import die: an error is not a skip. A skip nobody counts is
a pass with extra steps, so keep it countable. A lane that is supposed to have
the toolchain fails on any skip (`tools/ci/run_qt_tests.sh --require-toolchain`);
a lane that may legitimately lack it records NOT RUN, never PASS.

**Reviewer sees:** an added `except` or `return` around an import or
`subprocess`; `@skipIf(True, ...)`; a class or `def test_` after the `main()`
guard; a skip with no reason string; new skips with no lane named that covers
the case.

### 2. A test asserts behaviour, not the implementation's shape

**Prevents:** the suite becoming a veto on redesign. A change replaced an
embedded implementation; the tests that pinned the old shape went red on most of
their assertions, and passing them would have meant keeping the thing the change
removed.

**Write instead:** the observable: the decision, the file written, the emitted
event, the returned contract. Do not import a private helper to assert its
internals, grep the source for a line, or pin a class name, internal path or
message literal that a refactor may move. When a design change retires the old
shape, retire its tests in the same PR and record the mapping (old test, the
behaviour it protected, the test that now proves it) in the PR body and the
owning `docs/` contract. A mapping is a claim until something reads it back, so
add that check; `tests/test_authority_manifest.py` is the pattern for asserting
a document.

**Reviewer sees:** `tests/` changing only an expected string or number beside
a rename; `from ... import _private` in a test; `assertIn("...", source_text)`;
a deleted test with no mapping; a mapping no test reads.

### 3. A test asserts intent across platforms

**Prevents:** an intent ("refused") quietly becoming a platform number.
`returncode == 1` is a refusal on one path, an ordinary crash on another, and
on POSIX a killed process returns `-SIGKILL` (137 from a shell), so a signal
death reads as a wrong answer.

**Write instead:** the meaning (refused, succeeded, rejected, still running)
and the observable that carries it. Exclude what means something else: a
negative return code is a signal death, not a refusal; a timeout is not a
refusal; Windows `STATUS_*` and `128+N` are not the POSIX codes. Where the
intent genuinely differs by platform, name the assumption
(`@skipUnless(os.name == "posix", ...)`) instead of encoding one platform's
number and calling it universal.

**Reviewer sees:** `returncode ==` a bare literal with no statement of what it
means; `!= 0` as "failed" when a kill satisfies it; `-9` or `SIGKILL` inside an
assertion about policy; a Linux-only number with no skip on the platform that
disagrees.

## What a passing gate does not prove

**Gates that cannot see behaviour.** The pin gates, the overlay order, registry
and arbitration contracts, the tools smoke test, the Shell Pack checker, the
runbook flag audit and the claim checker all read text. They can say the source
is shaped as agreed; they cannot say it runs.

**Gates that pass while the product is wrong.**

- The visual gate measures pixels, not meaning. On the committed thin-line
  fixture it reports 480 changed pixels, 8 changed cells and a 0.055556 mean
  delta; the merged area thresholds pass and only `min_changed_pixels` fails.
  `tools/qa/visual_regression.py` has no pixel-count rule, so the older gate
  passes the same pair.
- A frozen digest passes whatever the file contains, as long as it is the
  recorded bytes. A green protected-asset guard says the bytes equal the pin,
  not that the artwork is approved, original or good.
- A source contract can require the defect (shape #1). The suite can be fully
  green and forbid the fix.
- `tools/doctor.py` judges the machine. A WARN it calls tolerable can still make
  *your* run impossible: an uncommitted tree is tolerable to the doctor and
  fatal to a bundle that names a commit.
- Three audit tools (`bug_pinning_tests.py`, `size_gate_sweep.py`,
  `unfalsifiable_helpers.py`) are contract-tested but have no caller, and
  `doctor.py` itself is not in a workflow. A green suite says their *classifiers*
  work; it says nothing about this repository.

**What a human still has to check.** No gate in this tree can do these:

1. That a real pointer click opens the menu, and that the popup is the right
   size on screen. The click-path test evaluates the size function with a JS
   engine against guest-measured metrics; it delivers no event.
2. That a screen reader announces the row. Every accessibility gate is static.
3. That the app launches the application a tile names, on a real desktop. The
   GIO fixtures prove a shim and one `Exec` line, not an installed application.
4. That the acceptance frames show the eight named states, or that the capture
   came from this commit. The screenshot digests prove the bytes are the ones
   recorded and `--verify` now compares the manifest's harness digest with the
   script running the check, so an edited image and an old harness both fail by
   name; nothing ties the capture to a commit or judges what the frame shows.
5. That a Shell Pack is trusted or signed. `trust` is a declaration; no
   signature is verified and no pack code is executed.
6. That idle memory and CPU meet the 200 MiB / 1% budgets. `measure_qt.py`
   records a 300 s synthetic Xvfb proxy and does not assert either budget.
7. That the dependency inventory is complete. `check_foss_evidence.py` checks
   required files and `UNKNOWN` markers, not a resolved dependency list.
8. That a moved pin was the right decision. Only a person approves a visual
   delta; the guard only proves the bytes moved.

## Gates announced but not on this trunk

Three things a reader may expect to find, and their status at `6424af24`:

| Gate | Would live at | Status |
|---|---|---|
| Whole-repo line-ending contract | `tests/test_c100_line_endings.py` | **Absent.** What exists: tools smoke rejects CRLF in tracked shell tools, and `.gitattributes` sets `*.sh text eol=lf` |
| Read-bounded contract as a standalone module | `tests/test_c100_read_bounded_contract.py` | **Absent.** The fix landed per site instead: the four size gates in Group 1 cover autostart, favorites, the owner-icon manifest and the dock-icon pack |
| Acceptance click gate | `tools/qa/acceptance_record.py` | **Absent.** The capture manifest's digest proves bytes, not a click |

Everything else this page previously listed as "announced tonight" is now on the
tree: bug-pinning audit, size-gate sweep, overlay registry, overlay arbitration,
favorites/dock-icon/autostart/manifest size gates, state claims and the state
matrix verifier, and the PR claim gate wired into `check_foundation`. The
`rust.yml` merge markers and the `min_changed_pixels` proposal are also settled,
as the rows above record.

## Where to start

| If your change … | Run first |
|---|---|
| edits a pinned QML file, asset or `main.cpp` | `python tools/qa/pin_audit.py report`, then `tests.test_c100_pin_kind_contract` |
| changes a rendered panel | the projection and rendered-half pins, then `qt-evidence` |
| changes an overlay, menu or focus order | `tests/test_c100_overlay_order_source.py`, then the registry and arbitration gates, then the compiled runtime evidence |
| changes a launcher, dock, installer or settings reader | the feature contract module, then the matching size gate, then grep the diff for `st_size` |
| edits a shell script or a tool | `tests/test_c100_tools_smoke.py` (it catches CRLF) |
| merges a branch | `tests/test_c100_no_conflict_markers.py` |
| writes a new test | ask whether a correct fix would fail it — `tools/qa/bug_pinning_tests.py` can answer but nothing runs it for you |
| claims a result in a PR body | `python tools/qa/pr_claim_check.py` (the foundation gate runs it when it has a body) |
