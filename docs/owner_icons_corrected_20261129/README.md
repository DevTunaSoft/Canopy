# Corrected owner-icon visual evidence (2026-11-29)

**Status: `AWAITING_OWNER_FINAL_VISUAL_ACCEPTANCE`.** This directory publishes real compiled-runtime capture evidence only. It makes no visual-approval claim and contains no source, QML, dock, wallpaper or approved-icon edit.

## Provenance

| Link | Value |
| --- | --- |
| Owner ZIP | `C:/Users/X1/Downloads/Canopy_Tux_Transparent_Icons.zip` — SHA-256 `d84916fbe66f05821167c73b3fa5bde1a039547fb6f5d7969c666b1f2457415d` |
| Eight SHA-locked masters | source manifest SHA-256 `98890a2e13dd2b8a349effd93118f5d3e67a839a38c3d2a7766b88ca54d4642b` (copy: `manifests/owner_icons_master_manifest.json`) |
| Corrected preview derivatives | PR #778 head `effe9e822e27c14581a9fe34494a3ff6aeea35e3`; manifest `prototype/classic/assets/owner_icons_corrected_20261129/manifest.json` SHA-256 `c6059813cd182a36cc1498ab302c1b51654f0b1b689938582e5beedc13c88396` (copy: `manifests/owner_icons_corrected_manifest.json`) |
| Base / branch point | `integration/canopy-plasma6-20261127` @ `3980d279bc8225fb310b28c18b8a50dbb6acfbe0` (verified live at generation) |
| Compiled binary | `final_build/canopy-classic-spike` SHA-256 `beda2d4bf3b4878c0148f98c006b9c6a5d60d028d162fa569d9a2f27b56d4af1` |

Every derivative transform is `{"kind":"copy","dx":0,"dy":0,"alpha_cleanup":false}`; derivative bytes equal master bytes, so master SHA-256 == derivative SHA-256 for all eight icons:

| Icon | Master SHA-256 | Derivative SHA-256 |
| --- | --- | --- |
| Browser | `a6fc7c60e418cd4b7ea2c9d96141c2ebbc0e237f14d69550327d6735fd3dd6e9` | `a6fc7c60e418cd4b7ea2c9d96141c2ebbc0e237f14d69550327d6735fd3dd6e9` |
| Mail | `5e7cff302bc2ff1f0ada410f7b74db7e9ebb8e76894c28ed1257c5752531d08a` | `5e7cff302bc2ff1f0ada410f7b74db7e9ebb8e76894c28ed1257c5752531d08a` |
| Files | `cb3282b4b246f720b0125fab0432135560acb9084ec5b1c3588dc1766713a31f` | `cb3282b4b246f720b0125fab0432135560acb9084ec5b1c3588dc1766713a31f` |
| Calendar | `093af486630b972395a47b4b1732c89a5fb9f1badf984f1c3d8e8b9e6e8bf267` | `093af486630b972395a47b4b1732c89a5fb9f1badf984f1c3d8e8b9e6e8bf267` |
| Photos | `2dde5b6084d17efb85efe97bf1d55d9b70b9ff3c62f89defee2bbbe4461a6df2` | `2dde5b6084d17efb85efe97bf1d55d9b70b9ff3c62f89defee2bbbe4461a6df2` |
| Music | `be3dfeffaf0d51f8f72a005963b1f940a7cea8b996319ab66eff5dd23eb9eb62` | `be3dfeffaf0d51f8f72a005963b1f940a7cea8b996319ab66eff5dd23eb9eb62` |
| Terminal | `e9cc4b2787c1200e16f71e2058a21a9308e84dcebadd451bdb933d05e1b126cc` | `e9cc4b2787c1200e16f71e2058a21a9308e84dcebadd451bdb933d05e1b126cc` |
| Settings | `9b790a50a4c04eb7d579c4b9fe54e0d9b2d0d3fd0b45d58b1fa5bf256dd971d9` | `9b790a50a4c04eb7d579c4b9fe54e0d9b2d0d3fd0b45d58b1fa5bf256dd971d9` |

## Real capture method

Captured on the live X11 desktop of VM `Canopy-Test-Plasma6` (`DISPLAY=:0`, `XDG_SESSION_TYPE=x11`, KWin, framebuffer held at 1920x1080). The window was resized with `xdotool windowsize --sync`; only the 1920x1080 case additionally used `wmctrl -i -r <win> -b add,fullscreen` because KWin clamps ordinary client windows to a 1920x998 work area. Screenshots are `scrot -u -o` of the real live window; dock crops are native-pixel `PIL.Image.crop` of a fixed 560x120 centered dock region with no scaling or interpolation. **No `xrandr --fb` was used at any point** and the X framebuffer was never resized.

The guest evidence root was `/home/canopy/canopy_visual_correction_20261129_agent142/evidence/`; the files here are exact byte copies of that sealed bundle, published under this PR-independent docs path.

## Exact reproduction commands

Guest (exact head, source root as working directory):

```sh
git -C repo checkout --detach effe9e822e27c14581a9fe34494a3ff6aeea35e3
cmake -S repo/prototype/classic -B final_build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build final_build --parallel 2
export DISPLAY=:0 XDG_RUNTIME_DIR=/run/user/1000 XDG_SESSION_TYPE=x11 XDG_CURRENT_DESKTOP=KDE QT_FORCE_STDERR_LOGGING=1
cd <guest-root>
nohup ./final_build/canopy-classic-spike \
  --approved-art-dir repo/prototype/classic/assets/approved \
  --landscape-wallpaper repo/prototype/classic/assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png \
  --owner-icons-preview repo/prototype/classic/assets/owner_icons_corrected_20261129 \
  > evidence/runtime.log 2>&1 &
WID="$(xdotool search --pid $! | head -1)"
# 1920x1080: add fullscreen, then resize; smaller sizes: remove fullscreen and resize
wmctrl -i -r "$WID" -b add,fullscreen
xdotool windowsize --sync "$WID" 1920 1080
scrot -u -o evidence/screenshots/canopy_owner_icons_1920x1080.png
wmctrl -i -r "$WID" -b remove,fullscreen
xdotool windowsize --sync "$WID" 1200 750
scrot -u -o evidence/screenshots/canopy_owner_icons_1200x750.png
xdotool windowsize --sync "$WID" 760 500
scrot -u -o evidence/screenshots/canopy_owner_icons_760x500.png
# each dock crop: PIL.Image.open(shot).crop(((w-560)//2, h-124, (w-560)//2+560, h-4))
```

Host integrity check, from this directory:

```sh
sha256sum -c --strict SHA256SUMS.txt
```

## Result per size

| Size | Screenshot SHA-256 | Dock crop SHA-256 | Dimensions | Crop scale | Result |
| --- | --- | --- | --- | --- | --- |
| 1920x1080 | `c34114dc2501a4a900331767c99f10d1b71db1c30d494cf52422b696ff8e0a04` | `0b17cff9dbc02269f38047f1d9889459cb2388ce26d5363a488b193a901e04ca` | 1920x1080 / 560x120 | native, 1:1 | **PASS** (capture integrity) |
| 1200x750 | `a3d4f83386f2ede5325c68325f5c8c58127c59094b8b63576d9c0a58574166e4` | `4f1fdf5123b3e86cafce724e7ce92b2cb8502972847582926983f6f57d38d789` | 1200x750 / 560x120 | native, 1:1 | **PASS** (capture integrity) |
| 760x500 | `8eda6b6e4389873c406b160afbf2a25e3c5f96b6b16de5ecbc8425aff6b4012c` | `ff784b094a1c6108ea6498c07fdf525bc59290531bd1706791eeb1d8e3351646` | 760x500 / 560x120 | native, 1:1 | **PASS** (capture integrity) |

FAIL: none. `logs/verification.json` records `all_pass=true`, `fail_count=0`, `fail_lines=[]`, each required runtime marker exactly once, and `visual_acceptance_claim=false`. Three non-fatal Qt QML signal-handler deprecation warnings appear in `logs/runtime.log`; they are not capture failures. `logs/seal_check.txt` is the original guest 24/24 `sha256sum -c --strict` result (`SHA256SUMS_CHECK_RC=0`); `SHA256SUMS.txt` in this directory is the independently recomputed manifest for the files published here.

PASS here means screenshot/crop dimensions, same-scale crop, marker presence and zero failure lines — **not** owner visual approval. Final visual acceptance remains owner-gated: `AWAITING_OWNER_FINAL_VISUAL_ACCEPTANCE`.
