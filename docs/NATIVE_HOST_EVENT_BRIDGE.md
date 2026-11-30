# Native host-event bridge at the compiled Classic boundary

**Scope.** This change connects real OS signals to the already-reviewed
protocol-v2 host-event contract. It does **not** add a fifth topic, a payload
field, a new protocol version, a notification service, a compositor, a timer,
a poll loop, a thread, a daemon, an unbounded queue or a synthetic delivery
fixture. No QML, wallpaper, dock geometry, icon or other approved visual input
is edited. The owner's final visual acceptance remains external.

## Real source boundary

`prototype/classic/NativeHostEventSource.{h,cpp}` is opt-in:
`--native-host-events` is the only way it subscribes anything. When the flag
is absent it stays inert and `connected()` is false. With the flag present it
requires a real platform (`xcb` or `wayland`) and, when GIO is compiled in, a
real `GAppInfoMonitor` plus a real GDBus session subscription. Any missing or
failed source makes `connected()` false and delivers no event.

Observations come only from:

| Source | Real OS signal | Existing topic | Bounded fixed fields |
| --- | --- | --- | --- |
| Qt platform | `QGuiApplication::applicationStateChanged` | `session.state.changed` | `state` (fixed token) |
| Qt platform/X11/Wayland | `QGuiApplication::focusWindowChanged` | `window.state.changed` | `window_count`, `state` |
| GIO | `GAppInfoMonitor::changed` | `app.catalog.changed` | `item_count`, `available` |
| GDBus session | `org.freedesktop.DBus.NameOwnerChanged` for `org.canopy.*` | `app.catalog.changed` | `item_count`, `available` |
| Explicit host request | injected capability report, as before | `capabilities.report` | existing fixed fields only |

No D-Bus name, window title, desktop-entry text or other caller string is
echoed into a record. `capabilities.report` is still produced only by explicit
host request; observation does not approve a capability or a host change.

## Fail-closed gate

`NativeHostEventContract.h` is a pure C++17 mirror of the Python wire adapter
`canopy_features/notifications/native_host_event_wire.py`. Both recheck:

- protocol version 2 and exactly the four documented topics;
- lowercase snake-case field names (max 8 fields, 48-char keys, 512-byte
  values), with the same credential deny-list as `canopy_core.host_events`;
- scalar-only values and bounded integers/floats;
- a fixed, allowlisted source token;
- a strictly increasing wire sequence (replay is refused);
- a bounded signature ring (duplicate is refused).

An unavailable source, malformed envelope, replay or duplicate produces a
fixed outcome token and no bus dispatch, no controller producer call and no
state change. Accepted records go through the existing `HostEvents` bus and,
for `app.catalog.changed`, the existing `RefreshEpochController`. The
compiled consumer is the existing `QuickControlsHostStateController`; no new
QML controller method is required.

Bounds are fixed: 12 delivered records, 16 signatures, 16 bus outcomes, 4
catalog fingerprints, 16 epoch reports. There is no timer, thread, polling
loop or unbounded queue anywhere on this path.

## Verification

- RED at historical audit base `f1186683a0bc35d12870fcf87555841ec031e96b`
  (Merge PR #782), `SUPERSEDED_POINT_IN_TIME` (retracted=false, erased=false):
  the new regressions fail (`12 failures, 2 errors`) because the adapter,
  compiled gate and CLI controls do not exist there. PR #794's exact base was
  `1658f59396934e33ee2c95ed4e32d1d9789ae6d7` and it merged at
  `868d4e81237ac000d5de50746eeec95559c240b9`; the verified integration tip at
  this audit is `e5cfe366bbcaffb48b88f9c1c2d3ae4c7ac9cc79`.
- Targeted at verified base `e5cfe366...`:
  `PYTHONPATH=. python -m unittest tests.test_native_host_event_wire
  tests.test_native_host_event_compiled_contract` — `Ran 14 tests`, `OK`, rc=0.
  The original feature commit `94d683f` reported `13 tests, OK`; a follow-up
  fix in the same PR chain (`7feafb4`) added the fourteenth regression before
  merge. Both the PR head `66c3f988...` and this verified base carry 14 test
  definitions; the historical `13` count is retained as scoped, not erased.
  The C++ harness compiles and executes the same source-failure,
  replay/duplicate and accepted-control cases.
- Compiled self-test: `canopy-classic-spike --self-test-native-host-events`
  exercises the C++ gate only; it deliberately makes no real-delivery claim.
- One-shot adapter command: `--native-host-event-json` takes one direct Qt
  platform snapshot, prints a bounded JSON record set and exits. No loop.
- `NOT_RUN`: real the superseded desktop environment guest session, live compositor signal injection,
  screen-reader announcement, compiled visual acceptance, release gate.

## Resource impact

- `SYNTHETIC`: the C++ harness and Python tests use bounded gate vectors with
  no OS transport. They measure correctness of bounds and refusal paths, not
  runtime signal rates.
- `NOT_RUN`: shell-owned PSS/CPU, compiled frame timing, real D-Bus/X11 signal
  rate, guest RAM/CPU and screen-reader behavior.
- The change adds two fixed-size rings (12 records, 16 signatures), one
  monotonic counter, one Qt signal connection pair and optional GIO/GDBus
  subscriptions only under the opt-in flag. It adds no timer, thread, polling,
  repeated rendering or background wakeup, and does not trade stability,
  security, accessibility or approved visuals for a minor gain.
