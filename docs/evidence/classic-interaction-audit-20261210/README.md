# What the withheld-tile capsule and the notification rows actually do

Measured 2026-12-10 offscreen at `b4f16a9f`, with the real QML in a real
`QQmlEngine` (`QT_QPA_PLATFORM=offscreen`, `QT_QUICK_CONTROLS_STYLE=Basic`, Qt
6.12.0). No VM was used and no guest claim is made here.

## How it was measured

Two throwaway C++ probes were compiled against the host's Qt 6 and the real
component files were loaded from the tree — not stubs, not a re-implementation:

* **Capsule** — `prototype/classic/Main.qml` loaded as the `ApplicationWindow`
  it is, with the real dock-population bridge shape (`offered()` /
  `withheldSentence()`) as a C++ `QObject`, whose sentences come from the real
  `DockRefusalText::launchRefusal` truth table. The probe drives real
  `QTest::keyClick` / `QTest::mouseClick` events at the window and reads
  `QAccessible` (`role`, `Name`, `Description`, `state().focusable`,
  `state().invisible`, the action list) — the same layer the Linux AT-SPI
  bridge reads. AT-SPI itself was **not** exercised; there is no guest here.
* **Notification centre** — `prototype/classic/NotificationCenter.qml` loaded
  offscreen with the real contract shapes: a connected trusted controller
  (`connected()` / `source()` / `allowedTopics()` / `snapshot()`) and a panel
  model with `render()` / `dismiss()` over a 64-hex identity, exactly the
  shape `canopy_features.notifications.panel_model` returns.

The notification half is now reproducible from the repository itself:
`tests/test_c100_notification_row_end_to_end.py` gained a case that dismisses a
row **through its own button** with a real pointer press and release.

## Findings

| # | Question | Answer | Evidence | Action |
|---|----------|--------|----------|--------|
| 1 | Is the capsule keyboard reachable and focusable? | Yes. `activeFocusOnTab: true`; a Tab walk from the first dock tile reaches `canopyDockWithheldAffordance` (step 35 of 60 at 1920x1080, step 33 with two withheld tiles). | `CAPSULE_REACHED_BY_TAB 35`, `CAPSULE_A11Y_FOCUSABLE 1` | none |
| 2 | What does AT read for it? | Role `Button`, name `Calendar not offered`, description `Calendar is not installed on this system` (the launcher's own sentence, not a second copy). With two withheld tiles the name is `2 apps not offered` and the description joins both sentences with `; `. | `CAPSULE_A11Y_ROLE Button`, `CAPSULE_A11Y_NAME`, `CAPSULE_A11Y_DESC` | none |
| 3 | Does it show that it is focused? | **No, before this PR.** Tab landed on it, but the only focus cue was the surface edge token `#e1faffff` widened from 1px to 2px — measured `#eef8fb` on the fill `#c1deed`, **1.30:1**. The dock tile's focus ring measures **4.03:1** on the same surface with `#496b82`. | `PIXEL_FOCUSED_BORDER #eef8fb` / `PIXEL_FOCUSED_FILL #c1deed` before; `PIXEL_FOCUSED_BORDER #496b82` after | **fixed** — the focused border takes the token `DockTile.qml` already uses, in both modes. No new colour, no geometry change. |
| 4 | What does clicking it do? | It opens `canopyDockWithheldPopup` above the dock: a 440px card with `One approved tile is not offered on this machine` and one line per tile carrying the launcher's sentence (`Calendar is not installed on this system`). Space and an AT press action open it too. Escape closes it. | `POPUP_VISIBLE_AFTER_CLICK 1`, `POPUP_VISIBLE_AFTER_SPACE 1`, `A11Y_PRESS_DISPATCHED 1`, `REPEATER_ITEM0_TEXT Calendar is not installed on this system` | none |
| 5 | Does Return activate it? | No — Space does. This is every `Button` in Classic (a focused dock tile ignores Return too), i.e. Qt Quick Controls behaviour rather than a capsule defect. | `CAPSULE_FOCUS_BEFORE_RETURN 1` → `POPUP_VISIBLE_AFTER_RETURN 0`; `FILES_TILE_RETURN` unchanged, `FILES_TILE_SPACE 1` | finding — recommend Return/Enter activation for every Classic control in one change, not for this capsule alone |
| 6 | Two withheld tiles: one capsule, two, or a concatenated sentence? | One capsule. Text `2 apps not offered`; the description and the popup carry both sentences. The dock drops to 6 tiles (411px) and everything still fits 1920: capsule 618–746, dock 754–1165, controls 1173–1245. | `CAPSULE_COUNT 1`, `CAPSULE_TEXT 2 apps not offered`, `DOCK_GEOM 754,962,411,96` | none |
| 7 | Does 1920 fit with 7 tiles plus the capsule? | Yes. 7 tiles → dock 476px at x=722; capsule 574–714 (140px); controls 1206–1278. Nothing overlaps, nothing is clipped. | `CAPSULE_SCENE 574,994,714,1026`, `DOCK_GEOM 722,962,476,96` | none |
| 8 | Empty withheld set: is the capsule torn down cleanly? | Yes — `visible: false`, AT reports `state().invisible = 1`, and the Tab walk never lands on it (`-1`): no invisible focusable geometry is left in the chain. Two loose ends that are unreachable but real: the popup can still be opened through the accessible press action (it would read `0 approved tiles are not offered on this machine`), and the button's name would be `0 apps not offered`. | `CAPSULE_VISIBLE 0`, `CAPSULE_A11Y_AT_INVISIBLE 1`, `CAPSULE_REACHED_BY_TAB -1`, `POPUP_VISIBLE_AFTER_PRESS 1` | finding — gate the press handler and the text on a non-empty set |
| 9 | Narrow windows: does the capsule stay on screen? | At the 760x500 QA size it starts at x=-6 (6px of padding lost, text intact). At the 720x480 minimum it starts at x=-26, so the leading characters of `Calendar not offered` are cut off. | `CAPSULE_SCENE -6,414,134,446` (760x500), `CAPSULE_SCENE -26,394,114,426` (720x480) | finding — needs a layout decision (elide, or hide below a width) at sizes where dock + two capsules cannot fit |
| 10 | Does the accessible action list name one press? | No: `Press,Set Focus,Press`. Both `Accessible.onPressAction` and the base button contribute a press action. The neighbouring Controls capsule has the same list, so AT shows two identical entries. | `CAPSULE_A11Y_ACTIONS Press,Set Focus,Press` | finding — recommend one press action per capsule; identical on both, so it belongs in its own change |
| 11 | Notification row: is it focusable and what is announced? | Yes. The row is a tab stop with role `ListItem` and name `Deploy finished — build 42 is live`; its dismiss action is the next stop and reads `Dismiss Deploy finished`. The panel walks row → dismiss → refresh → dismiss all → close and wraps. | `PANEL_TAB_1 … ListItem … Deploy finished — build 42 is live`, `PANEL_TAB_2 … Dismiss Deploy finished` | none |
| 12 | Does dismissing a row work? | **No, before this PR.** Clicking `Dismiss` did nothing: the delegate declares `required property var modelData`, and a delegate that declares any required property stops receiving the implicit `index` context property, so the handler threw `ReferenceError: index is not defined` and the row stayed with the caption unchanged. The control was focusable, announced and inert. | `NotificationCenter.qml:1372: ReferenceError: index is not defined`; `DISMISSED_ITEM_COUNT 1` after the click | **fixed** — the row delegate declares `required property int index`; covered by a new pointer-driven test |
| 13 | After a dismissal, does the panel clear or leave an empty shell with a stale caption? | Neither stale nor empty: the row goes, the list hides, the caption and the all-dismissed card both read `No current notifications — 1 dismissed`, and focus moves to Close. Dismissing one of two rows leaves the surviving row, caption `1 notification — newest first`, focus on that row. | `DISMISSED_STATE all-dismissed`, `DISMISSED_CAPTION text=No current notifications — 1 dismissed`, `DISMISSED_FOCUS canopyNotificationCloseButton`; two-row case: `AFTER_DISMISS_ROWS 1`, `AFTER_DISMISS_FOCUS … canopyNotificationRow` | finding — the same sentence is drawn twice (caption and card) and changes are not announced; recommend drawing it once |
| 14 | Is the dismissal announced? | No. The disclosure is the only live region in the panel; dismissing a row announces nothing, and the user's only feedback is focus moving to Close or to the next row. | `ANNOUNCED_COUNT 0` | finding — recommend announcing the new state text on dismissal |
| 15 | Can the capsule's popup be dismissed from the keyboard after tabbing away? | Not with Escape. Space opens it and focus stays on the capsule, where Escape closes it; Tab moves to the Controls capsule and the popup stays open, and Escape there does nothing. It is non-modal and never captures focus, so it is not a trap, and Tab wraps back to the capsule. The same text is also on the capsule's tooltip while it holds focus. | `POPUP_STILL_OPEN_AFTER_TAB 1`, `POPUP_OPEN_AFTER_ESCAPE_FROM_OTHER_STOP 1` | finding — recommend closing the popup when its trigger loses focus, which needs a behaviour decision (auto-close vs. focus into the popup) rather than a defect-only edit |

## What is not claimed

* No AT-SPI tree, no screen reader, no Mint, no compositor and no pixel QA at
  the three acceptance sizes. Everything above is offscreen Qt 6.
* The popup's rendering is measured as item text and geometry, not as pixels,
  except the two focus-border samples.
* The 1920x1080 numbers are Qt logical pixels at the default device pixel
  ratio on this host.
