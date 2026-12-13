# Calendar: the capability rule in the positive direction

2026-12-10. Guest `Canopy-Test-Plasma6`, Ubuntu 26.04 LTS (resolute), Plasma 6,
kernel 7.0.0-48-generic, one vCPU, 1920x1080.

The dock withholding rule had only ever been shown to *refuse*: with no calendar
application on the image the Calendar tile was withheld and the capsule said so
(`VERDICT: PASS offered=7 pass=7 fail=0 withheld=1`, Calendar `not-installed`).
That is half a proof. A rule that has only been seen to refuse is indistinguishable
from a rule that always refuses.

This directory is the other half, measured on the same image with the same binary
in all four states: an application appears, the tile returns, the click lands in a
real window; the application goes away, the tile withdraws, and the sentence is
still reachable on the capsule.

    build      dc536bfae371af3e31fb1881aadd6099c06043fa
               cmake -G Ninja -j1, -DCANOPY_RUST_LAUNCH=OFF (CMakeCache: CANOPY_RUST_LAUNCH:BOOL=OFF)
    artifact   /home/canopy/canopy-click-accept-dc536bfae371/prototype/classic/build/canopy-classic-spike
               sha256 cf22568b9cfb594146eef91ea90c3310ddaf3ef886dea878980c49ab8b28ff59
    harness    tools/qa/click_acceptance.sh --tree-ref dc536bfa
    flags      --approved-art-dir .../assets/approved --dock-clean-edges-review --enable-system-apps

## The rule, as the code states it

Dock population is one question, asked in one place. `SystemAppLauncher::tileOffered`
(`prototype/classic/SystemAppLauncher.cpp`) tries the tile's approved ids first and,
only when none of them is usable, the tile's *capability*:

```cpp
bool SystemAppLauncher::tileOffered(const QString &dockName) const {
    const QStringList approved = candidatesFor(dockName);
    if (approved.isEmpty())
        return false;                     // hostile-input guard, not dock policy
    if (!m_enabled)
        return true;                      // no opt-in, no survey of the machine
    if (anyShown(approved, nullptr))
        return true;
    // The tile's own capability: a calendar named by the session's registry is
    // a destination even though no approved vendor id exists.
    return anyShown(capabilityCandidates(dockName), nullptr);
}
```

The capability vocabulary is a literal pair, never caller-supplied:

```cpp
const CapabilityIntent kCapabilityIntents[] = {
    {"Calendar", "text/calendar", "Calendar"},
};
```

and `capabilityCandidates` offers the session's default handler for `text/calendar`
and then everything the registry registers for that type, keeping only entries GIO
says the session may show and whose `Categories=` contains `Calendar` as an exact
`;`-separated token (`declaresCategory`, padded-token match, missing key is never a
match). `refusalFor` walks the same two passes and answers `None` if either finds a
shown entry.

So there are two ways a real application restores the tile, and this round measured
both: an **approved id** (`org.gnome.Calendar.desktop` is the first row of the closed
table) and the **capability row** (an id the table never names, e.g. KDE's
`org.kde.korganizer.desktop`).

## What was installed, and why

**gnome-calendar 50.0-1, apt** — because its desktop id is already the first candidate
for Calendar in the closed table. Nothing in the tree changed between the two halves
of this A/B, so the tile flipping is caused by the machine and by nothing else.

    /usr/share/applications/org.gnome.Calendar.desktop
    Name=Calendar
    Exec=gnome-calendar %U
    Categories=GNOME;GTK;Office;Calendar;Core;
    MimeType=text/calendar;

**korganizer 4:25.12.3-0ubuntu1, apt** — second state, for the capability path. This id
appears nowhere in `SystemAppLauncher.cpp`'s table; the only reason it can be a
destination is the pair above.

    /usr/share/applications/org.kde.korganizer.desktop
    Name=KOrganizer
    Exec=korganizer %U
    Categories=Qt;KDE;Office;Calendar;
    MimeType=text/calendar;

(the same package also ships `korganizer-view.desktop`, which is `NoDisplay=true` and
declares no `Categories=` at all, so it is skipped both by `should_show` and by the
category test — as intended; it is the `.ics` handler, not a dock destination.)

## Direction 1 — the application appears: the tile returns and the click lands

`installed/` is the full harness round with gnome-calendar present.

    TILES=Browser,Mail,Files,Calendar,Photos,Music,Terminal,Settings
    VERDICT: PASS offered=8 pass=8 fail=0 withheld=0

    Calendar  launched  window=60817413  title "Calendar"  WM_CLASS gnome-calendar  PASS

and the product's own line, from `installed/shell.log`:

    CANOPY_APP_LAUNCH_REQUESTED: "Calendar"
    CANOPY_REMAINING_DOCK_LAUNCH_REQUESTED "Calendar"
    CANOPY_DOCK_ACTIVATED "Calendar" launched launch_window=late window=60817413 raise=accepted latency_ms=18215

`installed/candidates.tsv` records the resolution the launcher made:

    Calendar	org.gnome.Calendar.desktop	present	gnome-calendar
    Calendar	org.gnome.Evolution.desktop	absent	-

`02-calendar-launched-gnome-calendar.png` is the landing: GNOME Calendar on December
2026 beside the eight-tile dock (`01-dock-eight-tiles-calendar-installed.png`, capsule
absent because nothing is withheld). The harness's own frame for that click
(`installed/tile-04-Calendar.png`) came out black — the GTK app's first frame had not
arrived one second after the click under the software renderer — so the picture was
re-shot on the same binary in a follow-up pass whose transcript is
`landing-gnome-calendar.txt`:

    TILE_CENTRE=927,956
    LINE=CANOPY_DOCK_ACTIVATED "Calendar" launched launch_window=late window=56623109 raise=accepted latency_ms=6167
    TITLE="Calendar"
    WM_CLASS="gnome-calendar", "gnome-calendar"

## Direction 2 — the application goes away: the tile withdraws, the sentence stays

`apt-get remove gnome-calendar`, restart the shell, same binary. `removed/` is the
harness round:

    WITHHELD Calendar
    TILES=Browser,Mail,Files,Photos,Music,Terminal,Settings
    VERDICT: PASS offered=7 pass=7 fail=0 withheld=1
    Calendar  -  -  -  WITHHELD  withheld:not-installed

    CANOPY_DOCK_TILE_WITHHELD Calendar not-installed
    CANOPY_DOCK_TILES_OFFERED offered=7 declared=8

`removed/withheld.tsv`:

    Calendar	not-installed

The capsule is the owner-facing half of that: `04-dock-seven-tiles-calendar-not-offered.png`
shows the seven-tile dock with the pill **"Calendar not offered"** beside it, and
`05-withheld-capsule-open.png` shows what clicking the pill still says —

    One approved tile is not offered on this machine
    Calendar is not installed on this system

(`DockRefusalText::launchRefusal`, `NotInstalled`). The tile is gone; the reason is not.

## Direction 3 — the capability path, on an id the closed table never names

With gnome-calendar removed and korganizer installed, `capability-korganizer/`:

    VERDICT: PASS offered=8 pass=8 fail=0 withheld=0
    Calendar  launched  window=60817421  title "Calendar  — KOrganizer"  WM_CLASS korganizer  PASS

    CANOPY_DOCK_ACTIVATED "Calendar" launched launch_window=late window=60817421 raise=accepted latency_ms=28500

No approved id existed in that state; the tile was offered and the click landed only
because KOrganizer declares `Calendar` and registers `text/calendar`. That is the
capability rule succeeding on a real image, by the path the rule was written for.

## Final state

korganizer removed, shell restarted, `baseline-restored/shell.log`:

    CANOPY_DOCK_TILE_WITHHELD Calendar not-installed
    CANOPY_DOCK_TILES_OFFERED offered=7 declared=8

The image is back where it started. The only `text/calendar` handler left is LibreOffice
Writer (`Categories=Office;WordProcessor;`), which correctly does not qualify — it is a
word processor, not a calendar.

## Honest limits

* The withheld sentence is the launcher's *reason*, not a survey of the disk. `NotInstalled`
  means "no approved id resolved and no capability candidate qualified"; the words it
  prints are "Calendar is not installed on this system", which happens to be true here
  and would read falsely on a machine whose only calendar app declared the wrong
  category. Not changed in this round — recorded, not papered over.
* Four states, one artifact: the numbers above are one run each, on one image, at one
  commit. They are not a distribution.
* Mail's reported window id is hexadecimal in some rows (`0x03800015`) because the
  harness falls back to a `wmctrl` diff when the product reports `launch_window=not_found`;
  that predates this round and is not part of it.
* The gnome-calendar landing frame needed a second pass (see Direction 1). The click that
  produced it is the same click, on the same binary; both transcripts are kept.

## Reproduce

    VBoxManage startvm 3aecd840-4dd6-4481-913f-64a289da406d --type headless
    ssh -i ~/.ssh/canopy_plasma6_ed25519 -p 2223 canopy@127.0.0.1 \
        'sudo apt-get install -y gnome-calendar'

    tools/qa/click_acceptance.sh --tree-ref dc536bfa \
        --out-dir docs/evidence/dock-calendar-capability-20261210/installed

    ssh -i ~/.ssh/canopy_plasma6_ed25519 -p 2223 canopy@127.0.0.1 \
        'sudo apt-get remove -y gnome-calendar'

    tools/qa/click_acceptance.sh --tree-ref dc536bfa \
        --build-path <same guest artifact> \
        --out-dir docs/evidence/dock-calendar-capability-20261210/removed
