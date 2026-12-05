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

### DECISION REQUIRED — who propagates a confirmed save

> DECISION REQUIRED — `preference_change` propagation.
> Owner: repository owner (`DevTunaSoft`).

Until that marker is replaced by a Decision, `SettingsPanel.qml` must not gain
a handler for `preferenceChanged`, and no file outside this record may change
for it. The question is decidable only against the tree as it is; every line
number below is `7bfb8b8d`.

#### Observed call chain (source-level; nothing compiled or run)

A save crosses four components in seven observable steps. Only steps 5 and 6
change policy state, and only when the controller is the compiled bridge:

| # | Site | What happens |
|---|---|---|
| 1 | `SettingsPanel.qml:193` | `function setValue(key, value)` starts; `canSet()` requires `setPreference` on the resolved controller. |
| 2 | `SettingsPanel.qml:200` | `accepted = preferencesController().setPreference(key, value) === true` writes through whichever adapter won resolution. |
| 3 | `SettingsPanel.qml:208` | `if (accepted && viewFor(key).value === value)` re-reads the durable value; a `true` return that did not change the value is not a save. |
| 4 | `SettingsPanel.qml:211` | `preferenceChanged(key, value)` — the QML signal, emitted only after step 3 confirms. |
| 5 | `main.cpp:142-152` | **Compiled bridge only:** `SettingsPreferencesBridge::setPreference` writes `QSettings`, calls `sync()`, then `emit preferenceChanged(key, value)`. |
| 6 | `main.cpp:3190-3196` | `QObject::connect(&settingsPreferences, &SettingsPreferencesBridge::preferenceChanged, ...)` calls `reducedMotion.setUserPreference(value)` when the key is `reduced_motion`. |
| 7 | `main.cpp:222`, `:3688` | `setUserPreference` emits `reducedChanged`; the object is exposed to QML as `canopyReducedMotion`. |

Controller resolution decides which step-2 path runs (`SettingsPanel.qml:55-63`):
an explicitly injected `controller` wins, then `canopyPreferencesStore`, then
`canopySettingsPreferences`. The compiled shell always injects the last one —
`initial.insert(QStringLiteral("controller"), QVariant::fromValue<QObject *>(&settingsPreferences))`
at `main.cpp:3946-3947` — so the non-C++ branches are unreachable in the
compiled shell as it stands.

What is absent matters as much as what is present:

* **Nothing reads the store on save except the panel itself.** The only reads
  are `adapter.view(key)` from `viewFor()`, `adapter.reload()` from
  `refreshStore()` when the panel opens, and the post-save `viewFor()` re-read
  at step 3. `PreferencesStore` is a plain class with no observer API: the file
  contains no `connect`, `subscribe`, `listener`, `callback` or `signal`, and
  the class has no base class.
* **No host registers `canopyPreferencesStore`.** The token appears only at
  `SettingsPanel.qml:59-60` and in `tests/test_c100_preferences_store.py:931`.
  No `setContextProperty`, Python host or composition root binds it.
* **The dependent policy has no presentation consumer.** `canopyReducedMotion`
  is registered (`main.cpp:3688`) and `ReducedMotionBridge` offers `duration()`
  and `motionAllowed()`, but no `.qml` file contains either method call or the
  context-property name. Today the policy is a correctly wired object that
  nothing draws with.

The honest statement is therefore narrower than "the save is lost": on the
compiled path the save already reaches `ReducedMotionBridge` through the C++
signal. On a non-C++ adapter path the only notification is the QML signal at
step 4, and nothing consumes it. Silent divergence is a property of a host
that does not exist in this tree yet.

#### The three candidates

**Option A — `SettingsPanel` propagates the save.**

* *Changes:* after the step-3 confirmation the panel notifies the policy
  itself, for example `canopyReducedMotion.setUserPreference(value)` when
  `typeof canopyReducedMotion !== "undefined"`, or a QML `Connections` on its
  own signal.
* *What breaks:* the view gains the policy object's name and the key mapping.
  A host without that object must take a guarded no-op, which is silent by
  construction. The compiled path delivers twice: the bridge emits at step 5
  during `setPreference`, the panel emits at step 4 afterwards;
  `setUserPreference` returns early when the normalized value is unchanged
  (`main.cpp:223-225`), so the second call is a no-op, but two places must now
  agree.
* *What a test can assert:* today, that `SettingsPanel.qml` contains no
  occurrence of `canopyReducedMotion` (A-INV below). After a decision: one
  policy call after a confirmed save, none after a refused or unconfirmed one,
  and a guard for hosts without the object.
* *Cost:* about three QML lines plus behavioural tests; no C++ or build. Every
  host must still register `canopyReducedMotion`.
* *Owner must accept:* the presentation layer owns policy propagation, and the
  policy object becomes part of the panel's contract.

**Option B — the compiled shell propagates when it observes the save.**

* *Changes:* `main.cpp` connects the panel item's existing QML signal to
  `ReducedMotionBridge`, next to the existing C++-signal connection at
  `3190-3196`. The shell then observes the confirmed save whichever adapter
  performed it.
* *What breaks:* only a host that runs this shell is covered; a future
  non-compiled host must repeat the wiring. On the compiled path the policy is
  updated twice per save (step 5, then step 4): idempotent, but ordered — the
  bridge call happens inside `setPreference`, before the panel's re-read.
* *What a test can assert:* today, that `main.cpp` has exactly one connection
  from `SettingsPreferencesBridge::preferenceChanged` and none from the panel's
  `preferenceChanged` signal (B-INV). After a decision: a connection whose
  sender is the panel item and whose receiver is `reducedMotion`.
* *Cost:* about six C++ lines and source-level tests; no new QML or store API.
  Runtime proof needs a Qt build, which this record does not claim.
* *Owner must accept:* propagation is shell policy; every host repeats or
  shares it; double delivery stays idempotent.

**Option C — the store adapter notifies subscribers.**

* *Changes:* `PreferencesStore` gains a subscriber API invoked after a
  successful `set()`, and a host bridge subscribes and calls
  `ReducedMotionBridge`. Because `PreferencesStore` is not a `QObject`, QML
  still cannot receive it directly, so a bridge object is needed anyway.
* *What breaks:* the store's deliberate boundary. Its module docstring says
  decisions are pure and only `PreferencesStore` performs I/O; every import is
  standard library. A callback registry makes delivery part of the store and
  makes every adapter implementation responsible for matching it, including
  same-value no-ops (`preferences_store.py:762-763` returns before writing) and
  refused writes.
* *What a test can assert:* today, that the file has no subscriber API and the
  class is not a `QObject` (C-INV). After a decision: a subscriber fires once
  per confirmed save, not on a same-value no-op, not on a refused write, and a
  subscriber failure does not undo durable bytes.
* *Cost:* highest — a new public API, a bridge, adapter-conformance rules and
  tests for no-op, refusal and exception. It changes the module with the
  strictest stated contract.
* *Owner must accept:* the store owns delivery, not only persistence, and every
  adapter must implement the same notification semantics.

#### Invariants checked today

These are the falsifiable claims the accompanying test pins. They record the
present tree, not a preference:

| ID | Invariant | Checked by |
|---|---|---|
| A-INV | `prototype/classic/SettingsPanel.qml` contains no `canopyReducedMotion`, so panel-side propagation would have to add it. | `tests/test_c100_preference_propagation.py` |
| B-INV | `prototype/classic/main.cpp` has exactly one connection from `SettingsPreferencesBridge::preferenceChanged` and none from the panel's QML signal. | same |
| C-INV | `canopy_features/settings/preferences_store.py` has no `connect`, `subscribe`, `listener`, `callback` or `signal` token and no `QObject` base. | same |
| S-INV | No production file registers `canopyPreferencesStore`; nothing outside the panel reads the store on save. | same |

#### Ranking and recommendation

*Criterion:* fewest new interfaces, while the observed event is the one that
already means "confirmed save", and policy precedence stays in the single
component that owns it (`ReducedMotionBridge`).

1. **B — compiled shell observes the save.** It reuses the signal emitted only
   after the durable re-read (step 3 to 4) and extends the file that already
   owns adapter-to-policy wiring (step 6). No new API; the store stays
   data-only; the view stays policy-free. Coverage is the compiled shell,
   which is the only host that exists.
2. **A — panel propagates.** Same event, no C++ change, but splits one
   responsibility across two files and puts the policy's name in the view. Its
   guard turns "host does not expose the policy" into a silent no-op, which is
   the failure mode this record exists to remove.
3. **C — store notifies.** The broadest coverage in principle — every adapter
   save passes through the store — bought with a new public API on a module
   whose contract is deliberately Qt-free, plus a bridge. Highest cost and the
   most new invariants; justified only if the owner requires the guarantee for
   hosts that do not run this shell.

*Recommendation:* **B**, on that criterion. It makes the already-confirmed save
visible to the policy in the component that already performs that exact wiring,
without teaching the view about policy or the store about delivery. The
recommendation changes to C if the owner's requirement is "every host,
including a future non-compiled shell": B cannot cover a host it does not run,
and A cannot cover one that does not expose `canopyReducedMotion`.

Nothing above is implemented: the QML signal stays declared and unhandled, and
`tests/test_c100_dock_intent_coverage.py` still reports it as the one explained
`declared-intent-with-no-handler` row.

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
