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
