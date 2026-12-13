# Tautology repairs — 2026-12-04

Repairs for the highest-confidence unfalsifiable equality assertions found by
[`tools/qa/unfalsifiable_helpers.py`](../../tools/qa/unfalsifiable_helpers.py)
in [`UNFALSIFIABLE_20261204.md`](UNFALSIFIABLE_20261204.md) (PR #1058).

Base: `a7b4c21b` (`audit/unfalsifiable-helpers-20261204`), which carries the
scanner, its 33 contract tests, and the original audit. Trunk at the time of
writing: `integration/canopy-plasma6-20261127` @ `51be4015`. This change is
test-only; no product file is edited.

## Selection: how "top ten" was made reproducible

The audit doc names three illustrative examples, not ten files. Its ranking
rule is `2 × unfalsifiable assertions + distinct production calls + 2 when the
test name claims breadth`. The scanner emits that score, so the ten repairs
were selected mechanically:

```bash
python tools/qa/unfalsifiable_helpers.py tests --json
```

sorted by `score` descending, then `path`, then `line`, and taking the first
ten `tautology` findings. That set spans **eight files**: two findings each in
`test_c100_state_matrix.py` and `test_core_capability_cli.py`, one each in the
other six. Both findings in those two files are in the top ten, so both
assertions in each were repaired; leaving one behind would leave a test partly
unfalsifiable.

All four `self-referential` expectation sites in
`test_c100_notification_panel_model.py` (the `identity_of()` uses) were also
repaired, as required. They are test-side defects, not part of the 34
`tautology` findings.

## Repairs

Every expected value below is a literal, a fixture, or an independently
encoded documented invariant. No expectation calls the module under test.

| # | Site | Test | Was | Now compares against | Can now catch |
| --- | --- | --- | --- | --- | --- |
| 1 | `tests/test_c100_state_matrix.py:367` | `test_render_is_deterministic_for_the_same_claims` | `render_summary(build_matrix(c))` vs itself | Literal `state matrix: 1280 combinations, 524 reachable, 756 impossible`, literal `COVERED 1  MISSING 523  IMPOSSIBLE 756`, and the literal covered claim line | A changed total/reachable/impossible count, a broken dimension legend, or a claim attributed to the wrong state |
| 2 | `tests/test_c100_state_matrix.py:367` | same | `render_json(build_matrix(c))` vs itself | Literal `counts` dict, `unknown_claims == []`, and the exact covered cell (`status`, `claim`, `rule`, `reason`) | A changed JSON count, status, claim field, or unknown-claim handling |
| 3 | `tests/test_c100_reliability_app_launch_backoff.py:151` | `test_identical_inputs_produce_identical_states` | `run()` vs `run()` | Literal `(key, failures, next_allowed, attempts)` tuples in LRU order: `b@(1, 2.5, (1.5,))`, `a@(2, 5.0, (0.0, 3.0))`, `c@(1, 5.5, (4.5,))` | A wrong exponential delay, a lost failure increment, wrong admission attempts, or broken LRU eviction/order |
| 4 | `tests/test_c100_menu_model.py:787` | `test_index_order_is_stable_across_calls` | `menu.accelerators().keys()` vs itself | Literal `("ctrl+a", "ctrl+b")` and literal item labels `["A", "B"]` | A reordered, dropped, renamed or re-cased accelerator. (`dict_keys` equality is order-insensitive, so the old form also could not see reordering.) |
| 5 | `tests/test_c100_notification_panel_model.py:157` | `test_identity_is_stable_across_instances_and_calls` | `panel_identity("stable-id")` vs itself | Literal 64-hex digest `4492bfe4…b399089` | A change to the identity domain, the length prefix, the digest, or the 64-lowercase-hex format |
| 6 | `tests/test_core_capability_cli.py:47` | `test_deterministic_repeated_calls` | `run_cli()[1]` vs itself (twice) | Literal full output document: 15 keys, 8 component tokens, every negative claim `False` | A changed token count/order, schema, status, or a negative claim flipping to true |
| 7 | `tests/test_c100_accessibility_screen_reader_metadata.py:110` | `test_validation_is_pure_and_deterministic` | `validate_metadata(elements)` vs itself | Literal issue pair `("elements[0]", EMPTY_NAME)` plus the unchanged literal input | A wrong issue code or element path, and mutation of the caller's metadata |
| 8 | `tests/test_c100_canopy_release_gate.py:134` | `test_deterministic_bytes` | serialized `gate.evaluate(snap)` vs itself | Literal report dict, including the five sorted blocker tokens and every negative claim | A missing/extra blocker token, a wrong blocker count, a changed gate count, or a negative claim flipping |
| 9 | `tests/test_c100_launcher_catalog_ingest.py:99` | `test_deterministic_for_same_input` | `compose_launcher_catalog(entries)` vs itself | Literal `to_pairs()` tuple and literal `to_dict()` (row/raw/hidden/duplicate counts, claims) | A reordered row, a changed count, or a missing fixed claim |
| 10 | `tests/test_c100_notification_panel_model.py:122` | `test_all_rows_visible_with_a_healthy_store` | `[identity_of("a"), identity_of("b"), identity_of("c")]` | Literal digests `IDENTITY_A/B/C` | Identity format drift and row-order drift |
| 11 | `tests/test_c100_notification_panel_model.py:175` | `test_some_dismissed_are_excluded_in_order` | `[identity_of("a"), identity_of("c")]` | Literal digests `IDENTITY_A/C` | Wrong identity for a surviving row, or a dismissed row leaking back |
| 12 | `tests/test_c100_notification_panel_model.py:219` | `test_ordering_is_preserved_with_mixed_duplicates_and_dismissals` | `[identity_of("a"), identity_of("c"), identity_of("d")]` | Literal digests `IDENTITY_A/C/D` | Dedupe/order drift after a dismissal in a mixed list |
| 13 | `tests/test_c100_notification_panel_model.py:440` | `test_input_is_truncated_to_the_row_bound` | `identity_of("id-%03d")` over 200 rows | The documented encoding, `sha256(domain ‖ len(utf8) ‖ ":" ‖ utf8)`, recomputed independently in the test (`documented_identity`) | A wrong identity for any row in the truncated window, or an off-by-one at the 200-row bound |

Two entries (`#1`/`#2`, `#6`) each repair two findings from the top ten inside
one test, so the table covers the ten `tautology` findings plus four
`self-referential` sites.

## Run result

All twelve repaired test methods (fourteen assertions) pass:

```
python -m unittest -v \
  tests.test_c100_state_matrix.RenderingTests.test_render_is_deterministic_for_the_same_claims \
  tests.test_c100_reliability_app_launch_backoff.StateBoundTests.test_identical_inputs_produce_identical_states \
  tests.test_c100_menu_model.OrderingStabilityTests.test_index_order_is_stable_across_calls \
  tests.test_c100_notification_panel_model.HealthyStoreTests.test_all_rows_visible_with_a_healthy_store \
  tests.test_c100_notification_panel_model.HealthyStoreTests.test_identity_is_stable_across_instances_and_calls \
  tests.test_c100_notification_panel_model.DismissalTests.test_some_dismissed_are_excluded_in_order \
  tests.test_c100_notification_panel_model.DismissalTests.test_ordering_is_preserved_with_mixed_duplicates_and_dismissals \
  tests.test_c100_notification_panel_model.BoundTests.test_input_is_truncated_to_the_row_bound \
  tests.test_core_capability_cli.CapabilityCliTests.test_deterministic_repeated_calls \
  tests.test_c100_accessibility_screen_reader_metadata.ScreenReaderMetadataTests.test_validation_is_pure_and_deterministic \
  tests.test_c100_canopy_release_gate.RealVerdictTests.test_deterministic_bytes \
  tests.test_c100_launcher_catalog_ingest.IngestTests.test_deterministic_for_same_input
Ran 12 tests ... OK
```

The full eight-module suites (267 tests) also pass.

## Defects exposed

**None.** Every repaired assertion's observed value equals its literal
expectation on `51be4015`: the state counts, backoff schedule, accelerator
order, identity digests, CLI document, accessibility issue, release report and
catalog rows all match the documented contract.

This is a substantive result, not a missing one: these ten tautologies were
**inert**, not bug cover. They reported green because they compared one call to
another, and removing that shape did not reveal a wrong value. The risk they
carried was future drift, not a present defect. No assertion was deleted or
weakened to reach green.

Falsifiability was checked with throw-away negative controls (not committed):
mutating `render_summary`'s reachable count, shifting a backoff
`next_allowed` by one second, reversing the accelerator order, and changing one
nibble of an identity each turn the corresponding repaired test RED.

## Remaining for the ratchet

The scanner still reports **24 `tautology` findings in 23 files** (down from 34
in 31 files). **Zero `self-referential` findings remain.** No finding is left
in any of the eight repaired files.

```
$ python tools/qa/unfalsifiable_helpers.py tests
tautology        24
self-referential  0
legitimate        1
```

The remaining 24 are the determinism repeats outside the top ten (mint guest
summary, perf snapshot digest, PR dependency gate, quick-controls host status
×2, the Windows snapshot family, and the rest). They are left to the ratchet.

## Verification

```
python -m unittest tests.test_c100_state_matrix \
  tests.test_c100_reliability_app_launch_backoff tests.test_c100_menu_model \
  tests.test_c100_notification_panel_model tests.test_core_capability_cli \
  tests.test_c100_accessibility_screen_reader_metadata \
  tests.test_c100_canopy_release_gate tests.test_c100_launcher_catalog_ingest
Ran 267 tests ... OK

python tools/qa/unfalsifiable_helpers.py tests --json   # 24 tautology, 0 self-referential
python -m unittest tests.test_c100_unfalsifiable_helpers
Ran 33 tests ... OK
python tools/check_foundation.py
PASS: foundation files, tagline, and local Markdown links
```

## Reproduction

```bash
python tools/qa/unfalsifiable_helpers.py tests --json --min-score 4
python -m unittest tests.test_c100_notification_panel_model -v
python -m unittest tests.test_c100_state_matrix.RenderingTests -v
python tools/check_foundation.py
```
