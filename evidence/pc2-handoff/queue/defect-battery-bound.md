## Reproducible defect — battery candidate-bound assertion fails at exact pin

**Severity:** medium. Blocks `tools/check_foundation.py` (gate RED) on a native Linux guest.

**Exact pin:** `259b94127b6f6a0c5aed48f0dfc5c59450ef02f7` on `integration/canopy-plasma6-20261127` (verified tip via `git ls-remote`, clean tree). This is the current integration tip after the branch advanced from `6cd4f264…` during PC 2 provisioning.

**Environment:** Ubuntu 26.04.1 LTS, Linux 7.0.0-48-generic, Python 3.14.4, node v22.22.1, CMake 4.2.3, Ninja 1.13.2, g++ 15.2.0, rustc/cargo 1.100.1 (repo pin). Native CMake build produced `canopy-classic-spike`, SHA-256 `a0dac254183963165d61da909b86a44d64b036e79ceb2133a4a20dbf70b537c1`, 10,277,728 bytes.

**Reproduction:**
1. Clean checkout at pin; build with `cmake -S prototype/classic -B build-startup -G Ninja -DCMAKE_BUILD_TYPE=Release` and `cmake --build build-startup --parallel 2`.
2. `python3 tools/check_foundation.py --verbose --lock-path <scratch>/foundation-r2.lock`
3. Observe suite step failure.

**Failing test:** `test_c100_quick_controls_host_status.PowerStatusMatrixTests.test_overfull_directory_still_finds_a_battery_within_the_bound` (`tests/test_c100_quick_controls_host_status.py:953`). The fixture builds its own sysfs tree: one `BAT0` with capacity 73 and status Charging, plus 70 `Mains` entries (`z000`…`z069`).

**Expected:** `probe_power()` finds `BAT0`, reports `charging`, status `Charging`, capacity 73, device `BAT0`.

**Actual:** `AssertionError: False is not true` at `assert_status` — `reading.available` is false. The neighbouring test `test_overfull_directory_without_a_battery_is_not_called_absent` passes, so the boundary behaviour with a battery present is the discrepancy.

**Evidence:** full gateway log with 10,756 tests and the traceback is staged locally at `C:/Users/X2/CDX-ops/logs/foundation-gate-r2.log` and in the guest at `/home/cdxbuild/cdx-evidence/gates-259b941/`; PC 2 can publish exact excerpts on request. No test was skipped or weakened; no synthetic result is claimed as native acceptance.

**Not a product verdict yet on root cause:** the failure is reproducible at this pin on Python 3.14.4. It could be a candidate-scan bound in the power provider or a Python 3.14 filesystem-order effect; primary development should confirm.
