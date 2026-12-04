# State matrix recount — 2026-12-04

The shell state matrix is enumerated by `tools/qa/state_matrix.py` and audited by
`tools/qa/state_matrix_verify.py`. This page is the recount, not the ledger: every
number below was printed by one of those two commands, and the panels added
tonight are listed with the one shell cell that contains them.

## 1. The model

Six interactive dimensions, enumerated as a cartesian product:

| dimension | values |
|---|---|
| panel | closed, launcher, quick-controls, settings, notifications |
| menu | none, open-unfocused, open-focused, submenu |
| pointer | idle, hover-dock, hover-panel, dragging |
| focus | none, overlays, dock-tile, window-content |
| session | unlocked, locked |
| input-method | none, active |

`1280` combinations. Five impossibility rules remove `756` combinations with a
reason (the lock screen covers every surface, a menu is its own focus scope, and
so on). `524` remain reachable.

These are **shell** states. A row inside a panel — a `Read-only` badge, a
connected network status, an `Audio · Volume 40%` detail — is content *inside*
the panel cell, not a seventh dimension. Adding row values to `DIMENSIONS`
would multiply every menu/pointer/focus combination by every row value; that is
the inflation item 4 of the brief forbids. The roster in §5 names them without
counting them as shell coverage.

## 2. Counts before and after the recount

| step | total | reachable | impossible | covered | missing | source |
|---|---:|---:|---:|---:|---:|---|
| written record on the trunk | 1280 | 524 | 756 | 0 | 524 | `docs/evidence/FACTS_2026-12-04.md` §6 (`COVERED 0, MISSING 524`) |
| written record in the brief | 1280 | 524 | 756 | **10** | **514** | no tool output on this tree; not reproducible |
| `state_matrix.py` on this branch | 1280 | 524 | 756 | **2** | **522** | command below, exit 0 |
| `state_matrix_verify.py` on this branch | 1280 | 524 | 756 | **2** | **522** | command below, exit 0 |

The `10 verified / 514 missing` figure has no command behind it. The trunk's own
facts page records `0 / 524`; the claims work this branch extends (PR #1009)
records `2 / 522`. The recount therefore corrects `10 / 514` to `2 / 522` and
names the two claims in §3.

### Proof

```
$ python tools/qa/state_matrix.py --claims tools/qa/state_claims.json
state matrix: 1280 combinations, 524 reachable, 756 impossible
id order: panel | menu | pointer | focus | session | input-method
COVERED 2  MISSING 522  IMPOSSIBLE 756
...
$ echo $?
0
```

```
$ python tools/qa/state_matrix_verify.py
recount: the state matrix with tonight's panels

state matrix: 1280 combinations, 524 reachable, 756 impossible
COVERED 2  MISSING 522  IMPOSSIBLE 756

claims audit: 2 honest, 0 rejected

panel states gained tonight: 9 values in 6 groups
  matrix lists separately: 0
  reachable from the compiled UI: 3
  unreachable, declared not-missing: 6
  claimable by a transition test: 0
$ echo $?
0
```

## 3. The two claims, and whether they ran

Both claims satisfy PR #1009's rule: the cited assertion can only be produced
after the transition, so it is false with the state off.

| state | driving test | transition token | assertion | honest? |
|---|---|---|---|---|
| `quick-controls/none/idle/overlays/unlocked/none` | `test_c100_state_claims_quick_controls.py::QuickControlsBridgeCompiledTests::test_bridge_open_transitions_the_real_overlay` | `QuickControlsBridge` | `BRIDGE_OPENED 1` | yes |
| `settings/none/idle/overlays/unlocked/none` | `test_classic_settings_reachability.py::CompiledFixtureTests::test_compiled_settings_shortcut_and_dock_paths` | `--self-test-settings` | `SETTINGS_SHORTCUT_FIXTURE_PASS` | yes |

`--execute` runs each cited method in this environment:

```
$ python tools/qa/state_matrix_verify.py --execute
execution in this environment:
  PASS     quick-controls/none/idle/overlays/unlocked/none (OK)
  SKIPPED  settings/none/idle/overlays/unlocked/none (OK (skipped=1))
```

The quick-controls claim is exercised (the Qt 6 C++ toolchain is present). The
settings claim is **structurally honest but not executed here**: its fixture
needs `CANOPY_CLASSIC_BINARY`, which is not built in this tree. It stays counted
as `COVERED` because the claim is about the test's assertion, not about this
host's build; the recount says plainly that only one of the two was observed.

## 4. Claims demoted

A claim whose assertion is true with the state off is not verified (PR #1009's
rule, explained for notifications by PR #1015: Qt 6 inherits
`Item.visible` from a parent, so a child label is visible while the overlay root
is hidden).

| state | why it is not verified | decided by |
|---|---|---|
| `launcher/none/idle/overlays/unlocked/none` | probe reads the grid surface's `visible` (`!catalogueEmpty`), true while the overlay root is hidden; `openLauncher()` is not required | PR #1009; re-derived by `audit_claim()` |
| `notifications/none/idle/overlays/unlocked/none` | probe reads the disclosure label's `visible`, inherited from the open path; `emptyMessage()` is non-empty on a closed centre, so `openCenter()` is not required | PR #1009, explained by PR #1015 |
| quick-controls network row (tonight) | only test parses the QML and calls the pure mapping; it passes with the panel closed | this recount; not claimed |
| settings host-status rows (tonight) | only test parses `SettingsPanel.qml`; it never opens the panel and never injects `hostStatus` | this recount; not claimed |

The first two are now honestly `MISSING`. The last two were never in the claims
file; the recount refuses to add them for the same reason.

## 5. States the panels gained tonight

Nine row values in four named additions, split into six roster groups. None is a
separate shell state: each is content inside
`quick-controls/none/idle/overlays/unlocked/none` or
`settings/none/idle/overlays/unlocked/none`. "Matrix lists?" is therefore **no**
for all of them, and the honest question is reachability plus whether a test
drives the state.

| state added tonight | source | matrix lists? | owning cell | cited test | drive kind | values | reachable | not reachable (declared) |
|---|---|---|---|---|---|---|---|---|
| `stateReadOnly` | #1012 | no | quick-controls cell | `test_c100_quick_controls_row_semantics.py::RowSemanticsTests::test_a_row_with_a_status_reads_read_only_with_the_status_as_detail` | static (parses QML, calls the pure map) | 1 | **1** (`read-only`) | 0 |
| three-state network row | #1012 | no | quick-controls cell | same static test | static | 3 | **2** (`read-only`, `unavailable`) | **1** (`available`) |
| settings host-status rows | #1042 | no | settings cell | `test_c100_settings_host_status_rows.py::SettingsHostStatusRowsTests::test_read_only_marker_exists_and_is_unambiguous` | static | 4 | **1** (`absent`) | **3** (`observed`, `unreadable`, `unreported`) |
| volume detail (`· Volume N%`) | #1013 | no | quick-controls cell | `test_classic_quick_controls_state.py::RowTextAgreesWithBadgeTests::test_available_pending_and_unavailable_rows_read_one_state` | static (pure mirror) | 1 | 0 | **1** (`volume`) |

The `control` row also has a `PENDING` value that #1012 does not put in its
three-state table. It is the ninth value: `PENDING` is **not reachable** (no
compiled path emits `no-host-observation`), so the totals are nine values,
three reachable, six declared unreachable.

`stateReadOnly` and the network row's `READ_ONLY` are the same value seen twice:
the first is the named state, the second is its place in the row. The roster
counts it once.

Summary: **3 of 9 row values are reachable** (`READ_ONLY`, `UNAVAILABLE`,
settings `absent`); **6 are unreachable and are not counted as missing coverage**
(`AVAILABLE`, `PENDING`, settings `observed`/`unreadable`/`unreported`, volume
detail). **0 are claimable** because every cited test is a static QML parse or a
pure-function call, not a transition drive.

## 6. Why the unreachable values are declared, not counted

The brief says not to inflate: a row the UI cannot reach is not missing
coverage. The evidence is in read-only code:

- **`AVAILABLE`** — `QuickControlsHostStatusBackend::view()` and the host-state
  controller both call `insertDecision(result, "control", false, ...)` with a
  denial reason (`no-host-interface` / `privileged-host-change`). `controlState`
  returns `stateAvailable` only when `reason === "ok"`. No compiled path does.
- **`PENDING`** — the first pending branch needs
  `reason === "no-host-observation"`. The compiled host never emits that token.
- **settings `observed` / `unreadable` / `unreported`** — `SettingsPanel.qml`
  declares `property var hostStatus: null`, but `main.cpp` creates the panel with
  only `controller` and `overlayPriority` (the probe is attached to the
  quick-controls overlay, not the settings panel). `hostReading()` therefore
  always returns `hostStateAbsent`.
- **volume detail** — `probeAudio()` sets `detailKind = "audio_card"`; no probe
  sets `volume`. `SettingsPanel.qml`'s `audioStatusLabel()` has no volume branch,
  so the settings rows cannot show it either.

These are capability gaps, not suite gaps. They belong in the roster with a
reason, which is where they now live; they are excluded from `MISSING`.

## 7. Reproduce

```
python tools/qa/state_matrix.py --claims tools/qa/state_claims.json
python tools/qa/state_matrix_verify.py
python tools/qa/state_matrix_verify.py --format roster
python tools/qa/state_matrix_verify.py --execute
python -m unittest tests.test_c100_state_matrix_verify
python tools/check_foundation.py
```

The verifier exits `0` when the matrix is valid, every claim is
transition-dependent, and every roster value is either reachable or carries a
reason. `--fail-on false-verified` turns a claim that is true with its state off
into exit `1`; the shipped ledger has none.
