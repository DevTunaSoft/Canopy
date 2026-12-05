# Native Terminal dock launch compatibility (M3, 2026-11-27)

## Change

Port the useful production part of PR #731 (head `2647930`) onto exact base
`ec910d7a7275296ecbc8b5e5c459d356205165d1`: the closed `Terminal` desktop-entry
allowlist in `prototype/classic/SystemAppLauncher.cpp` gains two fixed native IDs
after the four frozen ones:

- `org.kde.konsole.desktop`
- `konsole.desktop`

No wildcard, path, argv, URL, user input, runtime source, daemon, second GIO
path, QML, geometry, visual asset or persistent setting was added. The resulting
file SHA-256 is
`b397916b6e2b2dc2664972722a7a77185d80be7f52bc28325d3fc62f816e6a03`, byte-identical
to PR #731's version of that file. `SystemAppLauncher.h` is unchanged.

## Runtime verification (real KDE Plasma, stock desktop entries)

Guest: `Canopy-Test-Plasma6` (UUID `3aecd840-4dd6-4481-913f-64a289da406d`),
real X11 Plasma session (`startplasma-x11` PID 4656, `kwin_x11` PID 5384,
`plasmashell` PID 5422) on `DISPLAY=:0`, accessed through the existing NAT SSH
forward `127.0.0.1:2223` and the pre-existing scratch key. No password, VM
start/stop/snapshot/revert, package, desktop-entry, compositor or persistent
setting change was made.

The patched source was compiled **in guest scratch only** at
`/home/canopy/native_terminal_launch_20261127` with the same CMake/Ninja/Qt6
configuration as the prior build; binary SHA-256
`9bdcb7f525b0e8846b565484caf7e6e2211ef350dab77732b5d55b8536d84a8d`.
`--self-test-system-apps-capability` did **not** report `CANOPY_GIO_ENABLED`:
that probe aborted with `CAPABILITY_RC=134` because no Qt display was set
(`qt.qpa.xcb: could not connect to display`). No capability-probe result is
claimed. The native GIO launch path is instead evidenced by the real Konsole
activation below (stock desktop entry, D-Bus name and X window); that evidence
is `SCOPED_ON_GUEST_RUNTIME`, not CI acceptance.

Runtime command (host-orchestrated, guest-side script):

```sh
bash /home/canopy/native_terminal_launch_20261127/runtime/run_runtime.sh
```

Key output from the final run (`scratch/native_terminal_launch/runtime_evidence/runtime_console.log`,
SHA-256 `823a0e7420549de608b5e0cc3e8208d4c7167d0f0117c11e49dde2239f67f18b`):

```text
=== GIO LOOKUP (stock XDG data dirs) ===
gnome-terminal.desktop ABSENT TypeError
org.gnome.Terminal.desktop ABSENT TypeError
mate-terminal.desktop ABSENT TypeError
xfce4-terminal.desktop ABSENT TypeError
org.kde.konsole.desktop RESOLVED True konsole
konsole.desktop ABSENT TypeError
=== TERMINAL DOCK LAUNCH FIXTURE ===
CANOPY_TERMINAL_DOCK_NATIVE_LAUNCH_CONNECTED "Terminal"
CANOPY_TERMINAL_DOCK_REJECTED: unknown action
CANOPY_APP_LAUNCH_REQUESTED: "Terminal"
CANOPY_TERMINAL_DOCK_NATIVE_LAUNCH_REQUESTED
"TERMINAL_DOCK_LAUNCH_FIXTURE_PASS" dock signal reached the native GIO launcher
LAUNCH_RC=0
=== KONSOLE AFTER ===
19242 /usr/bin/konsole
=== DBUS AFTER ===
org.kde.konsole-19242  19242 konsole  canopy :1.100 user@1000.service
=== X WINDOWS AFTER ===
0x03600008  0 canopy-plasma6 ~ : bash — Konsole
  Geometry: 223x100
=== RESTORE ===
NO_KONSOLE
=== GUEST STOCK ENTRY UNCHANGED ===
cd15f8c829a7ae0edfb27d67920fcd2cafb252209c950ce2e5791b9d24d15d38  /usr/share/applications/org.kde.konsole.desktop
```

`konsole_window.png` (SHA-256 `2719513aa80ee5bb63f028daaba69700c17c8ebb4c6997bd5cad5dcd002c6e8c`)
shows the live `canopy@canopy-plasma6:~$` prompt. The guest-only Konsole process
was terminated during restore; `vm_before.png` and `vm_after.png` are
byte-identical (SHA-256 `39a47c62ff1400c8129ea2ba69223ce110f022ad7cbc05e340283d1e3c13c68c`).

**No duplicated service was used.** Unlike the earlier staged-entry evidence,
this run used the installed `/usr/share/applications/org.kde.konsole.desktop`
with stock XDG data directories; no scratch desktop entry, renamed copy,
`XDG_DATA_DIRS` override or substitute D-Bus activation service was created.

## Evidence and labels

- `scratch/native_terminal_launch/native_terminal_launch_runtime.json`: schema
  `canopy.native_terminal_launch_runtime/1`, verdict `PASS`, 9 PASS / 0 FAIL /
  3 NOT_RUN; exact runtime command, key output and SHA-256 for every artifact.
- `scratch/native_terminal_launch/runtime_evidence/SHA256SUMS.txt` verifies all
  captured artifacts.
- `SYNTHETIC`: nothing in this change is a microbenchmark; the only local checks
  were Python/unit/source-contract checks. `SCOPED_ON_GUEST_RUNTIME`: compiled
  binary and real Plasma/Konsole behavior on the dedicated guest.
  `NOT_RUN`: screen-reader/assistive-technology behavior, automatic CI-on-guest
  acceptance, and owner visual acceptance / release / merge.
- Resource impact: two extra `QStringLiteral` entries in a static closed list,
  evaluated only on an opt-in Terminal launch; no timer, thread, cache, daemon,
  polling or long-lived allocation was added. Real shell-owned PSS/CPU and
  compiled frame timings are `NOT_RUN`; no stability, security, accessibility
  or approved visual quality was traded away. No accessibility label was touched.

## Fake-GIO pin synchronization at this head

The dependent QA pins from PR #731 are now synchronized here against the
production source blob `b397916b…`:
`tools/qa/fake_gio_launch_fixture/expected-source-sha256.txt` (source digest),
`tools/qa/fake_gio_evidence_gate.py` (source digest and the 12-call
unavailable case) and
`tools/qa/fake_gio_launch_fixture/harness/system_app_launcher_fixture.cpp`
(12 `new` calls: six Terminal candidates walked by both `canLaunch()` and
`launch()`). These are QA contract updates only; production C++ and QML are
unchanged. No merge or self-approval is claimed in this draft.

## Local checks at head

```text
python3 tools/check_foundation.py -> PASS, rc=0
python3 -m unittest tests.test_classic_desktop_integration \
  tests.test_classic_remaining_dock_integration tests.test_fake_gio_evidence_gate
Ran 21 tests ... OK; rc=0
```

## Pin refresh after the #825 single-instance and URI gate (2026-12-02)

`SystemAppLauncher.cpp` and `SystemAppLauncher.h` changed in #825, so the
digests quoted above are historical for this head. The current values, computed
with sha256 over the committed file bytes at this head, are:

- `SystemAppLauncher.cpp` `c290184d868ef11dd1032ddd1e31f2393f2b5b3ed6ed03ee9febc8b76b937bfe`
- `SystemAppLauncher.h` `1fce0fcb0832f566dacb2a633815f407badebceeb6c2eb3eb2ea9f8ba5a7c034`

Both pin files, `tools/qa/fake_gio_launch_fixture/expected-source-sha256.txt`
and `tools/qa/fake_gio_evidence_gate.py`, carry these values. The fixture case
contract is unchanged: 11 mapping and refusal cases plus the no-GIO fallback
case, all passing locally.


## Launch outcome: accepted is not started (2026-12-05)

Measured on the guest at `4eaf1fba` (a build containing #1114) with
`--enable-system-apps`: a click on the Terminal tile logged
`CANOPY_APP_LAUNCH_REQUESTED: "Terminal"`, `CANOPY_TERMINAL_DOCK_LAUNCH_REQUESTED`
and `CANOPY_DOCK_ACTIVATED "Terminal" launched`, while **no process and no
window appeared**. `konsole` was installed and `DISPLAY=:0 setsid konsole`
opened a window immediately from the same shell. The TerminalBackend line
`CANOPY_TERMINAL_LAUNCH_REQUESTED <program>` never printed, so the GIO route was
taken and claimed the start.

Mechanism: the GIO launch call returns TRUE when the request was *accepted* (it
hands off to D-Bus activation or the desktop entry's launcher), not when a
window exists. From an SSH session without `DBUS_SESSION_BUS_ADDRESS` the
hand-off reaches nothing, the call still returns TRUE, and every bridge above it
logged `launched`.

### What changed

- `LaunchOutcome` (`prototype/classic/LaunchOutcome.h`) replaces the bool on
  `SystemAppLauncher`. It is one of three states: `Refused`, `Accepted` (the OS
  took the request, no pid), or `Started` (a pid was returned **and** the
  process was still alive after a bounded wait). `launch()` remains as
  `launchOutcome(...).accepted()`, so callers that cannot observe keep their
  behaviour and cannot claim more.
- `LaunchObservation` (`prototype/classic/LaunchObservation.{h,cpp}`) is the
  only liveness probe: `kill(pid, 0)` plus the `/proc/<pid>/stat` state letter
  on Linux (a zombie is not a running application), `OpenProcess` +
  `WaitForSingleObject` on Windows, and a flat "not observed" on any other
  host. The survivor window is 350 ms, polled every 25 ms, on the click path.
- The dock bridges log `CANOPY_DOCK_ACTIVATED "<tile>" launched` **only** for
  `Started`. `Accepted` logs `refused:launch_unverified`, a closed-vocabulary
  reason beside `raise_failed`, and shows the dock card
  `"<Tile> — the launch could not be verified"`. `Refused` keeps its existing
  reason and text.
- `dock_activation_outcome.decide()` gained `launch_observed`; `launched`
  requires `launch_accepted is True and launch_observed is True`, and anything
  less falls to `refused:launch_unverified`. A missing observation is not a
  licence to guess: `None` and `False` are the same answer.

### Route ordering, and what each route can prove

The Terminal bridge now probes `TerminalBackend` first and keeps the GIO
desktop entry as the fallback. That is not a preference between terminals, it is
the only order in which the stronger claim can be made: `TerminalBackend`
resolves a real binary and calls `QProcess::startDetached(..., &pid)`, so it has
a pid to watch; GIO reports an accepted request and has no pid at all. The probe
still passes an absolute program path, an empty argument list, no shell, exactly
one `startDetached`, and keeps `CANOPY_TERMINAL_LAUNCH_FAILED` /
`CANOPY_TERMINAL_UNAVAILABLE` ahead of any success marker. The ordering is
pinned by a source-contract test (`test_the_observable_probe_wins_before_the_gio_handoff`)
and by the two compiled fixtures below.

### What this does **not** prove

A live pid is not a window. A process that is alive and windowless — a terminal
that failed to connect to the display and is still retrying, a launcher that
forked a helper — is reported as `launched` by every datum this change adds.
Until the window observer from #1115 lands, "alive after 350 ms" is the
strongest claim this tree can make, and it is never described as a window
anywhere in the code, the card or the token. No window, focus, visual, screen
reader or performance claim is made here; those are `NOT_RUN`.

### Source pins at this head

`SystemAppLauncher.cpp` and `SystemAppLauncher.h` changed, so the digests quoted
above are historical. Current values, sha256 over the committed bytes:

- `SystemAppLauncher.cpp` `c290184d868ef11dd1032ddd1e31f2393f2b5b3ed6ed03ee9febc8b76b937bfe`
- `SystemAppLauncher.h` `1fce0fcb0832f566dacb2a633815f407badebceeb6c2eb3eb2ea9f8ba5a7c034`

`tools/qa/fake_gio_launch_fixture/expected-source-sha256.txt` and
`tools/qa/fake_gio_evidence_gate.py` carry these values. `run_fixture.sh` also
exports `LaunchOutcome.h` when the TIP provides it, and fails closed on a TIP
whose launcher includes it without providing it.

### Fixtures for the two outcomes

- `--self-test-terminal-dock-exit`: a throwaway `konsole` on an isolated PATH
  that does no work and exits. The click must log
  `refused:launch_unverified`, name Terminal on the dock card and never log
  `launched`. This is the guest defect as a compiled case.
- `--self-test-terminal-dock-survive`: the same script delayed past the window.
  The click must log `launched` with `CANOPY_TERMINAL_LAUNCH_OBSERVED` and show
  no card.
- `canopy-terminal-backend-test` (QTest, offline) asserts the same split at the
  backend level, plus the zombie rule, the bounded window and the impossible-pid
  guards.

Both fixtures drive the real tile signal and read the real activation line; the
only variable is whether the child is still there when the window closes.
