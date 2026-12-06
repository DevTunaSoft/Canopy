# Merge ledger — `integration/canopy-plasma6-20261127`

Measured 2026-12-05 (CST).

| Fact | Value | Command |
|---|---|---|
| Trunk | `862ca6e5ac77711a19caf14bf61f633551093528` | `git rev-parse origin/integration/canopy-plasma6-20261127` |
| Merged on 2026-12-05 | 43 pull requests | `gh pr list --base integration/canopy-plasma6-20261127 --state merged --limit 400 --json number,mergedAt`, filtered to `2026-12-05T06:00Z`–`2026-12-06T06:00Z` |
| Merged in total | 259 pull requests | the same list, unfiltered |

`git log --grep='Merge pull request'` is not the count: #1106 landed with the
hand-written subject `merge: stack on #1106 (check_foundation runs the suite)`,
so the log shows 42 for the same day. Prefer the API count, and reconcile a
difference before quoting either number.

## Rules in force

**One landing train per trunk.** `train_lock()`
(`tools/qa/merge_train.py:1758`) takes a pid-bearing lock file named for the
trunk before the first API call; a second train exits 3 and prints the holder's
pid. The `foundation` gate holds the same slot through
`tools/qa/integrator_lock.py` for its whole run.
→ Two interleaved trains produced eleven `HEAD_CHANGED` refusals and one merge
neither run could claim (ADR-0006).

**Never `main`.** `integration/canopy-plasma6-20261127` is the only merge
target.
→ `main` is protected and release-gated; nothing integrates there.

**No drafts.** Unfinished work stays on its branch; `_admit` refuses a draft
before any CI state is read.
→ A draft is a hidden queue position, not a holding pen.

**`prototype/classic/DockTile.qml` is frozen.**
`tests/test_classic_dock_frozen.py` pins its git blob
`07dbf4f447eb0a67f8df5e15948d40559539cc6e` and the dock block's FNV-1a hash;
`tools/protected_asset_guard.py` pins its SHA-256 and byte count.
→ A dock change needs an owner decision and a new snapshot, not a green guard.

**`.github/workflows/` is owner-gated.** A workflow edit changes the checks that
authorize its own merge, so it needs an owner decision before merge. Nothing
mechanical enforces this today — there is no `CODEOWNERS` file and protection
has `require_code_owner_reviews: false` — so the lander is the gate.
→ A self-edited gate proves nothing about the change it admits.

**Green CI is not merge authorization.** The required checks (`foundation`,
`qt-evidence`, `fake-gio-launch-fixture`, all enforced with `strict: true`) are
necessary, not sufficient.
→ They answer a question about the branch, never about the trunk, the pins or
the product (ADR-0006, rule 7).

**Trunk protection is checked, not assumed:** zero approving reviews required,
`enforce_admins` on, force-pushes and deletions off
(`gh api repos/DevTunaSoft/Canopy/branches/integration%2Fcanopy-plasma6-20261127/protection`).

## Trap 1 — the claim gate reads the head, and a rerun replays the old payload

**Rule.** A PR body that names a commit must name the head that will merge. A
lander's own sync moves the head and contradicts the claim; repairing the body
is not enough. Emit a fresh `pull_request` event — close and reopen the PR —
and the repaired body is read without a code change.

**Why.** `foundation` runs `pr-claim-check` from `tools/check_foundation.py`,
which reads the body out of `GITHUB_EVENT_PATH` and compares `Commit tested:`
with `headRefOid`. `gh run rerun` reuses that same event payload, and the
default `pull_request` trigger does not include `edited`, so neither a rerun
nor a body edit can change the answer. Two cycles were spent learning that a
rerun is not a re-read.

## Trap 2 — the pin tax

**Rule.** Any PR that touches one of the five projection-pinned Classic QML
files conflicts in `tests/test_classic_status_a11y.py`, and the only correct
resolution is to recompute `BASE_VISUAL_PROJECTION_SHA256` from the merged
bytes — never to pick a side. `tools/qa/pin_merge_resolve.py` (PR #1150) does
the recompute from the file's current bytes and refuses when the pinned file
still carries conflict markers. It landed one merge before this ledger, so the
`862ca6e5` trunk in the table above predates it: absent there, present now.

**Why.** The pin hashes the whole projection, so every content change moves it;
a digest over a file that still contains `<<<<<<<` describes nothing, and a
chosen side records bytes that never merged. A train resolves the pin-table
conflict on `SYNC` and recomputes on `REFRESH` (`docs/MERGE_PLAN.md`); a hand
merge has only the tool.

Since #1166 (merged `1471b67e`) the tool also merges a comment-only conflict
block in place. A block whose two sides are only notes above the next entry's
key is no longer attributed to that key as if it carried a value, so the shape
the #1154 merge produced resolves mechanically instead of failing with
`does not parse after the rewrite`. A block that does carry two values is still
refused.

## Trap 3 — the code-line budget is a dated measurement

**Rule.** `tests/test_c100_suite_duration_budget.py` holds 91,319 code lines and
10,124 test methods measured at `18a13053` on 2026-12-05, with a 1.05 allowance
(ceilings 95,884 lines / 10,630 methods, both computed from the baseline rather
than typed in). At `f5173a1a` on 2026-12-06 the tree measures 93,145 code lines
and 10,234 test methods, leaving 2,739 lines and 396 methods of slack. Re-measure
before changing either constant, and never raise the allowance to absorb a
single PR.

**Why.** An allowance that admits one PR is not a policy: the 2026-12-03
baseline carried 50% headroom and was consumed in two days (83,291 measured
against an 83,335 ceiling), which turned the gate into a moratorium on every
test-adding PR. The revisit procedure is in
[docs/TEST_RUNNER.md](TEST_RUNNER.md#the-code-line-budget).

**Corrected 2026-12-06 (landing audit).** This trap arrived quoting 83,291
lines / 9,307 methods at allowance 1.10 as if current, but #1159 had
re-baselined four merges earlier: the constants are 91,319 / 10,124 at 1.05.
83,291 is the morning measurement at `1c65d3db`; it is history, not the gate.
Measured with `python -m unittest tests.test_c100_suite_duration_budget -v`,
which calls `collect_suite_cost` (`tests/test_c100_suite_duration_budget.py:282`).

## Trap 4 — absence is stated, never silent

**Rule.** An absent toolchain skips with a sentence naming what is missing; a
missing artifact fails naming the artifact; a skip is never a pass, and no path
may skip silently.

**Why.** A bare skip and a pass look the same in a log, so the gate would
certify a suite that never exercised the thing. The three shapes are enforced
in `tools/ci/status_probe.py` (no cargo: skip naming every path searched),
`tests/test_c100_status_probe_contract.py` (cargo present, binary absent: fail
naming the build command), and `rust_status_adapter.refresh()` (a degraded read
is named in the result, never swallowed); #1104 made the shell consume the
probe and fall back in the open.

## Corrections from the 2026-12-06 landing audit

The post-landing audit of the PRs merged onto `18a13053`
(`docs/evidence/landing-audit-20261206.md`, PR #1167) found sentences in this
tree that disagreed with the tree. Each entry names the PR whose number moved,
states the measured value, and quotes the command that produced it. No budget
constant moved; the constants are measurements, the prose follows them.

**#1161 — production is −84; the merge is −67 over 15 files.** The entry said
"net −83 lines across 14 files, of which the production change is −84". The
production figure was exact and the total was not.
`git diff --numstat d0decb8f^1 d0decb8f -- prototype/` sums to +1/−85, so the
production change is −84. `git diff --numstat d0decb8f^1 d0decb8f` sums to 15
files, +34/−101 = **−67**. The gap is the pin conflict: it was resolved by
keeping both sides' comments, so the test files net +17, not +1.

**#1156 — the module collects 15 tests, not 14.** `python -m unittest
tests.test_msys_cmd_path_boundary -v` → `Ran 15 tests ... OK`. The fifteenth is
`test_the_posix_rendering_is_the_hazard_this_guard_exists_for`, the raw-spelling
negative control; on an interpreter whose `str(Path)` already renders native
separators it skips, so a run can report 14 run + 1 skip, but the collected
count is 15.

**#1162 — it landed, and the XDG scan is off the load path.** The audit recorded
#1162 as open; it merged as `c62f3b49` on
`perf/classic-startup-attribution-20261205` after the audit was written. This
trunk has `CANOPY_STARTUP_TIMING` (read at `prototype/classic/main.cpp:6214`,
mirrored by `prototype/classic/Main.qml:26`), the startup test
`tests/test_c100_classic_startup_timing.py`, and the scan in `openLauncher()`
(`prototype/classic/LauncherOverlay.qml:497`, bounded by the start/done marks at
`:94,96`) rather than in `Component.onCompleted` inside `engine.load`. The
459 → 224 ms pair is #1162's own measurement from the harness it introduces, so
this ledger does not restate it as an independent fact.
