## Environment incompatibility at pin 259b941 — `canopy-terminal-backend-test` fails on Ubuntu 26.04.1

**Not claimed as a product defect.** Filed so the primary computer knows which environment variable changed.

**Pin:** `259b94127b6f6a0c5aed48f0dfc5c59450ef02f7` on `integration/canopy-plasma6-20261127`.

**Environment:** Ubuntu 26.04.1 LTS, Qt 6.10.2, GCC 15.2.0, CMake 4.2.3, Ninja 1.13.2. `tools/ci/run_qt_tests.sh --require-toolchain --jobs 2 --no-lock`: 11 compiled tests, 10 PASS, 1 FAIL.

**Failing test:** `canopy-terminal-backend-test`, case `fixtureProcessNamedLikeTheLaunchIsAnObservedStart` (`prototype/classic/tests/TerminalBackendTest.cpp:475-490`). `installFixtureProgram()` copies `/bin/sleep` to a temporary file named `canopyfixture` and launches it, expecting the process to survive so `LaunchObservation::observeStart` can match the program name.

**Observed:** the copied binary prints `coreutils: unknown program 'canopyfixture'` and dies immediately, so `observed == pid` is false. On Ubuntu 26.04 `/bin/sleep` is a coreutils multicall entry that dispatches on `argv[0]`; renaming the file breaks it. Other 15 cases in this test pass, including the immediate-exit fixture.

**Expected on Ubuntu 24.04 CI:** `/bin/sleep` is a standalone binary and the rename works, so the case passes.

**Evidence:** `/home/cdxbuild/cdx-evidence/gates-259b941/qt-build/Testing/Temporary/LastTest.log`, PC 2 log `C:/Users/X2/CDX-ops/logs/remaining-gates.log`. No gate was weakened and no result is reported as passing.

**Suggested follow-up:** make the Linux fixture use a standalone sleeper (e.g. a tiny compiled helper or an explicit `exec /bin/sleep` script) instead of copying a multicall applet. PC 2 will not modify protected source.
