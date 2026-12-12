# Quick controls: where a row's Open Settings actually lands

Measured on `Canopy-Test-Plasma6` (Plasma 6, X11 session, `systemsettings` 6.5,
1920x1080 display :0), 2026-12-10, against the trunk that carries this change.
The question was a hypothesis left open by the refused-target lane: every
quick-control row's `Open Settings` called
`canopySystemLauncher.launch("Settings")`, the dock-label entry, while the
settings panel's button called the resolved target. Did the row go where it
says?

## What the two routes resolve

`canopySystemLauncher` resolves a **desktop entry** for the label `Settings`
from a fixed candidate list read from the compiled table:

    cinnamon-settings.desktop  org.gnome.Settings.desktop  xfce4-settings-manager.desktop

`systemsettings.desktop` is deliberately absent: it ships `Exec=systemsettings`
with no field code, so a label launch can only ever start the control-centre
home and would silently drop the module. On this guest all three candidates are
absent (`/usr/share/applications/`), `systemsettings.desktop` is present, and
`systemsettings --list` reports 77 modules including `kcm_networkmanagement`,
`kcm_pulseaudio`, `kcm_powerdevilprofilesconfig` and `kcm_smserver`.

So on the one desktop this product targets, `canLaunch("Settings")` is false:
`settings.allowed` is false in every row's view and `canOpenSettings()` was
false for all four rows.

## Before: the row could not open anything

Launch, one target, both resolver inputs over the environment:

    CANOPY_SETTINGS_TARGET=network \
    CANOPY_SETTINGS_MODULES="$(systemsettings --list | awk 'NF && $1 ~ /^kcm_/ {print $1}' | tr '\n' ' ')" \
    canopy-classic-spike --approved-art-dir prototype/classic/assets/approved \
        --dock-clean-edges-review --enable-system-apps

    CANOPY_SETTINGS_TARGET_PUBLISHED: "module" "module-targeted"

Quick controls opened (affordance `Quick controls`, AT-SPI at 1206,816). The
four row buttons, read from the live AT-SPI tree:

    button  Open Network settings  728,424 89x24  visible,showing
    button  Open Sound settings    728,514 89x24  visible,showing
    button  Open Power settings    728,604 89x24  visible,showing
    button  Open Session settings  728,694 89x24  visible,showing

No `sensitive`, no `enabled`: all four are disabled (`quick-controls-settings-20261210/ev-before-rows.png`; the
labels render in the disabled tone). A click at the Network button's centre
(772,436) is refused by the disabled control, falls through to the panel's
scrim and closes the panel:

    CLASSIC_OVERLAY_EVENT close overlay=quick_controls target=topmost rank= 3
    CLASSIC_OVERLAY_EVENT focus overlay=quick_controls target=dock rank= 3

No window appeared (`wmctrl -l` diff empty) and the log carried no
`CANOPY_SETTINGS_LAUNCH_REQUESTED`.

The same process, same published target, through the settings panel
(Ctrl+Alt+S → `Open system Settings`, AT-SPI `sensitive,enabled`):

    0x0420000d  WM_CLASS = "systemsettings", "systemsettings"
                _NET_WM_NAME = "Wi-Fi & Networking  — System Settings"
    CANOPY_SETTINGS_LAUNCH_REQUESTED systemsettings

`quick-controls-settings-20261210/ev-before-panel-systemsettings.png`. The panel already followed the rule the
row did not.

## After: the row opens its own page

Same launch, same target, rebuilt from the change (`sha256` of the binary
`3b83c19fa80e781da5ee0f6cbbf5b0890b4438b707461596459abade851ef488`):

    button  Open Network settings  728,424 89x24  focused,focusable,visible,showing,sensitive,enabled
    button  Open Sound settings    728,514 89x24  focusable,visible,showing,sensitive,enabled
    button  Open Power settings    728,604 89x24  focusable,visible,showing,sensitive,enabled
    button  Open Session settings  728,694 89x24  focusable,visible,showing,sensitive,enabled

Clicking `Open Network settings`:

    0x0420000d  WM_CLASS = "systemsettings", "systemsettings"
                _NET_WM_NAME = "Wi-Fi & Networking  — System Settings"
    CANOPY_SETTINGS_LAUNCH_REQUESTED systemsettings
    alert: "Opened the Network settings page through the host bridge"

`quick-controls-settings-20261210/ev-after-rows.png` (enabled labels, message line) and
`quick-controls-settings-20261210/ev-after-row-systemsettings.png` (the page the click landed on).

## The degradation the resolver names

Same build, the module list minus the row's module (`CANOPY_SETTINGS_MODULES`
without `kcm_networkmanagement`):

    CANOPY_SETTINGS_TARGET_PUBLISHED: "control-centre" "module-not-installed"

Clicking the Network row then opens the control centre home and says so, in the
resolver's own sentence — it does not open a different page and does not claim
the Network page:

    0x0420000d  "Quick Settings  — System Settings"
    alert: "This desktop does not provide the Network settings page;
            System Settings opened at its home page."

A target that is *refused* (empty argv) cannot be produced by a row: the four
row tokens are all in the fixed table, so `unknown-domain` is unreachable from
this surface. That branch is covered by execution instead:
`tests/test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests`
runs the shipped handler in Node and asserts a refused target launches nothing
and shows the resolver's sentence.

## Bounds

* One guest, one session, one build shape (`-DCANOPY_RUST_LAUNCH=OFF`, Ninja,
  `-j1`). Nothing was installed on the guest and no desktop file was written.
* The `distroreleasenotifier` popup was stopped for the run; it steals clicks.
* Coordinates come from the live AT-SPI tree, not from constants.
* `canopy-status` did not start on this guest (`probe-absent`), so the rows show
  the built-in reader's status. That is orthogonal to this defect and was the
  same in both rounds; `settings.allowed` was false in the before round for the
  launcher's reason, not for a missing probe.
