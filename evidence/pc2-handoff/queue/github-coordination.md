# CDX / Canopy Classic — GitHub-side coordination (PC 2)

**Status:** read-only triage + draft material. Nothing in this file has been posted to GitHub. No issue, PR, comment, label, merge or repo file was created or modified by this task.

**Campaign target**
- Repository: `DevTunaSoft/Canopy` — https://github.com/DevTunaSoft/Canopy
- Integration branch: `integration/canopy-plasma6-20261127` (never `main`)
- **Pinned SHA:** `6cd4f264cd82fce4232f619fb40d2d73a3d504da`
- Commit: `Merge pull request #1371 from DevTunaSoft/fix/1137-parity-owner-apply-20261213` — “fix(rust): carry authorized #1137 launch-observation parity onto integration tip”; author DevTunaSoft; committer date `2026-12-15T01:28:07Z`.
- Status issue #1379 already exists and is owned by the parent. Do not post to it from this workstream.

**Read-only commands used:** `gh auth status`, `gh repo view`, `gh api repos/{o}/{r}/commits/{sha}`, `gh run list --commit`, `gh api .../actions/runs?head_sha=`, `gh run view --json`, `gh api .../commits/{sha}/status`, `gh api .../commits/{sha}/check-runs`, `gh api .../actions/workflows`, `gh issue list/view`, `gh pr list/view`, `gh search issues`, `gh api search/issues`, `gh api contents` (raw docs).

---

## 1. CI inventory at the exact pin

Both `gh run list --commit <sha>` and the REST `actions/runs?head_sha=<sha>` query return **the same 4 workflow runs** (API `total_count: 4`). All four are `event=push`, `attempt=1`, `headBranch=integration/canopy-plasma6-20261127`, `headSha=6cd4f264cd82fce4232f619fb40d2d73a3d504da`, `status=completed`, `conclusion=success`. All four run jobs also concluded `success`; there are **4 check runs** at this SHA, all `conclusion=success`.

| Workflow (as reported by GitHub) | Run name / job | Run ID | Conclusion | Created (UTC) | Completed / updated (UTC) | URL |
|---|---|---:|---|---|---|---|
| Classic Qt build and smoke test | Classic Qt build and runtime evidence / `qt-evidence` | 49438485413 | success | 2026-12-15T01:28:10Z | job started 01:28:13Z, completed 01:37:29Z; run updated 01:37:29Z | https://github.com/DevTunaSoft/Canopy/actions/runs/49438485413 ([job](https://github.com/DevTunaSoft/Canopy/actions/runs/49438485413/job/152181542048)) |
| `.github/workflows/classic-launch-fixture.yml` | Classic fake-GIO launch fixture (synthetic, not Mint) / `fake-gio-launch-fixture` | 49438485364 | success | 2026-12-15T01:28:10Z | job started 01:28:12Z, completed 01:28:58Z; run updated 01:28:58Z | https://github.com/DevTunaSoft/Canopy/actions/runs/49438485364 ([job](https://github.com/DevTunaSoft/Canopy/actions/runs/49438485364/job/152181541563)) |
| Rust (canopy-core) | Rust (canopy-core, canopy-contracts, canopy-evidence) / `cargo test / fmt / clippy (ubuntu-latest)` | 49438485640 | success | 2026-12-15T01:28:10Z | job started 01:28:13Z, completed 01:28:39Z; run updated 01:28:40Z | https://github.com/DevTunaSoft/Canopy/actions/runs/49438485640 ([job](https://github.com/DevTunaSoft/Canopy/actions/runs/49438485640/job/152181542757)) |
| Foundation checks | Foundation checks / `foundation` | 49438485378 | success | 2026-12-15T01:28:10Z | job started 01:28:13Z, completed 01:31:00Z; run updated 01:31:01Z | https://github.com/DevTunaSoft/Canopy/actions/runs/49438485378 ([job](https://github.com/DevTunaSoft/Canopy/actions/runs/49438485378/job/152181542149)) |

**CI verdict at the pin:** **4/4 workflow runs and 4/4 check runs SUCCESS.** Honest caveats, all verified:
- `GET /commits/{sha}/status` returns `state: pending`, `total_count: 0`, `statuses: []` — no *legacy commit statuses* were posted; the green result lives entirely in Check Runs, not the combined status API. Do not report the combined status as green.
- The repo has **22 configured workflows**, but only the four above produced runs at this SHA. In particular, a `Pins` workflow exists (`.github/workflows/pins.yml`, id 440187098) yet **no Pins run exists at this SHA**. Issue #1378's body says “all four workflow runs … Foundation checks, Pins/pin-kind, Rust (canopy-core), Classic Qt build and smoke test (plus classic-launch-fixture)”; that wording does not match GitHub's actual run set. The four actual runs are Foundation, Rust, Classic Qt, and the classic-launch-fixture. No pin-specific, native-guest, packaging, beta, or soak workflow ran here.
- Green CI is CI-scoped evidence only. Per issue #1379, issue #132, `CONTRIBUTING.md` and `AGENTS.md`, it is **not** a native Plasma 6 build, Mint guest acceptance, resource measurement, visual approval, or release authorization. #1379 records build `NOT RUN`, tests `NOT RUN`, resources `NOT MEASURED`, package `NOT READY`, binary SHA-256 not available.

---

## 2. Ranked, dependency-aware open-item triage

Inventory scope: **10 open issues and 218 open PRs** at time of read. All 10 open issues have **no labels and no milestone**, so relevance was determined from titles/bodies/comments, not metadata. No open PR matched `is:pr is:open beta` (0 results); there is **no open PR specifically for beta packaging, native Plasma 6 build, or resource budgets at the pin**. The relevant packaging/resource material lives in issues, the docs on the integration branch, and historical/draft PR stacks.

### Rank 1 — #1378 `CDX Classic: PC 1 → PC 2 handoff + shared status record (integration 6cd4f264)`
https://github.com/DevTunaSoft/Canopy/issues/1378
- **Why it matters:** Defines the ownership split: PC 2 owns native Linux/Plasma 6 acceptance builds, VM/network/SSH, install/launch/focus/notification campaigns, formal RAM/CPU/responsiveness benchmarks, soak/stability, exact-build screenshots, and internal beta packages with clean install/uninstall/rollback. PC 1 explicitly will **not** duplicate these. It also fixes the defect protocol: PC 2 posts defects with tested SHA, reproduction steps, expected vs actual, severity and logs; PC 1 fixes at product source, runs dev tests, merges under Rev3 gates, then replies with the fixed commit SHA for retest.
- **Dependency:** Read before filing anything. It also records that PRs #876 and #1137 are open with head trees byte-identical to trunk and their content already integrated via #1370 and #1371; reconciliation/close is deferred. Do not re-fix or duplicate that work.
- **Effect on campaign:** Enabler and routing gate — without it a PC 2 defect can be posted to the wrong place or duplicated by PC 1.

### Rank 2 — #826 `OWNER DIRECTIVE: Hermes — execute 25-step Canopy repository recovery and native delivery checklist`
https://github.com/DevTunaSoft/Canopy/issues/826
- **Why it matters:** The governing checklist. Step **23** requires proving the real Plasma 6/KWin product path with distro Qt 6/KF6 + GIO on a supported guest, recording distro, kernel, Qt/KF6 versions, session/compositor, hardware, exact SHA, commands, logs and real screenshots. Step **24** requires a module-to-runtime-consumer matrix and *measured* idle/active CPU, shell PSS, startup, wakeups and interaction latency against documented targets. Step **25** requires a final exact-SHA audit and PASS/FAIL/BLOCKED/NOT RUN reporting. It also mandates a specific reporting format (status, owner/agent, branch, exact SHA, command/GitHub evidence, log link, remaining dependency, next action) and forbids Windows/offscreen results as Linux acceptance. Subagents cap 9 + Hermes; no new progress-only PRs; named holds #278/#279 preserved.
- **Dependency:** Steps 11 and 16–17 are checked off; most others (12–15, 18–25) remained unchecked at read time. This is the authority that makes rank 3–11 items blockers rather than suggestions.
- **Effect on campaign:** Blocks any “native acceptance achieved” or “beta ready” claim until 23–24 are executed at the pin.

### Rank 3 — #132 `RELEASE BLOCKER: integrate and accept one real Canopy Classic Qt build`
https://github.com/DevTunaSoft/Canopy/issues/132
- **Why it matters:** The named release blocker: one reproducible *actual* compiled Qt candidate; exact eight approved icons and frozen dock geometry; real Qt6 compile + runtime QML + deterministic screenshots at 1920×1080, 1200×750 and 760×500; real Mint guest smoke with provenance and resource measurements; no fabricated VM results. Its final owner comment states **no blanket green-PR auto-merge** and that Classic integration must stay draft until acceptance gates including owner visual approval and real Mint guest evidence are met.
- **Dependency:** Downstream of #85, #290 and #633 (visual assets) and #107 (session architecture); upstream of beta packaging.
- **Effect on campaign:** Hard blocker for promoting a beta candidate; green CI at the pin does not clear it.

### Rank 4 — #1379 `CDX / Canopy Classic — dedicated build, QA and beta status (PC 2)`
https://github.com/DevTunaSoft/Canopy/issues/1379
- **Why it matters:** The parent-owned current status record at this exact SHA. Records host (Win 11 Pro 10.0.22631, 16 GiB, 8 logical CPUs, ~106 GiB free), Kubuntu 26.04.1 ISO SHA-256 `831e4d4bb85098339ba43d3502cd6619b27e76daf37246a084cd68a6413090b8`, and honest `NOT RUN` / `NOT MEASURED` / `NOT READY` states. It also records the protected-asset guard false failure caused by CRLF checkout on `DockTile.qml`/`Theme.qml`, resolved by `core.autocrlf=false` with no source change.
- **Dependency:** Created by the parent; mission forbids posting to it. Use as the baseline to compare against, not as a place to write.
- **Effect on campaign:** Helps — supplies the authoritative “what has not happened yet” baseline so no PC 2 report overstates status.

### Rank 5 — #107 `P0 architecture gate: real Mint session/compositor and reversible shell integration`
https://github.com/DevTunaSoft/Canopy/issues/107
- **Why it matters:** Requires the session/compositor decision (add-on panel vs separate session vs compositor integration), one-active-compositor and service boundaries, X11/Wayland fail-closed fallback, host-owned window/notification/power/accessibility responsibilities, Shell Pack trust boundaries, and crash/rollback and logout paths. Standalone Qt preview is explicitly *not* a functioning desktop shell.
- **Dependency:** Must be resolved before #132's “real session” claim or any beta that integrates into a desktop.
- **Effect on campaign:** Architecture blocker; also a source of defect categories for the report template (focus, notifications, rollback).

### Rank 6 — #94 `Canopy Classic alpha: quality and evidence gates (no fixed deadline)`
https://github.com/DevTunaSoft/Canopy/issues/94
- **Why it matters:** The alpha gate set: visual signoff at three resolutions, genuine Mint session functionality, reproducible guest + rollback evidence, repeatable CI/Qt artifacts and **measured CPU/RAM baseline**, review, safe integration, and honest status. Decision rule: report `ALPHA BLOCKED` if Mint acceptance or visual signoff is missing; never claim completion from a calendar date.
- **Dependency:** Sibling to #85/#87/#88; complements #826 step 24.
- **Effect on campaign:** Defines what “beta-ready evidence” must look like; currently unmet at the pin.

### Rank 7 — #1229 `Contract: Trash is named but does not lead to Trash (sidebar row, approved dock tile)`
https://github.com/DevTunaSoft/Canopy/issues/1229
- **Why it matters:** A concrete, already-reproducible functional defect with fail-closed contract rows (`sidebar.trash`, `sidebar.recent`, `sidebar.starred`, `dock.presence.approved`) in `tests/test_classic_click_target_contract.py`. `PreviewWindow.qml::navigateHomeFolder()` sends Trash/Recent/Starred to the home folder while the heading claims otherwise; the approved dock has no Trash tile although `main.cpp` wires one. Directly violates the owner rule “click an icon it has to lead where it is supposed to.”
- **Dependency:** Nonvisual product-source fix for PC 1 after PC 2 files a defect through #1378; touches approved dock presence, so coordinate before changing art/geometry.
- **Effect on campaign:** Best first candidate for the defect template below; blocks functional acceptance. Note it is an open issue at an older state — **reproduce at the pin before treating it as an active defect at this SHA**.

### Rank 8 — Open-but-superseded PRs #876 and #1137 (with merged carriers #1370 / #1371)
- https://github.com/DevTunaSoft/Canopy/pull/876 — `feat(classic): apply stored theme and reduced-motion preferences`; open, non-draft, base `integration/canopy-plasma6-20261127`; content integrated via **merged** #1370 https://github.com/DevTunaSoft/Canopy/pull/1370 (merged `2026-12-14T23:47:26Z`).
- https://github.com/DevTunaSoft/Canopy/pull/1137 — `GIO launches: observe a process, so the card is shown only when the launch really failed`; open, non-draft, same base; content integrated via **merged** #1371 https://github.com/DevTunaSoft/Canopy/pull/1371 (merged `2026-12-15T01:28:07Z`, the pinned commit's parent merge).
- **Why it matters:** #1378 records both head trees as byte-identical to trunk with no unique work lost, but the PRs remain open and their in-flight CI polls were left untouched. Fixing either title/branch again would duplicate work; closing them prematurely could lose review/evidence. Treat as reconciliation items, not campaign defects.
- **Effect on campaign:** Dependency hazard; do not use their open state as evidence that the pin lacks their content.

### Rank 9 — Draft resource-budget/performance PR stack (measurement design only, not merge candidates at pin)
#202 https://github.com/DevTunaSoft/Canopy/pull/202 (`encode policy for optional effects with hard low-resource defaults`), #203 https://github.com/DevTunaSoft/Canopy/pull/203 (`resource-profile feature override precedence`), #205 https://github.com/DevTunaSoft/Canopy/pull/205 (`summarize actual cold/warm startup runs with environment metadata`), #200 https://github.com/DevTunaSoft/Canopy/pull/200 (`parse Linux /proc PSS evidence without estimating missing values`), #198 https://github.com/DevTunaSoft/Canopy/pull/198 (`idle CPU percentages using monotonic bounded samples`), #199 https://github.com/DevTunaSoft/Canopy/pull/199 (`bounded event queue latency evidence`), #150 https://github.com/DevTunaSoft/Canopy/pull/150 (`Run offline security and resource gates`).
- **Why it matters:** These encode the intended *methodology* for the resource measurements rank 2 step 24 demands. They are all DRAFT on older stacked bases (mostly `feat/classic-qt-port-buildable-20261121` → `main`, or `feat/windows-multi-agent-superviso…`), not on the Plasma integration trunk. `docs/QT_PERFORMANCE_EVIDENCE_GATE.md` (integration branch) sets targets: shell-owned PSS ≤200 MiB, average shell-owned CPU ≤1% of one core for **at least five continuous idle minutes**; a numeric PASS still sets `release_approved=false`, `linux_mint_guest_proven=false`, `visual_approval=false`. `docs/NATIVE_PERF_BASELINE.md` (older base `ec910d7a…`) reports `BASELINE_CAPTURED_NOT_ACCEPTED` with ~130–141 MiB Canopy PSS and ~0.21% CPU — scoped, contended, and **not evidence at this pin**.
- **Dependency:** Old base + stacked ancestors; do not merge blindly or quote their numbers as pin results.
- **Effect on campaign:** Helps as a protocol/checklist; blocks nothing until actually measured at the pin.

### Rank 10 — Draft QA/evidence and visual-lock PRs (old base; named holds)
#156 https://github.com/DevTunaSoft/Canopy/pull/156 (`Strengthen compiled Qt runtime interaction smoke matrix`), #147 https://github.com/DevTunaSoft/Canopy/pull/147 (`Capture genuine compiled-Qt runtime evidence`), #151 https://github.com/DevTunaSoft/Canopy/pull/151 (`port compilable Canopy Classic Qt prototype with runtime evidence`), #676 https://github.com/DevTunaSoft/Canopy/pull/676 (`bound Qt helper cleanup on all smoke exit paths (PE-051)`), #669 https://github.com/DevTunaSoft/Canopy/pull/669 (`event-driven Qt smoke readiness wait (PE-018)`), #279 https://github.com/DevTunaSoft/Canopy/pull/279 (`ci(qa): enforce read-only visual lock gate in Foundation CI`).
- **Why it matters:** Define how real QA evidence and screenshots should be captured and validated; #279 is a named hold that #826 says must be preserved. All are DRAFT on older integration branches.
- **Dependency:** Do not merge or treat as pin evidence; #151/#278/#279 are explicitly protected by #826.
- **Effect on campaign:** Helps as method reference; a hold/blocker if someone tries to bypass the visual lock.

### Rank 11 — Visual asset gates #85, #290, #633
- #85 https://github.com/DevTunaSoft/Canopy/issues/85 — optical alignment of the eight approved icons; owner's latest decision freezes five icons and leaves only Mail #2, Terminal #7, Settings #8 open; rejected ZIPs must not be integrated.
- #290 https://github.com/DevTunaSoft/Canopy/issues/290 — exact approved alpine-lake master wallpaper (1920×1080, SHA-256 `8c6cab50a0977fc129c0d2a20523d9361646f36da66f2f3f2b2436a0d9001381`) is **not in the public repo or installer**; `NOT YET DONE`.
- #633 https://github.com/DevTunaSoft/Canopy/issues/633 — eight alternative wallpapers approved; ZIP attached to the issue (SHA-256 `7313a3a3ca5a72e98a8dfa3ab2aa939e152a16804f701f50e5f896cd8f5ed083`), not integrated; default must stay byte-identical.
- **Why it matters:** Owner visual acceptance is a distinct human gate; PC 2 must not alter approved art or ship a substitute wallpaper. Any beta image must pin which wallpaper payload it actually contains.
- **Effect on campaign:** Blocks visual acceptance; do not close or “fix” these from PC 2.

### Rank 12 — CRLF / line-ending guards #962 and #972
https://github.com/DevTunaSoft/Canopy/pull/962 — `test(line-endings): a committed CRLF in a script is a red build`; https://github.com/DevTunaSoft/Canopy/pull/972 — `chore(line-endings): normalise the Rust lane workflow to LF`.
- **Why it matters:** Directly explains #1379's `protected_asset_guard.py` false FAIL on `DockTile.qml`/`Theme.qml` before `core.autocrlf=false`; a future beta campaign on a Windows host can hit the same artifact. Both are open and stacked on older branches, so use the insight, not the patches.
- **Effect on campaign:** Helps avoid a false-negative build gate; low dependency risk.

### Beta packaging evidence (not an open issue/PR)
`docs/BETA_READINESS_20261214.md` on the integration branch records a host-side recipe dry run only: `installable=false`, `release_ready=false`, `payload.path=null`, `COMPILE_NOT_RUN`, `GUEST_ACCEPTANCE_NOT_RUN`, `NOT_MEASURED_AT_PIN`, `NO_SOAK_AT_PIN`, `NO_LINUX_BINARY`, `KF6_INVENTORY_UNRESOLVED`, `NO_SSH_KEY`, `NO_VM_LEASE`, `OWNER_VISUAL_ACCEPTANCE_NOT_RUN`, `RELEASE_NOT_PUBLISHED`. It says the Ubuntu 24.04 runner's Qt 6.4.2 / CMake 3.28.3 / g++ 13.3.0 does not match the historical local toolchain and selects no version. This is the current honest answer to “is a beta package ready at the pin?” — no.

---

## 3. DRAFT reproducible-defect report template — NOT POSTED

Prepared for PC 2 use per the #1378 protocol (**post as a comment on #1378**, with tested SHA and all fields below; do not create a new issue or edit #1379 without authorization). Conventions sourced from `CONTRIBUTING.md` (review packets: exact commit SHA, linked issue and draft PR, affected files, reproducible commands, actual logs, comparison screenshots where appropriate, PASS/FAIL/BLOCKED/NOT RUN), `AGENTS.md` (every gate needs exact SHA, actual environment, reproducible command, logs/screenshots; PASS/FAIL/BLOCKED/NOT RUN; no unsupported claims), and #826's required reporting format.

```
[CDX-PC2][DEFECT][<severity>] <short, specific summary> @ <first 12 chars of SHA>

## Status
- Result: PASS / FAIL / BLOCKED / NOT RUN  (circle exactly one; never infer a pass)
- Severity: S1 / S2 / S3 / S4  (proposed scale below; confirm with PC 1)
- Linked issue: #1378 (handoff) and, if applicable, #<related issue>
- Linked draft PR: #<PR> or "none"
- Report author / agent: <name>
- Target for retest: PC 1 fixed commit SHA <40-hex> (fill after PC 1 responds)

## Exact build identity
- Repo: DevTunaSoft/Canopy
- Branch: integration/canopy-plasma6-20261127 (never main)
- Source SHA tested: <40 lowercase hex>          <-- must be the exact pin or the retest SHA
- Source tree SHA (if known): <40 hex>
- Compiled binary SHA-256: <64 hex> or "NO BINARY — state why"
- Package/archive SHA-256 and size (if testing packaging): <64 hex>, <bytes>

## Environment
- Host: <OS/version, CPU, RAM, free disk>
- Guest/VM: <distro and version, kernel, vCPU/RAM, VM name/UUID, session type X11 or Wayland>
- Compositor/session: <KWin version, display, number of compositors/shells observed>
- Toolchain: <Qt, KF6, CMake, Ninja, compiler versions from authoritative source>
- Screen(s) tested: <e.g. 1920x1080, 1200x750, 760x500>
- Locale / reduced-motion / theme state: <values>
- Date/time and timezone of run: <ISO 8601>

## Steps to reproduce
1. <exact command or UI action, copy-pasteable>
2. <exact command or UI action>
3. <trigger>
4. <observed point of failure>
- Preconditions: <clean tree, installed package, guest lease, etc.>
- Negative control used: <what would prove the test can fail>

## Expected behavior
<What the owner-approved product should do; cite issue/spec if one exists.>

## Actual behavior
<What happened, verbatim output/error text. No interpretation presented as fact.>

## Severity (proposed scale; repo does not define one — confirm with PC 1)
- S1 — release blocker: unsafe, data-loss, security, no clean install/uninstall/rollback, or product cannot start in a real session.
- S2 — major: core user path broken (launch, focus, notification, dock/launcher), or a resource budget breached by >=2x.
- S3 — minor: degraded behavior with a safe workaround; single non-core interaction.
- S4 — cosmetic: visual/art polish only; never used to authorize an art change by a nonvisual worker.

## Logs and evidence links
- Raw log / artifact URLs: <run or job URL, artifact link>  (redact tokens, keys, private paths)
- Screenshot(s): <URL or evidence-dir path>, resolution <WxH>, SHA-256 <64 hex>
- Command output: <fenced block with exact stdout/stderr and exit code>
- CI run IDs at this SHA (if CI is involved): <IDs>
- Resource evidence: PSS peak <KiB>, CPU <%, duration <s>, sample count <n>, method <proc smaps_rollup/stat>,
  target "<200 MiB shell / 1% of one core / >=300 s>" — or "NOT MEASURED"
- Evidence directory (non-sensitive summary only): <path>

## Impact / dependency / next action
- Affected files or module: <paths>
- Blocked by: <unresolved issue/PR, missing guest lease, owner visual gate, none>
- Requested PC 1 action: <product-source fix, dev test, retest SHA>
- Retest instruction for PC 2: <exact steps once fixed SHA is posted>

## Explicit non-claims
Green CI, offscreen/Windows/synthetic runs, screenshots without visual approval and
numeric-only performance PASS are not native Linux acceptance, owner visual
approval or release authorization. Mark anything unexecuted as NOT RUN.
```

**Filling rules carried over from repo conventions:** use the exact 40-hex SHA actually tested (never an approximate or previous SHA); record machine details and methodology with any measurement and invent no numbers; keep PASS, FAIL, BLOCKED and NOT RUN strictly distinct; include reproducible commands and actual logs; include comparison screenshots where appropriate; no secrets, credentials, private keys or private file paths in a public comment; a report is evidence, not human signoff.

---

## 4. Issues encountered / limits of this triage

- `gh issue list --json isIssue` and `gh search issues --json isIssue/isDraft/isLocked` are unsupported by the installed gh; re-ran with supported fields. `gh run view --json runAttempt` is unsupported; used `attempt`.
- No `.github/ISSUE_TEMPLATE` directory exists in the repo (404); contributor conventions were taken from root `CONTRIBUTING.md`, `AGENTS.md`, `docs/QUALITY.md`, `docs/MINT_ACCEPTANCE_REPORT_GATE.md`, `docs/QT_PERFORMANCE_EVIDENCE_GATE.md` and #826's required reporting format.
- `docs/BETA_READINESS_20261214.md`, `docs/NATIVE_BUILD_BASELINE.md`, `docs/NATIVE_PERF_BASELINE.md` and `docs/ACCEPTANCE_RUNBOOK.md` exist on the integration branch but not on `main`; they were read via the raw contents API with `?ref=integration/canopy-plasma6-20261127`.
- CI conclusions above are a live read of GitHub at the pinned SHA, not a claim that any native build, QA campaign, packaging run or resource benchmark at that SHA has been executed. No such run was found.
- No GitHub state was mutated: no comments, issues, PRs, labels, merges, re-runs or downloads of private artifacts.
