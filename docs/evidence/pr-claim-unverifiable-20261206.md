# pr-claim-check: a required check that went green without checking the claim

Scope: `C:/Users/X1/Projects/Canopy`, trunk at `7a083210`. Change:
`tools/check_foundation.py` (rendering only), its contract test, one paragraph of
`docs/QUALITY.md`. `tools/qa/pr_claim_check.py` is **not touched**: the claim-shape repairs
that stopped the checker inventing claims (no manufactured counts, no quoted vocabulary, no
other body's defect read as this one) stay exactly as they are. `10,455 test methods` is
still parsed as no claim at all, never as `455`.

A **patch-only** item rides along: `.github/` is owner-gated, so the workflow change is
`docs/evidence/pr-claim-unverifiable.patch` and applies to `7a083210` with `git apply
--check`. It changes no step's pass/fail semantics.

## The defect

CI on #1185 printed:

```
SKIP: pr-claim-check: reason=claims=1 but none could be checked from the available observations (1 unverifiable)
STEP shape: ok
…
PASS: foundation files, tagline, local Markdown links, CI evidence steps and the full unittest suite (… tests run)
```

`foundation` is required, and it was green. The body made one claim; the job observes no
check runs, so it compared that claim with nothing; the only line that said so was a `SKIP`
whose wording ("none could be checked … 1 unverifiable") reads as "there was nothing to
check". `checked=0` was not printed anywhere, so the run that verified nothing and the run
that verified the body produced the same verdict, the same colour and nearly the same text.
That is the coverage-line defect in the claim gate.

## The verdict, and who each option hurts

| option | who is harmed |
|---|---|
| fail the gate | the honest author. `GUEST_RUN` is unverifiable **by construction** — `_evaluate_claim` reports that "a guest or VM execution leaves no record in the GitHub API" — and a narrower local run is legitimate. Failing them leaves one green path: delete the sentence. The body loses the information the check exists to make readable, and a red nobody can repair truthfully teaches people to ignore red. |
| pass, loud summary only | the reviewer. The check list still says green; the fact lives in a log line 600 tests above the tail. |
| pass, machine-readable record only | nobody directly, but it makes nothing visible, and on a runner the file dies with the job unless a workflow uploads it (not applied here). |

Chosen: **report as its own outcome, and record it** — a fourth line that is neither
`PASS` nor `SKIP`, plus a machine-readable record. It cannot be mistaken for a pass
(`checked=0` is printed, the claims are named), it does not manufacture a lie-shaped
incentive, and the record survives the log.

`pr_claim_check.py`'s `UNVERIFIABLE` per-claim verdict is unchanged: the change is in how
`check_foundation.py` renders a report whose `match` count is zero.

## What the surfaces now say

`check_pr_claims` returns `outcome="UNVERIFIABLE"` when the body makes at least one claim and
`match == 0` (contradicted still wins first; `NO_CLAIMS` still skips). `run_gate` prints:

1. the verdict line, naming up to three claims and clipping the evidence:
   `UNVERIFIABLE: pr-claim-check: claims=1 checked=0 unverifiable=1; claim 1 CHECK_GREEN claimed='all checks green' unobserved: no checks recorded at the head commit`
2. a hint with the two repairs that exist:
   `… fix=claim the head commit (Commit tested: <40-hex>), which this job can see, or run tools/qa/pr_claim_check.py <N> where \`gh\` reads the head check runs`
3. `::warning title=pr-claim-check: no claim was checked::…` when `GITHUB_ACTIONS` is set — an
   annotation on the run page, not a log-only line;
4. a `### pr-claim-check: UNVERIFIABLE` section in `$GITHUB_STEP_SUMMARY` (a table of claim,
   value and why it is open, then the action);
5. the record at `PR_CLAIM_CHECK_RECORD`, else `$RUNNER_TEMP/pr-claim-report.json`:
   `outcome`, `counts.checked` (match + contradicted), every claim with its verdict and
   evidence, and what the job could observe. No timestamps; sorted keys; nothing written
   into the tree.
6. the **last** line of a green run carries the fact, because that is what `tail` shows:
   `PASS: foundation files, … (… tests run; pr-claim-check UNVERIFIABLE: none of the N claim(s) in the body was checked (checked=0))`

`CANOPY_PR_CLAIM_REQUIRE_OBSERVABLE=1` turns the outcome into `FAIL` for a job that supplies
observations and has no excuse for checking none of them; it is off by default and this PR
does not set it. The `FAIL` (contradicted) and `SKIP` (NO_CLAIMS, unreadable input, push
build) paths are byte-identical to `7a083210`.

## The workflow patch that is not applied

`docs/evidence/pr-claim-unverifiable.patch` appends one step to `foundation.yml`: upload
`${{ runner.temp }}/pr-claim-report.json` as `pr-claim-record` (`if: always()`, pinned to
`actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02 # v4`,
`if-no-files-found: ignore`). Without it the record is deleted when the job ends; the
annotation and summary already work with no workflow change.

## Verification

Run in the branch's worktree on 2026-12-06, re-run after rebasing onto trunk `7a083210`:

| command | result |
|---|---|
| `python -m unittest tests.test_c100_pr_claim_gate_wired tests.test_c100_pr_claim_check tests.test_c100_foundation_runs_the_suite tests.test_c100_foundation_gate_sharded tests.test_foundation_link_scope_guard` | `Ran 164 tests … OK` |
| `PYTHONPATH=tests python -m unittest tests.test_ci_fault_injection_regressions` | `Ran 21 tests … OK` |
| `python tools/qa/pin_audit.py check` | `6 pin kind(s), 48 pin(s)`, every entry `MATCH`, exit 0 |
| `python tools/check_foundation.py --shape-only` | `STEP shape: ok`, `STEP state-matrix: ok — 1280 total, 524 reachable`, `SHAPE PASS (suite not run)` |
| `git apply --check docs/evidence/pr-claim-unverifiable.patch` | applies clean |

The contract tests that pin this behaviour are in `tests/test_c100_pr_claim_gate_wired.py`:
`test_a_claim_with_no_observation_is_unverifiable_not_a_pass` (the exact line and the hint),
`test_a_contradicted_claim_still_fails_beside_an_unverifiable_one` (contradicted wins, the
`FAIL` line is unchanged), `test_a_claim_free_body_still_says_no_claims` (`NO_CLAIMS`, never
`UNVERIFIABLE`), `test_an_unverifiable_claim_is_loud_and_the_suite_still_runs` (the tail
carries it), `test_the_unverifiable_claim_reaches_the_run_page_and_the_record` (annotation,
summary, record), `test_the_record_defaults_to_the_runner_temp_directory`, and the
strict-mode pair.
