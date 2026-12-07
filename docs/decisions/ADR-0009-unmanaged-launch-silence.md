# ADR-0009: A launch no tile performed is silent, and there is no third outcome

Status: accepted, 2026-12-07. Base: `06b0880a`.

## Context

The guest round on 2026-12-06 measured two facts about the dock launch line:

1. `kcalc`, started by direct exec outside the shell, put its window on screen
   and produced **no** shell feedback: the observer's applied-line count stayed
   at 15 and the activation-line count stayed at 10. No attribution, no
   refusal, nothing.
2. `launch_window=unattributable` was in the compiled binary and could not be
   produced by any user. `finishDockLaunch` asked
   `DockWindowSource::canAttribute(name)` about the *tile label*; all eight
   approved labels carry a token in both compiled tables, so the false arm was
   dead code in the shipped UI.

The question is what the shell owes a launch it does not manage. Three
candidates: (a) nothing, by design; (b) a line saying the app is not managed
by Canopy; (c) an `unattributable` record a person can see somewhere.

## Decision

**The shell writes one activation line per dock click, and no line for a
launch it did not perform. `unattributable` is deleted, not documented as an
arm.**

A direct exec of an app with no tile is not a dock click. The dock's grammar
is `CANOPY_DOCK_ACTIVATED "<tile>" <outcome>`: the tile is the subject and the
click is the event. With no tile there is no subject, and with no click there
is no event. Silence is the whole and correct record.

## Why (b) and (c) lose

**(b) "not managed by Canopy" has no emitter.** The shell's launcher is a
closed allowlist: `SystemAppLauncher::candidatesFor` names exactly the eight
labels, and `launch()` returns false on an empty candidate list before any GIO
call. The application catalogue can list every installed desktop entry, but
choosing a non-tile title reaches that early return and produces a visible
refusal, never a launch. (That refusal sentence is itself wrong for an
installed non-tile app — it says "KCalc is not installed on this system"
because an unknown label folds to `NotInstalled`; that is a separate catalogue
defect, recorded here and deliberately not fixed in this change.) So the only
unmanaged launch a user can create starts outside the shell, where the shell
has no click, no argv and no process identity to describe. A "not managed"
line would have to be invented at the observer from a window it merely saw;
that would turn an observation into a claim about who started a process the
shell never started.

**(c) a visible `unattributable` record would describe an event that did not
happen.** The token is a *dock activation outcome*, so it must name a tile.
Every tile is attributable — `tests/test_c100_window_token_table_parity.py`
derives both tables from the compiled launch table and holds `main.cpp` to
them — so a tile click can never produce it. Attaching it to a non-tile window
would invent a click to carry a record.

## The rule does not cover a clickable row that does nothing

Silence is defensible only where the shell was **never asked to act**. The
2026-12-06 guest round found two Trash shapes that must not borrow this
decision:

* the shipped approved dock has **no Trash tile at all**: `Main.qml` draws
  eight labels, none of them Trash (`prototype/classic/Main.qml:596-610`);
  only the unapproved six-tile preview lists one. `TrashDockLaunchBridge` is
  therefore dead in the shipped composition.
* the Files preview still draws a `Trash` row in its sidebar (accessible name
  `Preview Trash`, `prototype/classic/PreviewWindow.qml:351-370`), and
  `navigateHomeFolder("Trash")` maps it to `homePath`
  (`prototype/classic/PreviewWindow.qml:205-207`). The row looks actionable
  and silently shows Home.

The distinction is the event, not the app: **a launch the shell was never
asked to manage may be silent; a row the user can click that appears to do
something and does nothing is not covered by that rule.** The first has no
click and therefore no record; the second has a click and owes an outcome —
do the thing, say it cannot, or do not draw the control. The Trash tile and
the Trash row are a separate unit's fix; this ADR records only that
silence-by-design cannot be cited to excuse them.

## What changed

* `DockWindowSource::canAttribute()` and the `WindowObservationFeed` override
  are removed; a reader can no longer mistake a predicate that is always true
  for a live branch.
* `finishDockLaunch` no longer chooses between two details. The window detail
  is the observation's own ending -- `found` inside the 2000 ms click bound,
  `late` with its observed `latency_ms`, or `not_found waited_ms=60000` when
  the derived resolve bound elapsed -- and `unsupported` when there is no
  observer at all. A launch that no tile performed reaches none of these,
  because it never reaches `finishDockLaunch`.
* `tools/qa/guest_click_round.sh` no longer maps
  `product_claim=unattributable` (nor the `pending` claim that the resolve
  bound retired), and `docs/ACCEPTANCE_RUNBOOK.md` describes the remaining
  window detail.

## What the tests pin

`tests/test_c100_window_observer.py:LaunchWindowTests`:

* `test_a_launch_without_a_tile_has_no_line_to_write` — the token and the
  predicate are absent, `WindowObservationFeed` contains no
  `logDockActivated` call, and the complete `launch_window=` detail vocabulary
  is `{unsupported, found, late, not_found}`. Re-adding (c) fails here.
* `test_the_shell_can_only_launch_a_tile` — the launcher's label set is
  exactly `APPROVED_DOCK_NAMES`, `launch()` refuses an empty candidate list
  before GIO, and every literal activation outcome is in the documented
  grammar. (b) has nowhere to be printed.

The token-parity module keeps the label set honest: if a tile label ever lost
its token, the parity test fails before the removed arm would be needed.

## What is not proven

No Qt build, desktop session, VM or guest run was performed for this change.
The two measured facts above are from the guest round; this record re-read
them in the source and the tests, and claims no new runtime measurement.
Visual acceptance and a post-merge clock round remain separate steps.

Recorded but not fixed: the catalogue's refusal for an installed non-tile app
says it is "not installed" (`SystemAppLauncher::refusalFor` folds an unknown
label to `NotInstalled`). Nothing in this change depends on that sentence; a
fix needs a separate `NotManaged` refusal across the launcher, the refusal
text table and its pins.
