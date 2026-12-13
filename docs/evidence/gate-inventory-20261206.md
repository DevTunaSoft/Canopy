# Gate inventory: can each one fail? — 2026-12-06

Every step `tools/check_foundation.py` runs and every required check in
`.github/workflows/`, taken one at a time: **can it go red?** Each answer below
is either an executed break (mutation applied in this worktree, step observed
RED, mutation reverted) or a named reason the step cannot fail.

Base: `1e4b3926` (trunk, merge of #1201). Worktree `C:/tmp/gate-inventory-20261206`,
branch `docs/gate-inventory-20261206`. Nothing was fixed: this is a ledger.
`.github/` was read only, and `tools/check_foundation.py` is unmodified
(`git diff 1e4b3926 -- .github tools/check_foundation.py` is empty).

Green baseline is real, not assumed: the three required workflows all succeeded
at `1e4b3926` (runs `47722248013`, `47722248065`, `47722248002`), and every step
below was watched at that tip.

## The framing that matters

GitHub enforces **three** contexts on `main`, on
`integration/canopy-plasma6-20261127` and on
`integration/canopy-classic-20261123`:

```
foundation, qt-evidence, fake-gio-launch-fixture
```

(query: `gh api repos/DevTunaSoft/Canopy/branches/<branch>/protection`)

Everything else — `pins`, `rust`, `classic-user-menu`, `review-supervisor` — is
advisory. A red `pins` job does not stop a merge, and `rust` additionally carries
a `paths:` filter, which is the exact anti-pattern `pins.yml`'s own header warns
about ("a required check that a filter skips is reported as skipped, and GitHub
counts a skipped required check as success"). So the ledger has two halves:
**required** (what a merge actually earns) and **advisory** (what a human would
have to read).

54 step-level checks across the seven workflows were inventoried. Evidence
classes:

| tag | meaning |
| --- | --- |
| `EXEC` | a break was applied in this worktree and the step went RED; the exact break is in the row and the command in *Reproduce* |
| `CODE` | the step has no assertion of its own; it is red only if the program it invokes exits nonzero — read from source, and the CI log confirms that program does the work |
| `NONE` | the step cannot go red for the reason it exists |

## 1. `foundation` — required — 10 steps

| gate | what it claims | can it fail? (proved how) | what it would miss |
| --- | --- | --- | --- |
| `shape` | required docs exist, are non-empty, local Markdown links resolve, README keeps the tagline | **yes, EXEC** — one `.` removed from the tagline → `FAIL: README missing current Canopy tagline`, `SHAPE FAIL` | links are scanned **only in the five required files**; a dead relative link appended to `docs/evidence/UNFALSIFIABLE_20261204.md` → `SHAPE PASS` (EXEC). `LOCAL_LINK` carries `(?<!!)`, so a dead **image** link in `docs/QUALITY.md` → `SHAPE PASS` (EXEC). "Non-empty" is the only content check, so any prose passes |
| `state-matrix` | the coverage ledger is honest and `docs/QUALITY.md` agrees with the tool | **yes on docs, no on coverage, EXEC** — `523`→`522` in `docs/QUALITY.md` → `FAIL: docs/QUALITY.md says 522 missing but the tool measures 523` | the number itself: `STEP state-matrix: ok — … 523 missing`. Nothing runs `--fail-on missing`; 40.9% of the 1,280-cell matrix has no test, no evidence and no reason. Documented in `docs/evidence/state-matrix-triage-20261206.md` (#1201); reproduced here |
| `pr-claim-check` | a PR body that claims a head other than this one, or a merge that has not happened, fails the gate | **yes, EXEC** — a body claiming `0123…4567` against head `1e4b3926…` → `FAIL: claims=1 contradicted=1`; on a gate host with no event and no body → `FAIL: the checker did not run` | **a body with no recognisable claim returns `SKIP … NO_CLAIMS`, which is green on the gate host** (EXEC). And a PASS line absorbs unobservable claims: `All checks green. Commit tested: <head>` → `PASS: claims=2 contradicted=0 unverifiable=1`. The cheapest way to pass this gate is to claim nothing. Precision already measured at 0/12 (#1206) |
| `foss-evidence` | LICENSE/LICENSE.GPL-3.0 byte-exact, NOTICE present, SBOM keeps `UNKNOWN` where no licence was verified | **yes, EXEC** — one newline appended to `LICENSE` → `FAIL: SHA-256 mismatch for LICENSE`; a first-party licence flipped to MIT → `FAIL: first-party license claim changed` | the SBOM's own provenance. `generated_for.base_commit` is compared to the constant `EXPECTED_BASE_COMMIT = 5ac9badf…` at `tools/check_foss_evidence.py:33,104` — a string in one file compared to a string in another. The committed SBOM is **1,871 commits behind** this tree (`git log --oneline 5ac9badf..1e4b3926 \| wc -l`) and the step is green. Component hashes are decorative: zeroing `components[0].hashes.binary_sha256` → `PASS` (EXEC). No dependency inventory is compared to `Cargo.lock` or any package set |
| `foss-evidence-tests` | `test_foss_evidence.py` covers the FOSS rules | **yes, EXEC** — the `LICENSE.GPL-3.0` digest constant changed → `FAILED (failures=1)` | the NOTICE `UNKNOWN` rule (`check_foss_evidence.py:84`) has **no test**: `if False and UNKNOWN_MARKER not in notice` → `Ran 7 tests … OK` (EXEC). `test_stale_base_pin_fails` rewrites the SBOM in a temp copy; it proves the constant is compared, never that the SBOM describes the tree |
| `asset-pins` | 12 protected files and 3 protected directories are byte-identical to their pins | **yes, EXEC** — one newline appended to `prototype/classic/Theme.qml` → `PROTECTED ASSET GUARD FAIL checked=12 problems=1` | a pin system of its own: 12 files here versus the 48 (of 73) in `pin_audit`. Nothing reconciles the two lists, and nothing here covers the QML that carries the actual pixel layout (`Main.qml`, panels) |
| `asset-pin-selftest` | the guard is green on a synthetic tree and red on three controls | **yes, EXEC** — `check()` forced to answer `PASS` → `SELFTEST_FAIL: negative control passed guard: wrong_bytes` | it tests the guard, not the assets; a wrong *pin value* is caught by `asset-pins`, not here |
| `fault-injection` | deterministic regressions for the classifier, host events, native display, quick controls, approved-asset pins and the workflow triggers | **yes, EXEC** — `verify_approved_assets()` made to return `[]` → `FAILED (failures=2)` | `test_required_contexts_are_unchanged` asserts three job **keys** exist in three YAML files (`foundation.yml`, `classic-qt.yml`, `classic-launch-fixture.yml`) and that `ci-regressions:` is absent. It performs no API call. It is named after the branch-protection required contexts and cannot observe them; if `foundation` were removed from protection tomorrow the test stays green |
| `status-probe-build` | a real `canopy-status` binary exists before the 20 wire-contract tests run, so they are not `OK (skipped=20)` | **yes, EXEC** — an unclosed delimiter in `rust/canopy-status/src/main.rs` → `FAIL: status-probe-build: cargo exited 101`; green build takes 49.9 s | on a host with no cargo that is not a gate host it prints `SKIPPED` and exits 0 (by design, `tools/ci/status_probe.py` `contract_problems`). A developer's green gate therefore does not include the wire contract |
| `suite` | one verdict over every discovered test id; a shard with no verdict, a timeout, an empty run or an uncovered id is a failure | **yes, EXEC** — a scratch step with one failing module through `run_gate` → `STEP suite: FAILED … 1 tests run, 1 failed` and `FAIL: suite: the sharded run executed 0 tests` for the empty case; the coverage rule fires at 10,607 discovered ids | nothing structural found. It is the strongest gate in the inventory: `run_gate` re-discovers the real suite (10,607 ids) even when the step is pointed elsewhere, so a 2-test step cannot pass. Its weak point is the 5-minute job timeout against a 3 m 02 s measured job |

## 2. `pins` — advisory — 3 checks

| gate | what it claims | can it fail? (proved how) | what it would miss |
| --- | --- | --- | --- |
| `Require both pin tools` | a missing `pin_audit.py` or pin-kind test fails the job instead of skipping | **yes, CODE** — `[ -f ]` on both paths, `exit 1` with an `::error` annotation | — |
| `Run pin audit (check mode)` | every recomputed pin equals what its owning function produces | **yes, EXEC** — one hex digit of `BASE_VISUAL_PROJECTION_SHA256` flipped → `STALE … 48 pin(s): 47 match, 1 stale`, exit 1 | (a) **25 of 73 discovered pins are never recomputed** — `Inventory: 73 pin(s) - 48 recomputed …, 25 not (2 git-blob, 17 sha256, 2 text-sha256, 3 unverified, 1 rendered-half)`. The wrapper prints only the totals line, so the 25 never reach the job summary. (b) The verdict is 100% the tool's exit code: with a stale pin and exit 0 the step prints `### pin_audit.py check: PASS (exit 0, 1 stale)` and exits 0 (EXEC, HARNESS — verbatim step body + stub tool) |
| `Run pin-kind contract test` | each pin is computed with the function its table owns | **yes, EXEC** — the same one-digit flip → `PIN_KIND_CONTRACT_FAILURE`, `FAILED (failures=1)` | pins that no table claims: the contract only sees tables it can parse (`PIN_KIND_COVERAGE_GAP` is fail-closed, but the 25 unrecomputed pins above are outside every table) |

## 3. `rust` — advisory, path-filtered — 7 checks

| gate | what it claims | can it fail? (proved how) | what it would miss |
| --- | --- | --- | --- |
| `Install the pinned toolchain` | the channel from `rust/rust-toolchain.toml` is installed with rustfmt and clippy | **yes, CODE** — empty channel → `exit 1`; rustup failure aborts under `set -euo pipefail` | — |
| `Verify the toolchain matches the pin` | `rustc --version` equals the pinned channel | **no, EXEC — pure tautology.** Set `channel = "1.99.0"`: the step printed `pinned=1.99.0 actual=1.99.0`, exit 0 (and rustup auto-installed it). `rustc` inside `rust/` is a rustup shim that resolves `rust-toolchain.toml`, so the observed value is *derived from the pin*. The only way this step fails is a channel rustup cannot install, which already failed in the step above | any disagreement between the pin and the compiler that actually builds. It cannot detect a stale pin, a wrong pin, or a runner whose default toolchain differs |
| `Assert the workspace has no third-party dependencies` | no crate outside `canopy-core/contracts/evidence` appears in the tree | **yes, CODE** — any surviving line is `exit 1`; the filter is `grep -Ev '^canopy-(core\|contracts\|evidence) v'` | it is a **name allowlist over `cargo tree` output**, not an inspection of `Cargo.lock`, vendored sources or build scripts. A dependency literally named `canopy-core` from a registry would be filtered out. `--edges normal` decides what is printed at all |
| `cargo fmt --check` | the workspace is rustfmt-clean | **yes, EXEC** — a misformatted `fn` appended to `canopy-core/src/lib.rs` → exit 1, diff printed | — |
| `cargo clippy -D warnings` | no clippy finding at any level | **yes, EXEC** — `&Vec<u8>` argument → `error: writing &Vec instead of &[_]`, exit 101 | lints that are `allow`-ed in source, and anything clippy does not model |
| `cargo test` | every unit and integration test in the workspace passes | **yes, EXEC** — a deliberate `assert_eq!(1, 2)` → `test result: FAILED. 8 passed; 1 failed`, exit 101 | — |
| `cargo test --doc` | every doctest passes | **yes, EXEC** — 5 doctests exist and are executed (5 passed); a broken example fails the runner | — |

Path filter: `rust.yml` runs only when `rust/**` changes. Since `rust` is not a
required context the skip is harmless today, but if it is ever added to
protection the filter makes it a green no-op on every non-Rust PR.

## 4. `qt-evidence` — required — 25 checks

The host has no Qt 6, no Xvfb and no `qmake6`, so these were **not** broken
here. Each verdict below is `CODE` from the step body plus the run log at
`1e4b3926` (`gh run view 47722248065 --log`), which shows what the step actually
printed.

| gate | what it claims | can it fail? (proved how) | what it would miss |
| --- | --- | --- | --- |
| `Configure` / `Compile` | the real Classic binary builds | **yes, CODE** — cmake/ninja exit status, with one cache-repair rebuild | — |
| `Execute the compiled Qt tests and the SafeUriOpen behaviour matrix` | ctest's 3 binaries and the SafeUriOpen matrix run with zero skips | **yes, CODE** — `--require-toolchain`, per-test registration, `MATRIX_TESTS=32 SKIPPED=0 FAILED=0` in the log | nothing found. 83 QtTest cases plus 32 matrix cases executed at the tip |
| `Stage exact SHA-verified v3 five-icon production pack` | the 15 PNGs are exported from the pinned masters and match a bounded RGB identity | **yes, CODE** — `grep -qx 'V3_PACK_NORMALIZED_IDENTITY_PASS…'`, plus two validator runs | — |
| `Verify real GIO launcher path and opt-in safety` | `CANOPY_GIO_ENABLED`, the fixture launch, and a marker file that only a real GIO launch creates | **yes, CODE** — `grep -q CANOPY_GIO_ENABLED` and `test -f "$marker"` | — |
| `Verify the Files dock leads to the preview, not a process` | one activation line, the preview outcome, and **no** marker file | **yes, CODE** — three greps plus `test ! -f` | — |
| `Verify {Browser,Mail,Calendar,Photos,Terminal} dock reaches the real GIO launcher` | the tile activated and a marker file exists | **yes, CODE** — `test -f "$marker"` after the fixture run | — |
| `Verify {Browser,Mail,Calendar,Photos,Terminal} dock refusal is visible without …` | the refusal text is on the dock status card | **yes, CODE (exit only)** — the step asserts nothing: its body is `mkdir` + the binary. The assertions are `return 1` paths inside `prototype/classic/main.cpp` (e.g. `BROWSER_DOCK_FIXTURE_FAIL: refusal not visible to user`) | the step text cannot distinguish "the fixture ran and refused" from "the fixture is gone and the binary exits 0". Its siblings (`Files`, the five launches) grep their own `_FIXTURE_PASS` line; these five do not. A neutered `--self-test-*-dock-status` path that still exits 0 is green |
| `Verify the dock card keeps every message it owes` | two refusals in one dwell window, first keeps its turn, card closes | **yes, CODE (exit only)** — `DOCK_DISCLOSURE_QUEUE_FAIL` → `return 1` in `main.cpp` | same shape as above: no output assertion in the step |
| `Verify Classic dock launch source contracts` | four unittest modules | **yes, CODE** — unittest exit status | — |
| `Verify approved eight-icon artwork` | three unittest modules | **yes, CODE** | — |
| `Require verified v3 production pack in the compiled runtime` | `FIVE_PRODUCTION_PACK_VERIFIED=1`, no fallback marker, screenshot dimensions | **yes, CODE** — `grep -qx`, an `if grep -q FALLBACK\|FAIL` guard, `check_screenshot` | — |
| `Verify five-dock gates and CI pack contracts` | five unittest modules | **yes, CODE** | — |
| `Headless startup smoke test` | the binary opens a visible QML window and stays alive 5 s with no actionable QML diagnostics | **yes, CODE** — `tools/qt_smoke.py` returns 1 on early exit, QML diagnostics, or no visible window | — |
| `Capture three real screenshots from the compiled binary` | three real screenshots at 1920×1080, 1200×750, 760×500 | **yes, but not on content, EXEC** — a **uniformly black** 1920×1080 PNG and a black 1200×750 PNG both pass `tools/check_screenshot.py` (generated with a 12-line PNG writer; output `PASS: valid PNG 1920x1080`) | the entire visual claim. The check is PNG signature, chunk CRCs, IHDR width/height. A blank window, a black frame or a garbage render of the right size is green. "Three real screenshots" is true only in the sense that the binary wrote three files |
| `Verify bounded frozen-icon identity with the staged v3 pack` | the five icons moved into the centre band and no other pixel changed | **yes, CODE** — pixel comparison between two runs, bounded jitter | compares two renders of the same binary; it cannot see a defect present in both |
| `Sample SYNTHETIC CI-SCOPED idle CPU/PSS proxy under Xvfb (real 5-min PSS/GPU/wakeups NOT_RUN)` | 300 s of idle CPU and PSS sampled from the compiled binary | **no, EXEC by inspection of the only failure paths** — the step runs `measure_qt.py … --seconds 300` and asserts nothing. In the tip's log it printed `cpu_percent_one_core: 0.007, pss_kib_start: 59658, pss_kib_end: 62846`; the tool raises only if the process dies or never signals a window | any regression in the numbers it exists to measure: 100% CPU or a 10× PSS still pass. It re-proves liveness that the 5-second smoke test already proved, for 300 seconds of every PR |
| `Upload compile and runtime evidence` | evidence is attached to the run | **no, CODE** — `if: always()` and `if-no-files-found: warn` | a run with no evidence uploads nothing and stays green |

## 5. `fake-gio-launch-fixture` — required — 2 checks

| gate | what it claims | can it fail? (proved how) | what it would miss |
| --- | --- | --- | --- |
| `Build and run fake-GIO mapping and refusal fixture` | the production `SystemAppLauncher` maps six dock tiles and refuses four paths against a fake GIO shim | **yes, CODE** — compile and fixture exit status | synthetic only; the workflow says so itself (`REAL_GIO: NOT_RUN`) |
| `Assert exact case contract and emit labelled evidence` | exact case set, exact order, exact call log, no `CASE_FAIL`, `classification: SYNTHETIC` | **yes, CODE — and it is the strictest assertion in the repository.** `fake_gio_evidence_gate._parse_report` rejects a duplicate case, a reordered case set, an unexpected line, a duplicate SUMMARY, any `CASE_FAIL`, and an unexpected line count; the shell then greps each named case and the JSON labels | a harness that prints the same strings without exercising the production mapping. The evidence is self-reported by the binary under test; nothing compares the call log against an independent record |
| `Upload synthetic fixture evidence` | evidence is attached | **no, CODE** — `if: always()`, `if-no-files-found: warn` | — |

## 6. `classic-user-menu` — advisory, path-filtered — 4 checks

| gate | what it claims | can it fail? (proved how) | what it would miss |
| --- | --- | --- | --- |
| `Run complete registration negative-control tests` | 27 negative controls over the desktop-entry registration | **yes, EXEC locally** — `Ran 27 tests … OK` on this host; failures propagate as exit status | not a required check, and the `paths:` filter means most PRs skip it entirely |
| `Prepare real executable fixture, not a symlink` | a real copy of `/usr/bin/true`, mode 0700, not a symlink | **yes, CODE** — `test ! -L` and `test -f` | — |
| `Validate real desktop entry and remove it in disposable XDG home` | install → `desktop-file-validate` → status transitions → uninstall → file gone | **yes, CODE** — four `grep -q` state assertions plus `test ! -e` | `desktop-file-validate` is a facility: if the apt step fails the job fails, but nothing asserts the validator's *version* |
| `Fail closed when a user modifies a registered desktop entry` | a modified user file is preserved, not deleted | **yes, CODE** — inverted exit test and `CANOPY_PREVIEW_MODIFIED_OR_UNMANAGED` | — |

## 7. `review-supervisor` — advisory, scheduled — 2 checks

| gate | what it claims | can it fail? (proved how) | what it would miss |
| --- | --- | --- | --- |
| `Validate supervisor regression tests` | `test_review_supervisor` passes | **yes, CODE** — unittest exit status | — |
| `Generate bounded review report` | a read-only report of open PRs, issues and checks | **yes, CODE** — `SupervisorError`/`OSError`/`ValueError` → exit 1; a missing token → exit 2 | nothing asserts the report has content: an empty or one-line report is written, `SUPERVISOR_PASS` is printed, and only `if-no-files-found: error` on the upload could object — and the file always exists. The report is also never parsed by anything |

## Tally

Every row in the tables above went red either by an executed break
(**`EXEC`**) or because the program it invokes exits nonzero (**`CODE`**),
with these exceptions — the rows that cannot go red for the reason the step
exists:

| row | why it cannot fail |
| --- | --- |
| `Verify the toolchain matches the pin` (rust) | the pin selects the compiler that reports the version; changing the pin to any installable channel keeps `pinned == actual` |
| `Sample SYNTHETIC idle CPU/PSS proxy` (qt) | no threshold anywhere; the only failure paths are "the process died" and "no window" |
| `Upload compile and runtime evidence` (qt) | `if: always()` + `if-no-files-found: warn` |
| `Upload synthetic fixture evidence` (fake-gio) | same |

And these rows go red on *something* while staying green on the claim in their
name:

| row | what it is green about |
| --- | --- |
| `shape` | links in any file outside the five required ones, and every image link |
| `foss-evidence` | whether the SBOM describes this tree at all (1,871 commits stale; component hashes unverified) |
| `state-matrix` | the 523 missing states; `ok` is a statement about the ledger's honesty, not coverage |
| `pr-claim-check` | a body with no claims (`SKIP`, green on a gate host); unobservable claims inside a `PASS` |
| `Capture three real screenshots` | the picture: a black frame of the right size passes |
| `Run pin audit` | the 25 of 73 pins outside the audit, and a stale count the wrapper prints but does not enforce |
| `Generate bounded review report` | whether the report has any content |
| keyboard gate (inside `suite`) | whether eleven key presses happened, as opposed to six markers being printed |

Two rows are red-on-defect but cover a narrower claim than their name suggests:
`Assert the workspace has no third-party dependencies` is a name allowlist over
`cargo tree` output, and `test_required_contexts_are_unchanged` (inside
`fault-injection`) asserts that three job keys exist in three YAML files — it
never asks GitHub which contexts are required.

## The three already-known cases, confirmed at this tip

These were produced today and are the reason this document exists. Each is
reproduced here against `1e4b3926` so the inventory stands on its own.

1. **Claim checker** — `docs/evidence/claim-checker-error-rate-20261206.md`
   (#1206). New evidence at this tip: on a gate host, a body with
   **no recognisable claim** returns `SKIP … NO_CLAIMS`, i.e. green; a body that
   claims "all checks green" plus a true head returns `PASS … unverifiable=1`.
2. **`state-matrix`** — `docs/evidence/state-matrix-triage-20261206.md` (#1201).
   New evidence: the step is falsifiable on a docs disagreement (523→522 → RED)
   and unfalsifiable on the 523 itself.
3. **Keyboard gate (`files_escape`)** — #1207. New evidence, executed: the eleven
   pinned steps rest on **six distinct markers**. Four steps
   (`overlay_open`, `grid_arrow_first`, `overlay_escape`, `overlay_reopen`) cite
   `SELF_TEST_PASS: actual Qt launcher opens, searches and closes`; two
   (`dock_tab_focus`, `dock_arrow_next`) cite the dock-centring marker.
   Repointing `files_escape` at the dock-centring marker — a state in which the
   Files handler is not involved — leaves all 21 tests green
   (`Ran 21 tests … OK`). `_compiled_step_lines` emits each step's detail from
   `STEPS` (the pinned table), not from the binary, so the only runtime evidence
   for a step is that one of six strings appeared.

## Ranked: the three gates that are green but hollow

Ranked by how much of the repository's assurance rests on the thing that is not
being checked.

### 1. `pr-claim-check` — required, first thing the gate does

The gate that is supposed to keep every other claim honest. Its failure modes
are now all verified: a contradicted head is RED (good), a missing input on a
gate host is RED (good), **a body with no claim is SKIP = green**, and a PASS
line can carry claims it never observed (`unverifiable=1`). Deleting the claims
from a PR body converts any unverifiable statement into a green check, which is
the cheapest possible way to satisfy it.

*Smallest change that makes it real:* when `claim_required(env)` is true, treat
`STATUS_NO_CLAIMS` as `_input_fail("the body makes no claim this gate can
check")` instead of `_skip`. One branch in `check_pr_claims`
(`tools/check_foundation.py:676-678`), one test beside the existing
`NO_CLAIMS` case. It goes red on every body that claims nothing, which is the
point: on a gate host, "nothing to check" is not a pass.

### 2. `foss-evidence` (SBOM provenance) — required, `foundation` step 4

A required check whose central artefact has not described this tree for 1,871
commits. `EXPECTED_BASE_COMMIT` is a constant in the tool compared to a string
in the SBOM; both can be edited together in one commit and the step is green.
Component hashes are written, displayed and never verified — zeroing
`binary_sha256` for the shipped KPackage is `PASS`. The step's own verdict line
("license texts verified, UNKNOWN preserved") is true and is also the whole of
what it knows.

*Smallest change that makes it real:* in the foundation step — which may use
git, unlike `check_foss_evidence.py`, whose test forbids `subprocess` — compare
`SBOM.json → generated_for.base_commit` with `git rev-parse HEAD` (or require it
to be the merge-base of the PR) and fail with `SBOM describes <old>, tree is
<new>`. Six lines in `check_foundation.py`, one test beside
`test_stale_base_pin_fails`. It goes red today, which is the finding.

### 3. Keyboard accessibility gate — required through `foundation`'s suite step

Eleven pinned keyboard steps, six distinct markers, and step details copied from
the gate's own table. Repointing `files_escape` at an unrelated marker leaves 21
tests green, so the step list is a lookup table keyed by "some marker exists",
not a record of eleven key presses. This is the #1207 shape generalised: any
step can be satisfied by any marker the binary happens to print.

*Smallest change that makes it real:* make the map injective and fail closed on
a shared prefix — in `_compiled_step_lines`, refuse unless
`len({prefix for _, _, prefix in COMPILED_STEP_EVIDENCE}) == len(STEPS)`, and
add the five missing per-step markers to the compiled self-test. One assertion
plus five markers; the assertion goes red on the current table, which is the
first honest thing it can say.

### Runners-up, in order

4. **`Capture three real screenshots`** — required; a black frame of the right
   size passes. Smallest fix: require more than one distinct colour and a
   non-trivial byte entropy in `check_screenshot.py`.
5. **`state-matrix`** — required; `ok` on 523 unreviewed states. Smallest fix:
   `--fail-on missing` with the current 523 written down as a ratchet.
6. **`Sample SYNTHETIC idle CPU/PSS proxy`** — required, 300 s per PR, no
   threshold. Smallest fix: a ceiling on `cpu_percent_one_core` and a cap on
   `pss_kib_end / pss_kib_start`.
7. **`pin audit` summary** — advisory; 25 of 73 pins are outside the audit and
   the wrapper's `stale` count is printed but never enforced.
8. **`shape`** — required; a dead link in `docs/evidence/` (where every claim
   in this repository lives) and a dead image link anywhere are both green.

## What this inventory does not say

- `CODE` is weaker evidence than `EXEC`. For the Qt steps the host has no Qt 6,
  Xvfb or `qmake6`, so the assertion was read from the step body and confirmed
  against the tip's run log; the step was not made red by hand.
- The full local sharded suite was started at `--jobs 2` and killed after 23
  minutes with both shards still emitting outcomes and no verdict, on a
  saturated Windows host. The suite step's verdict was therefore proved through
  `run_gate` with a controlled step (`EXEC`), not by breaking a real test inside
  a complete run.
- Nothing here is a fix. No workflow, no test, no pin, no asset and no line of
  `tools/check_foundation.py` was changed.

## Reproduce

```sh
cd C:/tmp/gate-inventory-20261206        # branch docs/gate-inventory-20261206 @ 1e4b3926 + this file
python tools/check_foundation.py --shape-only                # STEP shape: ok / STEP state-matrix: ok — … 523 missing

# 1 shape, docs disagreement, tagline
sed -i 's/| 1280 | 524 | 756 | 1 | 523 |/| 1280 | 524 | 756 | 1 | 522 |/' docs/QUALITY.md
python tools/check_foundation.py --shape-only                # FAIL: docs/QUALITY.md says 522 missing but the tool measures 523
git checkout -- docs/QUALITY.md

# 2 the claim check: a body with no claims
python - <<'PY'
import sys; sys.path.insert(0,'.')
from tools import check_foundation as cf
env={"CANOPY_REQUIRE_PR_CLAIM":"1","PR_CLAIM_CHECK_BODY":"this PR adds a ledger",
     "PR_CLAIM_CHECK_PR":"1","PR_CLAIM_CHECK_HEAD_SHA":"1e4b3926bd7fbe73f938cfe4419b087ee87c7dbd"}
print(cf.check_pr_claims(environ=env)["line"])               # SKIP: … NO_CLAIMS
PY

# 3 FOSS evidence: SBOM hashes are not verified
python - <<'PY'
import json; p='SBOM.json'; d=json.load(open(p)); d['components'][0]['hashes']['binary_sha256']='0'*64
json.dump(d,open(p,'w'),indent=2)
PY
python tools/check_foss_evidence.py --root .                 # PASS
git checkout -- SBOM.json

# 4 was this SBOM ever about this tree?
git log --oneline 5ac9badf55a98b818077e09301b33097247a5e90..1e4b3926 | wc -l   # 1871

# 5 keyboard gate: point files_escape at an unrelated marker
#    ("files_escape", "launcher", "SELF_TEST_PASS: dock icons horizontally/vertically centred")
python -m unittest tests.test_c100_classic_keyboard_accessibility   # Ran 21 tests … OK

# 6 a black screenshot is a passing screenshot
python tools/check_screenshot.py C:/Users/X1/AppData/Local/Temp/proofs/black-1920x1080.png 1920 1080

# 7 pin audit: stale is red, but 25 of 73 pins are never recomputed
python tools/qa/pin_audit.py check | tail -3                 # 48 pin(s): 48 match … / Inventory: 73 pin(s) …

# 8 rust toolchain "verification" is a tautology
#    channel = "1.99.0" in rust/rust-toolchain.toml then, in rust/:
pinned=$(sed -n 's/^channel = "\(.*\)"$/\1/p' rust-toolchain.toml); \
  actual=$(rustc --version | awk '{print $2}'); echo "pinned=$pinned actual=$actual"; test "$pinned" = "$actual"

# 9 the three required contexts, from the API rather than from a YAML string
gh api repos/DevTunaSoft/Canopy/branches/main/protection \
  -q '.required_status_checks.contexts'
```
