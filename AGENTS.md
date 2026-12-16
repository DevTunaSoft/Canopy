# CDX agent engineering contract

**ACTIVE entry point — December 16, 2026.** First read [CANOPY_HERMES_AUTHORITY.md](CANOPY_HERMES_AUTHORITY.md) (single governing directive) and [docs/EXECUTION_HANDOFF_AND_TASK_QUEUE.md](docs/EXECUTION_HANDOFF_AND_TASK_QUEUE.md) (living backlog). Fetch current `integration/canopy-plasma6-20261127`. Read README.md, docs/ARCHITECTURE.md and docs/QUALITY.md before changes. Other nonconflicting technical rules apply; older local directives, prior Rev3 workforce rules, superseded host splits and draft/no-auto-merge restrictions are historical only. [Prior entry document](https://github.com/DevTunaSoft/Canopy/blob/d54f51c8a9b184f061ae2cede687d29ed4db4f8c/AGENTS.md).

PC 1 Hermes owns all CDX execution; PC 2 is retired. Keep up to eight real active CDX subagents plus Hermes when independent work and resources permit. Use isolated ownership, serialized exclusive PC/VM/build access, genuine task replenishment, durable checkpoints and auto-recovery. Do not stop after an individual wave or empty queue; reassess remaining product requirements and dispatch new eligible work. Report hourly in #1378 and #1380. Routine project operations, delegation, tool installation and exact-head reviewed integration merges are authorized; never bypass branch protection, named holds, high-risk security, pin or final visual acceptance gates, and never promote main/public release without owner authorization.

**Historical provenance (SUPERSEDED_POINT_IN_TIME as operational authority).** Rev3 SHA-256 `1fba4b1e7128b6bc33aba577c05fdccfa45fcac56ee714f02e9d8b43e32a0f2a` and correction `32ed075e4fa70fabef110ca1487c653ed0384c88f0f3966e3c219cc5d1ec97ce` remain preserved in `docs/authority/MANIFEST.sha256` and Git history; they are not operational authority under the active December 16 directive.

## Mission

Build the complete CDX Linux desktop: Cupertino (former Classic) and Redmond (former Modern) on native KDE Plasma 6/KWin and one shared, low-resource host, with original artwork and familiar interactions. Prioritize #1380 icon and Dock/taskbar functionality and real runtime integration over standalone validators. Preserve final owner visual approval. CDX is independently usable; prospective LacOS distribution work is separate. Tagline: “The Familiar Feel. The Freedom of Linux.”

## Non-negotiables
- Premium visual quality and accessibility with low idle CPU, RAM, GPU, and wakeups.
- Original iconography and legally distributable assets only.
- Small, modular components with clear ownership; avoid duplicated background services and polling.
- Prefer event-driven updates, caching with explicit invalidation, lazy initialization, and graceful fallback when graphics acceleration is absent.
- Keep display styles independent from shared desktop services and state.
- Secure defaults, no unnecessary telemetry, no secrets in logs, and least-privilege integration.
- No unsupported performance, compatibility, or test claims.

## Workflow
1. Fetch origin/main and the designated integration branch; use the current integration tip for independent CDX engineering, or main for explicitly main-targeted work; inspect existing work, open PRs, tests, and docs before choosing a task.
2. Select one bounded milestone, avoid duplicated concurrent work, and use an isolated feature branch; reuse an existing scoped PR where appropriate. Draft status never prevents commits or pushes.
3. Implement tests alongside code. Run available formatting, linting, unit, integration, and packaging checks; distinguish PASS, FAIL, BLOCKED, NOT RUN. `python tools/check_foundation.py` is the local form of the `foundation` job: it runs the shape checks, the FOSS evidence and asset-pin steps, and then the full suite from the repository root through `tools/run_tests.py`'s shards (same discovery, same test ids, sharded; it holds the merge-train lock so two gates cannot collide), and prints `PASS` only when all of them pass. It exits non-zero and names the failing test otherwise. `--shape-only` prints `SHAPE PASS (suite not run)`: quote it as shape-only, never as green CI and never as evidence a PR can merge. A suite that skips every test is not green.
4. On failure diagnose root cause, fix it, add regression coverage, and rerun affected tests.
5. Update README, architecture, quality budgets, and status docs when behavior changes.
6. Commit and push verified changes to GitHub; never merge failing or unverified work. Continue to the next eligible independent task without waiting for unrelated release gates.
7. Record measured performance with machine details, methodology, and baseline; do not invent numbers.

## Visual ownership and acceptance

Hermes owns technical GUI development, authorized #1380 candidate artwork integration, icon infrastructure, Qt/QML presentation, usability, accessibility and visual QA. Follow the owner-approved master and candidate rules in the authority file and #1380. The previous ChatGPT-exclusive visual ownership rule is superseded by the owner's 2026-11-25 directive. Preserve the approved Canopy design identity: original icon artwork, approved alpine lake wallpaper, Tux launcher identity, centered dock, top menu bar, Classic layout, branding and macOS-familiar interaction language. Hermes may professionally refine optical alignment, proportions, spacing, typography, hierarchy, contrast, transparency, shadows, surfaces, controls, focus/hover/selected states, high-DPI behavior and unfinished interface components without requesting approval for each minor refinement. Substantial identity changes, artwork replacement or fundamental layout changes require owner approval. Final owner visual acceptance remains required. Do not copy proprietary artwork or substitute unapproved wallpapers/icons. Visual QA must inspect actual compiled Qt screenshots at 1920x1080, 1200x750 and 760x500, plus relevant crops and transparency tests; unit tests alone are not visual acceptance. Pending final acceptance never blocks functional engineering.

## Definition of done
Functional behavior, accessibility, no known regressions, documented resource measurements, reproducible build/test steps, independent review of the exact head SHA, integration into the designated branch with post-merge regression evidence, and a PR with evidence.

## Owner-approved roadmap expansion: LacOS and future Shell Packs

Cupertino (Classic) and Redmond (Modern) are the first two desktop presentations, and
there must be **no hardcoded two-shell limit**. Read
`docs/LACOS_VISION.md` and `docs/SHELL_PACK_ARCHITECTURE.md`.
New Shell Packs should share one versioned Shell Host for window/session
ownership, app launching, notifications, settings and accessibility rather
than duplicating compositors or background daemons. Keep inactive modes
unloaded whenever safe, with bounded memory and subscription cleanup.

The v1 offline `tools/check_shell_pack.py` is metadata validation **only**;
it is not a runtime loader, permission sandbox, security approval or evidence
of same-session switching. The Qt starter is not installable. Future community
packages require separately verified provenance, signed package mechanisms,
runtime isolation and capability enforcement.

Prioritize native Cupertino functionality and #1380; continue independent Redmond implementation on the shared host, then test switching/recovery and additional pack extensibility. Keep LacOS distribution separate.
Preserve immutable user-selected artwork, original/licensed assets, measured
performance, reversible Plasma 6/KWin integration and human visual acceptance. Green
CI never means visually rejected work is merge-ready. Welcome code review without limiting participation to a particular group.
Do not publish unsolicited reviewer invitations or recruitment issues.

## Reliability evidence checklist: 99 independent gates

Before claiming a component is production-ready or merging a high-risk
user-facing feature, consult
`docs/RELIABILITY_99_GATE_AUDIT.md`. It enumerates 99 **review questions**,
not 99 completed tests. Only mark a gate as passed with exact commit SHA,
actual environment, reproducible command, logs and screenshots when relevant.
P0 gaps require explicit resolution or a clearly documented blocked state.

"CI-SCOPED" means tested only in the stated source/Ubuntu Actions context;
it is not a whole-product success or proof of native Plasma session, compositor, usability,
security or visual correctness. Keep tests honest (all-skipped is not green),
use negative controls and fail-closed cleanup in every shell lifecycle.

## Autonomous integration and durable checkpoints
Commit and push each coherent verified change to its owned branch; verify the remote SHA. Preserve unfinished work on its isolated branch with explicit test status, never present it as verified. Routine independently reviewed engineering, bounded visual-refinement and integration changes may integrate into the designated integration branch after applicable exact-SHA checks, dependency review and independent review; run post-integration regression tests at the resulting integration SHA. Final release requirements apply to final release integration, not independent development. Named PR holds, branch protections, owner visual approval and high-risk security approval remain binding. Do not merge #151 or #278 into main or override their specific holds. Keep up to eight active CDX subagents plus Hermes when eligible work exists (finish-current-work protection); prioritize wiring existing modules into real runtime behavior over new offline-only helpers. A blocked task is not complete; continue unrelated tasks. Do not create duplicate supervisors or redundant PRs.
