# The GIO arm, on the real registry, in the Plasma 6 guest — 2026-12-10

Base `integration/canopy-plasma6-20261127` at `43295934` (PR #1318). Branch
`feat/gio-refusal-guest-20261210`.

PR #1318 moved the launch-refusal decision into `rust/canopy-launch` and left
the old fold compiled only under `if(NOT CANOPY_RUST_LAUNCH)`. Its evidence was
Windows-only: the fake-GIO fixture exercised the OFF arm over call sequences and
`canopy-rust-launch-refusal-probe` compared Rust with the mirror over 14,205
sheets, but the `CANOPY_HAVE_GIO` arm was never compiled and the capability path
was never asked the guest's real desktop registry. This run does both, in the
`Canopy-Test-Plasma6` guest.

## What was run

Guest: VirtualBox `Canopy-Test-Plasma6`, `ssh -p 2223 canopy@127.0.0.1`,
Ubuntu 26.04 LTS, 1 vCPU, Plasma 6 X11 session already running. Every build was
`-j1`. `prototype/classic` was copied with `git archive` from the branch head, so
the guest built exactly the tree in this PR.

1. `dpkg -l | wc -l` before `libglib2.0-dev`: **2583**; after
   `sudo apt-get install -y --no-install-recommends libglib2.0-dev pkg-config`:
   **2583**, with apt reporting `0 upgraded, 0 newly installed, 0 to remove`.
   The package was already installed (`2.88.0-1ubuntu0.1`), so the guest did not
   need an install. `pkg-config --modversion gio-unix-2.0` = `2.88.0`.
2. Configure, ON arm (see `configure.txt`):

       cmake -S prototype/classic -B build/classic -DCMAKE_BUILD_TYPE=Release \
             -DCANOPY_RUST_LAUNCH=ON -DCMAKE_EXPORT_COMPILE_COMMANDS=ON

   The configure output states the arm:

       -- gio-unix-2.0 dev package present: CANOPY_HAVE_GIO=1 (native app launching compiled)

   and the actual compile command for `SystemAppLauncher.cpp` carries both
   definitions (`compile-lines.txt`):

       ## build/classic
       -DCANOPY_HAVE_GIO=1
       -DCANOPY_RUST_LAUNCH=1

   `cmake --build build/classic -j1` finished `EXIT=0` at `[100%]`.
3. `canopy-rust-launch-refusal-probe` in the guest: **exit 0**, `14205 worlds
   compared, 0 disagreement(s), 4 sheet(s) refused for a foreign MIME clause`
   (`probe.txt`).
4. The capability path against the real registry, both directions, with the
   shipped `SystemAppLauncher` (`canopy-capability-registry-probe`, added by
   this PR). The probe was run with the Plasma session's own environment
   (`DISPLAY=:0`, `DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus`,
   `XDG_RUNTIME_DIR=/run/user/1000`, `XDG_CURRENT_DESKTOP=KDE`, and the click
   round's `XDG_DATA_DIRS`), so the lookup and the launch are the session's, not
   a bare SSH shell's.

   Before installing a calendar (`acceptance-before.txt`; `registry-before.txt`):

       CAPABILITY_REGISTRY gio=1 rust=1 label=Calendar
       CAPABILITY_REGISTRY approved=org.gnome.Calendar.desktop,org.gnome.Evolution.desktop
       CAPABILITY_REGISTRY capabilityIds=-
       CAPABILITY_REGISTRY refusal token=not-installed code=1 canLaunch=0 tileOffered=0 sentence="Calendar is not installed on this system"

   This is the honest refusal even though `text/calendar` has handlers:
   Thunderbird is the session default and declares `Network;Email`, LibreOffice
   Writer declares `Office;WordProcessor`; neither declares `Calendar`, so none
   is a calendar. The failure line is the true sentence, not "could not be
   launched".

   After `sudo apt-get install -y korganizer` (apt: `1 newly installed`;
   `package-install.txt`; `acceptance-after.txt`, `registry-after.txt`):

       CAPABILITY_REGISTRY gio=1 rust=1 label=Calendar
       CAPABILITY_REGISTRY approved=org.gnome.Calendar.desktop,org.gnome.Evolution.desktop
       CAPABILITY_REGISTRY capabilityIds=org.kde.korganizer.desktop
       CAPABILITY_REGISTRY refusal token=available code=0 canLaunch=1 tileOffered=1 sentence="Calendar could not be launched"
       CANOPY_APP_LAUNCH_REQUESTED: "Calendar"
       CAPABILITY_REGISTRY launch requested=1
       CAPABILITY_REGISTRY windowToken korganizer -> Calendar

   `capabilityIds` excludes `korganizer-view.desktop` (the new session default)
   because that entry declares no `Categories`; `org.kde.korganizer.desktop`
   declares `Qt;KDE;Office;Calendar`. `launch()` reached GIO
   (`CANOPY_APP_LAUNCH_REQUESTED`, `/usr/bin/korganizer` present as a process),
   and the window token `korganizer` resolves to `Calendar`, so the observer can
   attribute the window the click opened. The raw `acceptance-after.txt`
   continues after these lines with KOrganizer's own Akonadi model output: the
   program GIO spawned inherited the probe's stdout, which is one more sign that
   a real program ran rather than a line being printed.
5. OFF arm, same commit, same guest, after removing `korganizer` and re-adding it
   (`acceptance-off-before.txt`, `acceptance-off-after.txt`). The tree was
   configured twice because CMakeLists deliberately drops a stale OFF cache entry
   on the first configure of a new tree (`configure-off-first.txt` shows the
   NOTICE; `off-cache.txt` shows `CANOPY_RUST_LAUNCH:BOOL=OFF` and the OFF compile
   line). `compile-lines.txt` shows the OFF compile of `SystemAppLauncher.cpp`
   has `-DCANOPY_HAVE_GIO=1` and no `-DCANOPY_RUST_LAUNCH=1`.

   The OFF arm answers identically in both directions:

       before: token=not-installed code=1 canLaunch=0 tileOffered=0 sentence="Calendar is not installed on this system"
       after:  token=available code=0 canLaunch=1 tileOffered=1 sentence="Calendar could not be launched"
               CANOPY_APP_LAUNCH_REQUESTED: "Calendar"
               launch requested=1
               windowToken korganizer -> Calendar

   Only the OFF probe target was built, not the whole OFF shell: the arm under
   test is the refusal boundary, and that target compiles the same
   `SystemAppLauncher.cpp` with the same definitions the OFF shell uses.

## What was only read

* `rust/canopy-launch/src/{decide,refusal,plan}.rs`, `DockLaunchRefusal.*`,
  `SystemAppLauncherRefusalMirror.*`, `SystemAppLauncher.*` and
  `tests/LaunchRefusalProbe.cpp` were read to understand the fold; no Rust code
  was changed.
* `tools/qa/guest_click_round.sh`'s `intent_handler()` (register the role MIME
  **and** declare the intent category) is the independent statement of the rule;
  the registry listing above matches it by hand for every installed handler.
* No dock QML or `DockTile.qml` was touched.

## Refuted or surprising premises

* `libglib2.0-dev` was already installed in the guest, so there was nothing to
  install; the before/after package count is unchanged at 2583.
* `~/.cargo/bin` was **not** on `PATH` in a login shell (`bash -lc 'cargo
  --version'` said `command not found`); every build exported
  `PATH="$HOME/.cargo/bin:$PATH"`. The toolchain itself is the promised
  `cargo 1.100.1` / `rustc 1.100.1`.
* Installing `korganizer` made `korganizer-view.desktop` the session default for
  `text/calendar`. It is not a false positive: it declares no `Categories`, is
  filtered, and the tile starts `org.kde.korganizer.desktop` instead.
* `dpkg -l | wc -l` stayed at 2583 across the `korganizer` install even though
  apt reported `1 newly installed`; `dpkg-query` now counts 2578 installed
  packages. The raw numbers are recorded here rather than reconciled.
* The guest's `ptrace_scope` was not changed by this run.

## Result

No product defect was found: on the real GIO arm, with the real registry, the
capability fallback is refused with the true sentence before a calendar exists
and offered, launched and attributable after one is installed, and the OFF arm
agrees in both directions. This PR therefore changes no product behaviour. It
adds the probe that makes the guest run repeatable, the CMake target that builds
it in both arms, and one `message(STATUS ...)` so a configure log states which
GIO arm it selected. No Python test or test method was added.

## Commands

    # copy the exact head into the guest
    git archive --format=tar HEAD | ssh ... canopy@127.0.0.1 'rm -rf ~/gio-refusal-43295934 && mkdir -p ~/gio-refusal-43295934 && tar -xf - -C ~/gio-refusal-43295934'

    cd ~/gio-refusal-43295934
    export PATH="$HOME/.cargo/bin:$PATH"
    cmake -S prototype/classic -B build/classic -DCMAKE_BUILD_TYPE=Release -DCANOPY_RUST_LAUNCH=ON -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
    cmake --build build/classic -j1
    build/classic/canopy-rust-launch-refusal-probe

    export DISPLAY=:0 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
           XDG_RUNTIME_DIR=/run/user/1000 XDG_CURRENT_DESKTOP=KDE \
           XDG_SESSION_TYPE=x11 \
           XDG_DATA_DIRS=/usr/share/plasma:/usr/local/share:/usr/share:/var/lib/snapd/desktop
    build/classic/canopy-capability-registry-probe Calendar --expect=not-installed
    sudo apt-get install -y korganizer
    build/classic/canopy-capability-registry-probe Calendar --launch --expect=available

    cmake -S prototype/classic -B build/classic-off -DCMAKE_BUILD_TYPE=Release -DCANOPY_RUST_LAUNCH=OFF
    cmake -S prototype/classic -B build/classic-off -DCMAKE_BUILD_TYPE=Release -DCANOPY_RUST_LAUNCH=OFF -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
    cmake --build build/classic-off --target canopy-capability-registry-probe -j1
    build/classic-off/canopy-capability-registry-probe Calendar --expect=not-installed
    sudo apt-get install -y korganizer
    build/classic-off/canopy-capability-registry-probe Calendar --launch --expect=available
