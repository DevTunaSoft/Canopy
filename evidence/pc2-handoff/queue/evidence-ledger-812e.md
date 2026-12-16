# CDX Classic PC 2 — non-sensitive evidence ledger (final campaign)

Repository: DevTunaSoft/Canopy
Branch: integration/canopy-plasma6-20261127
Exact campaign pin: 812e720f0a1d3b655b3d090b4ba962a9e6589f6c
Campaign tree: git rev-parse HEAD^{tree} at pin (recorded in guest SOURCE_ID.json)

## Native build
- cmake -S prototype/classic -B <evidence>/build -G Ninja -DCMAKE_BUILD_TYPE=Release -Wno-author
- cmake --build <evidence>/build --parallel 2 — PASS, 157 s
- Binary: canopy-classic-spike
- SHA-256: 35a7662e4fdad4167356b88d6e4ab4252cc111c212fbe974271cda8ec6f1954e
- Size: 10277728 bytes
- Guest evidence: /home/cdxbuild/cdx-evidence/campaign-812e720f/

## Gates at the exact pin
- Rust cargo test: PASS (122 tests, 0 failed)
- Qt compiled tests: 10/11 PASS; canopy-terminal-backend-test FAIL (Ubuntu 26.04 coreutils multicall /bin/sleep; issue #1384)
- Foundation gate: RED — issues #1382 (battery candidate bound), #1383 (47 sharded tests unexecuted), plus 4 Python 3.14 zipfile failures
- No test was weakened; NOT_RUN steps remain NOT_RUN in the manifest

## Compiled screenshots (real X11 Plasma 6 session, validated by tools/check_screenshot.py)
- 1920x1080: SHA-256 a31023497748ab2ba49fe8e3a5eddcf4ccab109a0914bb3e064fd1b78d7f7eb7 — pixels 2073600
- 1200x750: SHA-256 220e9348495cf6bf1b6cd7405eb5570f684cb6f109676f6eb811b0d0a37d3ecd — pixels 900000
- 760x500: SHA-256 b6c9f15940db16c2cdeaea2516b8a7fda552027f2c0c44590e8c372002cebd23 — pixels 380000
- 760x500 layout clipping: issue #1386

## Resource samples (fail-closed; guest /home/cdxbuild/cdx-evidence/qa259b941-r2/)
- Plasma shell PSS mean: 344864 KiB (kwin_x11 114622 + plasmashell 230242)
- CDX PSS mean: 118888 KiB; CDX peak RSS analogue: 225620 KiB
- NOT_MEASURED: wakeups, host/VM-layer attribution, stock-before-install delta, startup/launch latency

## Installable package
- tools/native/build_baseline.py --source <clean exact-pin checkout> --source-sha 812e720f... --tree-sha <tree> --binary <compiled ELF>
- Archive: org.kde.plasma.canopyclassic-0.1.0-dev-baseline.tar.gz
- SHA-256: 4704f5aa9b03f61702c26ab71bd1a87131b16424755dc452fd68ed574e10db6b
- Size: 7787945 bytes; byte-identical rebuild PASS; --verify PASS (22 members)
- Clean user-scope kpackagetool6 install PASS; compiled binary launched with live X11 window; uninstall PASS; Plasma config restored byte-for-byte
- Package verify.sh non-root defect: issue #1387

## Evidence handling
No private keys, passwords, tokens or personal data are included here. Owner visual approval, release publication and main promotion are not claimed.
