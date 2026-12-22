#!/usr/bin/env python3
"""Rebuild agent200 verification.json from frozen evidence bytes (no recapture)."""
import json
import pathlib
from PIL import Image

ROOT = pathlib.Path("/home/canopy/agent200_approved_screenshots")
EV = ROOT / "evidence"
log = (EV / "runtime.log").read_text(encoding="utf-8", errors="replace")
markers = {
    "CANOPY_LANDSCAPE_WALLPAPER_VERIFIED": log.count("CANOPY_LANDSCAPE_WALLPAPER_VERIFIED"),
    "CANOPY_APPROVED_ART_VERIFIED": log.count("CANOPY_APPROVED_ART_VERIFIED"),
    "CANOPY_ROUNDED_DOCK_VERIFIED": log.count("CANOPY_ROUNDED_DOCK_VERIFIED"),
    "CANOPY_OWNER_ICONS_VERIFIED": log.count("CANOPY_OWNER_ICONS_VERIFIED"),
    "CANOPY_CLASSIC_WINDOW_READY": log.count("CANOPY_CLASSIC_WINDOW_READY"),
    "FIVE_PRODUCTION_PACK_FALLBACK": log.count("FIVE_PRODUCTION_PACK_FALLBACK"),
}
fail_lines = [ln for ln in log.splitlines() if "_FAIL:" in ln or ln.startswith("SELF_TEST_FAIL")]
sizes = {}
for spec in ("1920x1080", "1200x750", "760x500"):
    shot = EV / "screenshots" / f"canopy_approved_masters_{spec}.png"
    crop = EV / "dock_crops" / f"dock_zoom_{spec}.png"
    sd = Image.open(shot).size
    cd = Image.open(crop).size
    sizes[spec] = {
        "screenshot": str(shot), "screenshot_dim": list(sd),
        "dock_crop": str(crop), "dock_crop_dim": list(cd),
        "dimension_pass": sd == tuple(int(x) for x in spec.split("x")),
        "crop_same_scale_pass": cd == (560, 120),
    }
src_sha = (EV / "approved_source_sha256.txt").read_text(encoding="utf-8")
source_sha_pass = src_sha.count("status=PASS") == 9 and "status=FAIL" not in src_sha
report = {
    "head": "f1186683a0bc35d12870fcf87555841ec031e96b",
    "approved_dir": str(ROOT / "src/prototype/classic/assets/approved"),
    "markers": markers,
    "fail_lines": fail_lines,
    "fail_count": len(fail_lines),
    "source_sha_pass": source_sha_pass,
    "sizes": sizes,
    "all_pass": (len(fail_lines) == 0 and source_sha_pass
                 and markers["CANOPY_APPROVED_ART_VERIFIED"] == 1
                 and markers["CANOPY_ROUNDED_DOCK_VERIFIED"] == 1
                 and markers["CANOPY_LANDSCAPE_WALLPAPER_VERIFIED"] == 1
                 and markers["CANOPY_OWNER_ICONS_VERIFIED"] == 0
                 and markers["CANOPY_CLASSIC_WINDOW_READY"] >= 1
                 and all(v["dimension_pass"] and v["crop_same_scale_pass"] for v in sizes.values())),
    "visual_acceptance_claim": False,
    "historical_note": ("First verifier invocation in guest_capture.sh crashed with "
                        "NameError: name 'sys' is not defined; captures and runtime log "
                        "were already frozen. This standalone finalizer rebuilt the "
                        "report from those bytes only; no suite/capture was rerun."),
}
(EV / "verification.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
with (EV / "capture.log").open("a", encoding="utf-8") as f:
    f.write("VERIFIER_CRASH_RECOVERED standalone finalizer rebuilt verification.json from frozen bytes; no recapture\n")
print("VERIFY all_pass=" + str(report["all_pass"]) + " fail_count=" + str(report["fail_count"]))
