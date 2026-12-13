# Agent workforce policy

> **Authority notice:** [`../CANOPY_HERMES_AUTHORITY.md`](../CANOPY_HERMES_AUTHORITY.md) consolidates the Canopy/LacOS workforce, integration and execution rules for owner acceptance. Once accepted, it controls conflicts with this policy. It does not weaken the named owner holds #151/#278/#279, the security gate or the release gates.

**Scope:** Canopy/LacOS only. This policy does not change Hermes or agent settings for other projects.

**Controlling directive:** Rev3 `1fba4b1e7128b6bc33aba577c05fdccfa45fcac56ee714f02e9d8b43e32a0f2a` (short `1fba4b1e`), with the 2026-11-28 correction `32ed075e`. **Named owner holds #279, #151 and #278 remain binding;** general integration authorization does not waive them.

## Concurrency and ownership

- Maximum **8 active Canopy/LacOS subagents plus Hermes**. This is a ceiling, not a quota. Use fewer when host resources, VM contention or available independent work require it.
- Count active Canopy workers only. Do not start replacements above the cap. Let valid in-flight tasks finish; do not interrupt them merely to reshuffle assignments.
- Hermes must keep one persistent, prioritized queue and work autonomously. When a task finishes, start the next eligible task without waiting for the owner to say “continue.” Recover the queue after restarts using durable GitHub records and verified checkpoints.
- Assign one bounded task and explicit file ownership to each agent. Check existing branches, PRs, issues and code before assigning work. No duplicate assignments or overlapping edits.
- A blocked worker records the exact blocker and evidence, parks that task, and resumes other eligible work. Ask the owner only for decisions requiring their authority.
- Heavy builds and VM operations must be serialized when they contend for the host. Keep logs, checkpoints and remote commits recoverable.

## Delegation

- Hermes identifies independent tasks and prepares a handoff packet: objective, base SHA, owned paths, off-limits paths, dependencies, tests, acceptance criteria and return procedure.
- The owner assigns the separate coding agent. Once assigned, the task is **exclusive**: Hermes must not edit its files, branch, tests or PR, duplicate the implementation, or cherry-pick it without an explicit return handoff.
- Agents must not silently reassign work or expand scope into another agent's ownership.

## Pull requests and integration

- **Do not create draft PRs or progress-only PRs.** Maintain work in the task queue and owned branches. Propose one coherent, reviewable PR only when the change is verified and the owner authorizes opening it.
- Never merge, mass-close PRs, delete branches, force-push or bypass protections without explicit authorization.
- Before proposing integration, verify the exact base/head SHAs, changed paths, dependencies, independent review, required checks and regression results.
- Commit and push coherent verified checkpoints. Report exact SHAs, commands, exit codes, test counts, evidence and remaining limitations.
- A green unit-test suite does not prove desktop integration, visual acceptance, security or release readiness. Use actual KDE Plasma 6/KWin runtime evidence for claims about desktop behavior.

## Project target and safeguards

- New work targets KDE Plasma 6/KWin, Qt 6 and KF6 only.
- Preserve approved artwork and GUI appearance. Visual changes require explicit owner authorization.
- Read `AGENTS.md`, the master owner directive, the Plasma pivot and the single execution handoff before beginning work.
- Do not modify global Hermes settings or workforce limits for unrelated projects.
