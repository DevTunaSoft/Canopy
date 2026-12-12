# Guest acceptance: the eight-tile dock and the settings round at the current trunk

Measured on `Canopy-Test-Plasma6` (Plasma 6, X11 session, 1920x1080 on `:0`,
1 vCPU) on 2026-12-10, against trunk `f53762eb` — the head that carries #1300
(a dock tile with no destination is withheld), #1305 (the dock activation
decision is decided in `rust/canopy-launch`) and #1306 (a quick-control row's
`Open Settings` routes through the resolved target).

Everything below was executed on the guest. No claim here rests on a source
read where a measurement was possible, and the three places where the task's
premise and the tree disagree are stated as they are rather than smoothed over
(§3, §4).

## 1. What was run

```
tools/qa/click_acceptance.sh --tree-ref f53762eb \
    --out-dir docs/evidence/guest-acceptance-f53762eb-20261210/click-round \
    --build-path /home/canopy/canopy-accept-f53762eb/prototype/classic/build/canopy-classic-spike
```

Cold session: Firefox, Thunderbird, Gwenview, Elisa, Konsole and every System
Settings window closed first (`wmctrl -l` showed only the desktop and
plasmashell), display 1920x1080, `distroreleasenotifier`-class popups stopped,
and freedesktop notifications inhibited for the whole run (§6).

Build shape, as mandated: `cmake -G Ninja -DCMAKE_BUILD_TYPE=Release
-DCANOPY_RUST_LAUNCH=OFF`, `-j1`. On a fresh tree the first configure drops the
explicit `OFF` once to establish the new `ON` default marker, so the second
identical configure is the one that sticks — both passes and the resulting
`CANOPY_RUST_LAUNCH:BOOL=OFF` are in `rust-activation/off-build.txt`.

| item | value |
| --- | --- |
| tree ref | `f53762eb` (trunk) |
| artifact | `/home/canopy/canopy-accept-f53762eb/prototype/classic/build/canopy-classic-spike` |
| artifact bytes | 4 442 968 |
| artifact sha256 | `1c50105a7fb80a950b26901502cf1e440d802c32aa496e36a99e0e0f148da602` |
| guest sources | `git archive f53762eb`; `main.cpp` and `activation.rs` hashes match the host worktree |

## 2. The click round: the verdict line

```
VERDICT: PASS offered=7 pass=7 fail=0 withheld=1
```

| tile | what the product said | window | title | status |
| --- | --- | --- | --- | --- |
| Browser | `launched launch_window=late window=50331669 raise=accepted latency_ms=36720` | 50331669 | Mozilla Firefox | PASS |
| Mail | `launched launch_window=not_found waited_ms=60059` | 0x04000015 | Mozilla Thunderbird | PASS |
| Files | `preview opened` | — | in-window preview | PASS |
| Calendar | — | — | — | WITHHELD |
| Photos | `launched … window=69206029 raise=accepted latency_ms=8348` | 69206029 | Gwenview | PASS |
| Music | `launched … window=71303186 raise=accepted latency_ms=8413` | 71303186 | Elisa | PASS |
| Terminal | `launched … window=73400333 raise=accepted latency_ms=4591` | 73400333 | canopy-accept-f53762eb : bash — Konsole | PASS |
| Settings | `panel` | — | in-window panel | PASS |

One withheld tile, one reason:

* **Calendar — `not-installed`.** Neither `org.gnome.Calendar.desktop` nor
  `org.gnome.Evolution.desktop` is present on the guest
  (`click-round/candidates.tsv`), so the dock withheld the tile instead of
  rendering a dead one. The capsule beside the dock reads
  `Calendar not offered`, and opening it prints the launcher's own sentence
  `Calendar is not installed on this system` (frames 01 and 02).

`Mail` reporting `launch_window=not_found` is the 1-vCPU cold-start poll
expiring at 2 000 ms, not an attribution failure: Thunderbird's window existed
and answered `xprop` 60 s later, and the tile's Konsole-style title check passed.
The same signature appears in the 2026-12-06 round at a different trunk.

### Does anything focus a running app?

The round as written launches each tile once. To put the focus branch of the
decision through the same path, Browser was clicked a **second** time with
Firefox still up (`focus-round.log`):

```
CANOPY_DOCK_FOCUS_RAISE_REQUESTED "Browser" 50331669
CANOPY_DOCK_ACTIVATED "Browser" focused
```

and `xdotool getactivewindow` answered `Restore Session — Mozilla Firefox`. The
paired `focused` + raise-request on the same id is the decisive signature: the
window observer had attributed a live window to the tile, so the click decided
`focused` rather than `launched` again.

## 3. Where the activation decision was actually made in this build

The task asked for the `CANOPY_DOCK_ACTIVATED` line "from Rust". **In the
mandated build shape it is not from Rust, and this run does not claim it is.**

`prototype/classic/DockActivation.h` says it plainly: with `CANOPY_RUST_LAUNCH`
the answer is `rust/canopy-launch`'s through `canopy_launch_activation_plan()`;
with `-DCANOPY_RUST_LAUNCH=OFF` it is `DockActivationMirror.cpp`, a C++ copy
compiled only into an OFF build. This artifact is an OFF build, and the
measurements agree with the declaration:

* `CMakeCache.txt` → `CANOPY_RUST_LAUNCH:BOOL=OFF`
* the build compiled and linked `DockActivationMirror.cpp` into
  `canopy-classic-spike` (`[62/63]`, `[63/63]`)
* `strings -a` on the artifact finds **0** occurrences of
  `canopy_launch_activation_plan` and of `canopy_launch_candidates` — the Rust
  entry points are not in the binary at all
* the guest has no Rust toolchain (`cargo: MISSING`, `rustc: MISSING`), so an
  `ON` build cannot be produced here; `find_program(cargo REQUIRED)` fails,
  which is why the harness configures `OFF`

So every line in §2 and §5 was composed by the C++ mirror. What the Rust fold
contributes to this acceptance is the parity claim and the counter, measured on
the host that does have a toolchain, from the same sources
(`rust-activation/host-rust-probes.txt`):

```
PASS dock activation: 19512 worlds, Rust and the C++ mirror agree, 19525 reads through canopy_launch_activation_plan
```

and the counter the task asked for — the tree does expose it,
`canopy_launch_activation_reads()` in `rust/canopy-launch-capi/include/canopy_launch.h`,
observability only — moves by exactly one over one click:

```
reads_before=0
reads_after=1
delta=1
rc=0 intent=1 refused=0 window=0 token=launched
line=CANOPY_DOCK_ACTIVATED "Browser" launched
```

The honest reading: the Rust decision is *equivalent* to what the guest ran
(19 512 worlds, zero disagreements, and the counter proves the probe asked
Rust rather than the mirror), but it is not what the guest executed. Accepting
the Rust path on the guest needs a toolchain in the image, or a build host that
produces a Linux `ON` artifact. Neither exists today.

## 4. The settings round

Three cases, three launches, `--enable-system-apps`, the resolver's inputs
supplied over the environment exactly as `main.cpp` reads them
(`CANOPY_SETTINGS_MODULES` = the ids `systemsettings --list` reports, 76 of
them; `CANOPY_SETTINGS_TARGET` where a published target was wanted).

### 4a. A row that resolves — its own page, not the home

`row-network-resolves/`: click `Open Network settings` in the quick controls.

```
new window    0x0300000d
WM_CLASS      "systemsettings", "systemsettings"
_NET_WM_NAME  "Wi-Fi & Networking  — System Settings"
process argv  systemsettings kcm_networkmanagement
product log   CANOPY_SETTINGS_LAUNCH_REQUESTED systemsettings
message       Opened the Network settings page through the host bridge
```

The window that appears is the **Network page** (`Wi-Fi & Networking` under
`Wi-Fi & Internet`, with the wired connection selected), not System Settings'
home, and the argv proves it: the module argument `kcm_networkmanagement` was
passed. Before #1306 this row could open nothing on this guest at all — none of
the dock-label launcher's candidate entries exists here — so the four
`Open Settings` buttons were the disabled controls the 2026-12-10 note
recorded. In this build all four report `sensitive,enabled` from the live
accessibility tree (`console.txt`), and the row that was clicked led to its own
page. Frame 10.

### 4b. A row whose module is absent — it does **not** open nothing

`row-module-absent/`: the same launch with `kcm_networkmanagement` removed from
the reported module list (75 ids, `module_present_network=0`).

```
new window    0x0300000d
_NET_WM_NAME  "Quick Settings  — System Settings"
process argv  systemsettings
message       This desktop does not provide the Network settings page; System Settings opened at its home page.
```

This is the correction to the task as set: a row whose module is absent does
not open nothing. The resolver answers `status=control-centre`,
`reason=module-not-installed`, `argv=('systemsettings',)`, and the row opens the
control centre **home** while showing the resolver's own sentence, quoted above
verbatim. That is the designed degradation — "told, not silently redirected to a
different page" — and it is what the product does. Frame 11.

### 4c. The genuine "nothing was opened" branch

A refused target (empty argv) **cannot be produced by a row**: all four row
tokens are in the fixed table, so `unknown-domain` is unreachable from the quick
controls. It is reachable through the settings panel's published target, so that
is how it was exercised (`target-refused/`, `CANOPY_SETTINGS_TARGET=bluetooth`):

```
published     CANOPY_SETTINGS_TARGET_PUBLISHED: "refused" "unknown-domain"
windows        (none appeared)
processes      none
message        System Settings — Unavailable — the resolved settings target could not be read; nothing was opened
resolver       status=refused reason=unknown-domain argv=()
resolver text  This row has no settings page; nothing was opened.
```

Nothing opened — no window, no process, no launch line — which is the behaviour
the task asked for. One honest caveat: on this branch the panel prints its own
fixed sentence, not the resolver's `disclosure` string; the resolver's sentence
is quoted from the resolver itself in the same transcript. The branch that shows
the resolver's sentence *in the UI* is 4b, and the row-level refused branch
(sentence `This row has no settings page; nothing was opened.`) is covered by
execution in `tests/test_c100_settings_launch_wiring.py`, not by this round.
Frame 12.

## 5. Visual packet for the owner

1920x1080, no popups, coalesced to what proves each point; captions in
`packet/captions.md`.

| frame | what it proves |
| --- | --- |
| `01-dock-full-with-withheld-capsule.png` | seven tiles offered, the withheld capsule beside the dock, quiet desktop |
| `02-withheld-capsule-open-with-reason.png` | the withheld tile named with its reason sentence |
| `03-quick-controls-open.png` | four rows, every `Open Settings` enabled |
| `04-settings-panel.png` | the settings panel, with `Open system Settings` |
| `05-notification-centre.png` | notification centre, empty state stated honestly |
| `06-launcher-overlay.png` | applications overlay |
| `07-penguin-launcher-menu.png` | the penguin menu the overlay is reached from |
| `10-row-network-opens-its-own-page.png` | §4a — the row's own page in System Settings |
| `11-row-with-absent-module-opens-home-and-says-why.png` | §4b — home plus the resolver's sentence |
| `12-refused-target-opens-nothing-with-resolver-sentence.png` | §4c — nothing opened, and the sentence |

## 6. Run notes (what was prepared, and why each frame is trustworthy)

* **Notifications were inhibited, not ignored.**
  `org.freedesktop.Notifications.Inhibit("canopy-acceptance", …)` returned
  cookie `1` and `Inhibited` read `True` afterwards. A `notify-send` sent under
  the inhibition produced no banner, only Plasma's "1 notification was received
  while Do Not Disturb was active" hint, which was cleared by a plasmashell
  restart before any frame was taken.
* **Popup sources stopped.** `app-org.kde.discover.notifier@autostart.service`
  was stopped and masked (it drew an "Upgrade available" card over the dock
  band) and the Evolution alarm notifier was stopped. The harness stops
  `distro-release-*` itself.
* **Cold first frames.** Frames were re-shot rather than accepted from a lone
  capture: `tile-02-Mail.png` is Thunderbird's window before its account view
  painted, and it is kept as the harness wrote it; the window it describes was
  confirmed by `xprop` (`Mail, thunderbird_thunderbird`), not by the image.
* **Clicks are AT-SPI coordinates.** Every click in the settings round was
  computed from the live accessibility tree (`settings-round.sh click`), never
  from a constant; the tile centres came from the harness's own derivation
  (`click-round/tiles.tsv`).
* **Nothing was installed on the guest**; no desktop entry was written and no
  package was added. The only persistent guest changes are the notification
  inhibit (session-scoped), the masked Discover notifier unit, and the
  `DoNotDisturb` key.

## 7. Files

```
click-round/            the harness's own output: VERDICT, round.tsv, per-tile
                        frames and log slices, candidates.tsv, shell.log
packet/                 the owner packet (§5) and captions.md
settings-round/         three cases, each with console.txt, windows-before/after,
                        and the screenshot
rust-activation/        host Rust probe + counter, and the OFF build's shape
focus-round.log         the second-click attribution evidence (§2)
```
