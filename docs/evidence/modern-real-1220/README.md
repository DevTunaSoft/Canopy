# Real compiled Modern capture — 2026-12-20

Exact PR #1450 head at capture `984e8be69fbd55a714054f2c2605ccc0c7cf0413`; combined head later advanced to `98ea67536910967fc25b85a55a806d6a58e8b68a`. Guest source worktree `/home/canopy/cdx-modern-real-1220-src`; 30/30 ninja steps; `canopy-modern-spike` SHA-256 `dac6133a3276e18d3e22952427557ca5d5c9cd17369caaf6adb1b740dea13c43`.

## Verdict
Real interactive capture achieved. The SDDM lock was cleared using existing session mechanisms only (`sudo -n loginctl unlock-sessions`; no credentials guessed, no VM/kernel/display settings changed). After capture, the temporary guest autolock override was removed and the session restored to `LockedHint=yes`; config has no `[Daemon]` override.

The compiled Modern window is genuinely live (`WM_CLASS=canopy-modern-spike`, X11 window `0x03a0000e`, `1024x686+0+0`) but renders blank because `TaskbarModel` is empty outside `--self-test`. This is an honest product finding, not a synthetic/offscreen capture and not a visual acceptance. The prior synthetic descriptor capture (`5989c8d3…`) is retained only as comparison and is NOT acceptable evidence.

| Evidence | Resolution | SHA-256 | Content |
|---|---|---|---|
| `captures/window-interactive-1024x686.png` | 1024×686 | `31fa32ca43972fe80bf120407e2bbb8caf2ca3d482207c65a725e7e6cf07b662` | Real window grab; 2 colors, stddev 5.890; blank |
| `captures/desktop-interactive-1024x768.png` | 1024×768 | `fb553bb787aa720f91b45e999b0536b101dfb036078057813849e3e21993a66d` | Real interactive Plasma desktop; 6,776 colors, stddev 45.633 |
| `captures/desktop-interactive-swbackend-1024x768.png` | 1024×768 | `6097853c04c45dae41a223af40749f1f1307deb7056bb8112cbb3b3b85e0561f` | Software-backend variant |
| `captures/PRIOR-SYNTHETIC-1200x750.png` | 1200×750 | `5989c8d3a7241e9581d89340a5050c46e0fe879719e61db0e727139f9edb1c2f` | Synthetic comparison, NOT acceptable |

PNG signatures, IHDR dimensions and chunk CRCs verified in `verification.json`. Limitation: the live `--self-test` fixture exits on a 120 ms timer, shorter than Qt startup on the 1-vCPU/NEM guest, so no populated live fixture frame was obtainable.

Final visual acceptance remains AWAITING_OWNER; no merge, approval, installed-shell switch, AT-SPI or release claim.
