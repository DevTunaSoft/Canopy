# Draft revival: three verdicts and one rebase at `6a1a957f`

Date: 2026-12-06. Subject: the 21 drafts that `docs/evidence/draft-pr-triage-20261206.md`
classified as "unique content that still merges cleanly" (group C). That document
measured them at `2793fc7f`. This pass measured them twice: first at `0cea58ff`,
then again at `6a1a957f` when #1183 landed thirteen minutes later. The second pass
changed no conflict and no ancestry verdict, but it did move the budget by 31 lines
— enough to flip the cheapest draft from "fits with 19 lines to spare" to "12 lines
over". Both tips are recorded below; every number is the `6a1a957f` one unless it
says otherwise.

Measured in a throwaway worktree at
`C:/Users/X1/Projects/Canopy-worktrees/draft-revival-20261206`. No product code,
no `.github/`, no pin file and no `DockTile.qml` was edited on any branch this
document created. Nothing was merged, no lander or `.landN.lock` was used and no
VM was touched.

Trunk: `6a1a957f71ea8d9100b15fa271c0e17091350cdd`
(`integration/canopy-plasma6-20261127`).

## Method

```
gh pr view <n> --json headRefName,headRefOid,isDraft      # 21 heads, once
git merge-base --is-ancestor origin/<branch> 6a1a957f     # contained?
git rev-list --count 6a1a957f ^origin/<branch>            # behind
git merge-tree --write-tree --name-only 6a1a957f origin/<branch>
git cat-file -e 6a1a957f:<path>                           # added file already there?
```

Budget is the repository's own gate, not a line counter:
`tests/test_c100_suite_duration_budget.py` was imported and `module_cost()` was
applied to exactly the test modules whose blob differs between trunk and the
`merge-tree` union of each draft, added to trunk's measured total. Trunk measures
**95,864 code lines / 10,524 test methods** against a 95,884 / 10,630 ceiling —
**20 code lines and 106 methods of slack**, not the "few hundred" this task
assumed. At `0cea58ff` the same measurement was 95,833 / 10,521, i.e. 51 lines of
slack; #1183 spent 31 of them. Per-draft numbers below are deltas against the
`6a1a957f` total.

Pins were checked structurally: for each draft that re-pins
`prototype/classic/DockTile.qml`, the merged tree's own blob was compared with
the value the merged test asserts (`git rev-parse <tree>:<path>` against the
constant in the merged `tests/test_classic_dock_frozen.py`).

## Summary

| Class | Count | Outcome |
|---|---:|---|
| Re-measured at `0cea58ff`, re-checked at `6a1a957f` | 21 | 0 conflict or ancestry reclassifications |
| Reclassified on budget alone | 1 | #671 moved from 19 lines under to 12 over |
| Picked and verdicted | 3 | #671, #672, #676 |
| Rebased and tested | 1 | #676 -> `proof/676-qt-smoke-rebase-20261206` |
| Declined, with a reason each | 18 | none became contained; all still clean-merge |

The important re-derivation result: **the class did not shrink on mergeability**.
All 21 still merge with zero conflicts at `6a1a957f` and none is an ancestor of
trunk, so the decision about each is a cost decision, not a conflict decision. What
did shrink is the room they would land in: at 20 lines of slack, none of the six
drafts that change code fits, and only the five that add no test lines at all
(#133, #134, #778, #781, #796) are budget-free.

## Verdict 1 - #671: dock tooltip on keyboard focus (PE-037)

**What it does.** One line of QML: `prototype/classic/DockTile.qml:31`
`ToolTip.visible: hovered` becomes `ToolTip.visible: tile.hovered || tile.activeFocus`,
so the dock tile's tooltip appears when the tile has keyboard focus, not only on
pointer hover. The rest of the PR is the pin repair that the frozen-dock guard
legitimately requires (3 test files) plus a 76-line text-level regression gate.

**Does trunk already do it?** No. Trunk still carries the hover-only binding at
`prototype/classic/DockTile.qml:31`, and the two places that already show the
focus-aware pattern are elsewhere: `Main.qml:168` (`tuxMark.hovered || tuxMark.activeFocus`)
and `Main.qml:548` (`hovered || activeFocus`). What trunk *does* have is the
model of the intended contract, not the binding:
`canopy_features/accessibility/tooltip_focus_contract.py:19` declares
`INTENDED_QML_BINDING = "ToolTip.visible: hovered || activeFocus"`, `:22` records
`("DockTile.qml", "ToolTip.visible: hovered")` as the modelled status quo, and
`:12` says "Changing the QML bindings to INTENDED_QML_BINDING is a separate
integration task." This PR is that task, for the dock site.

**What merging would cost.**

- files: 5 (1 QML line, 3 pin files, 1 new test module);
- lines: 90 added, 9 removed, of which the QML change is 2 lines;
- pins: 3 sites move together — `DOCK_TILE_GIT_BLOB_SHA1` `07dbf4f4` -> `856d5da7`
  in `tests/test_classic_dock_frozen.py`, the same blob literal in
  `tests/test_classic_window_activation_host.py`, and the hover-only needle in
  `tests/test_classic_dock_interaction.py`;
- budget: **+3 methods / +32 code lines** — 12 over the 20-line slack at
  `6a1a957f`, and 19 under it at `0cea58ff`. Cheapest draft in the class by an
  order of magnitude: the next smallest code change (#669) is 39 over;
- pin consistency at this tip: the merged tree's `DockTile.qml` blob *is*
  `856d5da7f1ae6c18fd9884b17b716d4faf80ad32`, exactly what the merged test
  asserts, because trunk's tile is still the `07dbf4f4` blob both branches were
  cut from. The re-pin is therefore correct at `6a1a957f`, not merely clean.

Verdict: **worth taking, cheapest true fix in the queue** — one binding, no visual
line, and only 12 test lines to find. It is in `PROTECTED_FILES` and the
frozen-dock docstring says an intentional dock change needs explicit approval, so
it is an owner call.

## Verdict 2 - #672: real dock arrow-key focus movement (PE-035)

**What it does.** Makes dock tiles part of the keyboard traversal
(`activeFocusOnTab: true`) and gives them `Left`/`Right`/`Home`/`End` handlers
that move real `activeFocus` between the `canopyDockTile` siblings, plus a 293-line
regression module.

**Does trunk already do it?** No, and trunk is asserting that it does.
`prototype/classic/DockTile.qml` contains no `Keys.` handler at all (0 matches in
the file) and no `activeFocusOnTab`, while
`tools/qa/classic_keyboard_accessibility_gate.py:109-112` declares the step
`("dock_arrow_next", "Right", {"focus": "canopyDockTile", "accessible_name": "Browser preview", ...})`
— i.e. the gate claims `Right` lands focus on the next tile. The audit doc
describes the tile as a tab stop with a focus ring and notes the dock block
declares no `activeFocusOnTab: false` (`docs/CLASSIC_DOCK_PANEL_A11Y_AUDIT.md:37-39`).
No workflow runs that gate (`grep` over `.github/workflows/` finds no reference),
so the claim is unexercised rather than green: at this tip the QML cannot satisfy
the step the gate names.

**What merging would cost.**

- files: 4 (`DockTile.qml` +49 lines, 2 pin files, 1 new 293-line test);
- pins: 2 sites (`07dbf4f4` -> `67ce71fb`, and the same literal in the window
  activation test). Both are self-consistent at `6a1a957f` for the same reason as
  #671: trunk's blob is still the shared base;
- budget: **+5 methods / +113 code lines** — 93 over;
- interaction: `#671` and `#672` **conflict with each other**. Each merges
  cleanly alone; chaining them makes `tests/test_classic_dock_frozen.py` and
  `tests/test_classic_window_activation_host.py` conflict, because both re-pin the
  same tile blob to a different value. They are two halves of one capability
  (focus movement without the tooltip binding leaves keyboard users without the
  tooltip; the tooltip binding without focus movement is dead), so they have to
  be one patch with one re-pin, not two landings.

Verdict: **worth having, but only as the #671 + #672 patch**: one QML commit,
one re-pin, and the 293-line text gate folded down to a handful of lines. Landing
either alone is a partial claim; landing both separately conflicts.

## Verdict 3 - #676: event-driven Qt smoke startup with bounded cleanup (PE-018 + PE-051)

**What it does.** `tools/qt_smoke.py` stops blind-waiting: instead of
`time.sleep(5)` then a single `poll()`, it waits for the `CANOPY_CLASSIC_WINDOW_READY`
marker on stderr (12 s deadline, 0.05 s poll, 256 KiB cap), fails the moment the
helper exits, keeps the same 5 s launch-relative liveness window for a healthy
helper, and reaps the child on every failure path. It supersedes #669, which is
the same change without the cleanup half.

**Does trunk already do it?** No. `tools/qt_smoke.py:34` is `time.sleep(5)` and
`:52` prints "remained alive for 5 seconds" after that fixed wait, so an early
exit is noticed only after the full sleep. There is no readiness-driven path and
no `cleanup_process` in trunk's copy.

**What merging would cost.**

- files: 3 (`tools/qt_smoke.py` +159/-15, two new test modules, 279 lines);
- pins: none — no QML, C++, asset, workflow or visual file is touched;
- budget: **+13 methods / +196 code lines** — 176 over;
- duplicate: #669 adds the same tool change and the same
  `tests/test_pe018_qt_smoke_event_driven.py` path; merging both is an add/add
  conflict on that module, so at most one can land. #676 contains #669's work.

Verdict: **worth having, and it is the one this document rebased.** The tool
change is free against the budget (only `tests/` is measured); the price is
entirely in the 279 lines of new tests.

## The rebase: #676 onto `6a1a957f`

Branch: `proof/676-qt-smoke-rebase-20261206`
Head: `6ded4307ed84f500b38cb5c1985db8673ad23bbe` (one commit, rebased from
`b6a63c0f49ac76fc6159e10c45e25dd2f06467f9`)

```
git switch -c proof/676-qt-smoke-rebase-20261206 0cea58ff
git rebase --onto 6a1a957f 0cea58ff          # second pass, after #1183
```

No conflict, and not merely "no conflict": the rebased tree is
`b4edbf7008c919e94e09cdb53c9e71f3a1cee45e`, byte-identical to
`git merge-tree --write-tree 6a1a957f origin/fix/qtsmoke-event-wait`. The branch
is exactly the union `merge-tree` predicted, which is why the numbers below are
the numbers a merge would see.

### Test result

| Module | Tests | Result |
|---|---:|---|
| `tests.test_pe018_qt_smoke_event_driven` | 5 | OK |
| `tests.test_pe051_qt_smoke_cleanup` | 8 | OK |
| `tests.test_qml_diagnostics` | 3 | OK |
| `tests.test_c100_tools_smoke` | 25 | OK |
| `tests.test_mint_classic_qt_smoke` | 36 | OK, 36 skipped (no compiled binary on this host) |
| `tests.test_mint_smoke_direct_invocation` | 3 | OK |
| `tests.test_mint_smoke_type_guard` | 4 | OK |
| `tests.test_c100_suite_duration_budget` | 16 | **FAILED (1)** |

Its own 13 tests pass in 0.63 s and the five neighbouring Qt-smoke modules pass
(71 tests, 36 skipped). The suite gate fails exactly as the delta predicts:

```
code lines: 96060 > budget 95884 (over by 176)
test methods: 10537 <= 10630 (ok)
```

So the rebase is *correct* and the branch is *unlandable as-is*: it needs 176
lines of test removed (or a budget decision this document does not make). That is
the honest answer to "what would merging cost" — the code is right, the size is
over.

### One defect the rebase surfaced

The new pump (`tools/qt_smoke.py:60-76`) uses `selectors.DefaultSelector()` on the
child's stderr pipe. That is a POSIX idiom: on this Windows host the default pump
raises `OSError: [WinError 10093] ... WSAStartup` the first time it waits, while
trunk's path (`sleep` + `communicate`) has no such call. The helper's docstring
already scopes it to Xvfb, so this is not a regression for CI, but **none of the
13 tests exercises the production pump**: all nine `observe_startup(` call sites
pass an explicit `pump=` argument (`tests/test_pe018_qt_smoke_event_driven.py:55,70,81,89`,
`tests/test_pe051_qt_smoke_cleanup.py:75,94,104,113,165`), so the only code path
that runs in CI is the only one with no test. A revival should add one test that
calls `observe_startup` without a pump, on the platform CI runs.

Not run, and not claimed: the compiled Qt smoke under Xvfb, any Mint guest, the
full suite, and any native rebuild.

## The other eighteen

Re-checked the same way, all eighteen still merge with zero conflicts at
`6a1a957f` and none is an ancestor of trunk. The sentence the assignment proposed
— "the remaining eighteen were re-checked and none became clean-merge at this
tip" — would have been false: **all eighteen are still clean-merge**, and the
reasons they lose are cost and redundancy, not conflict. The check was run on all
21 rather than a sample of six: for every one, `git merge-tree --write-tree`
exited 0 and named zero conflicted paths, and `git merge-base --is-ancestor`
failed against trunk.

| PR | behind | conflicts | budget | why it loses |
|---:|---:|---:|---:|---|
| #133 | 2814 | 0 | +0 / +0 | Status ledger dated 2026-11-21 that still reports "Compiled Qt prototype \| DRAFT / NOT INTEGRATED" (`CANOPY_PROJECT_STATE.md:19`); `prototype/classic/` is at trunk, so it lands already false. |
| #134 | 2814 | 0 | +0 / +0 | Operator runbook that depends on #133 ("once #133 merges", `docs/CONTINUOUS_AGENT_WINDOWS.md:9`) and describes a Claude Code/PowerShell worker setup superseded by Rev3 and `docs/AGENTS_WORKFORCE.md`. |
| #153 | 2814 | 0 | +21 / +424 | New shell-host fault module on top of coverage that already exists (28 tests in `test_shell_host.py`, 50 in `test_c100_shell_host_lifecycle.py`, 3 in `test_pe030_shell_host_recovery_release.py`); 404 over. |
| #154 | 2814 | 0 | +66 / +489 | 66-test registry negative-control module against `test_shell_pack_registry.py` (21), `test_registry_scan_root_fail_closed.py` and `test_c100_registry_symlink_ancestor.py`; 469 over. |
| #155 | 2814 | 0 | +34 / +207 | New offline manifest validator; genuinely absent from trunk (`tools/check_screenshot.py` only checks PNG dimensions/CRC), but it is another standalone validator, which `AGENTS.md:16` asks to stop adding while integration is incomplete; 187 over. |
| #156 | 2803 | 0 | +18 / +173 | Runtime matrix harness overlapping `tools/qa/capture_classic_acceptance.sh`, the keyboard gate and `tools/qt_smoke.py`; 153 over. |
| #157 | 2803 | 0 | +40 / +377 | 1,222-line Mint guest runner duplicating `tools/mint_classic_qt_smoke.py` and `tools/mint_guest_preflight.py`; needs a VM; 357 over. |
| #176 | 2796 | 0 | +15 / +99 | Thin distro classifier over `tools/mint_guest_preflight.parse_release`; unwired offline helper; 79 over. |
| #177 | 2796 | 0 | +18 / +181 | SSH command builder with no caller in the tree; 161 over. |
| #180 | 2796 | 0 | +13 / +99 | X11/Wayland probe for the Mint guest; unwired; 79 over. |
| #181 | 2796 | 0 | +18 / +121 | CMake/Ninja/Qt probe normalizer overlapping `canopy_features/mint/dependency_probe.py`; 101 over. |
| #182 | 2796 | 0 | +15 / +99 | Log classifier that reuses `tools.qt_smoke.qml_diagnostics`; the classification only matters where the smoke run already reports it; 79 over. |
| #669 | 1991 | 0 | +5 / +59 | Superseded by #676 (same tool change, same test path, add/add conflict). If the owner wants the minimum slice instead, this is it: 39 over. |
| #778 | 1861 | 0 | +0 / +0 | Owner-gated artwork derivative set; superseded by #793. |
| #781 | 1861 | 0 | +0 / +0 | Owner-gated visual evidence; **is an ancestor of #787**, so #787 already contains it. |
| #787 | 1861 | 0 | +3 / +85 | Documentation/pin repair of #781's evidence set; owner-gated visual bytes; 65 over. |
| #793 | 1834 | 0 | +6 / +77 | Successor to #778; owner-gated artwork; 57 over. |
| #796 | 1834 | 0 | +0 / +0 | Successor to #781's captures; owner-gated visual bytes; 23 image/log files. |

## What this means

* Reviving this class is not a mergeability problem — it is a size problem. At 20
  lines of slack, none of the six drafts that change code fits, and the closest
  (#671) is still 12 over. The cheapest real revival is a *cut down* version of a
  branch, not a rebase of it as it stands.
* The budget is moving faster than the queue: #1183 landed between the two
  measurement passes and spent 31 of the 51 available lines. Any revival plan for
  this class has to be measured against the tip it will actually land on.
* The single most valuable item is also the smallest: the dock cannot be operated
  from the keyboard at this tip, and the repository's own keyboard gate claims
  that it can (`classic_keyboard_accessibility_gate.py:109-112`). That claim
  should be fixed or withdrawn whether or not #672 is taken.
* #671 and #672 are one patch. Verified by `merge-tree` chaining, not by reading:
  they conflict on the two re-pin files, and either alone is a half-fix.
* The one rebase that was done is clean and green on its own tests and fails only
  the budget gate, by 176 lines. The branch is offered as-is for the owner to take
  or drop; no PR was opened for it.

## Limits

* The budget delta is measured over the `merge-tree` union, not over a real merge
  commit, and only for the test modules whose blobs differ; modules that a merge
  would auto-merge identically contribute nothing either way.
* Two tips are recorded because trunk moved during the work (`0cea58ff` ->
  `6a1a957f`). Only `6a1a957f` numbers are quoted for decisions; the `0cea58ff`
  ones are kept where they show the budget moving under the class.
* Pin consistency is checked structurally (merged blob vs merged constant). The
  two dock tests were not executed here, because the change is in `DockTile.qml`,
  which this assignment bars; only #676's tests were run.
* Nothing here is a merge decision. No draft was closed, reopened, approved or
  merged, and no pin, workflow or protected file was modified.
