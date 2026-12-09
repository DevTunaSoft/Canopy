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
canopy-status probe [--root DIR] [--mixer-fixture DIR]
canopy-status volume [--mixer-fixture DIR]
canopy-status --self-test
canopy-status --help | --version
```

* Default output is one JSON document on stdout (`--json` is the explicit form).
* `canopy-status probe` emits the **`StatusSnapshot` contract document** the
  panels already read — `source` plus the `audio`/`network`/`power` rows — and
  nothing else. It is always JSON; `--human` and `--self-test` are refused in
  this mode. Refused reads are named on stderr (below) and the exit code stays
  `0`, because a refusal is a valid document.
* `canopy-status volume` emits one mixer reading
  (`{"client":…,"percent":…,"state":…}`) and names the outcome and fork count
  on stderr. A gap is a valid document, so the exit code stays `0`.
* `--mixer-fixture DIR` reads the mixer's answers from a fixture directory
  instead of running `wpctl`/`pactl`: no child is started and `PATH` is not
  read. This is the test seam.
* `--human` prints one line per domain for a terminal glance.
* `--root DIR` roots every input under `DIR` instead of `/`; tests use it.
* `--env-file FILE` reads `XDG_*` facts from `KEY=VALUE` lines instead of the
  process environment.
* `--self-test` builds a fixture tree in the system temp directory, probes it,
  verifies the wire invariants and removes it. It never opens `/sys` or `/proc`.
* `--version` (and `-V`) prints exactly two `key value` lines on stdout and
  nothing else: `canopy-status <crate version>` and
  `wire-schema canopy.quick-controls.host-status.v2`. The installer parses
  both lines independently and refuses any other shape.
* Exit code `0` on success, `2` on a usage or configuration error.

## Installing

`tools/qa/rust_status_install.sh` is the only supported installer. It builds
the crate and copies one binary; it is idempotent and records what it wrote.

| Fact | Default |
| --- | --- |
| Prefix | `/usr/local` |
| Installed binary | `/usr/local/bin/canopy-status` |
| Ownership manifest | `/usr/local/lib/canopy-status/install-manifest` |

```sh
sudo tools/qa/rust_status_install.sh
tools/qa/rust_status_install.sh --prefix "$HOME/.local"
tools/qa/rust_status_install.sh --from /path/to/canopy-status --prefix /tmp/stage
```

The script runs `cargo build --release` unless `--from FILE` names an existing
binary. Before writing anything it runs `--version` and refuses a binary that
does not print exactly the two lines above. The manifest records `package`,
`version`, `wire-schema`, `target` and `sha256`; the script refuses to replace
a target that exists without a manifest, or whose `sha256` no longer matches
the manifest, so it cannot overwrite a binary it did not write. Re-running
with the same binary prints `unchanged:` and writes nothing.

It never edits `PATH` or a shell profile. It reports whether the prefix binary
directory is on `PATH`; when it is not, it prints the exact `export PATH=...`
line for the operator to add and says that it did not add it.

## How a caller finds the binary

`canopy_features/quick_controls/rust_status_adapter.py` resolves the binary in
this order, and only this order:

1. the `binary=` argument, for tests and packagers;
2. `CANOPY_STATUS_BIN`, an absolute path;
3. `PATH`, by `shutil.which("canopy-status")`.

The default install lands at `/usr/local/bin/canopy-status`, which is on the
default `PATH`, so step 3 finds it with no configuration. A non-default prefix
should be named with `CANOPY_STATUS_BIN` instead of relying on `PATH`.

After locating a path the adapter checks it: not a regular file is
`binary-absent`; not executable is `binary-not-executable`. No step falls
through to a fabricated reading.

## When the binary is absent

The adapter returns `StatusUnavailable("binary-absent", "canopy-status not
found")`; it does not raise, invent a status or serve an empty document. The
consumer contract is fallback, not error: the #991 provider path
(`host_status_provider.read_document`) treats every availability code as a
fallback trigger and serves its existing v1 read with
`source="host-status-provider"` and the code in `query`. On a tree that
predates that path, nothing calls the adapter, so an operator sees exactly
today's quick-controls rows — unchanged, with no error dialog.

The absence check is not free: it is a `PATH` scan. Measured with the real
adapter from #980 on the Windows development host, `CANOPY_STATUS_BIN` unset
and `canopy-status` absent from `PATH`, over 500 iterations (host-specific;
the cost is the adapter's `shutil.which` scan):

* `load_status()` alone: median **55.0 ms**, p95 **99.1 ms**, max **637 ms**;
* full `read_document()` (check + v1 fallback): median **46.4 ms**,
  p95 **57.5 ms**, max **182 ms**.

These numbers are quoted from #980's measurement, not estimated here. The
committed tests measure the provider-side path with a stub adapter so CI is
not host-dependent.

## Why no packaging format

There is no deb, no snap and no systemd unit, and that is a decision:

* the deliverable is one dependency-free executable with no service, socket,
  config file or state directory; a unit would have nothing to run;
* packaging would duplicate the prefix and ownership facts in distro-specific
  metadata, so the manifest and the package database could disagree;
* a maintainer script is an unauditable privileged hook; this installer is the
  whole install path and can be read in one sitting;
* removal is the same fact in reverse: delete the manifest's `target`, then
  the manifest. Nothing else is touched.

`install.sh` plus a manifest is testable in this tree end to end; a deb or snap
would need a build host and an uninstall test this project does not have.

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
`canopy_features/quick_controls/status_contracts.py`. One compact, ASCII-only
line: the same document `StatusSnapshot.to_json_bytes()` writes, with the
leading `schema` member this contract version adds.

```json
{"schema":1,"domains":{"audio":{"detail_kind":"volume","detail_value":42,"domain":"audio","observed":true,"status":"unmuted","status_label":"Sound on"},"network":{"detail_kind":null,"detail_value":null,"domain":"network","observed":true,"status":"connected","status_label":"Connected"},"power":{"detail_kind":null,"detail_value":null,"domain":"power","observed":true,"status":"discharging","status_label":"On battery"}},"source":"host-status-file"}
```

`schema` is the contract version that produced the document — a small integer,
emitted once at the top level and never repeated on a row (`SCHEMA_VERSION` in
`src/snapshot.rs`). A consumer reads it **before** any row and applies
`snapshot::accept_schema`: only the value it implements is admitted, and the
three refusals are named — `schema-absent` (a document written before
versioning), `schema-older`, `schema-newer`. A refused document is served as
the consumer's own fallback, never half-read: applying the rows it recognises
and guessing at the rest is how a panel ends up reporting a status no producer
measured. That is the same rule `#1104` applied to an absent binary.

Each row has exactly the six keys `StatusRecord.to_dict()` serializes —
`domain`, `status`, `status_label`, `observed`, `detail_kind`, `detail_value`.
There is no `state`, `reason`, `notes` or `percent`: an extra key is a wire
field no panel reads. `source` is the existing trusted token
`host-status-file`; this change does not widen the Python allowlist.

`detail_kind`/`detail_value` carry the one detail the contract admits:
`volume` and the default sink's percentage, measured by the mixer client. A
mixer that did not answer leaves both `null` — never `Volume 0%`, never a
clamped or invented number. The card fact is still the fallback the panels
render, and no mixer outcome can erase it.

The library entry point is `snapshot::probe(paths)`, which consults no mixer.
A caller that has one threads it explicitly — `snapshot::probe_with(paths,
Some(&mut mixer))`, the same pipeline, not a second probe. The CLI always
passes a client: the `--mixer-fixture` one when declared, the live `PATH`
clients otherwise.

### The mixer: one fork on a modern host

The audio row asks the running mixer for the default sink, through
`std::process::Command` (no shell, one `argv` vector), with a hard deadline and
a captured-output cap (`src/volume.rs`):

| order | client | forks | why |
| --- | --- | --- | --- |
| 1 | `wpctl get-volume @DEFAULT_AUDIO_SINK@` | **1** | one answer carries the level *and* `[MUTED]`; this is every Plasma 6 / PipeWire host |
| 2 | `pactl get-sink-volume` + `get-sink-mute` | **2** | `pactl` has no single subcommand returning both facts; used only when `wpctl` is **not installed** |

`#1093` measured that cost. A client that ran and refused is the answer, not a
reason to ask the second client: the two binaries are two views of one sink,
and the second view can only contradict the first, at the price of two more
forks. The absence of a client is cached for the life of the client, so a
refresh on a host with neither binary costs no lookup and no fork. An answered
reading is never cached: the user can change the volume.

Bounds, all enforced in code:

* at most two children per refresh, and one on a host with `wpctl`;
* the deadline is enforced by polling `Child::try_wait` every 2 ms and calling
  `Child::kill` when `Instant::elapsed` reaches 1 s; the child is then reaped;
* output is captured by two reader threads that keep at most 4096 bytes and
  count the rest, so an answer over the cap is `volume-too-large` and is never
  parsed as a prefix;
* every outcome is a closed token: `muted`, `unmuted`, `no-mixer`,
  `mixer-error`, `mixer-timeout`, `volume-unparsable`, `no-default-sink`,
  `volume-too-large`, `volume-out-of-range`, `mute-unreadable`,
  `no-audio-cards` — the same names `#1093` published.

```console
$ canopy-status volume
{"client":"wpctl","percent":42,"state":"unmuted"}
$ canopy-status probe
{"domains":{"audio":{"detail_kind":"volume","detail_value":42,...}}}
canopy-status: probe audio volume=unmuted
```

`canopy-status volume` prints one reading; `probe` folds it into the audio row.
`--mixer-fixture DIR` replaces both clients with scripted answers
(`bin/<client>` and `launch/<nnn>/{code,stdout,stderr,timed-out,oversized}`),
so a test or a fixture run starts no child and reads no `PATH`.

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
canopy-status: probe audio volume=no-mixer
canopy-status: probe network status=connected
canopy-status: probe power refused=truncated
```

`volume=<token>` names the mixer's own gap, and `pending=volume` /
`unobserved=no-card` name the audio row when no mixer was threaded through at
all — the default `snapshot::probe(paths)` a library caller uses, which is the
`#1078` no-mixer path. A power row whose kernel status is `Full` or
`Not charging` is an observed status (`status=full`, `status=not_charging`),
never a gap.

**A truncated route table is refused, not decoded.** `#1070` was a prefix of a
valid table read as "no default route", so the host showed offline. Here
`truncated` is a refusal and the interface fallback is not consulted; only a
table read *whole* with no default route is `disconnected`.

### What is still missing

* **A live mixer host** is not measured here. The client, its parsers and its
  bounds are tested against scripted answers in both languages; no fixture
  claims a real `wpctl` or `pactl` reading. See
  `tests/test_c100_volume_parity.py`.
* **The compiled shell** still builds its own audio row in
  `prototype/classic/main.cpp`; wiring it to this producer is a separate
  change. The contract document already carries the pair, so that change has
  nothing new to invent.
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
cargo test          # 162 tests: 57 unit, 35 v2 contract, 46 probe contract, 11 CLI, 13 volume
cargo clippy --all-targets -- -D warnings
cargo fmt --all --check
canopy-status --self-test
```

`tests/probe_contract.rs` pins the probe document byte for byte and exercises
every refusal by name. `src/snapshot.rs`'s unit tests pin the version itself:
the field is emitted once at the top level and never on a row, and
`accept_schema` names an unversioned document `schema-absent` and a future one
`schema-newer` (never the same name for the two causes).
`tests/test_c100_status_probe_contract.py` (repo root)
runs the real binary against a fixture tree and feeds its output to
`StatusSnapshot`'s own parser: it fails on a missing field, on an unknown field
and on any confident status for a refused read.
`tests/test_c100_status_schema_version.py` runs the same binary and asserts the
shipped document carries the `schema` member once, as an integer equal to
`SCHEMA_VERSION`; it skips only when this host has no cargo at all.

All fixtures are throwaway directories passed with `--root`/`HostPaths::rooted`;
no test reads a real `/sys` or `/proc`.

The install path, the two-line `--version` contract, the refusal rules and the
documented absence cost are pinned from the repository root by
`tests/test_c100_rust_status_install.py`.

## Workspace note

This crate is its own workspace root on purpose. `.github/workflows/rust.yml`
asserts that the `rust/` workspace contains only `canopy-core` and
`canopy-contracts`, so adding this package as a member needs a one-line change
to that allowlist — outside this change's ownership. Building here with
`cargo test` is self-contained and dependency-free.

## Limits

Linux is the product target. On a Windows development host every domain reports
`absent`; that is the honest answer, not a test failure.
