# Orphan compiled tests: registered, built, never executed

- Date: 2026-12-06
- Trunk audited: `integration/canopy-plasma6-20261127` at `d329855d1ee2c2831337b09d42d0380dc236bf2e`
- Worktree: `C:/Users/X1/scratch/wt-orphan-tests-20261206` (detached at the trunk SHA)
- Scope: every CMake target that registers a test, and whether anything executes it

## Why this audit exists

#1160 argued that "a compiled test that is never executed is not evidence" and
built its headline on that premise. Wave-2 review of #1160 found the premise was
shaped wrong: 2 of the 3 registered tests *did* run, so the general claim was
false, but one target — `canopy-file-manager-backend-test` — genuinely ran
nowhere. That is 3 of 4 compiled test binaries across the tree at merge, not the
headline's count. This document replaces the premise with a per-target account.

Line-number note: the #1160 audit cites `CMakeLists.txt:121`. At trunk
`d329855d` the file is `prototype/classic/CMakeLists.txt`, 117 lines long, and
the `canopy-file-manager-backend-test` block is lines 107-116 with `add_test`
at **115**. The `:121` reference does not resolve in this tree; the target name
does, and the block below is the one that matters.

## The table

`add_test`/`enable_testing` appears in exactly one CMake file. `git grep` over
every `CMakeLists.txt` in the tree returns only
`prototype/classic/CMakeLists.txt:67,75,95,96,115`.

| Target | How registered | What executes it (before this change) | Verdict |
|---|---|---|---|
| `canopy-single-instance-test` | `add_executable` + `add_test(NAME canopy_single_instance_guard)` at `prototype/classic/CMakeLists.txt:68,75` | `tools/ci/run_qt_tests.sh` builds it (named `--target`), then `ctest -R` matches `canopy_single_instance_guard`; called by `classic-qt.yml` | RAN — keep |
| `canopy-safe-uri-open-test` | `qt_add_executable` + `add_test(NAME canopy-safe-uri-open-test)` at `:88,96` | same script, same `ctest -R`; plus `tests/test_safe_uri_open_gate_matrix.py` (24 compiled cases) | RAN — keep |
| `canopy-file-manager-backend-test` | `qt_add_executable` + `add_test(NAME canopy-file-manager-backend-test)` at `:107,115` | **nothing.** The workflow's whole-tree `cmake --build build/classic` compiled it, then `run_qt_tests.sh` filtered it out with `-R '^(canopy-safe-uri-open-test\|canopy_single_instance_guard)$'` and never named it as a build target. `tests/test_classic_file_manager_intent.py:244` only asserts the *string* is in CMakeLists, and its `CompiledProbeTests` skips unless `CANOPY_FILE_MANAGER_BACKEND_TEST` is set by hand | **ORPHAN — built, never run.** Wired in this change |

Non-`add_test` compiled test executables, for completeness (they are not
registered with ctest, so they were never at risk of the `-R` filter silently
dropping them, but they are compiled binaries and the question "what executes
it" applies):

| Target | Where | What executes it | Verdict |
|---|---|---|---|
| `gio_fixture` | `tools/qa/fake_gio_launch_fixture/CMakeLists.txt` | `run_fixture.sh:103`, invoked by `classic-launch-fixture.yml` | RAN — keep |
| `gio_fixture_fallback` | same | `run_fixture.sh:105`, same workflow | RAN — keep |
| `native-task-harness` | `scratch/native_tasks_model/CMakeLists.txt` | nothing; it is a scratch Qt Quick harness, not a test (no assertions, no `add_test`) | scratch artefact — out of scope |
| `native-task-board-probe` | same | nothing; scratch probe | scratch artefact — out of scope |

So at trunk: **3 ctest-registered binaries, 2 executed, 1 orphan.** Across all
CMake files: **5 compiled test binaries, 4 executed, 1 orphan.**

## The hand-run verdict

Built from a fresh configure of `prototype/classic` in this worktree
(`Qt6Test_DIR` present, Ninja, Release, `CMAKE_PREFIX_PATH=C:/msys64/ucrt64`),
target `canopy-file-manager-backend-test`, then run under
`QT_QPA_PLATFORM=offscreen`.

- Binary: `build/orphan-tests/canopy-file-manager-backend-test.exe` (189,554 bytes)
- Result: **PASS**
- `Totals: 10 passed, 0 failed, 0 skipped, 0 blacklisted, 1253ms`
- JUnit root: `<testsuite name="FileManagerBackendTest" tests="10" failures="0" errors="0" skipped="0">`
- Log: `docs/evidence/orphan-run/run.txt`, sha256 `2337836f3728f153dbe6e8b5d68930796f2e1806c1de36259880048deff8d8fd`
- JUnit: `docs/evidence/orphan-run/junit.xml`, sha256 `39d504b1878e4f137100fdc224cccd757930b8dcf2c46952cc1e3eeab906733d`

The 10 cases (8 real cases plus `init`/`cleanup`):

```
PASS   : FileManagerBackendTest::orderedProbeIsExplicitAndStartsWithDolphin()
PASS   : FileManagerBackendTest::availableWhenBackendIsPresent()
PASS   : FileManagerBackendTest::unavailableWhenNoBackendExists()
PASS   : FileManagerBackendTest::presentButNotExecutableIsRefusedAndReported()
PASS   : FileManagerBackendTest::probePrefersTheFirstCandidateInOrder()
PASS   : FileManagerBackendTest::disabledBackendIsNeverAvailableAndRefusesToOpen()
PASS   : FileManagerBackendTest::reasonNamesEveryProbedProgram()
PASS   : FileManagerBackendTest::nonExecutableCandidateNeverBecomesTheBackend()
```

What it actually covers, i.e. what deleting it would have lost:

1. The ordered probe list is explicit and starts with `dolphin`, ends with
   `xdg-open`, and equals a fixed 9-entry sequence — this pins the exact
   regression Plasma 6 shipped with (Dolphin missing from the old GIO
   allowlist).
2. A present executable on PATH yields `available()`, the right `backendLabel()`
   and the exact "ready" reason string.
3. An empty PATH yields `!available()`, an empty label, and the exact
   "No file manager backend found ... probed <all 9>" reason.
4. A file with the exact command name that is **not** executable is refused and
   named in the reason ("dolphin is present but not executable") — the
   permission-bit trap.
5. Two candidates present: the first in order wins (Dolphin over Nemo).
6. `FileManagerBackend(false)` (i.e. `--enable-system-apps` absent) is never
   available, `open()` returns false, and the reason names the flag.
7. The failure reason names every probed program, one by one.
8. Non-executable first candidate + usable second candidate: the probe skips the
   broken one and reports the second's label ("Files"), never the broken one.

It compiles the unmodified production `FileManagerBackend.cpp` (not a copy) and
drives it through throwaway PATH directories, so it exercises the shipped
decision with no desktop, GIO, or process launch. This is worth keeping: it is
the only executable evidence for the file-manager intent path, and the target it
tests is on the live `--enable-system-apps` path.

## The wiring patch

Home: `tools/ci/run_qt_tests.sh` (non-owner-gated). No `.github/` change was
needed — `classic-qt.yml` already calls this script with `--require-toolchain`,
so wiring the script wires CI. The workflow's existing Compile step already
built the binary; the gate simply never executed it.

Changes to `tools/ci/run_qt_tests.sh`:

1. Build target list now names `canopy-file-manager-backend-test` (with a
   header comment recording why).
2. `QTESTS` array gains the target, so the "binary must exist / must not be
   older than its inputs" check covers it; `FileManagerBackend.cpp`,
   `FileManagerBackend.h` and `tests/FileManagerBackendTest.cpp` join the
   staleness input list.
3. `ctest -R` regex gains `canopy-file-manager-backend-test`; `CTEST_NAMES` and
   the JUnit-pass check gain it (so an unexecuted or skipped test still fails
   the gate).
4. **Closed registration set.** The script now enumerates `ctest -N` and fails
   unless the registered name set equals `CTEST_NAMES` exactly:

   ```
   REGISTERED_TESTS: ... WIRED_TESTS: ...
   FAIL: CMakeLists.txt registers a test this script does not execute
   (or vice versa); wire it into CTEST_NAMES and the -R filter, or delete the target
   ```

   This is the part that stops the defect recurring: the previous `-R` filter
   silently ignored anything it did not match, which is exactly how this target
   went unexecuted for as long as it did.
5. QTest `Totals:` line expectation raised from 2 to 3 binaries, and the summary
   row says "across 3 binaries".

`docs/QUALITY.md` "Qt test execution" row updated to state all three binaries,
the new `-R` regex, and the registration-set guard. `docs/ARCHITECTURE.md:42`
already claimed the workflow "compiles and runs three ctest binaries"; that
claim was false before this change and is true after it, so it is left as
written.

## Verification of the wiring

End-to-end run of the patched gate in this worktree (reusing the fresh
configure, so the numbers below are real executions, not a cache read):

```
BUILD: canopy-safe-uri-open-test canopy-single-instance-test canopy-file-manager-backend-test
CTEST: canopy-safe-uri-open-test, canopy_single_instance_guard, canopy-file-manager-backend-test
3/3 Test #1: canopy_single_instance_guard ..... Passed
2/3 Test #2: canopy-safe-uri-open-test ........ Passed
3/3 Test #3: canopy-file-manager-backend-test . Passed
100% tests passed out of 3
CTEST_ROW: PASS canopy_single_instance_guard
CTEST_ROW: PASS canopy-safe-uri-open-test
CTEST_ROW: PASS canopy-file-manager-backend-test
CTEST_TESTS=3 BAD=0 MISSING=0
GATE_RC=0
```

Summary table the gate wrote (`build/orphan-tests/ci-artifacts/summary.md`):

```
| ctest `canopy_single_instance_guard` | PASS |
| ctest `canopy-safe-uri-open-test` | PASS |
| ctest `canopy-file-manager-backend-test` | PASS |
| QTest case counts | NOT CAPTURED by ctest on Windows; exit status gated |
| SafeUriOpen matrix | NOT RUN - --skip-matrix (explicitly requested) |
```

`--skip-matrix` was passed deliberately to isolate the ctest change; the
SafeUriOpen matrix is a separate, already-gated concern and was not modified.
`QTEST_NOT_CAPTURED` is the script's documented Windows behaviour (ctest cannot
relay QTest's console handle there), so those counts are gated by exit status on
this host and by parsed `Totals:` lines on Linux CI.

### Negative control for the registration-set guard

The guard is worthless if it cannot fail. A fourth `add_test` was appended to
`prototype/classic/CMakeLists.txt` in this worktree (probe only, never
committed), the build tree reconfigured, and the gate re-run with `--no-build`:

```
REGISTERED_TESTS:
canopy_single_instance_guard
canopy-file-manager-backend-test
canopy-orphan-sensitivity-probe
canopy-safe-uri-open-test
WIRED_TESTS:
canopy_single_instance_guard
canopy-file-manager-backend-test
canopy-safe-uri-open-test
FAIL: CMakeLists.txt registers a test this script does not execute (or vice versa);
      wire it into CTEST_NAMES and the -R filter, or delete the target
PROBE_RC=1
```

`CMakeLists.txt` was then restored byte-for-byte (sha256
`ac6b4f4eabfccc0685975a6fa489da8855be6ef7bf554be0c33e2f2d92eade9e`, `git status`
clean) and the tree reconfigured back to `Total Tests: 3`.

## Tests and pins

- `python3 -m unittest tests.test_classic_file_manager_intent tests.test_c100_qt_workflow_cache tests.test_c100_build_lock` → `Ran 71 tests in 115.046s`, `OK (skipped=1)`.
- `python3 tools/protected_asset_guard.py verify --root .` → `PROTECTED ASSET GUARD PASS checked=12 problems=0`.
- `python3 tools/qa/pin_audit.py check` → `6 pin kind(s), 48 pin(s)` / `48 pin(s): 48 match, 0 stale, 0 source-missing` (**48/48**).
- `python3 tools/check_provenance_links.py` → `PASS: provenance links and hashes (14 checks, 4 scratch advisories)`.

## Remaining gap (not fixed here)

`tests/test_classic_file_manager_intent.py::CompiledProbeTests` still **skips**
unless the environment variable `CANOPY_FILE_MANAGER_BACKEND_TEST` points at a
built binary — that is the single skip in the 71-test run above. The Qt gate is
now authoritative for this binary and runs it unconditionally, so the skip is no
longer load-bearing; but it remains a green-suite skip that could mislead a
reader into thinking the Python suite covers the compiled probe. Closing it
would mean exporting the binary path into the Python runner (a different gate
from `run_qt_tests.sh`), which is outside this change's scope. Recorded so it is
not mistaken for covered.

## Decision

**Keep and run.** The target is deleted from nothing, because its 8 cases are
the only executable evidence for the `--enable-system-apps` file-manager probe
and deleting it would silently remove the ordering, permission-bit, disabled-flag
and reason-string contracts. It is now built, named, executed and required by the
same non-owner-gated script the Qt workflow already runs, and the registration
set is closed so the next `add_test` without wiring fails the gate instead of
joining the orphan list.
