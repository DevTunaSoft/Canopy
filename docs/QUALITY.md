# Quality gates: what each one proves

Fourteen gates can fail a Canopy change. Three are required contexts on a pull
request: `foundation`, `qt-evidence` and `fake-gio-launch-fixture`. The rest run
on a path filter, locally, in the acceptance harness, or not yet on the trunk.
A gate is listed only where its command exists in this tree; the one exception
is marked.

## Gate map

| Gate | What it runs | Failing means | Passing does not prove |
|---|---|---|---|
| Foundation | `foundation.yml`: `python tools/check_foundation.py`, which runs the shape checks and the state-matrix recount, `tools/check_foss_evidence.py`, `test_foss_evidence.py`, `tools/protected_asset_guard.py verify --root .` and `selftest`, `test_ci_fault_injection_regressions.py` and the full suite through `tools/run_tests.py`'s shards (same discovery and test ids as `python -m unittest discover -s tests`) | a required file is missing or empty, a local Markdown link is broken, the tagline is gone, a state claim is not transition-dependent, the state-matrix docs figure disagrees with the tool, license or SBOM evidence drifted, an asset pin moved, or any Python test failed | Qt compiles, the app runs, a guest exists, a pixel is correct, or owner approval |
| Classic Qt build | `classic-qt.yml`: `cmake -S prototype/classic -B build/classic -G Ninja`; `cmake --build build/classic --parallel 2`; `tools/ci/run_qt_tests.sh --no-configure --no-build --build-dir build/classic --require-toolchain` | configure, compile, a missing Qt6Test component, a stale test binary, an unregistered ctest name, a skipped ctest, or a failing test | the binary renders correctly, a real desktop session exists, or a click does anything |
| Qt test execution | `tools/ci/run_qt_tests.sh`: builds `canopy-safe-uri-open-test`, `canopy-single-instance-test` and `canopy-file-manager-backend-test`; `ctest -V -R '^(canopy-safe-uri-open-test\|canopy_single_instance_guard\|canopy-file-manager-backend-test)$'` with JUnit parsing; the `ctest -N` registration set must equal the executed set; then the SafeUriOpen behaviour matrix with zero skips | a registered test did not run, was skipped, failed, produced no JUnit, CMake registered a test the script does not name, or the matrix skipped because the toolchain was absent | real GIO, a Plasma session, application launch, or visual behaviour |
| Classic Qt runtime evidence | `classic-qt.yml`: export and validate the v3 five-icon pack; run the real-GIO launcher fixtures and require their marker files; `tools/qt_smoke.py`; three `--self-test-screenshot` captures at 1920x1080, 1200x750 and 760x500 checked by `tools/check_screenshot.py`; frozen-icon identity diff; `tools/measure_qt.py ... --seconds 300 --baseline docs/evidence/qt-idle-baseline.json` | the pack falls back or mismatches, a launcher marker is absent, no window appears, a screenshot has the wrong size, the frozen pixels moved, or the idle sample exceeds 2x the recorded CPU/PSS envelope (any other idle result passes and prints its numbers; an unmeasured host prints `NO_BASELINE`) | a Mint or Plasma desktop, a human-visible click, owner visual approval, real PSS, GPU use, wakeups, or the 200 MiB/1% budgets; this is Xvfb and a software renderer |
| Fake-GIO launch fixture | `classic-launch-fixture.yml`: `tools/qa/fake_gio_launch_fixture/run_fixture.sh`, then `tools/qa/fake_gio_evidence_gate.py`; 11 cases plus the no-GIO fallback, six mappings, four refusals, and production source SHA-256 checks | a mapping or refusal changed, a case did not pass, the no-GIO build launched, or the tested production source is not the pinned source | real GLib or GIO, an installed application, an actual launch, a desktop, visual output, or screen-reader output. The workflow labels the evidence SYNTHETIC |
| Rust workflow | `.github/workflows/rust.yml`: pinned `rust-toolchain.toml` channel, `cargo tree --workspace --locked`, `cargo fmt --all --check`, `cargo clippy --all-targets --locked -- -D warnings`, `cargo test --locked --all-targets`, `cargo test --locked --doc` | the compiler differs from the pin, a third-party dependency appears, formatting or a lint fails, or a test fails | Python, Qt, desktop or Shell Pack behaviour. It runs only when `rust/**` or the workflow changes, so a docs or Python PR gets no Rust result |
| Protected asset guard | `tools/protected_asset_guard.py verify --root .` and `selftest`: 12 literal SHA-256 and byte-count pins for two wallpapers, eight icon masters, `DockTile.qml` and `Theme.qml`; rejects symlinks, missing files, wrong bytes and unexpected members | any pinned byte, byte count, file type or directory member differs | that the artwork is approved, original, correctly licensed, or visually good. It proves only that the bytes equal the pin |
| Visual projection pins | `tests/test_classic_status_a11y.py`: `BASE_VISUAL_PROJECTION_SHA256` hashes five QML files after removing every `Accessible.*` line and the A11Y-ANNOUNCE block | a line outside the accessibility projection changed in one of those five files | that accessibility works, that a screen reader announces, or that a real render matches. An accessibility-only edit is deliberately invisible to this pin |
| Rendered-half pins | `tests/test_nd041_native_settings_controls_wiring.py`: `RENDERED_VISUAL_SHA256` hashes `SettingsPanel.qml` and `QuickControlsOverlay.qml` from the first `visible: opened` line to EOF at base `7535c0e9` | any byte in the rendered half of either panel changed | runtime behaviour, a click, or the code above the boundary. The pin says the rendered half is byte-identical, not that it is correct |
| Blob pins | `tests/test_classic_qt_source.py` and `tests/test_classic_dock_frozen.py`: `git show HEAD:<path>` then git blob SHA-1 for the approved manifest, eight approved PNGs, three wallpaper copies and `DockTile.qml`; also a dock FNV-1a hash | a committed blob changed or is missing, or the dock block changed | that the working tree matches HEAD, that replacement art is approved, or that the app renders. An uncommitted local edit still passes because the gate reads `HEAD:` |
| Acceptance harness manifest | `tools/qa/capture_classic_acceptance.sh` drives a reachable guest over SSH and writes eight named states plus `manifest.json`, and `--verify` re-hashes every screenshot it names **and** compares the manifest's `capture_script_sha256` with the script running the check; `tests/test_c100_acceptance_script_contract.py` (source, fail-closed and exit-status contracts), `tests/test_c100_acceptance_script_contract_capture.py` (stub capture and manifest mutations, including a forged harness digest) and `tests/test_c100_acceptance_script_contract_guest.py` (guest dispatch and self-check) check `bash -n`, required flags, triggers and manifest keys over the shared fixtures in `tests/acceptance_script_contract_support.py` | the script contract drifted, a required flag lost its fail-closed check, a state trigger disappeared, a screenshot's bytes no longer match its digest, or the manifest's harness digest is absent, not a sha256, or a digest of a different capture script | that a capture ran, that the guest was reachable, that the frames show the named states, that the capture came from this commit, or that any image is the right image. No CI job runs the capture |
| canopy-evidence verifier | Not on the trunk. PR #868 adds `rust/canopy-evidence`; on that branch `cargo test --locked -p canopy-evidence` exercises strict JSON, the closed manifest schema, state counts, complete-PNG checks, path containment and refusal of approval claims | on that branch, a verifier test fails. On this trunk it cannot fail because it is absent | that any real manifest was verified. It is a library with no CI step that consumes a capture; today's writer records no image digest, so a valid PNG swapped for another valid PNG passes, and metadata such as triggers and window lists is unbound |
| Shell Pack metadata and trust checks | `tools/check_shell_pack.py` plus `tests/test_check_shell_pack.py` and `tests/test_c100_shellpack_loader.py`; the loader's `prepare`, `apply`, `verify` and `rollback` decisions | the manifest shape is wrong, a path escapes, a symlink appears, a digest or mode mismatches, an untrusted QML file is executable, or a rollback would delete unowned or modified content | that a pack is trusted, signed, installable or runnable. `trust` is a declaration, not proof; the checker never executes pack code and no signature is verified |
| Classic user menu | `classic-user-menu.yml`: `tests/test_classic_preview_menu.py` plus `tools/register_classic_preview.py install`, `status`, `uninstall` in a disposable XDG home, `desktop-file-validate`, and a modified-file refusal | registration, validation, reversibility or the modified-file guard fails | that the application starts or that a menu entry appears in a real desktop. It is pull-request-only and path-filtered, and it executes no application |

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

## The foundation gate: fast, and how it stays honest

The gate used to run the suite serially: 61 minutes on a Windows host. That is
long enough that people narrow the run instead of widening it, so the gate now
runs the suite through `tools/run_tests.py` -- roughly 11 minutes on an idle
host, with the same discovery, modules and test ids. Speed is only worth having
if the verdict is unchanged, so the rules it keeps are explicit:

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
  `tools/ci/build_status_probe.py` before the suite, so
  `test_c100_status_probe_contract` and `test_c100_volume_parity` exercise the
  real binary instead of reporting `OK (skipped=20)`; only a host with no cargo
  at all may skip, and that skip names every path searched for it.

That rule has three shapes for a *missing* input and no fourth: an absent
toolchain is a skip that names what is missing, a missing artifact is a failure
that names the artifact, and a skipped run is never reported as a pass.
`pr-claim-check` follows it too — a body it cannot read is a `SKIP` on a
developer host and a `FAIL` on the
`pull_request` gate (`tools/check_foundation.py`); the refresh contract names a
degraded read in its result instead of swallowing it
(`canopy_features/quick_controls/rust_status_adapter.py`).

An input it *can* read but cannot check is a fourth case, and it is neither a
pass nor a skip. `UNVERIFIABLE: pr-claim-check: claims=N checked=0` names every
claim the job could not observe and why it is open, an Actions warning
annotation and the job-summary section repeat it where a reviewer looking at a
green check will see it, and the report is written to
`$RUNNER_TEMP/pr-claim-report.json` (`PR_CLAIM_CHECK_RECORD` overrides the path)
for a later audit. A required check that verified none of the body's claims must
not be indistinguishable from one that verified them.

* `--shape-only` prints `SHAPE PASS (suite not run)` and never `PASS`.
* The gate holds `tools/qa/integrator_lock.py` -- the merge train's lock -- for
  its whole run, and refuses to start beside another gate, naming the holder.
  Nine suite modules use a machine-wide resource (a fixed temp path, a bound
  port, the git state), so two gates on one host would collide.
* A unit whose outcome depends on host load is named by the gate and reported
  as `LOAD_SENSITIVE`: neither a pass nor a product failure. The list is
  currently empty. The two modules and one class fixture that used to carry
  fixed internal timeouts now wait for a child's exit or output under a stated
  deadline (`tests/load_safety.py`), which a slow host reaches and a wedged
  child does not, so a failure in them is a product failure.

The gate's own wall clock and shard count are printed on the `STEP suite` line,
so a slow host is visible in the output rather than inferred from a timeout.

## State matrix coverage

The shell state matrix is enumerated by `tools/qa/state_matrix.py`; every claim
in `tools/qa/state_claims.json` is audited by
`tools/qa/state_matrix_verify.py`. The audit rejects a claim whose cited test is
true while the state is off, so a covered state names a test that drives the
transition, not a test that merely reads the QML text.

`tools/check_foundation.py` runs this check in the `foundation` job and fails
when the table below disagrees with the tool.

| total | reachable | impossible | covered | missing | command |
|---:|---:|---:|---:|---:|---|
| 1280 | 524 | 756 | 1 | 523 | `python tools/qa/state_matrix_verify.py --claims tools/qa/state_claims.json` |

The one covered state is `settings/none/idle/overlays/unlocked/none`. The
quick-controls state `quick-controls/none/idle/overlays/unlocked/none` is **not**
covered at this trunk: #1009's claim cites a test against a
`QuickControlsBridge` class that `prototype/classic/main.cpp` no longer
declares, so the claim is rejected and the state stays missing. #1066 measured
2 covered / 522 missing on its older base; on this trunk the honest reading is
1 / 523.

The cited test needs a compiled artifact; `--execute` reports `SKIP` with the
missing artifact named and never reports `PASS` for a skipped run.

## The visual regression gate: what its thresholds miss

`tools/qa/visual_regression.py` compares a capture with an approved baseline by
reducing both to a 64-column grid of mean luminance and mean alpha; rows follow
the aspect ratio, so a 1920x1080 frame gives 64x36 (2304 cells) and a square
64x64 frame gives 64x64 (4096 cells). It is not one of the fourteen gates above:
no workflow or acceptance script runs it, so it fails nothing unless someone
runs it by hand. Its decoder and comparison do run under Foundation through
`tests/test_c100_visual_regression_gate.py`.

### What each threshold measures

| Constant | Value | What it measures |
|---|---|---|
| `CELL_DELTA` | 6.0 | Classifies a cell as changed when its mean luminance or alpha moves more than 6 units on a 0..255 scale. It fails nothing on its own; it feeds the ratio |
| `MAX_MEAN_DELTA` | 1.0 | The mean absolute delta across all cells. A uniform one-unit drift over the whole grid passes exactly at the limit, because the test is greater-than; two units fail |
| `MAX_CHANGED_RATIO` | 0.004 | The fraction of cells allowed to change. Of 2304 cells, nine pass (0.003906) and ten fail (0.004340) |
| `HARD_CELL_DELTA` | 32.0 | Any single cell above 32 units fails, however few cells changed |

### The measured gap

The fixture pairs are the generated PNGs in PR #909
(`tests/fixtures/visual_gate/`, which is not on this trunk); the numbers are
those pairs measured against the three thresholds above.

| Fixture | Frame | Mean delta | Changed cells | Ratio | Max cell delta | Pixels > 8 units | Result |
|---|---|---|---|---|---|---|---|
| 2x240 px line | 1920x1080 | 0.056 | 8 of 2304 | 0.003472 | 16 | 480 | passes all three |
| 100x60 px block | 320x180 | 24.479 | 240 of 2304 | 0.104167 | 235 | 6000 | fails all three |
| alpha-only 16x16, 255 to 128 | 64x64 | 7.938 | 256 of 4096 | 0.0625 | 127 | 256 | fails all three |

The line is the defect that started this: a two-pixel-wide popup edge 240 pixels
tall. Every one of the 480 pixels it changes differs by more than 8 units, and
the frame still passes. The mean delta is 128/2304 = 0.055556 against 1.0 and the
worst cell is 16 against 32, so those two rules are nowhere near firing. Only
the cell count is close: eight cells changed, where nine would still pass and
ten would fail. `Comparison` rounds `mean_delta` to three decimals, which is why
the gate prints 0.056 while the exact value is 0.055556.

**A small block is caught at one frame size and missed at another.** The
100x60 block above measures 24.479 mean and 0.104167 changed ratio on a 320x180
frame, but the acceptance frame is 1920x1080: the same block there measures
0.738 mean and 0.003472 ratio, both under their thresholds, so only
`HARD_CELL_DELTA` would fire. Area thresholds are frame-size dependent, and a
fixture that fails on a quarter-screen frame does not prove the same defect
fails on the frame we ship. `fails all three` in the table above describes the
fixture as committed, not the defect on an acceptance frame.

**A thin feature is missed by a cell-ratio rule by construction.** A cell
averages 900 pixels (30x30 on a 1080p frame), so a two-pixel-wide line can only
move the cells in the rows it crosses, and the number of cells it changes scales
with its height rather than with how much of the frame it spoils.

### The rule that catches it, proposed and not merged

PR #909 proposes `min_changed_pixels = 24` in `tools/qa/visual_gate.py`: a
comparison fails when at least 24 pixels differ from the baseline by more than 8
units on any channel or on alpha (`pixel_delta = 8.0`). The line (480 pixels),
the block (6000) and the alpha block (256) all fail it, while a single
antialiased pixel counts as one changed pixel and still passes, so the rule
costs the antialiasing tolerance nothing.

That rule is proposed and is not a merged default. `tools/qa/visual_regression.py`
has no pixel-count rule at all, so the gate on this trunk still passes the
two-pixel line. Nothing here says the trunk catches this defect.

### What is still not caught

- A 2-pixel change confined to one cell of a uniform background is still missed
  by a ratio rule: it changes one cell of 2304, and 1/2304 is far below 0.004.
  It also stays under `min_changed_pixels`, because two pixels are fewer than
  24, so that rule narrows the gap rather than closing it.
- The gate measures pixels, not meaning. It can say two frames differ; it cannot
  say which of them is the state the run claimed to capture.
- A passing gate does not mean the frame showed the claimed state. It means this
  capture is close to a baseline a human approved, and nothing about what the
  frame is a picture of.

### On 0.004

I am not proposing a different `MAX_CHANGED_RATIO`, and I do not think one would
fix this. Eight cells changed where nine still pass and ten fail, so area alone
would have to fall below 8/2304 = 0.003472 to catch this fixture — and a
one-pixel line changes fewer cells again, so the next value would miss that
instead. The gap is structural, which is why the answer is a second, named rule
and not a tighter ratio. If someone does want to re-tune a merged constant, that
belongs in a pull request carrying fixtures and negative controls for the new
value; it should not be settled by an edit to this page.

## The discipline that keeps biting

1. A green check is not approval. Only `foundation`, `qt-evidence` and
   `fake-gio-launch-fixture` are required contexts, and green at a SHA says
   those checks ran there. It does not say the change should merge, that a
   visual is approved, or that a release is authorised.
2. A passing offscreen self-test is not evidence that a click works.
   `--self-test-*` invokes the app's own code path under Xvfb; it does not
   deliver a pointer event through the scene, and it cannot see a popup that
   is painted at zero size.
3. A pin moving is a decision, not a chore. Each pin records a reviewed visual
   input, asset or count. Updating it to match your own diff turns the gate into
   a rubber stamp. The PR body names the pin, its file, the old value, the new
   value and the reason.

The live example is the top-bar menus. On trunk `ef4c3b3`, all six buttons
highlighted on a real click and painted nothing. PR #889 measured the cause: the
popup was open at 2 px because `menuPopupSize()` skipped entries that stay
`visible: false` until the popup is mapped. The offscreen self-test and the
source contracts were green while the real click did nothing.

## Claims and the gate that would catch them

| A reader might claim | Gate that catches it |
|---|---|
| My edit changed no rendered pixel. | The visual projection and rendered-half pins, except for code above `visible: opened` in unscanned panels and lines removed by the accessibility projection |
| I did not replace approved art. | The protected asset guard and the blob pins, for committed bytes |
| The code compiles and its tests pass. | Foundation and `qt-evidence` |
| The app launches the application a tile names. | None. Fake-GIO proves a shim, the CI GIO fixture proves one desktop file's `Exec` under Xvfb, and neither is a real installed application on Mint |
| A real click opens a top-bar menu. | None. No gate synthesises a pointer click; PR #889 adds a click-path test but it is unmerged and evaluates a size rule in node |
| The acceptance screenshots are from this commit and show the eight states. | Partly. `--verify` re-hashes every screenshot against the manifest and ties the manifest to the capture script's digest, so an edited image and an old harness both fail by name; nothing ties the capture to a commit or judges the frame. The canopy-evidence verifier is unmerged, and no CI job runs a capture |
| The Shell Pack is trusted or signed. | None. The checker and loader enforce policy over a declared `trust`; no signature check, install or execution |
| Idle memory and CPU meet the 200 MiB and 1% budgets. | None. `measure_qt.py` records a 300 second synthetic Xvfb proxy and fails only on a >2x gross regression against `docs/evidence/qt-idle-baseline.json`; it does not assert either budget, and an unmeasured host prints `NO_BASELINE` |
| Every dependency licence is known. | None. `check_foss_evidence.py` checks required files and SBOM `UNKNOWN` markers, not a dependency inventory |
| Status changes are announced to a screen reader. | None. The accessibility gate is static; no AT-SPI or screen reader runs |
| The Rust verifier checked my manifest. | None on a docs or Python PR. `rust.yml` runs only for `rust/**` changes, and PR #868 is not merged |
| These docs links resolve, and the rest of the foundation job ran. | `tools/check_foundation.py` (`--shape-only` covers only this row) |
