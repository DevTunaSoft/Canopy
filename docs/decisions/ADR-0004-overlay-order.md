# ADR-0004: One declared order owns Classic overlay stacking, focus and Escape

Status: proposed, 2026-12-03; bound claims rebound 2026-12-04

## Context

Before this change, overlay stacking was a literal at each creation site and no
file declared the order as a whole. At trunk `2e09abcb`,
`prototype/classic/main.cpp` set quick controls `z=100` (`:3762`) and settings
`z=101` (`:3834`); `prototype/classic/Main.qml` created the launcher at
`z: 20` (`:292`) and the notification centre at `z: 101` (`:308`) [S1]. The
101 tie was therefore settings against the notification centre, not quick
controls, which sat one layer below at 100; settings and the notification
centre were never declared above one another. Focus disagreed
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

The fix was developed on `fix/classic-overlay-order-20261203` (PR #917), head
`b9029d7c`, and is present in the tree at this ADR's base `72193946` [S2]. In
the guest run at `b9029d7c` the app logged the order once and the whole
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
   (classicOverlayOrder().size() - rank)` over the five-rank list yields
   104, 103, 102, 101 and 100 for `menu`, `launcher`, `quick_controls`,
   `settings` and `notifications` respectively [S2; T1b]. `menu` is rank 1 and
   `classicOverlayZ("menu")` returns 104, which `applyClassicOverlayOrder()`
   uses to seed `previousZ`; because `menu` is the popup layer with no content
   item, no item is assigned 104, and the four content overlays receive
   103, 102, 101 and 100 [S2; T1b, T1c, T5]. Every assigned value stays above
   the dock and chrome at z 20 [T1c].
3. **The same rank is injected as `overlayPriority`.** `applyClassicOverlayOrder()`
   walks the four content overlays in the scene table and writes both `z` and
   `overlayPriority` onto each, then refuses to start the app if the ranks are
   not consecutive or the z values are not strictly descending [S2; T1d, T1f].
   That refusal is now bound by test, not only by a source read. At the guard
   `if (rank != previousRank + 1 || z >= previousZ)` (`main.cpp:3095`), called
   from `main.cpp:3988`, `test_guard_lists_the_consecutive_rank_condition`
   asserts `rank != previousRank + 1` [T5];
   `test_guard_lists_the_strictly_descending_z_condition` asserts
   `z >= previousZ` [T5]; `test_guard_joins_both_conditions_in_one_refusal`
   asserts the `||` [T5]; `test_guard_exits_nonzero` asserts `return 1;` and
   rejects `return 0;` [T5]; and
   `test_a_deliberately_tied_order_fails_both_conditions` reimplements the
   predicate and shows a rank-3/3 and z-102/102 tie trips both halves [T5].
   This proves the predicate in the source; it does not start the process, so
   it does not observe exit status 1. The two overlays this change owns read
   `escapePrecedence: overlayPriority` and declare neither a z nor a second
   rank; an overlay the host did not register keeps the fail-closed sentinel
   1000 and can never be topmost [S2; T1e].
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
  keep `escapePrecedence` 2 and 5 (`LauncherOverlay.qml:204`,
  `NotificationCenter.qml:458`) and the creation z in `Main.qml`, which the
  host overwrites at startup [S2; T2]. `test_classic_overlay_focus.py` pins
  those literals to the same order, so they cannot drift silently, but they are
  duplication that the injection does not remove [T2].
- **A new overlay is one line in the order, not one line overall.** Add its id
  to `classicOverlayOrder()` and its item to `kClassicOverlayItems`; z and rank
  then follow from position [S2; T1f]. It must also be added to the
  `objectName` list each overlay uses to find the shared carrier
  (`SettingsPanel.qml:293`, `QuickControlsOverlay.qml:572`) [S2]. That
  duplication is now pinned rather than trusted:
  `test_quick_controls_claims_the_same_four_carriers` asserts the settings
  array equals the quick-controls array [T6];
  `test_both_lists_are_identical_as_a_set` repeats the comparison as a set
  [T6]; `test_each_name_is_declared_exactly_once` asserts exactly one Classic
  QML file declares each name [T6]; and
  `test_carrier_list_matches_the_cpp_scene_table` asserts the array matches the
  `kClassicOverlayItems` object names [T6]. A rename in one panel now fails
  instead of silently falling back to that panel's own carrier. The test does
  not observe runtime focus registration; that remains T2's source-level and
  E4/E6's frame-level territory. New overlays should read `overlayPriority`
  rather than follow the launcher/notification pattern.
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

## How this ADR could be wrong

- **It reads source, not runtime.** T1, T2, T5 and T6 parse files. A guard that
  is present but unreachable, an `applyClassicOverlayOrder()` call removed from
  `main()`, or a build that omits the block would leave every test green.
  Before relying on the refusal, run the app with a deliberately tied order and
  confirm `CLASSIC_OVERLAY_ORDER_FAIL:` and exit 1.
- **`z` is not paint order.** The decision assigns scene-graph z values; it
  does not prove the compositor paints siblings in that order, especially with
  translucent full-window scrims. No co-open frame exists (see "The limitation"
  and "Not bound"). If paint order matters for a release, capture both overlays
  in one frame or read the compositor's scene graph.
- **The tests are shape-sensitive.** T5 locates the guard by the literal
  `if (!applyClassicOverlayOrder` and matches the condition on one line; T6
  expects `var names = [...]`. A refactor to a helper function, a multiline
  condition, or different array formatting can make a test pass without
  checking the same thing, or fail while the behaviour is correct. Read the
  parser before treating a green run as proof.
- **The carrier test proves identity, not registration.** It proves the two
  arrays are equal and each name is declared once; it does not prove the
  runtime carrier lookup returns the intended object or that focus handlers
  register in rank order. T2 and the frames are the evidence for behaviour.
- **The base facts are historical.** The 101 tie, the pre-fix paint result and
  the Escape failure are read at `2e09abcb`/`f1fa1785`; the tree may have
  moved. Re-check S1 and E1 before quoting them as current behaviour.
- **The evidence is engineering evidence.** It records what the app did in a
  guest run; it is not owner visual approval, and it does not establish colour,
  font, geometry or asset correctness.

## Claim bindings

| tag | source |
|---|---|
| S1 | Source at base `2e09abcb`: `prototype/classic/main.cpp:3762` (`quickControlsOverlay->setZ(100)`), `:3834` (`settingsOverlay->setZ(101)`); `prototype/classic/Main.qml:292` (`z: 20`), `:308` (`z: 101`); `prototype/classic/SettingsPanel.qml:255` (`escapePrecedence: 4`), `:454` (`3 < bestPriority`). Read with `git show 2e09abcb:<path>`. |
| S2 | Source at ADR base `72193946`: `prototype/classic/main.cpp` (`classicOverlayOrder()` 3020, `classicOverlayRank()` 3031, `classicOverlayZ()` 3036, `kClassicOverlayItems` 3052, `applyClassicOverlayOrder()` 3076, guard `rank != previousRank + 1 || z >= previousZ` 3095, call and `_OK` log 3988–3993); `prototype/classic/SettingsPanel.qml` (`overlayStack()` 291, `claimOverlayFocus()` 446, `releaseOverlayFocus()` 474, `closeTopmostOverlay()` 533, scrim colour 589); `prototype/classic/QuickControlsOverlay.qml` (`overlayStack()` 572, `claimOverlayFocus()` 698, `releaseOverlayFocus()` 725, `closeTopmostOverlay()` 784, scrim colour 836); `prototype/classic/LauncherOverlay.qml:204`; `prototype/classic/NotificationCenter.qml:458`. |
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
| T5 | `tests/test_c100_overlay_unbound_claims.py::RefusalPathTests` at PR #935 head `ada960b5`: `test_guard_lists_the_consecutive_rank_condition` (474–479, `assertRegex(condition, r"rank\s*!=\s*previousRank\s*\+\s*1")`); `test_guard_lists_the_strictly_descending_z_condition` (481–486, `assertRegex(condition, r"z\s*>=\s*previousZ")`); `test_guard_joins_both_conditions_in_one_refusal` (488–493, `assertIn("||")`); `test_guard_is_fail_closed_not_inverted` (495–504, `assertNotRegex` plus `assertEqual([], guard_violations(...))`); `test_guard_exits_nonzero` (465–472, `assertIn("return 1;")` and `assertNotIn("return 0;")`); `test_current_order_passes_the_recomputed_predicate` (519–526, `assertEqual([], failures)`); `test_a_deliberately_tied_order_fails_both_conditions` (528–544, `assertIn("consecutive", kinds)` and `assertIn("descending", kinds)`). |
| T6 | `tests/test_c100_overlay_unbound_claims.py::CarrierListTests` at PR #935 head `ada960b5`: `test_quick_controls_claims_the_same_four_carriers` (580–586, `assertEqual(self.settings_names, self.quick_names)`); `test_both_lists_are_identical_as_a_set` (588–592); `test_each_name_is_declared_exactly_once` (612–622, `assertEqual(1, count)`); `test_carrier_list_matches_the_cpp_scene_table` (624–631, `assertEqual(sorted(scene), sorted(self.settings_names))`); `test_live_carrier_contract_reports_no_violations` (633–637, `assertEqual([], problems)`). |
| E1 | `C:/Users/X1/hermes-first-task/recovery/acceptance4/ACCEPTANCE_REPORT_4.md` — pre-fix run at `f1fa1785`, claim 3 (P2), claim 4 (P3), centre-card light fraction 0.846 in states 06–09. |
| E2 | `C:/Users/X1/hermes-first-task/recovery/acceptance4/manual/07-quickcontrols-under-settings.png` |
| E3 | `acceptance4/manual/09-escape-twice.png`, `10-escape-three.png`, `11-focus-then-escape.png`; sha256 of `10` and `11` both `1bf0a6090b5766296aef716ad4c1d44b1e881ca3f3dd7b32c1fe420c80ea217c`. |
| E4 | `C:/Users/X1/hermes-first-task/recovery/overlay-order/README.md` — frame-by-frame verdicts, chaining paragraph, engineering-not-owner-approval statement. |
| E5 | `C:/Users/X1/hermes-first-task/recovery/overlay-order/run.log` lines 7–11 (order table and `_OK`), 18–26 (open / close / focus chain). |
| E6 | `C:/Users/X1/hermes-first-task/recovery/overlay-order/manifest.json` — frame digests, `frame_relations` (1576 / 45 / 145 pixels, `07` identical to `05`), head and base commits. |

## Not bound

- **The co-open paint-order frame.** No frame in either evidence set shows
  settings and quick controls painted together. The design forbids co-open
  (`claimOverlayFocus()` closes peers), so the z pair is the design proof and
  frame 03 the only single-overlay visual corroboration. A frame that would
  bind it needs both overlays visible
  in one capture, which first requires disabling the peer-close loop in
  `claimOverlayFocus()` — a rule change, not a measurement choice — and a
  capture at a known geometry with each scrim's alpha kept distinct. Until
  then, "quick controls above settings" is a rank/z derivation plus a
  single-overlay frame, not an observed paint order.
- **Compositor behaviour.** No test or frame observes the compositor. `z` is a
  `QQuickItem` property [S2]; T1/T5/T6 read source text, and E4/E6 record
  rendered frames from one compositor. Nothing here proves that the Plasma 6
  compositor, a different backend, or a future scene-graph change honours the
  derived sibling order, nor how translucent scrims composite when both
  overlays exist. Evidence that would bind it: a compositor-level scene-graph
  or frame capture with both overlays mapped and their stacking order read from
  the output, repeated on the supported compositor(s). A single co-open frame
  would bind the paint result on that run, not the compositor's general policy.
- **The refusal as an executed branch.** T5 proves the predicate text and the
  `return 1;` statement; no test starts the app, injects a tied order, and
  observes a non-zero exit plus the failure diagnostic on stderr. Evidence that
  would bind it: a guest run with a deliberately tied order (or a harness
  calling `applyClassicOverlayOrder()` with a doctored table) that records the
  exit status and the diagnostic.
- **The equal z of settings and the notification centre** (both 101 at the base
  [S1]) is a source fact; no frame in either evidence set shows the two painted
  in the same state, so its practical effect on paint order was not observed.
  Evidence that would bind it: a run at the base commit with both open in one
  frame, or a scene-graph dump showing their sibling order before the fix.
- **The pixel counts in `manifest.json`** (1576, 45, 145) are as the manifest
  records them; the script and region that produced them are not in the
  repository, so they cannot be recomputed from the PNGs with a plain
  full-frame RGB difference, which returns different totals. Evidence that
  would bind them: the original measurement script, or a re-measurement that
  names the crop and metric and reproduces the numbers.
