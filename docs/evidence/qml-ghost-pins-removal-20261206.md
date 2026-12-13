# Ghost pins removed — 2026-12-06

Follow-up to `docs/evidence/qml-dead-sweep-20261206.md` (#1174). That sweep
removed eight declarations and *reported* six pins that described things
nothing reaches. This change decides each one and removes the two that were
dead, plus the pins that named them.

Base: `0f1827ca` on `integration/canopy-plasma6-20261127`.

## Method

Re-derived, not trusted from the report. For every candidate, four sources:

1. **QML graph** — declarations (`property`, `alias`, `signal`, `function`,
   `id`) in `prototype/classic/*.qml`, and every dotted or bare use of the name
   in the same tree with comments stripped. A handler counts as a use:
   `Main.qml:314` `onApplicationSelected:` is the handler for
   `LauncherOverlay.applicationSelected`, and it is not inside a `Connections`
   block, which is why a `Connections {`-only search calls it unhandled.
2. **C++ string reads** — `setProperty`, `property("…")`, `invokeMethod`,
   `findChild`, `objectName`, and `QObject::connect(SIGNAL(...))` in
   `prototype/classic/main.cpp`.
3. **Evaluated QML** — the test tree, including QML built from strings
   (`test_classic_launcher_search.py`, notification probes) and any
   `QMetaObject::invokeMethod` naming a QML function.
4. **Pin tables** — a literal that names the item. A pin is a claim about the
   item, not a reader of it; it is listed so the signature of the ghost is
   visible, and it never rescues a declaration on its own.

## The six, re-derived

| # | Item | QML | C++ | Evaluated | Pins | Verdict |
|---|---|---|---|---|---|---|
| 1 | `WindowActivationIndicators.qml` `readonly property int liveWindowCount` | silent | silent | silent | `test_nd037…:104`, `test_c100_qml_dead_sweep:PINNED_ADAPTER_SURVIVORS` | **ghost — removed** |
| 2 | same — `function referenceStatus(windowId, serial, owner)` | silent | silent | silent | `test_nd037…:105`, survivor tuple | **ghost — removed** |
| 3 | same — `function activationForWindow(appId, originApp, windowId, serial, owner)` | silent | silent | silent | `test_nd037…:106`, survivor tuple | **ghost — removed** |
| 4 | `SettingsPanel.qml` `signal preferenceSaveFailed(string key, string value)` | silent (emitted at the refused-save branch, no handler) | silent | silent | `test_c100_preferences_store.py:890,942`, `test_c100_dock_intent_coverage.py:69` | **ghost — removed** |
| 5 | `SettingsPanel.qml` `signal preferenceChanged(string key, string value)` | silent | silent (C++ has a different, connected `SettingsPreferencesBridge::preferenceChanged`) | silent | ADR-0007, intent inventory | **stays** — see below |
| 6 | `LauncherOverlay.qml` `signal applicationSelected(string applicationName)` | **handled**: `Main.qml:314` | n/a | `test_c100_dock_intent_coverage` row `launcher_select`, `connected=True` | two source pins | **stays** — the report was wrong |

### Why 1–3 are dead

The compiled host reads exactly two properties off the adapter:

```
main.cpp:3799    const bool available = adapter->property("indicatorsAvailable").toBool();
main.cpp:3800    const int sequence  = adapter->property("sequence").toInt();
```

and then derives everything itself from `WindowActivationState`:
`state.isRunning(name)` (3812), `state.isActive(name)` (3813),
`state.resolveActivation(name, "Canopy")` (3815). `canopyWindowActivation`
(the context property at `main.cpp:7402`) has no reader in any QML file.
`activityForWindow`/`referenceStatus`/`liveWindowCount` were the QML face of a
contract observed only by the pin; the C++ members they forwarded to stay,
because `main.cpp`'s self-test and `test_nd037…` exercise
`WindowActivationState` directly.

After removal the adapter is pure data (properties only). Fail-closed did not
leave with the functions: `indicatorsAvailable` is false when the state is
null, untrusted or not `READY`, and the host turns that into `"REJECT"` itself
(`main.cpp:3815-3817`).

### Why 4 is dead and 5 is not

`preferenceSaveFailed` is the failure half of `setValue()`: the branch writes
`selectionMessage = titleOf(key) + " — " + failureReason(...)` and then emits.
Nothing handles it — no `Connections`, no `onPreferenceSaveFailed`, no C++
connect, no evaluated string. It duplicates the visible sentence, which is the
same argument ADR-0007 used to delete `settingsLaunchFailed`.

`preferenceChanged` is the success half, and ADR-0007 (`#preference_change`)
decided to keep it declared and unhandled: for a non-C++ store adapter, the
value is saved and confirmed but nothing propagates it to dependent policies,
and naming the component that should is an open owner question ("Do not add a
handler here without that decision"). Deleting it would overturn a recorded
decision and drop a classified `declared-intent-with-no-handler` row, not
remove dead weight. Left alone.

### Why `applicationSelected` was a false positive

Emitted in `choose()` when native launch is off or fails. Handled in
`Main.qml:314`, on the `LauncherOverlay` instance itself:

```qml
onApplicationSelected: function(applicationName) {
    if (applicationName === "Files")
        filesPreview.visible = true
}
```

The intent inventory records it as `connected=True` (row `launcher_select`).
Deleting it would break the Files launch path at load time — a build/run
break, not a cleanup.

### The three unread Theme constants: reported, not removed

`Theme.qml` `backgroundTop` (`#cbdff2`), `backgroundBottom` (`#eef2f8`) and
`indicator` (`#d8b87a`) have zero dotted reads in QML and no C++ reader.
`tileSize` is read by `test_agent55_visual_defect_regression` to recompute dock
width, so it is not in this group at all.

They stay because `Theme.qml` is an **owner-approved protected byte lock**:
`tools/protected_asset_guard.py:88` pins `899` bytes and
`f79ab1eb44c4ad953c03e17ac2f045dadadb289f89372aa118f7f19f3cffd866`, labelled
"Approved dock blobs in QML/Theme (tile geometry plus dock colours/spacing)",
and the literals are the frozen identity tokens asserted by
`test_classic_preview_scrollbar_theme.test_theme_identity_tokens_frozen` and
`test_classic_source.test_classic_defaults_to_light_appearance`.

Deleting one constant turns the protected-asset pin red. Proven on a copy of
the file, not by editing the tree:

```
state: wrong_sha256  actual acb941425a9f32cfa5e37e141f36a98679877f6a869865e37a1e8c9278f2799b
problems: ['SHA-256 mismatch: prototype/classic/Theme.qml', ...]
```

Refreshing that lock would assert a new owner-approved dock palette that no
owner approved, in exchange for zero rendered change (nothing reads the
constants) and zero budget (the budget counts `tests/` only). That is the
stop-and-report case, not a cleanup.

## Commits

1. `test(pins): drop the pins that named ghost QML surfaces` — the four pins
   that could be deleted while the declarations still existed. Green on its own.
2. `fix(classic): remove the QML declarations no edge reaches` — the three
   adapter projections and `preferenceSaveFailed`, plus the two pins whose
   *replacement* assertion ("the adapter declares no callable", "these literals
   are absent") is only true once the declaration is gone:
   `test_classic_window_activation_host.py` and `test_c100_qml_dead_sweep.py`.
   Both keep a real assertion; neither loses coverage of anything that runs.
3. `test(pins): refresh 1 stale pin` — `BASE_VISUAL_PROJECTION_SHA256`
   `SettingsPanel.qml`, rewritten by `tools/qa/pin_refresh.py` with the reason
   recorded in the table.

## Verification

* Base bytes: `python -m unittest tests.test_c100_qml_dead_sweep
  tests.test_classic_window_activation_host tests.test_c100_dock_intent_coverage`
  → **10 failures** (three adapter markers, three forwarded symbols, the
  adapter's `return`, `preferenceSaveFailed` declared, two intent-coverage
  drift rows). Green with the change.
* `python3 tools/qa/pin_audit.py check` → `48 pin(s): 48 match, 0 stale`.
* `collect_suite_cost` — see the PR body; within both ceilings.
* Full suite: `tools/ci/run_tests_sharded.py -w 4`.

## Budget

| measure | before (`0f1827ca`) | after | delta |
|---|---|---|---|
| test methods | 10 511 / 10 630 | 10 511 / 10 630 | 0 |
| test code lines | 95 671 / 95 884 | 95 675 / 95 884 | **+4** |

The QML tree lost 22 lines (20 in the adapter, 2 in `SettingsPanel.qml`), which
the budget does not count. The test tree gained 4 statement lines because the
negative pins that replace the survivor assertions are longer than the
assertions they replaced, and a one-method pin was replaced by a one-method
pin. No test method was lost. The +4 is the price of a pin that fails if a
ghost returns; a cheaper version would delete coverage instead.

## Not done here

No merge, no lander, no VM. `DockTile.qml`, the `Main.qml` dock block and its
`APPROVED_DOCK_FNV64` are untouched, as are `.github/`, the wallpaper, the
approved art and `Theme.qml`.
