# Native host wiring (M2/M3 display response)

Status: **DRAFT for independent review**. No merge, no self-approval, no
protected-branch change by this worker.

Base: `ec910d7a7275296ecbc8b5e5c459d356205165d1`
(`integration/canopy-plasma6-20261127` live tip at branch point).
Production source head: `d242fc95a60ec750051c801bd97fecdaa0f57ba4`; the
artifacts and independent-review checks are pinned at exact head
`dfbe27f1776b48a27ca2b9b4d60dafed6c2f8186`, which added evidence files only.
The subsequent evidence-gap remediation changes documentation, the evidence
index and evidence tooling only; no production or compiled source is altered.
Owner directive: `Canopy_LacOS_Master_Execution_Directive_2026-11-28_Rev3.md`,
SHA-256 prefix `1fba4b1e`, M2/M3 sections and evidence-label rules.

## What changed

1. `prototype/classic/main.cpp` adds one `NativeDisplayHostBridge` QObject:
   - connects `QGuiApplication::screenAdded`, `screenRemoved`,
     `primaryScreenChanged` and each `QScreen::geometryChanged`,
     `logicalDotsPerInchChanged`, `physicalDotsPerInchChanged`;
   - adapts each signal through the same decision table as
     `canopy_features/dock/display_change_response.py` and
     `canopy_features/dock/display_scaling_contract.py`, including the frozen
     dock-bounds check, nearest-supported-resolution clamp, half-up logical
     pixels, 150% trap, bounded 64-plan history and duplicate suppression;
   - applies **only** `relayout` plans to the existing `QQuickWindow`
     geometry; never creates a window, compositor, service or binding;
   - is inert unless `--native-display-host` is passed, so approved visuals,
     dock geometry, screenshots and every existing self-test are unchanged.
2. `canopy_features/quick_controls/native_display_contract.py` is the Python
   side of the shared wire contract: a `ScreenObservation` producer, one-shot
   `NativeDisplayProducer` entry points, bounded plan encode/decode and the
   canonical vector source. It imports no Qt, opens no file and starts no
   service; it does not add a host-event topic or a second bus.
3. `scratch/native_host_wiring/` contains the generated vectors, compiled
   self-test log, parity gate, contract tests, build/config logs, the exact
   Plasma blocker capture and this PR's evidence index.

`ShellMenuBar.qml` and `QuickControlsOverlay.qml` are in the assigned file set
but are deliberately **not edited**: the QML rendered halves are byte-pinned
by `tests/test_nd041_native_settings_controls_wiring.py` and
`tests/test_classic_status_a11y.py`, and no visual change is needed for a host
entry point. `canopy_features/dock/display_change_response.py` is likewise
unchanged; PR #746 was open at authoring and owned that file, but it is now
CLOSED UNMERGED (`state=closed`, `merged=false`, `merged_at=null`, head
`050853173419c7224ab8875233f5ef1d7aea622c`), so no open PR owns that file.
This wiring consumes the contract at its current base without duplicating that
PR.

## Upstream service reuse and single-owner boundaries

- Observation is supplied by the running Plasma platform integration through
  Qt's screen API. There is no X11/Wayland probing loop, no KWin replacement,
  no additional compositor and no duplicated shell services.
- One bridge instance per process, one signal connection per screen, one
  bounded topology snapshot and one bounded plan history. The only periodic
  activity is the existing Qt event loop; there is no `QTimer`, thread,
  socket, process spawn or D-Bus service in the bridge.
- `--native-display-json` is a one-shot adapter command for a trusted
  read-only guest probe; it prints one bounded snapshot and exits. It is not a
  daemon and is not called automatically.
- The compiled host does not spawn Python. The Python producer and compiled
  bridge are two implementations of the same documented wire contract; the
  offline parity gate checks them against one generated vector set.

## Verification actually run

| Check | Command | Result |
| --- | --- | --- |
| Compile | `cmake -S prototype/classic -B <scratch build> -G Ninja && ninja -C <scratch build>` | MSYS2 UCRT64 Qt 6.12, rc=0; `cmake_configure.log`, `ninja_build.log` |
| Compiled self-test | `<build>/canopy-classic-spike.exe --self-test-native-display-host` (`QT_QPA_PLATFORM=offscreen`) | `CANOPY_NATIVE_DISPLAY_SELF_TEST_PASS: vectors= 13`, rc=0 (`compiled_self_test.log`) |
| Python/compiled parity | `python scratch/native_host_wiring/parity_check.py` | `verdict=PASS`, 13/13 vectors, zero wiring-marker or visual-path findings (`parity_report.json`) |
| Wire-contract tests | `python -m unittest discover -s scratch/native_host_wiring/tests -p 'test_*.py'` | `Ran 11 tests ... OK`, rc=0 (`contract_tests.log`) |
| Existing targeted suites | `python -m unittest tests.test_pe025_display_change_response tests.test_pe075_display_scaling_contracts tests.test_c100_reliability_screen_topology_change tests.test_quick_controls_host_state tests.test_quick_controls_host_injection tests.test_classic_status_a11y tests.test_nd041_native_settings_controls_wiring` | `Ran 109 tests ... OK`, rc=0 (`targeted_tests.log`) |
| Full suite | `PYTHONPATH=<worktree> python -m unittest discover -s tests` | `Ran 4671 tests in 680.816s`, `OK (skipped=49)`, rc=0 (`full_tests.log`, `full_tests.rc`) |

All of the above are **SYNTHETIC** source/offline checks on the Windows 11
host. The compiled binary is a Windows PE (`MZ`, `.exe`), not a Linux binary.

## Vector provenance: embedded synthetic fixtures

The compiled `--self-test-native-display-host` binary does **not** read an
external vector file. Its 13 expected cases and 18 input steps are embedded
as `kNativeDisplayCases` / `kNativeDisplaySteps` in
`prototype/classic/main.cpp`; this is an explicit fixture-in-binary design so
the offscreen self-test needs no runtime file access. Those fixtures are
**SYNTHETIC generated data**, produced offline by
`scratch/native_host_wiring/generate_vectors.py` from the Python contract and
pasted verbatim into the translation unit. The external mirrors are
`scratch/native_host_wiring/canonical_vectors.json` and
`scratch/native_host_wiring/canonical_vectors_cpp.txt`; their SHA-256 digests
are frozen in `parity_report.json`, `SHA256SUMS.txt` and `evidence.json`, and
the embedded C++ rows were compared row-for-row against the mirrored
fragment (`18` steps / `13` cases, zero row differences). The parity gate only
checks that the compiled program's 13 emitted log rows match the Python
contract's canonical expectations. It is an equivalence check between two
offline implementations, **not** an observation of a real Plasma monitor or
DPI event. `NATIVE_RUNTIME` remains `NOT_RUN`.

## GitHub check terminal state at the pinned head

The independent review was conducted while `qt-evidence` was still
`IN_PROGRESS`. Re-querying `gh pr view 754 --json statusCheckRollup` at the
exact pinned head `dfbe27f1776b48a27ca2b9b4d60dafed6c2f8186` showed all three
checks terminal: `qt-evidence` **COMPLETED / SUCCESS**
(`2026-11-28T09:08:58Z`, run `46128486358`, job `140928263798`),
`fake-gio-launch-fixture` **COMPLETED / SUCCESS**
(`2026-11-28T09:02:00Z`) and `foundation` **COMPLETED / SUCCESS**
(`2026-11-28T09:03:26Z`). These are CI build/smoke/Python checks at that
exact SHA; they do **not** change the `NOT_RUN` native-runtime classification.
After the evidence-only remediation commit the head advances, so the check
state on the new head must be re-queried and is not claimed here.

## Native runtime: `NOT_RUN`

Exact blocker and captured commands are in
`scratch/native_host_wiring/plasma_runtime_blocker.md`. No real Plasma screen
signal, monitor add/remove, DPI change, compositor behavior, screenshot or
screen-reader announcement was observed or claimed. The adapter flag exists,
but the guest has no supplied authorized login, its guest-execution service is
not ready, and no Linux build at this exact head was run in the guest.

## Resource / evidence note

- `SYNTHETIC`: compile result, 13 compiled vectors, 11 wire-contract tests,
  109 targeted Python tests, the 4671-test full suite and static source checks.
- `NOT_RUN`: real Plasma session, real monitor
  and scale changes, compiled Qt frames, screenshots, 24-hour endurance,
  PSS/CPU/GPU/wakeup measurement and screen-reader behavior.
- Deliberate bounds: one QObject, one bounded `QVector` (64), no cache,
  timer, thread, daemon, animation, artwork or visual edit. No stability,
  security, accessibility or approved-visual tradeoff is made.
- Screen-reader behavior: `NOT_RUN`. No announcement is added by this change.

## #756 reconciliation (successor patch, SCRATCH ONLY)

The 13 vectors above were generated at the pre-#746 base contract. With #746
absorbed into #756, `DisplayEvent.changes` makes a secondary add/remove a
distinct recovery event: `recovery_secondary_connect` is now `relayout/connect`
(not `no_op/unchanged`), a secondary removal is `relayout/disconnect`, and
`changes` participates in the dedupe signature. This successor re-generates the
canonical vectors from `handle_recovery_result` at the #756 contract, adds two
topology-change vectors, mirrors the new fixture into the compiled bridge, and
adds a CI-visible test mirror. The old compiled self-test log, parity report and
SHA-256 manifest are retained as `SCOPED_OLD_HEAD_HISTORICAL` and must be
regenerated by CI at the successor head before any release claim. `SYNTHETIC`
for all replay/static checks; `NOT_RUN` for compiled Qt, real Plasma and
screen-reader behavior. No visual, QML, asset or default-run path is changed.
