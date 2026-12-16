## CDX / Canopy Classic — dedicated build, QA and beta status (PC 2)

**Final campaign pin:** `812e720f0a1d3b655b3d090b4ba962a9e6589f6c` — current tip of `integration/canopy-plasma6-20261127`, re-verified by `git ls-remote`. The branch advanced twice during provisioning; campaigns at `6cd4f264…` and `259b941…` are preserved as superseded evidence. The last advance included a product change (`prototype/classic/main.cpp`), so the whole campaign was re-run at `812e720f…`.

### Infrastructure — READY
- VirtualBox 7.2.22 VM `cdx-plasma6` (4 vCPU, 4 GiB RAM, 80 GiB VDI), Ubuntu 26.04.1 booting from disk, key SSH (host fingerprint pinned and matched against the guest's own key), passwordless sudo.
- Plasma 6 (`kwin_x11` 4:6.6.4, `plasma-workspace`/`plasma-desktop` 4:6.6.7), Qt 6.10.2, CMake 4.2.3, Ninja 1.13.2, GCC 15.2.0, Python 3.14.4, Rust/Cargo 1.100.1 (exact repo toolchain pin), node 22.22.1, `xdotool`, `wmctrl`, `scrot`, `kpackagetool6`.

### Native build — PASS at exact pin
- `cmake --build … --parallel 2`: PASS in 157 s. Binary SHA-256 `35a7662e4fdad4167356b88d6e4ab4252cc111c212fbe974271cda8ec6f1954e`, 10,277,728 bytes. Logs and JSON manifest: guest `/home/cdxbuild/cdx-evidence/campaign-812e720f/`.

### Gates
- Rust `cargo test`: **PASS** (all 122 tests, 0 failed).
- Qt compiled tests: 10/11 PASS; `canopy-terminal-backend-test` fails because Ubuntu 26.04's `/bin/sleep` is a coreutils multicall applet and the test's renamed fixture is rejected — [#1384](https://github.com/DevTunaSoft/Canopy/issues/1384).
- Full foundation gate: **RED**. Same reproducible defects at the final pin: [#1382](https://github.com/DevTunaSoft/Canopy/issues/1382) (battery candidate-bound assertion), [#1383](https://github.com/DevTunaSoft/Canopy/issues/1383) (47 discovered tests never executed in 4-shard run; pass on serial rerun), plus four `test_approved_art_zip` failures under Python 3.14's `zipfile`. No test was skipped or weakened, and no PASS is claimed for the gate.

### Desktop QA and screenshots — real X11 Plasma 6 session
- Window activation, minimize, maximize, restore and repeated launch/reclamation verified with `xdotool`/`wmctrl`; three launches each produced one process, zero processes after close.
- Compiled screenshots at 1920×1080 (`a3102349…`), 1200×750 (`220e9348…`) and 760×500 (`b6c9f159…`), all validated at exact pixel counts by `tools/check_screenshot.py`. The 760×500 Files window clips its second row/sidebar — [#1386](https://github.com/DevTunaSoft/Canopy/issues/1386). These are engineering artifacts only; owner visual approval was not requested or given.

### Resource measurements — recorded, fail-closed
- Plasma shell: PSS mean 344.9 MiB (kwin_x11 114.6 + plasmashell 230.2); peak RSS 607.0 MiB.
- CDX process: PSS mean 118.9 MiB, peak RSS 225.6 MiB; peak RSS is a labelled WSET analogue, not Windows WSET.
- `NOT_MEASURED`: wakeups (kernel does not export `se.nr_wakeups`), VM/host-layer attribution from inside the guest, stock-before-install delta, startup/launch latency (no timing source supplied), interval CPU target comparison. Targets in the docs are not measurements. Raw CSV/JSON under guest `/home/cdxbuild/cdx-evidence/qa259b941-r2/`.

### Installable beta package — real package, install/launch/rollback verified
- `tools/native/build_baseline.py` produced `org.kde.plasma.canopyclassic-0.1.0-dev-baseline.tar.gz`, 7,787,945 bytes, SHA-256 `4704f5aa9b03f61702c26ab71bd1a87131b16424755dc452fd68ed574e10db6b`, built from the exact-pin compiled ELF. Byte-identical rebuild and package `--verify` PASS (22 members, binary/wallpaper/icons digests exact).
- Clean user-scope `kpackagetool6` install: PASS; approved wallpaper applied; compiled binary launched with a real X11 window (ID `16777230`); `uninstall.sh`: PASS; package absent afterwards; Plasma config restored byte-for-byte.
- Package `verify.sh` fails for a non-root user because it writes `/verify_show.txt` at filesystem root — [#1387](https://github.com/DevTunaSoft/Canopy/issues/1387); all 22 payload checks themselves report OK. The package is labelled `0.1.0-dev-baseline`, not a public release.

### Genuine blockers
No authorization, credential, hardware or physical-interaction blocker. Completion criteria not fully met because the foundation gate is RED on #1382/#1383/Python-3.14 zip failures; these are with the primary development computer for correction.

### Owner-gated items
Visual approval, public release, tag/artifact publication and `main` promotion remain untouched. No source file was modified by PC 2; local checkout is clean at the pin.
