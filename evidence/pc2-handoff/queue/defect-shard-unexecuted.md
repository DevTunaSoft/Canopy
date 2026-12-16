## Reproducible defect — 47 discovered tests never executed in sharded foundation gate

**Severity:** high for gate integrity (gate is RED at an exact pin even though the same units pass on serial rerun).

**Exact pin:** `259b94127b6f6a0c5aed48f0dfc5c59450ef02f7` on `integration/canopy-plasma6-20261127`, clean tree, verified tip.

**Environment:** Ubuntu 26.04.1, Python 3.14.4, node v22.22.1, CMake 4.2.3, Ninja 1.13.2, g++ 15.2.0, rustc/cargo 1.100.1. In-source binary built at `build-startup/canopy-classic-spike` from the same pin.

**Reproduction:**
1. `python3 tools/check_foundation.py --verbose --lock-path <scratch>/foundation-r2.lock`
2. The suite runs 4 shards, 10,756 tests, 4 failures, 71 skipped.
3. Gate reports: `FAIL: suite: 47 discovered test(s) never executed and no setUpClass skip covers them …` including `test_c100_classic_startup_timing.ClassicStartupTimingTest.*` (5), `test_classic_interaction_semantics.*` (multiple), and 37 more.
4. The gate's own diagnostic reports those units as `SHARD_ONLY … failed inside a shard but passed on a serial rerun; suite state, not a product verdict (report the module to tools/run_tests.py)`.

**Expected:** every discovered test either executes and reports PASS/FAIL/SKIP with a declared reason, or the gate fails only for genuine product failures — 47 silently unexecuted tests should not be possible.

**Actual:** the gate fails for both the unexecuted set and a separate battery assertion; its own output acknowledges the shard/serial discrepancy.

**Evidence:** `C:/Users/X2/CDX-ops/logs/foundation-gate-r2.log`, guest `/home/cdxbuild/cdx-evidence/gates-259b941/`, shard log `/tmp/canopy-foundation-x0wmh0rr/suite.log`. PC 2 can supply exact excerpts. The earlier campaign at the prior pin `6cd4f264…` showed the same class of failure in a different form (host Windows run), so this is not a one-off host fluke.

**Requested coordination:** investigate `tools/run_tests.py` shard accounting and the `setUpClass` fixture paths that expect `build-startup/canopy-classic-spike`. PC 2 will not modify source or weaken the gate.
