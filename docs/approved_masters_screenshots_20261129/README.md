# Approved-master desktop captures (2026-11-29)

**Status: `AWAITING_OWNER_FINAL_VISUAL_ACCEPTANCE`.** This is capture evidence only. No
merge, approval, force-push, asset redesign, wallpaper/dock change, global config change,
other-project work or owner acceptance is claimed. PR #781 is an unmerged draft whose
`--owner-icons-preview` pointed at #778's corrected derivative pack; agent191 proved that
pack byte-identical to unapproved #632 assets. **Its links are not used here as
owner-approved evidence and are not reproduced as acceptance proof.**

## Exact source identity (source-level SHA verification)

- Compile/capture pin: `f1186683a0bc35d12870fcf87555841ec031e96b` (live integration tip
  `integration/canopy-plasma6-20261127` at capture/finalize).
- Approved manifest git blob: `b120dc891a614ddbc5ef863514424112c02efee6`.
- Manifest file SHA-256: `5aa040ddbfeddbd38dcbd1808710676982efbc4146987c42e93eaa57ad0d4737`.
- Only `prototype/classic/assets/approved/` was supplied as `--approved-art-dir`.
  No `--owner-icons-preview` flag was passed; no #632 / #778-derived pack was on the
  approved path. The compiled build directory contained no `production-icons` pack, so
  the runtime logged `FIVE_PRODUCTION_PACK_FALLBACK: exact original-derived Qt renderer`
  (in-memory rendering from the approved masters, not substituted artwork).

| Icon | Approved master | SHA-256 |
| --- | --- | --- |
| Browser | `icons/Browser_Option_3.png` | `28283672dec0621172f3cf793dc6f00174fdce944d986ff144a1d2d1a881469a` |
| Mail | `icons/Mail_Option_5.png` | `7baad00f0ddd507b1def24dc067e949e32991e3db06d246bf3a61ec9eaf98b79` |
| Files | `icons/Files_Option_2.png` | `aa659307d1a5273fdaa61a9df6f8f70546882d6e89b1380b23ff0f9eb59bf57b` |
| Calendar | `icons/Calendar_Option_3.png` | `c99c3356a178f8d0a28c809fada712c8df571c12db8d0f3472521f732fa559b2` |
| Photos | `icons/Photos_Option_2.png` | `8ed643b8f67e676ae1ffddfd997cc1156fbc859acfd1e9c935c2b9085e11fc5f` |
| Music | `icons/Music_Option_3.png` | `57ca966467597ad0ea8485b51701d8856b2584dd3b28bd194010ffeed149c43f` |
| Terminal | `icons/Terminal_Option_4.png` | `40473e715b42037d2619c87e37fa1757419b6a1cdf99cb9ce5236d6bbfd929a5` |
| Settings | `icons/Settings_Option_8.png` | `7ee4434d0acf34c676a3d3d908ee363b2553228debd5f7157b3693f7faee6a79` |

Wallpaper for the landscape run: the approved
`wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png`, SHA-256
`8c6cab50a0977fc129c0d2a20523d9361646f36da66f2f3f2b2436a0d9001381`.
All nine file hashes were verified on the host from git and again in the guest before
launch (`evidence/approved_source_sha256.txt`: 9/9 PASS).

## Compile and in-runtime proof

- Source tarball SHA-256: `47940161a0de0560217abb12474c32b1f17a1479e1aa40bb2e290d7a8097dc2c`
  (host and guest agree).
- Native Linux (Ubuntu 26.04 guest) CMake/Ninja Release build at the exact pin;
  `evidence/build.log` ends with the 53/53 link step.
- Binary SHA-256: `c6e59e4a8c159eb3bfbe5553ff7c1641c475334ceb371c0074dcee3ba8e500ed`.
- `evidence/runtime.log` contains exactly one `CANOPY_APPROVED_ART_VERIFIED: eight exact
  PNG icons; landscape wallpaper separately checked`, one `CANOPY_ROUNDED_DOCK_VERIFIED`,
  one `CANOPY_LANDSCAPE_WALLPAPER_VERIFIED`, zero `CANOPY_OWNER_ICONS_VERIFIED`, and zero
  `_FAIL:` / `SELF_TEST_FAIL` lines. This is the in-runtime proof that the approved pack,
  not the preview pack, was loaded.

## Real captures

X11 desktop `DISPLAY=:0`, KWin, framebuffer held at 1920x1080. `xdotool windowsize --sync`
for all sizes; `wmctrl` fullscreen only for 1920x1080 because KWin clamps ordinary windows
to 1920x998. **No `xrandr --fb`**. `scrot -u -o` produced the images; dock crops are
native-pixel 560x120 crops with no scaling.

| Size | Screenshot (SHA-256) | Dock crop (SHA-256) |
| --- | --- | --- |
| 1920x1080 | [screenshots/canopy_approved_masters_1920x1080.png](evidence/screenshots/canopy_approved_masters_1920x1080.png) `be675a915073c428ef6cbd69720c93200d0bcd5bf9d3b7dc3fff9df17e2029ef` | [dock_zoom_1920x1080.png](evidence/dock_crops/dock_zoom_1920x1080.png) `7103b102fa58e5a5a7a77bd44e232c42c435f1a23bb16c6733128b6207efdb4c` |
| 1200x750 | [screenshots/canopy_approved_masters_1200x750.png](evidence/screenshots/canopy_approved_masters_1200x750.png) `668478b67f1e9f89a0afbcce6ba53b0ccbfa93bf53bf86d0f27b0bed2d25058f` | [dock_zoom_1200x750.png](evidence/dock_crops/dock_zoom_1200x750.png) `229ad359828bab01da3187892eff9ce769eed4937d6eb4cfd95d6925611d8596` |
| 760x500 | [screenshots/canopy_approved_masters_760x500.png](evidence/screenshots/canopy_approved_masters_760x500.png) `7133649acd3986e70fc0e5a0ec22c737f249b6a4b1fde9102a3eb1198805a46f` | [dock_zoom_760x500.png](evidence/dock_crops/dock_zoom_760x500.png) `3ea480148aabe37372d13826ed2d7da235f56da015f7430d41b4038f03ec08ed` |

Screenshots were inspected only for functional chrome presence (top bar, Files window,
eight rendered dock tiles, wallpaper) and correct dimensions. Visual design judgment and
final acceptance stay with the owner.

## Verification and honesty notes

- `evidence/verification.json`: `all_pass=true`, `fail_count=0`, `source_sha_pass=true`,
  `visual_acceptance_claim=false`, all three screenshot dimensions and crop scales PASS.
- `SHA256SUMS.txt` (in-repo evidence subset): **16/16 OK, rc=0** with `sha256sum -c --strict`,
  log at `in_repo_sha256_verify.log`.
- `SHA256SUMS_GUEST_FULL.txt` is the guest seal (27 lines including binary and source
  assets). The full seal was copied to a host staging dir with binary and approved assets
  and verified: **27/27 OK, rc=0**, log at `host_sha256_verify.log`.
- Historical, not erased: the first verification writer crashed with
  `NameError: name 'sys' is not defined` after captures were frozen; the standalone
  finalizer rebuilt `verification.json` from those bytes only, with no recapture. An
  initial seal attempt contained two bare-path lines and a self-hashed verify log; both
  were corrected by regenerating from the frozen evidence bytes (no evidence changed).
- VM lease: `vm_lease_agent200_approved_screenshots.json` with O_EXCL acquire,
  append-only heartbeat and explicit RELEASED after the guest was left clean.
- Full `python -m unittest discover -s tests` at this worktree hit the 600 s foreground
  timeout under three sibling full-suite runs on the same host; it is `NOT_TERMINAL`,
  not a pass. Local foundation checks passed (`check_foundation.py`, protected-asset
  guard verify + selftest), targeted approved-art tests 38/38 OK and fault-injection
  regressions 21/21 OK. CI check state must be queried live; no queued check is called green.

## Resource impact

- **NOT_RUN**: PSS/CPU sampling, GPU-inclusive measurement, screen-reader/AT-SPI behavior.
  No resource claim is made. **SYNTHETIC**: none. No production code was changed; this PR
  adds evidence documents and PNGs only, so it does not trade stability, security,
  accessibility or approved visuals for a performance gain.
