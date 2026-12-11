# CI capacity: what the merge queue can absorb

Measured 2026-12-04T12:23Z on `integration/canopy-plasma6-20261127`
(trunk tip `1e440efe`), from the run history of the three required contexts.
Tool: `tools/qa/ci_capacity.py`. Raw sample and report:
`--limit 500 --open-prs 75` (500 runs per context, 11.52 h window).

Required contexts, from the branch protection API (`strict: true`,
`enforce_admins: true`, zero required approvals): `foundation`,
`qt-evidence`, `fake-gio-launch-fixture`.

## Measured

| context | runs | done | median | p90 | queue wait (med / p90) | runs/h | cancelled | superseded |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `foundation` | 500 | 499 | 224 s (3m44s) | 350 s (5m50s) | 0 s / 0 s | 43.3 | 0.6% | 0.4% |
| `qt-evidence` | 500 | 494 | **490 s (8m10s)** | **681 s (11m21s)** | 0 s / 0 s | 42.9 | **28.5%** | **28.5%** |
| `fake-gio-launch-fixture` | 500 | 499 | 73 s (1m13s) | 363 s (6m03s) | 0 s / 0 s | 43.3 | 2.8% | 2.8% |

“Superseded” is the subset of cancelled runs that had a newer run of the same
workflow on the same branch: GitHub's `cancel-in-progress` killed them when a
sync moved the head. For `qt-evidence` every cancellation is a supersession.
The sample also contains 53 push-triggered runs per context (10.6%): post-merge
verification on the trunk, occupying the same lanes. Counting one such run per
merge moves the fan-out rate below from 0.57 to 0.56/h; it changes no
conclusion.

Read plainly:

* **The bottleneck is `qt-evidence`.** It is the longest lane by latency
  (2.2× `foundation` median, 6.7× the fixture) and the only lane that loses
  more than a quarter of its runs to head churn. Its p90 (11m21s) is more than
  twice the 5-minute timeout of the `foundation` job.
* **Queue-to-start is not the problem.** Median and p90 wait between run
  creation and start are 0 s in all three contexts over 11.5 h, measured at
  run level (the only granularity `gh run list` exposes). GitHub dispatches
  these runs immediately in this sample; the delay is not a dispatch queue.
* **The damage is supersession, not duration.** A `qt-evidence` run finishes in
  8 minutes, but 28.5% of them never finish because a merge moved the trunk and
  the next sync cancelled them. That is the mechanism behind the one-hour
  `EVALUATE` waits: a pull request is re-synced (up to 8 times in batch 12)
  before it ever holds one stable head for a full run.

## Sustainable merge rate

Under the strict up-to-date rule, a merge moves the trunk and invalidates every
other open pull request: each one needs a fresh sync and a fresh set of the
three contexts before it can merge. The tool models the literal case.

**Assumption used for invalidation:** every merge advances the trunk and
re-syncs/re-runs every other open pull request exactly once; one merge therefore
consumes one evaluation of each context for all N open pull requests.

At the measured eligible queue width of 75 (316 open PRs minus 241 drafts,
which the train refuses):

```
bottleneck capacity          42.87 completed runs/hour (qt-evidence)
cost of one merge            75 qt-evidence evaluations = 10.2 runner-hours
sustainable merge rate       42.87 / 75 = 0.57 merges/hour (13.7/day)
```

Sensitivity, same capacity:

| open eligible PRs | 80 | 75 | 37 | 18 | 9 |
|---|---:|---:|---:|---:|---:|
| merges/hour | 0.54 | 0.57 | 1.16 | 2.38 | 4.76 |

A useful cross-check: with only the in-flight peers re-run (what the train
actually does), the ceiling is one merge per `qt-evidence` run —
`3600 / 490 = 7.3 merges/hour` at the median, `5.3/hour` at p90. Batch 12 ran
at 6.81 merges/hour, 93% of the median ceiling. It reached that only by
letting 12 of 42 admitted pull requests starve to their deadline, which is the
gap between 6.81/h and the 0.57/h fan-out ceiling.

## Observed consequence: batches 12 and 13

From `recovery/evidence/train-b12.jsonl` (sha256 `c15549bdbfa49699…`, 421
events, complete) and `train-b13.jsonl` (sha256 `a512a07106b60f6d…`, 113
events at the 12:17Z snapshot; run still in `EVALUATE`, so its counts are a
lower bound).

| | batch 12 | batch 13 |
|---|---:|---:|
| admitted pull requests | 42 | 46 |
| `--max-concurrent` | 6 | 3 |
| per-PR deadline | 3600 s | 5400 s |
| wall clock | 3.82 h (complete) | 3.56 h (in progress) |
| merged | 26 (**6.81/h**) | 10 (**2.81/h**) |
| timed out | 12 (3600–3619 s) | 6 |
| refused | 4 (3 conflict, 1 already merged) | 9 (5 wrong base, 4 conflict) |
| `pr_behind` (trunk moves invalidating a head) | 120 | 19 |
| syncs / pull requests | 158 / 38, max 8 each | 38 / 19, max 4 each |
| median first-sync → merge | 10.3 min | 8.1 min |

Batch 12 converted 62% of its admitted set into merges, then exhausted the
12-pull remainder at exactly the deadline: twelve evaluations sat a full hour
and returned no verdict. Batch 13 halved concurrency and raised the deadline by
50%; it lost 6 to timeout while merging 10, at 41% of batch 12's rate. The
constraint moved from “too much churn per merge” to “too few slots to get
through the churn at all” — neither setting changed the fan-out ceiling.

## Two levers that do not touch branch protection

1. **Smaller concurrency.** Each merge can destroy up to `C-1` in-flight
   evaluations. At `C=6` that is up to 5 × 490 s ≈ 41 minutes of wasted
   `qt-evidence` runner time per merge; at `C=3`, 2 × 490 s ≈ 16 minutes. It
   buys a 60% cut in discarded Qt work and directly reduces supersession:
   in the same run-history sample, the cancelled share of `qt-evidence` runs
   fell from 33.9% in the batch-12 window to 6.4% in the batch-13 window.
   Measured cost: throughput fell from 6.81 to 2.81
   merges/hour because fewer pull requests are evaluated at once. This lever
   reduces waste; it cannot raise the fan-out ceiling.
2. **Longer deadlines.** 3600 s → 5400 s raises a pull request's patience from
   7.3 to 11.0 median `qt-evidence` runs (5.3 to 7.9 p90 runs). It buys one
   extra invalidation-and-rerun cycle before a timeout, which is exactly the
   batch-13 loss mode, but it also holds slots longer. Measured: batch 13 still
   lost 6 to timeout. It converts some timeouts into merges; it does not change
   the sustainable rate.

## Owner decision (not taken here)

Two changes would move the ceiling itself, and both live in branch protection
or workflow configuration, outside this document's ownership:

* **Enable a GitHub merge queue** (requires a `merge_group` workflow trigger
  and a branch-protection change). A queue validates a batch of B pull requests
  against one trunk state, so the per-merge evaluation cost falls from N to
  N/B and a merge no longer re-runs every bystander. At B=5 the measured
  capacity supports ~2.9 merges/hour instead of 0.57.
* **Remove the strict up-to-date requirement.** Each pull request would need a
  green run at its own head only; a merge no longer invalidates anyone, and the
  cost per merge drops to one evaluation. The trade is that semantic conflicts
  with the new trunk can land untested — GitHub detects textual conflicts, not
  semantic ones.

Either is a correctness/throughput trade the owner must choose; this document
measures the wall and does not cross it.

## Reproduce

```
python tools/qa/ci_capacity.py --limit 500 --open-prs 75
python tools/qa/ci_capacity.py --limit 500 --open-prs 75 --json
python -m unittest tests.test_ci_capacity -v   # 18 offline test methods, no gh calls
```

The tool makes no network call except `gh run list --json`; fixture run lists
(`--fixtures`) reproduce every number without network access.
