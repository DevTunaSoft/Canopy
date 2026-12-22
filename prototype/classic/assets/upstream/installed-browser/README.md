# Installed-browser icon exception

The Browser tile does **not** use an Elementary icon and does **not** use custom
artwork. Elementary's pinned source contains no Firefox application icon, so a
generic `applications-internet.svg` substitute would be a wrong/unrelated glyph.

The compiled Classic UI instead uses the installed browser's own icon byte:

- guest desktop record: `firefox_firefox.desktop` (`/snap/bin/firefox`)
- source file in the guest: `/snap/firefox/8107/usr/lib/firefox/browser/chrome/icons/default/default128.png`
- byte-preserved copy here: `firefox-default128.png`
- runtime copy: `prototype/classic/assets/icons/browser-installed.png`
- SHA-256: `9926bbb47e152c9747c8e7fbe9d7679fbcf221a4aa13400cbf1d2da3210d1b20`
- bytes: `13513`

This is the installed application's icon, not a CDX-created mark. No Elementary
source file is claimed for Browser. The exception is loaded verbatim by
`DockTile.qml` and `LauncherOverlay.qml` in the non-approved runtime art path;
approved mode remains unchanged.
