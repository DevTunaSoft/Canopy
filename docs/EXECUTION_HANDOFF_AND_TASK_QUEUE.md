# Canopy — Execution Handoff & Task Queue

**Purpose:** One operational handoff for the Canopy owner, Hermes, and any separately assigned coding agent. This document is the queue and handoff boundary; do not create competing task lists.

**Repository:** `DevTunaSoft/Canopy`  
**Current engineering target:** KDE Plasma 6 / KWin, Qt 6 / KF6.  
**Current integration line:** `integration/canopy-plasma6-20261127`  
**Current docs cleanup:** PR #824  
**Status checked:** 2026-11-30. Recheck live GitHub state before acting.

---

## 1. Non-negotiable project direction

- Canopy is a Linux desktop shell, not a new operating system. Product goal: **“The Familiar Feel. The Freedom of Linux.”**
- Build the initial Canopy Classic experience first. Keep architecture capable of supporting Canopy Modern later, without duplicate core services.
- **KDE Plasma 6 / KWin is the target.** Do not build, test, package, document, or accept work against superseded desktop environments. Historical origin may be mentioned briefly as history only; historical procedures belong in a clearly marked archive and must never be treated as instructions.
- LacOS is the prospective immutable/read-only base layer, but its production base is **not selected**. Do not silently choose one. Preserve the requirement to evaluate app delivery options including apt, pacman, Flatpak, and Podman, and retain a practical update experience.
- Shared core, switchable shell packs, low resource use, security, accessibility, reliability, and actual runtime integration matter more than producing additional offline contract modules.
- Five performance profiles, Auto Mode, and per-feature overrides remain desired. Avoid duplicate background services, polling, unnecessary timers, and idle resource overhead.
- Owner-approved artwork and GUI appearance are protected. Agents may integrate and test approved assets, but must not invent, replace, regenerate, crop, recolor, reposition, or otherwise alter approved artwork or visual design without explicit owner approval. Passing tests is not visual approval.
- The approved alpine-lake wallpaper and eight approved Tux-style icons are owner-controlled assets. Preserve their exact source bytes and established presentation. Calendar, Photos, and Music artwork remain untouched. Any visual change requires explicit approval and actual compiled-runtime evidence.

## 2. Operating rules — Hermes and all agents

1. **Finish the current assigned task first.** Do not abandon work, silently switch tasks, or start parallel work that competes for the same files.
2. Canopy/LacOS-only Hermes workforce: maximum **8 Canopy/LacOS subagents**. Use fewer when possible; avoid resource saturation. Each agent gets one bounded task, explicit file ownership, acceptance criteria, and a reporting deadline.
3. Read `AGENTS.md`, relevant project docs, and existing task/evidence records before editing. Check for an existing PR, branch, issue, or implementation before starting duplicate work.
4. Work from the current Plasma 6 integration line unless a task explicitly names another base. Do not revive superseded desktop branches as current targets.
5. Make the smallest coherent change. Run the focused tests, relevant foundation/quality checks, and the actual runtime test required by the claim. Report exact commands, exit codes, test counts, commit SHA, and what was **not** tested.
6. Do not describe offline Python contract tests as desktop integration. A module is not complete merely because it has tests: identify the real host/runtime consumer and prove it is connected, or mark it as not integrated.
7. Preserve evidence and existing work. Do not overwrite another agent's files, force-push, or change branch history without explicit authorization.
8. **No automatic merge.** No merge to `main`, no release, no branch-protection changes, and no owner-gated GUI/artwork approval without the owner's explicit authorization.
9. If blocked, report the concrete blocker, evidence, and smallest decision needed. Do not manufacture a green result or substitute a synthetic test for real runtime evidence.

### Hermes must not touch delegated work

When a task is assigned to the separate coding agent, Hermes must:
- mark it **HANDED OFF / EXCLUSIVE** in this queue (or its linked issue);
- not edit its files, branch, tests, or PR; not cherry-pick or duplicate its implementation;
- continue only on non-overlapping work explicitly retained by the owner;
- accept the task back only after the owner or assigned agent explicitly returns it with a handoff report.

Hermes is responsible for identifying delegation candidates and explaining why they are independent. The owner decides the assignment.

## 3. Immediate PR policy — stop the draft-PR factory

**Effective immediately: create no new draft PRs, batch PRs, recovery PRs, or one-module PRs.** Do not open a PR merely to show activity. Do not split one coherent change across multiple PRs unless a real dependency or review boundary requires it.

Before any new PR is proposed:
- identify the single integration outcome it delivers;
- prove no existing open PR already contains the work;
- show exact base/head and changed-file overlap;
- complete tests and evidence at the exact proposed head;
- present the proposed PR to the owner. Keep it unmerged unless explicitly authorized.

### Existing draft backlog

The GitHub open-draft search returned **100 entries on its first page**. This is a lower bound, not a total count. The list spans multiple historical branches and includes superseded-target work, recovered c100 modules, QA utilities, visual candidates, and Classic/Qt work. It is not safe to close all drafts indiscriminately.

Required triage for every open draft:
- **KEEP / REVIEW:** unique, current-target work with a valid base and evidence;
- **CONSOLIDATE:** useful work already represented in a newer integration PR;
- **CLOSE AS SUPERSEDED:** duplicate or superseded work, after verifying successor coverage;
- **CLOSE AS OBSOLETE:** old target or no longer applicable, after preserving useful evidence;
- **HOLD:** owner visual approval, security, base, evidence, or dependency decision still required.

Record PR number, title, base, head SHA, changed paths, latest CI, disposition, successor (if any), and evidence location. Never close a PR solely because it is old or labelled draft. Never merge merely to reduce the count.

### Known current PRs (verified 2026-11-30)

| PR | Current state | What it is / required handling |
|---|---|---|
| [#819](https://github.com/DevTunaSoft/Canopy/pull/819) | Open, not draft | Owner-authority directive proposal. Its body says it becomes controlling only after owner acceptance. Review its content and links; do not assume acceptance. |
| [#821](https://github.com/DevTunaSoft/Canopy/pull/821) | Open, not draft | Consolidates c100 work. PR body reports 5,460 tests; successor status doc #823 reports 5,531 tests, 0 failures, 52 skipped on head `120dbd5`. Reconcile exact head and evidence before relying on either number. |
| [#822](https://github.com/DevTunaSoft/Canopy/pull/822) | Open, not draft | Consolidates native features. Reported full suite: 4,972 tests, one failure, 51 skipped. Failure is `test_classic_identity_binding_unchanged`, affected by QML changes in #752/#755. Owner visual review is still required for the QML-touching changes. |
| [#823](https://github.com/DevTunaSoft/Canopy/pull/823) | Open, not draft | c100 status documentation. Says #811–#818 and #820 are closed/superseded by #821; #819 and #823 remain open. Check this against live PR states. |
| [#824](https://github.com/DevTunaSoft/Canopy/pull/824) | Open, draft | Repository-wide documentation alignment and archive cleanup completed on this branch; full 142-file Markdown scan completed, active docs clean except the README historical-origin sentence, archive populated, and moved-file links repaired. Awaiting owner review/authorization. |

The earlier c100 batch PRs #811–#820 were described as consolidated into #821, with #819 being a separate authority-document PR. Verify live status and successor coverage during triage; do not rely only on historical PR descriptions.

**Named PR holds #151, #278 and #279 are preserved.** Do not merge #151 or #278 into main or override their specific holds (see AGENTS.md). Live state at write time: #151 draft, open, merge state DIRTY, head `aa953af8`; #278 draft, open, merge state DIRTY, head `dea0c4af`; #279 draft, open, merge state BEHIND, head `17bb473e`.

## 4. Priority execution queue

Do these in order. Do not start a lower-priority item if it would undermine or duplicate a higher-priority one.

### P0 — Stabilize the work queue and PR inventory (Hermes owns)

- [ ] Stop all new draft-PR creation and tell every active worker/supervisor the rule.
- [ ] Produce a complete paginated inventory of **all** open Canopy PRs, not just the first 100 drafts.
- [ ] For each PR, capture base/head SHA, branch age, changed paths, overlap, CI state, review state, evidence, and successor coverage.
- [ ] Reconcile #811–#824 and all older PR families. Identify duplicate stacks and obsolete target branches.
- [ ] Propose KEEP / CONSOLIDATE / CLOSE / HOLD for every draft. Do not mass-close or merge without owner approval.
- [ ] Publish one concise queue report with the proposed disposition and exact count. No new PR is needed for this inventory.

### P0 — Plasma 6 documentation cleanup (completed on #824 branch)

- [x] Scan all 142 tracked `.md` files on the #824 branch, including nested folders and the historical archive.
- [ ] Remove superseded desktop assumptions as active targets, dependencies, test environments, packaging paths, acceptance gates, or roadmap items.
- [x] Keep one concise historical-origin sentence in the root README. Move 15 superseded target-specific or point-in-time documents into `docs/archive/DO_NOT_USE_HISTORICAL_ONLY/` and mark them prominently historical-only.
- [x] Repair all six references to moved files found by the repository-wide relative-link scan; recheck the affected files after correction.
- [ ] Review broad edits for accuracy (especially `AGENTS.md`, architecture, roadmap, and Plasma pivot).
- [ ] Run documentation/foundation checks and record exact results. Update #824's body with completed scan counts and remaining exceptions. Do not claim clean until the entire scan is complete.

### P1 — Prove the current integration is a working Plasma desktop, not just contracts

- [ ] Identify which of the 100 c100 modules are actually imported and consumed by the running Canopy shell. Build a module-to-runtime integration matrix.
- [ ] Prioritize wiring the most valuable modules into real host components; do not add more isolated modules to inflate test counts.
- [ ] Build and launch the current Canopy Classic prototype on a real KDE Plasma 6/KWin session. Record exact environment, build, launch, logs, screenshots, and exit status.
- [ ] Test core interactions end-to-end: launcher/search/app launch, dock pinning/grouping/running indicators, window focus/activation, workspace/window operations, settings, and shell lifecycle where implemented.
- [ ] Re-run the full suite at the exact proposed integration head. Diagnose the #822 Classic-identity guard failure without weakening the guard or hiding the QML changes.
- [ ] Validate accessibility behavior in the real runtime, including keyboard navigation, accessible names/focus, and screen-reader output where available.

### P1 — Reliability, performance, and security evidence (Hermes to scope; delegate independent test harnesses)

- [ ] Native desktop stress/fault-injection and recovery: startup/shutdown, suspend/resume, display topology changes, session lock/unlock, compositor/session loss, event overflow, and repeated shell switching. Capture recoveries and regressions.
- [ ] Add permanent regression tests for every confirmed failure. Tests must fail before the fix and pass after it.
- [ ] Measure actual idle and active CPU, memory/PSS, startup phases, event latency, and GPU/compositor cost on the target Plasma runtime. Separate synthetic/offscreen results from real desktop measurements.
- [ ] Verify the five performance profiles, Auto Mode, and per-feature overrides under real workloads; no target is “met” without reproducible measurements.
- [ ] Audit privilege boundaries, path/symlink handling, shell IPC, extension/pack trust, app-launch argument/environment handling, and update/rollback behavior.
- [ ] Run exact-head CI and independent QA after integration; report skipped/not-run checks explicitly.

### P2 — LacOS foundation and app delivery decision (owner decision required)

- [ ] Compare immutable-base candidates against Canopy requirements: KDE Plasma 6/KWin support, hardware coverage, security/update model, rollback/recovery, resource footprint, developer maintenance, and long-term viability.
- [ ] Define the shared immutable core and writable/user layer; preserve a usable recovery path.
- [ ] Design and test app delivery boundaries for apt, pacman, Flatpak, and Podman without assuming all belong in the base image.
- [ ] Preserve a straightforward update experience. Present evidence and trade-offs; **do not select the production base without owner approval**.

### P2 — Canopy Modern (planning only until Classic is stable)

- [ ] Keep Modern planning isolated from Classic implementation.
- [ ] Define Windows-familiar UX on the same shared core and service set.
- [ ] Do not start parallel Modern runtime implementation until Classic's Plasma 6 baseline, integration contracts, and resource budgets are proven.

## 5. Separate-agent handoff candidates

Hermes must report which of these are ready to delegate, with evidence and exact file boundaries. These are candidate work packages, **not permission to start**.

| Candidate | Safe scope for separate agent | Must not overlap / acceptance |
|---|---|---|
| A. Markdown audit and link validation | **COMPLETED by Hermes in PR #824.** 142 tracked Markdown files scanned; active documents are clean apart from the single README historical-origin sentence; 15 historical records archived; moved-file links repaired. | Do not duplicate this work. |
| B. PR backlog inventory | Read-only paginated PR/branch/CI/changed-file inventory and duplicate/successor graph. | No closing, merging, rebasing, branch deletion, or PR creation. Deliver CSV/Markdown inventory and disposition proposal. |
| C. Plasma 6 runtime test harness | Independent test plan and reproducible scripts for launching/testing the current build on KDE Plasma 6/KWin. | Do not alter product QML, artwork, shell behavior, or integration branch. Deliver runnable harness and exact environment assumptions. |
| D. Stress/fault-injection suite | Independent tests for lifecycle, suspend/resume, display changes, event loss/overflow, crash/restart and recovery. | Own separate test paths only; coordinate interfaces before any production change. Deliver reproducible failing-before/passing-after tests. |
| E. Resource measurement harness | Reproducible CPU, PSS/RSS, startup, event latency and GPU/compositor measurement collection/reporting. | No claims from synthetic runs as real desktop evidence; no performance target changes. Deliver raw measurements, scripts, environment manifest. |
| F. LacOS options research | Evidence-based comparison of immutable base candidates and app delivery options. | Research/design only; no base selection, packaging implementation, or changes to Canopy target. Deliver comparison matrix and recommendation with risks. |

### Required handoff packet from Hermes

For every candidate, Hermes must provide:
- Why it is independent and why a second agent is beneficial;
- exact repository, branch/base, owned paths, and paths explicitly off-limits;
- existing implementation/tests/PRs that must be reused or avoided;
- dependencies and whether they are stable;
- acceptance criteria and exact validation commands;
- evidence already available versus evidence still required;
- expected deliverables and a clean return/handoff procedure.

The owner then assigns the task and agent. Until assignment, it remains queued and untouched.

## 6. Visual, asset, and product guardrails

- No speculative redesign, mockup substitution, or “visual completion” based only on source tests.
- Preserve approved artwork byte-for-byte. Use actual compiled Canopy builds and real screenshots for visual evidence.
- Any visual/QML changes affecting approved appearance remain owner-gated. Accessibility improvements should preserve approved geometry and artwork unless the owner explicitly approves a visual change.
- Keep the GUI premium and polished while minimizing RAM, CPU, GPU, and background activity. Avoid heavy blur/animation/effects that compromise low-resource operation.
- Do not mark Calendar, Photos, Music, dock icon layout, wallpaper, or approved Tux artwork complete based on a different asset or a synthetic preview.

## 7. Definition of done

A task is done only when:
1. Its implementation is on the correct current base and has no unexplained overlap;
2. focused tests and required broader checks pass at the exact head;
3. real runtime evidence exists whenever the claim concerns desktop behavior;
4. failures, skips, limitations, and untested environments are disclosed;
5. docs, tests, and evidence agree with the actual code;
6. no protected artwork/GUI was changed without approval;
7. the task is integrated into the runtime or explicitly labelled as a standalone contract not yet integrated;
8. a concise handoff report names commit SHA, PR/branch, changed paths, test commands/results, evidence locations, remaining risks, and next action.

**Current immediate instruction:** finish the P0 open-PR/branch inventory and report the ranked tasks ready for the separate coding agent. The documentation audit is complete on #824. Do not create more draft or progress-only PRs.
---

## 8. Live status ledger (Hermes, 2026-11-30 evening)

Owner of PR #824 cleanup: Hermes (sole editor; no other commits since 19:51Z).

| Task | Status | Evidence |
|---|---|---|
| PR inventory (251 open) | COMPLETE (classified) | scratch/handoff/pr_dispositions.{md,csv} |
| Markdown mechanical repair (#824) | COMPLETE for active docs; archive/ untouched | commit 84153378; 70 files |
| Closure validation: superseded (42) | COMPLETE: 41 SAFE, 1 NEEDS_REVIEW | scratch/handoff/closure_batch_superseded.md |
| Closure validation: obsolete (71) | COMPLETE: 64 SAFE, 7 NEEDS_REVIEW | scratch/handoff/closure_batch_obsolete.md |
| Consolidation survivors (32) | COMPLETE: 29 zero-unique; #278, #752, #755 hold unique files | scratch/handoff/consolidation_survivors.md |
| Closure execution | AWAITING OWNER AUTHORIZATION | none closed |
| Single-instance guard, Classic host | ACTIVE: branch feat/rt-single-instance-guard @ cc6c4f0d, no PR; GUI/QML untouched; Linux/KWin NOT_RUN | scratch/rt_single_instance_EVIDENCE.md |
| Safe URI open, Classic host | ACTIVE: branch feat/rt-safe-uri-open @ be3d7bf4, no PR; GIO branch NOT_RUN | scratch/rt_safe_uri_evidence/COMMANDS.md |
| Combined RT branches | BLOCKED-ON-MERGE: both edit prototype/classic/CMakeLists.txt; combine and rebuild before any PR | — |
| Remaining 8 integrations from integration matrix | QUEUED | scratch/handoff/integration_matrix.md |
| Delegation packets for owner's separate agent | QUEUED | see section 5 |

Known risks recorded: Python guard has the same Windows OpenProcess liveness weakness fixed in C++ (needs Python parity fix); POSIX flock path not compiled; real KWin session not run.
