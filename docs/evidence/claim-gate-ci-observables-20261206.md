# The claim gate could not look: what CI can observe, and what it cannot

Scope: `integration/canopy-plasma6-20261127` at `b97999a9`, `tools/check_foundation.py`
and `tools/qa/pr_claim_check.py`, `.github/workflows/foundation.yml`. Measurements taken
on 2026-12-06 against the live repository with `gh api`; nothing under `.github/` is
modified in this branch.

The finding: the foundation job passes **no observations** to the claim checker, so every
`CHECK_GREEN` and `TEST_COUNT` claim is `UNVERIFIABLE` there and the required check prints
`checked=0` for a body whose claims may be entirely true. The cause is not that GitHub
withholds the data. It is three separate things, and only two of them are permissions.

## 1. What the job has today

`.github/workflows/foundation.yml`:

```yaml
permissions:
  contents: read
```

An omitted scope is `none`, so the job's `GITHUB_TOKEN` has no `checks` and no `actions`
permission. It is also not in the step's environment: Actions exposes `github.token` to
the *context*, and `actions/checkout` keeps it in git config, not in `$GITHUB_TOKEN`. So
`gh api` in that step has no credential at all and never gets as far as a 403.

Both observations the checker makes are REST reads with declared permissions:

| Observation | Endpoint | Permission |
|---|---|---|
| check runs at the head | `GET /repos/{o}/{r}/commits/{ref}/check-runs` | Checks: read |
| the suite's `N tests run` line | `GET /repos/{o}/{r}/actions/jobs/{job_id}/logs` | Actions: read |

`.github/workflows/review-supervisor.yml:17-21` already grants both and passes
`GITHUB_TOKEN: ${{ github.token }}` to a Python tool. The capability is not exotic here;
the foundation job simply never asked for it.

## 2. The payload does not carry them, so the call is the only route

`GITHUB_EVENT_PATH` for a `pull_request` event holds the pull request object and the
repository: `pull_request.body`, `.number`, `.state`, `.draft`, `.html_url`,
`.head.sha`, `.base.sha`, and `repository.full_name`. There is no `check_runs`,
`check_suite` or job entry in it — GitHub does not put a run's own results into the event
that started it. `_from_event` reads exactly those keys, which is why the gate has a body
and a head and no checks.

Measured (read-only, `gh api`):

```
$ gh api repos/DevTunaSoft/Canopy/commits/b97999a9/check-runs
total_count: 3
  foundation                  completed   success   .../actions/runs/47719329272/job/146303033633
  fake-gio-launch-fixture     completed   success   .../actions/runs/47719329447/job/146303033593
  qt-evidence                 in_progress null      .../actions/runs/47720749570/job/146307597746
```

The third entry is the point of §3. The `job_id` the log endpoint needs is only in
`details_url`, which is what `GitHubClient.check_runs` already parses.

## 3. Two observations are structurally unavailable from inside the run

- **The aggregate `all checks pass`.** A run cannot observe its own conclusion: the
  `foundation` check run above is `in_progress` while the gate is deciding, and the checks
  of the other workflows (`classic-qt`, `pins`, `rust`) have not been created yet — they
  are separate workflows on the same event, with no ordering. Read naively, a body saying
  "all checks pass" would be **contradicted by its own gate**, on every pull request.
- **The suite count, in the job that prints it.** The only place CI prints the count is
  the sharded runner's summary:

  ```
  STEP suite: ok (169.1s) — 4 shard(s), 10549 tests run, 1 failed, 108 skipped
  ```

  That line is written when the step ends, so the step cannot read its own log. It is
  also not `Ran N tests`: a log reader that knows only unittest's dialect finds **no**
  count in a foundation log — measured on job `146303033633`, zero matches for
  `Ran [0-9]+ tests`.

So the obtainable set is: a **named** check's verdict once it has finished, and a count
line from a job that has **already** finished. The unobtainable set is: the aggregate
verdict at head, and the current attempt's own count.

## 4. What changed here

- `check_foundation.check_pr_claims` now reads the head when it is in CI
  (`GITHUB_ACTIONS`, or `CANOPY_PR_CLAIM_OBSERVE=1`), through the same
  `pr_claim_check.observations_for_pull` the CLI uses. No token, no `gh`, or a refused
  call is reported in the line and the hint as the reason — "no API token is in this
  job", "`gh` is not on PATH", "gh api returned 1 … (HTTP 403)" — instead of the old
  "no checks recorded at the head commit", which asserted something about the head the
  job had not established. When the read was attempted and refused, the same reason is
  printed as a `NOTE:` beside a `PASS` too, so a green check that verified two of six
  claims says why the other four are open.
- An observation read from inside the run is **provisional**: an unfinished check is
  reported `UNVERIFIABLE`, never `CONTRADICTED`. The CLI keeps its established reading
  (a pending check cannot support "all checks pass") because it reads a head it did not
  produce; the flag is what separates the two, and `tests.test_c100_pr_claim_gate_wired`
  pins both.
- `observations_for_pull` reads the sharded dialect (`N tests run`) as well as
  `Ran N tests`, so a count printed by `tools/run_tests.py` is readable where it exists.
  The sharded counts are kept apart from module counts, because the former is the only
  one that measures the whole suite.
- Measured on PR #1209 itself: with a real token but read from inside the run, the
  head's check summaries included the pins job's `Ran 9 tests`, and the body's suite
  total was larger — which the old rule ("larger than anything printed cannot have come
  from the head") turned into five **contradictions** on a truthful body. In a
  provisional read, a total larger than the module counts is now `UNVERIFIABLE` unless
  the sharded suite line itself is present; once the suite's log exists the comparison
  is real again, and a test pins both sides.
- `--claims-only` runs the claim check and nothing else, printing `CLAIMS-ONLY: no step
  was run; this is not the foundation verdict`, for the post-suite job in §5.

## 5. The workflow change, which is owner-gated

`docs/evidence/claim-gate-ci-observables.patch` (not applied; `.github/` is the owner's):

1. `permissions:` gains `checks: read` and `actions: read`;
2. the gate step gets `env: GITHUB_TOKEN: ${{ github.token }}`;
3. a `claims` job with `needs: foundation` runs `python tools/check_foundation.py
   --claims-only`, so the head's finished checks and foundation's log exist when it reads
   them.

What that buys, measured against the sets in §3: named-check claims and the suite count
become checkable; the aggregate stays `UNVERIFIABLE` there, naming how many checks were
unsettled, because no run can observe its own conclusion. Whether the `claims` job is
added to branch protection is the owner's call — as a required check it would sit
`skipped` whenever `foundation` fails.

## What this report does not claim

- It does not claim the gate ever printed a green `PASS` over an unchecked claim: #1199
  already made `checked=0` its own `UNVERIFIABLE` line. It claims that line's *reason* was
  wrong, and that the job never tried to read what it was allowed to.
- It does not claim the aggregate check-green claim can be verified in CI. It cannot, and
  §3 is why; the fix is an honest verdict, not a cleverer reader.
- It does not touch `.github/`. The patch applies to `b97999a9` with `git apply`.
