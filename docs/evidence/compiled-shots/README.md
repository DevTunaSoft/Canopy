# Compiled shell screenshots attached to #1380

These are the best available **compiled** artifacts. They are evidence only — **not owner visual acceptance**. The live integration head at attachment time is `1d9a23532e367c2f6844a70ce7afdc2874fee959`; the captures were produced at earlier commits, and later source changes exist, so they are explicitly historical/non-current-head where noted.

| File | Shell | Commit produced | Build type | Resolution | SHA-256 | Label |
|---|---|---|---|---|---|---|
| `cupertino-xvfb-1920x1080.png` | Cupertino | `24ca7f58f651f5d287ccb209bdf76d9e3f0171b7` | compiled Classic `canopy-classic-spike`, Xvfb offscreen | 1920×1080 | `41386180c0f5482877565e5ade9e97749ce9b82ac2c53b7663de685c8a33a7a0` | CI-SCOPED offscreen, **not** native desktop; source changed after this head (`main.cpp` +46, `LauncherOverlay.qml` +24 by `1d9a2353`). |
| `cupertino-desktop-clamped-1024x686.png` | Cupertino | `24ca7f58f651f5d287ccb209bdf76d9e3f0171b7` | compiled Classic `canopy-classic-spike`, real Plasma X11 desktop | nominal 1920×1080 requested, guest clamped to 1024×686 | `9a993abdc6f066b43d87bf2f3475f5837448d35431c467b20490b712c56826e2` | NATIVE desktop but **FAIL for exact-size requirement**; historical head. |
| `redmond-native-1920x1080.png` | Redmond / Modern | `6f4c5e3731b6175fea1933977113d32eb29bdd0c` | compiled `canopy-modern-spike`, native X11 | 1920×1080 | `6fc57c1dc4d9e80b911e8996f2420e71e979a294ff7957b8bb356530489e7de2` | NATIVE compiled spike, historical head; frame contains only a small taskbar fragment, **not** a full shell acceptance view; later Modern source changes exist at `1d9a2353`. |

No synthetic fixture image is included. No visual acceptance, release readiness, or current-head equivalence is claimed.
