## Visual layout defect at approved 760×500 resolution — pin 259b941

**Severity:** medium (visual/layout). Owner visual approval is not implied by this report.

**Pin:** `259b94127b6f6a0c5aed48f0dfc5c59450ef02f7` (`integration/canopy-plasma6-20261127`). Native Linux build SHA-256 `a0dac254183963165d61da909b86a44d64b036e79ceb2133a4a20dbf70b537c1`, built with CMake/Ninja, GCC 15.2.0, Qt 6.10.2.

**Environment:** Ubuntu 26.04.1 Plasma 6 guest (`kwin_x11` 4:6.6.4), Xvfb X11 session at exactly 760×500, compiled `canopy-classic-spike` launched normally.

**Observed:** the Files window content area is too short for the declared "Home · 8 places". Only four folder tiles are fully visible; the second row is clipped under the status bar with no scrollbar or scroll affordance. The sidebar is cut off after Desktop with no scroll affordance. Status text is ellipsized ("Check availability, then t..."). At 1200×750 and 1920×1080 the same build renders all eight tiles without clipping.

**Expected:** at every approved resolution, either all declared items are visible or a scroll affordance exists; status text is not truncated mid-sentence.

**Evidence:** compiled screenshots at `C:/Users/X2/CDX-ops/evidence/cdx-app-760x500.png` (SHA-256 `211e2aa51157a5de24d19d2e9ff2ba41d68fe674364e49150db115b8bc738514`) and `cdx-app-1200x750.png` (`d820bb21e64b0f1b032c628b7329321c09ced36d99eee373372442b9cbfb7762`), validated by `tools/check_screenshot.py` at exact pixel dimensions. Guest originals under `/home/cdxbuild/cdx-evidence/desktop/`. PC 2 can attach the images to this issue on request.

**Not claimed:** this is an engineering observation, not owner visual acceptance, release approval, or a `main` promotion.
