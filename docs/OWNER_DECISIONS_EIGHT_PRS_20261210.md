# Eight open PRs — one decision each

**Baseline:** `dc536bfa` — trunk `integration/canopy-plasma6-20261127`, 2026-12-10.
Every number below was measured against that commit; this file changes no code. No PR was merged, closed or
edited to produce this page, and #151 (named hold) was not read or touched.

All eight target `main`, which is **3,649 commits behind** trunk and exists only as
the public GitHub default branch. That is why every one of them still reports
"mergeable": mergeability is computed against a branch that stopped 3,649 commits
ago. None of them can land as written.

**How the evidence was produced.** Scope from `git diff trunk...head`. Conflict
sets from `git merge-tree --write-tree trunk <head>` — a real three-way merge, not
GitHub's stale-base guess. For each added path the PR blob was compared with
trunk's blob, and each added line was looked for verbatim in trunk's copy of the
same file. "At trunk" means a byte-identical blob at the same path, or ≥80 % of the
added lines already present; the trunk commit is named where that claim carries the
decision.

**Hit rate, stated up front.** One of the eight (#100) is provably superseded. The
other seven are not, on this evidence — which is why this page asks for seven
decisions instead of proposing seven closures. The prior audit's reason for leaving
them open (a draft can be the only copy of somebody's work) still holds for all
seven.

## The page

| PR | Scope, and what trunk already has | If it landed today | Recommendation — pick A or B |
|---|---|---|---|
| **#24** | 16 files, +714/−2: 6 docs, 3 agent-instruction files, 2 tools, 2 tests, 1 CI workflow, 1 static HTML mock. No product source.<br>**At trunk:** 0/16 — 13 paths absent; `AGENTS.md`, `README.md`, `docs/ARCHITECTURE.md` exist but trunk has rewritten them. | 3 conflicts. Trunk's 104-line `AGENTS.md` (pins the Rev3 directive `1fba4b1e…`, holds #151/#278/#279) is replaced by a 30-line generic contract; `CLAUDE.md` and `.github/copilot-instructions.md` become two more instruction sources; `verify.yml` runs parallel to `foundation.yml`; `docs/ARCHITECTURE.md` says "No runnable Linux desktop shell has been verified" and calls Plasma "a candidate, not a finalized mandate". | **A** keep the idea, not the branch: port `docs/DESIGN_SYSTEM.md` alone — trunk has no design-vocabulary doc, only `docs/QUALITY.md` — and drop the mock, both extra instruction files, `verify.yml` and `ARCHITECTURE.md`.<br>**B** rebase all 16 files.<br>**→ A.** `PERFORMANCE.md` must not come along: its ≤1 GiB idle target is five times the ≤200 MiB incremental budget in `CANOPY_HERMES_AUTHORITY.md`. |
| **#100** | 53 files, +4,819/−0: 22 prototype files, 15 tests, 9 tools, 1 workflow, 6 docs.<br>**At trunk:** 18 paths byte-identical; 34 of the 40 paths that exist at trunk have ≥80 % of their added lines already there. Proven below. | 22 conflicts. Its `prototype/classic/main.cpp` is 675 lines against trunk's 12,148; taking that side deletes 11,473 lines of landed work. | **A** close as superseded; branch and comments kept, nothing force-deleted.<br>**B** keep it open for the 13 paths that do not exist at trunk (5 docs, 6 tests, 2 tools) and let me extract them as a docs/tests-only PR.<br>**→ A**, but B is a real option: it is the only place the old visual-acceptance prose survives. |
| **#118** | 4 files, +347/−0: one tool, one test, one doc, 7 README lines.<br>**At trunk:** 0/4. The job is done by four other tools (next section). | 1 conflict, README only. Its input contract is Mint Qt smoke reports; the Mint instructions are in `docs/archive/DO_NOT_USE_HISTORICAL_ONLY/`, and `DEVELOPMENT_STATUS.md` records Mint as no longer a target. | **A** do not rebase the viewer; add its two provenance checks (declared source SHA + measured binary SHA-256) to `tools/qa/visual_gate.py`, which compares two PNGs today with no provenance at all.<br>**B** rebase the whole viewer against Plasma captures.<br>**→ A.** The gallery half reproduces what `docs/evidence/VISUAL_SIGNOFF_20261204/` already stores. |
| **#133** | 1 file, +56/−0: a root-level project-state ledger.<br>**At trunk:** 0/1 — the file never existed. | Clean merge, no conflicts. It would be the fourth status document beside `DEVELOPMENT_STATUS.md`, `NEXT_TASKS.md` and `docs/EXECUTION_HANDOFF_AND_TASK_QUEUE.md`, whose first line reads "do not create competing task lists". Every row is a 2026-11-21 fact: #132 as the blocker, "no working desktop shell", the #119–#124 stack. | **A** port the only part with a shelf life — the session-handoff template — into `DEVELOPMENT_STATUS.md`, and leave `CANOPY_PROJECT_STATE.md` uncreated.<br>**B** rebase the ledger and make it the single status doc, replacing the other three in the same PR.<br>**→ A.** B is legitimate but costs twice: all 56 lines need today's SHAs, and trunk's three docs are themselves stale, so consolidating them is a separate job. |
| **#134** | 1 file, +46/−0: a Windows / Claude-Code operator runbook.<br>**At trunk:** 0/1. Policy ground is held by `CANOPY_HERMES_AUTHORITY.md` (204 lines) and `docs/AGENTS_WORKFORCE.md` (37 lines). | Clean merge, no conflicts. The PowerShell session runs `git switch main` — the dead branch — and its dependency on #133 and #132 is stale. Its own text says "Not yet implemented". | **A** no unattended Windows worker is planned: keep the 9-point supervisor requirement list as a section in `docs/AGENTS_WORKFORCE.md` and drop the session script.<br>**B** one is planned: the runbook is worth correcting, and should then be written fresh against the Plasma 6 trunk rather than rebased.<br>**→ A**, unless you actually intend to run a Windows worker — the one question here that is a fact about your plans, not about the repo. |
| **#208** | 1 file, +14/−0: an `AGENTS.md` section freezing approved visuals.<br>**At trunk:** 0/1 — the slot exists, the rule in it is different. | 1 conflict, `AGENTS.md`. It replaces §"Visual ownership and acceptance" — which lets agents refine optical alignment, spacing, typography and states without per-change approval while gating identity changes — with an absolute freeze on geometry, spacing, scale, colour and assets. | **A** keep today's rule.<br>**B** adopt the absolute freeze.<br>**→ A**, because the hard floor already exists in code and does not depend on prose: `tools/protected_asset_guard.py` pins the eight icons, both wallpaper copies and the dock/theme QML by literal SHA-256 and fails closed on extra files, and `tools/check_visual_lock.py` refuses to pass without an owner baseline. B's real cost is that every optical fix becomes a queue item — a control decision only you can make. |
| **#636** | 5 files, +50/−13, all docs: README rewrite plus 4 shared edits.<br>**At trunk:** 0/5 — trunk's copies of all five have moved on. | 5 conflicts, applies cleanly nowhere. Its README keeps all 9 runnable developer commands, but points at `integration/canopy-classic-20261123` and at four docs that now live under `docs/archive/DO_NOT_USE_HISTORICAL_ONLY/`. | **A** keep #636 as the rewrite, but as an **addition** to trunk's README (a "what we are building toward" section), not a replacement, with two fixes: the branch link, and deleting the four links that now point into the archive.<br>**B** keep #797 instead.<br>**→ A**, on the diff evidence in the next section. |
| **#797** | 5 files, +19/−85, all docs. The same four non-README files as #636, byte-identical; only the README differs.<br>**At trunk:** 0/5. | 5 conflicts. Its body says "README only" but it changes four more files. Its README deletes 124 of trunk's 126 non-blank lines, including every build, test and packaging command. | **A** fold the one thing #797 has that #636 lacks — the sentence naming Plasma 6 / KWin / Qt 6 / KF6 as the target — into #636, then let #797 go.<br>**B** keep #797 and re-add the command blocks it deletes.<br>**→ A.** B means re-writing most of what the PR removes. |

## The one provable supersession: #100

#100's stated purpose is to "stage the Qt/C++ prototype source and its original CI,
tests and explanatory historical docs directly on current main". Trunk already
carries that material, and it arrived by another route.

`997675ec` — *Merge pull request #1185 from DevTunaSoft/spike/rust-launch-cmake-optin-20261206*, 2026-12-06 — is the trunk commit that added all 18 paths below, and the blobs there are the same objects as at #100's head `e161754f`:

```
prototype/classic/assets/approved/manifest.json       prototype/classic/assets/icons/terminal.svg
prototype/classic/assets/brand/penguin-launcher.svg   prototype/classic/assets/icons/trash.svg
prototype/classic/assets/icons/browser.svg            prototype/classic/assets/ui/folder-blue.svg
prototype/classic/assets/icons/files.svg              prototype/classic/assets/wallpapers/blue-current.svg
prototype/classic/assets/icons/photos.svg             tests/test_approved_art.py
prototype/classic/assets/icons/settings.svg           tests/test_approved_manifest_contract.py
                                                      tests/test_icon_set.py
                                                      tests/test_original_art.py
                                                      tools/check_art_asset.py
                                                      tools/check_icon_set.py
                                                      tools/install_approved_art_zip.py
                                                      tools/prepare_approved_art.py
```

The remaining 22 prototype paths exist at trunk as later revisions of the same
files, and the line check says the branch's text is already inside them: `main.cpp`
647/666 added lines verbatim (97 %), `RoundedDockIconProvider.cpp` 113/118,
`PreviewWindow.qml` 331/356, `DockTile.qml` 72/76, `CMakeLists.txt` 22/24,
`prototype/classic/README.md` 134/146. #100 is therefore not a proposal trunk has
never seen; it is an earlier snapshot of a tree trunk already has, approved art
included byte for byte.

What does **not** exist at trunk: five docs (`CLASSIC_CANONICAL_ARTWORK.md`,
`CLASSIC_VISUAL_REBUILD.md`, `MINT_VM_ACCEPTANCE.md`, `PREMIUM_DESIGN_DIRECTION.md`,
`VISUAL_ACCEPTANCE.md`), six tests and two tools that reference the Mint capture
path, and a `VISUAL_REFERENCE_PROVENANCE.md` that trunk has since rewritten. That is
all B in the table would preserve, and it is why this is a recommendation rather
than an action.

## Why #118 is not a second close

Four tools at trunk already do most of this job, and none of them exists on `main`:
`tools/qa/visual_gate.py` (compares two PNGs, refuses rather than rescaling),
`tools/qa/visual_regression.py` (64-column grid, recorded thresholds),
`tools/check_visual_lock.py` (byte-exact manifest, fails closed, never writes) and
`tools/check_visual_region_identity.py`, with signoff evidence in
`docs/evidence/VISUAL_SIGNOFF_20261204/`. #118's unique contribution is not the
comparison — it is binding a review to a *declared source SHA and a measured binary
SHA-256*, which `visual_gate.py` does not do. That is the part worth moving; the
Mint report parser and the HTML gallery are not.

## The competing pair: #636 vs #797

They are not independent. Both branched from `83dde94d`, both touch the same five
paths, and four of the five are **byte-identical between them**:
`.github/PULL_REQUEST_TEMPLATE.md` `11cc4ba5`, `CONTRIBUTING.md` `4515d513`,
`docs/QUALITY.md` `1ade8d0f`, `docs/ROADMAP.md` `9548595e`. The only real
difference is `README.md`, so the choice is a README choice.

| | #636 | #797 |
|---|---|---|
| README delta | +50/−13, 101 lines | +19/−85, 36 lines |
| Trunk README non-blank lines it would remove | 114 of 126 | 124 of 126 |
| Runnable commands it keeps | 9, all of which still resolve | none |
| Platform statement | none | "native KDE Plasma 6, KWin, Qt 6 and KDE Frameworks 6" — correct |
| Links that still resolve at trunk | 7 of 11; 4 point into `docs/archive/DO_NOT_USE_HISTORICAL_ONLY/` | 4 of 5 |

**Keep #636.** It is the only one of the two that adds prose without deleting
working instructions — 13 deleted lines against #797's 85 — and its structure
(status table, roadmap order, feature framing) is the one a public reader can act
on. It needs two fixes: point at `integration/canopy-plasma6-20261127` instead of
`…classic-20261123`, and delete the four links that now resolve into
`docs/archive/DO_NOT_USE_HISTORICAL_ONLY/` (`CLASSIC_USER_MENU_PREVIEW.md`,
`MINT_CLASSIC_QT_SMOKE.md`, `MINT_GUEST_PREFLIGHT.md`,
`PRODUCT_COMPLETION_MATRIX.md`) rather than pointing a public page at archived
instructions. #797's one advantage is a single sentence, cheaper to copy than to
adopt.

Neither should replace the README wholesale. Trunk's 153-line README is the only
document that tells an engineer what actually runs, and both drafts would delete
about 90 % of it.

## What I could not settle, and who holds it

- **Engineering-first or product-first public homepage.** Trunk's README opens with
  what runs today; both drafts open with vision. That is a positioning call, held by
  the owner. One question settles it: who is the first reader — a contributor
  cloning the repo, or a visitor deciding whether to care.
- **Whether an unattended Windows worker is planned (#134).** Nothing in the repo can
  answer this. The owner holds the fact; if it is no, only the 9-point supervisor
  spec is worth keeping.
- **Whether agents may refine approved visuals without asking (#208).** The byte floor
  is already enforced in code; what B changes is who spends the time. Owner's call —
  no technical evidence decides it.

## Answer sheet

Reply with seven letters; the eighth (#100) is the proof above.

```
1 #24   A port DESIGN_SYSTEM.md only        B rebase all 16 files
2 #100  A close as superseded               B extract the 13 unique paths
3 #118  A move the 2 provenance checks      B rebase the viewer
4 #133  A port the handoff template         B rebase as the single ledger
5 #134  A keep the 9-point spec only        B adopt and correct the runbook
6 #208  A keep today's visual rule          B adopt the absolute freeze
7 #636  A keep, as an addition              B keep #797 instead
```

Recommended: **1A 2A 3A 4A 5A 6A 7A** — with #100's B the only one I would not
argue against.
