# canopy-status

A small, dependency-free Rust binary that answers the same four questions as
`canopy_features/quick_controls/host_status_provider.py` — network, audio,
power, session — with every field total and every read bounded by bytes
actually read.

This is the first product-shaped binary in the Rust lane: it reads host state
and prints one document. It does not replace the Python provider yet; it is the
read path that provider would delegate to.

## Contract

```
canopy-status [--json] [--root DIR] [--env-file FILE]
canopy-status probe [--root DIR]
canopy-status --self-test
canopy-status --help | --version
```

* Default output is one JSON document on stdout (`--json` is the explicit form).
* `canopy-status probe` emits the **`StatusSnapshot` contract document** the
  panels already read — `source` plus the `audio`/`network`/`power` rows — and
  nothing else. It is always JSON; `--human` and `--self-test` are refused in
  this mode. Refused reads are named on stderr (below) and the exit code stays
  `0`, because a refusal is a valid document.
* `--human` prints one line per domain for a terminal glance.
* `--root DIR` roots every input under `DIR` instead of `/`; tests use it.
* `--env-file FILE` reads `XDG_*` facts from `KEY=VALUE` lines instead of the
  process environment.
* `--self-test` builds a fixture tree in the system temp directory, probes it,
  verifies the wire invariants and removes it. It never opens `/sys` or `/proc`.
* Exit code `0` on success, `2` on a usage or configuration error.

## Wire schema

`schema` is the stable string **`canopy.quick-controls.host-status.v2`**.
The document is compact, ASCII-only and deterministic:

```json
{
  "schema": "canopy.quick-controls.host-status.v2",
  "domains": {
    "network": {
      "domain": "network", "state": "present", "reason": "ok",
      "connected": true, "interface": "wlan0", "signal": "route", "notes": []
    },
    "audio": {
      "domain": "audio", "state": "present", "reason": "ok",
      "card_index": 0, "card_name": "PCH",
      "default_sink": "alsa_output.pci-0000_00_1f.3.analog-stereo", "notes": []
    },
    "power": {
      "domain": "power", "state": "present", "reason": "ok",
      "status": "discharging", "detail": "Discharging",
      "percent": 87, "device": "BAT0", "notes": []
    },
    "session": {
      "domain": "session", "state": "present", "reason": "ok",
      "session_type": "x11", "seat": "seat0", "desktop": "X-Cinnamon",
      "locked": false, "notes": []
    }
  }
}
```

Every key is always present. Unknown values are `null`; the document never
contains an empty string.

`state` is one of `present`, `absent`, `unreadable`, `unrecognised`,
`truncated`. `reason` is a closed token: `ok`, `file-absent`,
`file-unreadable`, `file-too-large`, `malformed-content`, `not-regular-file`,
`out-of-range`, `no-audio-cards`, `no-battery`, `no-default-sink`,
`no-lock-signal`, `session-unset`, `seat-unset`, `unrecognised-status`.
`notes` carries secondary gaps on an otherwise present domain, deduplicated and
capped at four.

Power `status` is exactly one of `charging`, `discharging`, `full`,
`not-charging`, `unknown` — the five kernel statuses — with the raw kernel
spelling preserved in `detail`.

## Probe document

`canopy-status probe` answers the contract the panels already consume:
`StatusSnapshot.to_dict()` from
`canopy_features/quick_controls/status_contracts.py`. One compact, sorted,
ASCII-only line, byte-identical to `StatusSnapshot.to_json_bytes()`:

```json
{"domains":{"audio":{"detail_kind":null,"detail_value":null,"domain":"audio","observed":false,"status":"unknown","status_label":"Unknown \u2014 no host status"},"network":{"detail_kind":null,"detail_value":null,"domain":"network","observed":true,"status":"connected","status_label":"Connected"},"power":{"detail_kind":null,"detail_value":null,"domain":"power","observed":true,"status":"discharging","status_label":"On battery"}},"source":"host-status-file"}
```

Each row has exactly the six keys `StatusRecord.to_dict()` serializes —
`domain`, `status`, `status_label`, `observed`, `detail_kind`, `detail_value`.
There is no `state`, `reason`, `notes` or `percent`: an extra key is a wire
field no panel reads. `source` is the existing trusted token
`host-status-file`; this change does not widen the Python allowlist.

`detail_kind`/`detail_value` are always `null`. The only detail the contract
admits is `volume` for `audio`, and this probe has no volume source; emitting a
value no probe measured is the `#1078` defect.

### Refusals are named, and never a wrong answer

`/proc/net/route`, `/proc/net/dev`, `/proc/asound/cards` and battery sysfs are
read **whole** under a byte ceiling. Four outcomes are named, and every one of
them leaves the row at `status: unknown`, `observed: false`:

| name | meaning |
| --- | --- |
| `file-absent` | nothing exists at the path |
| `truncated` | the read returned more than its ceiling; the prefix was not parsed |
| `unreadable` | the path exists but cannot be read, or is not a regular file |
| `unparseable` | the bytes were read whole and do not match the shape |

The name travels on stderr, one line per domain in contract order, because the
JSON shape has no field for it:

```
canopy-status: probe audio pending=volume
canopy-status: probe network status=connected
canopy-status: probe power refused=truncated
```

`pending=volume` and `unobserved=full` / `not-charging` / `kernel-unknown` /
`no-card` are the non-refusal gaps: the read succeeded, but the contract's
vocabulary cannot express what the kernel said.

**A truncated route table is refused, not decoded.** `#1070` was a prefix of a
valid table read as "no default route", so the host showed offline. Here
`truncated` is a refusal and the interface fallback is not consulted; only a
table read *whole* with no default route is `disconnected`.

### What is still missing

* **Volume and mute** need an audio-server query (`pactl get-sink-volume` /
  `pactl get-sink-mute`), which is a process spawn. It belongs in **Python**,
  next to the existing trusted host adapter, not in this crate: the crate's
  stated contract is no process, no socket, no clock. Until that exists the
  audio row is `unknown` with `pending=volume`, which is the honest answer and
  the one `#1078` checked.
* **`Full` / `Not charging` batteries** are real kernel facts the contract
  vocabulary (`charging`/`discharging`/`unknown`) cannot carry. They stay
  `unknown` and named rather than being coerced into `charging`.
* **Session** is not part of `status_contracts.DOMAINS`; the v2 document still
  carries it, the probe does not.

## Decisions the Python provider did not make

The port keeps the provider's decided semantics (independent domains, closed
reasons, no invented values) but has to decide where the provider left a gap or
was wrong:

1. **Battery status is `full`/`not-charging`, not `unknown` + detail.** The
   provider collapsed those into `unknown` because the compiled mapper knew only
   three tokens. Five total statuses are the honest shape; `detail` still keeps
   the kernel spelling.
2. **Session `seat` is its own field** (`XDG_SEAT`), separate from type and lock.
   The provider had no seat at all.
3. **An unset `XDG_SESSION_TYPE` is `null`, never `tty`.** This is the reported
   defect: a graphical X11 session was labelled `tty`. Nothing infers a type
   from the absence of `WAYLAND_DISPLAY`/`DISPLAY`.
4. **Empty strings are not values.** The provider used `interface: ""` and
   `session_type: ""`; this schema uses `null`, so "not applicable" and
   "empty" cannot be confused.
5. **Network fallback collapses to a reason the caller can act on.** The
   provider returned `file-unreadable` when neither the route table nor any
   `operstate` could be read. Here the reason distinguishes `file-absent`
   (nothing exists) from `file-unreadable` (something exists, unreadable).
6. **`full` and `not charging` are compared after whitespace normalization**,
   so `Not  charging` from firmware still maps, while an unlisted word becomes
   `unknown` + `unrecognised-status` rather than a silent `unknown`.
7. **A session with a desktop but no declared type stays `present`** and reports
   `session_type: null` with a `session-unset` note; only a session with no
   facts at all is `absent`.
8. **Truncation is a state, not a refusal.** A directory listing over its bound
   makes power `truncated` instead of guessing "no battery".

## Bounded reads

`src/read.rs` is the whole rule:

* open read-only; refuse a symlink final component; check regular-file on the
  opened descriptor;
* read with `take(limit + 1)` and fail only when more than `limit` bytes were
  returned;
* never compare `st_size`. sysfs reports 4096 bytes for a five-byte attribute,
  which is exactly the C++ defect this rule exists for.
* a *device directory* may be a symlink (`/sys/class/power_supply/BAT0` is one
  on a real host), so it is followed only while `canonicalize` keeps it inside
  the declared root. A fixture link that escapes the root is skipped.

## Tests

```
cd rust/canopy-status
cargo test          # 89 tests: 8 unit, 35 v2 contract, 35 probe contract, 11 CLI
cargo clippy --all-targets -- -D warnings
cargo fmt --all --check
canopy-status --self-test
```

`tests/probe_contract.rs` pins the probe document byte for byte and exercises
every refusal by name. `tests/test_c100_status_probe_contract.py` (repo root)
runs the real binary against a fixture tree and feeds its output to
`StatusSnapshot`'s own parser: it fails on a missing field, on an unknown field
and on any confident status for a refused read.

All fixtures are throwaway directories passed with `--root`/`HostPaths::rooted`;
no test reads a real `/sys` or `/proc`.

## Workspace note

This crate is its own workspace root on purpose. `.github/workflows/rust.yml`
asserts that the `rust/` workspace contains only `canopy-core` and
`canopy-contracts`, so adding this package as a member needs a one-line change
to that allowlist — outside this change's ownership. Building here with
`cargo test` is self-contained and dependency-free.

## Limits

Linux is the product target. On a Windows development host every domain reports
`absent`; that is the honest answer, not a test failure.
