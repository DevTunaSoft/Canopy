# CI gate integrity: which gates can pass while proving nothing, or fail while saying nothing

Scope: `C:/Users/X1/Projects/Canopy`, trunk `integration/canopy-plasma6-20261127` at `dbae33e4`,
all seven files in `.github/workflows/`. 64 steps reviewed. Evidence is taken from
`gh run view <id> --log` on real runs and from one artefact of a failing run.

This is a **patch-only** report. `.github/` is owner-gated; nothing in this branch changes a
workflow. The proposed edits are in `docs/evidence/ci-gate-integrity.patch`, apply to
`dbae33e4` with `git apply`, and change no step's pass/fail semantics — only what a failing
step prints. Findings 5, 6 and 10 have no workflow-level patch, and say why.

## Summary

| # | Workflow | Step | Class | Where it is silent |
|---|---|---|---|---|
| 1 | classic-qt.yml | `Require verified v3 production pack in the compiled runtime` | output redirected to a file never printed; `test -s` silent on both branches | run 47639595048: 1.3 s, **zero** output lines, `exit 1` |
| 2 | classic-qt.yml | `Verify real GIO launcher path and opt-in safety` | `grep -q` / `test -f` with no message | last line is `SYSTEM_APP_LAUNCH_FIXTURE_PASS: …` |
| 3 | classic-qt.yml | the four `…dock reaches the real GIO launcher` steps | `test -f "$marker"` is the whole assertion; output not captured | last line is `MAIL_DOCK_LAUNCH_FIXTURE_PASS: …` |
| 4 | foundation.yml | `Check engineering contract, FOSS evidence, asset pins and the full suite` | all step output written to a temp dir, never printed or uploaded; unittest STEP lines carry no count | green run 47656150801: 13 substantive lines for 10,428 tests |
| 5 | foundation.yml | same step (`suite coverage:` line) | count printed, never asserted, and clamped so it cannot go negative | `10485 discovered, 10428 executed, 65 … skip, 0 never executed` (10428+65 ≠ 10485) |
| 6 | foundation.yml | same step (`LOAD_SENSITIVE` block) | a load flip is announced as "never a product verdict" and turned into a red verdict | `not current.load_sensitive_only` in `healthy` |
| 7 | rust.yml, classic-user-menu.yml | job trigger | `paths:` filter: a skipped required check counts as success | docs-only PR head shows 4 checks, Rust absent |
| 8 | classic-launch-fixture.yml | `Assert exact case contract and emit labelled evidence` | 10 `grep -q` assertions, no message on any branch | only `exit code 1` |
| 9 | classic-qt.yml, classic-launch-fixture.yml | evidence uploads | `if-no-files-found: warn` on an evidence gate | green run with 0 files uploaded |
| 10 | classic-qt.yml ×3, classic-user-menu.yml, review-supervisor.yml | `python -m unittest …` steps | the count is never asserted or printed | `OK` alone cannot say 1 test or 40 |

Steps judged sound: **49 of 64** (list at the end). Two workflows additionally carry a
job-level finding (7) covering 14 further steps.

---

## 1. `test -s` inside a step whose real failure was redirected away

**Workflow:** `classic-qt.yml` · **Step:** `Require verified v3 production pack in the compiled runtime`
**Class:** output redirected to a file that is never printed on failure; `test -s` silent on both branches.

Evidence, run `47639595048` (job `qt-evidence`, branch `perf/classic-lazy-host-panels-20261206`):

```
2026-12-06T10:51:11.1754530Z ##[endgroup]
2026-12-06T10:51:12.5026390Z ##[error]Process completed with exit code 1.
```

That is the entire step: the four commands were echoed by the runner, then nothing. 1.3 s of
execution — long enough for `xvfb-run` to start, far too long for the `test -s` at line 1.

The diagnosis was not in the log at all. It was in the artefact the same job uploaded,
`canopy-classic-qt-evidence/five-production-runtime.log`, whose last two lines are:

```
SELF_TEST_PASS: local top bar clock updates and fits
SELF_TEST_FAIL: quick controls: registered overlay missing from scene
```

So the step did not fail at `test -s`: the manifest existed and had just been hashed
(`3464d1d0…  build/classic/production-icons/manifest.json` at 10:50:59.6027840Z, and the
artefact copy is 2800 bytes). The failing command was the runtime invocation whose output was
redirected to that file, and the only line naming the cause was never printed. The operator's
first reading of this failure was "the pack step did not leave a manifest" — wrong, and it cost
a local rebuild to find out.

Patch (also covers the last-command case): print the missing-file condition and the captured log.

```diff
-          test -s build/classic/production-icons/manifest.json
+          if [ ! -s build/classic/production-icons/manifest.json ]; then
+            echo "FAIL: …/manifest.json missing or empty; the staging step left no verified pack" >&2
+            ls -l build/classic/production-icons >&2 || echo "FAIL: … does not exist" >&2
+            exit 1
+          fi
+          runtime_rc=0
           xvfb-run -a ./build/classic/canopy-classic-spike \
             …
-            > test-artifacts/five-production-runtime.log 2>&1
+            > test-artifacts/five-production-runtime.log 2>&1 || runtime_rc=$?
+          if [ "$runtime_rc" -ne 0 ]; then
+            echo "FAIL: the runtime exited $runtime_rc …; captured output:" >&2
+            tail -n 40 test-artifacts/five-production-runtime.log >&2
+            exit 1
+          fi
```

What it would have caught: the same failure, named in the step log —
`FAIL: the runtime exited 1 under --require-five-production-icons; captured output:` followed by
`SELF_TEST_FAIL: quick controls: registered overlay missing from scene`. No local rebuild.

## 2. `grep -q` and `test -f` as the only assertion in a two-line gate

**Workflow:** `classic-qt.yml` · **Step:** `Verify real GIO launcher path and opt-in safety`
**Class:** silent `grep -q` / `test -f`.

Green run `47656150794` (what a passing step prints):

```
2026-12-06T13:39:41.1500946Z CANOPY_GIO_ENABLED
2026-12-06T13:39:41.3149213Z SYSTEM_APP_LAUNCH_FIXTURE_PASS: GIO accepted isolated desktop entry
```

Both of these are the application's own output. The step's own two assertions —
`echo "$capability" | grep -q 'CANOPY_GIO_ENABLED'` and `test -f "$marker"` — print nothing on
either branch. When the marker is missing, the log ends on `SYSTEM_APP_LAUNCH_FIXTURE_PASS: GIO
accepted isolated desktop entry` and then goes red: a PASS line immediately above an error, with
no text between them.

Patch: both conditions get a branch that names the condition and quotes what was seen.

What it would have caught: `FAIL: GIO reported the launch but started nothing: …/gio-launch-marker
was not created`, and `FAIL: --self-test-system-apps-capability did not report CANOPY_GIO_ENABLED;
it said: …`.

## 3. Four dock-launcher steps whose log ends on a PASS line

**Workflow:** `classic-qt.yml` · **Steps:** `Verify Mail|Calendar|Photos|Terminal dock reaches the real GIO launcher`
**Class:** `test -f "$marker"` is the entire assertion, the fixture's output is not captured, so
the failure text is a PASS marker followed by `exit code 1`.

Green run `47656150794`, Mail step:

```
2026-12-06T13:39:44.1642185Z SELF_TEST_PASS: Mail dock activated native GIO launch
2026-12-06T13:39:44.1643168Z MAIL_DOCK_LAUNCH_FIXTURE_PASS: dock signal reached GIO service
```

Those are the last two lines the step produces before `test -f "$mail_marker"`. If the marker is
absent — the exact condition the step exists to detect — the log still shows two PASS lines and
then `##[error]Process completed with exit code 1`. The Mail step's fixture output is also not
written to any file, unlike the `Verify the Files dock leads to the preview` step, which does
`cat` its log.

Patch: capture each fixture to `test-artifacts/<dock>-dock-fixture.log`, `cat` it, then assert
the marker with a message that says the self-test said PASS while GIO started nothing.

What it would have caught: which of the two independent claims failed — "the self-test believed
it launched" versus "GIO actually started a process" — instead of two PASS lines and a red step.

## 4. The foundation gate prints 13 lines for 10,428 tests, and its details are unrecoverable

**Workflow:** `foundation.yml` · **Step:** `Check engineering contract, FOSS evidence, asset pins and the full suite`
**Class:** step output redirected to a file that is never printed; counts reported without a
non-zero/expected assertion.

Every line of green run `47656150801` except the three-line `LOAD_SENSITIVE` block quoted in
finding 6 — thirteen substantive lines in total:

```
foundation: shape checks and the foundation job steps under /home/runner/work/Canopy/Canopy
STEP shape: ok
STEP state-matrix: ok — 1280 total, 524 reachable, 756 impossible, 1 covered, 523 missing
SKIP: pr-claim-check: reason=GITHUB_EVENT_PATH is not a pull_request event
STEP foss-evidence: ok (0.0s) — exit 0
STEP foss-evidence-tests: ok (0.1s) — OK
STEP asset-pins: ok (0.1s) — exit 0
STEP asset-pin-selftest: ok (0.0s) — exit 0
STEP fault-injection: ok (0.1s) — OK
STEP status-probe-build: ok (8.3s) — exit 0
suite coverage: 10485 discovered (1.1s), 10428 executed, 65 covered by a setUpClass skip, 0 never executed
STEP suite: ok (177.7s) — 4 shard(s), 10428 tests run, 0 failed, 107 skipped
PASS: foundation files, tagline, local Markdown links, CI evidence steps and the full unittest suite (4 shard(s), 10428 tests run)
```

`tools/run_tests.py` prints the per-shard breakdown — `shard 0: 134 modules, 140 units, N tests,
0 failed, 3 skipped, 44.2s` — but `check_foundation.run_step` writes each step's stdout into a
`mkdtemp` log (`echo=None`) and prints only its synthesised `STEP` lines. The workflow has no
`--verbose` and no `upload-artifact`, so on a green run the shard-0..3 counts, the `sliced at
class boundaries:` list and the serial phase are written to a directory the runner deletes.

The `STEP` lines for unittest steps carry no count at all: `STEP foss-evidence-tests: ok (0.1s) — OK`
is `Ran 1 test` and `Ran 40 tests` at the same time. Only the suite step prints a count.

Patch: one flag.

```diff
-        run: python tools/check_foundation.py
+        run: python tools/check_foundation.py --verbose
```

What it would have caught: a shard that ran zero tests (`shard 2: 0 modules, 0 units, 0 tests`)
is visible in the echoed runner output and invisible in the summary; it also makes the per-shard
`N tests` numbers available for the next time someone asks "did the shard run them?".

## 5. The `suite coverage:` tell cannot go negative, and is not asserted

**Workflow:** `foundation.yml` (same step) · **Class:** a count printed but never asserted, then
clamped so that a mismatch reads as zero.

Two real logs, one green and one red:

```
run 47656150801 (green): 10485 discovered (1.1s), 10428 executed, 65 covered by a setUpClass skip, 0 never executed
run 47654721936 (red):   10353 discovered (1.4s), 10306 executed, 54 covered by a setUpClass skip, 0 never executed
```

In both cases `executed + excused` exceeds `discovered` (10493 > 10485; 10360 > 10353), and the
fourth number is `0` because `check_foundation.py` computes it as
`max(0, discovered - ran - excused)`. Whatever the cause of the over-count, the one number that
is supposed to be the tell cannot express it, and nothing compares the four numbers to each other.

The zero-test shard case is not closed elsewhere either: `evaluate_shards` compares executed ids
against `discovered`, but both sides come from the same loader, so a module whose tests stop
being collected contributes nothing to either side. `reported_units` catches a shard that reports
no units; it does not catch a unit that reports zero tests.

No workflow patch is proposed: a literal minimum in YAML would be a second source of truth that
drifts, and the arithmetic belongs next to the expression that prints it. The one-line fix is in
`tools/check_foundation.py` (`uncovered = current.discovered - current.ran - current.excused` and
an explicit `problems.append` when it is non-zero), which is outside the owner-gated surface and
outside this patch.

Related, and closed: `python -m unittest <module>` with zero tests is **not** green. Measured on
this host: `Ran 0 tests in 0.000s` / `NO TESTS RAN` / `EXIT=5`. That guard arrived in CPython
3.12, which is the version `foundation.yml` pins, so the command-level zero case is protected by
the interpreter rather than by this repository — worth knowing before anyone "fixes" it.

## 6. `LOAD_SENSITIVE` is announced as "never a product verdict" and counted as one

**Workflow:** `foundation.yml` (same step) · **Class:** a disclosure that cannot fail.

Every foundation run, green ones included, prints the same block (run `47656150801`):

```
LOAD_SENSITIVE units (measured to change outcome between an idle and a busy host; never a product verdict):
  test_c100_launcher_runtime_catalog — compiles C++ with a fixed timeout; fails under shard load
  test_c100_acceptance_run_script — runs bash steps with fixed timeouts; fails under shard load
```

The block is unconditional, so it reads identically whether zero or forty load-sensitive units
failed; it is decoration, not a disclosure.

Worse, the verdict contradicts the label. `tools/check_foundation.py:1341`:

```python
healthy = (
    not current.problems
    and not current.blocking_failures
    and not current.load_sensitive_only
)
verdict = "ok" if healthy else "FAILED"
```

`load_sensitive_only` is true when every failure is a load-sensitive unit — and that alone makes
`healthy` false, the step `STEP suite: FAILED`, and `run_gate` exit non-zero. So a machine-load
flip blocks the PR and is reported in the same breath as "never a product verdict". The
docstring at line 66 says the outcome "is neither a pass nor a product failure"; CI has two
states and this one is rendered as the red one.

No sampled run in the window exercised it — every foundation failure I sampled (7 of the 26
listed) was a `pr-claim-check` contradiction, for example run `47654296471`:
`FAIL: pr-claim-check: claims=4 contradicted=1; claim 1 COMMIT_SHA claimed='3f93e45d…'
observed='3b08d92b…'`. So this finding is read from the code, not from a failure.

No workflow patch is proposed: the only workflow-level change available would
make the check green for a suite that did not pass, which is the defect this report is about.
The fix is the single `and not current.load_sensitive_only` term, in the tool.

## 7. `paths:` filters turn a required check into a skip that counts as success

**Workflows:** `rust.yml` (`pull_request.paths: rust/**`), `classic-user-menu.yml` (four paths)
**Class:** a skipped required check is reported as success.

`pins.yml` states the rule in its own header and obeys it:

```
# Do not add a `paths:` filter. A required check that a filter skips is
# reported as skipped, and GitHub counts a skipped required check as success.
```

`rust.yml` and `classic-user-menu.yml` do add one. Evidence from a docs-only head,
`54c1f4e1a16c` (`docs/triage-old-pr-queue-20261206`), whose complete
check-run list is four entries:

```
fake-gio-launch-fixture => success
foundation => success
Pin audit and pin-kind contract => success
qt-evidence => success
```

The Rust lane is not red, not skipped-with-a-reason, not present: the workflow never ran, and the
branch reads 4/4. The mechanism is therefore demonstrated, but the harm is bounded and should be
stated as such: both filters list the files their lanes read today (`rust/**` plus the workflow;
the registration tool, its test, its workflow and its doc), so a PR that does not match the
filter has nothing for that lane to check. What the filter costs is the meaning of the check —
a required "Rust" or "user-menu" status can be satisfied without the job existing, so the merge
gate reports a lane that was never consulted. Whether that is exploitable depends on the branch
protection list, which is not readable from here; `pins.yml` treats the same situation as
unacceptable for its own check, and the two files disagree with it.

Patch: delete the `paths:` block under `pull_request` in both files (the `push:` filters stay —
`push` is not a required check).

What it would have caught: a required check that is green because it did not run. It is the only
finding here where the gate produces no verdict at all, and the patch makes the verdict exist.

## 8. Eight `grep -q` assertions that agree on silence

**Workflow:** `classic-launch-fixture.yml` · **Step:** `Assert exact case contract and emit labelled evidence`
**Class:** silent `grep -q`; output of the checker not printed on failure.

The step asserts an exact case count (`cases=11`, `cases=1` — both non-zero, which is right) and
then ten individual case labels. On success the log shows one line, from the previous step:

```
SUMMARY: cases=11 result=ALL_PASS
```

On failure it shows nothing but `##[error]Process completed with exit code 1`: a renamed case
label, a missing log file and a fixture that stopped after three cases are indistinguishable.

Patch: a `require_line` helper that names the pattern and the file and prints the tail of the
file it looked in, used for the two summaries and the eight per-case labels.

What it would have caught: `FAIL: …/gio-fixture.log does not contain: CASE_PASS: mapping:Terminal |`
plus twenty lines of the fixture log, instead of a bare exit status.

## 9. An evidence gate whose evidence upload is allowed to be empty

**Workflows:** `classic-qt.yml` (`Upload compile and runtime evidence`), `classic-launch-fixture.yml`
(`Upload synthetic fixture evidence`) · **Class:** a warning where the gate needs a failure.

Both upload with `if-no-files-found: warn`. `if: always()` is correct here (evidence should be
collected from failed runs too) and is not the problem; the problem is that a run which produced
no `test-artifacts/` at all still finishes green with a warning annotation, and the workflow's own
claim — "Upload compile and runtime evidence" — is then untrue. `review-supervisor.yml` already
uses `if-no-files-found: error` for the same kind of step.

Patch: `warn` → `error` in both. A failed run that uploads nothing is already red, so this changes
no existing conclusion; it closes the green-with-no-evidence case.

What it would have caught: the run where the artefact is missing rather than late. In run
`47639595048` the artefact was present and held the answer (finding 1) — the same step with
`error` is what makes that a guarantee instead of a habit.

## 10. `python -m unittest` steps: the count is never asserted, and never printed

**Workflows:** `classic-qt.yml` ×3 (`Verify Classic dock launch source contracts`, `Verify approved
eight-icon artwork`, `Verify five-dock gates and CI pack contracts`), `classic-user-menu.yml`
(`Run complete registration negative-control tests`), `review-supervisor.yml` (`Validate supervisor
regression tests`), `pins.yml` (`Run pin-kind contract test`) · **Class:** a count that is neither
asserted nor required to be non-zero.

Green run `47656150794`:

```
Verify Classic dock launch source contracts   Ran 25 tests in 0.016s / OK
Verify approved eight-icon artwork            Ran 21 tests in 0.059s / OK
Verify five-dock gates and CI pack contracts  Ran 39 tests in 35.218s / OK
```

The step's verdict is the process exit code, and the count is never read. The zero case is closed
by CPython (finding 5); the *shrinkage* case is not: a rename that stops a class being collected
turns 39 into 12 and the step still prints `OK`. `pins.yml` greps `Ran [0-9]+ tests?` but only to
fill the job summary — `if [ "$status" -eq 0 ]` decides the verdict.

No patch is proposed here. A literal minimum count in six workflows is six more places to drift,
and this repository already forbids summed counts in claims; the honest fix is one baseline the
gate owns (a per-module expected-count file with a deliberate-bump workflow), which is a design
change, not a patch. Flagged so the count is not mistaken for evidence of coverage.

---

## Steps judged sound (49 of 64)

Reviewed and found to fail loudly or to have no failure to hide:

- **pins.yml (5/5).** Both tools are required before use (`Require both pin tools (fail closed)`),
  both steps refuse to run a missing tool with `exit 1`, `set -uo pipefail` + `tee` keeps the
  audit's exit status, non-zero exit is re-raised with `::error`, and the audit's `>1` case prints
  the `FAIL CLOSED` and `SOURCE_MISSING` sections. Watch item, not a finding: `stale` and `totals`
  are read with format-dependent greps, so a change to the audit's output format would empty the
  summary while the annotation still says "stale pins are listed in the job summary".
- **review-supervisor.yml (4/5).** `if-no-files-found: error` on the report, `-v` unittest, no
  `continue-on-error`. The unittest count is finding 10.
- **rust.yml (8/8 at step level; the job trigger is finding 7).** The toolchain channel is read
  from `rust-toolchain.toml`, an empty pin is `exit 1`, `pinned` is compared to `rustc --version`
  with a printed mismatch, `cargo tree` rejects any non-workspace crate, and `fmt`/`clippy -D
  warnings`/`test`/`--doc` are unconditional.
- **foundation.yml (2/3).** Checkout and setup-python are pinned by SHA. The gate step itself
  fails closed on a contradicted PR claim and names it (run `47654296471`), always prints the
  failing step's name, exit status and last 40 lines for `cli` steps, and refuses `ran == 0`.
- **classic-qt.yml (21/31).** Specifically sound: the compile step (`QT_BUILD_OK`/`QT_BUILD_FAILED`
  and a printed line count), `tools/ci/run_qt_tests.sh` (stale-binary SHA check, exact
  per-binary case counts, `FAIL … NOT RUN` instead of a skip, `Totals:` mismatch is a failure,
  "tests did not run" is a failure), `tools/qt_smoke.py` (`FAIL: app exited early (N)`,
  `FAIL: actionable QML diagnostics detected`, window-ready marker required),
  `tools/measure_qt.py` (prints `FAIL: …` and exits 1 if the process exits early or never
  confirms the window), `tools/check_screenshot.py` (rejects truncated/corrupt PNG with a named
  reason; it proves structure and dimensions, not that the frame is not blank — the step's claim
  rests on the binary's own `SELF_TEST_PASS` lines, which it prints), the cache restore/save
  ordering, and the `Verify … dock refusal is visible …` steps (the binary's exit status is
  asserted and its refusal line is printed; all four are named steps with a 3-minute cap).
- **classic-launch-fixture.yml (3/5).** The fixture build/run step delegates to
  `run_fixture.sh` and the step is capped; the case counts are asserted exactly (11 and 1); the
  `if: always()` upload is right for evidence.
- **classic-user-menu.yml (6/7 at step level; the trigger is finding 7).** The modified-entry step
  is a genuine negative control (`if … uninstall; then echo "FAIL: modified user file was
  removed"; exit 1`), and the disposable `XDG_DATA_HOME` keeps the test harmless.

## How to apply

```
git apply docs/evidence/ci-gate-integrity.patch
```

Thirteen hunks in five files, +97/−28 lines, no new job, no new step, no change to any pass/fail
condition. All seven workflow files still parse as YAML and every modified `run:` block passes
`bash -n` (`0` syntax failures). Nothing under `.github/` is modified in this branch.

## What this report does not claim

- It does not claim any of these gates has produced a false green on the trunk. Findings 1–3 and
  8 are about a failure that was real and unreadable; findings 4–10 are about a failure that a
  reader could not distinguish from a pass.
- It does not propose turning any red verdict green. Where the fix is in a tool (5, 6, 10) it says
  so and leaves it out.
- Two of the patches (7, 9) change when a check runs or how an upload fails; they are included
  because they are one-line changes, and they are the only two that alter a conclusion rather
  than a message.
