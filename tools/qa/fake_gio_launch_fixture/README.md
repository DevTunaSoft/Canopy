# Fake-GIO SystemAppLauncher fixture (synthetic QA tool)

Additive CI tooling under `tools/qa/`. It compiles the **unmodified**
`prototype/classic/SystemAppLauncher.{h,cpp}` from a git object against a
deterministic fake GIO static library and asserts exact desktop-ID mapping, the
capability fallback order and refusal behaviour. No GLib/GIO dev package, desktop database, X server, real
application process, production source, QML, asset or visual change is involved.

The fixture is **file-backed**. Each case writes the `.desktop` entry it
describes into a throwaway XDG data home, and the shim reads that file: its
`g_desktop_app_info_new()` returns NULL for `Hidden=true` exactly as GLib does,
and its `g_app_info_should_show()` applies the `NoDisplay` / `OnlyShowIn` /
`NotShowIn` rule instead of returning TRUE. A case therefore cannot pass by
agreeing with a CSV that has no `Hidden` key.

The separate workflow `.github/workflows/classic-launch-fixture.yml` runs this
on `ubuntu-24.04` with `build-essential cmake ninja-build qt6-base-dev`. It
never touches `classic-qt.yml` or the active icon-gate fix.

## Which table the fixture measures

`SystemAppLauncher::candidatesFor()` has two possible sources: the `QHash`
literal inside `SystemAppLauncher.cpp`, and `rust/canopy-launch` read through
`canopy_launch_candidates()` when the build defines `CANOPY_RUST_LAUNCH`. The
fixture's subject is the **launcher's behaviour**, not the file that declares
the table, so `run_fixture.sh` takes `LAUNCHER_TABLE`:

| Value | Launcher under test | Extra input |
| --- | --- | --- |
| `cpp` | compiles its own literal | none — the historical shape |
| `rust` | compiled with `CANOPY_RUST_LAUNCH=1` | builds `rust/canopy-launch-capi`, links the staticlib |
| `auto` (default) | picked from the exported bytes | an id literal in `SystemAppLauncher.cpp` means `cpp` |

All three run the same twelve cases. `auto` is what keeps this fixture green
across the commit that deletes the C++ literal: after it, the exported launcher
names no desktop id, so the script selects `rust` and measures the table that
survived. Until then both modes must pass with identical `CASE_PASS` detail
lines, which is the measurement that the deletion cannot move behaviour.
`rust` needs `cargo` on `PATH` (or `CARGO=<path>`); it builds with
`--release --locked` into `$OUTPUT_DIR/rust-launch`.

`tests/test_rust_launch_table_parity.py` holds the two tables equal while both
exist. This fixture is the behavioural half: the six positive labels below are
names **both** tables accept, and the harness asserts that the launcher's own
row starts with the id it made resolvable — so the same case reads correctly
whichever table answered it.

## Files

| Path | Purpose |
| --- | --- |
| `CMakeLists.txt` | Qt6::Core + AUTOMOC build of two binaries from an exported source dir |
| `run_fixture.sh` | Export → SHA-256 verify → configure → build → run → gate |
| `expected-source-sha256.txt` | Pinned unmodified production source hashes (the launcher) |
| `expected-observation-sha256.txt` | Pinned hashes of the shared `LaunchObservation` the launcher reports from |
| `fake_gio/` | Minimal fake GIO declarations and call-logging shim |
| `harness/system_app_launcher_fixture.cpp` | 11 core cases, 5 capability cases (two argv groups, incl. present-but-hidden entry) + 1 no-GIO case |
| `../fake_gio_evidence_gate.py` | Text-level evidence gate; emits labelled JSON |
| `../../../tests/test_fake_gio_evidence_gate.py` | Deterministic gate tests |

## Case groups and their logs

The GIO binary takes a case group as its second argument and reports that
group's own count, so a group's size is stated by the run that measured it:

```text
gio_fixture <fake-gio-log-path> core         # 11 cases -> gio-fixture.log
gio_fixture <fake-gio-log-path> capability   #  5 cases -> gio-capability.log
gio_fixture_fallback <fake-gio-log-path>     #  1 case  -> gio-fallback.log
```

`core` is the eleven cases this fixture carries (six mappings, the
Browser fallback order, four GIO refusals); `capability` is the five cases
that measure the registry fallback and the dock's population answer plus the
present-but-hidden entry regression. The group
argument is required and anything else is a hard usage error: one invocation
runs one set and cannot describe it
as another. `run_fixture.sh` runs `capability` **first**, because every case
truncates the shared fake-GIO call log and the gate reads
`fake-gio-call-log.txt` back as the core group's last case
(`refusal:launch-failure-no-fallback`). `fake_gio_evidence_gate.py` reads the
two case logs separately and fails closed if either group's set, order, detail
or summary differs from its contract.

## Case contract

Positive mapping (one enabled desktop ID per case; exact call sequence checked):

| Dock label | Desktop ID |
| --- | --- |
| Browser | `firefox.desktop` |
| Terminal | `gnome-terminal.desktop` |
| Calendar | `org.gnome.Calendar.desktop` |
| Photos | `pix.desktop` |
| Mail | `thunderbird.desktop` |
| Files | `nemo.desktop` |

Plus Browser fallback order (`firefox.desktop` → `org.mozilla.firefox.desktop`)
and refusals: opt-in disabled (zero GIO calls), unknown free-form action
(`CANOPY_APP_LAUNCH_REJECTED`, zero GIO calls), no desktop entry
(`CANOPY_APP_LAUNCH_UNAVAILABLE`, zero `should_show`/`launch` calls), **a
desktop file that exists with `Hidden=true`** (refusal token `hidden`, zero
`should_show`/`launch` calls - it is present and excluded, never "not
installed"), launch failure (`CANOPY_APP_LAUNCH_FAILED`, one `launch` call, no
fallback) and a second binary compiled without `CANOPY_HAVE_GIO` where all seven
probed labels return false from both `canLaunch` and `launch`.

Each positive case's exact call log is `new`, `should_show`, `new`,
`should_show`, `executable`, `id`, `launch`. The two reads are how the real
launcher resolves the process name it watches before it launches anything; this
shim starts no process, so an accepted request can never be observed and is
reported as unverified rather than as a start.

Capability fallback (Calendar, the `capability` group):

| Case | Scripted registry | Expected |
| --- | --- | --- |
| `capability:fixed-ids-win` | GNOME entry installed, KDE entry also registered | the GNOME id launches; zero `default_for_type`/`all_for_type` queries |
| `capability:resolves-the-image-calendar` | only `org.kde.korganizer.desktop`, `Categories=Office;Calendar;` | that id launches after the table is probed, and `capabilityAppForToken("korganizer")` answers `Calendar` |
| `refusal:capability-rejects-a-mail-client` | only Thunderbird, default for `text/calendar`, `Categories=Network;Email;` | refuses, zero `launch` calls: a mail client is not a calendar |
| `capability:tile-offered` | session calendar, then mail-client only, then launcher disabled | offered only with the calendar and when disabled; never for the mail client alone |

The registry answers are scripted per case (`fake_gio_configure_type()`), and
the call log names every query, so a case proves both that the lookup happened
and that it did not happen where an approved id answered.

## Evidence labels

- `SYNTHETIC`: real Qt6 Core objects and the real production C++ are compiled,
  but GIO is a logging shim; no process is launched.
- `NOT_TARGET_RUNTIME`: no KDE Plasma 6/KWin guest, real desktop session, real GIO desktop
  database or application launch is exercised here.
- `NOT_RUN`: real-GIO launch, KDE Plasma 6/KWin acceptance, visual approval and
  screen-reader behaviour. See `classic-qt.yml` for the separate real-GIO
  XDG fixtures; neither gate substitutes for KDE Plasma 6/KWin acceptance.

## Pin mode and SafeUriOpen

`PIN_MODE=enforce` (default) stops at STAGE 1 when the exported
`SystemAppLauncher.{h,cpp}` differ from `expected-source-sha256.txt`, or the
`LaunchObservation.{h,cpp}` they include differ from
`expected-observation-sha256.txt`. That pin
is owner-gated: a mismatch is an owner decision and the runner does not edit
the pin file. `PIN_MODE=report` keeps compiling and running for diagnostic
evidence, then exits 1 with `GIO_LAUNCH_FIXTURE_FAIL`. The verdict is FAIL in
both modes until the owner decides.

`SafeUriOpen.{h,cpp}` are exported and compiled with the launcher when the TIP
provides them, so the production `launchUri()` path links. The integration base
(`49dfe91`) predates the gate and builds without them. They are hashed to
`source-sha256-safeuri.txt` (or recorded as absent) and are not pinned. The
harness does not exercise `launchUri()`: it is linked, not run.

## Local invocation (off-host)

```bash
REPO=<repo> TIP=HEAD OUTPUT_DIR=<scratch-out> \
  bash tools/qa/fake_gio_launch_fixture/run_fixture.sh
python3 tools/qa/fake_gio_evidence_gate.py \
  --log-dir "$OUTPUT_DIR" --output <scratch-out>/evidence.json
```
