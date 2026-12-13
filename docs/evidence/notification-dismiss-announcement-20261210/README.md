# What a dismissal says and draws now

Measured 2026-12-10 offscreen with the real `prototype/classic/NotificationCenter.qml`
in a real `QQmlEngine` (`QT_QPA_PLATFORM=offscreen`, `QT_QUICK_CONTROLS_STYLE=Basic`,
Qt 6.12.0). No VM, no guest, no compositor, no AT-SPI. The two findings are rows
13 and 14 of `docs/evidence/classic-interaction-audit-20261210`.

## How it was measured

One C++ probe, checked in as `tests/test_c100_notification_dismiss_announcement.py`:

* the centre is loaded offscreen, parented to the window content item and driven
  through `openCenter()` - the entry point the shortcut and the compiled fixture
  use;
* a connected trusted controller and a panel model with the real contracts
  (`render()` / `dismiss()` over a 64-hex identity) are injected exactly as
  `Main.qml` injects them;
* the dismiss control is clicked with a real `QMouseEvent` press and release at
  the button's own centre;
* announcements are read from `QAccessible`, the layer the platform bridge
  consumes: an update handler records every `Announcement` message and every
  `Alert` source, and the rendered labels are read through
  `QAccessibleInterface` (`role`, `Name`);
* `canopyStatusAnnouncer` is the C++ bridge from `main.cpp` with its body
  unchanged - only its compile-time answer to `nativeAnnounceAvailable` is
  supplied by the run, so both branches of the same guarded call are measured on
  one Qt.

## Findings, before and after

| # | Finding | Before (`5b8dc016`) | After |
|---|---------|--------------------|-------|
| 13 | The all-dismissed sentence is drawn twice | `AFTER_DRAWN_COUNT 2`: the caption and the card both rendered `No current notifications — 1 dismissed`, and both exposed that name through `QAccessible` (`role 41`) | `AFTER_DRAWN_COUNT 1`: only `canopyNotificationAllDismissedLine` is visible (`AFTER_CAPTION_VISIBLE 0`, `AFTER_CARD_VISIBLE 1`), and it is the one node that carries the sentence |
| 14 | A dismissal is not announced | `ANN_COUNT 0`, `ALERT_COUNT 0`, `BRIDGE_CALLS 0` - nothing reached the accessible layer | `ANN_COUNT 1`, `ANN_MESSAGE Dismissed Deploy finished — no notifications left`; focus still lands on Close |
| - | Dismissing one of two rows (adjacent case) | Row removed, focus on the surviving row, but `ANN_COUNT 0` | `ANN_MESSAGE Dismissed Deploy finished — 1 notification left`, `AFTER_FOCUS_OBJ canopyNotificationRow`, `AFTER_FOCUS_A11Y_NAME Build failed — 3 tests are red`; the sentence does not say the panel is empty |
| - | A refused dismissal | silent | still silent: `ANN_COUNT 0`, `ALERT_COUNT 0`, `BRIDGE_CALLS 0`, the row stays |

## The announcement strings

Composed by `dismissAnnouncement(summary, remaining)`, where `remaining` is the
model's rendered count *after* the re-render:

| Outcome | Sentence |
|---|---|
| last row dismissed | `Dismissed <title> — no notifications left` |
| one of two dismissed | `Dismissed <title> — 1 notification left` |
| n > 1 remain | `Dismissed <title> — n notifications left` |
| Dismiss all | `Dismissed all notifications — no notifications left` |

Delivery is the pair every Classic status label uses:
`Accessible.announce(text, Accessible.Assertive)` when
`canopyStatusAnnouncer.nativeAnnounceAvailable`, otherwise
`canopyStatusAnnouncer.announce(carrier, text)` with `carrier` set to the state
line the panel has just landed on. Measured on that path:
`BRIDGE_CALLS 1`, `BRIDGE_TEXT Dismissed Deploy finished — no notifications left`,
and the raised Alert lands on `canopyNotificationAllDismissedLine`, whose name is
`No current notifications — 1 dismissed`. That is what the Qt < 6.8 fallback
delivers: the platform reads the carrier's own name, so the sentence the fallback
speaks is the state line - the same outcome without the row title. The native
path carries the sentence verbatim.

## The frames: nothing moved

The same probe at 1200x750 reports the scene geometry of the panel in the
all-dismissed state, once against `5b8dc016`'s component and once against this
one. Every box is identical; the only difference is the caption's visibility.

| item | before | after |
|---|---|---|
| panel | `340,144 520x462` | `340,144 520x462` |
| caption | `360,187 480x12` **visible 1** | `360,187 480x12` **visible 0** |
| disclosure | `360,207 480x12` visible 0 | `360,207 480x12` visible 0 |
| all-dismissed card | `360,231 480x180` visible 1 | `360,231 480x180` visible 1 |
| card sentence | `374,313 452x15` | `374,313 452x15` |

## What changed

* `prototype/classic/NotificationCenter.qml` - the caption is drawn only for a
  filled list (`has-items`), so the all-dismissed card owns its sentence alone;
  `dismissAnnouncement()`, `stateLine()` and `announceDismissal()` are new, and
  `dismissNotification()` / `dismissAllNotifications()` call the announcer once,
  only after the model said a row really went. No colour, geometry, font, radius,
  spacing or visible string changed.
* `tests/test_c100_notification_dismiss_announcement.py` (new) - the probe and the
  nine assertions above.
* `tests/test_classic_launcher_grid.py` - its status-line assertion required the
  caption for every non-empty state, which is the duplicate; it now requires one
  visible state line per state.

## What is not claimed

* No AT-SPI tree, no screen reader, no Linux guest and no compositor. Everything
  above is offscreen Qt 6 and the `QAccessible` layer beneath the platform bridge.
* The fallback branch is measured on Qt 6.12 through a bridge whose
  `nativeAnnounceAvailable` is supplied by the run; no Qt 6.4 build was executed.
* Two-row dismissal is measured for the first row of two; a three-row panel and
  the last-row-of-many position are not measured.
