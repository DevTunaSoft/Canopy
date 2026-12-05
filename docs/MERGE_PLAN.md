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
