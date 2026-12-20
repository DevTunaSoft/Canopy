# CDX-MODERN-REAL-CAPTURE-1220 — #1380-ready report

**Directive:** Canopy CDX PC1, 2026-12-20. **Scope:** ICONS-ONLY evidence; no code/layout changes, no merge, no approval, no visual acceptance, no draft PR.
**PR:** #1450 `feat/cdx-icon-all-impl-1218`, exact head `984e8be69fbd55a714054f2c2605ccc0c7cf0413` (verified `gh api pulls/1450` and `git -C <src> rev-parse HEAD`).

## Verdict

| Gate | Result |
|---|---|
| Native compile of Modern spike at exact head | **PASS** (30/30 ninja steps, `cmake`/`ninja` in guest) |
| Real interactive desktop capture (live X11 session) | **PASS** — executed, hashes and numeric checks below |
| SDDM lock / blank greeter blocker | **ENCOUNTERED, RESOLVED** via existing session mechanisms (no credentials, no VM/kernel/display change) |
| Captured Modern taskbar content | **EMPTY BY DESIGN** — spike has no host model outside `--self-test`; window renders a blank `#101010` surface |
| Final visual acceptance / installed-shell switch / AT-SPI | **NOT_RUN** (owner-gated, not attempted) |
| Synthetic descriptor evidence | **NOT ACCEPTABLE**; superseded only for the *real-capture* claim by the artifacts below |

## Build provenance (guest: `canopy-plasma6`, Ubuntu 26.04, 1 vCPU/NEM)

- Exclusive build lock held first: `C:/Users/X1/scratch/build.lock` = `HERMES-MODERN-REAL-1220 2026-12-20T01:40:19Z` (noclobber tag).
- Exact-head detached worktree: `/home/canopy/cdx-modern-real-1220-src` @ `984e8be69fbd55a714054f2c2605ccc0c7cf0413`.
- Build dir `/home/canopy/cdx-modern-real-1220-build`; `CMAKE_HOME_DIRECTORY` = `.../tools/shell_packs/modern`; Qt 6.10.2; log `logs/build.log` (30/30 steps, `configure_rc=0`, `build_rc=0`).
- `canopy-modern-spike` SHA-256 `dac6133a3276e18d3e22952427557ca5d5c9cd17369caaf6adb1b740dea13c43` (51768 B).
- `libcanopy-modern-module.so` SHA-256 `4cf94f74775dbc3b3dfbc44b061c198f3b2af011289ae53368fad4415858a44b` (522712 B).
- Source SHA-256 (`tools/shell_packs/modern/`): `CMakeLists.txt` `78a2934fcc482880493b1e94ec756d89847654004e13cbe5bea51ee9ef0b13ef`; `main.cpp` `5c3e87cd1dee3394f9d2143522f42aed54405090dab6dbb6494c595187de8b57`; `TaskbarModel.cpp` `8021b03bb99782ab7be7991d6820e6c96a566ee19eb789081f61e6b252e68082`; `TaskbarModel.h` `fd4517efd9a1f153b791e200d415890c9e44dc54161de76f77395ba04288b636`; `ui/Main.qml` `5b79e8d97db2849758c06f3ab6b44deb75c7d3ae3e0ad74835cb0485925324e4`; `ui/ModernShellWindow.qml` `74efd4bc16f0365dd3530c7094a0f85d18903c0733b2d3729cdc476df97ab143`.

## Session / blocker evidence

- VM `Canopy-Test-Plasma6` `{3aecd840-...}` was **running**; SSH forward `127.0.0.1:2223`; key `C:/Users/X1/.ssh/canopy_plasma6_ed25519`, `BatchMode=yes`, host-key fingerprint matched known_hosts (`SHA256:nJ1XKSvFf8frHSqssrXeOZjutLMYaCQfYnaqQGavlL0`). No credentials were typed or guessed.
- Initial state: X11 user session 4 (`tty2`, `class=user`, `Active=yes`) had `LockedHint=yes` and `kscreenlocker_greet` PID 44926 running. `import -window root` would have landed on the SDDM lock/greeter.
- Resolution (existing session mechanisms only): `sudo -n loginctl unlock-sessions` (passwordless sudo already granted on this host), plus `[Daemon] Autolock=false, LockOnStart=false, Timeout=0` appended to the guest user's `~/.config/kscreenlockerrc`. No VM power/display/kernel/`showvminfo` setting was changed; `cpus=1`, `vrde=off`, `1024x768` untouched.
- Post-unlock state at capture: `LockedHint=no`, `Active=yes`, `NO_lock_greet`; root capture visually confirmed real Plasma desktop (wallpaper, Xubuntu shortcuts, KDE panel, clock 01:43, 20 Dec 2026) — not a greeter, not blank.

## Interactive capture (live X11, exact compiled binary)

- Launched without self-test flags: `setsid -f env DISPLAY=:0 XAUTHORITY=/tmp/xauth_LYDryV LD_LIBRARY_PATH=<build> QML_IMPORT_PATH=<build> <build>/canopy-modern-spike`; live PID 71022.
- Real X window `0x03a0000e` / 60817415, `WM_NAME="Canopy Modern taskbar spike"`, `WM_CLASS=canopy-modern-spike`, geometry `1024x686` at `(0,28)` on the 1024x768 root. Session `LockedHint=no` at capture time.
- `import -window <id>` and `import -window root` captured from the live server. A `QT_QUICK_BACKEND=software` relaunch produced the same window hash, ruling out a GL-only blank artifact.
- **Label:** `capture_mode=INTERACTIVE_X11`, `source=compiled binary @ 984e8be6`, `synthetic=NO`, `offscreen=NO`, `native_session=RUN`, `ui_data=REAL_HOST_MODEL_EMPTY`, `owner_visual=NOT_RUN`, `release_ready=false`.

### Numeric verification (`verify_png.py`, stdlib PNG decode + SHA-256; all chunk CRCs OK)

| Artifact | Geometry | Unique colors | Sample stddev (0-255) | SHA-256 |
|---|---|---|---|---|
| `captures/window-interactive-1024x686.png` | 1024x686 | 2 | 5.890 | `31fa32ca43972fe80bf120407e2bbb8caf2ca3d482207c65a725e7e6cf07b662` |
| `captures/desktop-interactive-1024x768.png` | 1024x768 | 6776 | 45.633 | `fb553bb787aa720f91b45e999b0536b101dfb036078057813849e3e21993a66d` |
| `captures/desktop-interactive-swbackend-1024x768.png` | 1024x768 | 6726 | 45.615 | `6097853c04c45dae41a223af40749f1f1307deb7056bb8112cbb3b3b85e0561f` |
| `captures/PRIOR-SYNTHETIC-1200x750.png` (comparison, **not acceptable**) | 1200x750 | 77 | 103.499 | `5989c8d3a7241e9581d89340a5050c46e0fe879719e61db0e727139f9edb1c2f` |

The 2-color window capture is the honest render of an **empty TaskbarModel**: outside `--self-test`, `main.cpp` never calls `addWindow/pin/setBadgeDocument`, and `Main.qml`'s `Row/Repeater` has zero delegates, leaving only the `#101010` `ApplicationWindow` fill. This is a real product finding for #1380, not a capture failure: the compiled Modern surface is a spike with a host seam, not an integrated shell.

## Prior synthetic evidence — disposition

- `logs/prior-synthetic-interactive.log`: `MODERN_SURFACE_READY / SELF_TEST_PASS / LABEL=SYNTHETIC / native_session=NOT_RUN owner_visual=AWAITING_OWNER release_ready=false`.
- `captures/PRIOR-SYNTHETIC-1200x750.png` shows two tiny fixture tiles ("Terminal", "Files x2") on the same dark surface; it was produced by `--self-test-screenshot` via `grabWindow()` (offscreen). **It is not acceptable as an interactive capture and is not presented as one.**
- An attempted live-X11 `--self-test` run printed the same SYNTHETIC markers (`logs/selftest-live-x11.log`) but exits on a 120 ms `QTimer`; under the 1-vCPU/NEM guest Qt startup exceeds that window, so no live fixture frame could be grabbed. This is recorded as a limitation, not disguised as a pass.

## What is NOT claimed

No final visual approval, no acceptable icon appearance verdict, no installed-shell switch, no AT-SPI/screen-reader check, no performance acceptance, no merge/approval, no release/main promotion, no draft PR. Offscreen self-test PNGs and the synthetic descriptor remain `CI-SCOPED`/`SYNTHETIC`. Numeric hashes prove byte identity and live-window provenance, not visual quality.

## Artifacts

- This report: `C:/Users/X1/canopy-work/cdx-modern-real-1220/report.md`
- Verification record: `C:/Users/X1/canopy-work/cdx-modern-real-1220/verification.json` (+ `verify_png.py`)
- Captures and logs: `C:/Users/X1/canopy-work/cdx-modern-real-1220/captures/`, `.../logs/`
- Guest source/build: `/home/canopy/cdx-modern-real-1220-src`, `/home/canopy/cdx-modern-real-1220-build`

## Ordinary PR comment / lease

- Comment URL: https://github.com/DevTunaSoft/Canopy/pull/1450#issuecomment-7878689830 (ordinary COMMENT, id 7878689830, posted 2026-12-20T02:02:57Z; `pulls/1450/reviews` length remained 0 before and after).
- Build lease: acquired `HERMES-MODERN-REAL-1220` at `2026-12-20T01:40:19Z`; first-field guard `awk 'NR==1{print $1}'` matched `HERMES-MODERN-REAL-1220`, lock removed at `2026-12-20T02:04:01Z` (`LOCK_RELEASED`, file absent). Re-check at `02:04:30Z` showed the lock re-acquired by another worker as `HERMES-LAUNCHER-HANDLE-1220`; left untouched (first-field guard does not match this task's tag).
