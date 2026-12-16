"""Low-CPU ISO gate watcher. Emits output only when the ISO is verified or failed.

Expected size comes from the official HTTP Content-Length (2026-12-14).
Expected digest comes from the official Kubuntu SHA256SUMS saved under evidence/.
"""
import hashlib
import os
import subprocess
from pathlib import Path

OPS = Path(r"C:\Users\X2\CDX-ops")
ISO = OPS / "iso" / "kubuntu-26.04.1-desktop-amd64.iso"
EXPECTED_SIZE = 5072990208
EXPECTED_SHA = "831e4d4bb85098339ba43d3502cd6619b27e76daf37246a084cd68a6413090b8"
STATE = OPS / "queue" / "iso-gate.txt"


def note(text):
    STATE.write_text(text + "\n", encoding="utf-8")


if not ISO.exists():
    note("WAITING missing")
    raise SystemExit(0)

size = ISO.stat().st_size
if size < EXPECTED_SIZE:
    note(f"WAITING size={size}/{EXPECTED_SIZE} ({size * 100 // EXPECTED_SIZE}%)")
    raise SystemExit(0)
if size > EXPECTED_SIZE:
    msg = f"ISO_SIZE_FAIL size={size} expected={EXPECTED_SIZE}"
    note(msg)
    print(msg)
    raise SystemExit(1)

# Full size: make sure the downloader released the file before hashing it.
try:
    out = subprocess.run(["tasklist", "/fo", "csv"], capture_output=True, text=True, timeout=20).stdout
except Exception as exc:  # pragma: no cover - platform edge
    note(f"WAITING tasklist_error={exc}")
    raise SystemExit(0)
if "curl.exe" in out.lower():
    note("WAITING size_complete_but_curl_still_running")
    raise SystemExit(0)

h = hashlib.sha256()
with ISO.open("rb") as fh:
    for chunk in iter(lambda: fh.read(8 * 1024 * 1024), b""):
        h.update(chunk)
digest = h.hexdigest()
if digest == EXPECTED_SHA:
    msg = f"ISO_VERIFIED size={size} sha256={digest}"
    note(msg)
    print(msg)
else:
    msg = f"ISO_HASH_FAIL sha256={digest} expected={EXPECTED_SHA}"
    note(msg)
    print(msg)
    raise SystemExit(1)
