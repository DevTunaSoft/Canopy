# A screenshot gate that accepted a blank frame

`tools/check_screenshot.py` verified a PNG's signature, chunk CRCs, first-IHDR
position, IEND tail and dimensions. It never looked at a pixel, so a uniformly
black 1920x1080 PNG passed a required visual step. The evidence those five CI
call sites carry is far more specific than "a PNG of the right size": the dock
focus ring measured today is 492 changed pixels inside `(899,804)-(955,860)`,
and the dock surface occupies a 96 px band above the bottom edge.

## What each call site actually needs

`.github/workflows/classic-qt.yml` (owner-gated; patched, not edited, see
`workflow-dock-band.patch`):

| site | artifact | size | already asserted around it | what it needs |
| --- | --- | --- | --- | --- |
| `Require verified v3 production pack` | `five-pack-runtime-1200x750.png` | 1200x750 | `FIVE_PRODUCTION_PACK_VERIFIED=1`, no fallback marker in the log | a rendered window, with the five-icon dock in its band |
| `Capture three real screenshots` | `classic-1920x1080.png` | 1920x1080 | the compiled binary ran under xvfb | a rendered window, dock in its band |
| same | `classic-1200x750.png` | 1200x750 | same | same |
| same | `classic-760x500.png` | 760x500 | same | same |
| `Verify bounded frozen-icon identity` | `dock-five-center-$size.png` | 1200x750 | compared pixel-for-pixel against `classic-1200x750.png` with `--frozen-identity` | a rendered window, dock in its band |

The comparison sites are the sharpest case: `--frozen-identity` requires every
non-icon pixel to be *identical* between two frames, which two black frames
satisfy perfectly.

In-process callers:

* `canopy_features/accessibility/resize_reflow_evidence.py:204` -
  `screenshot_evidence()` validates and hashes a real 760x500 capture.
* `tests/test_classic_qt_source.py:129` - `b"not a png"` must raise.
* `tests/test_c100_accessibility_resize_reflow_evidence.py` - fixture; its
  `make_png` wrote one solid colour and its docstring said "accepted by the
  shared validator". That fixture was the defect made permanent.

Nothing in the tree needs a *particular* appearance, so nothing here judges one.

## The checks

Counts only, in `verify_png()`:

* `distinct_colors` - distinct 5-bit-per-channel tuples in the frame.
* `non_background_percent` - share of pixels that are not the single most common
  value.
* `region=x0,y0,x1,y1` (optional) - a rectangle that must itself carry content.
  Counted in the same decode as the whole frame, so a call site can assert the
  dock band without a second pass over the file.

Thresholds and the measurements they came from (this tree, this host):

| frame | distinct | non-background | dock band |
| --- | --- | --- | --- |
| `docs/runtime_evidence_20261129/.../screenshot_1920x1080.png` | 243 | 70.364% | 88.403% `(0,950)-(1920,1080)` |
| `docs/runtime_evidence_20261129/.../screenshot_1200x750.png` | 227 | 67.633% | 81.636% `(0,620)-(1200,750)` |
| `docs/runtime_evidence_20261129/.../screenshot_760x500.png` | 214 | 51.931% | 71.173% `(0,370)-(760,500)` |
| dark twin of the 1200x750 capture (luminance inverted) | 227 | 67.633% | 81.636% |
| flat-shaded dark Classic mock (4 tones, `dark_desktop()`) | 4 | 11.947% | 38.4% |
| uniform frame, any colour | **1** | **0.0%** | **0.0%** |

Thresholds: `MIN_DISTINCT_COLORS = 3`, `MIN_NON_BACKGROUND_PERCENT = 1.0`,
`MIN_REGION_NON_BACKGROUND_PERCENT = 2.0`.

The tone floor is deliberately low. A flat-shaded dark desktop measures 4 tones,
not 240: demanding thousands would fail a legitimate flat palette and would make
the gate a taste test. Fewer than three tones cannot carry a surface, a glyph and
a border at once, so three is where "this is not a frame of anything" starts.
The load-bearing threshold is coverage, which real frames clear by 50x and blank
frames miss entirely.

Dark themes are a palette, not an absence: the inverted capture of a real frame
and a flat dark mock both pass, while a dark frame with its dock removed fails
only the band.

## Runs

Pre-fix gate, same black PNG:

```
$ git show 0b1b0fc5:tools/check_screenshot.py > old_check.py
$ python3 old_check.py blk.png 1920 1080   # pre-fix gate
PASS: valid PNG 1920x1080: blk.png
exit=0
```

Post-fix, black frame must fail:

```
$ python3 -c "from tests.test_check_screenshot_content import write_png, flat; write_png('blk.png', 1920, 1080, flat((0, 0, 0, 255)))"
$ python3 tools/check_screenshot.py blk.png 1920 1080
FAIL: Frame shows nothing: 1 distinct colours (minimum 3)
exit=1
```

Post-fix, real captured frame must still pass:

```
$ python3 tools/check_screenshot.py docs/runtime_evidence_20261129/agent121_guest_evidence/evidence/screenshot_1920x1080.png 1920 1080 --region 0,950,1920,1080
PASS: valid PNG 1920x1080: docs\runtime_evidence_20261129\agent121_guest_evidence\evidence\screenshot_1920x1080.png (distinct=243 non-background=70.364% region=88.403%)
exit=0
```

Band assertion bites on an otherwise valid frame (real capture with its dock band
flattened to the page background):

```
PASS: valid PNG 1200x750: ... (distinct=215 non-background=47.711%)
FAIL: Region 0,600-1200,750 shows nothing: 0.0% of pixels differ from [224, 224, 224] (minimum 2.0%)
```

`tests/test_check_screenshot_content.py` pins all of the above: blank frames at
all three CI sizes plus black and near-black at a fourth, a blank slide with one
text line, the exact 1920x1080 probe, the real capture (whole frame and band), a
real capture whose band is blanked, the dark twin, a flat dark palette, a dark
frame missing its dock, and the structural failures (signature, dimensions, CRC,
interlace, palette PNG, out-of-frame region). 16 tests,
`Ran 16 tests ... OK`.

Palette PNGs (color type 3) are refused, not counted: their pixel bytes are
indices into `PLTE`, so two palette entries for the same colour would read as
two tones and a uniform indexed image would pass. Failing closed is the only
honest option there, and Qt does not emit palette PNGs for `QImage::save`.

## Cost

One full decode per frame, stdlib only: 14.5 s for 1920x1080, 3.8 s for
1200x750, 0.9 s for 760x500 on this host (Paeth-filtered scanlines, pure Python).
The CI job already spends 40 s per Qt capture and 300 s on the idle sample; the
gate adds roughly 25 s in total and reads the file once, not once per rectangle.

## Owner-gated

`.github/workflows/classic-qt.yml` is untouched in this branch. The five
`--region` additions are in `workflow-dock-band.patch`:

```
git apply docs/evidence/screenshot-blank-frame-gate-20261206/workflow-dock-band.patch
```

The bands come from `tools/check_classic_icon_frame_diff.CENTERS` (desktop icon
centres 434 / 684 / 1014) plus the 96 px dock surface, and are validated above
against the real captures (71-88% non-background inside each band).
