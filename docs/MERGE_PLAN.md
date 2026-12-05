# Merge plan

`tools/qa/merge_plan.py` answers one question before a merge train is started:
*in what order can this set of pull requests actually merge, and what has to
happen between the merges?*

It decides order. It never merges, rebases, pushes or rewrites a pin; `--apply`
is refused. The train still performs every write.

## Why green is not enough

A green pull request can be unmergeable *next*. The `foundation` job pins the
whole bytes of `prototype/classic/main.cpp` in `MERGED_SHA256`
(`tests/test_native_display_response.py`). Two pull requests that each move
`main.cpp` cannot both land back to back: the first merge changes the bytes,
and the second one's recorded digest then correctly reports drift. The second
`foundation` run fails on a pin that is doing its job. Same story for the five
Classic QML projection pins and for the protected assets.

So a queue needs an order and a refresh between the pin movers.

## What it reads, and what it refuses to trust

| Fact | Source |
|---|---|
| base branch, head, state, changed files | `gh pr view <n> --json …` |
| base is the trunk, or another pull request | that base compared with the trunk and with every head in the input |
| which pins a pull request moves | the changed paths intersected with the **pin tables parsed from the tree under test**, never the pull request body |
| two branches really conflict | `git merge-tree --write-tree --messages`, when both heads are local |
| the branch contains the trunk tip | `git merge-base` against the trunk ref, not `gh`'s asynchronously computed `mergeStateStatus` |

Pin tables are read with the same literal the owning test reads:
`MERGED_SHA256`, `BASE_VISUAL_PROJECTION_SHA256` (keys resolved against
`prototype/classic`), `RENDERED_VISUAL_SHA256`, the `pinned` dict inside
`test_restored_geometry_leaves_approved_visual_blobs_unchanged`, and
`PROTECTED_FILES`, plus the approved-art manifest. A table that cannot be found
is an error, not an empty set.

## Steps

Each numbered step is exactly one of:

```
SYNC #n          merge the trunk into the branch (a stack child is retargeted first)
MERGE #n         the train merges it
REFRESH <pin>    recompute that pin for the merged bytes, in the file named
```

`REFRESH` names the module it rewrites, e.g.
`REFRESH MERGED_SHA256 -> tests/test_native_display_response.py`. It is a
pin-only commit, per `docs/PIN_WORKFLOW.md`: the change that moves a pinned file
does not also write its own digest.

## The rules the order obeys

1. **Stack parents first.** A pull request whose base is another pull request's
   head is placed after that parent, whatever the numbers say.
2. **One pin mover at a time.** After every merge that moves a pin, its
   `REFRESH` is emitted before the next merge that moves the same pin, and
   after the last one so the trunk itself is green.
3. **A parent that is not in the input blocks its child.** It is reported, not
   guessed at; the child is not planned.
4. **A real conflict in a pinned file defers the later pull request.** If both
   diffs change the same pinned bytes, `git merge-tree` reports the conflict and
   the later one is deferred until rebased. A conflict confined to the pin
   *table* is routine: `SYNC` and `REFRESH` are what resolve it, so it never
   defers a branch.
5. **A content conflict between the trunk and the branch blocks it.** The
   `SYNC` step must itself be possible; `git merge-tree` against the trunk is
   checked, and only a pin-table conflict there is downgraded to a note.
6. **Independent pull requests keep input order.** No pin is touched, so the
   order is free.

## Reading the output

```
pr    | base | pins moved | position in order | blocker
```

`position in order` is the `MERGE` step, or `-` when the pull request is not in
the plan. `blocker` says why, in one sentence. The last line is `PLAN OK` or
`PLAN BLOCKED: <reason>`; the exit code is 0 or 1, and 2 when the plan could not
be computed at all.

Before printing, the tool re-checks the plan it just built (`validate_plan`):
every pull request once, parents before children, a `REFRESH` between every pair
of same-pin merges, a `SYNC` before every merge that follows another merge. A
plan that fails those checks is reported as blocked rather than printed as
executable.

## Usage

```
python tools/qa/merge_plan.py 1079 1092 1099 1104 1105 1107 1114
python tools/qa/merge_plan.py 1079 1099 --json
python tools/qa/merge_plan.py --fixture queue.json
python tools/qa/merge_plan.py --tree origin/integration/canopy-plasma6-20261127 1099
```

`--tree` reads the pin tables from a revision instead of the working tree, so a
checkout that is not at the trunk cannot quietly answer with the wrong table.

The plan is a snapshot of the trunk at the moment it runs. Re-run it immediately
before handing it to the train: the first step of a stale plan can already be
wrong if the trunk moved.

Tests: `python -m unittest tests.test_c100_merge_plan`.

## Executing one step at a time

`tools/qa/merge_plan.py` stays read-only. `tools/qa/land_step.py` executes
**one** numbered step of the plan it prints, and refuses the step when the plan
no longer describes the trunk:

```
python tools/qa/land_step.py <pr> [<rest of the queue>] --step N [--apply [--i-mean-it]]
```

Name the same pull requests in the same order as the planner so `--step N` is
the step `merge_plan` printed; the first number is the pull request the step
belongs to, and a step that belongs to another pull request is refused.

Dry run is the default. It prints the exact commands and the pin deltas and
executes nothing; `--apply` acts. `--apply` on a `MERGE` step additionally needs
`--i-mean-it`, because that is the one step that presses a button on GitHub.

### What each step does, and nothing else

| Step | Action |
|---|---|
| `SYNC #n` | Retarget the pull request to the trunk when its base is another branch, merge the trunk into the branch, and resolve a conflict **only** when it is confined to a pin table — there the trunk's recorded digest wins. A conflict in any other file aborts the merge and refuses. |
| `MERGE #n` | `gh pr merge <n> --merge --match-head-commit <sha>` after checking the head SHA, every required check and `mergeStateStatus`. |
| `REFRESH <pin>` | Recompute the table from the merged working tree with the owning module's own derivation function, rewrite only the changed digest literals, and commit that one file. |

The pin derivation is imported, never re-implemented: `visual_projection()` from
`tests/test_classic_status_a11y.py`, `rendered_visual_half()` from
`tests/test_nd041_native_settings_controls_wiring.py`, `sha256_file()` from
`tools/protected_asset_guard.py`, the pin module's own `hashlib.sha256` for the
whole-file table, and `HEAD:<path>`'s blob id for the git-blob table. A pin kind
without a registered derivation refuses instead of guessing.

### The refusal matrix

Every refusal prints its own reason on stdout (never a bare `exit 1`) and exits
with its own code:

| Condition | Exit | Message |
|---|---:|---|
| the step belongs to another pull request | 2 | `REFUSED: step N is MERGE #m, not #n` |
| `--apply` on MERGE without `--i-mean-it` | 2 | `REFUSED: MERGE #n is a real GitHub merge: --apply also needs --i-mean-it` |
| the plan's trunk SHA is no longer the trunk | 3 | `STALE PLAN: … built against trunk X at aaaaaaaa, which is now bbbbbbbb …` (the plan is re-printed below it) |
| the plan records no trunk SHA, or the trunk is absent locally | 3 | `STALE PLAN: …` |
| the plan itself is blocked | 7 | `REFUSED: the plan is blocked (…)` |
| the head moved after planning | 4 | `MERGE #n refused: the head moved after planning (planned aaaaaaaa, now bbbbbbbb)` |
| a required check is not success | 4 | `MERGE #n refused: required check qt-evidence is FAIL; 1 of 3 required checks are not success` |
| no required checks are reported | 4 | `MERGE #n refused: GitHub reports no required checks` |
| `mergeStateStatus` is not `CLEAN` | 4 | `MERGE #n refused: mergeStateStatus is BLOCKED, not CLEAN` |
| the pull request is a draft | 4 | `MERGE #n refused: the pull request is a draft` |
| a SYNC conflicts outside a pin table | 5 | `SYNC #n refused: … is not a pin table; that is content — resolve it by hand` |
| a SYNC in the wrong worktree, or a dirty tree | 5 | `SYNC #n refused: …` |
| a REFRESH would change nothing | 6 | `REFRESH X refused: would change nothing: all 5 recorded value(s) already match the bytes at aaaaaaaa` |
| a REFRESH from a tree that is not the merged trunk | 6 | `REFRESH X refused: HEAD is aaaaaaaa on feat/…, but the merged trunk is bbbbbbbb` |
| a REFRESH has no importable derivation | 6 | `REFRESH X refused: no derivation is registered for pin X` |
| a REFRESH of an owner-approved pin without `--owner-approved` | 6 | `REFRESH pinned refused: git_blob_sha1 pins cover owner-approved bytes …` |
| a post-condition failed after a write | 8 | `FAILED: …` |

A `REFRESH` that recomputes the recorded value is a failure, not a success: it
means the step is in the wrong place, and the pin it would write is the one that
was already there.

The two owner-approved pin kinds (`PROTECTED_FILES` and the `pinned` blob table)
are refused unless `--owner-approved "<the decision>"` names the owner decision
recorded in the pull request. `docs/PIN_WORKFLOW.md` says an agent may prepare
that patch and may not move the pin on its own authority, so the tool makes the
decision an explicit argument and writes it into the commit body.

### Why a stale plan is refused

A plan records the trunk SHA it was computed against. Executing it after the
trunk moved would refresh a pin against bytes that no longer exist, so the
first thing every step does is compare that SHA with the trunk. The plan's own
progress is not staleness: a trunk that advanced only by the merges this plan
ordered (a merge commit whose second parent is one of the queue's heads) or by
its own `chore(pins): refresh` commits still matches. Anything else — another
pull request, a hand push — refuses.

The `REFRESH` step has a second, independent guard: `HEAD` must be the trunk
tip and the tree must be clean, so a pin can never be recomputed from a branch
checkout or a half-merged tree.

### The settings chain

`#1063` (`feat/settings-launch-wiring-20261204`), `#1098`
(`feat/settings-target-binding-20261204`) and `#1110`
(`feat/settings-target-publish-20261204`) are a stack: two of them must be
retargeted, three pin tables move, and one of them moves `MERGED_SHA256` twice.
The plan is ten steps; each is one command:

```
python tools/qa/merge_plan.py 1063 1098 1110                    # the plan and its steps
python tools/qa/land_step.py 1063 1098 1110 --step 1 --worktree ../settings-wire           # dry run
python tools/qa/land_step.py 1063 1098 1110 --step 1 --worktree ../settings-wire --apply   # SYNC
python tools/qa/land_step.py 1063 1098 1110 --step 2 --apply --i-mean-it                   # MERGE
python tools/qa/land_step.py 1063 1098 1110 --step 3 --apply                               # REFRESH
```

…and so on, one command per step, from the trunk worktree (the tree the
`REFRESH` commits to) with `--worktree` naming the branch checkout the `SYNC`
runs in. Stop at the first refusal: it names the condition that changed.

Tests: `python -m unittest tests.test_c100_land_step` — an offline fixture
repository per case, no network, no GitHub.
