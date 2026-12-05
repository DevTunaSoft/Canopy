# Doctor preflight — the trunk check that runs before the merge train

Date: 2026-12-04
Branch: `feat/doctor-preflight-20261204`
Trunk examined: `51be4015` (`integration/canopy-plasma6-20261127`)
Replay commit: `df390347` (the trunk that carried the conflict-marked `rust.yml`)
Host: Windows 11, Python 3.14.9, git 2.56.1

## Why

`tools/doctor.py` (#1034) answers "can I work in this checkout?". It exits 0
with WARNs, and it runs when a human remembers. It therefore runs *after* the
merge train has already examined twelve pull requests against a trunk nobody
checked. The preflight asks the same question at the one moment it is cheap:
before the train takes a trunk.

One command, five rows, one line each:

```
python tools/qa/doctor_preflight.py [--root PATH] [--json]
```

Exit code is nonzero only when a row is FAIL. A WARN is a real, named defect
that does not make every downstream check unreliable, and it never changes the
exit code - the same severity rule `tools/doctor.py` already uses.

## The gates

| Gate | Catches | From |
|---|---|---|
| `doctor` | host traps: interpreter, build lock, toolchain, disk, VM (delegated to `tools/doctor.py`, one implementation) | #1034 |
| `conflict-markers` | a tracked file that is a Git conflict document; a conflict-marked workflow is not a red job, it is **no job** - GitHub cannot parse it | #1059 |
| `pin-freshness` | protected asset bytes that no longer match their SHA-256 pin, or a pin tip no longer in this history | #825 lineage |
| `read-bound` | `readBounded` deciding on `QFileInfo::size()` instead of the bytes it read | #1035 |
| `overlay-registry` | `kClassicOverlayItems` and the QML scene disagreeing, or a second stacking authority appearing | #1019 |

A gate that cannot run is a named FAIL, never a skip: a missing
`tools/doctor.py`, a missing `prototype/classic/main.cpp`, an unloadable pin
manifest and a crashed gate all produce a FAIL row that says which gate and
why. A gate that silently disappears is worse than a red one.

## Output on the repaired trunk (`51be4015`, this branch)

```
Canopy preflight - 5 gates - C:\Users\X1\canopy-work\doctor-pre
GATE              STAT  REASON
doctor            WARN  doctor exit 0 (10 pass, 3 warn, 0 fail): python, rust, elevated
conflict-markers  PASS  1963 tracked files considered, 3 candidate file(s) scanned, no conflict document
pin-freshness     PASS  12/12 protected files match their pinned bytes (tip 3980d27)
read-bound        WARN  prototype/classic/main.cpp:2146 refuses a file on QFileInfo::size() before opening it - a 5-byte sysfs row with st_size 4096 reads as unreadable (#1035)
overlay-registry  PASS  4 overlays, one declared order, 2 legacy z declaration(s) in ledger

VERDICT: WARN (2 warning(s), 0 failed) - the train may start, read the WARN rows
TIME: 19.4s across 5 gates (slowest: doctor 16.2s)
```

Exit 0. The two WARNs are true statements about the trunk, not noise:

* `read-bound` names `prototype/classic/main.cpp:2146`, where `readBounded`
  still refuses a file on `info.size() > limit` before opening it. That is the
  defect #1035 fixes, and #1035 is still open. The gate reports it at WARN
  because a misread power row does not make the other eleven PRs'
  examination unreliable; when #1035 lands, the row flips to PASS with no
  change to this tool.
* `doctor` reports this host: Python without a matching `pip`, no Rust
  toolchain, an unelevated shell. None of those block a merge.

## Replay: the trunk at `df390347`

`df390347` is the merge commit that carried the conflict-marked
`.github/workflows/rust.yml` into the trunk. Running the same command against a
detached worktree of that commit:

```
python tools/qa/doctor_preflight.py --root C:/Users/X1/canopy-work/doctor-pre-replay
```

```
Canopy preflight - 5 gates - C:\Users\X1\canopy-work\doctor-pre-replay
GATE              STAT  REASON
doctor            WARN  doctor exit 0 (10 pass, 3 warn, 0 fail): python, rust, elevated
conflict-markers  FAIL  .github/workflows/rust.yml:1,84,167 carry an unresolved merge marker block
pin-freshness     PASS  12/12 protected files match their pinned bytes (tip 3980d27)
read-bound        WARN  prototype/classic/main.cpp:2146 refuses a file on QFileInfo::size() before opening it - a 5-byte sysfs row with st_size 4096 reads as unreadable (#1035)
overlay-registry  PASS  4 overlays, one declared order, 2 legacy z declaration(s) in ledger

FINDINGS:
  ! .github/workflows/rust.yml:1: <<<<<<< HEAD
  ! .github/workflows/rust.yml:84: =======
  ! .github/workflows/rust.yml:167: >>>>>>> origin/integration/canopy-plasma6-20261127

VERDICT: FAIL (1 gate(s) failed, 2 warning(s)) - do not start the merge train
TIME: 13.1s across 5 gates (slowest: doctor 10.1s)
```

Exit 1. The row names the file and all three line numbers, and the findings
quote the markers verbatim. This is the difference the preflight makes: at
`df390347` the conflict was found by a human opening the workflow in a
reviewer's browser, after the train had already run. Here it is a FAIL on the
gate line before the first PR is examined.

The gate is not a byte match on "=======" - it applies the four rules that
separate a conflict document from legitimate text: markers must sit at column
0, `=======` counts only while an opener is open (a Markdown setext underline
or an RST bar is not a conflict), lines inside a closed fenced block are
quotations, and the separator is exactly seven `=` plus optional ref text. The
suite pins each rule.

## Cost

Wall time on this host, measured over five consecutive warm runs of the
current trunk:

| Gate | Seconds | Share |
|---|---|---|
| `doctor` | 7.4 – 13.4 | 70-80% |
| `conflict-markers` | 0.9 – 6.8 | 7-40% |
| `overlay-registry` | 0.4 – 1.4 | ~5% |
| `pin-freshness` | 0.7 – 1.2 | ~5% |
| `read-bound` | 0.35 | ~2% |

* Total: **10.2 s – 16.8 s, median 12.6 s** for five warm runs.
* Slowest gate: **`doctor`**, 7.4 s – 13.4 s (it spawns `pip`, `cmake`, `ninja`,
  the compiler, `qmake6` and `VBoxManage`; the same cost `tools/doctor.py`
  already has).
* First run on a cold tree: 25.3 s - the host's antivirus inspects each freshly
  written file. The conflict gate avoids stat-ing all ~1,960 tracked paths by
  asking `git grep` for the three column-0 patterns first (1.9 s), then line-
  scanning only the 3 files that can contain one; without that narrowing the
  same scan took 227 s on this host.

The whole table is cheaper than one reviewer opening a workflow file, and it
runs once per trunk instead of once per PR.

## The workflow patch

`docs/evidence/doctor_preflight.workflow.patch` is a unified diff against
`.github/workflows/foundation.yml`. It adds one step, immediately after
`setup-python` and before `Check engineering contract`:

```yaml
      - name: Preflight the trunk before the merge train
        run: python tools/qa/doctor_preflight.py
```

The line that does the work is:

```
        run: python tools/qa/doctor_preflight.py
```

**This patch is unapplied.** `.github/workflows/` is owner-gated, so the diff
is committed as a file that nothing references; `git apply --check` passes
against the current workflow. It needs the owner's approval before it is
applied, and it should be applied only when the trunk's `read-bound` row is a
PASS or the owner accepts a WARN-only start - the step exits nonzero only on
FAIL, so today's trunk would pass it.

## Tests

`tests/test_c100_doctor_preflight.py` - 32 tests, no Qt, no network, no VM,
~35 s:

* each gate's PASS row and its FAIL row (conflict document, wrong pin bytes,
  unbounded read, missing helper, orphaned registry entry, second stacking
  authority, disagreeing order, failing doctor row);
* the FAIL exit code is 1 and the WARN path stays at exit 0 (doctor WARN and
  `read-bound` WARN are both asserted through `main()`);
* the replay fixture: the real 5,442-byte `rust.yml` from `df390347`, stored
  base64 under `tests/fixtures/doctor_preflight/` - stored encoded precisely so
  this repository's own conflict gate can keep scanning the tree that contains
  the fixture - and asserted to produce FAIL at `.github/workflows/rust.yml:1`,
  `:84`, `:167`;
* a missing gate is a named FAIL, not a skip: absent `tools/doctor.py`, absent
  `main.cpp`, unloadable pin manifest, and a gate that raises are all asserted
  to produce a FAIL row with the gate's name in it;
* one row per gate in the rendered table, and every gate present in `--json`
  with its own seconds.

Run them with:

```
python -m unittest tests.test_c100_doctor_preflight -v
python tools/check_foundation.py
```

## What this does not prove

Read-only source and process checks, so:

* `read-bound` reads C++ as text; it does not compile or run `readBounded`, and
  it cannot prove what a guest renders when it reads a sysfs attribute.
* `overlay-registry` reads QML and `main.cpp` as text; a stacking declaration
  hidden inside a JS object literal or a `PropertyChanges` block is outside its
  shape, and frames remain evidence of a different kind.
* `conflict-markers` skips binary files (a NUL in the first 8,192 bytes),
  files over 4 MiB, and markers with leading whitespace; the gate documents
  those limits in its module docstring rather than passing silently.
* `pin-freshness` proves the bytes match the pin, not that the pin is the
  artwork the owner approved.
