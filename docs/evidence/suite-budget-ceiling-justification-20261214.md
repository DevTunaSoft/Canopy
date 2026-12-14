# Suite-budget ceiling justification — 2026-12-14

Scope: this note and `tests/test_c100_suite_duration_budget.py` only. No test,
assertion or subTest row was removed or weakened. `MAX_LARGE_MODULES` stays `0`
and `MAX_SERIAL_SECONDS` stays `2400.0`.

Owner authorization: reassess the restrictive test/method ceilings with
evidence-based limits and document the justification. Everything else in Rev3
continues to control, including the rule that green CI is not merge
authorization and that headroom must be re-measured at the live trunk tip.

## Why the ceilings needed reassessment

At the live trunk tip `4a572067` (measured 2026-12-14) the tree costs
**99,626 code lines / 10,731 test methods** across 689 `tests/*.py` modules.
The previous ceilings were `MAX_CODE_LINES = 99,638` and
`MAX_TEST_METHODS = 10,732` — **12 lines and 1 method of headroom**. A ceiling
that any single new test method can breach is not a ratchet; it guarantees a
stall on the next test-adding PR. An earlier figure of 99,563 / 10,729 was
measured shortly before the tip; the live tip measurement above supersedes it.

## Measurement method

Cost was measured with the budget module's own `collect_suite_cost`, never with
a hand-rolled line counter. For each historical commit the `tests/` subtree was
extracted from the exact tree with `git archive <sha> tests` and measured with
that function. One commit per date was taken from `git rev-list`/`git log`
first-parent history (bounded sample: 9 distinct dated commits, well under the
12-commit cap), plus a direct measurement of the clean tip worktree. No
assertion was changed to make the measurement easier.

The 2026-12-09 sample measures 97,521 lines / 10,469 methods, matching the
figure already recorded in the budget module's own comment — the rig agrees
with the committed measurement history.

## Evidence: bounded dated sample

| date | commit | code lines | test methods | modules |
|---|---|---:|---:|---:|
| 2026-11-25 | `68466f8ef4f5` | 28,596 | 3,596 | 313 |
| 2026-11-28 | `e22129f1d750` | 38,955 | 4,691 | 382 |
| 2026-11-29 | `52f5690f5e5b` | 42,712 | 4,900 | 399 |
| 2026-11-30 | `49dfe91079b5` | 42,712 | 4,900 | 399 |
| 2026-12-02 | `88bdf78af120` | 43,421 | 4,969 | 404 |
| 2026-12-04 | `fb7f8ee494b1` | 73,812 | 8,330 | 526 |
| 2026-12-05 | `d329855d1ee2` | 91,439 | 10,047 | 590 |
| 2026-12-09 | `4aba7a14fe31` | 97,521 | 10,469 | 650 |
| 2026-12-14 | `4a5720677bb8` (trunk tip) | 99,626 | 10,731 | 689 |

The 2026-12-01 row in the partial scratch evidence carried the same commit as
2026-11-30 and is counted once.

Growth between consecutive sampled dates:

| step | delta lines | delta methods |
|---|---:|---:|
| 11-25 -> 11-28 | +10,359 | +1,095 |
| 11-28 -> 11-29 | +3,757 | +209 |
| 11-29 -> 11-30 | +0 | +0 |
| 11-30 -> 12-02 | +709 | +69 |
| 12-02 -> 12-04 | +30,391 | +3,361 |
| 12-04 -> 12-05 | +17,627 | +1,717 |
| 12-05 -> 12-09 | +6,082 | +422 |
| 12-09 -> 12-14 | +2,105 | +262 |

The largest single observed growth step is **+30,391 lines / +3,361 methods**
(12-02 -> 12-04).

## Formula

1. Baseline = the live measured trunk tip: `BASELINE_CODE_LINES = 99_626`,
   `BASELINE_TEST_METHODS = 10_731`.
2. Headroom for each counter = the largest single growth step observed in the
   bounded sample: `MAX_STEP_CODE_LINES = 30_391`,
   `MAX_STEP_TEST_METHODS = 3_361`.
3. The allowance is one such step expressed as a fraction of the baseline,
   rounded **up** to the next hundredth so both counters are covered:

   - lines: 30,391 / 99,626 = 30.52%
   - methods: 3,361 / 10,731 = 31.32%
   - `GROWTH_ALLOWANCE = ceil(1.3132 * 100) / 100 = 1.32`

4. Therefore:

   - `MAX_CODE_LINES = int(99_626 * 1.32) = 131_506`
   - `MAX_TEST_METHODS = int(10_731 * 1.32) = 14_164`

## Why this is not a weakening of the gate

- The gate still fails the suite as soon as it exceeds the ceiling; only the
  headroom is re-sized. No assertion, test method or subTest row was deleted.
- Headroom equals exactly one growth wave the repository has already produced
  in the sample. It is not sized to a hypothetical future doubling: doubling
  the current tree would be 199,252 lines / 21,462 methods, still far above
  these ceilings.
- The 2026-12-02 -> 12-04 step is deliberately used at its **absolute** size.
  Using its raw two-day ratio (70%) as an allowance would have produced a
  1.70x ceiling, which is not justified by any single day of observed growth.
- `MAX_LARGE_MODULES = 0` and `MAX_SERIAL_SECONDS = 2400.0` are unchanged. The
  largest module at the tip is 113 methods, zero modules exceed 200.
- The estimator is sparse (one commit per date). It measures real trees with
  the real collector; it does not claim to enumerate every intermediate merge.

## Verification

Budget test: `python -m unittest tests.test_c100_suite_duration_budget` via
`bash C:/Users/X1/canopy-work/onlyone.sh` at the committed head — see the PR
body and CI for the recorded result.
