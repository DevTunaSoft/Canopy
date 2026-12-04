# Quality gates: which one catches what you are about to write

Twenty-eight gates can fail a Canopy change at this tip. This page says, for
each one, what edit it stops, where it lives, what evidence it reads, and the
defect that put it there. Start from the row that matches your change; a gate
you cannot find here will not protect you.

Verified at `integration/canopy-plasma6-20261127` `df390347` on 2026-12-04.
Every path below resolves at that commit. If one does not, this page is wrong:
say so in the pull request instead of working around it.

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

**Cost in a full run:** the Foundation job is about 250 s wall clock, and the
`python -m unittest discover -s tests` step inside it is 6,440 tests in about
217 s (last recorded in `docs/ARCHITECTURE.md`: run `47245714006` at
`7265695`, `Ran 6440 tests in 216.634s`). The Pins job adds 13–16 s. One
module is 1–5 s; the pin-kind contract is about 2.4 s warm.

| Gate | Prevents | Lives in | Reads | Motivated by |
|---|---|---|---|---|
| Foundation contract | a required doc deleted or emptied, a relative Markdown link that points at a moved file or escapes the repo root, the README tagline lost | `tools/check_foundation.py` — `python tools/check_foundation.py` | source text: the five required files and every non-image link | the link check came in with the foundation (#51); `caef5ab4` closed the case where a link could escape the repository root, so a relative drift or `../../` target fails instead of resolving |
| FOSS evidence | an edited licence text passing as the real one, a missing NOTICE/SBOM, an SBOM entry marked known without a verified licence | `tools/check_foss_evidence.py`, `tests/test_foss_evidence.py` | source text + digest: file presence, SHA-256 of the verbatim licence texts, JSON `UNKNOWN` markers | added by `9e66aff0` with the FOSS licence, NOTICE and SBOM evidence; the licence texts are pinned by digest so a reworded GPL-2.0 cannot pass as canonical |
| Tools smoke | a tracked tool that does not compile (Python) or parse (shell), a CRLF shell script, a tool with neither a `__main__` guard nor a test | `tests/test_c100_tools_smoke.py` | source text: `compile()` for `.py`, bytes + `bash -n` for `.sh`, the git index for discovery | `tools/qa/guest_launch.sh` landed with CRLF and shebang `#!/usr/bin/env bash\r`; GNU bash died at the first function with `\r: command not found`, while MSYS bash on this host passed it (#957). The gate rejects CRLF rather than trusting `bash -n` |
| Pin audit | a pin refreshed in one table but not another, or computed with the wrong function | `tools/qa/pin_audit.py check` (Pins job) | digest: 48 pins in 6 kinds, recomputed with the owning test's own function | one QML or asset edit can invalidate pins in four modules computed four different ways; a refresh was guesswork and a raw digest landed in a projection table (#890) |
| Pin-kind contract | a digest pasted into a table that computes a different kind, and two tables disagreeing about one file | `tests/test_c100_pin_kind_contract.py` (Pins job) | digest: discovers every path-keyed digest table by AST and recomputes each entry with its own function | the wrong-kind mistake "has been made repeatedly: a raw file hash pasted into a projection table, or a projection pasted into a raw table" — either looks like a valid 64-hex digest (#899) |
| Protected asset guard | replaced, shortened or symlinked owner artwork, or an unexpected file added to a protected directory | `tools/protected_asset_guard.py verify --root .` and `selftest` (Foundation) | digest: 12 literal SHA-256 + byte-count pins for two wallpapers, eight icon masters, `DockTile.qml`, `Theme.qml` | the pins were taken at `3980d27` and may move only on an owner decision (see `docs/PIN_WORKFLOW.md`); a mutable manifest is not proof that the bytes are the approved ones, so the guard compares against literals in itself |
| Git blob pins | a committed blob changed for the approved manifest, eight approved PNGs, three wallpaper copies or `DockTile.qml` | `tests/test_classic_qt_source.py`, `tests/test_classic_dock_frozen.py` | digest: SHA-1 of `git show HEAD:<path>`, not the working tree | `tests/test_classic_dock_frozen.py` pins the settled dock while launcher work continued ("Any future intentional dock change requires explicit approval and a new snapshot"); reading `HEAD:` means an uncommitted local edit cannot stand in for the approved blob |
| Visual projection pins | a rendered byte moving in five Classic QML panels | `tests/test_classic_status_a11y.py` — `BASE_VISUAL_PROJECTION_SHA256` | digest: the five files with every `Accessible.*` line and the A11Y-ANNOUNCE block removed, then SHA-256 | an accessibility-only edit must be provably invisible, so the projection strips the a11y lines before hashing; an accessibility change is deliberately outside this pin and must be held by the accessibility contract instead |
| Rendered-half pins | geometry, colour, label or order moving below the first `visible: opened` line in the two status panels | `tests/test_nd041_native_settings_controls_wiring.py` — `RENDERED_VISUAL_SHA256` | digest: `SettingsPanel.qml` and `QuickControlsOverlay.qml` from `visible: opened` to EOF | the two panels were being wired to host controllers; the pin proves the rendered half stayed byte-identical to base `7535c0e9` while the wiring above the boundary changed |
| Overlay order contract | a second stacking authority: a tie, a per-file `z`, a competing rank, a third QML file with a literal rank, or an id that names no QML item | `tests/test_c100_overlay_order_source.py` (plus `test_c100_overlay_order.py`, `test_classic_overlay_order.py`, `test_classic_overlay_focus.py`) | source text: parses `classicOverlayOrder()` and `classicOverlayZ()` in `main.cpp`, re-derives the five z values, scans QML for a literal rank | the top-bar menus opened two pixels wide and the button highlighted while nothing appeared; `menuPopupSize()` skipped entries that stay `visible: false` until mapping, and overlays carried their own z and Escape ranks (#889, #917, #930) |
| Runbook flag inventory | the acceptance runbook telling a person to type a flag a tool no longer accepts, or a tool flag nobody documented | `tests/test_c100_runbook_flags.py` | source text: parses `docs/ACCEPTANCE_RUNBOOK.md` and each tool's `add_argument`/`--flag)` arms | a flag was renamed in a script while the runbook kept printing the old one; the audit had been done once by hand and nothing noticed the drift (#932) |
| PR claim check | a PR body claiming *N tests*, all-checks-green, a commit or a guest run that GitHub does not support | `tools/qa/pr_claim_check.py` | artifact + network: the PR body, `headRefOid`, check-run counts and job logs | three bodies claimed a full suite when only a targeted module ran, one said every check was green while `qt-evidence` was pending, one described a guest run nobody performed (#916) |
| State matrix | an interactive state that no test claims, or one silently excluded from the matrix | `tools/qa/state_matrix.py` | fixture: a claims JSON/text file; every cell is COVERED, MISSING or IMPOSSIBLE with a named claimant | "a menu that never opened, an overlay opened underneath another, Escape closing nothing" — each a state the author did not have in mind (#942) |
| Shell Pack manifest and trust | a manifest of the wrong shape, a path escaping the pack, a symlink, a digest or mode mismatch, an executable untrusted QML, a rollback that would delete unowned content | `tools/check_shell_pack.py`, `tests/test_check_shell_pack.py`, `tests/test_c100_shellpack_loader.py` | source text + manifest JSON: 16 KiB manifest cap, declared entrypoint, permissions, digests, modes | the pack contract is a trust *declaration*; the checker was written to refuse shape and path tricks before anything is installed (`fd32c916`) |
| Feature contract modules | a behaviour regression in one subsystem (dock, launcher, notifications, settings, accessibility, windows, security) | `tests/test_*.py`, 504 modules across 531 files under `tests/` | source text, plus a fixture where the module needs one | each module's docstring names its own defect and the pull request that fixed it; this page does not restate 504 rows |

## Group 2 — fixture or artifact

These need something produced first: a shim log, a PNG, a capture manifest, a
disposable XDG home, a synthetic fault log, or the host itself.

**Cost in a full run:** the fake-GIO launch fixture was 98–176 s per run, the
classic user menu 30–45 s, the host doctor about 10 s, the visual gate under 2 s
per image pair. An acceptance capture needs the VM, SSH and the guest, so
minutes; nothing in CI runs it.

| Gate | Prevents | Lives in | Reads | Motivated by |
|---|---|---|---|---|
| Fake-GIO launch fixture | a desktop-id mapping or a GIO refusal changing silently, the no-GIO build launching, or the tested production source not being the pinned source | `.github/workflows/classic-launch-fixture.yml`; `tools/qa/fake_gio_launch_fixture/run_fixture.sh`; `tools/qa/fake_gio_evidence_gate.py` | fixture: twelve cases, six mappings, four refusals, the no-GIO refusal, SHA-256 of `SystemAppLauncher.cpp/.h` | a shim's mappings and refusals are not exercised by a real GIO run in CI, so the fixture pins them case by case; the gate labels its output SYNTHETIC and pins the production source hashes it compiled against |
| Classic user menu | a registration that cannot be reversed, an invalid desktop entry, a modified-file overwrite | `.github/workflows/classic-user-menu.yml`; `tests/test_classic_preview_menu.py`; `tools/register_classic_preview.py` | artifact: a real executable in a disposable XDG home, then `desktop-file-validate` and `install`/`status`/`uninstall` | a preview registration writes into the user's XDG home, so the gate proves the remove leg and refuses a modified file instead of overwriting it |
| Acceptance capture contract | the capture script losing a flag's fail-closed check, a state trigger disappearing, or a screenshot whose bytes do not match the manifest digest | `tools/qa/capture_classic_acceptance.sh`; `tests/test_c100_acceptance_script_contract.py` | artifact: a manifest with per-state `screenshot_sha256`, recomputed by the script's own `verify` mode | a capture could be described in a report without the frames being the named states; the manifest now records a digest per state and `verify` recomputes it (`1d3eff1a`) |
| Acceptance bundle | a report turning an absent or failed part into "verified" | `tools/qa/acceptance_bundle.py`; `tests/test_c100_acceptance_bundle.py`; called by `tools/qa/acceptance_run.sh` | artifact: manifest, startup log, before/after PNGs, build SHA — each optional, each named `missing` when absent | "six verified behaviours" survived a run where four parts failed or were never produced; the bundle has no code path that synthesises a part (#910) |
| Visual gate (real frames) | a changed frame passing because the area thresholds are blind to a thin defect | `tools/qa/visual_gate.py`; `tests/fixtures/visual_gate/`; `tests/test_c100_visual_gate.py` | fixture: two committed PNGs, a 64-column grid, plus `MIN_CHANGED_PIXELS = 24` at `PIXEL_DELTA = 8.0` | the two-pixel-wide popup edge from #889: 480 pixels change, all by more than 8 units, and all three merged thresholds still pass |
| Screenshot dimension check | a capture of the wrong size or a truncated PNG being filed as evidence | `tools/check_screenshot.py` (inside `qt-evidence`) | artifact: PNG IHDR/chunk walk, no Pillow | the CI capture has to prove 1920x1080, 1200x750 and 760x500 frames are real PNGs; a wrong-size frame is a failed run, not a smaller picture |
| Fault-injection regressions | a host-contention failure being classified as a product failure, or a classifier that reports PASS on a failure log | `tests/test_ci_fault_injection_regressions.py` | fixture: synthetic logs around Windows child-start `0xC0000142` | the 2026-11-28 full-suite failure: 22 failures and 18 errors from child-process start under host contention, triaged as a product defect |
| Shell Pack roundtrip | a pack switch that loses state or leaves the previous pack installed after an A→B→A switch | `tools/shell_packs/roundtrip_harness.py` | fixture: the eight built-in packs, inert presenters, N rounds | transactional switching needed a deterministic A→B→A proof; the harness is labelled SYNTHETIC and runs no pack QML |
| Host doctor | a run starting on a broken host: `pip` from another interpreter, a live build lock, a pruned VM key, no Rust toolchain, an unelevated shell | `tools/doctor.py`; `tests/test_c100_doctor.py` | host: 13 probes, each timeout-bounded, read-only | the runbook's step zero exists because each of those traps had already cost a session; the exit code is about the machine, not about the run |

## Group 3 — compiled build

These need Qt 6, CMake, Ninja and a C++ compiler. A job that cannot get them
must fail closed, never report a skip as a pass.

**Cost in a full run:** `qt-evidence` was 515–597 s (about 9–10 min) in the runs
checked, against a 35-minute timeout. A local `ctest` run without reconfiguring
is seconds after the first build, which is minutes. The Rust lane is 0 s today
because its workflow file does not parse.

| Gate | Prevents | Lives in | Reads | Motivated by |
|---|---|---|---|---|
| Configure and compile | a C++/QML change that source contracts accept but the compiler rejects | `.github/workflows/classic-qt.yml` — `cmake -S prototype/classic -B build/classic -G Ninja`, then `cmake --build` | compiled: the real Qt 6 build | a QML property and a C++ caller can agree in text and still not compile; the build is the only gate that links them |
| Compiled Qt tests and SafeUriOpen matrix | a registered ctest name that never ran, a skipped test, or the SafeUriOpen behaviour matrix skipping because the toolchain was absent | `tools/ci/run_qt_tests.sh` — `ctest` with JUnit parsing, then the matrix with zero skips, `--require-toolchain` | compiled behaviour: the built test binaries | "PR #832 changed SafeUriOpen and nothing in CI executed it": the binaries were compiled and thrown away |
| Compiled runtime evidence | the five-icon pack falling back or mismatching, a launcher marker absent, no window under Xvfb, a screenshot of the wrong size, frozen-icon pixels moving, an idle sample failing | `.github/workflows/classic-qt.yml` — staged v3 pack, real-GIO markers, `tools/qt_smoke.py`, three `--self-test-screenshot` captures, frozen-icon diff, `tools/measure_qt.py` | compiled + artifact: a running binary, marker files, PNGs, a 300 s idle sample | the top-bar menu self-test was green while a real click painted nothing; an offscreen self-test is not a click and Xvfb is not a desktop |
| Rust lane | compiler drift from `rust/rust-toolchain.toml`, a third-party dependency, a fmt or clippy failure, a failing test | `.github/workflows/rust.yml` — toolchain check, `cargo tree --locked`, `cargo fmt --check`, `cargo clippy -D warnings`, `cargo test --all-targets`, `cargo test --doc` | compiled: the Rust workspace | the workspace is dependency-free by contract; the gate checks the resolved tree, not just `Cargo.toml`. **At `df390347` this lane cannot run: `rust.yml` carries unresolved merge markers on lines 1, 84 and 167, and every recent run failed in 0 s with "likely failed because of a workflow file issue"** |

## The hammer: five defects that recurred tonight

These five shapes cost the most time because each one *looks* like a passing
check. For each, this is what the trunk catches today — not what a branch
promises.

| # | The defect | Caught at `df390347`? |
|---|---|---|
| 1 | A test that requires the bug | **No.** A live example is still in the suite. |
| 2 | A metadata size treated as content | **No.** Two live sites still decide before reading. |
| 3 | Two authorities for one fact | **Partly** — pins yes, source ranks yes, a test that restates the rank no. |
| 4 | A refusal blaming the wrong cause | **No.** The wrong-blame string is still in the product. |
| 5 | A claim that a state was reached when it was not | **Partly, and only if someone runs it.** |

### 1. A test that requires the bug

A regression test asserts the *current implementation line* instead of the
behaviour, so the correct fix turns the suite red and the author "fixes" the
test. At this tip, `tests/test_classic_quick_controls_state.py:730` still
carries `assertIn("return disclosureFor(domain)", sentence)`: it requires the
function body to be written one particular way. The same shape appeared in
#1023 (`assertIn("quick.opened === true && 3 < bestPriority", topmostOverlay)`)
and #982 (a sentence asserted inside the row function).

**Nothing on the trunk detects this.** PR #1050 adds
`tools/qa/bug_pinning_tests.py`, an AST audit that classifies an assertion as
`source-shape`, `literal-presence`, `mirror-of-mirror` or `legitimate`, and
ranks whether a correct fix would fail it. Until it merges, the only defence is
review: an assertion whose subject is a line of implementation is a bug pin,
not a contract.

### 2. A metadata size treated as content

`stat().st_size` is a filesystem claim about a file, not what a read returns. A
sysfs attribute reports `st_size` 4096 while holding five bytes; a file can also
change between the `stat` and the read. Two live sites at this tip:

- `canopy_features/installer/autostart_consent.py:317` and `:344` refuse an
  entry or manifest whose `st_size` exceeds the cap **before reading it**, and
  record `safe=False` with a zero digest. Reconciliation then treats a file the
  user actually has as unmanaged, so an installer can overwrite or duplicate an
  entry it should have adopted.
- `canopy_features/mint/install_recovery_plan.py:589` returns
  `unsafe_plan_file` for a regular file whose `st_size` is over the cap, before
  reading the bytes that would prove otherwise.

**Nothing on the trunk catches this**, and the tests pass because they assert
the current behaviour. PR #1035 adds the read-bounded contract (read
`limit + 1`, decide on bytes), #1040 fixes the autostart gate, and #1037 adds a
read-only sweep that ranks every `st_size`/`QFileInfo::size()` comparison by
what it protects.

### 3. Two authorities for one fact

Two places state the same fact, and only one is recomputed. Three variants:

- **Pins.** Caught: `tests/test_c100_pin_kind_contract.py` fails when two digest
  tables disagree about one file, unless the divergence is explicitly
  annotated with a reason.
- **Overlay rank.** Caught in source: `tests/test_c100_overlay_order_source.py`
  derives every z from one list and fails a per-file `z`, a tie, or a third file
  with a literal rank. It pins the two legacy `escapePrecedence` literals to the
  one order rather than claiming they derive it.
- **A test that restates the rank.** Not caught. The #1023 assertion above
  encoded `3 < bestPriority` in a test, which is a second authority that neither
  gate reads. PR #1019's registry gate and #1028's arbitration rules address the
  product side; nothing addresses a test that restates the value.

### 4. A refusal blaming the wrong cause

A refusal collapses several causes into one message, so the reader debugs the
wrong thing. `prototype/classic/main.cpp:3449` still logs
`TERMINAL_REFINEMENT_FAIL: unsafe or missing PNG` for a regular PNG that is
merely oversized or undersized — the bytes were readable, the size was the
problem. PR #1046 splits that and two other sites
(`unsafe_plan_file` / `plan_file_too_large`, and a non-file entrypoint versus a
byte-bound violation).

**Nothing on the trunk enforces a refusal vocabulary.** A message is only
tested where a test happens to assert it, and a test asserting the current
wrong message is defect #1 again.

### 5. A claim that a state was reached when it was not

A report says "eight states captured", "full suite passed", "click opens the
menu", and the evidence supports none of it. Three tools exist at this tip and
**none is wired into a workflow**:

- `tools/qa/pr_claim_check.py` compares a PR body's claims with GitHub's check
  runs and head SHA. No workflow or script calls it.
- `tools/qa/state_matrix.py --fail-on missing` names every interactive state no
  test claims. There is no claims file on this trunk and no caller.
- `tools/qa/acceptance_bundle.py` refuses to synthesise a missing part and is
  called by `tools/qa/acceptance_run.sh` — which no CI job runs.

What *is* enforced: the capture manifest records a `screenshot_sha256` per state
and the script's `verify` mode recomputes it, so a swapped or truncated frame
fails. That proves the bytes match the manifest; it does not prove the frame
shows the state, and it says nothing about a click. PR #1025 adds a click gate
the acceptance record cannot satisfy with a screenshot.

## What a passing gate does not prove

**Gates that cannot see behaviour.** The five pin gates, the overlay order
contract, the tools smoke test, the Shell Pack checker, the runbook flag audit
and the PR claim check all read text. They can say the source is shaped as
agreed; they cannot say it runs.

**Gates that pass while the product is wrong.**

- The visual gate measures pixels, not meaning. On the committed thin-line
  fixture it reports `changed_pixels = 480`, `mean_delta = 0.055556`,
  `changed_ratio = 0.003472` (8 of 2304 cells) and `max_cell_delta = 16`. All
  three merged thresholds pass; only the supplementary `min_changed_pixels = 24`
  rule fails it. `tools/qa/visual_regression.py` still has no pixel-count rule,
  so the older gate passes the same pair. The merged constants are:

  | Constant | Value | What it measures |
  |---|---|---|
  | `CELL_DELTA` | 6.0 | a cell counts as changed above 6 units on a 0..255 scale; it feeds the ratio |
  | `MAX_MEAN_DELTA` | 1.0 | mean absolute delta across all cells; a uniform one-unit drift passes exactly at the limit |
  | `MAX_CHANGED_RATIO` | 0.004 | of 2304 cells, nine pass (0.003906) and ten fail (0.004340) |
  | `HARD_CELL_DELTA` | 32.0 | any single cell above 32 units fails, however few cells changed |

  A two-pixel change confined to one cell still stays under 24 strong pixels,
  so the supplementary rule narrows the gap rather than closing it. Area
  thresholds are frame-size dependent: the 100x60 block fails on a 320x180
  frame and passes two of three thresholds on 1920x1080.
- A frozen digest passes whatever the file contains, as long as it is the
  recorded bytes. A green protected-asset guard says the bytes equal the pin,
  not that the artwork is approved, original or good.
- A source contract can require the defect (hammer #1). The suite can be fully
  green and forbid the fix.
- `tools/doctor.py` judges the machine. A WARN it calls tolerable can still make
  *your* run impossible: an uncommitted tree is tolerable to the doctor and
  fatal to a bundle that names a commit.
- CI workflow files are not gated at all. `rust.yml` has carried unresolved
  merge markers into the trunk and nothing failed: no test parses the YAML, and
  GitHub reports the lane as a 0 s workflow error rather than a test failure.

**What a human still has to check.** No gate in this tree can do these:

1. That a real pointer click opens the menu, and that the popup is the right
   size on screen. The click-path test evaluates the size function with a JS
   engine against guest-measured metrics; it delivers no event.
2. That a screen reader announces the row. Every accessibility gate is static.
3. That the app launches the application a tile names, on a real desktop. The
   GIO fixtures prove a shim and one `Exec` line, not an installed application.
4. That the acceptance frames show the eight named states. Digests prove the
   bytes are the ones recorded, not what they are pictures of.
5. That a Shell Pack is trusted or signed. `trust` is a declaration; no
   signature is verified and no pack code is executed.
6. That idle memory and CPU meet the 200 MiB / 1% budgets. `measure_qt.py`
   records a 300 s synthetic Xvfb proxy and asserts neither budget.
7. That the dependency inventory is complete. `check_foss_evidence.py` checks
   required files and `UNKNOWN` markers, not a resolved dependency list.
8. That a moved pin was the right decision. Only a person approves a visual
   delta; the guard only proves the bytes moved.

## Gates announced tonight that are not on this trunk

These are real work on branches, and they cannot fail a change at `df390347`.
Do not cite them as protection until the pull request is merged.

| Gate | Would live at | Status at `df390347` |
|---|---|---|
| Whole-repo line-ending contract | `tests/test_c100_line_endings.py` | Absent — PRs #962 / #963 / #972 / #1007 open. What exists: tools smoke rejects CRLF in tracked shell tools, and `.gitattributes` sets `*.sh text eol=lf` |
| Overlay registry gate | `tests/test_c100_overlay_registry_gate.py` | Absent — PR #1019 |
| Read-bounded contract | `tests/test_c100_read_bounded_contract.py` | Absent — PR #1035 (also #995) |
| Cross-panel sentence gate | `tests/test_c100_cross_panel_sentences.py` | Absent — PR #1036 (fix in #1044) |
| Size-gate sweep | `tools/qa/size_gate_sweep.py` | Absent — PR #1037 |
| Bug-pinning audit | `tools/qa/bug_pinning_tests.py` | Absent — PR #1050 |
| Overlay arbitration rules | `tests/test_c100_overlay_arbitration.py` | Absent — PRs #1028 / #1033 |
| State claims | `tools/qa/state_claims.json` | Absent — PRs #967 / #1009. The matrix tool is here; the claims file is not |
| Acceptance click gate | `tools/qa/acceptance_record.py` | Absent — PR #1025 |
| Favorites size gate | launcher favorites reader and its gate | Absent — PR #1043 |
| Dock-icon size gate | `tests/test_c100_dock_icon_size_gate.py` | Absent — PR #1049 |
| Autostart size gate | `tests/test_c100_autostart_consent_gate.py` | Absent — PR #1040. The product still has the `st_size` gate |
| Host doctor the runbook cites | `tools/doctor.py` | **Present** (#903), but the runbook-cited revision with the step-zero flag table is PR #1034 / #1002 |

Three claims in the previous revision of this page are now false and are
corrected here: the visual-gate fixtures **are** on this trunk under
`tests/fixtures/visual_gate/`; `min_changed_pixels = 24` **is** merged in
`tools/qa/visual_gate.py` (#909, `dce70147`), and it is the older
`visual_regression.py` that still passes the thin line; and the Rust
`canopy-evidence` verifier **is** on this trunk under `rust/canopy-evidence/`,
though the Rust lane that would run it does not parse.

## Where to start

| If your change … | Run first |
|---|---|
| edits a pinned QML file, asset or `main.cpp` | `python tools/qa/pin_audit.py report`, then `tests.test_c100_pin_kind_contract` |
| changes a rendered panel | the projection and rendered-half pins, then `qt-evidence` |
| changes an overlay, menu or focus order | `tests/test_c100_overlay_order_source.py`, then the compiled runtime evidence |
| changes a launcher, dock, installer or settings reader | the feature contract module, then grep the diff for `st_size` |
| edits a shell script or a tool | `tests/test_c100_tools_smoke.py` (it catches CRLF) |
| writes a new test | ask whether a correct fix would fail it — nothing else will |
| claims a result in a PR body | `python tools/qa/pr_claim_check.py` (by hand; no workflow runs it) |
