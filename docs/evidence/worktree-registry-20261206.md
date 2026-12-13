# Worktree registry reclaim — 2026-12-06

`git worktree list` reported **1443** registrations when this started and
`git worktree prune` freed none of them, because the directories were still on
disk. This page records what was provably stale, what was reclaimed, and what
was deliberately kept. The registry is **598** at the end of the run, and
**615** when re-measured later that day (§1).

Evidence tokens: **MEASURED** (command run here, output quoted), **DERIVED**
(arithmetic over MEASURED values), **NOT_RUN** (not measured, and why).

Repository `C:/Users/X1/Projects/Canopy`, trunk
`origin/integration/canopy-plasma6-20261127` at
`ce2145026b99dab427e15d6cb0053a34e31ee9ef`. The primary worktree was never
modified: it is kept by rule (`primary`) before any other test is applied.

## 1. Before / after

| | registrations |
|---|---:|
| `git worktree list --porcelain \| grep -c '^worktree '` at start (owner's report) | 1443 |
| same command at the plan snapshot, 2026-12-06T12:12Z | **1448** |
| removed | **852** |
| pruned | **0** |
| kept (`KEEP`, every run) | **596** |
| skipped in the default run, removed by the executed `--local-branches` run | 461 |
| after the apply | **598** |

The fleet is live: two worktrees were registered by other agents while the
48-minute apply ran, and a handful were removed by their owners. 1448 − 852 =
596, and the two extra at the end are those concurrent registrations. The
counts in §3 are from the plan that was executed, not from a later re-read.

**Re-measured 2026-12-06T15:53Z: 615.** `git worktree list | wc -l` and
`git worktree list --porcelain | grep -c '^worktree '` both report **615**
(they agreed at 614 twenty-three minutes earlier, at 15:30Z), of which one is
the worktree this correction was written in, `C:/tmp/wt-reclaim-path-27e37277`
— 614 belong to everybody else, against 598 at the end of the pass. So **852
is the number of removals the executed plan performed** (`852 actions, 852
applied`, §5), never the drop in the registry: 1448 − 852 = 596 kept is the
plan's own arithmetic, the registry change is 1448 − 598 = −850 for the run,
and from the owner's pre-tool count it is 1443 → 614 = **−829**, because 16
registrations arrived after the pass ended. A bare "reclaimed 852" reads as an
852-entry smaller registry, which was never true; quote it as removals, with
this date and these two commands.

Branch refs: **1536** before this branch existed, **1537** after (the extra is
`chore/worktree-registry-reclaim-20261206`). Every one of the **461** branch
refs attached to a removed worktree still resolves — checked one by one
(461/461). Removing a worktree deregisters a directory; it never deletes a
branch.

Verified after the apply, against the executed plan: 852/852 actions `applied`,
0 `FAILED`; 0 removed paths still on disk; 0 still registered; 0 surviving
registration nested under a removed path; 31 locked registrations still
registered. A verification dry-run immediately afterwards reported 598
registrations and **5** further `clean-merged` trees (`q-1154`, `q-1168`,
`wt-1154-run`, `wt-audit-corrections-20261206`, `c100re/base-d985e0af`) that
appeared or became clean while the pass ran. They were **not** pursued: a clean
tree on a merged commit with no lock and no dirt is indistinguishable from a
slot another agent created seconds ago, and the pass stops at the population it
planned. The same command reclaims them on the next run.

## 2. What the tool considered

`tools/qa/worktree_reclaim.py` decides in this order, first match wins:

| rule | verdict | why |
|---|---|---|
| `primary` | KEEP | `git worktree list` puts the main worktree first; it is never touched |
| `locked` | KEEP | rule 1: a locked registration is not ours |
| `nested-children` / `nested-in-parent` | KEEP | another registration lives inside this path, or this one lives inside another; removal could delete a file the retained tree owns |
| `missing-directory` | PRUNE | the directory is gone; only the registration is dropped, the branch ref survives |
| `active-build` | KEEP | a configured build directory has a marker (`.ninja_log`, `build.ninja`, `CMakeCache.txt`, …) written inside `--busy-window` (default 3600 s), including clock skew into the near future |
| `busy-process` | KEEP | a live `ninja`/`cmake`/`ctest`/`cl`/`qmake` process names this path |
| `dirty-tracked` | KEEP | real content differs from HEAD after `--ignore-cr-at-eol` |
| `dirty-untracked` | KEEP | untracked paths that are not build output |
| `unmerged` | KEEP | HEAD is not an ancestor of the trunk ref |
| `local-branch` | SKIP | the worktree sits on `refs/heads/*`; needs `--local-branches` |
| `clean-merged` | REMOVE | clean (or dirt that is not source), merged, unlocked, not nested |

The class that made the target reachable is **`clean-merged` = 852**: 391
detached checkouts and 461 branches, all with a HEAD already in trunk history.
Of those 852, **630** were byte-clean, **218** differed from HEAD only by
carriage returns, and **4** held nothing but a build directory. Removal used
`--force` for those 222, never `--force --force`, and the guard re-checked each
one immediately before acting.

### The carriage-return class is not uncommitted work — MEASURED

`core.autocrlf` is `false` in this repository. Some checkout process writes CRLF
into the working tree, so `git status` marks every file it touched as modified
while the content is identical. Example, `C:/tmp/canopy-ca-44c2dcc-base`:

```
$ git status --porcelain | wc -l          → 439
$ git diff --numstat | head -1            → 43  43  .github/PULL_REQUEST_TEMPLATE.md
$ git diff --ignore-cr-at-eol --stat      → (empty)
```

A 439-file "dirty" tree with no content difference is a checkout artifact, not
somebody's afternoon. The tool classifies it as `clean-merged` and says so on
its decision line (`dirt is not source: carriage-return-only`). The guard
refuses the removal if any real tracked edit appears between plan and apply.

Build output was judged by top-level entry only (`git status` collapses
untracked directories): `build/`, `build-*` (`build-startup/`,
`build-classic/`), `cmake-build-*`, `CMakeFiles/`, `.qt/`, `out/`, `Testing/`,
`compile_commands.json`, `CMakeCache.txt`, `build.ninja`, `.ninja_log`,
`.ninja_deps`. Anything else untracked — a `tests/` directory, an `ids-*.txt`,
a `scratch/` tree — counted as source and kept the worktree.

## 3. By cluster

| cluster | registered | removed | kept |
|---|---:|---:|---:|
| `AppData/Local/Temp` (other) | 549 | 318 | 231 |
| `canopy-work` | 352 | 219 | 133 |
| `Temp/canopy-agent-worktrees` | 211 | 183 | 28 |
| `scratch` | 99 | 44 | 55 |
| inside the primary worktree | 77 | 0 | 77 |
| `C:/tmp` | 69 | 46 | 23 |
| `hermes` cache/scratch | 69 | 36 | 33 |
| other roots | 14 | 6 | 8 |
| `C:/CanopySupervisor` | 7 | 0 | 7 |
| primary | 1 | 0 | 1 |
| **total** | **1448** | **852** | **596** |

## 4. What was kept, and why

| reason | count | note |
|---|---:|---|
| `unmerged` | 360 | 288 on a branch, 72 detached; HEAD is not in trunk |
| `dirty-tracked` | 79 | real edits after ignoring CR (`merge538` has 352 changed files) |
| `dirty-untracked` | 48 | untracked paths that are not provably build output |
| `nested-in-parent` | 77 | registered inside the primary worktree's directory |
| `locked` | 31 | all locked `initializing` |
| `primary` | 1 | `C:/Users/X1/Projects/Canopy` |

The 360 unmerged are the honest floor of this pass: work that has not landed.
**317 of them have a commit reachable from an `origin/*` ref**, so their content
also exists on the remote — but "pushed" is not the rule this task set, and a
clean detached checkout of a pushed PR head is still the only local copy of
that directory's state. They stay, and they are the next safe tranche if the
owner wants a `--pushed-detached` rule (see §7).

The 77 nested registrations all live under
`C:/Users/X1/Projects/Canopy/scratch/...` and
`C:/Users/X1/Projects/Canopy/postmerge-a3327fb`. They are separate
registrations pointing inside the primary worktree; removing one would delete
files the primary directory owns, so both sides are kept (prefix refusal).

The 48 untracked keeps are mostly review-tooling text at the repo root
(`ids-base535.txt`, `fullsuite.log`, `qa_foundation.log`). They are not build
output and not provably disposable, so they were kept rather than guessed at.

## 5. Dry run before the apply — MEASURED

Default policy (no local branches):

```
worktrees: 1448  remove: 391  prune: 0  skip: 461  keep: 596
rules: clean-merged=391  dirty-tracked=79  dirty-untracked=48  local-branch=461
       locked=31  nested-in-parent=77  primary=1  unmerged=360
dry-run: 391 action(s) planned, nothing was changed (pass --apply to act)
```

With `--local-branches` (the plan that was executed):

```
worktrees: 1448  remove: 852  prune: 0  skip: 0  keep: 596
rules: clean-merged=852  dirty-tracked=79  dirty-untracked=48  locked=31
       nested-in-parent=77  primary=1  unmerged=360
dry-run: 852 action(s) planned, nothing was changed (pass --apply to act)
```

Representative decision lines (one line per registration, all 1448 printed):

```
KEEP    C:/Users/X1/Projects/Canopy  rule=primary  main worktree is never touched  head=3508fa40  branch=refs/heads/fix/classic-dock-panel-a11y-20261205
KEEP    C:/c/Users/X1/AppData/Local/hermes/cache/scratch/canopy-settings-terminal  rule=locked  initializing  head=3659445b  branch=refs/heads/fix/classic-settings-terminal-intent-20261203
KEEP    C:/Users/X1/scratch/wt-1110-trunkmerge  rule=dirty-tracked  21 changed file(s)  head=a110a68c
KEEP    C:/CanopySupervisor/state/worktrees/shared-event-queue  rule=unmerged  HEAD not in origin/integration/canopy-plasma6-20261127  head=fcecbd1e  branch=refs/heads/feat/canopy-supervisor-shared-event-queue
SKIP    C:/Users/X1/AppData/Local/Temp/canopy-docs-refresh-9a0cd88  rule=local-branch  docs/refresh-dossier-matrix-9a0cd88 needs --local-branches
REMOVE  C:/tmp/canopy-ca-44c2dcc-base  rule=clean-merged  dirt is not source: carriage-return-only  head=44c2dcc1
REMOVE  C:/Users/X1/AppData/Local/Temp/canopy-filesdock-72b719a-base  rule=clean-merged  dirt is not source: build-classic/
REMOVE  C:/tmp/canopy-ca-44c2dcc-feature  rule=clean-merged  clean  head=f47e5f66  branch=refs/heads/fix/contrast-audit-hostile-ratio-44c2dcc
```

Apply output ends with:

```
REMOVE  C:/Users/X1/scratch/wt_qc  rule=clean-merged  clean  head=148b00f4  branch=refs/heads/fix/quick-controls-state-wallpaper-20261203  applied
after: 598 worktrees registered  (removed 852, net -850, concurrent registrations during this run: 2)
exit=0
```

Earlier revisions of this page quoted that closing line as
`after: 598 worktrees registered (+850 during this run)`, which drops the
`net` label and the concurrent-arrival count and so reads as 850 arrivals
when the run removed 852 and gained 2. The line above is the tool's format;
the numbers are the run's.

852 actions, 852 `applied`, 0 `FAILED`, 0 pruned. The net figure is the
registry delta (852 removed, 2 registered by other agents mid-run); the tool now
prints removed / net / concurrent arrivals separately instead of a net-only
number (§7). There was nothing to prune: all six registrations whose directory
is gone are `locked initializing`, and rule 1 keeps them.

The two summary blocks above are what the executed run printed. Since then the
summary adds one line grouping the keeps by rule —
`kept-dirty: 2  kept-locked: 1  kept-local-branch: 0  kept-busy: 1  …  reclaimable: 5 (remove 4, prune 1)`
— so a dry run states what it would leave alone and on which rule, not only
what it would delete; `worktrees:` and `rules:` are unchanged.

## 6. Process and build activity — reported, not touched

- **A build is configuring right now at `C:/Users/X1/scratch/pm-merged`.**
  Observed at 07:54–07:55 local: `build-pm/CMakeFiles` mtime `07:53:59`,
  `build-pm/` and `configure-pm-merged.log` untracked, and a live process
  `cmake.exe -S prototype/classic -B build-pm -G Ninja -DCMAKE_BUILD_TYPE=Release`
  (PID 19976). That worktree was registered after the plan; the tool's
  `active-build` and `dirty-untracked` rules both keep it. It is another agent's
  tree and was not touched or signalled.
- **`C:/Users/X1/scratch/wt-1110-trunkmerge` was building earlier.**
  `build/classic/.ninja_log` mtime `2026-12-06 06:19:55`, `build.ninja` and
  `CMakeCache.txt` `06:12:49`; the worktree itself has staged and unstaged
  changes and an unmerged HEAD. It was kept by `dirty-tracked`/`unmerged`,
  never a removal candidate. No `ninja`/`cl`/`cmake` process was running at
  06:21:35, so the build had finished moments earlier — it is another agent's
  tree and was left alone.
- **No build processes at all** on the host at 06:21:35 (`Get-Process` filtered
  to `ninja|cmake|cl|link|msbuild|qmake|g++`): none. The concurrent `python`
  processes belong to the Hermes gateway and kernels, not to a build.
- **No `.land*.lock`** in any registered worktree; no lander was running. The
  only `*.lock` file found in the clusters is
  `C:/Users/X1/scratch/rt_single_instance_e2e/shell.lock`, a runtime fixture,
  not a worktree of this repository.
- **31 registrations are locked `initializing`**, six of them with no directory
  left. A locked-and-missing registration is a crashed `worktree add`; the tool
  refuses to touch it because it cannot prove the lock is abandoned. A human
  `git worktree unlock <path>` followed by `git worktree prune` would clear
  those six. **NOT_RUN** — that is a lock decision, not a cleanliness decision.
- The tool's `active-build` rule kept **0** additional worktrees at plan time:
  the only fresh build marker sat in `wt-1110-trunkmerge`, which another rule
  had already kept.

## 7. The tool

`tools/qa/worktree_reclaim.py` — dry-run by default, one line per decision.

```
python tools/qa/worktree_reclaim.py --repo C:/Users/X1/Projects/Canopy
python tools/qa/worktree_reclaim.py --repo ... --local-branches --apply
```

- Exit 0 when every decision was reached and every action succeeded, 1 when an
  apply action failed, 2 when the repository or trunk ref cannot be read.
- `--local-branches` is required for any removal on `refs/heads/*`. Without it
  the tool prints `SKIP … rule=local-branch` and touches nothing, because a
  local branch can exist nowhere else. With it, the branch ref still survives
  the removal; only the registration and directory go.
- `--trunk` defaults to `origin/integration/canopy-plasma6-20261127`;
  `--busy-window` controls the build-marker window; `--json` writes the plan;
  `--jobs` bounds the parallel `git status` probes (1448 worktrees take ~7 min
  on this host).
- Before every action the tool re-reads `git worktree list --porcelain` and
  re-checks status (TOCTOU guard): a tree that became locked, dirty with source,
  or nested since the plan is refused and reported `FAILED`, not removed.
- `--force` is passed at most once, and only for dirt the plan classified as
  build output or CR-only.

Tests: `python -m unittest tests.test_worktree_reclaim -v` — **30 tests, OK**.
They build a synthetic repository with one worktree of each shape and pin:
primary protected, locked kept, merged-detached removed, local branch skipped
then removed only with the flag, unmerged kept, tracked edit kept, untracked
source kept, build-only removed with `--force`, fresh build marker kept,
clock-skewed marker kept, CRLF-only removed, missing directory pruned, nested
pair kept, one output line per decision, dry run changes nothing, second apply
is a no-op, guard refuses a forced removal that became source-dirty, and a live
process naming a worktree keeps it. Branch refs are asserted to survive.

## 8. Follow-ups

1. **317 of the 360 kept `unmerged`** worktrees point at commits reachable from
   an `origin/*` ref (DERIVED: `git rev-list --remotes` ∩ plan heads). A
   `--pushed-detached` rule could reclaim the clean detached subset (72) after a
   second the-message-is-the-rule review; it was not applied here because the
   task's test is "merged into trunk".
2. **Six locked-and-missing registrations** need `git worktree unlock` by a
   human before `git worktree prune` can clear them.
3. **The CRLF writer** is worth finding: 218 of the 852 removals had a dirty
   status that was purely line endings. Every `git status` in those trees was
   lying, which is exactly how a live-work check becomes unreliable.
4. Schedulers that track `canopy-work/q-*` by path (219 removals there) will
   recreate a slot on next dispatch. Every removed slot was clean and merged, so
   no in-flight commit was lost, but a scheduler that asserts its directories
   exist from the registry alone will notice.
