# Compiler time: a probe-object cache, and the negative control that keeps it honest

Host: Windows 11, mingw-w64 UCRT64 `g++` 16.2.0 with Qt 6 at
`C:/msys64/ucrt64`, four cores shared with other agents. Every run below took
the machine-wide `onlyone.sh` lock first, so no measured pass overlapped another
build.

Tree: `fix/probe-object-cache-20261208`, isolated worktree, base
`origin/integration/canopy-plasma6-20261127` (`caf5cd9f`).

## The builds

Ten modules build a C++ probe against the real Qt sources before they can
assert anything. Each one wrote its sources into a fresh `tempfile` tree and
compiled the same translation units again on the next run:

`test_c100_launcher_argv`, `test_c100_settings_target_publish`,
`test_classic_launcher_grid`, `test_classic_launcher_search`,
`test_nd038_compiled_catalog_refresh`, `test_c100_launcher_runtime_catalog`,
`test_safe_uri_open_gate_matrix`, `test_c100_notification_state_probe`,
`test_c100_notification_compose`, `test_c100_dock_icon_size_gate`.

Measured compile seconds per translation unit on the cold pass (from the cache
decision log, so these are the compiler's own children, not a guess):

| translation unit | module | compile |
|---|---|---|
| `RoundedDockIconProvider.cpp` | dock icon size gate | 42.2 s |
| `harness.cpp` (dock gate) | dock icon size gate | 18.9 s |
| `LauncherModel.cpp` | ND-038 **and** runtime catalog | 18.5 s (once) |
| `SafeUriOpen.cpp` | safe-URI gate matrix | 15.5 s |
| `probe.cpp` (runtime catalog) | runtime catalog | 4.9 s |
| `probe.cpp` (ND-038) | ND-038 | 6.8 s |
| `gate_matrix_harness.cpp` | safe-URI gate matrix | 5.2 s |
| `settings_argv_guard_harness.cpp` | launcher argv | 2.1 s |

The nine-module pass below also compiled five further `probe.cpp` units
(`-std=c++17 -fPIC` against Qt Quick/QML) for 4.9-23.1 s each; `LauncherModel.cpp`
was compiled once and reused by the second module that needed it, in the same
pass.

## Cold against warm, same tree, back to back

A cold pass is a cache directory that does not exist yet. A warm pass is the
same command over the same directory, immediately after.

| module | cold | warm |
|---|---|---|
| `test_c100_launcher_argv` | 15 s | 10 s |
| `test_nd038_compiled_catalog_refresh` | 32 s | 7 s |
| `test_c100_launcher_runtime_catalog` | 12 s | 7 s |
| `test_safe_uri_open_gate_matrix` | 38 s | 15 s |
| **batch total (4)** | **97 s** | **39 s** |
| `test_c100_settings_target_publish` | 11 s | 7 s |
| `test_classic_launcher_grid` | 23 s | 4 s |
| `test_classic_launcher_search` | 24 s | 7 s |
| `test_c100_notification_state_probe` | 15 s | 9 s |
| `test_c100_notification_compose` | 23 s | 8 s |
| **batch total (5)** | **96 s** | **35 s** |
| **nine modules** | **193 s** | **74 s** |

Warm passes served every object from the cache (7/7 hits, then 6/6). The tenth
module, the dock icon size gate, is dominated by its own pack mutation work on
this host: its module wall time moved 92 s -> 89 s while its compile children
fell from 61.6 s to 3.9 s (two hits; the `rcc`-generated `qrc_manifest.cpp` is
regenerated each run and recompiles in about 4 s).

## Negative control: a broken source on a warm cache

With the cache warm for every unit above:

1. appended `int canopy_mutation( { return 0; }` to
   `prototype/classic/LauncherModel.cpp`;
2. ran `tests.test_nd038_compiled_catalog_refresh`: **failed** (rc=1) with the
   compiler's own `error:`, and the decision log shows the expected shape --
   `hit probe.cpp`, `miss-failed LauncherModel.cpp`;
3. restored the file with `git checkout --`; blob hash before and after are both
   `be5e0ce34ade4a7a4d2edffa052a26815cc1ed06`;
4. re-ran the module: passes, 7 s, `LauncherModel.cpp` a hit again.

`tests/test_compiled_probe_cache.py` pins the same property without a Qt
toolchain: an edited source, an edited included header, a used `-D` and a moved
compiler all change the key; a broken source is always a miss, so the compile
runs and fails; a cached entry whose bytes no longer match its recorded sha256
is a miss. It also pins that the temp directory is *not* part of the key, which
is the only reason a second run can hit at all.

## Contracts re-run against the changed tree

`tests.test_c100_subprocess_bounds`, `tests.test_c100_load_sensitivity` and
`tests.test_c100_suite_duration_budget` all pass: every child the cache starts
goes through the existing bounded runner or the silence guard, no module gained
a wall-clock schedule, and the suite-cost budget is within its ceiling.

## What this does not claim

- A run on a fresh checkout pays the same compile cost as before, plus one
  preprocessing pass per translation unit (1.5-2 s each on this host). The
  saving is on the second and later runs, which is the steady state on a
  development host.
- `tools/ci/module_timings.json` is left on its cold basis on purpose: a shard
  planned from warm numbers would under-provision the first run after checkout.
- `.github/` is untouched. Restoring `build/probe-cache` in the Qt evidence job
  is a follow-up that belongs to whoever owns that workflow.
