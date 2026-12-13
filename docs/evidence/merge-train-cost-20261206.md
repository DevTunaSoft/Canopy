# What the merge train pays for `qt-evidence`

Measured 2026-12-06 on `integration/canopy-plasma6-20261127`
(trunk `6a1a957f`, merge #1183). Source: the complete `classic-qt.yml` run
history for the UTC day — **39 push-triggered runs** (one per merge) and
**179 pull-request-triggered runs**. Per-run numbers come from
`gh run view --json jobs` step timestamps; cache verdicts and compiler counts
come from `gh run view --log`.

Load note: nothing was built or measured on this host. The only local activity
is `gh` reads, `git diff`, and a throwaway git repository under the scratch
directory used to exercise the patch's shell logic. The main working tree
carries uncommitted work from another task (`prototype/classic/Main.qml`,
`prototype/classic/main.cpp`); it was not touched and no figure here depends on
it.

This document complements `CI_CAPACITY_20261204.md`, which established that
`qt-evidence` is the bottleneck lane (median 490 s, 28.5% of runs superseded)
and that the damage is head churn. It does not repeat that analysis. It answers
a narrower question the earlier document leaves open: **what the 8 minutes is
made of, and how much of it buys evidence about the change being merged.**

## Headline

| | |
|---|---|
| merge-triggered `qt-evidence` runs | 39 |
| pull-request-triggered `qt-evidence` runs | 179 |
| median merge-run duration | **456 s** (7m36s), range 414–497 s |
| runner wall clock spent today | **22.5 h** (merge side 4.94 h, PR side 17.53 h) |
| share of a run that compiles Qt | **4.1%** (median 16 s) |
| share that is one fixed idle-CPU sample | **65.8%** (300 s, every run) |
| merges that touched none of the 79 Qt build inputs | **23 of 39 (59%)** |
| their merge-side cost alone | **2.92 h** |

The premise that each run pays for a cold Qt build does not hold. The build is
warm and cheap in every run measured. What costs 8 minutes is a fixed
300-second measurement that runs whether or not the change has any Qt surface.

## 1. Where the 8 minutes goes

Every merge run, bucketed by step name from the job timeline. "Sum" is over all
39 runs (17 799 s total); "median" is per run.

| bucket | steps | median | sum | share |
|---|---|---:|---:|---:|
| idle CPU/PSS sample | `Sample SYNTHETIC ... --seconds 300` | 300 s | 11 705 s | **65.8%** |
| Qt assertions | ctest + SafeUriOpen matrix + 3 `unittest` steps | 45 s | 1 758 s | 9.9% |
| runtime evidence | pack staging, five-icon runtime, smoke, screenshots, frozen identity | 39 s | 1 506 s | 8.5% |
| apt install | Qt 6.4+ build and headless runtime deps | 28 s | 1 247 s | 7.0% |
| **build** | cache key, restore, configure, compile, save | **16 s** | 726 s | **4.1%** |
| dock launch probes | 13 GIO launcher / refusal steps | 11 s | 391 s | 2.2% |
| job setup and teardown | `Set up job`, checkout, `Complete job` | 6 s | 281 s | 1.6% |
| upload | artifact upload | 2 s | 76 s | 0.4% |

Configure is 0–2 s. Compile is 9–28 s (median 13 s). The idle sample is
`--seconds 300` in the workflow, and it costs 300–301 s in all 39 runs without
exception — it is the floor under every run, not a variable cost.

## 2. Cold build, or does the cache hit?

Both, and neither one matters. The exact cache key resolves **23 hits / 16
misses**, and the split is not noise:

* a merge whose diff touches **zero** files under `prototype/classic` produced
  an exact cache hit in **23 of 23** cases;
* a merge touching **one or more** of those files produced an exact-key miss in
  **16 of 16** cases.

That is a perfect 39/39 correlation, and it is structural rather than lucky:
the key's suffix is the byte digest of `git ls-files prototype/classic` — 79
tracked files. The cache identity of this job is exactly that directory.

A hit does not skip the build. Sampled runs show ninja sweeping every
translation unit and relinking every binary on a hit:

| run | exact key | TUs built | links | ccache calls | hits | misses | compile step |
|---|---|---:|---:|---:|---:|---:|---:|
| 47671551899 (#1177 docs) | HIT | 39 | 4 | 39 | 29 (74%) | 10 | 9 s |
| 47674585441 (#1177 merge) | HIT | 39 | 4 | 39 | 28 (72%) | 11 | 12 s |
| 47678297962 (#1179 merge) | HIT | 42 | 5 | 42 | 31 (74%) | 11 | 10 s |
| 47691029376 (#1182 PR) | HIT | 42 | 5 | 42 | 32 (76%) | 10 | 9 s |
| 47676692093 (#1178 merge) | MISS | 42 | 5 | 42 | 29 (69%) | 13 | 18 s |
| 47691778733 (#1182 merge) | MISS | 42 | 5 | 42 | 30 (71%) | 12 | 21 s |

So the job never cold-builds, and it never skips building either: on a docs-only
merge it recompiles 10 translation units and relinks four binaries to prove that
a Qt tree it has already built once still builds. That costs 12 seconds. **The
cache is working; the cache was never the problem.**

## 3. What the job actually runs

Fixed lists, from `.github/workflows/classic-qt.yml` at trunk:

**Python assertion modules — 12 across 3 steps, 85 test methods**

| step | module | methods |
|---|---|---:|
| Classic dock launch source contracts | `test_classic_browser_dock_integration` | 5 |
| | `test_classic_mail_dock_integration` | 6 |
| | `test_classic_remaining_dock_integration` | 6 |
| | `test_classic_desktop_integration` | 8 |
| approved eight-icon artwork | `test_approved_art` | 8 |
| | `test_approved_manifest_contract` | 3 |
| | `test_approved_art_zip` | 10 |
| five-dock gates and CI pack contracts | `test_five_dock_centering` | 8 |
| | `test_five_dock_centering_pixels` | 9 |
| | `test_five_dock_centering_pack` | 9 |
| | `test_five_production_pack_version_gate` | 5 |
| | `test_classic_five_icon_runtime_mode` | 8 |

**Compiled QTest — 2 gated ctest names** (`canopy-safe-uri-open-test`,
`canopy_single_instance_guard`) plus the **24** compiled SafeUriOpen behaviour
cases, run with `--require-toolchain` so a missing Qt6 is a failure, not a skip.

**Runtime evidence — 5 steps** against the compiled binary: v3 five-icon pack
staging, `--require-five-production-icons` activation, headless smoke,
three screenshots at 1920x1080 / 1200x750 / 760x500, and bounded frozen-icon
identity.

**Dock launch probes — 13 steps**, one GIO launcher reach and one refusal per
app (Browser, Mail, Calendar, Photos, Terminal) plus Files-preview and the
dock-card disclosure queue.

**One 300-second idle CPU/PSS sample** under Xvfb — explicitly labelled in the
step name as a SYNTHETIC, CI-SCOPED proxy with the real PSS/GPU/wakeups still
NOT_RUN.

## 4. What it proves against what changed

Today's 39 merges, classified by whether the diff touches any of the 79
`prototype/classic` files:

| class | merges | merge-side cost |
|---|---:|---:|
| touches `prototype/classic` (Qt surface really changed) | 16 | 2.02 h |
| touches none of it | **23** | **2.92 h** |
| — of which docs-only (every path `docs/` or `*.md`) | 7 | 0.88 h |

The 23 include today's seven docs-only merges (#1155, #1167, #1169, #1171,
#1172, #1173, #1177 — four of them named in the brief) and the small-pin merge
#1181. Each restored an exact cache hit, recompiled ~10 TUs, and then spent five
minutes sampling the idle CPU of a binary whose Qt inputs were byte-identical
to the previous run's.

Cost is decoupled from relevance. Six merges from today, PR-side plus merge-side
successful runs on the branch:

| PR | changed | touches Qt? | successful `qt-evidence` | 
|---|---|---:|---:|
| #1177 | docs only, 15 files | no | 15.9 min |
| #1171 | docs only, 2 files | no | 15.3 min |
| #1173 | docs only, 1 file | no | 16.0 min |
| #1172 | docs only, 1 file | no | 16.0 min |
| #1181 | pin resolution, 4 files | no | 16.2 min |
| #1182 | classic window attribution, 5 files | **yes** | 15.3 min |

A one-file documentation change and a change to `prototype/classic` cost the
same 15–16 minutes of green `qt-evidence`. That is the waste, stated as
precisely as the data allows.

## 5. The waste, priced

Per day at today's mix:

* 23 of 39 merges (59%) needed no Qt evidence. Their merge-side runs alone cost
  **2.92 h**; the seven provably docs-only merges cost **0.88 h** on the merge
  side and about **1.5 h** including their PR-side runs.
* The whole day's `qt-evidence` wall clock is **22.5 h** across 218 runs. The
  fixed 300-second sample is measurable as **3.25 h** on the 39 merge runs
  (11 705 s of 17 799 s), and it recurs on the PR side: the 119 successful PR
  runs alone account for **9.9 h** at 300 s each, before counting the runs that
  were superseded mid-flight.

Projected to the 30-merge day in the brief, keeping today's 17.9% docs-only
share: ~5.4 skipped merges × ~15.8 min (PR plus merge run) ≈ **1.4 h/day**
recovered by the patch below, and roughly **41 min/day** if only merge-side
runs are counted.

A wider gate — restricting the 300-second idle sample to changes that touch
`prototype/classic` — would reach the 59% class and recover about **2.2 h/day**
of merge-side runner time at today's mix. That is a different change, and it is
not in this patch; see §9.

## 6. The change: a scope step, not a path filter

The obvious implementation is wrong here. `qt-evidence` is a **required status
check** on the integration branches — branch protection reports `strict: true`
with contexts `foundation`, `qt-evidence`, `fake-gio-launch-fixture`. A
trigger-level `paths:` or `paths-ignore:` filter does not make the check pass
for a docs-only PR; it prevents the run from existing, so the required check is
never reported and the PR is blocked **permanently**. That is strictly worse
than eight minutes.

`qt-evidence-path-filter.patch` therefore keeps the workflow always running and
the check name unchanged, and gates the work inside the job. The repository has
already adopted this reasoning once: `.github/workflows/pins.yml` carries the
comment "Do not add a `paths:` filter. A required check that a filter skips is
reported as skipped", and runs its pin audit on every PR for that reason.

1. **`Decide whether this change can reach the compiled Qt evidence`**
   (`id: qt-scope`) runs immediately after checkout. It computes the changed
   path set against the merge base and sets `needs_qt`.
2. Every expensive step gains
   `if: steps.qt-scope.outputs.needs_qt == 'true'`. The cache save becomes
   `success() && ...`, the artifact upload `always() && ...`.
3. **`Record the qt-evidence scope verdict`** runs `if: always()` and prints
   `QT_EVIDENCE_SKIPPED: <n> changed path(s), none of which can reach
   prototype/classic` so a skip is auditable in the log rather than silent.
   The scope step writes the same verdict to `$GITHUB_STEP_SUMMARY`.

The skip set is a short **allowlist of Qt-irrelevant paths** — `docs/*`, `*.md`,
`LICENSE*`, `NOTICE`, `SBOM.json`, `.gitignore`, `.gitattributes`, `CODEOWNERS`,
`.github/ISSUE_TEMPLATE/*`, `.github/PULL_REQUEST_TEMPLATE.md`. It is an
allowlist rather than a denylist of Qt paths on purpose: a file added in a
directory nobody thought of lands outside the allowlist and **runs** the job.
Everything uncertain fails open toward spending the 8 minutes:

| condition | verdict |
|---|---|
| diff cannot be computed (missing base, shallow clone) | run |
| base is the all-zero sha (branch creation) | run |
| `workflow_dispatch` | run |
| empty diff | run |
| any path outside the allowlist | run |
| every path inside the allowlist | **skip** |

Cost of a skipped run is job setup plus the scope step — seconds, not minutes.

## 7. Inverse risk: what a naive filter would wrongly skip

This is the part that makes a path filter dangerous, and the reason the
allowlist is framed around a single directory rather than around file
extensions. Everything below is a genuine reason to rebuild and would be
silently dropped by a filter keyed on "docs", "tests", "*.py" or "no C++
changed":

| change class | why it must run `qt-evidence` |
|---|---|
| `prototype/classic/main.cpp` | the host binary's entry point; compiled into `canopy-classic-spike` |
| `prototype/classic/Main.qml` | root scene; loaded at startup, and screenshots/frozen-identity depend on it |
| `prototype/classic/DockTile.qml` | dock rendering and the disclosure queue the probes assert on |
| any other `prototype/classic/*.qml` (`Theme`, `Wallpaper`, `SettingsPanel`, `NotificationCenter`, `LauncherOverlay`, `PreviewWindow`, `ShellMenu*`, `ClockLabel`, `FolderTile`, `WindowActivationIndicators`, `QuickControlsOverlay`) | loaded by the compiled binary through the Qt resource tree |
| `prototype/classic/CMakeLists.txt` | defines the four targets and the ctest registrations |
| `prototype/classic/*.h`, `*.cpp` (SafeUriOpen, SystemAppLauncher, LauncherModel, LauncherBackend, FileModel, FileManagerBackend, SingleInstanceGuard, TerminalBackend, NativeHostEventSource, WindowActivationState, RoundedDockIconProvider) | compiled units under test |
| `prototype/classic/tests/*.cpp` | the QTest bodies; they *are* the compiled assertions |
| **pinned assets** — `prototype/classic/assets/approved/icons` (8), `assets/approved/wallpaper`, `assets/owner_icons_20261126/icons` (8), `assets/icons`, `assets/wallpapers`, `assets/brand`, `assets/ui` | the eight-icon pack, the SHA-verified v3 render inputs, and the frozen-identity pixel gates all compare against these bytes |
| `.github/workflows/classic-qt.yml` | its own sha256 is part of the cache key prefix (`wf<16 hex>`); editing flags must not reuse a tree built by a different recipe |
| `tests/**` | 12 of these modules are the job's Python assertions (85 methods); a change to one is untested without the job |
| `tools/ci/run_qt_tests.sh`, `tools/check_five_dock_centering.py`, `tools/check_screenshot.py`, `tools/qt_smoke.py`, `tools/measure_qt.py` | the assertion and measurement code itself |
| pin manifests | a pin move can relocate a pinned asset that is itself a Qt input |

Concretely, a filter written as `paths-ignore: ['docs/**', '**/*.md',
'tests/**', '**/*.py']` would skip the Qt job for a PR that edits
`tests/test_classic_desktop_integration.py` (one of the 12 real assertion
modules) and for a PR that moves a pin the assets depend on. A filter written as
`paths: ['prototype/classic/**/*.cpp']` would skip `DockTile.qml`, every other
QML file, `CMakeLists.txt` and every pinned asset. Both look reasonable and both
lose evidence.

The patch avoids both mistakes: `tests/**`, `tools/**`, pins and every
`prototype/classic` path are outside the allowlist, so they always run.

## 8. Verification performed

| check | result |
|---|---|
| `git apply --check qt-evidence-path-filter.patch` on trunk | clean (rc 0) |
| apply round-trip, then compare to the validated file | byte-identical |
| YAML parse of the patched workflow | valid, 33 steps, scope step present |
| `bash -n` on every `run:` block of the patched workflow | 29 blocks, 0 failures |
| scope logic executed against 12 real git states | 12/12 as specified |
| `.github/` in the branch | unmodified (`git status --porcelain .github/` empty) |
| pins | 48/48 unchanged — the change set is two new files, so no pin manifest, pinned asset or pin constant moves |

The 12 executed cases: docs-only (1 and 3 files), metadata-only, `DockTile.qml`,
`main.cpp`, a Qt assertion module under `tests/`, `classic-qt.yml` itself, docs
plus one pinned asset, all-zero base sha, `workflow_dispatch`, and an empty
diff. Only the two documentation/metadata-only cases skipped; every other case,
including all four fail-open paths, ran the job.

## 9. What this does not do

* It does not touch branch protection, required contexts, `strict`, or any
  workflow file. Applying the patch is the owner's action; the branch carries
  the patch only.
* It does not shorten the 300-second idle sample, which is 65.8% of every run
  and 14.8 h of today's wall clock. Restricting that sample to changes that
  touch `prototype/classic` is the larger lever (§5) and deserves its own
  reviewed change, because it narrows what a green `qt-evidence` means.
* It does not address supersession, which `CI_CAPACITY_20261204.md` measured at
  28.5% of runs. Fewer-lane-hours and less-churn multiply; neither replaces the
  other.

## 10. Reproduce

```
gh run list --workflow=classic-qt.yml --event push --limit 100 \
  --json databaseId,headSha,createdAt,updatedAt,displayTitle
gh run view <id> --json jobs      # per-step startedAt/completedAt
gh run view <id> --log | grep -aE 'QT_CACHE_(HIT|MISS): qt-evidence'
gh run view <id> --log | grep -aA8 'Cacheable calls'
git diff --name-only <merge>^1 <merge>            # merge surface
git ls-files prototype/classic                    # the 79 build inputs
git apply --check qt-evidence-path-filter.patch
```

The 23-hit / 16-miss split and the 39/39 correlation between "touches
`prototype/classic`" and "exact cache miss" are reproducible from the run list
alone; no fixture is stored for them.
