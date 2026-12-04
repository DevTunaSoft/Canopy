# ADR-0008: One overlay at a time, one owner, one event stream

Status: proposed, 2026-12-04

## Context

[ADR-0004](ADR-0004-overlay-order.md) declared one order for Classic overlays,
derived `z` from it, and injected the same rank as `overlayPriority` [C1, C2].
It did not decide what happens when a second overlay opens, which of two
recorded states names the top layer, where focus goes when the last overlay
closes, or whether a repeated open is a no-op. Those four rules stayed implicit
in four QML files that each implement them slightly differently.

PR #1028 (head `f8143bdb`, base `f8063f4f`) measured the implicit rules in
`tests/test_c100_overlay_arbitration.py`: 32 tests, 28 pass, 4 skipped with
`RULE_UNDECIDED`, and removing the decorators produces 7 failing subtests [M1].
The skipped four are not unbuilt features; they are the stronger rule for each
of R1–R4, waiting on a decision. This record is that decision. Trunk at the time
of writing is `5aeb32c4`.

The measurements, restated with their sources:

- **R1** — `claimOverlayFocus()` snapshots `stack.handlers` and calls every
  handler except its own, so the overlay beneath closes through its own
  `dismiss*()`; nothing stacks [C5, C8, C9, C10; M1].
- **R2** — `stack.owner` is the last claimant, and `topmostOverlay()` never
  reads it: it scans `meta` for the lowest `priority` [C5, C6, C8, C9, C10].
  `stack.priority` is written and never read, and its reset sentinel is 99 in
  the launcher and notification centre and 1000 in settings and quick controls
  [C6, C8, C9, C10; M1].
- **R3** — release prefers the overlay beneath, then the originating dock tile,
  then the first tile, then `Window.window.contentItem`; that last branch is
  the window root, at four sites [C6, C8; M1].
- **R4** — entry is guarded for quick controls and settings and unguarded for
  launcher and notifications; `claimOverlayFocus()` is unguarded in all four;
  `toggle*` is open-then-close, not idempotent [C5, C7, C9, C10; M1].

## Decisions

| rule | decision | one-sentence reason | falsified by |
|---|---|---|---|
| R1 | Peer-close: one overlay is open at a time, and a peer close performs no focus handoff. | Exclusivity is the only arrangement in which "topmost" names exactly one overlay, and a panel the user cannot see must never receive the next Escape. | Two overlay cards in one frame, two open `meta` entries, or a `focus` event between a peer close and the next open. |
| R2 | `stack.owner` is the only answer to "which overlay is on top"; the priority field is deleted and one named sentinel remains. | Two readers of the same state produced the recorded disagreement, and the order already ranks overlays, so a second scan can only disagree. | Any `stack.priority` token or literal `99` in an overlay file, or a topmost result that is not the owner. |
| R3 | A closing overlay hands focus to the dock tile the user came from, else the first dock tile, else nowhere; it never focuses the window root, and there is no "overlay beneath" branch. | A focus target must be visible or absent, and the window root is neither — logging it as a target is what made the `f1fa1785` run unable to say where focus went. | `contentItem.forceActiveFocus` in any overlay file, or a focus event with no corresponding focus change. |
| R4 | `open*` and `claimOverlayFocus()` are idempotent; `toggle*` is the only entry allowed to close. | The host already calls open rather than toggle so a click ends with the panel visible, so a repeat click must leave the panel exactly as it was. | Two `open` events for one overlay without an intervening close, or a repeat open that clears the launcher query. |

### R1 — Peer-close, and a peer close is a close, not a handoff

**Decision.** Exactly one of the four content overlays is open at a time.
Opening B dismisses A through A's own `dismiss*()` and logs one
`close overlay=A target=peer`; the opener then takes focus itself. A peer close
removes A's handler and `meta` entry but performs no focus action, so no
`focus` event is emitted between A's close and B's open.

The existing claim order is correct for this: snapshot the handler keys, call
every handler except your own, then write your own entry and `owner`
[C5:452-462, C8:763-773, C9:353-363, C10:557-567]. `test_classic_overlay_focus.py:240`
pins that the peer loop precedes `stack.owner = overlayId`; it stays true.

What changes is what the peer does while it is being dismissed. Today
`dismissPanel()`/`dismissControls()` always call `releaseOverlayFocus()`
[C5:243-252, C7:584-592], and the legacy pair does the same through its
unconditional `dismiss*()` [C9:457-461, C10:392-394], so a peer close runs a
handoff the newcomer immediately overrides: the owned pair drops focus to the
originating dock tile and logs `focus target=dock` [C6:497-503, C8:804-812],
and the legacy pair silently restores an item that is about to be hidden
[C9:384-387, C10:588-590]. Either way the next overlay then takes focus from
somewhere the user did not choose. For the owned pair that is a visible focus
flash on the dock during every overlay-to-overlay switch, and it records a dock
target the user never asked for. The decision is that the `peer` reason suppresses the
handoff: the stack entry still goes, the focus action does not.

**Reason.** Exclusivity makes "topmost" answerable, and the incoming overlay is
the only sensible focus target; handing through the dock is a detour that the
event log then has to explain.

**Falsified by.** A frame in which two overlay cards are painted; a log in
which `close … peer` is followed by `focus … dock` before the next `open`; or a
state in which `meta` holds two entries with `open == true`.

**Why not stacking.** See "The choice" below.

### R2 — `owner` is the only topmost, and the sentinel is named once

**Decision.** `topmostOverlay()` returns `stack.owner` when `stack.meta[owner]`
exists and is open, and `""` otherwise. Nothing else selects a top layer.

- `stack.owner` is written by `claimOverlayFocus()` [C5:462, C8:773, C9:363,
  C10:567] and cleared on release [C5:479-482, C8:790-793, C9:380-382,
  C10:584-587]. It becomes the read path, not a write-only field.
- `stack.priority` is deleted from the carrier in all four files
  [C5:281, C8:619, C9:216, C10:420] and from both write sites [C5:463, C5:481,
  C8:774, C8:791, C9:364, C9:380, C10:568, C10:584]. It duplicates `owner` and
  no branch reads it.
- The literal quick-controls rank `3` override in the launcher and notification
  centre [C9:400-405, C10:604-609] is deleted. It contradicts the injected rank
  and fires exactly when quick controls never joined the stack (its `1000`
  default), which is the case the sentinel exists to exclude.
- `overlayPriority` keeps its `1000` default in settings and quick controls
  [C5:267, C8:608], and the launcher and notification centre gain the same
  property and read it, replacing their literal `escapePrecedence` 2 and 5
  [C9:204, C10:408].

**Reason.** Two readers of the same state is the defect #1028 measured: `owner`
and the lowest-priority scan agree only while R1 holds, and the literal-`3`
override makes them disagree even then [M3].

**Falsified by.** Any remaining `stack.priority` or literal `99` in
`prototype/classic/*.qml`; a topmost result that differs from `stack.owner`; or
`topmostOverlay()` returning a non-empty id after that overlay's `meta` entry is
gone.

**The sentinel.** One value, `OVERLAY_PRIORITY_UNREGISTERED = 1000`, with one
meaning: *this overlay has no rank from `classicOverlayOrder()`, so it can never
be topmost.* It is the default of `overlayPriority`, it is the value an overlay
keeps when the host did not write a rank onto it, and the startup order check
is what makes that default unreachable for a registered overlay [C2, C3]. `99`
is deleted; it never meant anything.

When no overlay is open, no priority is consulted at all: `owner` is `""`,
`meta` has no open entry, and `topmostOverlay()` returns `""`. The sentinel is
not a stand-in for "nobody"; empty owner is. That distinction is the resolution
of the 99/1000 drift: one value for "unranked", one empty value for "none
open", and no third meaning.

### R3 — Close hands down to the dock, never to the window root

**Decision.** A self-close (Escape, or the overlay's own toggle) hands focus in
this order:

1. the dock tile the user came from, if it is visible, enabled and inside the
   dock (`dockContains`, [C5:362-370, C5:497-503]);
2. the first dock tile, if the dock exists [C5:506-509];
3. nothing: the overlay clears its own focus through its `focus: opened` binding
   [C5:575-576, C8:885-886, C9:437-438, C10:641-642], logs
   `focus overlay=X target=none`, and does not touch the window's focus item.

There is no "overlay beneath" branch. Under R1 there is never a second open
overlay to hand to, so the branch can only return a stale or unregistered entry
[C6:487-495, C8:796-804]. If it ever returns something at runtime, that is an R1
violation to report, not a focus target to use.

The launcher and notification centre implement the same chain. Today they
restore `previousFocusItem` only and emit nothing [C9:384-387, C10:588-590], so
two of the four overlays have a different close behaviour and no record of it.

**Reason.** The four `contentItem.forceActiveFocus()` sites [C6:512, C6:551,
C8:822, C8:861] target the window root, which has no focus ring and no
keyboard behaviour of its own; logging `target=none` while focusing it makes the
log say one thing and the window do another.

**Falsified by.** Any overlay file containing `contentItem.forceActiveFocus`; or
a run in which the last overlay closes, the log says `target=none`, and
`Window.activeFocusItem` is the content item rather than null or a dock tile.

**Why this does not cost keyboard access.** The app's shortcuts are window-level
`Shortcut` elements for the launcher and notification centre [C4:26-30,
C4:318-322] and host-invoked entries for settings and quick controls [C11], so
they fire on the window regardless of which item holds active focus. Root focus
therefore buys no shortcut behaviour; it only hides the absence of a target.
*(Inference: the shortcut elements do not depend on `activeFocusItem`; the
source shows them window-scoped, but no run in #1028 isolates this.)*

### R4 — Open is idempotent; toggle is the only closer

**Decision.**

- Every `open*()` begins with `if (opened) return` before it clears state, so a
  repeat open neither resets content nor re-claims focus. Quick controls and
  settings already do this [C7:565-568, C5:231-233]; the launcher and
  notification centre do not [C9:449-452, C10:385-388], and the launcher clears
  the search field on every call [C9:450].
- `claimOverlayFocus()` is idempotent for the current owner: if `opened` is true
  and `stack.owner === overlayId`, it returns without re-capturing
  `previousFocusItem` and without emitting a second `open` [C5:466-471,
  C8:777-781, C9:366-370, C10:569-573].
- `toggle*()` keeps open-then-close semantics [C5:253-256, C7:594-597,
  C9:462-466, C10:396-401]. It is the user's explicit "close this" intent, and
  idempotence does not apply to it.

**Reason.** The host already routes clicks to `open*` on purpose — the settings
dock bridge uses `openPanel()` rather than `togglePanel()` so a click always ends
with the panel visible [C11:527] — so a second delivery of the same open must be
a no-op, while a second press of a toggle must close.

**Falsified by.** Two `open` events for one overlay with no close between them;
the launcher query cleared by a second `openLauncher()` while the launcher is
already open; or `previousFocusItem` changing on a repeat open.

## The choice: what each side loses

**Peer-close (chosen).** The user cannot have two panels open side by side:
opening settings over quick controls closes quick controls, and comparing the
two requires closing and reopening. A panel's typed state can be discarded by
another panel opening — the launcher clears its query on open and again on
dismiss [C9:450, C9:459], and the dismissal is not a user action, so nothing
asks before it goes.

**Stacking (rejected).** An invisible or covered panel can hold the top layer.
The recorded failure is exactly that: at `f1fa1785`, one Escape removed the
focused quick controls while settings stayed visible and unfocused, and the next
two presses changed nothing [M4; ADR-0003]. Stacking also makes `owner` and
`topmostOverlay()` disagree by construction [C5:462, C5:517-531], and both
scrims are full-window translucent fills, so the lower card would be dimmed
under the upper one rather than usable [ADR-0004].

**Why peer-close.** The two losses are not symmetric. Stacking's loss is that
Escape acts on something the user cannot see: an unrecoverable surprise in the
one interaction the overlay stack exists to serve. Peer-close's loss is a
convenience the Classic layout never offered and the full-window scrims make
unusable anyway. Peer-close also keeps the one order meaningful: a rank list
decides paint order only while one overlay is painted.

The cost is real and is accepted, not denied: side-by-side is impossible under
this record, and a future request for it is a new ADR that must also answer
which overlay owns Escape while two are open.

## The log contract

All four overlays emit `overlayStackEvent(action, overlay, detail)` and the host
connects all four. The signal's third argument is named `target` today; this
record calls it `detail` because on `close` it carries a reason, not a target,
and no other signature change is implied [C5:271, C8:611]. Only settings and
quick controls declare the signal today; the launcher and notification centre
declare none [C9, C10], so the `target=peer` line names a rule only half the
stack reports [M2], and `applyClassicOverlayOrder()` connects only when the
signal happens to exist [C2:3107-3115].

| action | `overlay` | `detail` | when |
|---|---|---|---|
| `open` | the opener's id | `""` | after the opener has taken focus, once per open |
| `close` | the closing id | `peer` or `topmost` | once per close; `menu` is used for the popup layer, with `""` |
| `focus` | the closing id | `dock` or `none` | once per focus step, only on a self-close |

Rules:

1. One state change, one event. A peer close emits `close` and no `focus` (R1);
   a self-close emits `close` then `focus` (R3).
2. The event order for an overlay-to-overlay switch is `close A peer` then
   `open B ""`. No third event may sit between them.
3. `menu` is the popup layer, not one of the four content overlays; its close is
   logged with an empty detail and it never owns the stack [C6:536, C8:846].
4. Startup must refuse an overlay that declares no signal, the same way it
   refuses a non-consecutive order [C3:4001-4006]. A silent overlay is a
   startup failure, not a supported configuration.
5. The sibling watchers in the launcher and notification centre
   [C9:291-300, C10:495-504] are a second dismissal path and are removed. Under
   R1 the claim loop already closes quick controls before the watcher connects,
   so the watcher cannot fire as a closer in the current order *(inference from
   the claim-then-watch sequence)*; once these two overlays emit, a second path
   would produce two `close` events for one close.

**Why silence is a defect, not a style choice.** Arbitration here is invisible
by design: the peer close is a UI change the user did not click on, so the event
is the only causal record that distinguishes "closed because B opened" from
"closed because it crashed, never opened, or was closed twice". ADR-0004's
acceptance evidence is a log of exactly these lines [ADR-0004: E5], and the
`one open overlay` invariant is otherwise only checkable by reading source. A
partial log is worse than no log because it looks complete: `target=peer` names
a rule that half the stack never reports.

## Consequences for the skipped tests in #1028

Each skipped test encodes one decided rule, so all four become assertions. One
needs rewriting (R2), because as written it would pass without testing the
decision, and two need an added clause (R1's event order, R4's claim guard).

| skipped test | disposition | must not regress |
|---|---|---|
| `test_rule1_decided_every_dismiss_reports_peer_close` | Assertion across all four `dismiss*()` bodies. Extend: `close` carries `peer` or `topmost`, and appears before the next `open`. | The launcher and notification centre must not gain the signal without emitting on every dismiss path; no second close from the sibling watcher. |
| `test_rule2_decided_owner_equals_topmost_when_two_entries_exist` | Rewrite. Two entries are unreachable under R1, and under R2 `topmost` is derived from `owner`, so the original assertion is true by construction. Assert instead: (a) `topmostOverlay()` returns `""` when `owner` is empty or its entry is missing; (b) the claim API cannot produce two open entries. | No `stack.priority`, no literal `99`, no literal quick-controls rank `3` override. |
| `test_rule3_decided_focus_never_targets_the_window_root` | Assertion as written (source absence), plus: `target=none` is emitted only when no dock tile exists and no focus call was made. | No `contentItem.forceActiveFocus` anywhere under `prototype/classic/`. |
| `test_rule4_decided_every_open_entry_is_idempotent` | Assertion as written, extended to `claimOverlayFocus()` and to the event count: two opens, one `open` event. | A repeat open must not clear the launcher query or move `previousFocusItem`. |

Existing assertions that pin the current behaviour must move in the same change,
or they will keep the defect green:

- `test_rule1_legacy_pair_emits_no_arbitration_event` inverts (both emit).
- `test_rule2_owner_means_last_claimant_not_topmost` inverts (`owner` is
  topmost).
- `test_rule2_stack_priority_is_write_only_and_disagrees_on_its_sentinel`
  retires with the field.
- `test_rule3_the_root_fallback_is_reachable_and_is_a_contradiction` inverts
  (the fallback is gone).
- `test_rule3_downward_handoff_exists_only_in_the_owned_pair` inverts (all four
  hand down).
- `test_rule4_only_the_owned_pair_guards_a_second_open` inverts (all four
  guard).
- `test_rule4_named_rule_debts_are_exact_and_closed` must shrink `RULE_DEBTS`:
  `R3_ROOT_FOCUS_FALLBACK` disappears, `R1_SILENT_LEGACY_ARBITRATION` and
  `R4_UNGUARDED_LEGACY_OPEN` become empty. Enabling the four tests without
  shrinking the ledger must fail — that coupling is deliberate.
- `tests/test_classic_overlay_order.py::test_escape_hands_focus_to_the_overlay_beneath_first`
  (line 276) retires: the branch it pins cannot run under R1. Replace it with a
  source assertion that no overlay focuses another overlay in its release path.
- `tests/test_classic_overlay_order.py::test_opening_closes_the_overlay_beneath_and_keeps_focus`
  (line 294) stays: it is R1's regression.
- `tests/test_classic_overlay_order.py::test_each_step_is_an_observable_event`
  (line 305) extends from the owned pair to all four.

Each of these passes today by pinning the defect. Each must be inverted or
retired in the same change that lands the rule, and the inverted form must fail
if the old behaviour comes back. A rule decided here and a test still pinning
the old behaviour is the one state this record forbids.

## Alternatives rejected

- **Keep peer-close implicit.** It is four implementations of one rule plus a
  one-way watcher, and the disagreement is invisible until a user opens the
  wrong pair. Rejected: the rule is already load-bearing; leaving it
  undocumented makes the next overlay a fifth variant.
- **Switch to stacking.** It removes the side-by-side limitation but restores
  the `f1fa1785` failure: an unseen panel owning the next Escape, and two
  answers to "who is on top". Rejected: it trades a convenience for an
  unpredictable keyboard.
- **Keep `stack.priority` as a mirror of the owner's rank.** It would preserve
  the field and the 99/1000 sites while adding a rule that the mirror must never
  disagree. Rejected: a second copy of the same fact with no reader is the
  definition of the debt being removed.
- **Keep the window-root fallback as a last resort.** It is the only branch that
  always finds a focusable item, but it reports `target=none` while focusing the
  root, which is the log defect. Rejected: the window-level shortcuts do not
  need it (R3), so it buys nothing and hides the absence of a target.
- **Leave the sibling watcher as a safety net.** Rejected: under R1 it is
  unreachable as a closer, and once the legacy pair emits it becomes a
  double-close source.

## Claim bindings

| tag | source |
|---|---|
| C1 | `prototype/classic/main.cpp:3020-3043` — `classicOverlayOrder()`, `classicOverlayRank()`, `classicOverlayZ()`. |
| C2 | `prototype/classic/main.cpp:3052-3060` (`kClassicOverlayItems`), `:3076-3117` (`applyClassicOverlayOrder()`, `overlayPriority` injection at 3104-3105, conditional signal connect at 3107-3115). |
| C3 | `prototype/classic/main.cpp:4001-4006` — `CLASSIC_OVERLAY_ORDER_FAIL` and exit 1. |
| C4 | `prototype/classic/Main.qml:26-30` (Ctrl+Space → `toggleLauncher`), `:91` (`openLauncher`), `:293-296` (launcher `z: 20`), `:309-312` (notifications `z: 101`), `:318-322` (Ctrl+Alt+N → `toggleCenter`). |
| C5 | `prototype/classic/SettingsPanel.qml:231-237` (`openPanel`), `:243-252` (`dismissPanel`), `:253-256` (`togglePanel`), `:267-271` (`overlayPriority`, `escapePrecedence`, signal), `:278-284` (carrier, `priority: 99`), `:291-301` (`overlayStack`), `:446-472` (`claimOverlayFocus`), `:474-515` (`releaseOverlayFocus`), `:517-531` (`topmostOverlay`), `:533-573` (`closeTopmostOverlay`). |
| C6 | Same file as C5: `:479-482` owner clear and `priority = 1000`; `:487-495` beneath branch; `:497-513` dock and root fallback; `:536` menu close event; `:551` root focus in the nothing-open branch. |
| C7 | `prototype/classic/QuickControlsOverlay.qml:565-571` (`openControls` guard), `:573-582` (`closeControls`), `:584-592` (`dismissControls`), `:594-597` (`toggleControls`). |
| C8 | Same file: `:608-611` (`escapePrecedence`, signal), `:619` (`priority: 1000`), `:757-782` (`claimOverlayFocus`), `:784-825` (`releaseOverlayFocus`, root at 822), `:827-841` (`topmostOverlay`), `:843-864` (`closeTopmostOverlay`, root at 861). |
| C9 | `prototype/classic/LauncherOverlay.qml:204` (`escapePrecedence: 2`), `:216` (carrier `priority: 99`), `:291-300` (`watchSiblingOverlays`), `:347-372` (`claimOverlayFocus`), `:373-388` (`releaseOverlayFocus`, `priority = 99` at 380), `:389-407` (`topmostOverlay`, literal quick rank 3 at 400-405), `:449-455` (`openLauncher` clears the query), `:457-461` (`dismissLauncher`), `:462-466` (`toggleLauncher`). |
| C10 | `prototype/classic/NotificationCenter.qml:385-388` (`openCenter`), `:392-394` (`dismissCenter`), `:396-401` (`toggleCenter`), `:408` (`escapePrecedence: 5`), `:420` (carrier `priority: 99`), `:495-504` (`watchSiblingOverlays`), `:551-575` (`claimOverlayFocus`), `:577-590` (`releaseOverlayFocus`, `priority = 99` at 584), `:593-610` (`topmostOverlay`, literal quick rank 3 at 604-609). No `overlayStackEvent` declaration in the file. |
| C11 | `prototype/classic/main.cpp:527` (settings dock bridge uses `openPanel()` rather than `togglePanel()`), `:1269` (`openControls`), `:1360` (`openCenter`), `:3922` (`toggleControls`), `:3984` (`openPanel`). |
| C12 | `tests/test_classic_overlay_focus.py:240` (`test_claim_closes_every_registered_sibling_before_taking_ownership`); `tests/test_classic_overlay_order.py:276`, `:294`, `:305`, `:341`. |
| C13 | PR #1028 head `f8143bdb`: `tests/test_c100_overlay_arbitration.py`, `RULE_DEBTS` and `RuleDecisionPendingTests`; 32 collected, 4 skipped, 7 failures with decorators removed. |
| M1 | PR #1028 body, "The four rules as the code implements them" and "Where two overlays disagree about who is on top". |
| M2 | PR #1028 body, R1: `close overlay=<first> target=peer` only from `QuickControlsOverlay.qml:584-592` and `SettingsPanel.qml:243-252`. |
| M3 | PR #1028 body, R2: launcher rank 2 opened first and notifications rank 5 last gives `owner=notifications`, `topmost=launcher`; `stack.priority` reset 99 vs 1000. |
| M4 | ADR-0004 Context, the `f1fa1785` acceptance run: one Escape removed focused quick controls, settings stayed visible and unfocused, the next two presses changed nothing. |

## Not bound

- No frame evidence exists for the dock focus flash that R1 removes. The claim
  that a peer close currently paints the dock ring for at least one frame is an
  inference from the event order, not a measurement; #1028 recorded events and
  source, not frames.
- The claim that window-level `Shortcut` elements fire independently of
  `activeFocusItem` is inferred from their declaration site [C4:26-30,
  C4:318-322]. No run isolates it, and a future keyboard test should.
- The cost of the chosen rule — losing the launcher query when another overlay
  opens over it — is accepted, not measured. How often it happens in use is not
  known.
- `main.cpp`'s refusal path for a missing signal is specified here but does not
  exist yet; only the order-refusal path is implemented and only source-read
  [C3].
- The four content overlays are the whole contract. The shell menu popup is
  logged for completeness but is not a stack member and has no `meta` entry
  [C1].
