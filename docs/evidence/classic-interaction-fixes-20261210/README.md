# What the five Classic interaction findings do now

Measured 2026-12-10 offscreen at `f8499b65` (before) and on this branch (after),
with the real QML in a real `QQmlEngine` (`QT_QPA_PLATFORM=offscreen`,
`QT_QUICK_CONTROLS_STYLE=Basic`, Qt 6.12.0). No VM, no guest, no compositor.
The audit that found these is `docs/evidence/classic-interaction-audit-20261210`.

## How it was measured

One C++ probe, now checked in as `tests/test_classic_interaction_semantics.py`:

* `prototype/classic/Main.qml` is loaded as the `ApplicationWindow` it is, and
  `prototype/classic/EnterActivation.h` is installed exactly as `main.cpp`
  installs it, so the rule the test proves is the rule the product runs.
* The dock-population bridge is the real shape (`offered()` /
  `withheldSentence()`), with sentences from `DockRefusalText::launchRefusal`;
  the quick-controls bridge is the real shape (`Q_INVOKABLE bool open()`) and
  counts calls, so a double activation cannot pass as one.
* Keys are real `QKeyEvent` presses and releases sent to the window; the
  accessible side is the real `QAccessibleInterface` / `QAccessibleActionInterface`
  — the same layer the Linux AT-SPI bridge reads. AT-SPI itself was not
  exercised.
* The minimum-size run resizes the real window to 720x480 and reads the
  capsule's scene geometry back, plus a `grabWindow()` frame. The two PNGs here
  are that frame before and after the fix; the probe deliberately does not
  register the dock's `image://canopy-dock` provider, so the dock artwork is
  absent in both frames and only layout is being shown.

At `f8499b65` the same probe reports the audit's numbers. The checked-in test
module fails there with **13 of its 22 tests failing** (the other 9 are the
behaviour that had to stay put: Space, the launcher's own Return handlers, the
single activation counts).

## Findings, before and after

| # | Finding | Before (`f8499b65`) | After |
|---|---------|--------------------|-------|
| 1 | Return never activates a Classic control | `TILE_AFTER_RETURN 0`, `POPUP_AFTER_RETURN 0` while Space opens both | `TILE_AFTER_RETURN 1`, `POPUP_AFTER_RETURN 1`; Space unchanged; the launcher search field and grid still handle Return themselves, once each |
| 2 | An invisible capsule answers an AT press | `PRESS_TARGET_VISIBLE 0` → `POPUP_AFTER_PRESS 1`; name `0 apps not offered` | `POPUP_AFTER_PRESS 0`; text and name `""`; a hidden Controls capsule press does not open the panel |
| 3 | Two identical `Press` entries | `Press,Set Focus,Press` on both capsules | `Press,Set Focus` on both, and the one Press still opens what the click opens |
| 4 | The popup survives Tab-away and has no Escape | `POPUP_STILL_OPEN_AFTER_TAB 1`, `POPUP_OPEN_AFTER_ESCAPE_FROM_OTHER_STOP 1` | `POPUP_AFTER_TAB 0`, `POPUP_AFTER_ESCAPE 0` (Escape on the trigger), `POPUP_AFTER_ESCAPE_ELSEWHERE 0` |
| 5 | The capsule clips its leading text at 720x480 | `CAPSULE_SCENE_720 -26,394,114,426`, width 140, label `ElideNone`, frame reads `lendar not offered` | `CAPSULE_SCENE_720 8,394,114,426`, width 106, label width 82 with `ElideRight`, frame reads `Calendar n…` |

## What changed

* `prototype/classic/EnterActivation.h` (new, header-only) — one application
  filter that turns a Return/Enter press on a focused, enabled, visible
  `QQuickAbstractButton` into the Space press the button already handles.
  Nothing else is touched: text fields, lists, the launcher grid and popups that
  handle Return themselves keep it, and a disabled button still lets Return
  propagate. Installed once in `main.cpp` after the window is up.
* `prototype/classic/Main.qml` — the withheld capsule loses its
  `Accessible.onPressAction` (the button's own accessible interface already
  publishes the one Press action), its activation refuses while it is not
  visible, its text is empty when nothing is withheld, it closes its popup when
  it loses focus and takes Escape while it holds focus, and it is narrower than
  the window edge at the minimum size with an eliding label. The Controls
  capsule loses the same duplicate press action and refuses activation while it
  is not visible. No colour, font, radius, padding, icon or dock byte changed.
* `tests/test_classic_interaction_semantics.py` (new) — the probe and its 22
  assertions.
* `tests/test_c100_quick_controls_affordance.py` — its two source assertions
  now expect the single press action and the visibility-guarded click instead
  of the duplicate handler it used to require.

## What is not claimed

* No AT-SPI tree, no screen reader, no Linux guest, no compositor, no pixel
  QA at the three acceptance sizes. Everything above is offscreen Qt 6.
* Enter activation is proven for the controls this probe can focus: a dock
  tile, both dock capsules, a launcher tile and the launcher's search field.
  The rule is uniform for every `Button`, but no test here presses Return on
  each of the six top-bar menu buttons or the panel buttons individually.
* The frames below show layout, not approved artwork: the dock's image
  provider is not registered in the probe.
