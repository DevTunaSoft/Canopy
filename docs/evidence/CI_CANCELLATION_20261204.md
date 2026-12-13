# What the cancelled Qt runs cost — 2026-12-04

The `qt-evidence` lane is the most expensive job in this repository: it compiles
Qt from source, stages the v3 production icon pack and drives the compiled
binary under Xvfb. A prior capacity measurement reported **28.5% of its runs
cancelled or superseded** — far above `foundation` (0.6%) and `fake-gio` (2.8%)
— with a median of 490 s and p90 of 681 s per run. Queue-to-start was 0 s, so
none of that loss is dispatch delay.

This page established **what supersedes those runs and what the loss costs**.
It records measurements only. It does not propose a workflow change: the two
in-scope options are priced in §4 and the choice is left with the owner.

Measured in worktree `C:/Users/X1/canopy-work/ci-cancel`, branch
`docs/ci-cancellation-20261204`, at trunk tip
**`f841ee61e0ea2871cda028b2af70e1fe66a21350`** (merge of PR #975), on
2026-12-04 between 12:45Z and 13:20Z.

Verdict tokens:

- **MEASURED** — the command in the row was run in this session and its output
  is quoted.
- **DERIVED** — arithmetic over MEASURED values; the operation is named.
- **NOT_RUN** — not measured here, and why.

## 1. Window and population

The window is the 600 most recent runs of `classic-qt.yml` as returned by
`gh run list`: **2026-12-03T23:22:47Z → 2026-12-04T12:42:10Z** (13 h 19 m).

| Fact | Command | Value | Verdict |
|---|---|---|---|
| Runs in window | `python tools/qa/ci_cancellation.py --workflow classic-qt.yml --limit 600 --json` | 600 | MEASURED |
| Concluded runs (one still in progress) | same | 599 | MEASURED |
| Success / failure / cancelled | same | 429 / 7 / **163** | MEASURED |
| Cancelled share of concluded runs | same | **27.2%** (500-run context: 27.3%) | MEASURED |
| Runner minutes held, all runs | same | 5 287.8 min | MEASURED |
| Runner minutes held by cancelled runs | same | **1 329.8 min — 25.1%** | MEASURED |
| Median successful run | same | 8.1 min (p90 10.1 min) | MEASURED |
| Median cancelled run | same | 8.4 min | MEASURED |
| Median failed run | same | 21.1 min | MEASURED |
| Median queue-to-start | same | 0.0 s | MEASURED |
| Merges into the trunk in the window | same (`gh pr list --state merged`) | 64 | MEASURED |

The 27.2% here is the same population as the reported 28.5%: a 500-run context
of the same data yields 27.3%, and the difference between windows is sampling,
not a change in policy. Every run in the window is one of 9.4 qt runs per
merged PR.

## 2. What is being cancelled

Each cancelled run is attributed by looking at the **next run created on the
same ref**, because `cancel-in-progress` kills a run when its successor is
queued, not when it fails. Three facts distinguish the causes:

1. whether a successor exists at all (no successor = manual cancel or a deleted
   ref);
2. whether the successor's head SHA is the same (a re-run) or new;
3. for a new head, whether the new head **merges the base branch** — a merge
   commit whose non-first parent is an integration-tip commit that landed
   *after this run started*. That parent exists only because another PR merged
   while this run was executing.

Fact 3 needs the successor's commit graph, so the tool resolves parent lists
through `gh api repos/<owner>/<repo>/commits/<sha>`. When that lookup cannot
answer, the run is reported `unclassified` rather than guessed.

| Cause | Runs | Share | Wasted runner min | Median run |
|---|---|---|---|---|
| `base_merge` — a merge of another PR landed mid-run and the branch was re-synced onto it | **146** | **89.6%** | 1 270.9 | 8.5 min |
| `new_commit` — the author pushed a non-merge commit to the same PR | **17** | **10.4%** | 58.9 | 2.0 min |
| `same_head_rerun` — identical head SHA re-run | 0 | 0.0% | 0.0 | — |
| `manual` — cancelled with no later run on the ref | **0** | **0.0%** | 0.0 | — |
| `failure_elsewhere` — no successor, and a different workflow failed on the same head | **0** | **0.0%** | 0.0 | — |
| `unclassified` — successor commit facts unavailable | 0 | 0.0% | 0.0 | — |

The 146 `base_merge` runs split by event:

- **128 `pull_request` runs** whose successor head is a commit like
  `Merge integration/canopy-plasma6-20261127 into feat/…`. For 126 of them the
  merged-in parent is an integration-tip commit created after the cancelled run
  started; for 2 the merged tip landed just outside the run-list window and the
  merge subject names the base branch.
- **18 `push` runs on the trunk** (`integration/canopy-plasma6-20261127`)
  superseded by the next merge commit pushed to the same branch. A trunk-tip run
  cannot be re-used after another PR merges, by construction.

Two things follow directly from that split.

**The 28.5% is not the price of discarding stale pushes.** Only 17 runs (10.4%)
were superseded by the author's own new work — and those were cheap, a median
of 2.0 minutes. They are the ones `cancel-in-progress` is designed to kill.

**89.6% were superseded by somebody else's merge.** In this repository a merge
onto the trunk is immediately followed by branch re-syncs, each of which creates
a new head and cancels the run already in flight on that PR. The cancelled run
was not testing a tree that had been abandoned by its author; it was testing a
tree that a different PR invalidated.

The timing explains why so few survive. The replacement run arrives a median of
**8.2 minutes** after the cancelled run started (p10 2.2 min, p90 10.8 min),
while a successful run takes a median of 8.1 minutes. Separately, consecutive
trunk pushes are a median of **8.7 minutes** apart (p25 8.3, p75 10.4, n=63
gaps). A run therefore finishes, or is overtaken, at almost exactly the moment
the next merge lands.

## 3. What the current policy costs

Current configuration (read from `.github/workflows/classic-qt.yml` at
`f841ee61`, not modified): `concurrency.group: canopy-classic-qt-${{ github.ref }}`
with `cancel-in-progress: true`. For a `pull_request` event `github.ref` is
`refs/pull/<n>/merge`, so **the key is already per PR**; for a push it is the
branch, so all trunk-tip runs share one key.

| Per useful merge (64 merges) | Runner minutes | Of which cancelled | Runs |
|---|---|---|---|
| Current policy | **82.6** | **20.8 (25.2%)** | 9.4 |
| Never cancel superseded runs, cancelled runs would have passed | 85.1 | 23.3 | 9.4 |
| Never cancel superseded runs, cancelled runs would have failed | 115.5 | 53.7 | 9.4 |

DERIVED: `82.6 = 5 287.8 / 64`; `20.8 = 1 329.8 / 64`. The "never cancel" rows
top every cancelled run up to a full-length run — 8.1 min (the median success)
in the first case, 21.1 min (the median failure) in the second — and add those
minutes to the total. The two rows are the range, not two policies; §5 explains
why the range is wide.

**Option A — per-PR concurrency with `cancel-in-progress`.** This is the current
state, so its cost is 82.6 runner minutes per merge, 20.8 of them thrown away.
What it buys: the 17 author-superseded runs (median 2.0 min) are killed early
instead of running 8 minutes to a verdict nobody reads — about 105 minutes in
this window. What it cannot buy: it has no effect on the other 146, because they
are new heads on the same PR and any per-PR key cancels them.

**Option B — never cancel superseded runs.** Cost 85.1 minutes per merge if the
cancelled runs would have passed, 115.5 if they would have failed; in every case
the 1 329.8 wasted minutes are still spent, because the tree under test is still
stale. What it buys: a verdict for every head that was ever pushed, including
the ones that were superseded mid-run. What it costs beyond minutes: queue time.
Queue-to-start is 0.0 s today because cancellation keeps one run per key in
flight. Without it, the 2.5 superseded runs per merge stay queued at full
length and the run a merge gate actually waits for starts behind them: the lane
gets slower, not more accurate.

Neither option changes the dominant cause. The preconditions that would change
it — shortening the run below the 8.7-minute merge interval, deferring the first
run until a head settles, or not re-running on a base re-sync — are workflow
changes outside this page's scope and are **NOT_RUN** here.

## 4. What the numbers cannot show

**Whether a cancelled run would have failed anyway.**

A cancelled run produces no verdict, and its head is usually gone: the branch has
moved on, so the question cannot be answered by inspecting the ref. Answering it
would require re-running the exact cancelled SHA — which costs the same 8 minutes
the cancellation was trying to save, on a tree nobody will merge.

The data bounds the answer but does not settle it:

- **98.2%** of PR runs that reached a verdict passed (429 successes and 7
  failures; 389 decided PR runs). The prior is therefore that most cancelled runs
  would have passed.
- Failures are **not** cheap: median 21.1 min against 8.1 min for a success, i.e.
  a failing run needs about 13 more minutes than the 8.4 minutes a cancelled run
  had already spent. If the cancelled runs were mostly failures, cancellation was
  saving real money; if they were mostly passes, it was destroying evidence for
  nothing.

That is why the per-merge cost above is a range (+2.5 to +32.9 minutes) rather
than a number. No run in this window was re-executed to resolve it, and this page
does not claim which side is true.

## 5. Reproduction

```bash
# per-run table, cause split and per-merge pricing (live, ~160 gh api lookups
# cached in %TEMP%/canopy-ci-cancellation-cache.json)
python tools/qa/ci_cancellation.py --workflow classic-qt.yml --limit 600

# machine-readable: {"summary": {...}, "cancellations": [...]}
python tools/qa/ci_cancellation.py --workflow classic-qt.yml --limit 600 --json

# offline from a captured run list
python tools/qa/ci_cancellation.py --from-json fixture.json

# the 20 fixture tests for the classification and pricing rules
python tools/qa/ci_cancellation.py --self-test
```

The tool reads `gh run list` for the workflow and needs no third-party packages.
Two limitations are recorded rather than papered over:

- **PR identity is the head branch.** `gh run list` exposes `headBranch` but not
  the pull request number, and a `pull_request` run's ref is
  `refs/pull/<n>/merge`. Grouping by head branch is the same grouping in this
  repository, where one open PR owns a branch, and it keeps working after a PR
  closes.
- **The cause split needs commit facts.** `--no-enrich` skips the `gh api`
  commit lookups; runs whose successor graph is then unknown are reported
  `unclassified` instead of being attributed to `new_commit`.

The 20 rules were originally written as an embedded `--self-test` class inside
`tools/qa/ci_cancellation.py`, where `python -m unittest discover -s tests`
never collected them: they ran only if someone executed the tool by hand. On
2026-12-09 a bloat audit found them uncollected and they moved to
`tests/test_ci_cancellation.py`, which the suite collects — three table-driven
methods over 20 subTest rows, one row per rule. `--self-test` above now
delegates to that module, so the reproduction command still works.

## 6. One-line answer

Of 163 cancelled Qt runs in 13 h 20 m, **146 (89.6%) were superseded by a merge
of another PR that forced a branch re-sync**, 17 (10.4%) by the author's own new
commit, none manually or by a failure elsewhere; the cancelling costs **1 330
runner minutes (25.1% of the lane) — 20.8 minutes per useful merge** — and the
unanswerable question is whether those runs would have failed anyway
(+2.5 to +32.9 minutes per merge depending on the answer).
