# Owner-gated follow-up: `.github/workflows/classic-launch-fixture.yml`

`.github/` is owner-gated, so this PR does not edit the workflow. The fixture
now reports **12** cases instead of 11 (one new `refusal:hidden-entry` case),
and the workflow's inline step still greps `SUMMARY: cases=11` and a refusal
name list without `hidden-entry`. Left unpatched, that step fails on the case
count even though every case passes.

Apply this patch with the owner's approval:

```diff
--- a/.github/workflows/classic-launch-fixture.yml
+++ b/.github/workflows/classic-launch-fixture.yml
@@ -56,12 +56,12 @@
           python3 tools/qa/fake_gio_evidence_gate.py \
             --log-dir "$OUTPUT_DIR" \
             --output test-artifacts/fake-gio-launch-evidence.json
-          grep -q 'SUMMARY: cases=11 result=ALL_PASS' "$OUTPUT_DIR/gio-fixture.log"
+          grep -q 'SUMMARY: cases=12 result=ALL_PASS' "$OUTPUT_DIR/gio-fixture.log"
           grep -q 'SUMMARY: cases=1 result=ALL_PASS' "$OUTPUT_DIR/gio-fallback.log"
           for name in Browser Terminal Calendar Photos Mail Files; do
             grep -q "CASE_PASS: mapping:$name |" "$OUTPUT_DIR/gio-fixture.log"
           done
-          for name in opt-in-disabled unknown-action unavailable launch-failure-no-fallback; do
+          for name in opt-in-disabled unknown-action unavailable hidden-entry launch-failure-no-fallback; do
             grep -q "CASE_PASS: refusal:$name |" "$OUTPUT_DIR/gio-fixture.log"
           done
           grep -q 'CASE_PASS: refusal:no-gio-fallback-build |' "$OUTPUT_DIR/gio-fallback.log"
@@ -75,7 +75,7 @@
           echo 'CLASSIFICATION: SYNTHETIC (fake GIO shim, Qt6::Core only, no real GLib/GIO)'
           echo 'NOT_MINT: no Linux Mint guest, desktop session or application launch'
           echo 'REAL_GIO: NOT_RUN | MINT_ACCEPTANCE: NOT_RUN | VISUAL_APPROVAL: NOT_RUN | SCREEN_READER: NOT_RUN'
-          echo 'FAKE_GIO_LAUNCH_FIXTURE_CI_PASS: six dock mappings plus refusal paths'
+          echo 'FAKE_GIO_LAUNCH_FIXTURE_CI_PASS: six dock mappings plus refusal paths (including Hidden=true)'

       - name: Upload synthetic fixture evidence
         if: always()
```

`tools/qa/fake_gio_launch_fixture/run_fixture.sh` (not owner-gated) already
greps `SUMMARY: cases=12`, so the two expectations move together as soon as
this patch lands; until it does, the fixture runner is green and only the
workflow's duplicate assertion is stale.

## The three numbers

Measured on this head after merging trunk `f7812aeb` - nothing below is inferred
from a comment:

| Where | Says |
| --- | --- |
| `.github/workflows/classic-launch-fixture.yml` (owner-gated, unpatched) | `SUMMARY: cases=11` |
| this patch | `SUMMARY: cases=12` |
| the harness, actually run | `SUMMARY: cases=12 result=ALL_PASS` |

The runner was executed end to end from this head, not read:

```text
CASE_PASS: refusal:hidden-entry | can=0 refusal=hidden launch=0
SUMMARY: cases=12 result=ALL_PASS
CASE_PASS: refusal:no-gio-fallback-build | 7 labels x (canLaunch,launch) all false
SUMMARY: cases=1 result=ALL_PASS
STAGE 5: verify all case summaries
GIO_LAUNCH_FIXTURE_PASS: 6 dock mappings, 1 fallback order, 5 GIO refusals, 1 no-GIO refusal
```

Exit status 0: STAGE 5 greps its own `cases=12` and passes. The fixture runner
is green and only the workflow's duplicate assertion is stale, which is why the
failing job is `fake-gio-launch-fixture` and not the local run.

## Why the twelfth case is not #1217's revert

Trunk's `df09884f` reverted this case while the fixture was still the older
`fake_gio_configure()` shim, where a case could not model `Hidden` honestly.
`142519ce` re-added it against the file-backed shim: each case writes the
`.desktop` entry it describes, `g_desktop_app_info_new()` returns NULL for
`Hidden=true` exactly as GLib does, and the case asserts the token
(`refusal=hidden`) rather than the absence one. It is red against #1217's
`refusalFor()` (`can=0 refusal=not-installed launch=0`) and green here, so it is
the regression the fixture exists for. The count that has to move is the
assertion in the owner-gated workflow, not the case.
