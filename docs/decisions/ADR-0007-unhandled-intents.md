# ADR-0007: A declared intent either has a receiver or a recorded decision

Status: accepted, 2026-12-04. Base: `c91b13d6`, the tip of
`test/dock-intent-coverage-20261204` (#1069).

## Context

#1069 asked every dock and window intent where it arrives. Four declared
signals had no handler:

| Signal | Declared at | Emitted today | Row |
|---|---|---|---|
| `notificationSelected` | `prototype/classic/NotificationCenter.qml:125` | no | `notification_select` |
| `controlRequested` | `prototype/classic/QuickControlsOverlay.qml:254` | yes, `requestControl()` | `control_request` |
| `settingsLaunchFailed` | `prototype/classic/QuickControlsOverlay.qml:255`, `prototype/classic/SettingsPanel.qml:35` | yes, four sites | `settings_launch_failure` |
| `preferenceChanged` | `prototype/classic/SettingsPanel.qml:33` | yes, `setValue()` | `preference_change` |

A declared signal with no receiver is a promise the product does not keep.
The inventory can report it, but a report is not a decision: the next reader
cannot tell a defect from an accepted gap. This record makes one decision per
signal and the table now carries the decision reference, so its
`declared-intent-with-no-handler` class reports zero unexplained rows.

## Decision

| Signal | Disposition | Reference |
|---|---|---|
| `notification_select` | delete | `#notification_select` |
| `control_request` | delete | `#control_request` |
| `settings_launch_failure` | delete | `#settings_launch_failure` |
| `preference_change` | owner-decision | `#preference_change` |

Three signals are deleted with their declarations and emission sites, in the
same change as the inventory rows that named them. One stays declared and
unhandled because the component that should receive it has not been chosen;
it carries an `UNHANDLED-INTENT` marker naming this record.

## notification_select — delete

Declared as `signal notificationSelected(string identifier)` at
`prototype/classic/NotificationCenter.qml:125`.

Nothing emits it. The tree has no `notificationSelected(` call site, and the
row delegate (`canopyNotificationRow`) has exactly one action, the
`canopyNotificationDismissButton`. The rows the model renders carry `identity`,
`app`, `summary`, `body` and dismissal state — no target, URL or activation
field — and the panel's documented row action is dismissal
(`docs/CLASSIC_NOTIFICATION_DELIVERY_LIFECYCLE.md`, `NotificationCenter.qml`
header comment).

What a user would expect: clicking a notification opens or focuses the thing
that posted it. That expectation cannot be met from this tree: there is no
emitter, no selected-row state, and no host target to open.

Decision: delete the declaration. Consequence for the user: nothing visible
changes. Dismiss remains the only row action, as it already was; the product
stops implying an activation path it does not have, and the inventory stops
carrying a row nobody can act on.

## control_request — delete

Declared as `signal controlRequested(string domain, string action)` at
`prototype/classic/QuickControlsOverlay.qml:254`.

It is emitted at `QuickControlsOverlay.qml:548`, inside `requestControl()`,
immediately after `actionBridge.request(domain, action)` has already
performed the request. Nothing handles it: no `Connections`, no
`onControlRequested`, no C++ connect.

What a user would expect: pressing a quick-control button either performs the
action or says why it cannot. Both already happen — the host adapter performs
it, and `selectionMessage` reports accepted/refused in
`canopyQuickControlsMessage`. The signal is a second, post-hoc copy of an
outcome that was already delivered.

Decision: delete the declaration and its single emission. Consequence for the
user: identical behaviour, one less duplicate notification path. The one real
request path — `actionBridge.request(domain, action)`, documented in
`docs/classic-quick-controls-workstream.md` — is untouched.

## settings_launch_failure — delete

Declared twice: `signal settingsLaunchFailed(string domain)` at
`prototype/classic/QuickControlsOverlay.qml:255` and
`signal settingsLaunchFailed(string key)` at
`prototype/classic/SettingsPanel.qml:35`.

It is emitted at four failure sites: `QuickControlsOverlay.qml:527` and `:537`
in `openSettings()`, and `SettingsPanel.qml:219` and `:227` in
`openSystemSettings()`. Nothing handles it in either file, in `Main.qml`, or
in `main.cpp`.

What a user would expect: when Settings cannot be opened, the panel says so.
Every emission site already does exactly that by writing its bounded sentence
to `selectionMessage` before or instead of emitting, and the message label
announces the change (`A11Y-ANNOUNCE` block in the quick-controls message
label). The documented requirement is in-UI feedback, not an external event:
`docs/RELIABILITY_99_GATE_AUDIT.md` row R041, "App launch failures give
actionable in-UI feedback".

Decision: delete both declarations and all four emissions. The failure text
is unchanged and still shown; the signal was a duplicate of the message that
was already being set. Consequence for the user: no visible change.

## preference_change

Declared as `signal preferenceChanged(string key, string value)` at
`prototype/classic/SettingsPanel.qml:33`.

It is emitted at `SettingsPanel.qml:206`, after `setValue()` has written
through `preferencesController().setPreference(key, value)` and re-read the
durable value. Nothing in QML handles it.

The C++ signal `SettingsPreferencesBridge::preferenceChanged`
(`prototype/classic/main.cpp:159`) is a different declaration with the same
name; it *is* connected, to `ReducedMotionBridge` at `main.cpp:3191`. So a
save that travels through the C++ bridge already reaches the reduced-motion
policy. The QML signal would matter only when the store adapter is some other
trusted controller — `preferencesController()` accepts an injected controller,
`canopyPreferencesStore`, or `canopySettingsPreferences` — and in that case no
component in this tree is named as the observer that propagates the save to
dependent policies. That is an ownership question, not an implementation
detail this change may settle.

Decision: keep the declaration, unhandled, with an `UNHANDLED-INTENT:
preference_change` marker above it naming this record, and a decision
reference in the inventory row. Implementing a handler here would invent both
the receiving component and its behaviour.

Consequence for the user: no change today. The open risk is silent divergence
only for a non-C++ store adapter: the value is saved and confirmed, but a
policy that depends on it would not be told.

### Owner question

When a preference is saved through a non-C++ store adapter
(`canopyPreferencesStore`), which component owns propagating that save to
dependent policies such as reduced motion — `SettingsPanel` itself, the
compiled shell, or the store adapter? Until one is named, the signal stays
declared and unhandled; it must not gain a handler on a guess.

## What the table now reports

`tests/test_c100_dock_intent_coverage.py` gains a `Disposition` value and a
`decision` reference per open row. The report prints an explicit
`UNEXPLAINED (no handler, no decision)` count and annotates each
`declared-intent-with-no-handler` name with its reference, for example:

```
declared-intent-with-no-handler: 1 preference_change [docs/decisions/ADR-0007-unhandled-intents.md#preference_change]
UNEXPLAINED (no handler, no decision): 0 -
```

A fifth signal added without a decision is still a failure; a fifth signal
with a decision reference is not. Both directions are tested as negative
controls.

## Consequences

* Deleting a signal also deletes its emission sites and its inventory row, so
  no token or handler proof can dangle. A re-declared signal is unclassified
  by the existing drift gate again.
* The two panels keep their user-visible failure sentences and the one real
  control request; nothing about the approved visual identity changes.
* `preference_change` remains the single open `declared-intent-with-no-handler`
  row. It is not a defect to be silently fixed in a later cleanup: it is
  waiting on the owner answer above.

## Verification

Run from the change's worktree root:

```sh
python -m unittest tests.test_c100_dock_intent_coverage -v
python -m unittest tests.test_classic_quick_controls_state tests.test_c100_preferences_store -v
python tools/check_foundation.py
```

The first prints the inventory report (zero unexplained rows) before running
the gate. All checks are source-level: no Qt build, desktop session, VM or
visual acceptance is claimed.
