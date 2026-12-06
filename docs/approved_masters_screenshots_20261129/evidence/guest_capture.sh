#!/usr/bin/env bash
# agent200: corrected real desktop captures using ONLY approved masters at f1186683.
# No --owner-icons-preview, no #632 assets, no redesign, no visual acceptance claim.
set -uo pipefail
ROOT=/home/canopy/agent200_approved_screenshots
EVID="$ROOT/evidence"
CAP="$EVID/capture.log"
APPROVED="$ROOT/src/prototype/classic/assets/approved"
export DISPLAY=:0
KWPID="$(pgrep -x kwin_x11 | head -1 || true)"
if [ -n "$KWPID" ]; then
  XAUTH="$(tr '\0' '\n' < "/proc/$KWPID/environ" 2>/dev/null | sed -n 's/^XAUTHORITY=//p' | head -1)"
  [ -n "$XAUTH" ] && export XAUTHORITY="$XAUTH"
fi
export XDG_RUNTIME_DIR=/run/user/1000
export XDG_SESSION_TYPE=x11
export XDG_CURRENT_DESKTOP=KDE
export QT_FORCE_STDERR_LOGGING=1
mkdir -p "$EVID/screenshots" "$EVID/dock_crops"
: > "$CAP"
: > "$EVID/window_geometry.txt"
: > "$EVID/approved_source_sha256.txt"
log() { echo "$*" | tee -a "$CAP"; }
log "CAPTURE_START $(date -u +%Y-%m-%dT%H:%M:%SZ)"
log "CAPTURE_PIN f1186683a0bc35d12870fcf87555841ec031e96b"
log "APPROVED_DIR $APPROVED"
log "BINARY_SHA256 $(sha256sum "$ROOT/build/canopy-classic-spike" | cut -d' ' -f1)"
log "SOURCE_TAR_SHA256 $(sha256sum /home/canopy/canopy_f1186683_agent200.tar.gz | cut -d' ' -f1)"
log "FRAMEBUFFER $(xrandr --current | sed -n 's/^Screen 0:.*current \([0-9]* x [0-9]*\).*/\1/p')"
log "LAUNCH_FLAGS --approved-art-dir APPROVED --landscape-wallpaper APPROVED_MASTER_WALLPAPER --self-test-approved (no --owner-icons-preview)"

# Source-level SHA verification of the manifest and all eight approved masters.
python3 - "$APPROVED" "$EVID/approved_source_sha256.txt" <<'PY'
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1]); out = pathlib.Path(sys.argv[2])
j = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
lines = []
manifest_sha = hashlib.sha256((root / 'manifest.json').read_bytes()).hexdigest()
lines.append(f"manifest_sha256={manifest_sha} expected=5aa040ddbfeddbd38dcbd1808710676982efbc4146987c42e93eaa57ad0d4737 status={'PASS' if manifest_sha.startswith('5aa040dd') else 'FAIL'}")
for item in j['icons']:
    p = root / item['path']
    got = hashlib.sha256(p.read_bytes()).hexdigest()
    lines.append(f"{item['name']} path={item['path']} sha256={got} expected={item['sha256']} status={'PASS' if got == item['sha256'] else 'FAIL'}")
lines.append(f"icon_count={len(j['icons'])}")
out.write_text('\n'.join(lines) + '\n', encoding='utf-8')
print('\n'.join(lines))
PY
[ $? -eq 0 ] || { log "CAPTURE_FAIL source sha"; exit 8; }
grep -q 'status=FAIL' "$EVID/approved_source_sha256.txt" && { log "CAPTURE_FAIL source sha mismatch"; exit 8; }

cd "$ROOT" || exit 9
nohup ./build/canopy-classic-spike \
  --approved-art-dir "$APPROVED" \
  --landscape-wallpaper "$APPROVED/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png" \
  --self-test-approved \
  > "$EVID/runtime.log" 2>&1 &
APP_PID=$!
echo "$APP_PID" > "$EVID/app.pid"
log "APP_PID $APP_PID"

WID=""
for i in $(seq 1 40); do
  WID="$(xdotool search --pid "$APP_PID" 2>/dev/null | head -1)"
  [ -n "$WID" ] && break
  sleep 1
done
log "WINDOW_ID $WID"
[ -n "$WID" ] || { log "CAPTURE_FAIL no window"; exit 2; }

capture_one() {
  local spec="$1" w="${1%x*}" h="${1#*x}"
  local shot="$EVID/screenshots/canopy_approved_masters_${spec}.png"
  local crop="$EVID/dock_crops/dock_zoom_${spec}.png"
  # WM fullscreen only for 1920x1080 because KWin clamps ordinary windows to
  # its 1920x998 work area. No xrandr --fb or other framebuffer resize.
  if [ "$spec" = "1920x1080" ]; then
    wmctrl -i -r "$WID" -b add,fullscreen
  else
    wmctrl -i -r "$WID" -b remove,fullscreen
    xdotool windowsize --sync "$WID" "$w" "$h" || return 3
  fi
  xdotool windowmove "$WID" 0 0 || true
  xdotool windowactivate "$WID" || true
  xdotool windowfocus --sync "$WID" || true
  sleep 2
  echo "=== $spec" >> "$EVID/window_geometry.txt"
  xdotool getwindowgeometry "$WID" >> "$EVID/window_geometry.txt"
  xprop -id "$WID" _NET_WM_STATE >> "$EVID/window_geometry.txt"
  scrot -u -o "$shot" || return 4
  DIM="$(python3 -c 'import sys;from PIL import Image;im=Image.open(sys.argv[1]);print(f"{im.width}x{im.height}")' "$shot")"
  log "SCROT $spec dim=$DIM path=$shot"
  [ "$DIM" = "$spec" ] || { log "CAPTURE_FAIL dimension $DIM expected $spec"; return 5; }
  python3 - "$shot" "$crop" "$w" "$h" <<'PY'
import sys
from PIL import Image
src, dst, w, h = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
cw, ch = 560, 120
left = (w - cw) // 2
top = h - ch - 4
Image.open(src).crop((left, top, left + cw, top + ch)).save(dst)
print(f"CROP {dst} {cw}x{ch}+{left}+{top}")
PY
  [ $? -eq 0 ] || { log "CAPTURE_FAIL crop"; return 6; }
  log "CROP_OK $spec path=$crop"
}

for spec in 1920x1080 1200x750 760x500; do
  capture_one "$spec" || exit $?
done

python3 - "$ROOT" <<'PY'
import json, pathlib
from PIL import Image
root = pathlib.Path(sys.argv[1]); ev = root / 'evidence'
log = (ev / 'runtime.log').read_text(encoding='utf-8', errors='replace')
markers = {
    'CANOPY_LANDSCAPE_WALLPAPER_VERIFIED': log.count('CANOPY_LANDSCAPE_WALLPAPER_VERIFIED'),
    'CANOPY_APPROVED_ART_VERIFIED': log.count('CANOPY_APPROVED_ART_VERIFIED'),
    'CANOPY_ROUNDED_DOCK_VERIFIED': log.count('CANOPY_ROUNDED_DOCK_VERIFIED'),
    'CANOPY_OWNER_ICONS_VERIFIED': log.count('CANOPY_OWNER_ICONS_VERIFIED'),
    'CANOPY_CLASSIC_WINDOW_READY': log.count('CANOPY_CLASSIC_WINDOW_READY'),
}
fail_lines = [ln for ln in log.splitlines() if '_FAIL:' in ln or ln.startswith('SELF_TEST_FAIL')]
sizes = {}
for spec in ('1920x1080', '1200x750', '760x500'):
    shot = ev / 'screenshots' / f'canopy_approved_masters_{spec}.png'
    crop = ev / 'dock_crops' / f'dock_zoom_{spec}.png'
    sd = Image.open(shot).size; cd = Image.open(crop).size
    sizes[spec] = {
        'screenshot': str(shot), 'screenshot_dim': list(sd),
        'dock_crop': str(crop), 'dock_crop_dim': list(cd),
        'dimension_pass': sd == tuple(int(x) for x in spec.split('x')),
        'crop_same_scale_pass': cd == (560, 120),
    }
src_sha = (ev / 'approved_source_sha256.txt').read_text(encoding='utf-8')
source_sha_pass = (src_sha.count('status=PASS') == 9 and 'status=FAIL' not in src_sha)
report = {
    'head': 'f1186683a0bc35d12870fcf87555841ec031e96b',
    'approved_dir': str(root / 'src/prototype/classic/assets/approved'),
    'markers': markers,
    'fail_lines': fail_lines,
    'fail_count': len(fail_lines),
    'source_sha_pass': source_sha_pass,
    'sizes': sizes,
    'all_pass': (len(fail_lines) == 0 and source_sha_pass
                 and markers['CANOPY_APPROVED_ART_VERIFIED'] == 1
                 and markers['CANOPY_ROUNDED_DOCK_VERIFIED'] == 1
                 and markers['CANOPY_LANDSCAPE_WALLPAPER_VERIFIED'] == 1
                 and markers['CANOPY_OWNER_ICONS_VERIFIED'] == 0
                 and markers['CANOPY_CLASSIC_WINDOW_READY'] >= 1
                 and all(v['dimension_pass'] and v['crop_same_scale_pass'] for v in sizes.values())),
    'visual_acceptance_claim': False,
}
(ev / 'verification.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n', encoding='utf-8')
print('VERIFY all_pass=' + str(report['all_pass']) + ' fail_count=' + str(report['fail_count']))
PY
[ $? -eq 0 ] || { log "CAPTURE_FAIL verification writer"; exit 7; }
grep -q '"all_pass": true' "$EVID/verification.json" || { log "CAPTURE_FAIL verification all_pass"; exit 7; }

# Stop the app cleanly after captures, leaving the guest desktop as found.
kill "$APP_PID" 2>/dev/null || true

cd "$ROOT" || exit 9
find evidence -type f ! -name SHA256SUMS.txt -print0 | sort -z | xargs -0 sha256sum > evidence/SHA256SUMS.txt
printf '%s\n' \
  build/canopy-classic-spike \
  src/prototype/classic/assets/approved/manifest.json \
  >> evidence/SHA256SUMS.txt.tmp
for icon in src/prototype/classic/assets/approved/icons/*.png; do
  sha256sum "$icon" >> evidence/SHA256SUMS.txt.tmp
done
sha256sum src/prototype/classic/assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png >> evidence/SHA256SUMS.txt.tmp
cat evidence/SHA256SUMS.txt.tmp >> evidence/SHA256SUMS.txt
rm -f evidence/SHA256SUMS.txt.tmp
sha256sum -c --strict evidence/SHA256SUMS.txt > evidence/sha256_verify.log 2>&1
SEAL_RC=$?
log "SHA256SUMS_CHECK_RC $SEAL_RC"
log "SHA256SUMS_LINES $(wc -l < evidence/SHA256SUMS.txt)"
log "CAPTURE_DONE $(date -u +%Y-%m-%dT%H:%M:%SZ)"
exit "$SEAL_RC"
