# Packet captions

1920x1080, Plasma 6 X11 session, freedesktop notifications inhibited, all
application windows closed before the dock frames. Each file is named for the
one thing it proves; the report that reads them is `../README.md`.

**01-dock-full-with-withheld-capsule.png** — The approved dock with the seven
tiles this guest can offer, and the capsule beside it that names the tile the
dock withheld (`Calendar not offered`). Nothing else is open: this is the state
a user sees on a machine without a calendar application.

**02-withheld-capsule-open-with-reason.png** — The capsule opened. The popup
heading says one approved tile is not offered on this machine, and the row under
it is the launcher's own sentence, `Calendar is not installed on this system`.
This is the difference between a tile that is hidden and a tile that is dead: the
reason is on screen, not in a log.

**03-quick-controls-open.png** — The quick controls: Network, Sound, Power and
Session, each with `Open Settings` and each showing `sensitive,enabled` in the
live accessibility tree. Before #1306 these four buttons were disabled on this
guest because the dock-label launcher resolves no settings entry here.

**04-settings-panel.png** — The settings panel (Ctrl+Alt+S) with its rows and the
`Open system Settings` button. The surface the row route and the panel route
share.

**05-notification-centre.png** — The notification centre (Ctrl+Alt+N), stating
its empty state and why it is empty rather than implying there is nothing to
see.

**06-launcher-overlay.png** — The applications overlay with its
`Find an application` field and the application grid, reached from the penguin
menu.

**07-penguin-launcher-menu.png** — The penguin menu the overlay is reached
through: `Browse applications`, `About Canopy Classic`, `Show Files`.

**10-row-network-opens-its-own-page.png** — The result of clicking
`Open Network settings` in the quick controls: System Settings on the
`Wi-Fi & Networking` page (`WM_CLASS "systemsettings","systemsettings"`, title
`Wi-Fi & Networking  — System Settings`, process argv
`systemsettings kcm_networkmanagement`). The row's own page, not the home.

**11-row-with-absent-module-opens-home-and-says-why.png** — The same click with
`kcm_networkmanagement` absent from the reported module list: System Settings
opens at its home (`Quick Settings  — System Settings`, argv `systemsettings`)
and the panel prints the resolver's sentence, `This desktop does not provide the
Network settings page; System Settings opened at its home page.`

**12-refused-target-opens-nothing-with-resolver-sentence.png** — The refused
branch: a published target the resolver rejects (`unknown-domain`, empty argv)
produces no window, no process and no launch line, and the panel says
`System Settings — Unavailable — the resolved settings target could not be read;
nothing was opened`.
