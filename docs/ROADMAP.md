# Canopy roadmap

**Current product direction:** Canopy is a Linux desktop shell, not a new operating system. The active desktop target is **KDE Plasma 6 / KWin with Qt 6 / KDE Frameworks 6**. Product tagline: **“The Familiar Feel. The Freedom of Linux.”**

This file is a concise roadmap, not an execution queue. The single operational queue, ownership rules, delegation boundaries, PR policy and acceptance criteria live in [EXECUTION_HANDOFF_AND_TASK_QUEUE.md](EXECUTION_HANDOFF_AND_TASK_QUEUE.md). The current owner-approved direction is in [PLASMA6_PIVOT.md](PLASMA6_PIVOT.md) and [MASTER_OWNER_DIRECTIVE.md](MASTER_OWNER_DIRECTIVE.md).

## Product priorities

1. **Canopy Classic first:** deliver a genuinely integrated, installable, reliable native Plasma 6/KWin desktop experience while preserving the approved visual identity and assets.
2. **Integrate, do not just accumulate modules:** connect existing components to the running shell, reuse Plasma/KWin services, and remove duplicated or unused infrastructure.
3. **Prove real behavior:** test app launch and focus, dock/task behavior, launcher/search, panels, settings, session lifecycle, recovery, keyboard/accessibility, multi-display and suspend/resume in the actual target session.
4. **Measure performance:** validate idle and active CPU, memory/PSS, startup, event latency, GPU/compositor cost, wakeups and sustained behavior against documented budgets. Synthetic and offscreen results must remain clearly labeled.
5. **Reliability and security:** fault injection, recovery, safe updates/rollback, privilege boundaries, package trust, data integrity and permanent regression coverage.
6. **Canopy Modern later:** plan a Windows-familiar experience on the same shared core and service set. Do not divert implementation from Classic before its baseline is proven.
7. **LacOS after evidence:** evaluate immutable-base candidates and upstream continuity. The production base is undecided. Preserve the required app-delivery options (APT, Pacman, DNF/RPM, Flatpak and rootless Podman) as separate compatible environments; do not select a base without evidence and owner approval.

## Engineering guardrails

- KDE Plasma 6/KWin is the only active desktop target. Do not add dependencies, test plans, acceptance gates, compatibility claims or future work for superseded desktop environments.
- Preserve approved wallpaper, icons and GUI composition. No artwork or protected visual changes without explicit owner authorization.
- Keep one shared low-resource core, event-driven services, lazy initialization and bounded caches. Avoid duplicate daemons, polling and unnecessary background work.
- Retain five performance profiles, Auto Mode and per-feature overrides as product requirements.
- Keep all first-party functionality free and open source. Do not claim unimplemented features or release readiness.
- No automatic merge, mass PR closure, branch deletion or release. Follow the approval and PR rules in the execution handoff.

## Historical record

Canopy's earliest prototype work began on Linux Mint. That is historical origin only; it does not define the current target or future engineering requirements.
