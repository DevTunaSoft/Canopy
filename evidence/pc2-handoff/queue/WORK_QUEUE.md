# CDX work queue — prioritized, dependency-aware

Status vocabulary: DONE / ACTIVE / QUEUED / BLOCKED / NOT RUN. A timed-out job is never a PASS.

| # | Task | Depends on | Status | Owner |
|---|---|---|---|---|
| 1 | Verify pinned SHA and read governing docs | — | DONE | local |
| 2 | Establish silent admin elevation + hardware inventory | — | DONE | local |
| 3 | Generate dedicated SSH key, status issue #1379, lock, queue | — | DONE | local |
| 4 | Install VirtualBox 7.2.22 | 2 | ACTIVE (installer running) | local |
| 5 | Download Kubuntu 26.04.1 ISO and verify official SHA-256 | 2 | ACTIVE (~4.7 GiB) | local |
| 6 | VM provisioning plan (unattended install, SSH, snapshot) | — | DONE | worker 1 |
| 7 | Build campaign script + doc for exact SHA | — | DONE | worker 2 |
| 8 | QA/evidence checklist + status template | — | DONE | worker 3 |
| 8a | GitHub triage + dependency/license inventory | — | DONE | workers 4–5 |
| 8b | Installable-beta path + perf methodology scripts | — | DONE | workers 6–7 |
| 8c | Acceptance run order dry-run + ISO gate watcher | — | DONE | local |
| 9 | Create VM, unattended Kubuntu install, guest additions | 4,5,6 | FAILED — Kubuntu/Calamares ignores autoinstall; pivot to Ubuntu Server 26.04.1 + kubuntu-desktop | local |
| 10 | Install guest toolchain + Qt6/KF6 inventory | 9 | QUEUED | local |
| 11 | Native CMake build at pinned SHA; record binary SHA-256 | 7,10 | QUEUED | local |
| 12 | Foundation gate + Rust + Qt compiled tests | 11 | QUEUED | local |
| 13 | Guest install/launch/focus/uninstall verification | 11 | QUEUED | local |
| 14 | Real Plasma screenshots at 1920x1080, 1200x750, 760x500 | 13 | QUEUED | local |
| 15 | Resource + stability measurements with baseline | 13 | QUEUED | local |
| 16 | Actual installable beta package + checksums + manifests | 12,13,14,15 | QUEUED | local |
| 17 | Hourly GitHub status issue updates | 1 | ACTIVE (issue #1379) | local |

Hard constraints: one heavy build/test campaign at a time (use cdx_lock.sh); max 3 workers; 2 build jobs; do not touch TunerOS worktrees, locks or processes; owner-gated visual approval, release and main promotion stay untouched.

Note (2026-12-15 01:01 PST): Temporary 5-worker authorization window has ended (2 extra workers sa-0-a8bcc160, sa-1-d5ea5e0e were authorized 2026-12-14 21:00 PST for 4h, expiring ~01:00 PST / 09:00 UTC). Worker cap restored to 3. delegate_task list showed no live subagents, so nothing needed stopping; no new workers spawned.
