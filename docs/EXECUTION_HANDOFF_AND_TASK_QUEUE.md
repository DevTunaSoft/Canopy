# CDX — Living Execution Handoff & Task Queue

**ACTIVE — December 16, 2026.** Read [CANOPY_HERMES_AUTHORITY.md](../CANOPY_HERMES_AUTHORITY.md) first. This is the sole product backlog and restart ledger, not a second operational authority. Owner directive: [#1378 takeover](https://github.com/DevTunaSoft/Canopy/issues/1378#issuecomment-7751772910), [#1380 release blocker](https://github.com/DevTunaSoft/Canopy/issues/1380). Repo DevTunaSoft/Canopy; trunk `integration/canopy-plasma6-20261127`; PC 1 owns everything; PC 2 retired. KDE Plasma 6/KWin, Qt 6/QML, KF6 and shared host; do not reinstate Mint/Cinnamon. All older queue entries, assignments and evidence remain recoverable at [the prior queue revision](https://github.com/DevTunaSoft/Canopy/blob/d54f51c8a9b184f061ae2cede687d29ed4db4f8c/docs/EXECUTION_HANDOFF_AND_TASK_QUEUE.md), not a competing instruction. Preserve unique old work and unresolved requirements. Reconcile the historical audit/roadmap, not blindly start duplicates.

## Restart and continuous execution

1. Fetch live integration, existing PRs/issues, current queue, ownership, checks, archived requirements and PC 2 evidence. Read governing directive and this ledger; record exact fetched SHA. Recover and verify checkpoints, live worker IDs, leases and scope. Synchronize local memory, worker prompts, dispatcher/watchdog/reporter with both files; report receipt and first dispatch in #1378.
2. Treat entries below as requirements to verify/fulfill, **not new tickets to blindly implement or a declaration of existing defects**. For each, inspect current code/PR/issue/evidence and link existing work; only close as verified if acceptance is met. Decompose missing outcomes into bounded independent assignments with exact ownership, dependencies and tests. Maintain up to 200 genuine outstanding tasks when scope supports it; dispatch up to eight actual live workers plus Hermes when dependency-ready work/resources permit. Do not inflate counts.
3. Recover PC 2 defects and #1380 first; dispatch independent prerequisites, both shell engineering, integration and remediation concurrently. One exclusive user PC/VM/shared heavy build/test operation at a time; otherwise maximize parallelism. Checkpoints and reviewer must be distinct from author. Auto-integrate complete non-draft PRs only under exact-head independent review, live branch gates and specific owner holds; post-merge rerun; don't treat green CI alone as native approval.
4. Persist the ledger, assignment/heartbeat, blocker and evidence across restarts, preferably in this file and linked GitHub issues/PRs (no secret material; avoid noisy per-task commits). If no ready tasks, scan remaining requirements/roadmap/native runtime/open PRs and replenish immediately. Recover stale leases, crashed workers, provider throttles and partial work. Stop only for real completion or hard owner-reserved blocker after proving no other eligible work; keep checking and resume automatically.

### Status vocabulary and record contract

Initial requirements below are **VERIFY** unless an explicit evidenced blocker is given. This is not proof they are incomplete or ready. Transition to READY / RUNNING / BLOCKED / VERIFIED / SUPERSEDED only on evidence. Mark test outcomes PASS / FAIL / BLOCKED / NOT_RUN / SYNTHETIC / CI-SCOPED; cancelled or skipped never passes. Each subtask record: stable ID, linked requirement and issue/PR, exact base/head SHA, outcome, acceptance criteria, relevant paths/ownership and conflicting paths, dependencies, priority, actual worker/heartbeat/lease, status, commands/environment/exit/counts and artifact URLs, reviewer, integration SHA/post-merge results, blockers and next action. A VERIFIED runtime outcome must be proven in its intended runtime.

### Last verified repository checkpoint (historical, refresh before working)

At `d54f51c8a9b184f061ae2cede687d29ed4db4f8c`, the [December 16 report](https://github.com/DevTunaSoft/Canopy/issues/1378#issuecomment-7782597657) records 230 done, one blocked T-QA5, 0 running of 8, and 3 required exact-head CI successes: foundation, qt-evidence, fake-gio-launch-fixture. That's a queue snapshot, not product completion. The PC 2 evidence branch `evidence/pc2-handoff-20261215` at `d329c1cae7aff420fd5c49c2d58f33992564c28c` contains recovered artifacts; it is a preserved parallel evidence ref, not integration ancestry. Native acceptance for current head is not established by that report. Older PC 2 results were at a different pin and must be reconciled; no claim that inaccessible local material was recovered. T-QA5 remains BLOCKED pending independent hash verification and owner decision. Never re-pin protected files to make CI green. Do not close named holds or superseded PRs without required owner approval. See #1378 for actual state.

## 1. Cupertino — functional native desktop

| ID | Requirement / acceptance |
|---|---|
| CUP-01 | Real installed Plasma containment/panel/session integration, not just a standalone prototype window. One host/compositor; correct startup, teardown, fallback and original layout. |
| CUP-02 | Actual desktop dock and top menu, wallpaper and approved assets at all approved sizes; coherent original visual identity, no proprietary branding. |
| CUP-03 | Real installed app discovery, launcher/search, launch, focus, activation, existing-instance and running-task state; verify processes/windows, error messages and missing apps. |
| CUP-04 | Native dock pin/unpin from launcher, context menu and running app; reorder/add/remove by drag/drop and keyboard alternatives. Unpin never deletes/uninstalls. |
| CUP-05 | Dynamic dock size, zero through 64 pins, usable overflow, pinned/running/recent distinct, no duplicates, safe folder shortcuts/stacks. |
| CUP-06 | Dock controls: size, position, opacity, optional magnification/autohide/recents, running indicators, restore defaults, per-shell/per-user persistence. |
| CUP-07 | Top menu, app menus, quick controls, clock/calendar, network, Bluetooth, audio, power, lock, status/tray linked to actual services; truthfully handle missing privileges/capabilities. |
| CUP-08 | Real Files/Browser/Mail/Terminal and other supported roles launch, focus, open safe paths/URIs, resize; reproduce #1386 at 760x500, ensure scrollbar/access and readable status without breaking layouts. |
| CUP-09 | Window/workspace operations, minimize/restore, switching, grouping, snap and multi-monitor handling use supported KWin/Plasma facilities. |
| CUP-10 | Accessibility and real visual review: keyboard-only, names/focus, AT-SPI, screen reader, contrast, text scaling, reduced motion, fractional DPI and RTL. |

## 2. Redmond — functional native desktop

| ID | Requirement / acceptance |
|---|---|
| RED-01 | Real compiled Redmond desktop and taskbar on the same host; familiar, visually distinct original styling; no second compositor or duplicate background services. |
| RED-02 | Installed app launcher/search, taskbar launch/focus, pin/unpin/reorder/grouping, running state and appropriate overflow through 64 pins; independent preferences. |
| RED-03 | Windows-familiar original taskbar/menu layout, notifications/tray/quick controls, clock, window actions and customization backed by real shared services. |
| RED-04 | User-configurable taskbar density, position and supported appearance settings, keyboard controls, restart/update recovery and restore defaults. |
| RED-05 | Native application role resolution, file associations, safe launch/focus, window/workspace/display behavior and missing capabilities. |
| RED-06 | Real notification delivery/dismissals/badges and accessibility in shell; exact compiled screenshots and owner review, not merely translated Cupertino mockups. |

## 3. Icon family, Dock and taskbar — #1380 release blocker

| ID | Requirement / acceptance |
|---|---|
| ART-01 | Inventory original approved masters, provenance, license and hash records; recover exact approved Cupertino Files icon, Alpine Lake wallpaper and 18 approved Redmond Tux-enhanced concept directions; missing sources are reported, not silently replaced. Preserve the separate heavily Tux-themed candidate sheet unchanged. |
| ART-02 | Both themes: at least 32 roles — Files, Browser, Mail, Calendar, Contacts, Notes, Photos, Music, Videos, Camera, Paint, Documents, Spreadsheets, Presentations, PDF Viewer, Calculator, Settings, Terminal, System Monitor, App Hub, App Launcher, Clock, Weather, Maps, Screenshot, Archive Manager, Downloads, Trash, Home, Network, External Drive, Documents Folder. |
| ART-03 | Cupertino: premium recognizable coherent scale, silhouette, lighting, padding, detail, perspective. Redmond: use approved concept directions and original art. Preserve masters, derive authorized candidates/evidence; no invented approval, copied marks or unauthorized changes. |
| ART-04 | Shared theme-aware role registry, freedesktop icon lookup for third-party apps, installed application mapping and fallbacks; use actual roles, no dead/fake default launchers. Efficient caching and lazy loading; no persistent service. |
| ART-05 | Apply consistent assets across Dock/taskbar, launcher, menus, settings, file manager; light/dark/high-contrast, fractional DPI and small-size recognizability. |
| ART-06 | Factory Cupertino default order: Files, Browser, Mail, Calendar, Photos, App Launcher, Settings, Terminal, separator, Downloads, Trash; document omitted or substituted unavailable apps. Redmond uses appropriate taskbar defaults. Eight apps is a default, never a hard limit. |
| ART-07 | Native implementation supports at least 64 pins and zero; pin/unpin/reorder/drag-drop/keyboard/context menus, running/recent distinction, duplicates and safe folders; overflow without clipping; multi-monitor and display changes. |
| ART-08 | Atomic per-user/per-shell persistence, migration without overwriting choices, corrupt-config recovery, restart/update survival. Exercise invalid IDs, removed apps and restart. |
| ART-09 | Both shells exact-build compiled captures at 1920x1080, 1200x750, 760x500 and fractional DPI; test 0/4/8/12/16/24/32/64 pins, overflow, settings, launcher, Files, indicators, before/after crops, representative small/large role contact sheets. Original images, SHA, environment and artifact links. |
| ART-10 | Native keyboard/screen-reader, memory/CPU/GPU/wakeups/responsiveness baseline and owner acceptance of actual compiled visuals. Keep #1380 open until owner acceptance. Technical changes may merge within gates; not final visual approval. |

## 4. Shared backend, host and architecture

| ID | Requirement / acceptance |
|---|---|
| CORE-01 | Audit every reusable c100/core module against actual runtime consumers, classify reuse/port/replace/reference/defer; wire highest product-impact gaps and retire proven redundant paths, no standalone contract padding. |
| CORE-02 | One host service owner for app/window identity, app launch, task model, settings, notifications, accessibility, power and session state. Supported native KDE APIs, no duplicate indexes/daemons. |
| CORE-03 | Real KWin session/window/containment integration and real app discovery/launch/focus; safe Exec parsing, URI/path handling, single-instance and error observability. |
| CORE-04 | Real notifications delivery, per-app badge, durable dismissals, actions, tray and preference settings; fail-safe behavior on service loss. |
| CORE-05 | Reconcile power/network/audio/Bluetooth/display/KScreen/logind and lock/suspend paths; no fake status; handle permissions, failure and topology changes. |
| CORE-06 | Typed versioned shell pack lifecycle, prepare/activate/verify/dispose/rollback, preserve windows/work where safe; unload inactive packs and subscriptions; safe logout fallback. Repeated A→B→A and failure recovery; extensibility beyond two packs. |
| CORE-07 | Verify signed/trusted pack provenance, policy/capabilities, sandbox/isolation, bounded IPC, install journal/rollback; metadata checks are not runtime trust. Investigate #900 and actual successor at current head. |
| CORE-08 | Reconcile native C++/Qt and Rust core behavioral parity; check exact-head required Rust checks where applicable; avoid duplicate implementations. |
| CORE-09 | Support settings, app lifecycle, profiles, per-shell state migration, safe default restoration, crash recovery and data integrity. |
| CORE-10 | Remove active Mint/Cinnamon dependencies, commands and acceptance paths; preserve archived evidence and verify links. No destructive blanket deletion. CDX independent of any prospective distribution. |

## 5. Defects, security and regression

| ID | Requirement / acceptance |
|---|---|
| DEF-01 | Recover PC 2 releases/patches/PRs/artifacts by ancestry and evidence, including parallel evidence branch; inventory all merged/unmerged/failed/orphaned work; safe checkpoints; reconstruct documented missing work. |
| DEF-02 | #1382 battery/provider assertion and #1383 unexecuted/shard accounting: reproduce current pin in appropriate environment, isolate true product vs fixture defect, prove every discovered test has valid outcome. No weakened tests or ceilings. |
| DEF-03 | #1384 terminal backend Ubuntu multicall sleep incompatibility: verify current fix or implement proper independent fixture and rerun compiled suite on supported versions. |
| DEF-04 | #1386 small-window clipping; #1387 non-root package verification path: reproduce current behavior, fix actual UI/user-scope verify, regression at original conditions. |
| DEF-05 | Investigate historical Windows host failures (toolchain DLL, keyboard/quick controls/settings/launcher/lazy panel errors, sharding/timeouts) on current head; separate host and native product evidence. |
| DEF-06 | #962 CRLF/blob contract and guest scripts, verify exact-head successor and actual Linux execution; preserve test counts/assertion integrity and do not expand debt pins. |
| DEF-07 | Reconcile #876, #1137, #871, #1252, #900, #962, #824/#825 and related carry/successor evidence; don't restart already verified tasks or override named holds. |
| DEF-08 | T-QA5 **BLOCKED — OWNER**: independently calculate actual main.cpp hash and candidate cc6c4f0d, review source changes/owner lock and present exact diff/hash/alternatives. No protected pin change without decision; do other work. |
| DEF-09 | Investigate all current unexplained skips (historical counts ~171/172, refresh), test collection gaps, skipped suites, flaky tests/timeout and fixture mismatch; explicit rationale and executed coverage; no artificial passes, no baseline/ceiling manipulation. |
| DEF-10 | Adversarial break/reproduce/diagnose/fix/regression/review/verify: startup/shutdown, process kill, OOM, event flood/overflow, service/compositor loss, suspend/resume, lock/unlock, display changes, corrupt state, disk-full, interrupt, repeated switching; check no leaked resources/data loss. |
| DEF-11 | Least privilege and security/privacy: path/symlink/TOCTOU, IPC, launcher args/environment, permission and trust boundaries, update signature, dependencies, licenses/SBOM/provenance; high-risk/security owner gate. |
| DEF-12 | Regression register with stable IDs, failing-before/passing-after proof, exact head, independent QA, negative controls and evidence. Verify 99-gate checklist; no skipped/cancelled/not-run renamed pass. |

## 6. Performance and resource accountability

| ID | Requirement / acceptance |
|---|---|
| PERF-01 | Native baseline on PC 1 Plasma guest; report hardware, VM limitations, process ownership and exclusions; compare stock Plasma on equivalent hardware/workload. |
| PERF-02 | Five-minute idle PSS/CPU, startup timings, GPU/frame time/wakeups, event latency and I/O/power; distinguish shell-owned vs compositor/system. Authority targets incremental shell PSS <=200 MiB, CPU <=1% of one core; stretch <100 MiB/<0.1%. |
| PERF-03 | Repeated launch/close, 64 pins, shell switching, display changes, low-end 4 GB guest and active workloads; prove memory reclaim, bounded caches/subscriptions and no orphan processes. |
| PERF-04 | Five user-selectable performance profiles, Auto Mode, feature overrides; event-driven design, lazy initialization, no idle polling, GPU fallback without removing essential accessibility. |
| PERF-05 | Investigate and fix measured regressions, document design tradeoffs and reproducible comparisons; no arbitrary mandatory 24-hour soak, risk-based adversarial campaigns instead. |

## 7. Native QA, installation and release readiness

| ID | Requirement / acceptance |
|---|---|
| QA-01 | PC 1 provision supported isolated native Linux Plasma 6/KWin guest/toolchain; secure credential/lease, command and artifact retrieval, clean recovery. Build exact head, record compiler/Qt/KF6/OS/display server, binary and package hashes. |
| QA-02 | Real installed desktop session for both shells with app launch/focus, window/workspaces, dock/taskbar, settings, tray, menus, notification, lock/recovery; distinguish Xvfb/offscreen from interactive real native session. |
| QA-03 | Exact-head foundation, Qt, fake-GIO (synthetic), Rust/pins when applicable; run full unsharded or validated sharded collection; environment-specific regression; post-merge current-head CI. Don't sum duplicate run counts. |
| QA-04 | Real 1920x1080, 1200x750, 760x500 plus fractional/multi-monitor compiled visual evidence and #1380 matrix. Actual AT-SPI/screen reader, keyboard, scaling, contrast, reduced motion, localization. |
| QA-05 | Reproducible user-scope package and supported install/update/uninstall/rollback/reinstall; preserve user data/layout and stock-Plasma fallback. Verify no root requirement or partial residue, failure/interrupt recovery. |
| QA-06 | Packaging license/NOTICE/SBOM, signed/trusted distribution as applicable, readable installation/user/developer docs, supported configurations and known limitations. Make distribution-ready without promising public release. |
| QA-07 | Independent production-readiness gate matrix and exact artifact bundle, owner final visual acceptance and explicit main/public release authorization. LacOS/AltHome distribution requirements separately tracked; don't confuse CDX completion with selection of OS base. |

## 8. Repository, PRs, branches and continuous operations

| ID | Requirement / acceptance |
|---|---|
| REPO-01 | Paginated inventory all open PRs/drafts/branches, exact base/head, changed paths, dependency/ancestry, CI, ownership, unique work and disposition; refresh counts rather than reuse historical totals. |
| REPO-02 | Recover useful work, consolidate genuinely overlapping stacks, promote verified ready PRs, independently review and automatically merge eligible changes to integration with exact-head applicable required checks; validate post-merge. |
| REPO-03 | Prove unique work preserved before proposing superseded/obsolete closure, successor coverage and recovery; owner-reserved closure approval; no blanket destructive cleanup or force push; named holds #151/#278/#279 untouched. |
| REPO-04 | Clean safe stale worktrees/leases only after preserving work; branch deletion only if independently verified safe and authorized. Retain unresolved proof, status and history. |
| REPO-05 | Canonical authority, AGENTS entry, queue, roadmap/workforce pointers, historical supersession, reliable links; audit contradictory local memory/prompts and docs, retire obsolete active goals. |
| REPO-06 | Durable queue/dispatcher/watchdog: heartbeat and actual worker IDs, retry/backoff/provider failover, startup recovery, stale ownership reclaim with checkpoint, no duplicate supervisors or agents. Verify with failure injection; maintain eligible slots and continuous work. |
| REPO-07 | Replenish up to 200 legitimate tasks from code/roadmap/issue/real test gaps; no padding. Track a requirements-to-evidence matrix separately from task counts. |
| REPO-08 | Hourly GitHub status on #1378 and #1380 as applicable: live head/local head, actual workers/slots/reasons, queue counts, requirements advanced, exact PR/checks/merges, recovered work, test outcomes/skips, native vs synthetic, resource measurements, blockers/decisions/next dispatch and evidence links. Read-only reporter must not interfere with dispatcher. |
| REPO-09 | Recoverability drill: a fresh Hermes session on authorized PC fetches GitHub, reads directive and ledger, restores tasks, leases, checkpoints and evidence, starts real workers without owner prompting. |

## Release and owner decision ledger

- #1380 owner visual acceptance: BLOCKED until real compiled evidence and owner approval, not a blocker on unrelated technical work.
- T-QA5 protected digest pin: BLOCKED until independently verified and owner decision.
- High-risk security changes, named holds #151/#278/#279, closure of superseded PRs by disposition, main promotion and public release require applicable owner authorization. Never self-approve or bypass required checks.
- Recover all outstanding earlier owner decisions (candidate A #876, Rust parity #1137, pin #871, workflow #1252, compatibility #900, CRLF #962) against actual latest PR/issue/evidence; do not assume they remain open or that a prior approval covers changed scope. Record the precise unresolved owner-only decision if any.
- Separate distribution research/immutability/package ecosystems remain in the authority file; no distribution base selection inferred, no unrelated scope diversion.

## Handoff and reporting template

```
Timestamp/timezone:
Authority commit / backlog commit / integration HEAD:
Active workers (actual IDs, task, branch, heartbeat, owned paths):
Queue counts / eligible slots / blocked reasons / next dispatch:
Requirement IDs advanced / evidence:
PR numbers and exact head checks / independent review / integration SHA:
Native runtime environment / commands / exit / PASS FAIL BLOCKED NOT_RUN / skips:
Screenshots / binary/package hashes / artifact URLs:
Risks / owner-only decisions (options, evidence, smallest requested action):
Durable checkpoint and next recovery action:
```

**Do not stop at acknowledgment, a completed wave, green CI or an empty queue.** Start the remaining legitimate work, maintain up to eight real workers as resources and independence allow, and keep the repository-backed evidence ledger current until actual completion.
