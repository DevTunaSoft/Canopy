# CANOPY & LACOS — CONSOLIDATED MASTER OWNER AND EXECUTION DIRECTIVE
**November 28, 2026 | Revision 3 — finish-current-work protection, project-scoped workforce and instruction reconciliation | Execute immediately | Development authorization, not public release approval**

This single document combines the approved master owner directive, the complete integrated execution directive and the latest corrective integration command. The objective is a genuinely functioning, premium, lightweight native Canopy Classic desktop, followed by the authorized LacOS roadmap. No new product scope is introduced.

## Part A — Immediate controlling execution correction

### A0. Project boundary and workforce authorization (controlling clarification)

This directive applies **only to the Canopy and LacOS project (`DevTunaSoft/Canopy` and its authorized project-specific workspaces, branches, guests and tasks)**. Canopy and LacOS share a single project workforce budget; they do not receive eight subagents each.

- **Maximum eight concurrent subagents assigned to this project, plus Hermes as its lead orchestrator (nine total project roles).** Count implementation, research, QA, review, integration, deployment, recovery and any nested or delegated subagents doing Canopy/LacOS work toward the same eight-slot ceiling. Count active workers, not queued tasks or inactive historical sessions. This is a ceiling, not a mandatory quota.
- Agents working exclusively on other Hermes projects are outside this project count. Their existence must not consume Canopy/LacOS agent slots. This directive grants no authority to alter their limits, priorities, schedules, prompts, queues, worktrees, repositories, sessions, VMs, or assignments; do not stop, pause, reassign, cancel or interfere with them. Do not set a global Hermes eight-agent limit or require exclusive use of Hermes itself.
- Tag and track project ownership for each task, worker, worktree, guest lease and recovery checkpoint. Enforce the cap in the Canopy/LacOS project scheduler or project-specific configuration, including restart, retry and nested delegation paths. Report this project's active subagent count separately from any host-wide resource observations. If an agent performs work for multiple projects, its active Canopy/LacOS assignment counts against this project's limit while that work is active; do not double-count the same worker within this project.
- Respect total shared host CPU, RAM, disk, VM and provider capacity across workloads. When shared resources are constrained, throttle, queue or reschedule **this project's own work**; coordinate use of shared resources without modifying unrelated projects. Actual system-wide limits and safety controls still apply; eight project slots do not guarantee eight simultaneously available workers. If only a global concurrency setting is available, leave it unchanged and enforce the project cap locally, or report the exact blocker rather than changing other projects' behavior.
- Finish existing assignments on their **appropriate authorized branch**, in accordance with the mandatory non-disruptive transition rule A0.1 below. Only workers already assigned legacy Classic/Cinnamon work finish that work on `integration/canopy-classic-20261123` (or their corresponding legacy feature branches). Workers already assigned native Plasma work continue on `integration/canopy-plasma6-20261127` and its corresponding feature branches; do not send them back to legacy development. Checkpoint genuinely blocked work and redirect available workers to eligible native tasks. No new Cinnamon-specific assignments.

This clarification controls every reference to agents, workforce, supervisors, recovery, queues, current assignments and concurrency in Parts A–D and any earlier repository directives. Reconcile only Canopy/LacOS operational instructions and project-specific settings. Preserve all other project policies and all existing Canopy/LacOS engineering, independent-review, security, visual and release safeguards.

### A0.1. Mandatory finish-current-work rule — applies before all new scheduling priorities

**Allow every currently assigned Canopy/LacOS agent to finish what it is doing first.** This applies to implementation, research, testing, QA, independent review, integration, VM operations and recovery, whether legacy or native Plasma. Do not interrupt, cancel, restart, replace, reassign or change an active agent's task or branch merely to implement this directive, change workforce allocation, accelerate a milestone, clear the integration backlog or satisfy the new concurrency limit. Do not require workers to restart their existing work under a new prompt.

1. On receipt, record this project's current active assignments, owners, branches/worktrees, exact checkpoints, dependencies, pending tests and review/integration obligations. Do not disrupt workers to obtain this inventory. Treat existing valid in-flight assignments as protected until their normal completion or the narrow exception below.
2. Allow each worker to finish its existing scoped work, including fixes, applicable tests, commits and pushes, independent review handoff, remediation and eligible integration/post-merge verification. Hermes coordinates independent reviewers and the authorized merger; authors must not approve their own work. A task remains open and owned until complete, legitimately blocked, or properly superseded. A worker's own QA/review assignment ends when its independent deliverable and evidence are complete; it need not wait for the entire implementation milestone. Do not confuse a worker finishing its assigned deliverable with the underlying product task being integrated and complete. Track both explicitly; preserve accountability for any pending review, merge or corrective follow-up.
3. Once a worker finishes its assignment, record the result, verify its durable checkpoint, release owned resources, and only then assign its next eligible task. Use already idle workers and workers that become available naturally for review, integration and native Plasma priorities. Hermes may begin independent coordination immediately. No project-wide barrier: do not wait for all workers to finish before integrating eligible PRs or giving a freed worker independent work. Do not create dependency cycles by withholding available reviewers or integration support.
4. If more than eight Canopy/LacOS subagents are already active, allow existing valid assignments to drain naturally. Start no new or replacement subagent, including nested workers, until the active project count permits it. Do not cancel existing work simply to reach eight. Lower this project's future dispatch rate and queue heavy operations when shared resources are constrained; do not impose any global cap or interrupt other projects.
5. Narrow exception: a genuine external blocker, confirmed unrecoverable stall, security/safety incident, actual resource emergency, or demonstrably obsolete/duplicated work may require safe suspension or disposition. First attempt bounded recovery or a non-disruptive resolution where safe. Preserve worktree, task state, commits, evidence and pending obligations, and record the reason, exact blocker, next action and recovery owner. Do not mark a checkpointed task complete. For supersession, verify preserved coverage or explicitly identify deferred gaps; do not discard useful work. Release/reassign only when the worker can no longer make authorized safe progress or its assignment is legitimately resolved. Time-box expiry, a new priority, a queued CI check, or temporary VM contention alone is not justification for abandoning a task. In emergencies protect data and security first and record the interruption.
6. Apply this rule to scheduler startup, watchdog recovery, queue reconciliation, resource throttling and every workforce recommendation in this document. No new Cinnamon-specific assignments; existing legacy tasks finish on their authorized legacy branch, existing native tasks remain on the native track. New native work uses the correct authorized branch. Honor existing task dependencies and named holds throughout.

This rule controls all references to immediate execution, assignment, reprioritization, task splitting, time-boxing, backlog draining, supersession and recovery. It changes scheduling, not the engineering, security or acceptance requirements.

### A1. Resolve the integration bottleneck now

Immediately prioritize integration of existing engineering over opening additional PRs. The November 28 audit found 17 new native Plasma PRs (#732–#748), 20 non-draft PRs with 60 passing observed workflows across their exact heads, and no new merges. Those figures are historical audit observations; refresh live state before acting. The existing CI workflows are not proof of native Plasma acceptance.

Determine why eligible PRs remain unmerged despite explicit owner authorization for autonomous verified integration. Check actual GitHub rulesets, branch protections, required approvals/checks, repository permissions, mergeability, current base and head, independent review status, persistent instructions, supervisor configuration and queue state. Distinguish real technical restrictions from obsolete prose and worker-level restrictions on self-merging.

Correct legitimate instruction and orchestration conflicts by authorized means. Do not bypass real GitHub protections, impersonate a human approver or fabricate review evidence. If a genuine distinct-human approval or administrative action is required, report the exact branch, PR, setting, missing permission and action required, with supporting evidence. Continue unrelated eligible work. A worker's instruction not to merge its own PR must not prevent the authorized integration lead from independently reviewing and merging it when all applicable gates pass.

For **every unmerged PR**, determine its exact remaining blocker, responsible owner, next action and dependency; resolve it where authorized. Do not leave eligible work indefinitely awaiting review or integration. Reserve review and integration capacity and temporarily prioritize the backlog over launching more implementation assignments. Do not interrupt active assignments to achieve this priority. Apply A0.1: use idle or naturally freed workers and Hermes coordination; checkpoint only under its explicit exceptions.

### A2. Immediate integration order and functional focus

1. Review and integrate #722 into `integration/canopy-plasma6-20261127` when the exact-head, current-base, merge-result, independent-review and actual required-check gates pass.
2. Review #741 (native development baseline), then #742 (single upstream TasksModel) and other eligible native work in actual dependency order. Re-query live PRs and dependencies, reconcile overlapping files and validate each proposed merge result. These priorities do not authorize merging unverified work or require every unrelated gate to pass first.
3. Reconcile #732–#748 with the baseline and determine which are product implementation, evidence/harness, research or incomplete runtime wiring. Integrate independently useful, accurately scoped increments when their own gates pass; do not present a merged contract or harness as complete product functionality.
4. Verify consolidation and replacement coverage for #724–#731 and outstanding legacy/hygiene work (#719, #721, #723). Integrate or port useful work once eligible, document supersession and close redundant PRs only after verifying coverage. Do not merge competing versions of the same change. Maintain holds #151, #278 and #279.
5. After each eligible merge, run applicable post-merge checks, record the integration SHA, update the working build, and mark the task complete only when those checks pass. Repair or safely revert regressions; pause dependent integrations, not unrelated work.

Prioritize connecting existing components to actual native Plasma functionality rather than creating additional standalone contracts, validators or documentation. The current native baseline evidence includes a Classic preview and scoped Plasma harnesses; deliver a single coherent native desktop with real dock, menu, app launch, tracking, activation and keyboard operation. Reuse upstream KDE facilities and avoid duplicated services. Do not mistake green legacy CI for native product readiness. Keep the expanded LacOS roadmap moving independently without delaying Classic.

### A3. Resource-aware execution and exclusive guest ownership

Enforce exclusive ownership of each guest's interactive session during runtime tests, installation/uninstallation, display changes, session restart and suspend/resume. Use an existing shared scheduler or bounded lease/lock with owner, heartbeat, recovery checkpoint and safe release. Do not allow concurrent workers to inject input or mutate the same session. Diagnose the reported X-session timeouts and frozen framebuffer; recover only within an owned, authorized disposable guest after preserving evidence and coordinating other workers. Never terminate unrelated work to obtain a lock.

Serialize resource-intensive builds, full regression suites and interactive VM operations; throttle future dispatch and queue heavy operations according to measured host capacity. Let current safe operations finish; apply A0.1 to any necessary intervention. Maximum eight Canopy/LacOS engineering subagents plus Hermes for this project, not a quota; other projects are excluded from this count (see A0). Run targeted checks during implementation and required broader checks at coherent integration checkpoints. A timeout is incomplete, not a passing test. If a task is genuinely blocked, continue integrating unrelated eligible work without waiting for owner intervention.

Re-run clean stock-versus-Canopy performance measurements: stock must actually be Canopy-free, identify executing binaries, record matching workload and full-system/incremental overhead, and exclude concurrent guest/build interference. Address actual accessibility defects and incomplete native runtime wiring in manageable dependent tasks. Provision a disposable Kinoite reference environment when resources allow; research-only evidence does not establish immutable OS runtime acceptance.

### A4. Authority, precedence and continuity

All existing master architecture, engineering, quality, security, licensing, accessibility, FOSS, approved artwork, named holds, final visual acceptance and public release requirements remain binding. Part A (including A0.1) controls project scope, non-disruptive completion of current assignments, execution priority, integration scheduling and VM coordination. Part B supplies the product architecture and safeguards; Part C supplies the execution system subject to Part A. Part D is a historical handoff retained for continuity, not a second independent authority or an instruction to repeat prior work. Historical dates, PR states, old base pins and audit counts are not live instructions to repeat already completed work. Re-query state and act only on remaining eligible work.

Where wording differs, the master architectural and security/acceptance safeguards remain binding, and the newest owner-authorized execution procedure controls routine integration. No permanent draft-only rule, obsolete agent ceiling, unnecessary ChatGPT-exclusive approval or blanket prohibition on operational instruction edits may override current authorization. Legitimate enforcing protections still apply. Apply mandatory checks at their actual scope: task-specific checks for a bounded increment, and full product, native-runtime, visual and release acceptance at the applicable gates. No waiver of required checks, and no unnecessary requirement that all future product milestones pass before a routine bounded merge. An independent agent review is not a substitute for a real required human approval. Resolve any remaining conflict by this precedence and record the resolution; if security or owner approval is genuinely ambiguous, block only the affected action. Reconcile Canopy/LacOS repository and project-specific persistent instructions, supervisor/task queues, CI and recovery so this policy survives restarts without affecting unrelated Hermes projects. Do not create another plan and stop. Execute, test, independently review, integrate, verify and continue autonomously.

---

## Part B — Governing master architecture and product requirements

The following is a self-contained incorporation of the governing master requirements verified at GitHub revision `035fa9c2d00e6f8a0dde7ca70036049010ac436b`. Read the full authoritative file and associated governing documents as well; this incorporation is not a substitute for applicable detailed repository requirements.

- Authoritative pinned master: https://github.com/DevTunaSoft/Canopy/blob/035fa9c2d00e6f8a0dde7ca70036049010ac436b/docs/MASTER_OWNER_DIRECTIVE.md
- Architecture PR: https://github.com/DevTunaSoft/Canopy/pull/722
- Governing documents include AGENTS.md, PLASMA6_PIVOT.md, LACOS_IMMUTABLE_ARCHITECTURE.md, LACOS_VISION.md, ARCHITECTURE.md, QUALITY.md and AGENTS_WORKFORCE.md.

### B1. Finish current assignments and preserve engineering
Every active Canopy/LacOS agent finishes its current assignment on its appropriate authorized branch before reassignment under A0.1. Complete implementation, fixes, tests, independent review, pushes and eligible integration through the coordinated task lifecycle; do not require authors to self-review or self-merge. A worker may be released after its own deliverable and required handoff are complete, while the product task remains explicitly tracked through integration and verification. A0.1 governs narrow exceptions and recovery. Only agents already assigned legacy Classic/Cinnamon work finish on `integration/canopy-classic-20261123` or its corresponding feature branches. Agents already assigned native Plasma work continue on `integration/canopy-plasma6-20261127` or its corresponding feature branches; do not redirect them to the legacy branch. Genuine external blockers require explicit status and recoverable checkpoints. No new Cinnamon-specific tasks. Freed workers may start independent migration and native implementation. Preserve code, tests, assets, branches, PRs, evidence and history; verify remote SHAs, checkpoint local work safely and never publish credentials or private data. Archive final legacy SHA with non-release tag; selectively port verified deltas since the new branch point. Do not interrupt agents, force-push, discard work or blindly copy unverified branches.

### B2. Workforce and continuous execution
Maximum eight concurrent Canopy/LacOS subagents plus Hermes as this project's orchestrator; nine project roles total, ceiling, not quota. Supersedes older 4/10/12/15-agent instructions for this project only. Other Hermes projects are excluded from the project count and their settings remain unchanged. Throttle this project below eight when shared host resources or eligible task availability requires it. If more than eight Canopy/LacOS subagents are already active, let valid assignments finish naturally and do not dispatch new/replacement workers until capacity exists under the cap (A0.1). Isolated worktrees, explicit ownership, bounded dependency-aware tasks, no duplicate agents/supervisors, independent review (no self approval), five-minute watchdog, bounded retries/backoff, durable recovery and remote checkpoints. Serialize heavy VM/build workloads. Keep eligible work moving; do not stop at a PR, test, milestone or unrelated blocker. Audit Canopy/LacOS-specific persistent Hermes prompts, supervisor config, queues, recovery startup and repo instructions; do not alter unrelated project settings. No artificial tasks or test/PR counts.

### B3. Product and FOSS
Canopy independently usable on supported conventional Plasma desktops; LacOS future immutable OS integrating Canopy. All first-party software, layouts, Shell Packs, security/recovery features, profiles and app management free and open source; no paid editions, unlocks, subscriptions, activation, ads, mandatory telemetry or accounts. Third-party commercial apps optional only. Public code and auditable engineering history, modification/redistribution under applicable licenses. Verify compatible licenses, provenance, notices and redistribution obligations; no proprietary artwork/code, restricted assets, bypass of paid access, or assumption that public source is reusable. Preserve original approved Classic identity, Alpine Lake wallpaper, eight original dock icons, Tux, centered floating dock, top menu bar, branding and premium polish. Hermes may refine optical alignment/spacing/opacity/accessibility within approved identity; substantial changes and final visual acceptance remain owner-gated.

### B4. Native Plasma pivot and first product
Use Qt 6/QML/C++, KF6, Plasma 6 and KWin native extension points; one compositor and shared services. Reuse upstream panels, containments, task/window models, launcher, notifications, tray, network, Bluetooth, audio, power, lock, display, accessibility, session, snapping and menus where supported (fallback where not). Avoid unnecessary forks, duplicate daemons, polling or a standalone demo posing as a shell. Use Kubuntu 26.04 LTS as reference development guest, KDE neon as latest upstream compatibility lane, Fedora Kinoite as leading production candidate/early acceptance lane, retain Mint VM comparison. Disposable snapshots, no host OS changes, no incompatible repositories. New branch `integration/canopy-plasma6-20261127`. Inventory reusable/port/replace/reference/defer components and licenses; actually install and run native Classic vertical slice; real app launch/focus/task/dock/menu, rollback, keyboard and accessibility; capture real screenshots at 1920x1080, 1200x750, 760x500 plus relevant crops. No mockups as proof.

### B5. Foundation and upstream continuity
Prefer official Fedora Kinoite deployments and independently installable Canopy extensions or minimal compatible RPM layering; no custom image unless evidence requires it. Preserve direct official upstream update mechanisms independently of our GitHub, package repository, website, signing or development services wherever practical. Evaluate Kinoite, Aurora/Universal Blue, Vanilla OS/ABRoot/APX, blendOS, Kalpa, OSTree/rpm-ostree, bootc, Ubuntu Core/image-based Ubuntu LTS and alternatives; no final base until evidence. Compare real maintenance, security lifecycle, patch delivery, performance, hardware, GPU drivers, recovery and upgrade costs. Fedora shorter lifecycle requires supported major upgrades; no guarantee after EOL. Test simulated 12-month project inactivity/repository outage: update supported upstream OS, kernel, drivers, libraries, KDE, browser, Flatpak and container apps, rebase/upgrade supported releases, recover and use files/apps with stock Plasma if Canopy fails. Test layered dependency conflicts, extension ABI changes and fallback without our network. Automate current and upcoming supported Fedora/Plasma compatibility checks; report blockers rather than guarantee untested upgrades. If custom images unavoidable, explicitly account for rebuild/test/sign/publish ownership, dependency/CVE monitoring, patch latency and continuity limitations. Prefer existing update backend rather than inventing one.

### B6. Immutable core, updates, disaster recovery
Production core genuinely read-only (/usr and merged binaries/libs), not chmod-only; persistent /home, /var, necessary /etc separately. Normal app install must not modify booted core. Signed verified atomic deployments, known-good rollback, protected boot artifacts, Secure Boot compatibility, integrity, least privilege, mandatory access controls, optional disk encryption, investigate TPM. Test invalid signatures, tampering, failed boot, power loss, disk full, interrupted download/upgrade and state migrations. Routine supported upstream security updates, emergency fixes and revocations do not require owner approval; never disable verification or bypass protected merges. Public LacOS releases still owner-gated; if our custom publication becomes necessary, establish an approved security-only servicing policy before release, not a delay on upstream patches. Preserve independent app/OS updates, Mint-inspired graphical management, recovery media and documented backup/restore for personal data and configuration. System rollback is not data backup. Test restore and recovery from actual failures. No security guarantees from immutability alone.

### B7. Applications and unified software management
P0: Flatpak/Flathub, APT/DEB (Ubuntu and Debian), Pacman (Arch), DNF/RPM (Fedora), rootless Podman/OCI. P1: AppImage, Wine/Bottles, Steam/Proton, PWA. P2: AUR, Snap, Nix/Nixpkgs, Zypper/openSUSE, Alpine APK. P3: Waydroid/Android, Homebrew and further ecosystems. Optional/on-demand, no default installs of all runtimes. APT/Pacman/DNF and foreign package managers in separate compatible environments, independent databases, signed supported sources, no partial Arch upgrades, no foreign host repositories or host library overwrites. Host drivers/services via native controlled deployment, not arbitrary scripts. Evaluate APX, Distrobox, Toolbx, Podman, Discover; reuse mature tooling. Distrobox and rootless containers are not complete security sandboxes. Default least privilege, restrict host files/credentials/devices/sockets/privileged services/network as appropriate; no privileged defaults, explicit permission grants, untrusted applications use restricted environments. Flatpak portals and permissions, provenance/updates for AppImage and optional formats; no universal Windows/Android compatibility claims. Unified source-aware graphical/CLI search/install/update/launch/remove/permissions/storage/environment/compatibility management; safe desktop export, no silent source substitution, no ambiguous identities, no always-running container service simply to offer packages. Test per-source GUI launch, upgrades/removal, interruption, isolation and no core mutation.

### B8. Desktop library and Zorin research
All first-party layouts free. Initial packs: Classic (macOS-familiar), Modern (Windows 10/11 and Zorin), Heritage (Windows 95/98/2000/XP/7 familiarity), Flow (GNOME/Ubuntu/elementary), Lite (Xfce/LXQt/Cinnamon/Zorin Lite), Studio (professional/creative), Cloud (ChromeOS/web), Touch (tablet/convertible). Multiple variations per pack, unlimited future packs; original Canopy design. Research every relevant current/historical Zorin release, Core/Pro/Lite/Education, free and Pro-only/discontinued layouts, traditional/modern/compact/Windows/macOS/ChromeOS/GNOME/Ubuntu/Cinnamon/elementary/touch and other actual catalog entries. Study behavior and onboarding, accessibility, appearance selector, search, taskbar, migration/app alternatives, settings and performance as well as design. Use public licensed source and legitimately obtained materials, no bypass or restricted assets. Never install a second GNOME desktop to replicate it. Preserve approved Classic; implement native Modern next, then prove switching and progressively add packs.

### B9. Shell Pack lifecycle
One Canopy core coordinates upstream services, one compositor. Install-time selection and later switching; target live compatible switches retaining apps/windows/user work, per-pack preferences and monitor layouts. Versioned APIs, trusted built-in pack loading, prepare/apply/verify/rollback, safe fallback, explicit warned logout only where necessary, no silent termination. Inactive packs unload subscriptions/resources and do not duplicate services. Community executable QML/JS disabled until verified provenance/signing, actual isolation and capability enforcement; manifest validation not permission/sandbox/runtime proof.

### B10. Quality, performance and evidence
Clean modular event-driven code, lazy initialization, bounded caches, no unnecessary polling, no duplicate compositors/services, zero unnecessary continuously running services. Keep five performance profiles and Auto Mode, secure defaults, accessibility and low-end support; no stripping essential functionality for benchmarks. Engineering limits: <=200 MiB incremental idle shell-owned PSS, <=1% average idle CPU of one core over five minutes; aspirational <100 MiB and <0.1%. Not measurements. For in-process Plasma components measure delta of host PSS/CPU plus helper processes; report full-system usage, exclusions, compositor/GPU, wakeups, storage, power, startup, frame times and responsiveness. Compare stock Mint, legacy preview (label synthetic), stock Kubuntu, stock Kinoite, minimal/optimized Canopy on equal hardware/workloads; reference VM 2 vCPU/4 GB RAM/128 MB VRAM where supported and representative hardware. Repeated cold starts, 24-hour soak and 100 round-trip pack switches where feature exists. Test multi-monitor/HiDPI, light/dark, keyboard/screen reader, reduced motion, suspend/resume, lock, crash/restart, upgrades, rollback, hardware/VM, app isolation and integrity. Exact SHA, environment, commands, raw logs, screenshot evidence, PASS/FAIL/BLOCKED/NOT RUN. No all-skipped passes or mockup/synthetic claims; revalidate applicable 99 reliability gates. Do not weaken existing release gates or confuse owner approval with agent review.

### B11. Licensing, provenance, research
Maintain public source/asset provenance and license inventory, upstream references, decision records, implementation paths, attribution, SBOM, reproducible builds, dependency review and security advisories. Document original work and reused code; do not publish secrets/private logs or third-party materials without redistribution rights. Research official sources, upstream repos/issues, historical releases, forums/Reddit/non-English communities, failures/discontinued projects, alternatives and performance findings. Bound research to actionable questions; no endless planning or duplicate validators. Prepare KDE/upstream questions if unresolved; no public outreach or meeting without authorization.

### B12. GitHub and protected trunk
Review PR #722, integrate into new integration branch after applicable exact-head/current-base/merge-result checks and independent review. During migration verified legacy work stays on legacy integration, new work on Plasma integration. After actual coherent native Classic baseline (session/deploy, real app/window/dock behavior, single services, rollback, applicable security/performance/accessibility and visual gates), archive prior main and final legacy SHAs, authorize Hermes to merge verified baseline and routine reviewed development PRs into protected main without repeated permission. Main is development trunk, not a release. Enforce branch protections, independent review, required checks, dependency/regression/security/visual scope, no stale heads, force pushes, unreviewed direct pushes or bypass. Post-merge regression AFTER merge; revert/repair promptly. If protection cannot be verified, block affected merge and identify required admin action. Preserve named holds #279/#151/#278, high-risk security approval, final owner visual acceptance and substantial protected identity changes. Public releases/stable tags/distributable OS images require owner approval; routine upstream security updates do not. Drafts temporary, do not hoard verified work.

### B13. Delivery and reporting
Finish current assignments under A0.1 while Hermes and available workers independently advance integration; preserve and archive final legacy work when ready; reconcile instructions without interrupting existing assignments; native Plasma environment and reuse audit; validate Kinoite/upstream continuity in parallel with real Classic; verify Classic baseline; protected main; optimize; Modern; switching; progressively other packs; choose LacOS foundation on evidence; integrate immutable updates/recovery and P0 applications; unified software management; optional ecosystems progressively; hardware/security/performance/continuity acceptance; installable LacOS; owner-approved release. Expanded research and application scope must not delay first working native Classic. Prefer implementation over more offline validators or reports. Update README, AGENTS, quality, architecture, roadmap, PR templates, CI, supervisor and local persistent instructions; archive outdated decisions, remove active conflicts. Report exact commit SHAs/links, actual test results/screenshots/resource measurements, independent review, real blockers and next dependency-aware tasks. Push coherent work continuously and recover interrupted work. Never claim untested features or release readiness.

---

## Part C — Complete integrated execution directive (November 27)

Included below with project-scope clarifications. Part A controls current priorities and workforce scope; all substantive engineering requirements are retained.

# CANOPY & LACOS — FINAL SUPPLEMENTAL OWNER EXECUTION DIRECTIVE
## November 27, 2026 — Accelerated Product Completion and Continuous Integration

The existing Master Owner Directive and previously authorized supplemental requirements remain binding:

https://github.com/DevTunaSoft/Canopy/blob/feature/plasma6-pivot-contract-20261127/docs/MASTER_OWNER_DIRECTIVE.md

Master architecture PR: https://github.com/DevTunaSoft/Canopy/pull/722

This directive supersedes conflicting execution, scheduling, task decomposition and integration restrictions. It does not replace the master architecture or weaken security, quality, visual, independent-review or release safeguards. Re-query live GitHub status before acting on the audit findings below; they are a snapshot, not permanent facts.

The immediate objective is to convert completed engineering into integrated, functioning product capabilities, accelerate the native Plasma transition and maintain a continuously working build.

## 1. Execution philosophy

We must deliver working software. Measure productivity by independently verified, integrated product functionality, not the number of agents, PRs, standalone modules, tests, reports or pages of documentation.

Every assignment must contribute to a defined product milestone. Prefer mature upstream functionality and coherent working vertical slices over speculative implementations, isolated helpers and redundant validators.

Time-box research, planning and troubleshooting with an explicit question, expected evidence, checkpoint and stopping condition. When sufficient evidence supports a safe implementation, proceed. Do not repeatedly investigate settled architectural decisions unless new evidence exposes a material defect. If a time-box expires, record findings and continue the existing assignment with the safest justified next step; checkpoint/reassign only under A0.1. Other available workers continue independent work. Never treat a time-box as permission to waive security or acceptance checks.

## 2. Break all work into manageable chunks

Decompose the remaining master roadmap into a persistent, dependency-aware engineering backlog:

Product objective → milestone → workstream → engineering task → acceptance criteria → verification and integration.

Every task must have:

- Unique task ID, specific objective and defined scope.
- Explicit dependencies, priority, assigned agent and owned files/components.
- Expected deliverable, applicable tests and measurable acceptance criteria.
- Integration destination, current base revision and recovery checkpoint.
- Current status, blocker if any, and links to PRs, commits and evidence.

Assignments must be small enough to implement, test, review and integrate independently wherever practical. Split future oversized tasks into independently useful increments; for existing active work, make any decomposition with the current worker without discarding progress, changing ownership or forcing a restart. Avoid artificially tiny assignments that create duplicate testing, PRs or integration overhead.

**Limit work in progress:** each implementation agent should ordinarily own one active implementation assignment at a time. Do not start multiple unfinished PRs to inflate activity. A blocked task may be checkpointed and its agent reassigned only under A0.1; temporary waiting alone does not abandon ownership. Review and integration support can be scheduled independently. Maintain an explicit queue for review and integration; unfinished work stays visible until verified, superseded or legitimately blocked.

## 3. Mandatory task completion lifecycle

Every engineering task progresses through:

`BACKLOG → READY → ASSIGNED → IMPLEMENTING → TESTING → INDEPENDENT REVIEW → READY TO MERGE → MERGED → POST-MERGE VERIFICATION → COMPLETE`

Additional states: `BLOCKED`, `FAILED`, `REMEDIATION`, `SUPERSEDED`.

Writing code, committing, opening a PR, passing targeted tests or submitting a report is not completion. An implementation task is complete only when its useful change is integrated into the appropriate authorized branch and applicable post-merge verification passes.

Research-only tasks are complete when actionable findings are independently reviewed, committed and incorporated into implementation decisions. Superseded tasks are explicitly disposed of with preserved history and proof of replacement coverage; do not count them as implemented features.

## 4. Continuous integration authority and integration capacity

I reaffirm Hermes's authority to integrate routine verified engineering without repeatedly requesting owner permission. Draft PRs are temporary development states, not permanent holding areas.

For each eligible PR:

1. Verify exact head SHA and current authorized base; inspect ancestry, full diff, dependencies and conflicts.
2. Verify the proposed merge result and applicable required CI checks against the relevant revision/current base. Revalidate if either changes.
3. Complete substantive independent review (no self-approval), security review, and performance/visual checks appropriate to scope.
4. Promote the PR to ready and merge into the appropriate authorized integration branch when all applicable gates pass.
5. Run applicable post-merge regression checks on the resulting integration SHA, update the working build and record evidence.
6. Mark the task complete only after verification; immediately select the next eligible assignment.

**Prevent integration bottlenecks:** reserve sufficient workforce capacity for review, CI triage and integration. When verified work accumulates, prioritize draining the ready-to-merge/review queue over opening additional PRs. Assign idle or naturally freed workers to independent review and integration support while retaining enough implementation capacity for unrelated critical-path work. Apply A0.1 rather than interrupting existing assignments. Do not count a green badge alone as authorization.

Do not merge stale, failing, conflicting or independently unreviewed work. Do not bypass branch protections, self-approve or force-push protected branches. If required protection or permissions cannot be verified, checkpoint the specific blocked merge and identify the required administrative action; continue independent work.

Named holds #151, #278 and #279 remain binding. Final owner visual acceptance, substantial protected identity changes, applicable high-risk security decisions and public releases remain owner-gated. Routine development integration is not public release approval. Routine supported upstream security updates must not wait for owner release approval.

**Automatic regression remediation:** if an integrated change causes a regression, pause dependent integrations, identify the exact failing integration SHA, diagnose the root cause, repair through an independently reviewed change or safely revert the offending change without rewriting history, rerun affected and required broader checks, restore a known-good build, and resume dependent work. Continue unaffected independent engineering. Do not conceal failures, repeatedly merge broken changes, or require post-merge evidence before the merge that produces it.

## 5. Immediate PR integration sprint

Re-query all live PR heads, states, reviews, branch bases and CI before action. Prioritize clearing the existing backlog rather than opening redundant PRs.

### PR #722 — Master architecture directive

https://github.com/DevTunaSoft/Canopy/pull/722

All three observed workflows passed at the latest audit. Perform independent review, verify the current exact head and applicable merge requirements, and integrate into `integration/canopy-plasma6-20261127`. The last audited directive head was `035fa9c2d00e6f8a0dde7ca70036049010ac436b`; re-query instead of assuming it remains current. Do not leave governing architecture isolated in a draft indefinitely.

### PRs #724, #725, #726, #727 and #728 — reliability consolidation

PR #728 consolidates #725, #726 and #727; #725 includes the limiter work originating in #724. Verify actual coverage and overlap before choosing the consolidated integration path. Preserve all useful fixes without merging duplicate implementations. Independently review current-base merge results and perform required regression verification; integrate the coherent implementation when eligible, then close superseded PRs with documented replacement links after confirming coverage.

Validate sustained event processing, fair delivery, refresh reconciliation and overload recovery, including an exhausted limiter followed by no further events. Ensure legitimate state changes do not become permanently lost or stale. Verify downstream lifetime ceilings do not freeze normal functionality. Use bounded state, truthful outcomes and resource-safe reconciliation without unnecessary background polling. Retain security validation. Test beyond the original 64-event lifetime limit and under realistic bursts.

### PR #729 — dock geometry

Verify restoration against previously approved geometry (32/96/14/7 at the audited head) and actual applicable visual evidence. Preserve approved artwork and identity; integrate only after applicable visual and engineering gates. No unapproved redesign.

### PR #730 — native Plasma package

Preserve the useful native Plasma scaffold and single authoritative task model. At the latest audit this PR targeted the legacy integration branch. Port or adapt the bounded implementation onto the correct Plasma integration track after verifying ancestry and dependencies. Do not accidentally import unrelated legacy changes by merely retargeting a stacked or diverged branch. Preserve original commits and evidence. Replace structural-only validation with actual Plasma package installation and runtime verification.

### PR #731 — KDE Konsole compatibility

Complete independent review and integrate or port useful compatibility improvements into the appropriate branch. Verify actual supported terminal launch behavior; use native KDE launch facilities where appropriate and do not duplicate upstream services.

### PRs #719, #721 and #723 — remaining hardening and instruction reconciliation

Resolve resource-probe hardening, public repository hygiene and instruction reconciliation. Preserve legitimate fixes and provenance; reconcile overlapping documents against the latest master directive. Do not allow older policy to overwrite current owner authority. Do not open additional redundant reconciliation PRs.

PR #711 was closed as superseded at the last audit; verify that obsolete 15-agent instructions cannot return. Resolve the protected `AGENTS.md` instruction conflict via authorized review/configuration procedures. Operational instructions may be updated as authorized by the owner; do not bypass enforcing security controls or weaken protected artwork, named holds or release gates. Reconcile active repository instructions, persistent Hermes prompts, supervisor settings, task queues, CI and restart/recovery mechanisms. Archive historical wording, not active conflicts.

### Prior integration integrity — PR #713

Exact-head workflows eventually passed, but earlier merge authorization was not demonstrated by the audit. Verify actual pre-merge evidence, applicable required checks, independent review, merge-result and post-merge regression evidence. Audit similar recent integrations as warranted. Repair or safely revert a defective/unverified change when necessary; do not assume later green CI retroactively proves earlier compliance.

## 6. Transition from legacy development

Finish genuinely active legacy and native assignments, including implementation, testing, review, commits, pushes and eligible integration on their respective authorized branches, under A0.1. Do not abandon useful engineering or continually replenish the Cinnamon-specific queue.

As agents finish, redirect them to native Plasma engineering, reusable-component migration, independent review, runtime testing, performance and Kinoite validation. Begin independent native work while remaining legacy assignments finish; do not require every historical PR to merge first.

Re-query actual remote branch SHAs. Inventory verified changes since original Plasma branch point `ec910d7a7275296ecbc8b5e5c459d356205165d1`; at the last audit 18 additional legacy commits were reported. Classify each change as directly reusable, requires adaptation, replaced by upstream functionality, regression coverage, historical reference, superseded or deferred. Preserve all meaningful work; do not blindly cherry-pick incompatible code. Archive the final verified legacy integration SHA with a non-release tag after active assignments finish. Checkpoint genuinely blocked work and document disposition. Legacy cleanup must not become an indefinite architectural blocker.

## 7. Native Plasma development milestones

### M0 — Integration and migration readiness

- Integrate the master directive and reconcile operational instructions.
- Establish correct branches and file ownership; inventory reusable engineering and licenses.
- Preserve approved assets and resolve actual dependencies.
- Establish dependency-aware milestone tasks with acceptance criteria.

### M1 — Real development environment

- Establish a supported Plasma 6 development guest with Qt 6 and KDE Frameworks 6; verify versions and session/compositor.
- Establish reproducible native build/packaging and guest-side verification or native CI.
- Capture stock desktop resource baseline on comparable hardware.
- Use disposable guests/snapshots, preserve existing Mint baseline, and avoid unauthorized host OS changes.

### M2 — First functioning native Classic desktop

Deliver a genuine working native Plasma presentation with approved Alpine Lake wallpaper, original dock icons, native Canopy dock, top menu bar, application launching, actual running-application tracking, window activation and keyboard navigation. Operate inside a real Plasma session, not a standalone Qt preview. Package a reversible user-level installation or equivalent supported native deployment and demonstrate the core functionality with reproducible commands, logs and real screenshots.

### M3 — Desktop functionality

Implement and integrate bounded functional increments: application launcher/search, window management, notifications, tray, quick controls, network/audio/display/power, session management, accessibility, settings and customization. Reuse mature upstream KDE services; do not recreate them unnecessarily. Maintain one compositor and one shared authoritative services stack.

### M4 — Deployment and recovery

Implement reversible installation, upgrade/uninstall, persistent settings, safe stock Plasma fallback, crash recovery, rollback, suspend/resume, multi-monitor and HiDPI support. Verify failure paths and personal data preservation.

### M5 — Performance and visual completion

Premium visual refinement within approved identity; actual compiled/native screenshots; full-system comparison; incremental PSS/CPU; memory growth; wakeups; background service audit; low-end hardware and long-duration stability. Preserve original approved Alpine Lake wallpaper, icons, Tux branding and established Classic design language. Final owner visual acceptance is distinct from engineering review.

### M6 — Verified native Classic baseline and protected trunk

Complete independent integration and verify the coherent native desktop against the master directive's applicable baseline transition gates. Once satisfied and protected branch settings verified, integrate the verified development baseline into protected `main` under previously granted authority. Thereafter use protected main as the continuously integrated development trunk. Do not wait for every future LacOS feature to establish this working baseline. Preserve named holds and all release gates.

**Maintain a continuously working build:** after the first functional native baseline, keep a reproducible installable development build at each meaningful integration checkpoint. Publish or retain appropriately scoped non-release CI artifacts, exact SHA, build/install instructions, smoke-test results and known limitations. Keep a known-good revision and rollback procedure. Ensure a user or independent tester can install and exercise the accepted increment without assembling dozens of PRs. A development artifact is not a public release or visual approval. Do not allow new changes to silently break the working baseline; apply the regression-remediation policy immediately.

## 8. Parallel workforce management

Maximum eight concurrent Canopy/LacOS subagents **plus Hermes** as this project's lead orchestrator (nine project roles total). Ceiling, not quota. Other Hermes projects are excluded and must not be modified. Reduce this project's concurrency when shared resources, dependencies or independent work availability require it. If more than eight subagents are already active on Canopy/LacOS, finish valid current assignments naturally; do not dispatch new/replacement workers until capacity exists under eight. Enforce the project-scoped count and delegation rules in A0.

Suggested flexible allocation: four implementation/migration, two independent QA/review/integration, one deployment/VM/Kinoite, one performance/security/resource optimization. Adjust to actual bottlenecks; increase review/integration capacity temporarily within the cap when verified PRs accumulate. Do not force reassignment of agents finishing valid work. The suggested allocation applies only as slots naturally become available; it is not an instruction to reshuffle active workers.

Use isolated worktrees, explicit file ownership, dependency-aware ready queue, one active implementation assignment per agent ordinarily, and independent reviewers who did not implement the change. Assign idle or naturally freed agents promptly to eligible tasks; checkpoint genuinely blocked work only under A0.1 and continue independent assignments. No duplicate supervisors, unnecessary processes or invented tasks to fill slots.

## 9. Host resource protection

A previous consolidated regression run timed out at 600 seconds under reported host contention. Correct scheduling rather than increasing the workforce cap or weakening tests.

- Serialize expensive full regression suites, heavy compilations and VM workloads when capacity requires it; use a shared heavy-work scheduling mechanism rather than competing supervisors.
- Run appropriate targeted tests during implementation and required broader verification at coherent checkpoints; reuse results only when exact revision, environment and scope genuinely match.
- Monitor host memory, CPU, storage and responsiveness; throttle proactively and adjust timeouts based on real workload, not arbitrary guesses.
- Coordinate independent QA with integration candidates. Avoid redundant identical runs while retaining all required verification.
- Record resource-related timeouts as incomplete/blocked until rerun; they are not functional passes or failures without evidence.

## 10. Engineering quality and performance

All existing quality requirements remain mandatory: clean, modular maintainable code; event-driven architecture; extremely low RAM/CPU/GPU consumption; lazy initialization; bounded memory and caches; explicit resource cleanup; no unnecessary polling or duplicated services; one compositor and one authoritative source for shared state; five performance profiles plus Auto Mode; premium visual quality; accessibility; secure defaults; reproducible builds.

Engineering targets (not measurements):

| Metric | Engineering target | Aspirational target |
| --- | --- | --- |
| Incremental shell-owned idle memory | ≤200 MiB PSS | <100 MiB PSS |
| Average idle CPU of one core (five minutes) | ≤1% | <0.1% |
| Duplicate compositors / unnecessary always-running services | Zero | Zero |

Measure full-system resource consumption alongside incremental Canopy overhead, including in-process Plasma host deltas and helpers. Compare equal hardware/workloads with recorded methodology, versions and exact SHA. No security, accessibility or required functionality sacrificed for benchmarks.

Avoid arbitrary process-lifetime ceilings that permanently disable legitimate desktop functionality. Use bounded state, appropriate overload controls and resource-safe reconciliation. Verify long-duration behavior and cleanup rather than merely checking a static bound.

## 11. Real runtime validation

Existing Qt preview CI is not native Plasma acceptance. Establish native verification and test actual package installation, real Plasma session, dock/panel, app launches, window detection/activation, notifications, session persistence, recovery, accessibility and resource consumption.

Capture real desktop screenshots with approved assets at 1920×1080, 1200×750 and 760×500 plus relevant crops where applicable. Test sustained event processing, bursts, idle recovery, suspend/resume and relevant hardware/display cases. Preserve applicable 24-hour stability and 100-round-trip Shell Pack switching requirements; revalidate applicable reliability gates from the existing project.

Use evidence labels `STATIC SOURCE ONLY`, `SYNTHETIC`, `CI-SCOPED`, `NATIVE RUNTIME` and outcomes `PASS`, `FAIL`, `BLOCKED`, `NOT RUN`. Record actual commands, logs, environment, source SHA and limitations. Never report a structural validator or legacy CI as proof of a functioning native desktop. Green CI is not final visual acceptance.

## 12. Continue LacOS development in parallel

The complete previously authorized LacOS roadmap remains binding. Independent bounded validation and research may run concurrently but must not delay the first functioning native Classic.

Evaluate Fedora Kinoite as the leading evidence-gated production foundation, preferring official upstream deployments and independently packaged Canopy over unnecessary custom image maintenance. Maintain Kubuntu LTS as reference guest, KDE neon compatibility lane and Mint comparison environment. Verify official OS/security/kernel/driver updates, supported major upgrades, atomic deployment/rollback, real read-only core, safe stock Plasma fallback, compatible Canopy extensions, operation without LacOS infrastructure, and independent app updates. Preserve upstream continuity testing and data backup/restore requirements; no guarantee after upstream end-of-life.

Preserve full application ecosystem roadmap and source-aware unified Software Center. Essential on-demand paths: Flatpak/Flathub, APT/DEB, Pacman, DNF/RPM and rootless Podman/OCI. Optional phases: AppImage, Wine/Bottles, Steam/Proton, PWA, AUR, Snap, Nix/Nixpkgs, Zypper/openSUSE, Alpine APK, Waydroid/Android and Homebrew. No foreign host repository mixing, unnecessary background runtimes or claims that rootless containers automatically sandbox applications. Follow all isolation, provenance, permissions and immutable-update requirements.

Preserve comprehensive current/historical Zorin research across editions and layouts, respecting licensing and access. Initial Shell Packs: Classic, Modern, Heritage, Flow, Lite, Studio, Cloud and Touch, with unlimited future packs and variants, shared core and verified transactional switching. All first-party features remain free and open source: no paid editions, activation, subscriptions, ads, mandatory telemetry/accounts or feature paywalls. Maintain public engineering provenance, licensing and security safeguards. Do not expand architectural scope unnecessarily.

## 13. Continuous backlog management

Maintain a durable machine-readable backlog and human-readable progress dashboard using existing supervisor infrastructure where practical; do not build a new supervisor merely to satisfy reporting. Every milestone has defined acceptance criteria and constituent tasks. Recalculate task eligibility when dependencies complete, PRs merge, blockers resolve, workers become available, verification fails or recovery checkpoints restore.

Continuously review relevance to the current architecture. Archive superseded tasks, consolidate overlapping work, prevent abandoned tasks from being marked complete, and preserve actual implementation evidence. Prioritize ready integration and critical-path working functionality. Derive subsequent tasks from the authorized roadmap without requiring the owner to manually assign each task. Keep internal sensitive operational data and credentials out of public repositories and reports.

## 14. Prevent autonomous execution stalls

Maintain the five-minute watchdog and persistent recovery mechanisms. Detect idle workers with eligible tasks, interrupted agents, stalled checks, completed assignments awaiting integration, green PRs awaiting independent review, unresolved dependencies, stale ownership, host resource exhaustion, repeated identical failures and supervisor failure.

Use bounded retries/backoff, durable checkpoints and recovery without duplicate agents/supervisors. Time-box unchanged failures and escalate genuine external blockers with exact evidence and a specific next action. The watchdog must not kill or restart healthy active workers or duplicate their assignments; recover interrupted work from durable checkpoints under A0.1. Continue independent work. Do not stop the entire project because a milestone, PR, review or test finished. Do not stop for an unrelated owner-gated decision. Never manufacture work to keep agents busy.

## 15. Progress reporting

Maintain accurate evidence-backed reports:

- Actual active Canopy/LacOS subagent count and assignments, separate from other projects; remaining legacy assignments. Report shared host resource constraints separately without counting unrelated agents against this project cap.
- Ready backlog, work in progress, independent review, ready-to-merge queue, integrated/verified tasks, superseded work and genuine blockers.
- Exact remote commit SHAs, direct PR links, actual CI/review results and post-merge verification.
- Current native runtime evidence, installable development build/checkpoint, known-good rollback revision and actual resource measurements.
- Milestone acceptance status, next eligible tasks, and reasons for any overdue integration.

Calculate progress using accepted milestone requirements with explicit scope and denominator, not PR counts, agent activity or invented completion percentages. Distinguish reported evidence from independently verified results and documentation from actual implementation. Keep status current without excessive duplicate reports.

## 16. Final owner instruction

Stop accumulating completed engineering without integration. Break the roadmap into manageable, independently verifiable engineering chunks. Limit work in progress, reserve integration capacity, and keep agents productive on dependency-aware assignments. Integrate verified changes promptly into the appropriate authorized branch, perform post-merge verification, update the working build and record evidence before marking tasks complete. Fix or safely revert regressions; continue unaffected work.

Finish every current Canopy/LacOS assignment under A0.1 without forced interruption; do not endlessly extend legacy work or replenish the legacy queue. Integrate the master architecture, move native Plasma work to its correct branch, and deliver a genuinely functioning Canopy Classic desktop. Time-box investigations and proceed with implementation when adequately supported. Maintain a continuously working development baseline, protect host responsiveness and preserve every existing security, performance, visual, accessibility, licensing and FOSS requirement.

Do not respond with another plan and stop. Create or reconcile the durable execution backlog, assign eligible work, implement, test, independently review, integrate, verify the working build, and repeat autonomously. Only genuine external blockers or explicitly owner-gated decisions should require escalation; unrelated authorized engineering continues.

Execute immediately.

---

## Part D — Previous master owner handoff (November 27)

Included for continuity with project-scope clarifications. Apply current priorities, project boundaries and live status under Part A.

# FINAL MASTER OWNER DIRECTIVE — CANOPY & LACOS
## November 27, 2026

I authorize the complete master owner directive and associated engineering requirements committed to GitHub.

**Authoritative master directive:**

https://github.com/DevTunaSoft/Canopy/blob/feature/plasma6-pivot-contract-20261127/docs/MASTER_OWNER_DIRECTIVE.md

**Associated pull request containing all 15 updated governing documents:**

https://github.com/DevTunaSoft/Canopy/pull/722

Latest verified revision:

`035fa9c2d00e6f8a0dde7ca70036049010ac436b`

Read the entire master directive and all associated documents. Do not omit, weaken or summarize away any requirements.

This historical handoff is retained for continuity. Revision 3, especially Parts A and B and the completion rule A0.1, supplies the controlling current authority; apply the handoff only consistently with that authority and the preserved safeguards.

## IMMEDIATE EXECUTION REQUIREMENTS

1. Allow currently assigned Canopy/LacOS agents to finish existing assignments on their appropriate authorized branches before reassignment, under A0.1 and its narrow exceptions. Only legacy-assigned agents finish on the legacy branch; native Plasma agents continue native work. Use idle or naturally freed workers for new priorities; no all-worker barrier.
2. Complete implementation, debugging, testing, independent review, commits, pushes and eligible integration of current work.
3. Preserve all existing engineering, artwork, documentation, branches, pull requests, tests and historical evidence.
4. Archive the final legacy integration revision. Do not discard existing work.
5. Maintain a maximum of eight concurrent Canopy/LacOS subagents plus Hermes (nine project roles total), as defined in A0. Exclude agents working exclusively on other Hermes projects. Reduce only this project's concurrency when necessary to protect shared host responsiveness; do not change global or unrelated project workforce settings.
6. Independently review PR #722 and integrate it into the designated Plasma integration branch after applicable verification requirements pass.
7. Reconcile Canopy/LacOS repository instructions, historical directives, project-specific persistent Hermes instructions, supervisor configurations, task queues, agent prompts, CI workflows and automatic recovery mechanisms. Ensure obsolete instructions cannot override the new direction.
8. Transition Canopy to native KDE Plasma 6, Qt 6/QML, KDE Frameworks 6 and KWin.
9. Prioritize a genuinely functional Canopy Classic desktop. Reuse existing engineering and mature upstream KDE functionality wherever possible.
10. Validate Fedora Kinoite as the leading LacOS immutable foundation candidate. Preserve direct upstream operating system, security, kernel, driver and software updates independently of our development infrastructure.
11. Retain Kubuntu LTS, KDE neon and Linux Mint as appropriate development, compatibility and comparison environments.
12. Implement the complete immutable operating system architecture, atomic updates, recovery, rollback, backup and application isolation requirements in the master directive.
13. Progressively implement all approved application ecosystems, including Flatpak, APT, Pacman, DNF/RPM, Podman and the additional prioritized compatibility options.
14. Develop the unified LacOS Software Center using mature upstream technology wherever practical.
15. Conduct comprehensive research into all relevant current and historical Zorin OS releases, editions, free layouts and Pro-exclusive layouts. Use legitimately accessible materials and respect licensing.
16. Implement the complete Canopy Desktop Experience Library:
    - Classic
    - Modern
    - Heritage
    - Flow
    - Lite
    - Studio
    - Cloud
    - Touch
    - Unlimited future Shell Packs and layout variations.
17. Maintain one compositor, one shared desktop services stack and a common Canopy Core. Validate live presentation switching without losing running applications or user work.
18. Preserve the approved Alpine Lake wallpaper, original icons, Tux branding, premium visual identity and all existing visual quality requirements.
19. Follow the authorized autonomous GitHub integration policy. Once the native Plasma baseline passes applicable transition gates, independently reviewed and verified development may merge into protected main without repeatedly requesting owner permission.
20. Maintain existing named PR holds, branch protections, security requirements, final visual acceptance and owner approval for public releases.

## NON-NEGOTIABLE REQUIREMENTS

- Everything first-party is free and open source.
- No paid editions, subscriptions, paywalls or feature restrictions.
- No advertising or mandatory telemetry.
- No mandatory online accounts.
- Clean, modular, maintainable code.
- Extremely low RAM, CPU and GPU consumption.
- Incremental shell memory target of no more than 200 MiB PSS, with an aspirational target below 100 MiB.
- Average idle shell CPU target of no more than 1% of one core, with an aspirational target below 0.1%.
- Event-driven architecture.
- Minimal background services.
- No unnecessary polling.
- No duplicated services or compositors.
- Lazy initialization and bounded caches.
- Five performance profiles plus Auto Mode.
- Secure defaults and accessibility.
- Read-only immutable operating system core.
- Verified atomic updates and rollback.
- Independent upstream update continuity.
- Public engineering provenance and licensing compliance.
- Independent quality assurance.
- Actual compiled runtime evidence.
- Reproducible builds.
- Continuous GitHub commits and verified remote checkpoints.
- Automatic recovery from interrupted engineering tasks.

Routine supported upstream security updates must not be delayed by owner release approval.

## AUTONOMOUS EXECUTION

Continue autonomously through implementation, testing, debugging, remediation, independent review, integration and recovery.

Keep agents productive whenever eligible independent work exists.

Do not:

- Abandon current assignments.
- Overwhelm the host computer.
- Duplicate engineering.
- Accumulate verified work indefinitely in draft PRs.
- Stop merely because an agent completed a task or a milestone was reached.
- Substitute excessive documentation or synthetic validators for actual product functionality.
- Claim completion without verified evidence.
- Allow the expanded LacOS roadmap to delay the first functioning Canopy Classic desktop.

Report actual progress, exact commit SHAs, direct GitHub links, test results, runtime screenshots, resource measurements, security findings and genuine blockers.

Freeze unnecessary architectural scope expansion and concentrate on product completion.

Our responsibility is to maintain Canopy and the distinctive LacOS experience, not unnecessarily maintain an entire Linux software ecosystem.

Reuse mature open-source technology. Protect user freedom. Preserve upstream maintenance independence.

Finish what is currently underway, preserve everything we have accomplished, and execute the complete master directive continuously.

Begin immediately.

---

## Final execution instruction

Execute Part A immediately, preserving A0.1 as the first scheduling rule and the safeguards in Part B. Apply Part C consistently; Part D is historical continuity only. Let active workers finish, use available capacity for integration, reconcile project-specific durable instructions once, maintain the working build, continue through the authorized milestone backlog, and escalate only genuine external blockers or expressly owner-gated decisions. Do not respond with another plan and stop.
