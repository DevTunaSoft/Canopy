# CDX — Authoritative Owner & Hermes Execution Directive

**ACTIVE — owner-authorized December 16, 2026.** Effective immediately and until completion or an explicit later owner amendment. This is the single repository-backed operational authority; [the living execution handoff and queue](docs/EXECUTION_HANDOFF_AND_TASK_QUEUE.md) supplies the actionable requirements and evidence ledger. This revision incorporates the [PC 1 takeover](https://github.com/DevTunaSoft/Canopy/issues/1378#issuecomment-7751772910) and [#1380 icon/dock release blocker](https://github.com/DevTunaSoft/Canopy/issues/1380), replaces prior conflicting execution policies and project-local memory, and preserves their nonconflicting technical requirements and historical evidence. [Previous authority revision](https://github.com/DevTunaSoft/Canopy/blob/d54f51c8a9b184f061ae2cede687d29ed4db4f8c/CANOPY_HERMES_AUTHORITY.md) is historical.

**Scope:** Canopy Desktop Experience (CDX; repository DevTunaSoft/Canopy), including both Cupertino (former Classic) and Redmond (former Modern), shared core and shell packs. LacOS-related requirements retained below are separate prospective distribution requirements, not a condition for standalone CDX delivery or authority to divert CDX workers to other projects. Never change global Hermes settings or other project queues. Current CDX integration: `integration/canopy-plasma6-20261127`; never `main` without owner authorization.

## 1. Authority, precedence and truthfulness

1. The owner's latest explicit instruction in the current project conversation controls. This file is the repository-backed operational source of truth; the linked backlog is the single work register. The latest explicit owner amendment prevails; workers must not use conflicting old memory, local files, PR text, archives, or prompts as operational authority.
2. `AGENTS.md`, `docs/AGENTS_WORKFORCE.md`, `docs/ROADMAP.md`, `docs/MASTER_OWNER_DIRECTIVE.md`, older supplemental directives, PR descriptions and historical reports are supporting material. Where they conflict with this accepted directive, this directive wins; preserve historical evidence and mark stale statements `SUPERSEDED_POINT_IN_TIME`, do not silently erase history.
3. No directive, PR, test, synthetic model, CI run or merged module proves user-visible functionality unless the required behavior was exercised in its intended environment.
4. Every status must be one of: `PASS`, `FAIL`, `BLOCKED`, `NOT_RUN`, `SYNTHETIC`, or `CI-SCOPED`, with exact commit SHA, environment, command, result and evidence location. Never promote synthetic or CI-scoped evidence into native desktop, guest, release or visual acceptance.
5. Maintain one rolling, evidence-backed findings register and one dependency-aware delivery backlog. Maintain a rolling target of up to 200 genuine non-overlapping outstanding work items when justified; replenish from actual gaps, not invented work; every item needs outcome, acceptance criteria, dependencies, owner/agent, status, branch/head SHA, tests and evidence. Do not pad task counts or create validators just to create activity.
6. If a requirement is genuinely undecided, record it as an explicit decision gate with options and evidence needed. Do not convert a candidate, suggestion or historical statement into an owner decision.

## 2. Product identity and goals

### Canopy

CDX (Canopy Desktop Experience) is an independently usable Linux desktop shell, not a new operating system. Its official tagline is **“The Familiar Feel. The Freedom of Linux.”**

- **Cupertino** (legacy Classic source names may remain) is a premium, macOS-familiar desktop experience.
- **Redmond** (legacy Modern source names may remain) is a polished Windows- and Zorin-informed desktop. Complete both; parallelize independent work with one shared host, not a second service stack.
- Additional experiences may follow through Shell Packs; do not impose a two-pack ceiling.
- Canopy must remain usable on supported conventional Plasma desktops without requiring LacOS.
- First-party Canopy software, packs, layouts, profiles and features are free and open source. No paid tiers, unlocks, subscriptions, activation, advertisements, mandatory accounts or mandatory telemetry.

### LacOS

LacOS is a separate, future immutable Linux distribution/product that may integrate Canopy. It is not Canopy's identity and is not currently a released OS. Canopy and LacOS must remain separately understandable, buildable and supportable. Do not make Canopy depend on LacOS-only services or a custom LacOS image.

## 3. Desktop architecture and current platform direction

1. The approved engineering direction is native **KDE Plasma 6 / KWin, Qt 6, QML, C++ and KDE Frameworks 6 (KF6)**. Use upstream Plasma/KDE facilities and APIs wherever practical.
2. Reuse upstream window/task models, panels/containments, launcher, notifications, system tray, network, Bluetooth, audio, power, lock, display, accessibility, session, snapping and menus where supported. Extend through supported APIs; avoid unnecessary forks.
3. One compositor owns the session. One shared core owns app/window identity, settings, lifecycle, notifications, accessibility and system-service integration. Never start duplicate compositors, duplicate desktop daemons, duplicate app indexes or parallel background stacks to support another pack.
4. **Kubuntu 26.04 LTS** is the reference development/acceptance guest. **KDE neon** is an upstream compatibility lane, not an assumed production base. Mint/Cinnamon are retired development and acceptance targets; archival evidence is historical only. Provision a real Linux Plasma 6/KWin session on PC 1.
5. Prioritize a functioning native Cupertino vertical slice and permit independent Redmond work against the shared host: session start, visible desktop, real app discovery/launch/focus, running-app dock/task behavior, menus, windows/workspaces, system controls, keyboard/accessibility, clean shutdown and recovery.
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

Preserve original approved asset masters byte-for-byte, including the Alpine Lake wallpaper and approved icon artwork; preserve provenance, hashes and rollback. Do not replace, redraw, crop or mutate a protected master or infer final visual approval. The owner expressly authorizes #1380 candidate artwork and technical integration, not destruction of masters. Use legally distinct original artwork without copied proprietary branding. Cupertino may evoke familiar behavior and refine original design; Redmond preserves approved Tux-enhanced directions. Recover exact approved sources, including the separately approved Cupertino Files master; if unavailable, report the gap rather than invent approval. Keep the separate heavily Tux-themed Cupertino candidate sheet unchanged as a possible additional shell, not Cupertino's adopted design.

#1380 is a release blocker. Both shells must support at least 32 icon roles, exact provenance, theme-aware assets, installed-app resolution, efficient fallback, accessibility, scaling and coherent optical quality. Cupertino's factory default eight apps (Files, Browser, Mail, Calendar, Photos, App Launcher, Settings, Terminal), separator, Downloads and Trash are defaults only; both shells must support user-customization and at least 64 pins, including zero. Dock/taskbar settings, persistence, drag/drop, keyboard controls, context menus, safe folders, overflow, multi-monitor, DPI and real launch behavior are mandatory. Detailed acceptance in the living backlog and #1380; final owner acceptance of real compiled visuals is required. Preserve approved geometry/wallpaper and unrelated protected artwork. No mockups or static tests as native visual proof.

Accessibility is a release requirement: keyboard-only operation, focus order, accessible names/states, real screen-reader/AT-SPI behavior, contrast, text scaling, reduced motion, HiDPI/fractional scaling, RTL/locales and usable pointer/touch targets. Static source contracts are not screen-reader evidence.

## 9. Performance and quality

Build a low-resource, event-driven desktop: lazy initialization, bounded caches/queues, explicit invalidation, no idle polling, no unnecessary services, no duplicate work, graceful GPU/software-rendering fallback.

Maintain five user-selectable performance profiles plus Auto Mode and per-feature overrides. Do not strip essential functionality or accessibility to improve a benchmark.

Current engineering budgets from the owner architecture are initial limits/targets, not verified results: incremental shell-owned idle PSS <=200 MiB and average shell-owned CPU <=1% of one core over a five-minute idle measurement; stretch goals are <100 MiB and <0.1%. Measure the real shell and helper processes on the reference guest; report compositor/system exclusions, GPU cost, wakeups, frame-time distribution, startup, I/O, power and memory growth. Do not mix Windows offscreen or synthetic measurements with real Linux desktop results.

Test low-end 4 GB guests and representative hardware. Compare stock Plasma/reference distro and Canopy on identical hardware/workloads. A 24-hour soak is not a universal completion gate. Use risk-based bounded stress, repeated transitions and fault-injection campaigns with clear stop criteria; extend duration only when evidence justifies it.

## 10. Security, FOSS and supply chain

Use least privilege, safe desktop-entry/Exec handling, bounded and versioned IPC, secret redaction, trusted source policies, path/symlink/TOCTOU defenses and fail-closed error handling. No secrets or private data in logs, commits, issues or public evidence.

Verify licenses, notices, SBOM, provenance and redistribution rights for all shipped code, assets, packages and archives. Do not assume publicly visible material is reusable. All first-party Canopy/LacOS features remain free and open source. Third-party commercial apps may be optional; do not bypass their licensing or access controls.

## 11. Hermes workforce and autonomous operation

- PC 2 is permanently decommissioned; PC 1 Hermes is the sole accountable CDX coordinator and owns all engineering, native Linux/Plasma acceptance, VM, provisioning, screenshots, accessibility, performance, packaging and recovery. No PC 2 waiting, split-host exclusions or stale leases. Recover remote PC 2 branches, PRs, commits and available artifacts by ancestry/evidence, preserve unique work, report inaccessible local-only material, reproduce and correct defects, and reconcile already merged contributions. Keep evidence branch safely preserved; don't blindly merge it.
- Up to **8 actual live CDX subagents plus Hermes**. Fill eligible slots with substantive independent work while resources permit. Count real live workers, not placeholders, queued tasks or completed sessions. Immediately replace completed/blocked workers with dependency-ready work; if fewer than eight, report a concrete reason and actively discover legitimate gaps. Do not pad the queue. No global config changes.
- Finish valid healthy assignments in their isolated worktrees without interruption for reshuffling; exceptions only genuine blocker, stalled/dead worker, security/safety, resource emergency or duplicate/obsolete work. Preserve checkpoints and explicitly return/reclaim ownership. One task/worker, exclusive paths, dependency-aware handoff, independent review, no self-approval. Hermes can assign routine work directly; no owner dispatch approval required.
- Serialize exclusive control of the PC, VM, heavy builds and shared test environment: one at a time with owner, heartbeat, timeout and recovery checkpoint. Independent code/review/research can continue. Do not kill unrelated processes or expose credentials. Routine project tool installation, setup, execution, testing and GitHub operations on PC 1 are authorized; destructive personal-data/host changes and unrelated projects are not.
- Maintain a durable remote checkpoint, task ledger, dependency graph, evidence index and worker/job history. A minute-scale dispatcher/five-minute watchdog or equivalent persistent scheduling must survive restarts, verify real heartbeat/log progress, detect abandoned processes, stale leases, provider 429/rate limits/timeouts, retries/backoff/failover, recover partial commits and requeue safely. No duplicate worker/supervisor, orphaned process, fake busywork or unbounded retry. Use available approved providers; OpenCode is an LLM provider, not a required separate orchestrator.
- Replenish continuously from the eight backlog workstreams, current roadmap, verified runtime gaps, open issues and PR dispositions up to 200 genuine outstanding tasks. A finished wave, report, PR, test, milestone or empty queue is NOT completion. If one lane blocks, continue unrelated work and pursue practical alternatives. If truly no eligible work exists, explicitly prove which remaining requirements are blocked and report the smallest owner decision; keep monitoring and dispatch automatically when available.
- At startup and each recovery, fetch live integration HEAD, read this file and the backlog, reconcile local memory, scheduler, queue, reporter and worker prompts; verify actual active workers and first actions. Update durable GitHub task/evidence records so a clean machine can resume without local-memory dependence. Post hourly evidence-based status on #1378 and #1380 as applicable; see backlog format. Execute, do not merely acknowledge.

## 12. Engineering workflow and PR discipline

Use **BREAK → REPRODUCE → DIAGNOSE → FIX → REGRESSION → INDEPENDENT REVIEW → INTEGRATE → VERIFY** for defects and changes.

1. Read this directive, `AGENTS.md`, relevant architecture/quality docs, current branch state, open PRs/issues, task backlog and tests before assigning work.
2. Select the highest product-impact dependency-ready task. Check for existing implementation, duplicate PRs, successor branches and dependencies before starting a new branch.
3. Prioritize making the native desktop work over producing standalone synthetic validators, reports, commits or PRs.
4. Keep changes cohesive. Reuse an existing scoped PR where appropriate; consolidate related work when safe. Do not create one PR per tiny helper or test.
5. A draft PR is a temporary state, not a storage destination. Promote verified work to ready when exact-head checks, dependencies, conflict/ancestry review and independent review are complete. Keep genuinely incomplete, visually blocked or runtime-unverified work clearly marked as such.
6. Automatically integrate complete, independently reviewed PRs into `integration/canopy-plasma6-20261127` when all applicable exact-head checks, conflict/ancestry and dependency gates, live protection and specific owner holds permit. Promote ready work rather than leaving it in draft; no progress-only PRs. Verify current protection before each merge, including Rust/pin checks when applicable. Do not merge to `main` or publish a release without explicit owner authorization and required approvals/release gates. Do not self-approve, impersonate reviewers, bypass protections or force-push shared branches.
7. After every authorized integration merge, run the required post-merge regression at the exact resulting head. Do not impose a circular requirement to run post-merge tests before the merge that creates the tested commit.
8. Reconcile every duplicate/superseded PR; propose closure with proof its unique work is preserved, successor coverage is complete and evidence/branches are recoverable. Closing superseded PRs by disposition remains owner-reserved under #1378; retain named holds #151/#278/#279. Never close based on title similarity alone.
9. Report completed functionality, not activity. A feature is complete only when implemented, integrated into its intended runtime, tested in the intended environment, and supported by reproducible evidence.

### Current GitHub policy facts to re-check before action

The 2026-11-29 PR #798 record reports the native Plasma development integration branch had strict required checks `foundation`, `qt-evidence`, `fake-gio-launch-fixture`, with `required_approving_review_count=0`; `main` still required one approving review. These are dated facts, not permanent assumptions. Re-query live branch protection before each integration action. The standing December 15–16 owner authorization permits verified integration auto-merges; the historical policy facts alone do not authorize a merge.

## 13. Required testing and release gates

### Native CDX acceptance (both shells)

- Real Kubuntu 26.04/Plasma 6 guest session on PC 1 starts, stops and recovers without damaging the host or replacing the user's normal desktop.
- Compiled native Plasma/KWin integration, real app launch/focus/task model, dock, menu, window/workspace behavior, notifications/system tray and controls work.
- Actual compiled screenshots for both shells at 1920x1080, 1200x750 and 760x500 plus HiDPI/fractional/multi-monitor cases; #1380 pin counts 0/4/8/12/16/24/32/64 and overflow, icon contact sheets and crops; preserve original approved assets.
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

## 14. Living backlog, evidence and reserved decisions

Use [EXECUTION_HANDOFF_AND_TASK_QUEUE.md](docs/EXECUTION_HANDOFF_AND_TASK_QUEUE.md) as the living requirements and restart ledger; the previous findings 23–35 and Nov 30 repository snapshot are preserved in [the historical revision](https://github.com/DevTunaSoft/Canopy/blob/d54f51c8a9b184f061ae2cede687d29ed4db4f8c/CANOPY_HERMES_AUTHORITY.md) and carried forward by outcome in the current backlog. Never treat snapshots as live status. Named holds #151, #278, #279, the T-QA5 protected main.cpp digest pin, owner visual acceptance, high-risk security authority, superseded-PR closure approval and main/public release remain reserved. No passwords, private keys, private data or secrets in GitHub; use secure credentials and authorized guest leases. Do not interpret this authority as permission to falsify evidence, override a hold or weaken test/asset gates.

## 15. Immediate execution order

1. Fetch live branch, synchronize this authority and backlog with all CDX worker prompts/memory, ownership, queue, dispatcher, watchdog and reporter. Preserve healthy work; recover PC 2 artifacts and outstanding defects first.
2. Reconcile previous completion claims against current requirements and real runtime; reopen/replenish genuine gaps (not stale duplicate tasks). Dispatch up to eight independent ready tasks now. Publish concrete receipts: directive SHA, active worker IDs/tasks/heartbeat, queue and first actions on #1378.
3. Prioritize #1380 icon/dock/taskbar implementation, shared host integration and native acceptance; both shells must become usable. Continue unrelated critical fixes and prerequisites in parallel; don't wait for visual owner approval to do independent engineering.
4. Work all eight streams in the living backlog through actual functionality, adversarial checks, accessibility, resource measurement, installation/update/uninstall/rollback and honest exact-head evidence. Automatically merge eligible development PRs; keep `main` and public release protected.
5. Continue until all CDX requirements are satisfied. An empty queue is not a completed product. Escalate only real owner-only decisions with evidence and options; keep other lanes operating.

**Definition of done:** intended behavior works in the real target environment, is integrated into the product, passes applicable regression/security/accessibility/performance checks, and has exact-head evidence. A commit, PR, green CI, synthetic validator, screenshot or finished queue alone is never completion. Explicitly obtain owner final visual and release acceptance.

