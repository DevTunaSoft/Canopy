# Classic bundled app icons — Elementary OS source

These six SVGs are the app-icon assets referenced by `DockTile.qml` and
`LauncherOverlay.qml` through `qrc:/Canopy/Classic/assets/icons/`. They are
Elementary OS artwork, not original CDX artwork and not custom Redmond or
Cupertino substitutes.

- Source repository: `https://github.com/elementary/icons`
- Pinned source commit: `809bc78199dfc7a7d73c1d6611d2294276592bf7`
- Licence: GNU GPL-3.0-or-later; complete upstream `COPYING` is preserved at
  `../upstream/elementary-icons/809bc781/COPYING`
- Byte-preserved originals and the per-file attribution/modification manifest
  are under `../upstream/elementary-icons/809bc781/` and
  `../upstream/elementary-icons/MODIFIED-2026-12-18/`.

| Bundled file | Elementary adaptation |
|---|---|
| `browser.svg` | `applications-internet.svg` |
| `files.svg` | `system-file-manager.svg` |
| `photos.svg` | `image-x-generic.svg` |
| `settings.svg` | `preferences-system.svg` |
| `terminal.svg` | `utilities-terminal.svg` |
| `trash.svg` | `user-trash.svg` |

Browser is mapped to the Elementary internet application glyph; no custom
Browser icon is used. Browser and Settings carry a documented 2026-12-20
contrast outline derived from the Elementary paths so they remain legible on
the white launcher panel; the original sources are untouched. Weather and Maps have no app-specific Elementary source
and are documented elsewhere as `FALLBACK_NOT_APP_SPECIFIC` symbolic glyphs.
Visual acceptance is not claimed by this manifest.
