# Additive KWin/KScreen display-response adapter (#758 successor)

**Status:** additive, review-only, DRAFT. No merge, release or visual approval
is claimed. This change consumes the already-merged display contract; it does
not fork, duplicate or edit it.

## Controlling contracts (unchanged)

- `docs/NATIVE_DISPLAY_RESPONSE.md` and
  `canopy_features/dock/display_change_response.py` are controlling for the
  bounded relayout plan, `DisplayEvent.changes`, dedupe and recovery-result
  semantics.
- `docs/NATIVE_HOST_WIRING.md`,
  `canopy_features/quick_controls/native_display_contract.py` and
  `prototype/classic/main.cpp` are controlling for the compiled `qt.screen`
  bridge and its 15-vector / 24-step parity set.
- `canopy_features/dock/display_geometry_contract.py` remains the sole
  authority for dock bounds; `32/96/14/7` stays frozen.

This document is additive documentation for the Python-only seam. Every file
named above is byte-identical to the integration tip used by this change.

## What was added

- `canopy_features/dock/native_display_response.py` — `NativeDisplayResponse`
  translates **one trusted push** into a merged `DisplayEvent` whose `changes`
  field is a sorted tuple of at most `MAX_CHANGES` (16) `(kind, connector)`
  pairs, each part at most `MAX_CHANGE_LEN` (80) characters.
- `canopy_features/dock/native_display_geometry_mirror.py` — read-only reporter
  of the approved `32/96/14/7` tuple and strict caller-QML parser; delegates
  bounds to merged `validate_dock_bounds`, never writes QML or assets.
- `tests/test_native_display_response.py` — CI-visible `tests/**` mirror.
- `tools/display_response/{run_fixtures.py,test_display_response.py}` and
  `scratch/native_multimonitor/**` — regenerated 15-scenario / 27-step
  synthetic fixtures and evidence, including explicit `changes` tokens.

## Payload → merged contract mapping

| Source token (already in #758 fixtures; **not** a new Canopy host topic) | Validation | Merged action |
|---|---|---|
| `kscreen.configChanged` | `outputs` sequence ≤ `MAX_MONITORS` (16); each output a strict mapping with connector (`CONNECTOR`, ≤ `MAX_CONNECTOR_LEN` = 64 chars), int width ≤ `MAX_WIDTH` (7680), height ≤ `MAX_HEIGHT` (4320), `validate_scale`, exact-bool `primary`; no duplicate connectors, at most one primary | Connector-set / resolution / primary deltas become sorted `(kind, connector)` pairs in `DisplayEvent.changes` (≤16); first snapshot → `relayout/resolution_changed`; attach → `relayout/connect`; detach with survivor → `relayout/disconnect`; last monitor removed → `suspend/no_display`; identical snapshot replays the last signature so merged dedupe returns `no_op/unchanged` |
| `kwin.screensChanged` | `screens` sequence ≤16 of validated connectors; named primary must be present; geometry is already logical; empty topology carries no geometry field | Same delta → `changes` mapping. A scale-only push delegates to merged `handle_logical_dpi_change()`; unchanged logical layout → `no_op/logical_size_unchanged` |
| `qt.logicalDpiChanged` | validated connector, physical width/height and `validate_scale` | direct call to merged `DisplayChangeResponse.handle_logical_dpi_change()`; no `changes` field invented |
| malformed, unknown source, oversized set, duplicate connector, bool-as-int, non-mapping | all exceptions are caught at the seam | merged `DisplayChangeResponse.handle(None)` → `hold/invalid_event` at the last safe size; remembered snapshot is not mutated |

Logical geometry for KScreen physical pixels is derived with merged
`logical_size_from_physical`; KWin logical pixels at a changed scale are
converted back to bounded physical pixels with merged `round_half_up` before
delegating to the DPI handler. No new topic, wire version, event kind, field,
timer, thread, socket, poll loop or Qt import is introduced.

**No compiled consumer exists for this seam today.** The merged #754/#767
bridge consumes a different wire shape (`source="qt.screen"`, plan dicts) and
no adapter maps KWin/KScreen payloads into it. The parity/vector evidence in
this PR validates the **merged** contract only, not a compiled KWin/KScreen
adapter or any desktop behavior.

## Verification scope and evidence labels

- Fixture replay: `SYNTHETIC`, 15 scenarios / 27 steps, including `changes`
  tokens. 15-vector / 24-step host-wiring parity: `SYNTHETIC`, unchanged
  merged artifacts.
- `NATIVE_RUNTIME=BLOCKED_NOT_RUN`. No real monitor or DPI change, compiled Qt
  frame, VM/guest, screenshot, compositor delivery or screen-reader
  announcement was executed: `screen-reader NOT_RUN`.
- Foundation CI discovery is closed by the `tests/**` mirror; independent
  approving review and merge remain owner decisions. Nothing here grants
  `ACCEPTED_VISUAL`, `release_ready` or a merge authorization.
