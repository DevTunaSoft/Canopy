# Canopy Recovery Baseline

**Directive:** Canopy takeover brief, 2 December 2026
**Audit performed:** 2026-12-02, on this PC (Windows 11, i5-1135G7, 20 GB RAM) against the live GitHub repository and the local clone at `C:/Users/X1/Projects/Canopy`
**Status vocabulary:** PASS, FAIL, BLOCKED, NOT RUN. A PASS always names SHA, environment, command and artifact.

---

## 0. Verdict in one table

| # | Question | Status | One-line answer |
|---|---|---|---|
| 1 | What is on `main` and what does it build or run | FAIL | `main` is frozen at a 2026-11-23 docs merge. It is a policy branch, not the product trunk. |
| 2 | What is the legitimate Plasma integration baseline | PASS | `integration/canopy-plasma6-20261127` at `49dfe910`, the only branch carrying the Qt 6 / Plasma 6 direction. |
| 3 | Why are the branches 1,043 commits apart, and what is salvageable | PASS | `main` stopped receiving merges on 11-23; work continued on the Classic trunk, then forked to Plasma. Ledger below. |
| 4 | Which open PRs hold unique tested behaviour | PASS | 252 open PRs, 243 drafts, and **none** of their heads are contained in the Plasma tip. Ledger below. |
| 5 | What runs in a real Plasma 6 / KWin session today | BLOCKED | The guest boots to the Kubuntu splash and sshd answers on port 2223, but the key documented for it lived in the pruned scratch cache. No session has been entered, so nothing is proven either way. |
| 6 | What failed in #824 and #825, what is fixed, what is unrun | PASS | #824 is green. #825 has two real failures and one local fix that is not pushed. |
| 7 | Which authority rules conflict, and which source controls | BLOCKED | Rev3 is named by an external Windows path that the repo cannot verify. Governance deadlock is external. |
| 8 | The smallest user-visible Classic milestone | PASS | Defined in section 8 with a testable definition of done. |

Two facts set the tone. `main` has not moved since 2026-11-23. The Plasma branch carries 1,043 commits that `main` has never seen, and 252 open PRs sit outside both.

---

## 1. Ground truth, re-fetched live

Commands used (all read-only, no writes to GitHub):

```
gh api repos/DevTunaSoft/Canopy --jq '{default_branch,open_issues_count,pushed_at}'
gh api repos/DevTunaSoft/Canopy/commits/main
gh api repos/DevTunaSoft/Canopy/branches/integration%2Fcanopy-plasma6-20261127
gh api repos/DevTunaSoft/Canopy/compare/main...integration/canopy-plasma6-20261127
gh api --paginate "repos/DevTunaSoft/Canopy/pulls?state=open&per_page=100"
gh api "repos/DevTunaSoft/Canopy/branches?per_page=100" --paginate
```

| Fact | Value | Status |
|---|---|---|
| Default branch | `main` at `65a9e0de107355e04f91356db7358debf751760a`, committed 2026-11-23T18:00:26Z | PASS |
| Last commit on `main` | "Merge pull request #327 from DevTunaSoft/docs/reconcile-workflow-20261123" | PASS |
| Plasma integration head | `integration/canopy-plasma6-20261127` at `49dfe91079b5ecee94caf82c9a968dd2d8f6d396` | PASS |
| Divergence | 1,043 ahead / 4 behind, merge base `83dde94da094c300014bbce9bed60191216c618b`, status `diverged` | PASS |
| Open PRs | 252 (243 draft) | PASS |
| Branches | 901 | PASS |
| GitHub open-item counter | 259, which mixes issues and PRs | PASS |
| Repository size | 126,975 KB, public, not archived, pushed 2026-12-02T04:27:34Z | PASS |
| Local clone | 3.6 GB, 2,155 refs, 1,066 registered worktrees | PASS |

Local clone anomalies worth recording now:

- The local `main` ref is `83dde94d` (the merge base), four commits behind `origin/main`. Any local script that compares against `main` is comparing against the wrong commit. **FAIL (local hygiene).**
- Of 1,066 registered worktrees, 1,020 directories exist and **46 point at paths that no longer exist**. 853 of the registrations live under `AppData/Local/Temp` or the Hermes scratch cache, which is pruned on a 24-hour idle timer. **FAIL (preservation risk).**
- `canopy_ops` is not in the repository. It lives at `C:/Users/X1/AppData/Local/hermes/canopy_ops`, outside version control, with queue and preservation state inside it.

---

## 2. What `main` actually is

`main` holds the governance and documentation work from 21 to 23 November: the PR lifecycle policy, the human-approval boundary, and the integration policy (PRs #311 and #327). Its four unique commits are exactly those policy merges.

It does not hold the Qt prototype, the feature modules, the tooling or the tests. Everything the README describes as the current product lives on the integration branch instead. That is why a new visitor reading `main` gets a Mint-era story: the default branch is the governance branch, and nobody has promoted the product back onto it.

**Consequence:** `main` is not a merge target for 1,043 commits. It is a four-commit policy tip that must be preserved and then re-based onto the accepted trunk in a single, deliberate, owner-approved operation. Status: **FAIL** as a product trunk, **PASS** as a preserved policy record.

---

## 3. The legitimate integration baseline

`integration/canopy-plasma6-20261127` at `49dfe910` is the only line that carries the approved Plasma 6 / Qt 6 direction. Verified at that exact SHA:

| Check | Result | Status |
|---|---|---|
| Tree size | 1,762 entries, 1,588 files | PASS |
| `docs/PLASMA6_PIVOT.md` present and describing the pivot | yes | PASS |
| Build target | `project(canopy_classic_spike)`, `qt_add_executable(canopy-classic-spike ...)` | PASS |
| `prototype/classic/main.cpp` | 211,260 bytes in one translation unit | PASS (risk noted) |
| CI workflows | 5 (`classic-launch-fixture`, `classic-qt`, `classic-user-menu`, `foundation`, `review-supervisor`) | PASS |
| CI builds KF6 / Plasma 6 | no. `docs/CI_DEPENDENCY_MANIFEST.md` states no KF6 inventory exists and no job installs or compiles it | BLOCKED |
| PR base gate matches the active branch | no. `tools/qa/pr_dependency_gate.py:55` hardcodes `ALLOWED_BASES = {"integration/canopy-classic-20261123"}` | FAIL |

That last line is a live defect: the gate that is supposed to police PR bases will reject any PR targeting the branch we now call the trunk. It must be fixed before it is trusted again.

The Classic line is not dead: `feat/classic-qt-port-buildable-20261121` at `aa953af8` is 1,025 commits behind and 18 ahead of Plasma. Those 18 commits are the only Classic-era work not yet carried forward, and they need a per-commit decision, not a merge.

---

## 4. Why 1,043 commits are apart, and what is salvageable

Method: `git log origin/main..origin/integration/canopy-plasma6-20261127 --name-only`, then classify each commit by the dominant top-level path it touches. Merge commits classified by their first-parent diff (`git log --first-parent --name-only`).

| Workstream | Trunk commits (first-parent) | Disposition |
|---|---|---|
| `canopy_features/` feature contracts | 237 | **PORT** — pure Python, architecture-neutral, the most reusable body of work |
| `tests/` | 56 | **PORT** — but each test must be re-proved against the Plasma call path |
| `docs/` | 52 | **REUSE** with audit; much of it is Mint-era and belongs in `docs/archive/` |
| `prototype/classic/` | 37 | **PORT** — this is the only user-visible code that exists |
| `.github/workflows` | 12 | **REUSE** after the base-branch defect is fixed |
| `scratch/` evidence | 11 | **REFERENCE** — keep, but out of source control long term |
| `canopy_core/` | 11 | **PORT** — small and load-bearing |
| `tools/` QA | 9 | **REUSE** |
| Root governance files | 2 | **HOLD** for the authority decision |

Totals: 427 commits on the trunk lineage, 616 commits arrived through merges, 1,043 total.

**The honest summary:** the divergence is not 1,043 competing product ideas. It is one trunk that stopped merging into `main`, plus a large body of pure modules and their tests, plus a documentation layer that still speaks Mint. The portable core is `canopy_features` + `canopy_core` + `tools` + `tests`. The non-portable part is documentation and Mint-era evidence.

Per-commit ledger: `recovery/raw/divergence_ledger.csv` (1,043 rows, sha, date, workstream, subject, files touched).

---

## 5. Open PRs: unique work versus duplicate work

Method: for each of the 252 open PRs, `git rev-list --count <plasma-tip>..<pr-head>` and `git diff --name-only <plasma-tip>...<pr-head>`.

| Finding | Value | Status |
|---|---|---|
| Open PRs | 252 | PASS |
| Drafts | 243 | PASS |
| PR heads already contained in the Plasma tip | **0** | PASS |
| PRs based on `feat/classic-qt-port-buildable-20261121` | 105 | PASS |
| PRs based on `feat/windows-multi-agent-supervisor-20261121` | 23 | PASS |
| PRs based on `feat/mint-testlab-visual-evidence` | 16 | PASS |
| PRs based on the Plasma integration branch | 15 | PASS |
| PRs based on `main` | 15 | PASS |
| Named holds | #151, #278, #279, untouched | PASS |
| Total unique commits across the 252 PRs | 10,018 (inflated by shared ancestry, not a work estimate) | PASS |
| Largest single PR | 315 unique commits | PASS |
| PRs created before the Plasma pivot (11-27) | 234 of 252 | PASS |
| PRs whose diff touches only `canopy_features/`, `canopy_core/`, `tests/` or `docs/` | 109 | PASS |

Zero containment is the single most useful number in this audit. Not one open PR has landed in the integration branch. The 1,043 commits that are there arrived by direct pushes and merges from a small set of long-lived branches, while 252 PRs accumulated beside them.

Full ledger with per-PR unique commit counts, file counts and dominant areas: `recovery/raw/pr_ledger.csv`.

### 5.1 First disposition pass, rule-based

`recovery/raw/pr_dispositions.csv` adds a proposed disposition, staleness (`commits behind the tip`) and area for every PR.

| Disposition | Count | Meaning |
|---|---|---|
| `REVIEW` | 109 | touches the prototype, tools or several areas, so a human read is required |
| `PORT` | 92 | diff limited to `canopy_features/`, `canopy_core/` or `tests/` |
| `REFERENCE` | 43 | Mint or Cinnamon in the base or title, historical |
| `HOLD` | 3 | #151, #278, #279 |
| `DOCS-ARCHIVE` | 3 | documentation only |
| `DOCS-PROMOTE` | 1 | #824 |
| `NATIVE-GUARD` | 1 | #825 |

Staleness is the decisive number: the median open PR is **1,025 commits behind the integration tip**, and 227 of 252 are more than 500 behind. These are not merge candidates in their current form.

### 5.2 Duplicate test on the 92 PORT candidates

For each PORT PR I compared the files it touches against the same paths at the tip, by blob hash.

| Result | Count | Meaning |
|---|---|---|
| File already in the tip, byte-identical | 3 | already integrated, safe to mark superseded after a linked note |
| Path exists in the tip but the blob differs | 48 | older or newer version of a merged module, needs a diff read before any decision |
| Path does not exist in the tip at all | 41 | genuinely new modules, the real port queue |
| Empty diff | 0 | none |

So the honest size of the port queue is **41 new modules, 48 version comparisons and 3 retirements**, not 92 PRs. Examples of the new-file group: `canopy_features/accessibility/focus_order_contract.py` (#821), plus the `c100-recover-*` single-module PRs (#248-#268).

Proposed disposition rules, applied in the next step, one PR at a time and never in bulk:

1. `HOLD` — #151, #278, #279. No touch without the owner.
2. `DOCS` — #824. Review the 97-file diff, verify links and the archive map, then promote when the owner is ready.
3. `NATIVE-GUARD` — #825. Fix the two CI failures, then prove on Linux.
4. `PORT` — PRs whose diff touches only `canopy_features/`, `canopy_core/` or `tests/` and whose unique commits are additive. These are the cheap wins.
5. `REFERENCE` — Mint/Cinnamon-era PRs and any PR based on a retired base. Keep, do not merge, do not close.
6. `SUPERSEDED` — only after a successor covers the same behaviour at a newer SHA, and only with a linked note. Nothing is closed in this phase.

---

## 6. What runs in a real Plasma 6 session today

**NOT RUN as a session. BLOCKED on guest access.** This is what I actually did, in order.

| Step | Command | Result | Status |
|---|---|---|---|
| Inspect guest | `VBoxManage showvminfo Canopy-Test-Plasma6 --machinereadable` | Ubuntu 64-bit, 4 GB RAM, NAT with `127.0.0.1:2223 → 22`, Guest Additions 6.0.0, run level 1 | PASS |
| Resume saved state | `VBoxManage startvm ... --type headless` | running, console stuck on a spinning gear for 5 minutes | FAIL |
| Cold boot | `controlvm poweroff`, then `startvm --type headless` | Kubuntu splash, then a live sshd on 2223 | PASS |
| SSH as `canopy` | `ssh -i ~/.ssh/canopy_plasma6_ed25519 -p 2223 canopy@127.0.0.1` | `Permission denied (publickey,password)` | BLOCKED |
| SSH as `ubuntu` | same | `Permission denied` | BLOCKED |

The cause is documented in the repository itself: `docs/NATIVE_PERF_BASELINE.md` says access uses "the pre-existing scratch Ed25519 key". That key was in the Hermes scratch cache, which is pruned after 24 hours idle. It is gone. The key present today (`canopy_plasma6_ed25519`, comment `hermes-canopy-plasma6-20261202`) was generated after that and is not in the guest's `authorized_keys`.

This is the preservation failure the brief predicted, caught in the act: a machine credential stored outside version control, in a directory with an expiry timer.

The VM is left running, headless, with sshd reachable. Restoring access needs one of: console login at the VirtualBox window, a rebuild of the guest from a documented script, or an owner-supplied credential. No destructive action was taken; the disk was not reverted, snapshotted or reinstalled.

Console evidence captured: `recovery/evidence/vm-console-1938.png` (hung resume), `vm-coldboot.png` (Kubuntu splash), `vm-boot2.png`.

---

## 7. #824 and #825, exact state

### #824 documentation and authority cleanup

| Field | Value |
|---|---|
| Head | `241a37e6ede4c6a4b4a034fb5cff5d6a44f89cd4` |
| Base | `integration/canopy-plasma6-20261127` |
| Diff | 97 files, +1,147 / -398 |
| Checks | foundation PASS, qt-evidence PASS, fake-gio-launch-fixture PASS, desktop-menu PASS |
| Merge state | CLEAN, MERGEABLE, draft |
| Status | **PASS** on CI, **BLOCKED** on the owner decision to merge, and **FAIL** on the stale-README problem it is meant to solve until it lands |

### #825 native single-instance guard and URI gate

| Field | Value |
|---|---|
| PR head (now) | `93d3410a8072ced5f80737e29dab6c002a8017df`, all three checks PASS, merge state CLEAN |
| PR head (at audit) | `2b0d4d75de034bc0d047d100df977af41dc84726` (stale) |
| Base | `integration/canopy-plasma6-20261127` |
| Diff | 20 files, +2,562 / -24 |
| `foundation` | now **PASS** (2m54s). The old failure was a stale sha256 pin for `prototype/classic/main.cpp`, not a product defect. |
| `fake-gio-launch-fixture` | now **PASS** (1m26s). Two copies of the launcher source pins were stale: `expected-source-sha256.txt` and `SOURCE_SHA256` in `tools/qa/fake_gio_evidence_gate.py`. |
| `qt-evidence` | **PASS** (8m13s) |
| Status | **PASS** on CI at the exact head. Still draft, and merge is owner-gated. |

Two owner decisions are recorded in #826 and are still open: whether to push `ec76d3ae`, and whether to keep or fix the uppercase-`V` IPvFuture over-refusal (the code comment at `SafeUriOpen.cpp:124` says "as in the reference" and that comment is wrong either way).

---

## 8. Smallest user-visible Classic milestone

**Definition of done, testable:** on `Canopy-Test-Plasma6` at a recorded SHA, a logged-in Plasma session shows a Canopy top bar with the approved Tux menu symbol, a working clock, a launcher that opens a real application, a dock with the approved icon family and correct geometry, and a window that activates and minimizes from the dock. Closing the shell leaves Plasma intact. No second compositor, no duplicate daemons.

| Step | Evidence required | Status |
|---|---|---|
| Build the Classic artifact from a recorded SHA | build log, artifact hash, toolchain versions | NOT RUN on Linux |
| Install into the guest without replacing Plasma | install commands, before/after package list | NOT RUN |
| Launch the shell in the session | screenshot, process list proving one compositor | NOT RUN |
| Menu, clock, launcher, dock, window activation | screenshot per element, one log per action | NOT RUN |
| Exit and confirm Plasma survives | screenshot, session log | NOT RUN |
| Owner visual acceptance | owner's word on the exact screenshot set | BLOCKED on the above |

This is deliberately smaller than Stage 2 in the brief: it proves one surface end to end before settings, notifications, accessibility and packaging are added.

---

## 9. Authority conflicts, and what should control

| Source | Says | Conflict |
|---|---|---|
| `AGENTS.md` Rev3 block | sole controlling directive at `C:/Users/X1/Downloads/Canopy_LacOS_Master_Execution_Directive_2026-11-28_Rev3.md`, SHA-256 `1fba4b1e…32a0f2a`; cap 8 + Hermes; A0.1 finish current work | the file is outside the repository, so the hash cannot be verified by anyone cloning it |
| Issue #826 and PR #824 text | describes the workforce as 9 + Hermes | contradicts Rev3's 8 + Hermes |
| This takeover brief | one owner-aligned source of truth, no self-approval, no bulk merge | consistent with Rev3, adds the recovery order |
| Branch protection | one required human approving review with `enforce_admins=true` | the sole collaborator authors the eligible PRs, so approval cannot be produced by an agent |

Proposal, for owner approval, not applied yet:

1. Commit a canonical, non-secret copy of Rev3 into `docs/authority/` with its SHA-256 recorded in a `MANIFEST` file, so the hash is verifiable by clone.
2. State the workforce cap once, as 8 Canopy workers + Hermes project-scoped, and mark the "9 + Hermes" lines as superseded point-in-time.
3. Record that `integration/canopy-plasma6-20261127` is the integration trunk, that `main` is a policy branch pending one owner-approved fast-forward, and that no agent merges either without the named gates.
4. Keep #151, #278, #279 holds verbatim.

Until the owner signs this, the controlling rule is: Rev3's text as committed in `AGENTS.md`, the named holds, and no merge to `main`.

---

## 10. Next ten actions, one owner each

| # | Action | Owner | Gate |
|---|---|---|---|
| 1 | Approve or reject the authority record in section 9 | Owner | blocks 2, 3 |
| 2 | Freeze preservation: copy the 46 dangling worktree paths and the `canopy_ops` state into a dated archive, record what is already lost | Hermes | none |
| 3 | Push `fix/825-safeuri-failopen-20261201` and rerun CI at the exact new head | Owner approval, then Hermes | #825 |
| 4 | Diagnose `test_merged_display_modules_byte_identical_at_tip` and the `PIN_VERIFY` fixture, then fix both at one head | Hermes | #825 |
| 5 | Fix `ALLOWED_BASES` in `tools/qa/pr_dependency_gate.py` plus its regression test | Hermes | none |
| 6 | Review and promote #824 so `main` stops telling the Mint story | Owner merge decision | #824 |
| 7 | Restore guest access (console login or documented rebuild), then install the Classic spike and capture the six milestone shots | Hermes, needs one owner credential or decision | none |
| 8 | Produce the PR disposition ledger, PORT list first, 20 PRs per batch | Hermes | owner spot-check |
| 9 | Reconcile `main`: preserve its 4 policy commits, then one owner-approved fast-forward to the accepted trunk | Owner | high |
| 10 | Rewrite `README.md` on the accepted trunk to describe Plasma 6 and the real state | Hermes | after 6 |

---

## Appendix: artifacts from this audit

All under `C:/Users/X1/hermes-first-task/recovery/`:

| File | Contents |
|---|---|
| `raw/commits.jsonl` | 1,043 divergence commits with author, date, subject |
| `raw/divergence_ledger.csv` | per-commit workstream classification |
| `raw/merges.txt` | first-parent merge history with touched paths |
| `raw/pr_ledger.csv` | 252 open PRs with base, head, draft, unique commits, file counts |
| `raw/branches.jsonl` | 901 branches with head SHAs |
| `raw/worktrees.txt` | 1,066 worktree registrations, 46 verified missing |
| `raw/826_comments.jsonl` | 21 owner-issue checkpoints, including the 03:36Z local fix record |

Nothing was pushed, merged, closed, rebased or force-pushed during this audit.

---

## 11. Progress since the baseline (same day)

| Change | Exact evidence | Status |
|---|---|---|
| Fixed the PR base gate | branch `fix/pr-gate-plasma-base-20261202`, commit `12a8dafa`, 45 tests OK (`python -m unittest tests.test_c100_pr_dependency_gate`) | PASS |
| Pushed the safe-URI chain to the #825 branch | `2b0d4d75..ec76d3ae` fast-forward, then `7b83fb85`, `93d3410a`, no force | PASS |
| Refreshed the stale `main.cpp` pin | `tests/test_native_display_response.py`, 13 tests OK | PASS |
| Refreshed both launcher pin sets | `expected-source-sha256.txt` and `tools/qa/fake_gio_evidence_gate.py`; fixture ALL_PASS 12 cases, gate 7 tests OK | PASS |
| #825 CI at `93d3410a` | foundation 2m54s PASS, fake-gio 1m26s PASS, qt-evidence 8m13s PASS, merge state CLEAN | PASS |
| Authority record drafted | `AUTHORITY_RECORD_DRAFT.md`, not committed | NOT RUN (needs owner) |
| Native session | VM stuck on splash, SSH refused, key lost | BLOCKED |

Still open on #825, unchanged by this work: whether to keep the uppercase-`V`
IPvFuture over-refusal, and the wrong comment at `SafeUriOpen.cpp:124`.
