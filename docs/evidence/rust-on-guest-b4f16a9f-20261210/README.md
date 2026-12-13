# Rust runs in a product build: the ON build on `Canopy-Test-Plasma6`

Measured on `Canopy-Test-Plasma6` (Plasma 6, X11 on `:0` at 1920x1080, 1 vCPU,
Ubuntu 26.04) on 2026-12-10, against trunk `b4f16a9f`.

This closes the standing gap in `docs/evidence/guest-acceptance-f53762eb-20261210`
§3: every guest run before this one was built `-DCANOPY_RUST_LAUNCH=OFF`,
because the image had no `cargo`/`rustc`, so the dock activation line on the
guest came from `DockActivationMirror.cpp` and `strings -a` found zero
occurrences of `canopy_launch_activation_plan` in the artifact. Both halves of
that are now false: the guest has a toolchain, the artifact is built ON, and the
line a real click produced was composed by `rust/canopy-launch`.

Three things the task asked for turned out to be impossible as stated, and the
measurements are written as they came out rather than bent to the request. They
are named in §5 before the evidence, so nobody has to hunt for them.

## 1. What was run

```
# guest toolchain (no apt; the image's package set is unchanged)
curl https://sh.rustup.rs -o /tmp/rustup-init.sh
bash /tmp/rustup-init.sh -y --profile minimal --default-toolchain stable --no-modify-path

# the source: git archive of the trunk commit, extracted in the guest
git archive --format=tar --prefix=canopy-rust-on-b4f16a9f/ b4f16a9f | ...
tar xzf canopy-b4f16a9f.tar.gz -C ~/on-build

# ON, twice, then the build
cmake -S prototype/classic -B prototype/classic/build -G Ninja \
      -DCMAKE_BUILD_TYPE=Release -DCANOPY_RUST_LAUNCH=ON
cmake -S prototype/classic -B prototype/classic/build -G Ninja \
      -DCMAKE_BUILD_TYPE=Release -DCANOPY_RUST_LAUNCH=ON
cmake --build prototype/classic/build -j1 --target canopy-classic-spike

# the round
tools/qa/click_acceptance.sh --tree-ref b4f16a9f \
    --out-dir docs/evidence/rust-on-guest-b4f16a9f-20261210/click-round-on \
    --build-path /home/canopy/on-build/canopy-rust-on-b4f16a9f/prototype/classic/build/canopy-classic-spike
```

| item | value |
| --- | --- |
| toolchain | rustup 1.29.3, rustc/cargo 1.100.1 (`rust/rust-toolchain.toml` pins 1.100.1 — the same version) |
| ON build | 362.34s wall, `-j1`, 64 edges, exit 0 |
| ON artifact | 9 891 864 bytes, `strings -a` finds `canopy_launch_activation_plan` |
| OFF build (control) | 709.36s wall, `-j1`, 63 edges, exit 0 |
| OFF artifact | 4 477 616 bytes, the mirror instead of the Rust entry |

How the toolchain was installed, and every version, is in `toolchain.txt`. The
Rust step itself is 2.16s of the 362s — see `build-on.txt` and §6.

## 2. The build really links Rust

`linkage.txt` has all four instruments; the table is the argument:

| `strings -a \| grep -c` | ON | OFF |
| --- | --- | --- |
| `canopy_launch_activation_plan` | 1 | 0 |
| `canopy_launch_activation_reads` | 1 | 0 |
| `canopy_launch_candidates` | 2 | 0 |
| `canopy_launch_last_error` | 1 | 0 |
| `DockActivationMirror` | 0 | 1 |
| `mirrorDecide` | 0 | 2 |

Neither artifact contains the other's owner. `nm` shows `T` definitions, not `U`
references: the Rust entry points are in the executable. The mirror, which is
what the OFF build ships and what every earlier guest run executed, is not in
the ON binary at all — the CMakeLists only adds `DockActivationMirror.cpp` to
`canopy-classic-spike` under `if(NOT CANOPY_RUST_LAUNCH)`, and the build log has
no such edge.

## 3. Rust answered a real click

`canopy_launch_activation_reads()` is a per-thread `Cell` in the CAPI. The
product never prints it, so it was read from the running process: gdb attaches,
selects the main thread, and calls the export before and after ONE ordinary X11
click at the Browser tile's own AT-SPI-derived centre (`reads-across-a-click.txt`).

```
== on/Browser second click (FOCUS branch, ON build) ==
reads_before=0
line=CANOPY_DOCK_ACTIVATED "Browser" focused
  log: CANOPY_DOCK_FOCUS_RAISE_REQUESTED "Browser" 67108885
reads_after=1
delta=1
```

and the same measurement on the OFF artifact, same click, same two lines:

```
reads_before=NO-SYMBOL
line=CANOPY_DOCK_ACTIVATED "Browser" focused
  log: CANOPY_DOCK_FOCUS_RAISE_REQUESTED "Browser" 67108885
reads_after=NO-SYMBOL
gdb: No symbol "canopy_launch_activation_reads" in current context.
```

That pair is the whole of point 3: the counter exists, is owned by Rust, and
advances by exactly one across the click whose line it produced; on the OFF
build the same click produces the same line and the counter does not exist,
because `DockActivation.cpp`'s OFF arm returns 0 from `decisions()` without
calling anything.

`parity-probe.txt` adds the in-tree comparison, which is now runnable on the
guest rather than only on a host:

```
PASS dock activation: 19512 worlds, Rust and the C++ mirror agree, 19525 reads through canopy_launch_activation_plan
```

## 4. Does the ON build behave identically? Yes, on every decision field

Both rounds, same commit, same clean session (only the desktop and plasmashell
before the shell started), same harness, same tile centres — the two
`tiles.tsv` files are byte-identical and so are the two `candidates.tsv` files.

```
ON   VERDICT: PASS offered=7 pass=7 fail=0 withheld=1
OFF  VERDICT: PASS offered=7 pass=7 fail=0 withheld=1
```

| tile | ON | OFF |
| --- | --- | --- |
| Browser | `launched launch_window=late window=67108885 raise=accepted latency_ms=9841` | `… late window=67108885 … 11089` |
| Mail | `launched … late window=69206037 … 16928` | `… late window=69206037 … 14834` |
| Files | `preview opened` | `preview opened` |
| Photos | `launched … late window=71303181 … 4942` | `… late window=71303181 … 6502` |
| Music | `launched … **found** window=73400338 … 1941` | `… late window=73400338 … 6796` |
| Terminal | `launched … **found** window=75497485 … 1628` | `… late window=75497485 … 7304` |
| Settings | `panel` | `panel` |
| Calendar | withheld `not-installed` | withheld `not-installed` |

Token, window id, `raise=accepted`, verdict, offered/withheld counts and the
withheld reason are the same down to the ids. Two differences, both recorded
rather than smoothed:

* **`launch_window=found` vs `late`, and the latencies.** This is the shell's own
  poll label for *when* the window was attributed, not what was decided: the
  same window id was claimed and found in both rounds, and the same tile that
  read `found` at 1.6s in the ON round reads `late` at 3.4s when re-clicked on
  the ON build from a cold Konsole (measured separately, §6). It moves with
  machine load on a single vCPU, in both directions, on either build.
* **The Terminal tile's Konsole window title:** `canopy-rust-on-b4f16a9f : bash —
  Konsole` in the ON round, `Built-in — Konsole` in the OFF one. The title is
  Konsole's own (its profile/title template on the guest), not a field the fold
  produces; the shell's launch line, the window id and the raise are identical,
  and the harness's title check passed in both rounds. A cold Konsole re-launch
  on the ON build reproduced the directory form, so this is not ON/OFF
  dependent as far as one repeat can tell — it is guest Konsole state, and it is
  left explained only that far.

One more divergence that is *not* ON/OFF: `SettingsPanel.qml:1379 TypeError:
Property 'settableValues' … is not a function` appears eight times in both
rounds' logs. Pre-existing at this commit, identical in both builds, outside
this task's subject, and named here so it is on the record rather than
discovered later.

The refusal sentence for the withheld tile is composed by `DockRefusalText.cpp`
in both builds — the fold does not produce it, and both rounds' shell logs carry
the same `CANOPY_DOCK_TILE_WITHHELD Calendar not-installed` that the harness
reconciles against. The card's own sentence is not what this packet is about, but
it is in the frames: `click-round-on/tile-01-Browser.png` carries the withheld
capsule beside the dock reading `Calendar not offered`, the same words the OFF
round in `guest-acceptance-f53762eb-20261210` recorded.

## 5. Where the task and the tree disagree

1. **`ldd` cannot show the CAPI as a runtime dependency, because it is not one.**
   `rust/canopy-launch-capi` is built as a staticlib and imported as
   `STATIC IMPORTED` (CMakeLists:211). There is no `.so` to depend on. The ON and
   OFF artifacts link the *same* 84 shared objects. Static linkage is proved
   instead by the link line naming `rust-launch/release/libcanopy_launch_capi.a`
   (`file`: "current ar archive", 23.7 MB), by `nm` showing `T` definitions, and
   by `strings -a` — which is also where the mirror leaves the binary.
2. **"Configure twice so the ON cache drop actually happens" cannot happen for
   ON.** The drop fires only when the cache holds `OFF` and the marker is
   absent; a fresh tree asking for ON has nothing stale to drop, so pass 1 and
   pass 2 both land ON and neither prints the NOTICE. Both passes were still
   run, and `two-pass.txt` demonstrates the drop verbatim in the direction where
   it exists (OFF on a fresh tree), including the fact that pass 1 no longer
   fails on `find_program(cargo REQUIRED)` now that cargo is installed — the
   `pass1_exit=1` in the earlier packet is gone.
3. **The counter is not observable from a product surface.** It is per-thread and
   the product reads it nowhere, so "moves across a real click" needed gdb
   (§3), and gdb needed `kernel.yama.ptrace_scope=0` on the guest (restored to 1
   afterwards). Nothing in the tree was changed to make the measurement
   possible.
4. **The fold is not on the launch path.** `dock::decide()` has two call sites in
   `main.cpp` — `reportDockFocus()` and `reportRunningDockRefusal()`. A click
   that launches a tile never enters Rust. So the honest statement is narrower
   than "the dock decided this click in Rust": the counter reads 0 after a whole
   eight-tile launch round and 1 after the first focus click, both measured.

## 6. Run notes

* **Build times, honestly.** ON: **6m02s** at `-j1` on an idle 1-vCPU guest,
  including 2.16s of cargo. That is affordable for routine ON acceptance. The
  11m49s OFF control is *not* the ON/OFF delta — it ran with a previous shell
  and five of its applications still resident on the same single vCPU. What the
  option costs in build time is one edge.
* **The ON artifact is 2.2x the OFF one** (9.9 MB vs 4.5 MB): Rust's std is
  linked into the staticlib and thence into the executable; neither build is
  stripped. Recorded as a consequence of the ON default, not as a judgement on
  it.
* **The OFF round's build directory was named `build`.** `tools/qa/click_acceptance.sh`
  derives the approved-art directory by stripping `/prototype/classic/build/`
  from the artifact path (`approved_art_for()`), so a `--build-path` under
  `build-off/` resolves to a path that does not exist and the harness refuses
  with exit 2. The OFF tree was therefore renamed into place for its round and
  renamed back afterwards. No file was edited; the ON tree stayed under `build`.
* **Session preparation.** Display set to 1920x1080; the "Upgrade available"
  distro-release card was dismissed by restarting plasmashell with
  `DoNotDisturb.Until` set (it had been stopped/masked by an earlier packet);
  before the OFF round every launched application (Firefox, Thunderbird,
  Gwenview, Elisa, Konsole) was closed so both rounds started from the same
  state; the shell is only ever stopped by exact `comm` (`pgrep -x`), one pid at
  a time, never `pkill -f`.
* **Guest changes, all of them.** The rustup installation (§1); the
  `ptrace_scope` flip and restore (§5.3); the `DoNotDisturb` key. No package was
  installed, no image upgrade, no desktop entry written. The VM was powered off
  cleanly at the end.
* **Click provenance.** Every click in this packet is at a coordinate the
  harness derived from the live AT-SPI tree in the same run, written to
  `tiles.tsv`; the gdb measurements reuse those coordinates and are labelled
  with them.

## 7. Files

```
toolchain.txt           how Rust was installed, and every version
two-pass.txt            the configure ritual, measured for ON and for OFF
build-on.txt            the ON build: wall time, the cargo edge, the artifact
build-off.txt           the OFF control: wall time, the mirror edge, the artifact
linkage.txt             strings/nm/link-line/file/ldd, both artifacts
reads-across-a-click.txt  the counter across a real click, both builds
parity-probe.txt        the 19,512-world probe, run in the guest
click-round-on/         the harness's own output for the ON build
click-round-off/        the harness's own output for the OFF control
```

The two `click-round-*` directories are the harness's unmodified output:
`VERDICT`, `round.tsv`, `tiles.tsv`, per-tile frames and log slices,
`candidates.tsv`, `shell.log`.
