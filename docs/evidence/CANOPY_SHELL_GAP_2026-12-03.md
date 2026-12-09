# Plasma baseline: a placeholder applet, not a shell

Issue #107 evidence. Guest `Canopy-Test-Plasma6`, Ubuntu 26.04, 1 vCPU, X11 `plasmax11`, `DISPLAY=:0`; Plasma 6.6.7, Qt 6.10.2, kpackagetool6 2.0. Run date 2026-12-03.
Copied files and hashes: [plasmoid-baseline/README.md](plasmoid-baseline/README.md).

## 1. What was built and where

`tools/native/build_baseline.py` compiles `prototype/classic`, stages a user-scope KPackage and re-packs to prove byte-identical output; it never installs or starts a desktop.

```
/home/canopy/native_build_baseline/out/dist/org.kde.plasma.canopyclassic-0.1.0-dev-baseline.tar.gz
sha256 ec9e44cfaa3ba3059aef492b429a6e6c6b94da32a230d4acb6cb28a1ef3ece35   5,503,210 bytes
built 2026-11-28 05:03:29 UTC  (matches out/MANIFEST.json "archive_sha256")
```

Pinned to source commit `ec910d7a7275296ecbc8b5e5c459d356205165d1`, tree `3c6110a77e9e34be367a4d11b29c3d6a13138bab`. It ships `contents/ui/main.qml` (668 B) and
`contents/bin/canopy-classic-spike` (2,442,112 B, mode 0755, sha256 `4950fd79...`); `LICENSE`,
`NOTICE` and `SBOM.json` are absent. A recovery copy of the archive is at
`hermes-first-task/recovery/plasmoid-milestone/artifact/org.kde.plasma.canopyclassic-0.1.0-dev-baseline.tar.gz` under `C:/Users/X1`, sha256 `ec9e44cf...`.

## 2. Metadata as installed

Installed `metadata.json` is byte-identical to the archive copy, sha256 `3f3207c5...`. Relevant fields:

```json
"KPackageStructure": "Plasma/Applet",
"KPlugin": { "Id": "org.kde.plasma.canopyclassic", "Name": "Canopy Classic",
             "Version": "0.1.0-dev-baseline", "License": "GPL-2.0-or-later" },
"X-Plasma-API-Minimum-Version": "6.0",
"X-Plasma-ContainmentType": "Desktop",
"X-Canopy-Source-Commit": "ec910d7a7275296ecbc8b5e5c459d356205165d1"
```

`KPackageStructure` is the type key: `Plasma/Applet` makes this a widget that a panel or
containment hosts, while a shell declares `Plasma/Shell`. The only installed shell is
`/usr/share/plasma/shells/org.kde.plasma.desktop`. `X-Plasma-ContainmentType: "Desktop"` is a
Plasma 5 era field and the string occurs 0 times in `libPlasma.so.6.6.7`,
`libPlasmaQuick.so.6.6.7` and `/usr/bin/plasmashell`; `Icon: "canopy-classic"` resolves to no file under `/usr/share/icons`.

## 3. Install and load

`kpackagetool6 --type Plasma/Applet --install ~/plasmoid-milestone/pkg` prints
`Successfully installed /home/canopy/.local/share/plasma/plasmoids/org.kde.plasma.canopyclassic/`
and `rc=0`. `qdbus6 org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript "$(cat add.js)"`
prints `ADD_RESULT=ok id=26`; after `systemctl --user restart plasma-plasmashell.service`, `widgetById(26)` prints `panels=1 widget26=org.kde.plasma.canopyclassic`. The applet id is 26.

```
[Containments][2][Applets][26]
plugin=org.kde.plasma.canopyclassic
[Containments][2][General]
AppletOrder=3;4;5;6;7;22;23;26
```

## 4. Containment attempt and rejection

`kwriteconfig6 --file plasma-org.kde.plasma.desktop-appletsrc --group Containments --group 1 --key plugin org.kde.plasma.canopyclassic`, then `systemctl --user restart plasma-plasmashell.service` (rc=0, plasmashell stays alive). Journal:

```
Dec 03 14:21:08 canopy-plasma6 plasmashell[26392]: kf.plasma.quick: error when loading applet "org.kde.plasma.canopyclassic" QList()
Dec 03 14:21:08 canopy-plasma6 plasmashell[26392]: QQmlComponent: Component destroyed while completion pending
Dec 03 14:21:09 canopy-plasma6 plasmashell[26392]: file:///usr/share/plasma/shells/org.kde.plasma.desktop/contents/views/Desktop.qml:128:9: Unable to assign [undefined] to bool
```

The desktop shows a red error banner (screenshot 04) and the panel disappears with it:

```
The root item of file:///home/canopy/.local/share/plasma/plasmoids/org.kde.plasma.canopyclassic/contents/ui/main.qml must be of type ContainmentItem
```

`kwriteconfig6 --file plasma-org.kde.plasma.desktop-appletsrc --group Containments --group 1 --key plugin org.kde.plasma.folder` plus a restart restores desktop, wallpaper and panel (screenshot 06).

## 5. What renders and what does not

```qml
PlasmoidItem {
    compactRepresentation: Item { implicitWidth: 16; implicitHeight: 16 }
    fullRepresentation:   Item { implicitWidth: 1;  implicitHeight: 1  }
}
```

No `Process`, `Executable` or `DataSource` exist. `pgrep -af canopy-classic` finds no process
after install, after `addWidget`, or after a restart, so the shipped binary never starts. The
package still paints: a same-metadata copy with a red block (`KPlugin.Id`
`org.kde.plasma.canopyprobe`) renders `PROBE` (`ADD1=ok id=27`), and the installed package with
a temporary blue block renders as applet 26 (screenshot 05, reverted to sha256 `f5a0f370...`). Screenshot 02 shows 26 in `AppletOrder` with no visible widget; the 16x16 item is blank.

## 6. What this proves and what it does not

It proves the package is a placeholder applet: it installs, loads as id 26, paints nothing with its shipped QML, launches no binary, and is rejected as the desktop containment because its root is not a `ContainmentItem`.
It does not prove a containment cannot be built; the error names one type mismatch. `ACCEPTANCE_REPORT_2.md` exercises a standalone `ApplicationWindow` built at `b69d852d...`, not this archive's binary at `ec910d7a...`, so its PASS rows do not transfer.

## 7. Smallest next step

Change the root `PlasmoidItem` to `ContainmentItem`, keep `import org.kde.plasma.plasmoid`, reinstall, and set the `[Containments][1]` plugin to the package again. That answers the exact type check and moves the verdict from "rejected as a containment" to "loads as a containment".
It does not yield a usable shell: `containmentDisplayHints`, wallpaper and applet hosting, and panel behaviour remain unimplemented. The verdict changes only when such a containment loads, hosts a panel and an applet, and survives a plasmashell restart.
