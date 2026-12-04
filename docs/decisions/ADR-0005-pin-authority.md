# ADR-0005: A pin moves only when the change it guards is approved

Status: proposed, 2026-12-03

## Context

A pin is a literal digest recorded in a test or guard: a record of an approved
state, not a cache to update until CI is green (`docs/PIN_WORKFLOW.md:3-5`).
There are six kinds. Each is computed by a different function, and a correct
digest from the wrong function is indistinguishable from a correct one by
looking at it. Measured while writing this record at `40f5bceb`, `dce70147` and
`f9571dbb`, the audit reports 48 pins in 6 kinds, all matching.

| Kind | Table | Computed by | Pins |
|---|---|---|---|
| Whole-file visual projection | `BASE_VISUAL_PROJECTION_SHA256` (`tests/test_classic_status_a11y.py:45`) | `sha256(utf8(visual_projection(text)))`; `visual_projection()` at line 82 drops every `Accessible.*` line and the A11Y-ANNOUNCE block | 5 Classic panels |
| Rendered-half projection | `RENDERED_VISUAL_SHA256` (`tests/test_nd041_native_settings_controls_wiring.py:29`) | `sha256(utf8(rendered_visual_half(text)))`; `rendered_visual_half()` at line 52 starts at the first `visible: opened` line and runs to EOF | 2 panels |
| Raw sha256 | `MERGED_SHA256` (`tests/test_native_display_response.py:26`) | `sha256(path.read_bytes())` over the whole file, asserted at line 202 | 8 display files |
| Git blob SHA-1 | `pinned` (`tests/test_classic_qt_source.py:59`) | `sha1(b"blob " + len + b"\0" + bytes)` over `git show HEAD:<path>`; `committed_blob_sha1()` at line 91 reads committed bytes, never the working tree | 12 art and manifest paths |
| Protected asset | `PROTECTED_FILES` (`tools/protected_asset_guard.py:37`) | `(sha256_file(path), byte count)`; `sha256_file()` at line 117, `check()` at line 128 | 12 owner-approved files |
| Approved-art manifest | `icons[]` plus `wallpaper` in `prototype/classic/assets/approved/manifest.json` | `sha256(file bytes)` compared with each entry's recorded `sha256`; `check_exact()` (`tools/prepare_approved_art.py:46`) | 9 entries |

`tools/qa/pin_audit.py` is not on this trunk. It is open PR #890, and the
workflow that would run it on every PR is open PR #904. The count above comes
from running PR #890's commit `152b73eb` against each of those tips; it is 48
audited table pins, not every digest literal in the tree. Two scalar git-blob
pins (`tests/test_classic_dock_frozen.py:16-17`) and three scalar SHA-256
constants the audit lists by name are outside that discovery.

The failure that started this record is PR #841 on 2026-12-03. Commit
`c867b0ae` changed `prototype/classic/QuickControlsOverlay.qml` and
`prototype/classic/Wallpaper.qml` and moved no pin. The `foundation` check run
for that commit (`47061330581`) failed in its `Run regression tests` step. The
next commit in the same PR, `7709d9ba`, moved two values:

| Table | Old | New |
|---|---|---|
| Projection | `7754bd82…` | `330fcf28…` |
| Rendered half | `257e00bb…` | `0beb7eca…` |

That refresh was authored by `Hermes <hermes@local>` and its message does not
name either value; it says "Values are the ones the CI failure named." The
change and its pin therefore moved inside one pull request, and the evidence
that the delta was approved is a later reader's inference, not a record. The
full CI console for `47061330581` was not retrievable while writing this
(API TLS timeout), so the failing test names come from the following commit
and the table contents, not from the log itself.

## Decision

This record uses **agent** for anyone preparing a change, person or model, and
**integrator** for whoever is authorized to land a change on
`integration/canopy-plasma6-20261127`.

1. **An agent never moves a pin to match its own change.** The commit that
   edits a pinned file does not edit its pin. A pin written in the same commit
   proves only that the file equals itself, and it hides the byte delta from
   review.
2. **The integrator refreshes the pin, and the refresh names both values.**
   The commit message identifies the table, the file, the old value and the new
   value. A pin-only diff is acceptable only when that message says what moved
   and why.
3. **A pin may move only when the change it guards is approved.** For a visual
   projection that means the rendered or visual delta has been reviewed and
   accepted. "The test is red" is not approval, and neither is a green build
   after a refresh. Moving a pin before approval records an unapproved state as
   approved.
4. **The protected-asset list and the approved-art manifest are frozen bytes.**
   `PROTECTED_FILES` with `PIN_TIP_COMMIT`, and the manifest's nine `sha256`
   entries, describe bytes the owner approved. Only the repository owner may
   move them, after an explicit decision recorded in the PR; an agent may
   prepare that patch and may not move the value on its own authority. These
   pins are never rewritten to match a change.

A refresh commit touches pins only. If it also edits the guarded file, it is
not a refresh and rule 1 applies.

## What the pins do not prove

- **They prove the bytes are the bytes, not that the bytes are right.** A pin
  over the wrong colour is a stable wrong colour. Approval is a separate
  decision, recorded in review, not in the digest.
- **A projection pin cannot see a change outside its projection.** The
  whole-file projection covers five panels and strips `Accessible.*` lines and
  the announce block. PR #841 also changed `Wallpaper.qml`; that file appears
  in no pin table in the audit, so no structural pin saw it at all.
- **The rendered-half pin has a boundary.** It starts at `visible: opened` by
  construction, so a change above that line is outside it. The boundary moving
  is itself a change to the projection.
- **A git blob pin on an asset proves identity, not approval.** It says the
  committed blob has this SHA-1. If the blob changed and someone moved the pin,
  the pin agrees with the new bytes; it does not remember that the owner
  approved the old ones.
- **The guard cannot tell an authorized refresh from a self-refresh.** Nothing
  in the tree records who moved a pin. That is exactly why the rule is written
  down: a reviewer has to check it, and a pin-only commit looks ordinary.
- **The manifest is self-referential in the narrow sense.** `check_exact()`
  proves the art matches the manifest; it does not prove the manifest matches
  the owner's intent. That link is the owner decision and the PR record.
- **A green pin is a source-level claim.** It says nothing about a compiled Qt
  build, a screen reader, or a running guest.

## Procedure

1. **Detect.** The `foundation` job fails in `Run regression tests`. The
   assertion names the recorded and computed value for one file in one table.
2. **Identify the owning test.** Use the table above and the test that reads
   that table, not the module that owns the changed file:
   `ClassicStatusAccessibilityTests.test_visual_inputs_are_byte_frozen`
   (projection),
   `RenderedVisualLockTests.test_rendered_halves_are_byte_identical_to_base_tip`
   (rendered half), `test_merged_display_modules_byte_identical_at_tip`
   (raw sha256), `test_restored_geometry_leaves_approved_visual_blobs_unchanged`
   (git blob), `python tools/protected_asset_guard.py verify --root .`
   (protected assets), and
   `tests/test_classic_qt_source.py::test_approved_artwork_matches_locked_manifest`
   (manifest).
3. **Recompute with the owning function.** `python tools/qa/pin_audit.py
   report` prints file, kind, recorded, computed and function for every pin
   (PR #890; where it is absent, run the owning test module). Do not paste a
   plain `sha256` into a projection table.
4. **Confirm the change is approved.** If the delta has not been reviewed and
   accepted, the next step is to revert or split the change, not to move the
   pin.
5. **Move the value.** Separate, test-only commit; no source file in it.
6. **Name both values.** Commit body: table, file, `old -> new`. For example:
   `projection 7754bd82 -> 330fcf28 (tests/test_classic_status_a11y.py)`.
7. **Re-run the owning test, then the suite.** The foundation job runs
   `python -m unittest discover -s tests`; a targeted pass alone is not the
   gate.

For a protected asset or the manifest, stop at step 4 until the owner has
decided and the decision is in the PR.

## Alternatives rejected

- **Auto-refresh on failure.** This turns the guard off. Every unapproved
  visual change becomes green by construction, the two-value failure that
  carries the information is discarded, and review sees a pin-only diff with no
  old value to compare.
- **No pins for QML.** The original defect returns: an accessibility or wiring
  change can alter rendered text, geometry or order with no test noticing. The
  projection exists because that blind spot was real.
- **A single whole-repo digest.** It names nothing. One byte anywhere fails
  everything with no file, no table and no function, and the only practical
  response is a bulk rewrite, which is auto-refresh with extra steps.

## Consequences

- Refresh commits stay test-only and separate; a PR whose only change is a pin
  still needs the approval of the change that pin records.
- `7709d9ba` would not satisfy step 6 today: it deferred the values to the CI
  output instead of naming them.
- Nothing enforces this mechanically. The reviewer checks that the guarded
  change was approved and that both values appear; the integrator owns the
  refresh commit.
- PR #890 and PR #904, once merged, make detection and recomputation cheap.
  They do not authorize the move.
