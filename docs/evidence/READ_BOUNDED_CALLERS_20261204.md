# readBounded callers against the truncation contract (2026-12-04)

Base: `fix/read-bounded-relaunch-20261204` at `864c8293` (#1035, OPEN).
Branch: `audit/read-bounded-callers-20261204`.
Tool: `tools/qa/read_bounded_callers.py` (read-only, dependency-free).
Contract tests: `tests/test_c100_read_bounded_callers.py` (21 tests).

The audit reports; it does not edit production code. No VM, Qt binary or
sysfs attribute was touched: every statement below is a source fact about
`prototype/classic/main.cpp` at `864c8293`.

## The contract being judged

`readBounded(path, limit, &reason)` now reads `limit + 1` bytes and returns the
`limit`-byte prefix when the file is longer. The out-parameter becomes
`truncated`, and:

```cpp
static bool readFailed(const QString &reason) {
    return !reason.isEmpty()
        && reason != QStringLiteral("truncated");
}
```

So a caller that consults the reason only through `readFailed()` receives a
non-empty, truncated prefix and proceeds. That is right for one token and
wrong for structured text. `listBounded` is the sibling helper: it has no
`truncated` reason, and an over-full directory is a `file-too-large` refusal
with an empty list.

## Inventory: 8 call sites

`python tools/qa/read_bounded_callers.py report`

| line | helper | path | limit | reason check | class |
|---|---|---|---|---|---|
| 2199 | readBounded | `/proc/net/route` | 8192 | `readFailed(reason)` | **truncation-ignored** |
| 2251 | listBounded | `/sys/class/net` | 64 entries | `!reason.isEmpty()` | reason-checked |
| 2265 | readBounded | `/sys/class/net/{}/operstate` | 32 | `readFailed(stateReason)` | unreachable |
| 2291 | readBounded | `/proc/asound/cards` | 4096 | `readFailed(reason)` | **truncation-ignored** |
| 2329 | listBounded | `/sys/class/power_supply` | 64 entries | `!reason.isEmpty()` | reason-checked |
| 2346 | readBounded | `/sys/class/power_supply/{}/type` | 32 | `readFailed(typeReason)` | unreachable |
| 2353 | readBounded | `/sys/class/power_supply/{}/capacity` | 16 | `readFailed(capacityReason)` | unreachable |
| 2366 | readBounded | `/sys/class/power_supply/{}/status` | 32 | `readFailed(statusReason)` | unreachable |

Counts:

| class | readBounded | listBounded | total |
|---|---|---|---|
| `reason-checked` | 0 | 2 | 2 |
| `truncation-ignored` | 2 | 0 | 2 |
| `reason-ignored-entirely` | 0 | 0 | 0 |
| `unreachable` | 4 | 0 | 4 |
| **all** | **6** | **2** | **8** |

`reason-ignored-entirely` is 0 today. The class is implemented and covered by
synthetic tests because the next caller written without a reason check is
exactly that shape, and it is worse than truncation: every failure reason
becomes an empty or partial value.

## The two risks, and what a user sees

### 1. `probeNetwork()`, `/proc/net/route`, limit 8192 — wrong value

`/proc/net/route` is a white-space table, one route per line, eleven fields.
The caller splits on `\n` and validates the field count:

```cpp
for (const QString &line : route.split(QLatin1Char('\n'))) {
    const QStringList fields =
        line.simplified().split(QLatin1Char(' '));
    if (fields.size() != 11)
        continue;
```

A cut inside the default-route line leaves ten or fewer fields, so that row is
skipped. The header and earlier rows still increment `rows`, so
`if (rows == 0) return unavailable();` does not fire. `found` stays false and
the row falls to:

```cpp
} else {
    reading.status = QStringLiteral("disconnected");
}
```

The user sees **"Disconnected" while the host is online** — a confident wrong
value, not a missing one. The cut has to fall at or before the default route
(a host with roughly a hundred routes at ~80 bytes each reaches 8192), which
is why this is the worst site: no crash, no empty row, just the wrong answer.

### 2. `probeAudio()`, `/proc/asound/cards`, limit 4096 — empty value

The card parser requires a complete header line:

```cpp
const QRegularExpressionMatch match = card.match(line);
if (!match.hasMatch())
    continue;
```

A cut inside the only card's header leaves a partial line that does not match.
No card is returned, so `probeAudio()` reaches `return unavailable();` and the
audio row disappears. On a host with several cards the same cut can instead
return an earlier card — a wrong but plausible value. No crash: every
`captured()`/`at()` use is guarded by the match or the field count.

## Which limits make truncation impossible

A limit at or above a proven kernel maximum cannot produce `truncated`: the
read returns at most `limit` bytes, so `data.size() > limit` is false. These
bounds are vocabularies, not samples:

| path | limit | proven maximum | why |
|---|---|---|---|
| `.../operstate` | 32 | 15 | `lowerlayerdown\n` is the longest kernel token |
| `.../type` | 32 | 9 | `Wireless\n` is the longest power-supply type |
| `.../capacity` | 16 | 4 | `100\n` |
| `.../status` | 32 | 13 | `Not charging\n` |

These limits do **not** make truncation impossible:

- `/proc/net/route` at 8192: no cap; a seq_file grows with the route table.
  Roughly a hundred routes reach the limit on a container or VPN host.
- `/proc/asound/cards` at 4096: bounded by `SNDRV_CARDS` (32), but a
  worst-case entry is about 240 bytes (`id` 16, `driver` 32, `shortname` 80,
  `longname` 80, two lines), so 32 cards exceed 4096. It needs an unusually
  loaded audio host, but it is not provably impossible.
- `listBounded` at 64 entries: not a truncation path at all. More than 64
  entries is a `file-too-large` refusal with an empty list, which both callers
  reject via `!reason.isEmpty()`.

## Reproduce

```sh
python tools/qa/read_bounded_callers.py report
python tools/qa/read_bounded_callers.py summary
python tools/qa/read_bounded_callers.py json
python -m unittest tests.test_c100_read_bounded_callers -v
```

The tool also detects the pre-#1035 contract (`refuse-over-limit`) and refuses
to call a `readFailed()` caller truncation-ignored there, because no truncated
prefix can be returned. That keeps the audit honest on the trunk before #1035
merges.

## Residual

This audit names two truncation-ignored callers and does not fix them. A fix
belongs in `prototype/classic/main.cpp` (outside this PR's ownership): either
treat `truncated` as a refusal for the two structured parsers, or parse only
complete records and report a short read. Until then, a route table past 8192
bytes can render the network row as disconnected, and a card table past 4096
bytes can empty the audio row.
