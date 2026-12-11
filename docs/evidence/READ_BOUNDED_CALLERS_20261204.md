# readBounded callers against the truncation contract (2026-12-04, updated on trunk integration)

Branch: `audit/read-bounded-callers-20261204` (PR #1054, retargeted to
`integration/canopy-plasma6-20261127`).
Tool: `tools/qa/read_bounded_callers.py` (read-only, dependency-free).
Contract tests: `tests/test_c100_read_bounded_callers.py` (24 tests).

The audit reports; it does not edit production code. No VM, Qt binary or
sysfs attribute was touched: every statement below is a source fact about
`prototype/classic/main.cpp` on trunk (`e9a36f3c`).

## The contract being judged

`readBounded(path, limit, &reason)` reads `limit + 1` bytes and returns the
`limit`-byte prefix when the file is longer. The out-parameter becomes
`truncated`, and:

```cpp
static bool readFailed(const QString &reason) {
    return !reason.isEmpty()
        && reason != QStringLiteral("truncated");
}
```

On trunk the limit rule lives in `readDeviceBounded(QIODevice &, ...)`:
`readBounded(path, ...)` keeps the four open-time states (`file-absent`,
`not-regular-file`, `file-unreadable`, plus the device states) and delegates.
The detector therefore looks at the delegate when present and at the
`readBounded` body alone when no delegate exists; a retry's explicit
`truncated` test further down the file is a caller, not the contract.

So a caller that consults the reason only through `readFailed()` receives a
non-empty, truncated prefix and proceeds. That is right for one token and
wrong for structured text. `listBounded` is the sibling helper: it has no
`truncated` reason, and an over-full directory is a `file-too-large` refusal
with an empty list.

## Inventory on trunk: 8 call sites

`python tools/qa/read_bounded_callers.py report` against trunk
`prototype/classic/main.cpp`:

| line | helper | path | limit | reason check | class |
|---|---|---|---|---|---|
| 7103 | readBounded | `/proc/net/route` | 8192 | `!reason.isEmpty()` | reason-checked |
| 7115 | readBounded | `/proc/net/route` | retry limit (named const) | `reason == "truncated"` (enclosing guard) | reason-checked |
| 7174 | readBounded | `/proc/asound/cards` | 4096 | `!reason.isEmpty()` | reason-checked |
| 7185 | readBounded | `/proc/asound/cards` | retry limit (named const) | `reason == "truncated"` (enclosing guard) | reason-checked |
| 7225 | listBounded | `/sys/class/power_supply` | 64 entries | `!reason.isEmpty()` | reason-checked |
| 7242 | readBounded | `/sys/class/power_supply/{}/type` | 32 | `readFailed(typeReason)` | unreachable |
| 7253 | readBounded | `/sys/class/power_supply/{}/capacity` | 16 | `readFailed(capacityReason)` | unreachable |
| 7274 | readBounded | `/sys/class/power_supply/{}/status` | 32 | `readFailed(statusReason)` | unreachable |

Counts: `reason-checked` 5, `unreachable` 3, `truncation-ignored` 0,
`reason-ignored-entirely` 0.

These retry rows replace the two `truncation-ignored` risks recorded at
`864c8293` (superseded by trunk's guarded re-reads): each whole-file probe
reads once at its small limit, re-reads once at a stated ceiling inside
`if (reason == "truncated") { ... }`, and refuses the parse with
`if (!reason.isEmpty()) return unavailable();` before splitting. The
detector credits that enclosing guard (look-back) and the guard credit does
not leak across an unguarded block — pinned by
`test_guarded_retry_is_reason_checked` and
`test_unguarded_retry_is_reason_ignored`.

`reason-ignored-entirely` is 0 today and covered by synthetic tests because
the next caller written without a reason check is exactly that shape, and it
is worse than truncation: every failure reason becomes an empty or partial
value.

## Which limits make truncation impossible

A limit at or above a proven kernel maximum cannot produce `truncated`:

| path | limit | proven maximum | why |
|---|---|---|---|
| `.../operstate` | 32 | 15 | `lowerlayerdown\n` is the longest kernel token |
| `.../type` | 32 | 9 | `Wireless\n` is the longest power-supply type |
| `.../capacity` | 16 | 4 | `100\n` |
| `.../status` | 32 | 13 | `Not charging\n` |

`/proc/net/route` and `/proc/asound/cards` have no comparable bound (both
are seq_file output that grows with the table), so they stay reachable and
are handled by the guarded retry above.

## Reproduce

```sh
python tools/qa/read_bounded_callers.py report
python tools/qa/read_bounded_callers.py summary
python tools/qa/read_bounded_callers.py json
python -m unittest tests.test_c100_read_bounded_callers -v
```

The tool also detects the pre-delegation contract (`refuse-over-limit`) and
refuses to call a `readFailed()` caller truncation-ignored there, because no
truncated prefix can be returned.

## Residual

None for the two whole-file probes on trunk: a still-truncated retry is
refused (`unavailable()`) rather than parsed. The audit remains the guard
for future callers: a new whole-file read without a truncated guard and
without a following emptiness/`readFailed` check classifies as
`reason-ignored-entirely`.
