# Old PR triage against `integration/canopy-plasma6-20261127`

Date: 2026-12-06. Trunk tip read: `1187b995` (Merge PR #1168).

Everything below was measured in a throwaway worktree at
`C:/Users/X1/canopy-work/old-pr-triage` checked out at that tip. No product
code, no `.github/`, no pin, no `DockTile.qml` was touched; no PR was merged.

## Method

For every open, non-draft PR (86 of the 327 open; 241 are drafts and are out
of scope for a merge decision):

```
git fetch origin '+refs/heads/*:refs/remotes/origin/*'
git rev-list --count origin/integration/canopy-plasma6-20261127 ^origin/<branch>   # commits it lacks
git rev-list --count origin/<branch> ^origin/integration/canopy-plasma6-20261127   # commits unique to it
git merge-base --is-ancestor origin/<branch> <trunk>                               # contained?
git merge-tree --write-tree --name-only <trunk> origin/<branch>                    # would it merge cleanly?
git diff --name-status --diff-filter=A <merge-base> origin/<branch>                # files it adds
git cat-file -e <trunk>:<path>                                                     # do those files exist at trunk?
```

`merge-tree` reports what a real merge would do without touching any working
tree, so the conflict counts are the merge's own, not GitHub's guessed
`mergeStateStatus` (which is relative to each PR's base branch, not to trunk).
`tools/qa/pr_claim_check.py <n>` was run for the five named PRs; its output is
quoted where it is decisive and marked where it is a log heuristic.

## Summary

| Class | Count | Action |
|---|---:|---|
| Contained (head is an ancestor of trunk) | 4 | closed as already in trunk |
| Superseded (trunk does the same thing, different commit) | 5 | closed as superseded |
| Stale but unlanded, needs a decision | 77 | commented, **not** closed |
| Landable as-is (clean merge, green head, claim still true) | 0 | none |

No PR in the queue is landable as it stands: every one of them is between 300
and 1 824 commits behind. 26 of the 86 merge cleanly; of the 10 that are
based on trunk, every one has a red `foundation` check at its head (they were
green against a 2026-12-04 tree).

## Closed: contained or superseded

| PR | Verdict | Evidence | Action |
|---:|---|---|---|
| #1023 | contained | head `e9d88453` is an ancestor of trunk (0 unique commits); brought in by merge-train commit `b75d8c1b` | closed |
| #1031 | contained | head `2ce072d4` is an ancestor of trunk (0 unique commits); brought in by merge-train commit `171270bc` | closed |
| #1033 | contained | head `984192eb` is an ancestor of trunk (0 unique commits); brought in by merge-train commit `b75d8c1b` | closed |
| #1039 | contained | head `39cf7e35` is an ancestor of trunk (0 unique commits); brought in by merge-train commit `b75d8c1b` | closed |
| #881 | superseded | trunk tests/test_classic_quick_controls_a11y.py:38-45 rejects the aggregation this PR adds (`test_row_does_not_aggregate_its_children`); trunk QuickControlsOverlay.qml has `stateReadOnly` (:46) which this branch's diff removes | closed |
| #947 | superseded | all 7 files this PR adds exist at trunk; trunk tests/test_c100_slow_module_split.py carries the split | closed |
| #982 | superseded | trunk's test docstring says outright "Why this file is not #982"; same 606-line test + 32-line QML change as #881 | closed |
| #992 | superseded | trunk Main.qml:532 `quickControlsAffordance` and a 343-line tests/test_c100_quick_controls_affordance.py (branch: 218) | closed |
| #997 | superseded | trunk main.cpp:3545 `kOwnerIconMaxBytes`, :3547 `readBoundedOwnerIcon`, :3579 " exceeds the 4000000-byte limit: " - the read is already bounded by bytes, and the refusals are split further than this PR's version | closed |

The four contained PRs are the overlay/rust stacked chain: the merge train
brought their commits into trunk, but the PR records were never closed, so
GitHub still lists them as open. `git rev-list --count origin/<branch> ^trunk`
is 0 for each, which is the proof.

Each was read back after closing (`gh pr view <n> --json state,closed,closedAt`):

| PR | state | closedAt |
|---:|---|---|
| #1023 | CLOSED | 2026-12-06T13:17:43Z |
| #1031 | CLOSED | 2026-12-06T13:17:45Z |
| #1033 | CLOSED | 2026-12-06T13:17:47Z |
| #1039 | CLOSED | 2026-12-06T13:17:50Z |
| #881 | CLOSED | 2026-12-06T13:17:52Z |
| #982 | CLOSED | 2026-12-06T13:17:54Z |
| #947 | CLOSED | 2026-12-06T13:17:56Z |
| #992 | CLOSED | 2026-12-06T13:17:58Z |
| #997 | CLOSED | 2026-12-06T13:18:00Z |

`mergedAt` is empty for all nine: closed, never merged.

## The five named PRs

All five were written before today's merges and all five are behind the tip.
None is contained, none is closable, and each would need a rebase before it
could be considered again.

| PR | Verdict | Behind | Conflicts | Unlanded dependency |
|---|---|---:|---:|---|
| #1044 | stale, needs a decision | 616 | 6 | #1036 (the gate it exists to satisfy) is open |
| #1055 | stale, needs a decision | 662 | 1 | none; its measurements are 662 commits old |
| #1070 | stale, premise gone | 300 | 2 | #1035 (open) |
| #1096 | stale, needs a decision | 493 | 2 | #1086 and #1087 (neither landed) |
| #1137 | stale, needs a decision | 303 | 11 | its own `7bf4ed1b`, which is not in trunk |

### #1044 - reconcile the two status panels' sentences, volume detail and row names

Eight files, +3 144/-52: `prototype/classic/QuickControlsOverlay.qml` +98/-18,
`prototype/classic/SettingsPanel.qml` +478/-19, and four test files, 1 566 of
whose added lines are the new `tests/test_c100_cross_panel_sentences.py`.

* Premise: "`#1036` added a gate ... With all the row work applied it found
  three genuine disagreements." `tests/test_c100_cross_panel_sentences.py`
  does not exist at trunk (`git cat-file -e <trunk>:tests/test_c100_cross_panel_sentences.py`
  fails; #1036 is still open), so the gate this PR exists to satisfy has never
  run here.
* Decision 1 (Settings must not restate its badge) targets a duplication that
  cannot occur at trunk: `SettingsPanel.hostStateSentence()` returns `""` for
  every key except `power` (`prototype/classic/SettingsPanel.qml:119-141`), so
  the read-only rows render no sentence at all.
* Decision 3 (compose title + badge + sentence on the row, `Accessible.ignored`
  on the children) is the model trunk's a11y gate now *rejects*:
  `tests/test_classic_quick_controls_a11y.py:38-45` says #982 "asserted an
  accessibility redesign the panel never shipped ... this file freezes that
  model and rejects the aggregation (see `test_row_does_not_aggregate_its_children`)".
* Only decision 2 (audio volume detail in Settings) is still absent at trunk.

**Merge risk.** Six conflicts in two QML panels and five test files; resolving
them toward the branch removes trunk's `stateReadOnly` path and re-adds the
aggregation the a11y gate fails on, and every pin that hashes these panels
(`tests/test_native_display_response.py`, `tests/test_classic_status_a11y.py`)
moves. **Close risk.** Loses the one implementation of the audio-volume detail
and the 1 566-line cross-panel gate. Recommended: close, and re-issue
decision 2 alone as a small PR against the tip.

### #1055 - inventory every gate at the trunk tip and what nothing catches

One file, `docs/QUALITY.md`, +294/-153. It replaces trunk's 223-line gate map
with a 28-row inventory.

* Body says it is "verified against ... `df390347`". Trunk is 662 commits past
  that.
* Body reports a live defect: "`.github/workflows/rust.yml` has unresolved
  merge markers ... every recent run of the lane fails in 0 s". At the tip
  `rust.yml` is 82 lines with no marker (`git show <trunk>:.github/workflows/rust.yml |
  grep -c '^<<<<<<<'` = 0), so that finding has been fixed and is now wrong.
* Body's gate count (42) is stale: `python tools/doctor.py --json` at the tip
  reports 46 gates.

**Merge risk.** A documentation page whose numbers were measured 662 commits
ago would misdescribe the tree it lands on, and it conflicts with the current
page. **Close risk.** The "announced but absent" catalogue is unique analysis,
and `doctor --json` at the tip can regenerate the parts that are still true.
Recommended: close; the inventory is re-derivable from `doctor --json` when
someone wants it.

### #1070 - never read a truncated route table as disconnected

`prototype/classic/main.cpp` +59/-16 plus two new test files (968 lines).

* It is explicitly stacked: "Based on `fix/read-bounded-relaunch-20261204` at
  `864c8293` (#1035, still open) ... Do not merge ahead of #1035".
* The defect it fixes exists only on that stack. At trunk `readBounded()`
  never hands a truncated prefix to a caller: it rejects a file larger than
  the bound (`prototype/classic/main.cpp:4914-4927`, reason `file-too-large`,
  and the read is `read(limit + 1)` with the over-limit result refused). There
  is no `truncated` state and no `readFailed()` in trunk's copy
  (`grep -n 'truncated' prototype/classic/main.cpp` finds only X11 client-list
  and owner-icon matches). So "a cut inside the default-route row leaves ten
  fields ... rendered Disconnected" cannot happen at the tip: the row is
  either read whole or the domain is `unavailable`.
* What is still true: trunk answers *unknown* for a `/proc/net/route` larger
  than 8 KiB, where this PR would re-read at 1 MiB and answer *connected*.

**Merge risk.** The branch's `main.cpp` is 5 533 lines against 9 366 at trunk;
`git diff <trunk> origin/<branch> -- prototype/classic/main.cpp` is +762/-4 595,
and it conflicts. **Close risk.** A larger route table legitimately degrades to
"Unknown" instead of the right answer. Recommended: close as superseded in
premise, and file the 1 MiB re-read as a small fresh change if it matters.

### #1096 - make three documents describe the tree doctor reports

14 files: `docs/ARCHITECTURE.md` +113/-91, `docs/PIN_WORKFLOW.md` +41/-2,
`tools/doctor.py` +371/-3, `tools/check_foundation.py` +61/-3, two new test
files, and deletions.

* Stacked on #1086 and #1087, neither of which is in trunk. The proof: the PR
  deletes `tools/kinoite/validate_evidence.py` (+0/-352) because "#1086
  retired it", but trunk still ships that file at 352 lines, and
  `docs/ARCHITECTURE.md:109` still lists it.
* It also deletes 35 lines of `tools/lacos_app_isolation/run_contract_checks.py`
  (+0/-35) - a live contract runner, not a doc.
* `pr_claim_check.py 1096` finds `COMMIT_SHA CONTRADICTED`: body says "Commit
  tested: `9583cca5`", head is `1b2a3320`.
* Conflicts in `docs/ARCHITECTURE.md` and in `tools/check_foundation.py` - the
  foundation gate itself.

**Merge risk.** It deletes a tool trunk still publishes and rewrites the gate
that decides whether every other change is allowed. **Close risk.** The
docs-must-match-`doctor --json` test is unique, and the doctor rewrite is
substantial work. Recommended: close and re-issue the doc-consistency test
alone; the deletions belong to #1086/#1087 when those land.

### #1137 - GIO launches: observe a process, so the card is shown only when the launch really failed

The largest of the five: 24 files, six of them new
(`LaunchObservation.{h,cpp}`, `LaunchOutcome.h`, `TerminalBackendTest.cpp`,
`test_launch_outcome_target_membership.py`, `expected-observation-sha256.txt`),
`main.cpp` +468/-38, plus the fake-GIO fixture and its pins.

* The defect it repairs is a regression introduced by `7bf4ed1b`
  ("report a dock launch only when a process was observed"). That commit is in
  the branch and **not** in trunk (`git merge-base --is-ancestor 7bf4ed1b
  <trunk>` fails). At the tip the GIO path logs `CANOPY_APP_LAUNCH_REQUESTED`
  on `g_app_info_launch()` returning TRUE and returns without a card
  (`prototype/classic/SystemAppLauncher.cpp:168-177`); there is no
  `launch_unverified`, no refusal card and no observation layer anywhere in
  the tree.
* So at trunk the PR is not a fix, it is a feature: it brings `7bf4ed1b`
  (launch verification) plus the observation that makes verification honest
  for GIO.
* Conflicts in 11 files including `main.cpp`, `SystemAppLauncher.{h,cpp}`,
  `dock_activation_outcome.py` and the fake-GIO source pins.

**Merge risk.** `main.cpp` is 7 029 lines against 9 366; the diff deletes
3 187 lines of it, and the whole fake-GIO pin set has to be recomputed in the
same change. **Close risk.** This is the only design in the queue for
"a launch is only reported when a process was seen", and it is the freshest
(303 behind, merge-base 9d1bdb65 from 2026-12-05). Recommended: keep open,
rebase onto the tip, and land it as a feature PR with its pins refreshed in
the same commit.

## The full queue

Every open non-draft PR, measured against the tip. `conf` = files a real merge
conflicts on; `behind` = commits the branch does not have.

| PR | Verdict | behind | conf | Evidence |
|---:|---|---:|---:|---|
| #752 | STALE - needs a decision | 1824 | 2 | 1824 commits behind; 2 merge conflicts; none of its 12 added files exist at trunk |
| #764 | STALE - needs a decision | 661 | 0 | 661 commits behind; merges clean; head CI red: Pin audit and pin-kind contract, foundation; none of its 40 added files exist at trunk |
| #819 | STALE - needs a decision | 1655 | 2 | 1655 commits behind; 2 merge conflicts; none of its 1 added files exist at trunk |
| #821 | STALE - needs a decision | 1655 | 74 | 1655 commits behind; 74 merge conflicts; 15/89 added files absent at trunk |
| #822 | STALE - needs a decision | 1655 | 2 | 1655 commits behind; 2 merge conflicts; 40/84 added files absent at trunk |
| #858 | STALE - needs a decision | 1344 | 7 | 1344 commits behind; 7 merge conflicts; 40/84 added files absent at trunk |
| #870 | STALE - needs a decision | 1208 | 2 | 1208 commits behind; 2 merge conflicts; none of its 3 added files exist at trunk |
| #871 | STALE - needs a decision | 1276 | 1 | 1276 commits behind; 1 merge conflicts; 1/4 added files absent at trunk |
| #872 | STALE - needs a decision | 1308 | 3 | 1308 commits behind; 3 merge conflicts; none of its 1 added files exist at trunk |
| #874 | STALE - needs a decision | 1236 | 2 | 1236 commits behind; 2 merge conflicts; none of its 1 added files exist at trunk |
| #876 | STALE - needs a decision | 1344 | 1 | 1344 commits behind; 1 merge conflicts; none of its 1 added files exist at trunk |
| #877 | STALE - needs a decision | 1352 | 1 | 1352 commits behind; 1 merge conflicts; none of its 1 added files exist at trunk |
| #881 | SUPERSEDED | 1227 | 2 | landed as `87e0f990`; trunk tests/test_classic_quick_controls_a11y.py:38-45 rejects the aggregation this PR adds (`test_row_does_not_aggregate_its_children`); trunk QuickControlsOverlay.qml has `stateReadOnly` (:46) which this branch's diff removes |
| #888 | STALE - needs a decision | 1335 | 4 | 1335 commits behind; 4 merge conflicts; none of its 12 added files exist at trunk |
| #896 | STALE - needs a decision | 660 | 0 | 660 commits behind; merges clean; head CI red: foundation; none of its 2 added files exist at trunk |
| #898 | STALE - needs a decision | 1239 | 1 | 1239 commits behind; 1 merge conflicts; none of its 1 added files exist at trunk |
| #900 | STALE - needs a decision | 1351 | 0 | 1351 commits behind; merges clean |
| #938 | STALE - needs a decision | 616 | 2 | 616 commits behind; 2 merge conflicts; none of its 1 added files exist at trunk |
| #947 | SUPERSEDED | 1120 | 8 | landed as `24127173`; all 7 files this PR adds exist at trunk; trunk tests/test_c100_slow_module_split.py carries the split |
| #948 | STALE - needs a decision | 610 | 0 | 610 commits behind; merges clean; head CI red: foundation; none of its 1 added files exist at trunk |
| #958 | STALE - needs a decision | 767 | 0 | 767 commits behind; merges clean; head CI red: foundation; none of its 3 added files exist at trunk |
| #962 | STALE - needs a decision | 1119 | 0 | 1119 commits behind; merges clean; none of its 1 added files exist at trunk |
| #963 | STALE - needs a decision | 1119 | 9 | 1119 commits behind; 9 merge conflicts; none of its 1 added files exist at trunk |
| #964 | STALE - needs a decision | 764 | 0 | 764 commits behind; merges clean; head CI red: foundation; none of its 1 added files exist at trunk |
| #967 | STALE - needs a decision | 1192 | 1 | 1192 commits behind; 1 merge conflicts; 1/2 added files absent at trunk |
| #968 | STALE - needs a decision | 1115 | 0 | 1115 commits behind; merges clean; none of its 1 added files exist at trunk |
| #969 | STALE - needs a decision | 1108 | 2 | 1108 commits behind; 2 merge conflicts; none of its 1 added files exist at trunk |
| #971 | STALE - needs a decision | 1203 | 1 | 1203 commits behind; 1 merge conflicts; none of its 1 added files exist at trunk |
| #972 | STALE - needs a decision | 1119 | 10 | 1119 commits behind; 10 merge conflicts; stacked on #963 (open); none of its 1 added files exist at trunk |
| #974 | STALE - needs a decision | 1040 | 1 | 1040 commits behind; 1 merge conflicts |
| #976 | STALE - needs a decision | 1192 | 1 | 1192 commits behind; 1 merge conflicts; stacked on #967 (open); 3/4 added files absent at trunk |
| #979 | STALE - needs a decision | 714 | 0 | 714 commits behind; merges clean; head CI red: foundation; none of its 2 added files exist at trunk |
| #981 | STALE - needs a decision | 1076 | 4 | 1076 commits behind; 4 merge conflicts; none of its 1 added files exist at trunk |
| #982 | SUPERSEDED | 975 | 2 | landed as `87e0f990`; trunk's test docstring says outright "Why this file is not #982"; same 606-line test + 32-line QML change as #881 |
| #983 | STALE - needs a decision | 1076 | 5 | 1076 commits behind; 5 merge conflicts; stacked on #981 (open); none of its 1 added files exist at trunk |
| #984 | STALE - needs a decision | 975 | 1 | 975 commits behind; 1 merge conflicts; none of its 1 added files exist at trunk |
| #985 | STALE - needs a decision | 704 | 0 | 704 commits behind; merges clean; head CI red: foundation; none of its 1 added files exist at trunk |
| #986 | STALE - needs a decision | 963 | 3 | 963 commits behind; 3 merge conflicts; none of its 1 added files exist at trunk |
| #988 | STALE - needs a decision | 699 | 0 | 699 commits behind; merges clean; head CI red: foundation; none of its 2 added files exist at trunk |
| #989 | STALE - needs a decision | 1001 | 0 | 1001 commits behind; merges clean; stacked on #979 (open); none of its 3 added files exist at trunk |
| #990 | STALE - needs a decision | 1001 | 0 | 1001 commits behind; merges clean; stacked on #979 (open); none of its 3 added files exist at trunk |
| #991 | STALE - needs a decision | 699 | 1 | 699 commits behind; 1 merge conflicts; none of its 1 added files exist at trunk |
| #992 | SUPERSEDED | 699 | 3 | landed as `fb350ea9`; trunk Main.qml:532 `quickControlsAffordance` and a 343-line tests/test_c100_quick_controls_affordance.py (branch: 218) |
| #994 | STALE - needs a decision | 1001 | 0 | 1001 commits behind; merges clean; stacked on #979 (open); none of its 2 added files exist at trunk |
| #997 | SUPERSEDED | 890 | 2 | landed as `7cfd17de`; trunk main.cpp:3545 `kOwnerIconMaxBytes`, :3547 `readBoundedOwnerIcon`, :3579 " exceeds the 4000000-byte limit: " - the read is already bounded by bytes, and the refusals are split further than this PR's version |
| #999 | STALE - needs a decision | 963 | 3 | 963 commits behind; 3 merge conflicts; stacked on #986 (open); none of its 3 added files exist at trunk |
| #1002 | STALE - needs a decision | 819 | 1 | 819 commits behind; 1 merge conflicts; 1/2 added files absent at trunk |
| #1003 | STALE - needs a decision | 819 | 1 | 819 commits behind; 1 merge conflicts; none of its 1 added files exist at trunk |
| #1004 | STALE - needs a decision | 819 | 1 | 819 commits behind; 1 merge conflicts; none of its 1 added files exist at trunk |
| #1005 | STALE - needs a decision | 767 | 2 | 767 commits behind; 2 merge conflicts; none of its 1 added files exist at trunk |
| #1007 | STALE - needs a decision | 1119 | 11 | 1119 commits behind; 11 merge conflicts; stacked on #972 (open); none of its 1 added files exist at trunk |
| #1009 | STALE - needs a decision | 764 | 4 | 764 commits behind; 4 merge conflicts; 2/4 added files absent at trunk |
| #1010 | STALE - needs a decision | 761 | 0 | 761 commits behind; merges clean; head CI red: Pin audit and pin-kind contract, foundation; none of its 1 added files exist at trunk |
| #1013 | STALE - needs a decision | 766 | 1 | 766 commits behind; 1 merge conflicts |
| #1023 | CONTAINED | 724 | 0 | head `e9d88453` is an ancestor of trunk: 0 unique commits, `rev-list --count trunk ^branch` = 724 |
| #1025 | STALE - needs a decision | 727 | 0 | 727 commits behind; merges clean; head CI red: foundation; stacked on #979 (open); none of its 3 added files exist at trunk |
| #1027 | STALE - needs a decision | 744 | 0 | 744 commits behind; merges clean; none of its 2 added files exist at trunk |
| #1031 | CONTAINED | 724 | 0 | head `2ce072d4` is an ancestor of trunk: 0 unique commits, `rev-list --count trunk ^branch` = 724 |
| #1032 | STALE - needs a decision | 744 | 0 | 744 commits behind; merges clean; stacked on #1027 (open); none of its 3 added files exist at trunk |
| #1033 | CONTAINED | 723 | 0 | head `984192eb` is an ancestor of trunk: 0 unique commits, `rev-list --count trunk ^branch` = 723 |
| #1034 | STALE - needs a decision | 704 | 1 | 704 commits behind; 1 merge conflicts; 1/2 added files absent at trunk |
| #1035 | STALE - needs a decision | 300 | 2 | 300 commits behind; 2 merge conflicts; none of its 2 added files exist at trunk |
| #1036 | STALE - needs a decision | 704 | 0 | 704 commits behind; merges clean; head CI red: foundation; none of its 1 added files exist at trunk |
| #1039 | CONTAINED | 722 | 0 | head `39cf7e35` is an ancestor of trunk: 0 unique commits, `rev-list --count trunk ^branch` = 722 |
| #1042 | STALE - needs a decision | 550 | 6 | 550 commits behind; 6 merge conflicts; none of its 1 added files exist at trunk |
| #1044 | STALE - needs a decision | 616 | 6 | 616 behind, 6 conflicts; its premise gate `tests/test_c100_cross_panel_sentences.py` (#1036) never landed; decision 3 re-introduces the row-aggregation model trunk's a11y gate rejects |
| #1045 | STALE - needs a decision | 722 | 1 | 722 commits behind; 1 merge conflicts; stacked on #1039 (open); none of its 1 added files exist at trunk |
| #1046 | STALE - needs a decision | 703 | 1 | 703 commits behind; 1 merge conflicts; none of its 1 added files exist at trunk |
| #1054 | STALE - needs a decision | 699 | 2 | 699 commits behind; 2 merge conflicts; stacked on #1035 (open); none of its 4 added files exist at trunk |
| #1055 | STALE - needs a decision | 662 | 1 | 662 behind, conflicts in the only file it touches; its measurements were taken at `df390347` and two of them are now false (see rows below) |
| #1057 | STALE - needs a decision | 698 | 0 | 698 commits behind; merges clean; head CI red: foundation |
| #1062 | STALE - needs a decision | 698 | 0 | 698 commits behind; merges clean; none of its 1 added files exist at trunk |
| #1065 | STALE - needs a decision | 819 | 1 | 819 commits behind; 1 merge conflicts; stacked on #1003 (open); none of its 2 added files exist at trunk |
| #1066 | STALE - needs a decision | 764 | 5 | 764 commits behind; 5 merge conflicts; stacked on #1009 (open); 4/7 added files absent at trunk |
| #1070 | STALE - premise superseded, value remains | 699 | 2 | stacked on #1035 (open, unlanded); trunk's `readBounded` never returns a truncated prefix (main.cpp:4914-4927 refuses `file-too-large`), so the defect it describes cannot occur at trunk |
| #1081 | STALE - needs a decision | 660 | 2 | 660 commits behind; 2 merge conflicts; none of its 2 added files exist at trunk |
| #1083 | STALE - needs a decision | 659 | 1 | 659 commits behind; 1 merge conflicts; none of its 1 added files exist at trunk |
| #1084 | STALE - needs a decision | 660 | 1 | 660 commits behind; 1 merge conflicts; none of its 1 added files exist at trunk |
| #1089 | STALE - needs a decision | 723 | 3 | 723 commits behind; 3 merge conflicts; stacked on #1033 (open); none of its 1 added files exist at trunk |
| #1096 | STALE - needs a decision | 493 | 2 | stacked on #1086 and #1087, neither landed; it deletes `tools/kinoite/validate_evidence.py` (still 352 lines at trunk) and 35 lines of `lacos_app_isolation/run_contract_checks.py`; body's "Commit tested: 9583cca5" is not the head |
| #1100 | STALE - needs a decision | 660 | 0 | 660 commits behind; merges clean; head CI red: foundation; none of its 1 added files exist at trunk |
| #1101 | STALE - needs a decision | 622 | 2 | 622 commits behind; 2 merge conflicts; 5/10 added files absent at trunk |
| #1110 | STALE - needs a decision | 54 | 2 | 54 commits behind; 2 merge conflicts; none of its 7 added files exist at trunk |
| #1120 | STALE - needs a decision | 657 | 1 | 657 commits behind; 1 merge conflicts |
| #1137 | STALE - needs a decision | 303 | 11 | 303 behind, 11 conflicts, 6 new files none of which exist at trunk; its foundation commit 7bf4ed1b is not in trunk |
| #1160 | STALE - needs a decision | 99 | 4 | 99 commits behind; 4 merge conflicts; none of its 4 added files exist at trunk |

## What this means

* The queue is not a backlog of near-miss work; it is a snapshot of a tree
  from 300-1 824 commits ago. Every PR's diff against the tip is dominated by
  other people's newer work, which is why 60 of the 86 merge conflicts outright.
* The dangerous class is the one that touches `main.cpp` (`#1044`, `#1070`,
  `#1137`, `#1042`, `#938`, `#874`, `#984`, `#872`): their branch copy of the
  file is 2 337-3 876 lines shorter than trunk's 9 366 (`#1137` 7 029,
  `#938` 5 870, `#874` 5 745, `#1070` 5 533, `#1042` 5 508, `#1044` 5 490), so
  resolving a conflict toward the branch silently deletes landed work. No one
  should resolve these by "take theirs".
* Stacked chains are the reason so many look unlandable: `#979 -> #989/#990/#994/#1025`,
  `#986 -> #999`, `#1009 -> #1066`, `#972 -> #1007`, `#1035 -> #1054/#1070`,
  `#963 -> #972 -> #1007`. Closable only from the top down.
* Only nine PRs could be closed on evidence. The other 77 stay open for the
  owner to decide: closing them is cheap and loses little (their work is
  either superseded or re-derivable), but "loses little" is a judgement about
  intent, not a fact about the tree, so it is not mine to make.

## Comments posted

One comment per open non-draft PR (86), each with its own measured numbers
under rule 3. Nine of them also state the proof and the trunk commit, and those
nine were closed; the other 77 say in terms that they are **not** closed and
that closing them is an owner decision.

#1160 (created 2026-12-06, base trunk) is today's train, not the old queue. It
was measured with the rest for completeness and its comment says so; it carries
no verdict.

The 241 draft PRs are out of scope: a draft cannot land, and most of them target
bases that no longer exist (`feat/classic-qt-port-buildable-20261121`,
`integration/canopy-classic-20261123`).
