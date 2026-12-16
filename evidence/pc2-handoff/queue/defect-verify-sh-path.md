## Reproducible defect — installed package `verify.sh` writes to root-only `/verify_show.txt`

**Severity:** low/medium (breaks user-scope verification although the package contents pass).

**Pin:** `259b94127b6f6a0c5aed48f0dfc5c59450ef02f7`. Package: `org.kde.plasma.canopyclassic-0.1.0-dev-baseline.tar.gz`, SHA-256 `b595ce3d03dd58e8c893d007ec554ba91c18a53b388a84e3db7395a9e938e1a4` (built by `tools/native/build_baseline.py --binary` from the exact-pin compiled ELF `a0dac254…b537c1`).

**Environment:** Ubuntu 26.04.1 Plasma 6 guest, user `cdxbuild` (user-scope install via `kpackagetool6`).

**Reproduction:**
1. `bash install.sh <archive> <state-dir>` — PASS; applet `org.kde.plasma.canopyclassic` listed, approved wallpaper applied.
2. `bash verify.sh` as the installing (non-root) user — every file check reports `OK`, then line 13 fails: `/verify_show.txt: Permission denied`, exit 1.

**Expected:** a user-scope package's verification script writes its diagnostics inside the package/state directory (or stdout), not to a root-owned path.

**Actual:** hard-coded absolute `/verify_show.txt`; non-root verification exits 1 even though all 22 payload digests pass. Executing the same script via `sudo` avoids the write failure, which confirms the package contents are sound and the failure is the script's output path.

**Evidence:** `C:/Users/X2/CDX-ops/evidence/...` / guest `/home/cdxbuild/cdx-evidence/package-install-259b941/verify.log` and `install.log`. No test was weakened; install/launch/uninstall/rollback were separately verified PASS on this exact package.

**Suggested fix:** write the metadata dump to `${STATE:-$HOME}/verify_show.txt` or stdout; keep the script user-scope as designed.
