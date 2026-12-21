# Classic bundled app icons — Elementary OS source plus browser exception

These runtime assets are referenced by `DockTile.qml` and `LauncherOverlay.qml`
through `qrc:/Canopy/Classic/assets/icons/`. With one documented exception they
are Elementary OS artwork, not original CDX artwork and not custom Redmond or
Cupertino substitutes.

- Source repository: `https://github.com/elementary/icons`
- Pinned source commit: `809bc78199dfc7a7d73c1d6611d2294276592bf7`
- Licence: GNU GPL-3.0-or-later; complete upstream `COPYING` is preserved at
  `../upstream/elementary-icons/809bc781/COPYING`
- Byte-preserved originals and the per-file attribution/modification manifest
  are under `../upstream/elementary-icons/809bc781/` and
  `../upstream/elementary-icons/MODIFIED-2026-12-18/`.
- Visual normalization 2026-12-20: each bundled SVG's rendered alpha bounds were
  measured with `rsvg-convert`, then the original paths were centred into a
  96px safe area inside a 128×128 viewBox with a luminance-derived two-tone
  contrast outline. Nested scaling layers were then baked into direct path
  geometry so Qt's SVG renderer draws the same artwork as `rsvg-convert`.
  Geometry, sources and provenance are preserved; no glyph was replaced with
  unrelated artwork.

| Bundled file | Elementary adaptation | Runtime status |
|---|---|---|
| `browser.svg` | `applications-internet.svg` | superseded at runtime by `browser-installed.png` |
| `browser-installed.png` | not Elementary — installed Firefox icon | used verbatim for Browser |
| `files.svg` | `system-file-manager.svg` | normalised Elementary adaptation |
| `photos.svg` | `image-x-generic.svg` | normalised Elementary adaptation |
| `settings.svg` | `preferences-system.svg` | normalised Elementary adaptation |
| `terminal.svg` | `utilities-terminal.svg` | normalised Elementary adaptation |
| `trash.svg` | `user-trash.svg` | normalised Elementary adaptation |

Elementary has no Firefox application icon at the pinned commit. Browser must
use the installed browser's own icon, so `browser-installed.png` is a byte copy
of the guest's Firefox `default128.png`, documented in
`../upstream/installed-browser/README.md`. No custom Browser glyph is used, and
`browser.svg` remains bundled only to keep the closed qrc name set unchanged.

Weather and Maps have no app-specific Elementary source and are documented
elsewhere as `FALLBACK_NOT_APP_SPECIFIC` symbolic glyphs. Visual acceptance is
**not** claimed by this manifest; Derrick's rejection remains blocking.
