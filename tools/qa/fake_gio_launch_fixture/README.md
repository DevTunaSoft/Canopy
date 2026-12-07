# Fake-GIO SystemAppLauncher fixture (synthetic QA tool)

Additive CI tooling under `tools/qa/`. It compiles the **unmodified**
`prototype/classic/SystemAppLauncher.{h,cpp}` from a git object against a
deterministic fake GIO static library and asserts exact desktop-ID mapping and
refusal behaviour. No GLib/GIO dev package, desktop database, X server, real
application process, production source, QML, asset or visual change is involved.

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
| `expected-source-sha256.txt` | Pinned unmodified production source hashes |
| `fake_gio/` | Minimal fake GIO declarations and call-logging shim |
| `harness/system_app_launcher_fixture.cpp` | 11 mapping/refusal cases + 1 no-GIO case |
| `../fake_gio_evidence_gate.py` | Text-level evidence gate; emits labelled JSON |
| `../../../tests/test_fake_gio_evidence_gate.py` | Deterministic gate tests |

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
(`CANOPY_APP_LAUNCH_UNAVAILABLE`, zero `should_show`/`launch` calls), launch
failure (`CANOPY_APP_LAUNCH_FAILED`, one `launch` call, no fallback) and a
second binary compiled without `CANOPY_HAVE_GIO` where all seven probed labels
return false from both `canLaunch` and `launch`.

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
`SystemAppLauncher.{h,cpp}` differ from `expected-source-sha256.txt`. That pin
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
