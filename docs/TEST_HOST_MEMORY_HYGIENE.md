# Test-host memory hygiene: the D-Bus harness leak and the 512 MiB file read

Two memory findings came out of one full-suite measurement at
`67a9bd87`. Both are host-hygiene defects in QA tooling, not product
regressions, and both were measured rather than inferred. This note records the
cause, the fix, the commands that prove it, and the numbers from this Windows
host, so the next run does not have to rediscover them.

The owner's standing preference is low memory use, and the host this was
measured on is at its limit: 20,119 MB of physical memory, of which between
700 MB and 1 GB was available while these runs executed.

## Finding 1 — every failed private bus start leaked a `dbus-daemon`

`tools/qa/notification_source.py` stands up a private `dbus-daemon` per test
(`FakeNotificationServer.start()`). The daemon is spawned first; the C fake
service is compiled and started afterwards. Any failure after the spawn — the
compile, the service start, the name acquisition — raised `HarnessError` out of
`start()` without tearing the daemon down. Because unittest does not call
`tearDown` when `setUp` raises, nothing else ever held the handle either: the
daemon outlived the test process with a dead parent and a deleted temporary
directory, and no host process would collect it.

That is the measured 18: `tests/test_c100_notification_row_end_to_end.py` has
exactly 18 test methods that need a bus (six in `BusHarnessTests`, seven in
`TranslationRowTests`, five in `DismissalTests`), one daemon each.

The measured repair path on this host is the compiler, not the harness logic:
`_bin("gcc")` finds the WinLibs mingw64 `gcc` on `PATH`, while the `libdbus-1`
flags come from MSYS2 UCRT64, so the link fails. Setting `CC` to
`C:/msys64/ucrt64/bin/gcc.exe` makes every one of those 18 start successfully —
and the *unfixed* harness then reaps correctly, which is what pins the defect on
the failed-start path rather than on `stop()`.

### What changed

* `FakeNotificationServer.start()` runs its body through `_start()` and calls
  `_teardown()` on any exception, then re-raises the original error. A
  half-built harness cannot outlive the attempt that built it.
* `stop()` detaches both handles first, so a second call (failed `start()`
  followed by `tearDown`, or `__exit__` after a raise) cannot reap the same
  handle twice, and it now waits after `kill()` as well as after `terminate()`.
  A process that still refuses to exit raises `HarnessError` instead of being
  forgotten. `__exit__` uses the non-masking variant.
* `tools/qa/reap_notify_buses.py` collects the historical population. It only
  touches a daemon whose command line names a `canopy-notify-bus-` config file
  *and* whose parent process is gone; a daemon with a live parent may belong to
  a test that is running right now, so it is never killed.

### Measured

| Run | Module | Bus daemons before | peak concurrent | after |
|---|---|---|---|---|
| base `67a9bd87`, broken toolchain | `test_c100_notification_row_end_to_end` | 0 | **18** | **18** (never reaped) |
| base `67a9bd87`, `CC=ucrt64` | same | 0 | 1 | 0 |
| fixed, broken toolchain | same | 0 | 1 | **0** |
| fixed, `CC=ucrt64` | same | 0 | 1 | **0** |

The fixed harness with a working compiler runs 29 test methods to OK (one
guest-only skip). Historic backlog on this host before the reaper:
**688 orphaned daemons, 2,927 MB of summed working set**, the oldest 13 h old,
growing by roughly one per bus test per run.

```
python tools/qa/reap_notify_buses.py            # report
python tools/qa/reap_notify_buses.py --apply    # terminate the orphans
```

## Finding 2 — `_safe_file` allocated its 512 MiB allowance, not the file

`tools/qa/classic_keyboard_accessibility_gate.py` bounds a compiled binary at
`512 * 1024 * 1024` bytes and read it with `handle.read(max_bytes + 1)`.
CPython's buffered reader reserves the whole requested buffer before it sees a
byte, so **every** `run_driver()` call allocated 512 MiB of resident memory —
for a 14-byte stand-in binary as much as for a real one. `tracemalloc` names the
allocation exactly: peak +512 MiB per call, nothing retained.

`tests/test_classic_keyboard_accessibility_gate.py` is where it becomes 2 GB:
`test_concurrent_launches_are_serialised` runs four launches at once, so four
512 MiB buffers are live together.

### Measured

Sampled at 0.05 s on the module run alone (`python -m unittest
tests.test_classic_keyboard_accessibility_gate`), measuring the real
interpreter (the child of the `python -m unittest` launcher):

| | base `67a9bd87` | fixed |
|---|---|---|
| process RSS peak | **1,254 MB** (`tracemalloc` peak 2,048.8 MB) | **29 MB** |
| per-call allocation | 537,025,365 bytes (512 MiB + 1) | file size |
| module wall time | 9.1 s | 0.78 s |

The per-call allocation is reproducible in isolation with `tracemalloc`:
`tests.test_classic_keyboard_accessibility_gate.BoundedReadTests
.test_a_small_binary_is_not_read_through_its_whole_allowance` fails on the base
with `537025365 not less than 67108864` and passes with the fix.

This is the best explanation available for the 2,367 MB full-suite peak
attributed to that module's window: 4 × 512 MiB plus the interpreter and the
rest of the process tree. It is a real allocation, not a mapping artifact — the
control run (`python -c "import time; time.sleep(8)"` under the same sampler)
stayed at 11 MB, and the module's imports stay at 26 MB when they are not
calling `run_driver`.

### What changed

`_safe_file` sizes the read from `os.fstat(...).st_size` instead of from the
allowance, then keeps the same fail-closed bound: a file that grew between the
stat and the read is drained in 64 KiB chunks while the total is checked
against `max_bytes`, and anything over the bound still raises
`<label> missing or oversized`. The 512 MiB ceiling itself is unchanged, so no
acceptance decision moves. Peak memory is now proportional to the file, not to
its allowance.

## Reproducing

```bash
# Job 1: before/during/after bus counts for the notification module
python -m unittest tests.test_c100_notification_row_end_to_end
python tools/qa/reap_notify_buses.py

# Job 2: the 512 MiB read, isolated
python -m unittest tests.test_classic_keyboard_accessibility_gate.BoundedReadTests -v

# and per-launch, without the test module:
python -c "import tracemalloc; tracemalloc.start(); \
from tools.qa.classic_keyboard_accessibility_gate import _safe_file; \
_safe_file('C:/path/to/small.bin', 'fixture', max_bytes=512*1024*1024); \
print(tracemalloc.get_traced_memory())"
```
