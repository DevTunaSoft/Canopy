# Qt idle sample: what it records, and the verdict it now carries

Trunk `0b1b0fc5`; scope is the `classic-qt.yml` idle step and `tools/measure_qt.py`.

## What the step records today

`measure_qt.py --seconds 300` starts the binary under Xvfb, waits up to 12 s for
`CANOPY_CLASSIC_WINDOW_READY`, then reads once at each end of a 300 s sleep and
writes `test-artifacts/qt-idle-300s.json`:

```json
{"schema": 1, "kind": "short-headless-baseline-not-mint-acceptance",
 "duration_seconds": 300.0, "cpu_percent_one_core": 0.01,
 "pss_kib_start": 59511, "pss_kib_end": 65267, "backend": "software"}
```

That is all of it: total CPU over the window (one-core share), PSS at two
instants, renderer backend and elapsed seconds. There is **no RSS**,
no per-interval sample, no peak, no wakeups, no GPU, no context CPU, no load
figure and no reference hardware. The workflow uploads `test-artifacts/` as
artifact `canopy-classic-qt-evidence` (14 days) and prints the JSON to the job
log. Nothing posts it to the PR and nothing compared it to anything: 100 % CPU
or a 10x PSS rise passed.

## Measured baseline

Eight `canopy-classic-qt-evidence` artifacts from green `classic-qt.yml` runs on
`ubuntu-24.04`, software backend: the only environment the step measures, so
the only one a threshold may cover.

| run id | CPU % one core | PSS start KiB | PSS end KiB |
|---|---|---|---|
| 47734129857 | 0.007 | 59593 | 62676 |
| 47734744701 | 0.013 | 59490 | 65239 |
| 47735633434 | 0.010 | 59511 | 65267 |
| 47735967093 | 0.017 | 59343 | 65183 |
| 47733919971 | 0.010 | 59468 | 62527 |
| 47733431802 | 0.010 | 59496 | 62617 |
| 47731196514 | 0.007 | 59446 | 62566 |
| 47730998720 | 0.010 | 59643 | 62695 |

Envelope: CPU 0.007-0.017 %, PSS end 62,527-65,267 KiB. Recorded in
`docs/evidence/qt-idle-baseline.json`.

Local host (Windows 11, saturated; 45 s windows, same binary, software backend).
Windows has no PSS, so WorkingSetSize/PrivateUsage are proxies, not comparable:

| run | CPU % one core | WorkingSet KiB start/end | host busy % |
|---|---|---|---|
| 1 | 0.035 | 88068 / 87712 | 100.0 |
| 2 | process gone, not sampled | - | 100.0 |
| 3 | 0.000 | 88208 / 87808 | 100.0 |
| 4 | 0.035 | 88244 / 88140 | 99.97 |

A baseline measured here cannot set a CI threshold: one run never reached the
sample, CPU quantises to 0.000/0.035 %, WorkingSet is ~35 % above CI PSS because
it is a different metric, and 0.035 % is already 2x the CI maximum for the same
application. `measure_qt.py` here prints `NO_BASELINE`.

## Reconciling what the repo already recorded

`docs/evidence/*/suite-*.txt` carry `cpu_percent_one_core_calculated 0.5246`,
`pss_kib_peak 65000`, `observations 62`. Those are not measurements: they are
the **invented** schema-2 example in `docs/QT_PERFORMANCE_EVIDENCE_GATE.md`,
echoed by `tests/test_perf_evidence_gate.py` (ticks 12340->12500 over 305 s is
exactly 0.5246 %). That document says the numbers are invented. No file recorded
a real `measure_qt.py` result before the artifacts above.

## Verdict

`--baseline docs/evidence/qt-idle-baseline.json` fails only on a gross
regression:

* CPU above **2 x** the baseline max: 0.034 % vs 0.017 %. At 100 Hz over 300 s
  one tick is 0.0033 %, so 0.007-0.017 % is 2-5 ticks and 0.034 % is 10: above
  sampling noise, ~3000x below a busy loop.
* PSS above **2 x** the baseline end max: 130,534 KiB (127.5 MiB) vs 65,267 KiB.
  Below the 200 MiB budget but not asserting it.

A pass prints the measured value, the limit and the baseline. A missing,
unreadable or malformed baseline, or a different platform/backend, prints
`NO_BASELINE` with the measurement and exits 0. Proof through `main()`:

```
FAIL: exit=1  QT_IDLE_VERDICT FAIL: gross regression; cpu=100.000% (limit 0.034% = 2x baseline max 0.017%) pss_end=65267 KiB (limit 130534 KiB = 2x baseline max 65267 KiB)
PASS: exit=0  QT_IDLE_VERDICT PASS: cpu=0.010% (limit 0.034% = 2x baseline max 0.017%) pss_end=65267 KiB (limit 130534 KiB = 2x baseline max 65267 KiB)
NO_BASELINE: exit=0  NO_BASELINE: no --baseline given; cpu=0.010% pss_end=65267 KiB (pass, no threshold)
```

`tests/test_measure_qt_verdict.py` covers pass, CPU and memory regression, the
exact-limit boundary, missing/malformed baseline, and platform/backend mismatch.

## Limits this does not remove

Still Xvfb with a software renderer: not Mint, Plasma/KWin, a GPU session or a
wakeup measurement, and it does not check the 200 MiB / 1 % budgets. It is a
change detector: a doubling of idle CPU or PSS fails the job. Re-baseline only
from real artifact runs; never loosen the multipliers without one.
