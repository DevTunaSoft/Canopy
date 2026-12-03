# Provenance: Plasma baseline copies

Copied 2026-12-03 from the host recovery directory for the guest run on
`Canopy-Test-Plasma6`: `C:/Users/X1/hermes-first-task/recovery/plasmoid-milestone/`.
The run record is `MILESTONE.md` in that directory. Each file below is a byte-identical
copy; the SHA-256 values are of the committed bytes.

| File | SHA-256 | Bytes |
| --- | --- | --- |
| `02-panel-after-plasmashell-restart.png` | `201e99524e63b071d6ab89d693f7c8e6e3d071550eb6f5d1d3e120c86a50cd2f` | 2,989,655 |
| `04-containment-test.png` | `4b6efdd1850690e0229cdad1411666efa3e0dc4779b48ae4a1ec5ab5a2c7d668` | 25,610 |
| `journal-containment-failure.log` | `1bf015c56bfb17163a02fa188b476b9edc7759810f270bb5e56c265fbb606bf0` | 625 |

Screenshot 02 is the panel after `systemctl --user restart plasma-plasmashell.service`, with
applet 26 present in `AppletOrder` and no visible widget. Screenshot 04 is the desktop
replaced by the red `ContainmentItem` banner after `[Containments][1]` plugin is set to
`org.kde.plasma.canopyclassic`. The journal is the matching plasmashell extract: the
pre-existing icontasks warning plus the three containment-failure lines from 14:21:08 to
14:21:09.

Screenshot `05-canopyclassic-id26-visible-diagnostic.png` (sha256
`827d72a5eb1e9d095ff6972276ad0ff28c672c0dd378e4a7b0571c344c360fa0`) is cited in the parent
record but not copied here; it shows the blue diagnostic block in place of applet 26's shipped
QML.
