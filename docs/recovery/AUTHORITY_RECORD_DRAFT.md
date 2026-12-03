# Canopy Authority Record (draft for owner approval)

**Status:** DRAFT. Not committed, not merged, no rule changed by writing this file.
**Prepared:** 2026-12-02, from `AGENTS.md` at `49dfe910`, issue #826, PRs #824 and #825, and the takeover brief.

Why this exists: the repository names its controlling directive by a Windows path
(`C:/Users/X1/Downloads/Canopy_LacOS_Master_Execution_Directive_2026-11-28_Rev3.md`,
SHA-256 `1fba4b1e7128b6bc33aba577c05fdccfa45fcac56ee714f02e9d8b43e32a0f2a`) that no
clone can verify. Issue #826 and PR #824 describe a workforce of 9 + Hermes while
`AGENTS.md` says 8 + Hermes. Both cannot be true, and neither can be checked from
the repository alone.

---

## 1. Proposed controlling sources, in order

1. `docs/authority/MASTER_EXECUTION_DIRECTIVE_2026-11-28_Rev3.md`: a canonical,
   non-secret copy of Rev3, committed with its SHA-256 in
   `docs/authority/MANIFEST.sha256`. The hash is what makes it checkable; the copy
   is what makes it durable.
2. This record, for the operational rules that must not drift: trunk, cap,
   approval, holds.
3. `AGENTS.md`, which points at both and keeps the history markers.

Superseded wording is not deleted. It is labelled `SUPERSEDED_POINT_IN_TIME`, as
the current file already does in places.

## 2. Proposed facts to state once

| Topic | Statement |
|---|---|
| Product | Canopy is a Linux desktop shell. LacOS is a later distribution project. |
| Platform | KDE Plasma 6 / KWin, Qt 6 / KF6. No new Mint or Cinnamon product work. |
| Trunk | `integration/canopy-plasma6-20261127` is the integration trunk. |
| `main` | A policy record frozen at `65a9e0de`. It gains product code only through one owner-approved fast-forward after the first native acceptance. |
| Workforce | 8 Canopy/LacOS subagents plus Hermes, project-scoped. Currently 1 active worker, by the owner's 2026-12-02 machine limit. |
| In-flight work | A0.1 applies: let assigned work finish on its branch and worktree. |
| Merges | Named gates only. No self-approval, no bypassing branch protection, no force-push, no mass close. |
| Holds | #151, #278, #279 stand until the owner lifts them. |
| Acceptance | Owner-only: final visual acceptance, public releases, high-risk security changes. |
| Status words | PASS, FAIL, BLOCKED, NOT RUN. A PASS names SHA, environment, command, artifact. |

## 3. The approval deadlock, stated plainly

Branch protection requires one distinct human approving review with
`enforce_admins=true`. The only collaborator authors the eligible PRs. An agent
cannot satisfy that rule and must not try. Three honest options, for the owner:

1. The owner reviews and approves PRs personally (slowest, keeps the rule).
2. The owner sets required approvals to 0 on the two integration branches only,
   leaving `main` protected, and accepts agent integration under the named gates.
3. A second trusted human reviewer is added to the repository.

Until one is chosen, agents may push branches and run checks, and may not merge.

## 4. What changes when this is approved

- One commit adds the directive copy, the manifest and this record.
- `AGENTS.md` gains a pointer and loses the "9 + Hermes" residue in the
  superseded blocks.
- Nothing else. No code, no CI, no assets.

## 5. What this draft deliberately does not do

- It does not claim the 25-step checklist in #826 is complete.
- It does not select a LacOS base, deployment backend or release date.
- It does not promote any pin, merge any PR or close anything.
