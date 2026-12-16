# Canopy / LacOS — Authoritative Owner & Hermes Execution Directive

**Proposed controlling directive — 2026-11-30.** This document consolidates the currently recoverable owner requirements, approved product direction, engineering rules, release gates and open audit findings. It replaces dependence on Windows-local directive files and supersedes conflicting historical operational wording only after owner acceptance. It does not approve a release, visual change, named hold, or merge to `main`.

**Scope:** Canopy and LacOS only. Hermes may work on other projects; this document must never change global Hermes settings, other project queues, or other project workforce limits.

## 1. Authority, precedence and truthfulness

1. The owner's latest explicit instruction in the current project conversation controls. This file is the repository-backed operational source of truth once accepted.
2. `AGENTS.md`, `docs/AGENTS_WORKFORCE.md`, `docs/ROADMAP.md`, `docs/MASTER_OWNER_DIRECTIVE.md`, older supplemental directives, PR descriptions and historical reports are supporting material. Where they conflict with this accepted directive, this directive wins; preserve historical evidence and mark stale statements `SUPERSEDED_POINT_IN_TIME`, do not silently erase history.
3. No directive, PR, test, synthetic model, CI run or merged module proves user-visible functionality unless the required behavior was exercised in its intended environment.
4. Every status must be one of: `PASS`, `FAIL`, `BLOCKED`, `NOT_RUN`, `SYNTHETIC`, or `CI-SCOPED`, with exact commit SHA, environment, command, result and evidence location. Never promote synthetic or CI-scoped evidence into native desktop, guest, release or visual acceptance.
5. Maintain one rolling, evidence-backed findings register and one dependency-aware delivery backlog. Keep approximately 50 meaningful, executable work items when justified; every item needs outcome, acceptance criteria, dependencies, owner/agent, status, branch/head SHA, tests and evidence. Do not pad task counts or create validators just to create activity.
6. If a requirement is genuinely undecided, record it as an explicit decision gate with options and evidence needed. Do not convert a candidate, suggestion or historical statement into an owner decision.

## 2. Product identity and goals

### Canopy

Canopy is an independently usable Linux desktop shell, not a new operating system. Its official tagline is **“The Familiar Feel. The Freedom of Linux.”**

- **Canopy Classic** is the first priority: a premium, macOS-familiar desktop experience.
- **Canopy Modern** is the next first-party experience: a polished Windows 10/11- and Zorin-informed desktop.
- Additional experiences may follow through Shell Packs; do not impose a two-pack ceiling.
- Canopy must remain usable on supported conventional Plasma desktops without requiring LacOS.
- First-party Canopy software, packs, layouts, profiles and features are free and open source. No paid tiers, unlocks, subscriptions, activation, advertisements, mandatory accounts or mandatory telemetry.

### LacOS

LacOS is a separate, future immutable Linux distribution/product that may integrate Canopy. It is not Canopy's identity and is not currently a released OS. Canopy and LacOS must remain separately understandable, buildable and supportable. Do not make Canopy depend on LacOS-only services or a custom LacOS image.

## 3. Desktop architecture and current platform direction

1. The approved engineering direction is native **KDE Plasma 6 / KWin, Qt 6, QML, C++ and KDE Frameworks 6 (KF6)**. Use upstream Plasma/KDE facilities and APIs wherever practical.
2. Reuse upstream window/task models, panels/containments, launcher, notifications, system tray, network, Bluetooth, audio, power, lock, display, accessibility, session, snapping and menus where supported. Extend through supported APIs; avoid unnecessary forks.
3. One compositor owns the session. One shared core owns app/window identity, settings, lifecycle, notifications, accessibility and system-service integration. Never start duplicate compositors, duplicate desktop daemons, duplicate app indexes or parallel background stacks to support another pack.
4. **Kubuntu 26.04 LTS** is the reference development/acceptance guest. **KDE neon** is an upstream compatibility lane, not an assumed production base. Retain the existing Mint VM as a comparison/legacy compatibility environment; do not treat old Mint/Cinnamon prototype evidence as native Plasma acceptance.
5. Complete a functioning native Classic vertical slice before broad Modern or distribution work: session start, visible desktop, real app discovery/launch/focus, running-app dock/task behavior, menus, windows/workspaces, system controls, keyboard/accessibility, clean shutdown and recovery.
6. Keep a migration inventory of existing modules as `reuse`, `port`, `replace`, `reference` or `defer`, including upstream API, licensing, ownership and test evidence. Port only verified reusable behavior; do not blindly copy whole branches or duplicate modules.

## 4. LacOS foundation — evidence-gated, not locked

The preferred investigation is a **minimal Ubuntu LTS / Ubuntu-immutable route**, with **Fedora Kinoite** as a serious alternative. The final production base and deployment backend are not yet selected. Do not repeat older wording that declares Fedora Kinoite already selected, nor assume Ubuntu LTS is proven.

Compare at least:
- Minimal Ubuntu LTS image-based/immutable options and their actual update, security, recovery and Plasma support.
- Fedora Kinoite / rpm-ostree or bootc-based deployment and its supported lifecycle.
- Relevant alternatives only where they offer a material advantage (e.g. Kalpa, Vanilla OS/ABRoot/APX, blendOS); avoid endless platform research without a decision test.

Use the same hardware/workload and a documented scorecard: upstream maintenance capacity, security lifecycle and patch latency, kernel/driver/GPU support, Plasma/KDE compatibility, Secure Boot, rollback/recovery, app ecosystem, resource use, upgrade burden, project inactivity resilience and ability to fall back to stock upstream Plasma.

Prefer official upstream images/deployments and their update pipeline. Canopy/LacOS must not become unable to receive upstream security updates because a project website, GitHub, package server, signing service or developer machine is unavailable. Simulate at least 12 months of project inactivity/repository outage as a continuity test; this is a scenario test, not a mandatory 12-month elapsed wait.

## 5. Immutable system, updates and recovery requirements

Production LacOS must have a genuinely read-only, versioned system core (including `/usr` and merged binaries/libraries), not chmod-only immutability. Keep `/home`, `/var` and necessary configuration state persistent and appropriately separated. Ordinary app installation must not mutate the booted core.

Required design and evidence:
- Signed, verified, atomic system deployments; known-good bootable rollback; protected boot artifacts; Secure Boot compatibility.
- Least privilege, mandatory access controls, optional disk encryption, key rotation and integrity checks.
- Safe handling of invalid signatures, tampering, failed boot, power loss, disk-full, interrupted downloads/upgrades and incompatible state migrations.
- Backup and restore of personal data/configuration, tested separately from OS rollback. System rollback is not a user-data backup.
- Routine supported upstream security updates and emergency security fixes/revocations must not wait for owner approval. Never bypass signature verification or branch protection to ship them.
- A Mint-inspired graphical update/recovery experience is a product goal, but reuse mature upstream update/recovery mechanisms rather than inventing a second updater without evidence.

Do not claim immutable deployment, secure boot, rollback, backup restoration or disaster recovery until exercised on a real guest with logs and recovery evidence.

## 6. Application ecosystems and software management

The long-term unified, source-aware software experience must support these priority tiers:

- **P0:** Flatpak/Flathub; APT/DEB (Ubuntu/Debian); Pacman (Arch); DNF/RPM (Fedora); rootless Podman/OCI.
- **P1:** AppImage, Wine/Bottles, Steam/Proton and PWA.
- **P2:** AUR, Snap, Nix/Nixpkgs, Zypper/openSUSE and Alpine APK.
- **P3:** Waydroid/Android, Homebrew and additional ecosystems where justified.

These are support goals, not claims that execution already works. Keep foreign package managers in separate compatible environments with independent databases; never mix foreign repositories into the host, overwrite host libraries or perform partial Arch upgrades. Use rootless/on-demand containers and mature tooling (evaluate Distrobox/APX/Toolbx/Discover) without pretending containers automatically provide a complete security sandbox. Do not run a permanent container service just to advertise package options.

The unified UI/CLI should search, identify source, install, update, remove, launch, show permissions/storage/architecture/compatibility and report errors. Never silently substitute a package source or confuse same-named packages. Host drivers and system services require curated, signed native deployment, not arbitrary scripts or container export into the immutable core. Verify each ecosystem with actual install/update/remove, GUI launch, interruption, isolation, no-host-mutation and recovery tests.

## 7. Shell Packs and desktop experience library

Classic and Modern are the first Shell Packs, not a fixed limit. Future packs may include Heritage, Flow, Lite, Studio, Cloud, Touch and other original experiences. Research Zorin's real layout catalog and other desktop patterns for behavior and onboarding, not for copying proprietary artwork or branding.

One versioned Shell Host owns session/window/compositor integration, app launching, notifications, settings, accessibility, power/lock state and recovery. Packs own presentation, original artwork and per-pack preferences. Use a stable typed capability API; toolkit-neutral interfaces or IPC adapters require independent design and resource/security validation.

Target live in-session switching between compatible packs while preserving applications, windows and user work. If a compositor/session change makes that unsafe, clearly offer a logout/login transition. Switching must be transactional: validate trusted pack/API, prepare, activate, verify, dispose old resources; on failure restore the prior usable presentation. Inactive packs unload subscriptions/resources and do not keep a second desktop service stack alive.

Metadata validation is not a runtime loader, signature check, sandbox, permission enforcement or approval to execute community QML. Do not execute untrusted pack code until provenance/signing, isolation and capability enforcement are proven. No marketplace or community execution claim before those gates pass.

## 8. Visual identity, artwork and accessibility

Preserve the approved Canopy identity and user-supplied artwork. The approved alpine lake wallpaper is the master; preserve the eight approved original dock icons, Tux launcher identity, centered floating dock and top menu bar. Integrate supplied assets; do not invent replacement wallpapers/icons, use copied proprietary artwork, or change approved artwork or established GUI geometry without explicit authorization.

Polish must be premium and coherent, not cheap/dark or effect-heavy. Keep the approved layout and visual proportions. Any authorized refinement must be tightly scoped, reversible, evidence-backed and checked against frozen visual locks. Leave explicitly protected/untouched apps and icon placements alone unless the owner authorizes a specific change. Final visual acceptance remains owner-gated; a screenshot or CI pass is not approval.

Accessibility is a release requirement, not a late add-on: keyboard-only operation, focus order, accessible names/states, real screen-reader/AT-SPI behavior, contrast, text scaling, reduced motion, HiDPI/fractional scaling, RTL/locales and usable pointer/touch targets. Static source contracts are not screen-reader evidence.

## 9. Performance and quality

Build a low-resource, event-driven desktop: lazy initialization, bounded caches/queues, explicit invalidation, no idle polling, no unnecessary services, no duplicate work, graceful GPU/software-rendering fallback.

Maintain five user-selectable performance profiles plus Auto Mode and per-feature overrides. Do not strip essential functionality or accessibility to improve a benchmark.

Current engineering budgets from the owner architecture are initial limits/targets, not verified results: incremental shell-owned idle PSS <=200 MiB and average shell-owned CPU <=1% of one core over a five-minute idle measurement; stretch goals are <100 MiB and <0.1%. Measure the real shell and helper processes on the reference guest; report compositor/system exclusions, GPU cost, wakeups, frame-time distribution, startup, I/O, power and memory growth. Do not mix Windows offscreen or synthetic measurements with real Linux desktop results.

Test low-end 4 GB guests and representative hardware. Compare stock Plasma/reference distro and Canopy on identical hardware/workloads. A 24-hour soak is not a universal completion gate. Use risk-based bounded stress, repeated transitions and fault-injection campaigns with clear stop criteria; extend duration only when evidence justifies it.

## 10. Security, FOSS and supply chain

Use least privilege, safe desktop-entry/Exec handling, bounded and versioned IPC, secret redaction, trusted source policies, path/symlink/TOCTOU defenses and fail-closed error handling. No secrets or private data in logs, commits, issues or public evidence.

Verify licenses, notices, SBOM, provenance and redistribution rights for all shipped code, assets, packages and archives. Do not assume publicly visible material is reusable. All first-party Canopy/LacOS features remain free and open source. Third-party commercial apps may be optional; do not bypass their licensing or access controls.

## 11. Hermes workforce and autonomous operation

- This directive applies only to Canopy/LacOS. Do not change global Hermes settings or the capacity/queues of other projects.
- Maximum **8 active Canopy/LacOS subagents plus Hermes**. This is a ceiling, not a quota; no minimum workforce. Count active project workers, not queued/inactive sessions. Throttle below the cap when the host or gateway is under load.
- Let healthy current assignments finish on their authorized branch/worktree before applying a new cap, priority or reassignment. Do not interrupt, cancel, restart, reassign or move active work just to reorganize. Exceptions: genuine external blocker, unrecoverable stall, security/safety incident, resource emergency or demonstrably duplicate/obsolete work. Preserve commits/evidence and checkpoint; never mark incomplete work complete.
- Use isolated worktrees, exact file ownership, non-overlapping assignments and explicit dependencies. One agent does not approve its own work; use independent review. Serialize heavy builds, full suites and interactive VM operations.
- Use an exclusive guest lease with owner, heartbeat and recovery checkpoint for VM session, install/uninstall, display changes, suspend/resume and session restart. A timeout is incomplete, never a pass.
- Routine safe investigation, implementation, dependency installation on the authorized development PC, testing, documentation and GitHub operations do not require repeated permission. Do not modify the host OS destructively, expose credentials, or change unrelated projects.
- Keep durable remote checkpoints and handoff notes so work can recover if the PC or local agent state fails. Do not require the owner to repeatedly type “continue”.

## 12. Engineering workflow and PR discipline

Use **BREAK → REPRODUCE → DIAGNOSE → FIX → REGRESSION → INDEPENDENT REVIEW → INTEGRATE → VERIFY** for defects and changes.

1. Read this directive, `AGENTS.md`, relevant architecture/quality docs, current branch state, open PRs/issues, task backlog and tests before assigning work.
2. Select the highest product-impact dependency-ready task. Check for existing implementation, duplicate PRs, successor branches and dependencies before starting a new branch.
3. Prioritize making the native desktop work over producing standalone synthetic validators, reports, commits or PRs.
4. Keep changes cohesive. Reuse an existing scoped PR where appropriate; consolidate related work when safe. Do not create one PR per tiny helper or test.
5. A draft PR is a temporary state, not a storage destination. Promote verified work to ready when exact-head checks, dependencies, conflict/ancestry review and independent review are complete. Keep genuinely incomplete, visually blocked or runtime-unverified work clearly marked as such.
6. Do not merge automatically. Do not merge to `main` without explicit owner authorization, required branch protection, all release gates and a distinct required approval. Development integration is permitted only under the owner's standing authorization and the live branch protection/check policy; verify that policy at the time of action. Do not self-approve, impersonate reviewers, bypass protections or force-push shared branches.
7. After every authorized integration merge, run the required post-merge regression at the exact resulting head. Do not impose a circular requirement to run post-merge tests before the merge that creates the tested commit.
8. Reconcile and close a duplicate/superseded PR only after proving its unique work is preserved, successor coverage is complete and evidence/branches are recoverable. Never close based on title similarity alone.
9. Report completed functionality, not activity. A feature is complete only when implemented, integrated into its intended runtime, tested in the intended environment, and supported by reproducible evidence.

### Current GitHub policy facts to re-check before action

The 2026-11-29 PR #798 record reports the native Plasma development integration branch had strict required checks `foundation`, `qt-evidence`, `fake-gio-launch-fixture`, with `required_approving_review_count=0`; `main` still required one approving review. These are dated facts, not permanent assumptions. Re-query live branch protection before each integration action. No automatic merge is authorized by this statement.

## 13. Required testing and release gates

### Native Classic acceptance

- Real Kubuntu 26.04 guest session starts, stops and recovers without damaging the host or replacing the user's normal desktop.
- Compiled native Plasma/KWin integration, real app launch/focus/task model, dock, menu, window/workspace behavior, notifications/system tray and controls work.
- Actual screenshots at 1920x1080, 1200x750 and 760x500 plus HiDPI/fractional/multi-monitor cases; preserve original approved assets.
- Keyboard-only and real AT-SPI/screen-reader tests; contrast, scaling and reduced-motion behavior.
- Five-minute real shell-owned PSS/CPU, GPU/wakeup/frame-time measurements; repeated launch/close and session lifecycle memory checks.
- Install/uninstall, suspend/resume, lock/unlock, monitor attach/detach, crash recovery and rollback/fallback tests.

### LacOS acceptance

- Base choice justified by comparative evidence; immutable deployment demonstrated, not merely documented.
- Verified atomic update, rollback, Secure Boot, signature failure, power-loss/interrupted-update and data restore tests.
- Actual supported package workflows and isolation for each P0 ecosystem; prove no host-core mutation.
- Project-outage continuity scenario, upstream updates, major upgrade/rebase and stock Plasma fallback.
- Reproducible build, licensing/NOTICE/SBOM/provenance, security servicing and support lifecycle.

No public release or production-ready claim until all applicable P0 gates pass and the owner accepts the final visual/product result.

## 14. Active audit backlog — carry-forward findings 23–35

These are work requirements, not claims of completion. Update each with current owner, branch/head, dependencies, exact test and evidence.

23. **Restore native guest execution.** Repair the guest execution channel and access path using supplied credentials only; maintain exclusive guest lease. Acceptance: read-only guest preflight, command execution, artifact retrieval and clean recovery demonstrated.
24. **Prove the interactive native Classic desktop.** Integrate the actual compiled Plasma 6/KWin vertical slice; no more reliance on pure-Python contracts as product proof. Acceptance: real guest session with app launch/focus, dock/task state, menus, window/workspace behavior and saved screenshots.
25. **Native stress, fault injection and recovery.** Exercise startup/shutdown, crashes, OOM/forced termination, service loss, repeated mode transitions, lock/unlock, suspend/resume, display changes, disk-full and interrupted operations. Acceptance: deterministic scenarios, recovery result, no data loss/orphans, regression tests and evidence. No arbitrary 24-hour gate.
26. **Wire the Shell Pack lifecycle into the real desktop.** Connect prepare/apply/verify/rollback to host lifecycle, permissions and resource cleanup. Acceptance: repeated A→B→A with running apps/windows preserved where supported, failure rollback, inactive pack unload and no duplicate services.
27. **Resolve LacOS multi-ecosystem PR #764.** It is a bounded read-only capability map with synthetic tests; its own report says runtime and guest acceptance are blocked/not run. Acceptance: verify exact head, ownership, CI collection, dependency/authorization gaps and real guest execution plan before integration.
28. **Reconcile display and suspend/resume successors.** PR #758 is closed unmerged and its report says no compiled adapter consumed its contract; #757 merged 2026-12-04 (merge `f8063f4f`, PR head `57180d9a`); its read-only M4 contract is present at the integration head; real native suspend/resume remains `BLOCKED_NOT_RUN`. Identify the true successor and implement one compiled KWin/KScreen/logind path, not parallel contracts. Acceptance: real monitor and suspend/resume guest tests.
29. **Resolve accessibility overlaps and evidence.** Reconcile #752/#755 and related Classic a11y work by changed-file/hunk ownership; do not duplicate fixes. Acceptance: exact-head checks, actual AT-SPI/screen-reader evidence, keyboard and focus behavior; static tests alone do not pass the gate.
30. **Close the approved-visual evidence chain.** Verify #793/#796 and related successors against the actual approved masters, hashes and real compiled captures. Preserve the alpine master and eight icons. Acceptance: byte-exact provenance, actual desktop screenshots and explicit owner visual acceptance; no invented or altered artwork.
31. **Measure real performance budgets.** Obtain five-minute native shell-owned PSS/CPU and relevant GPU/wakeup/frame metrics on the reference guest, including process ownership/exclusions. Acceptance: reproducible baseline, target comparison and leak/repeat-use evidence.
32. **Exact-head QA and post-integration verification.** Verify every check at the exact PR head and every regression at the exact integration head. Separate CI, synthetic, Windows offscreen and native guest evidence. Acceptance: immutable evidence manifest with commit SHAs, commands, results and logs.
33. **Remove stale operating instructions.** Reconcile old 4/5-worker floors, old 10/12/15 caps, stale branch names, one-human-review blocker on development branches, draft-only language and arbitrary 24-hour soak instructions. Preserve history as superseded. Acceptance: one clear policy in this file and short pointers in agent entry docs.
34. **Make LacOS operations real.** Move beyond capability declarations: verify package manager execution, signatures, install permissions, isolated environments, immutable deployment, atomic update/rollback, backup/restore and upstream continuity in real guests.
35. **Make the directive and delivery plan durable.** Store the accepted authority in GitHub (not only a Windows path), link it from agent entry points, and keep a recoverable task ledger with roughly 50 meaningful ready-to-work items, acceptance criteria, dependencies, owners, exact SHAs and evidence. Acceptance: a fresh Hermes session can resume from GitHub alone.

## 15. Current repository snapshot — 2026-11-30, re-query before action

- The Rev3 Plasma instruction reconciliation (#765) and Classic instruction reconciliation (#766) are merged into their respective development integration branches, not `main`. `main`'s README still contains older Mint-based language; the Plasma integration README reflects the newer native Plasma/immutable LacOS direction.
- PR #798 is merged and records the native integration branch's required checks and zero required approving reviews at that time; `main` still required one approval at that time. Re-query live protection.
- At least 100 open PRs and at least 100 open draft PRs were returned by GitHub search (the connector returns a maximum of 100 per query; exact totals were not exposed). This is a backlog warning, not a precise count.
- The c100 batch PRs #811–#818 and #820 are CLOSED and superseded by #821 (`feat/c100-consolidated-integration-20261129`, head `120dbd5`, holding all 100 c100 tasks; #821 is open). Their descriptions report pure-stdlib modules/tests; do not equate them with native desktop integration. The consolidated tree's full suite reports 5531 tests run, 0 failures, 52 skipped.
- #764 remains open with real runtime/guest work not run; #757 merged 2026-12-04; its read-only M4 contract is present at the integration head and real native suspend/resume remains `BLOCKED_NOT_RUN`; #752/#755 are open and still lack real AT-SPI evidence; #793/#796 are open drafts pending visual/evidence work.
- #758, #801, #802 and #805 are closed unmerged at the last query. Inspect their unique work and successor coverage before deciding whether to recover, replace or archive them.
- Named holds #151, #278 and #279 remain binding. Do not promote, close, modify or merge them without explicit owner authorization.
- Historical counts, branch tips, CI runs, PR statuses and branch protections are point-in-time facts. Re-query before any action.

## 16. Immediate execution order

1. Publish and accept this repository-backed directive; update `AGENTS.md`, `docs/AGENTS_WORKFORCE.md` and `docs/ROADMAP.md` to point here and remove active contradictions.
2. Recover the native guest execution path and establish a repeatable guest lease/preflight.
3. Integrate the real native Classic vertical slice and test it in Kubuntu 26.04.
4. Reconcile the open PR stack by dependency and exact changed-file ownership; prioritize working product behavior over synthetic validator expansion.
5. Complete native display, suspend/resume, accessibility, fault/recovery and performance gates.
6. Execute the LacOS base comparison and then the immutable/package/update/recovery vertical slice.
7. Build Modern only on the shared proven host; then implement and stress-test Shell Pack switching.
8. Keep `main`, public release and final visual acceptance owner-gated.

**Definition of done:** the intended feature works in its real target environment, is integrated into the product, passes applicable regression/security/accessibility/performance checks, and has exact-head evidence. A commit, PR, passing unit test, synthetic report or green CI check by itself is never completion.
