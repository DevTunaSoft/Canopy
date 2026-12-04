# ADR-0004: One declared order owns Classic overlay stacking, focus and Escape

Status: proposed, 2026-12-03

## Context

Before this change, overlay stacking was a literal at each creation site and no
file declared the order as a whole. At trunk `2e09abcb`,
`prototype/classic/main.cpp` set quick controls `z=100` and settings `z=101`;
`prototype/classic/Main.qml` created the launcher at `z: 20` and the
notification centre at `z: 101` — the same value settings held, so neither of
those two was declared above the other. Focus disagreed
with that order: `SettingsPanel.qml` declared `escapePrecedence: 4` and pulled
quick controls into the walk with a hard-coded `3 < bestPriority`, so the focus
stack ranked quick controls above settings while z put it below [S1].

Acceptance report 4, run at `f1fa1785`, recorded what that produced [E1].
Opening settings over an open launcher left the launcher visible behind the
scrim (`manual/06-settings-over-launcher.png`); opening quick controls left its
card underneath settings (`manual/07-quickcontrols-under-settings.png`), because
settings was created at z=101 and quick controls at z=100 [E1, P2; E2]. One
Escape removed the focused quick controls, which was already an invisible
change, and left settings on screen with no focus; the second and third Escape
changed nothing, and the centre-card light fraction stayed at 0.846 in states
06, 07, 08 and 09 [E1, P3]. The byte-identical pair in that set is
`manual/10-escape-three.png` and `manual/11-focus-then-escape.png` (both
`1bf0a609…`); `09-escape-twice.png` and `10-escape-three.png` differ in bytes,
so the "no change" there rests on the 0.846 measurement, not on equal bytes
[E3].

The fix is on `fix/classic-overlay-order-20261203` (PR #917), head `b9029d7c`
[S2]. In the guest run at that head the app logged the order once and the whole
interaction once:

```
CLASSIC_OVERLAY_ORDER launcher rank 2 z 103
CLASSIC_OVERLAY_ORDER quick_controls rank 3 z 102
CLASSIC_OVERLAY_ORDER settings rank 4 z 101
CLASSIC_OVERLAY_ORDER notifications rank 5 z 100
CLASSIC_OVERLAY_ORDER_OK: one ordering drives z and focus rank
```

[E5]

It produced eight frames at 1920×1080: launcher open (`01`), settings open with
the launcher gone (`02`), quick controls open with settings gone (`03`), the two
Escape steps (`04`, `05`), and the settings-alone control pair (`06`, `07`)
[E4, E6]. In `04-escape-1.png` no overlay is open and the first dock tile (the
Files folder) carries a light focus halo; the same tile carries none in
`00-desktop.png` [E4]. `05-escape-2.png` shows no overlay and no further event,
and `manifest.json` records its difference from `04` as 45 pixels, localised by
the README to the desktop clock [E4, E6]. `07-settings-alone-closed.png` is
byte-identical to `05` (both `546b3c69…`), so settings alone closes on one
Escape and ends in the same state [E6]. The evidence is engineering evidence,
not owner visual approval; no colour, font, geometry, asset or visible string
changed [E4].

## Decision

1. **One order, declared once.** `classicOverlayOrder()` in
   `prototype/classic/main.cpp` lists the overlays topmost first: `menu`,
   `launcher`, `quick_controls`, `settings`, `notifications` [S2; T1a]. An
   overlay's rank is its 1-based position in that list [S2; T1b].
2. **z is derived, never declared.** `classicOverlayZ(id) = 100 +
   (classicOverlayOrder().size() - rank)` produces 103, 102, 101 and 100 for
   launcher through notifications; `menu` is the popup layer and has no content
   item, so it receives no stacking value [S2; T1b, T1c]. Every derived value
   stays above the dock and chrome at z 20 [T1c].
3. **The same rank is injected as `overlayPriority`.** `applyClassicOverlayOrder()`
   walks the four content overlays in the scene table and writes both `z` and
   `overlayPriority` onto each, then refuses to start the app if the ranks are
   not consecutive or the z values are not strictly descending [S2; T1d, T1f].
   The two overlays this change owns read `escapePrecedence: overlayPriority`
   and declare neither a z nor a second rank; an overlay the host did not
   register keeps the fail-closed sentinel 1000 and can never be topmost
   [S2; T1e].
4. **One focus stack, one owner.** Each overlay discovers the same carrier
   object by `objectName` and registers one handler and one
   `{priority, open}` entry in it [S2; T2]. `claimOverlayFocus()` calls every
   other registered handler before taking ownership, so a newly opened overlay
   closes the one beneath it and the survivor keeps focus [S2; T1i; T2].
   `releaseOverlayFocus()` hands focus to the overlay beneath, else to the dock
   tile the user came from, else to the first dock tile, else to window content
   [S2; T1h, T1l].
5. **Escape closes at most one overlay and never the window.**
   `closeTopmostOverlay()` gives a shell menu first refusal, then closes exactly
   the topmost registered overlay; every dismiss path emits one `close` event
   and returns, so no branch can dismiss twice [T1g, T1j; T2]. No owned QML
   calls `window.close()`, `Qt.quit()`, `root.close()` or
   `ApplicationWindow.close()` [T1k]. After the last overlay the chain ends at
   focus "none" with the window still mapped [T1g; E6].

## The limitation

Because opening an overlay closes the one beneath it, settings and quick
controls are never painted together [S2; T1i; E5]. "Quick controls above
settings" is therefore established by the z pair the one order produces —
`quick_controls rank 3 z 102` above `settings rank 4 z 101` [E5] — and by
`frames/03-quick-controls-open.png`, where the quick-controls card fills the
centre after the settings card is gone [E4]. It is not established by a co-open
frame, and this evidence set contains none.

A co-open frame would require disabling the peer-close loop in
`claimOverlayFocus()` — that is the rule being changed, not a measurement
choice — and then capturing both overlays in one frame. Both are full-window
scrims with translucent fills (`#690d1a2b` for settings, `#b30b1626` for quick
controls), so with the rule bypassed the lower card would be visible but dimmed
under the upper scrim; such a frame would prove paint order directly instead of
deriving it from ranks. Until one exists, the z pair is the design proof and
frame 03 its only visual corroboration.

## Alternatives rejected

- **Keep per-item z and add a test.** The numbers were the defect. A test would
  have to pin one set of literals while four sites still owned them:
  `main.cpp` 100/101, `Main.qml` 20/101, and the focus stack's 3/4 [S1]. It
  would also leave the Escape owner undefined, because no z value tells
  `closeTopmostOverlay()` which overlay holds focus. Rejected: it pins the
  disagreement instead of removing it.
- **Give each overlay its own focus stack.** Escape would then have as many
  candidate owners as open overlays and no declared precedence to choose
  between them, while the recorded failure was exactly that nothing re-forced
  focus on a survivor after its peer closed [E1, P3]. The single carrier makes
  "who receives Escape" a lookup by injected rank [S2; T2]. Rejected: it
  multiplies the owners instead of ranking them.
- **Close the focused overlay only.** This is the behaviour that failed: the
  first Escape closed quick controls, settings stayed visible and unfocused,
  and the next two presses did nothing [E1, P3; E3]. Rejected: it treats the
  symptom (the focused overlay closes) and leaves the remaining stack without a
  focus owner.
- **Let Escape fall through to the window.** The chain has to terminate at
  "nothing open, window still mapped", which `05` and `07` record [E6].
  Falling through would make the second press act on the window instead of
  doing nothing, and would break the rule that Escape never closes the window
  [T1k]. Rejected: it turns an exhausted chain into a destructive one.

## Consequences

- **QML cannot own stacking or rank where this change reached.** A `z: <n>` or
  a literal `escapePrecedence` in `SettingsPanel.qml` or
  `QuickControlsOverlay.qml` fails the source contract [T1e]. The launcher and
  notification centre are owned by other changes and were not converted: they
  keep `escapePrecedence` 2 and 5 (`LauncherOverlay.qml:166`,
  `NotificationCenter.qml:458`) and the creation z in `Main.qml`, which the
  host overwrites at startup [S2; T2]. `test_classic_overlay_focus.py` pins
  those literals to the same order, so they cannot drift silently, but they are
  duplication that the injection does not remove [T2].
- **A new overlay is one line in the order, not one line overall.** Add its id
  to `classicOverlayOrder()` and its item to `kClassicOverlayItems`; z and rank
  then follow from position [S2; T1f]. It must also be added to the
  `objectName` list each overlay uses to find the shared carrier
  (`SettingsPanel.qml:293`, `QuickControlsOverlay.qml:572`); nothing tests that
  list, and an overlay missing from it falls back to its own carrier and never
  joins the stack [S2]. New overlays should read `overlayPriority` rather than
  follow the launcher/notification pattern.
- **Allowing co-open overlays is a rule change with three parts.** Stop
  `claimOverlayFocus()` from dismissing peers, give each overlay an independent
  lifetime so closing one does not release the other's focus, and replace
  `test_opening_closes_the_overlay_beneath_and_keeps_focus` with a test that
  the derived z pair decides paint order while both are visible [T1i]. The
  current tests assume exclusivity and would need replacing, not extending.
- **Three unrelated suites carry pins that move with this change.**
  `tests/test_classic_status_a11y.py` holds visual projection pins for the two
  behavioural QML files; `tests/test_native_display_response.py` and
  `tests/test_classic_five_icon_runtime_mode.py` hold byte and count pins for
  `main.cpp` and the scene table [T3, T4].

## Claim bindings

| tag | source |
|---|---|
| S1 | Source at base `2e09abcb`: `prototype/classic/main.cpp:3762` (`quickControlsOverlay->setZ(100)`), `:3834` (`settingsOverlay->setZ(101)`); `prototype/classic/Main.qml:292` (`z: 20`), `:308` (`z: 101`); `prototype/classic/SettingsPanel.qml:255` (`escapePrecedence: 4`), `:454` (`3 < bestPriority`). Read with `git show 2e09abcb:<path>`. |
| S2 | Source at PR head `b9029d7c`: `prototype/classic/main.cpp` (`classicOverlayOrder()` 3020, `classicOverlayRank()` 3031, `classicOverlayZ()` 3036, `kClassicOverlayItems` 3052, `applyClassicOverlayOrder()` 3076, call and `_OK` log 3987–3993); `prototype/classic/SettingsPanel.qml` (`overlayStack()` 291, `claimOverlayFocus()` 446, `releaseOverlayFocus()` 474, `closeTopmostOverlay()` 533, scrim colour 589); `prototype/classic/QuickControlsOverlay.qml` (`overlayStack()` 572, `closeTopmostOverlay()` 784, scrim colour 836); `prototype/classic/LauncherOverlay.qml:166`; `prototype/classic/NotificationCenter.qml:458`. |
| T1a | `tests/test_classic_overlay_order.py::SingleOrderTests::test_the_order_is_the_documented_topmost_first_list` |
| T1b | `tests/test_classic_overlay_order.py::SingleOrderTests::test_ranks_are_consecutive_and_z_falls_with_rank` |
| T1c | `...::test_cpp_derives_z_from_the_order_and_never_literals_it`; `...::test_every_content_overlay_is_above_the_dock` |
| T1d | `...::test_cpp_injects_the_same_rank_into_each_owned_overlay` |
| T1e | `...::test_owned_qml_declares_no_rank_and_no_z_of_its_own`; `...::test_a_competing_literal_rank_is_rejected`; `...::test_a_hard_coded_peer_rank_is_rejected` |
| T1f | `...::test_the_scene_table_mirrors_the_order_without_the_popup_layer` |
| T1g | `tests/test_classic_overlay_order.py::EscapeChainTests::test_escape_closes_the_topmost_once_then_the_dock_then_nothing` |
| T1h | `...::test_escape_hands_focus_to_the_overlay_beneath_first` |
| T1i | `...::test_opening_closes_the_overlay_beneath_and_keeps_focus` |
| T1j | `...::test_each_step_is_an_observable_event` |
| T1k | `...::test_escape_never_closes_the_window` |
| T1l | `...::test_previous_focus_is_captured_before_the_overlay_takes_focus` |
| T2 | `tests/test_classic_overlay_focus.py` — 24 tests, including `test_one_shared_stack_carrier_is_discovered_not_guessed`, `test_claim_closes_every_registered_sibling_before_taking_ownership`, `test_exactly_one_overlay_can_be_visible_by_focus_binding`, `test_escape_handlers_close_the_topmost_overlay_only`, `test_every_overlay_declares_its_escape_rank`, `test_focus_returns_to_the_previous_item_on_close`. |
| T3 | `tests/test_classic_status_a11y.py` |
| T4 | `tests/test_native_display_response.py`; `tests/test_classic_five_icon_runtime_mode.py` |
| E1 | `C:/Users/X1/hermes-first-task/recovery/acceptance4/ACCEPTANCE_REPORT_4.md` — pre-fix run at `f1fa1785`, claim 3 (P2), claim 4 (P3), centre-card light fraction 0.846 in states 06–09. |
| E2 | `C:/Users/X1/hermes-first-task/recovery/acceptance4/manual/07-quickcontrols-under-settings.png` |
| E3 | `acceptance4/manual/09-escape-twice.png`, `10-escape-three.png`, `11-focus-then-escape.png`; sha256 of `10` and `11` both `1bf0a6090b5766296aef716ad4c1d44b1e881ca3f3dd7b32c1fe420c80ea217c`. |
| E4 | `C:/Users/X1/hermes-first-task/recovery/overlay-order/README.md` — frame-by-frame verdicts, chaining paragraph, engineering-not-owner-approval statement. |
| E5 | `C:/Users/X1/hermes-first-task/recovery/overlay-order/run.log` lines 7–11 (order table and `_OK`), 18–26 (open / close / focus chain). |
| E6 | `C:/Users/X1/hermes-first-task/recovery/overlay-order/manifest.json` — frame digests, `frame_relations` (1576 / 45 / 145 pixels, `07` identical to `05`), head and base commits. |

## Not bound

- The fail-closed refusal at `main.cpp:3988–3992` (`CLASSIC_OVERLAY_ORDER_FAIL`,
  exit 1) is implemented but no test exercises it; the only evidence is the
  source read [S2]. The contract test checks the derived expression and the
  scene table, not the refusal path.
- The equal z of settings and the notification centre (both 101 at the base) is
  a source fact [S1]; no frame in either evidence set shows the two painted in
  the same state, so its practical effect on paint order was not observed.
- The pixel counts in `manifest.json` (1576, 45, 145) are as the manifest
  records them; the script and region that produced them are not in the
  repository, so they cannot be recomputed from the PNGs with a plain
  full-frame RGB difference, which returns different totals.
