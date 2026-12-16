# PR #1388 evidence — deterministic power candidate scan (2026-12-15)

## Defect

At exact integration head `812e720f0a1d3b655b3d090b4ba962a9e6589f6c`, the power probe truncated `scandir` output to `MAX_DIR_ENTRIES` before sorting candidate device names. On Linux, a directory with more than 64 entries can return `BAT0` after unrelated `Mains` entries, so the battery is discarded and the row reports unavailable. This is the failure recorded in issue #1382 at `259b941`.

## Repair

`_list_power_candidates` now keeps the lexicographically smallest device names under a bounded scan (`MAX_POWER_SCAN_ENTRIES = 4096`, heap size `MAX_POWER_DEVICES + 1`). A scan that hits the hard bound is reported as a gap, never as "no battery". The original `file-absent -> no-battery` translation is preserved in `_probe_power`.

`tests/test_c100_line_endings.py` records the updated CRLF debt for the edited legacy test file; the table may only shrink in future, never grow.

## Verification

- Regression test `test_battery_is_found_regardless_of_directory_order` was RED on the parent head (`AssertionError: False is not true`) with reversed `scandir` order, and GREEN with the fix.
- Local targeted `PowerStatusMatrixTests`, `HostStatusProviderUnavailableTests` and `RealTreeContractTests.test_all_reclaimed_checks`: OK (Windows host, Python 3.14.9).
- Suite budget: `budget_violations() == []`.
- Pin audit: `50 pin(s): 50 match, 0 stale, 0 source-missing`.

No assertions, pin constants or coverage were removed; no ceiling was raised. Native Linux exact-head CI remains required before merge.
