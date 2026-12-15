# canopy-launch

The Classic dock's launch allowlist, its decision order, its refusal sentences,
one validated launch plan and one dock activation outcome, written in Rust.

**Which table is live is the CMake option's choice, not this crate's.**
`CANOPY_RUST_LAUNCH` is ON by default: it defines `CANOPY_RUST_LAUNCH` for
`canopy-classic-spike`, links the staticlib from `../canopy-launch-capi`, and
`SystemAppLauncher::candidatesFor()` reads this crate's table through the C
face; the C++ literal is not compiled into that build. `CANOPY_RUST_LAUNCH=OFF`
compiles `prototype/classic/SystemAppLauncher.cpp`'s literal instead, and this
crate is only a checked mirror.

Both arrangements are held to one table:

* `tests/parity.rs` parses `SystemAppLauncher.cpp` and `DockRefusalText.cpp`
  and fails when this crate's table, tokens or sentences disagree;
* `tests/test_rust_launch_table_parity.py` parses both table files in both
  directions, so an id added to either file alone is red;
* `prototype/classic/tests/RustLaunchTableProbe.cpp` prints what the shipped
  launcher answers, and its ON and OFF dumps must be byte-identical.

It is its own workspace root: the shared `rust/Cargo.toml` workspace is pinned by
`.github/workflows/rust.yml`'s dependency allowlist, and admitting a new member
needs a `.github/` change. So `cargo test --workspace` in `rust/` never sees this
crate. The gate that does run it is the CMake build: `CANOPY_RUST_LAUNCH` is ON
by default, and with it the classic CMake tree registers `cargo test --locked`
for this crate and for `../canopy-launch-capi` as the CTest tests
`canopy-rust-launch-crate-tests` and `canopy-rust-launch-capi-crate-tests`, and for the activation entry too -
including the three buffer-size refusals and the panic-after-success case.
`tools/ci/run_qt_tests.sh` builds the four probes (table, plan, activation,
launch refusal) and asks ctest for all four names, so `cargo test --workspace` is
not the only thing that runs these tests. Run the same tests by hand from this
directory:

```
cargo test --locked      # 76 tests: 35 unit (table, decide, plan, activation,
                         # refusal), 11 decision matrix, 11 activation matrix,
                         # 6 activation parity, 5 presence guarantees,
                         # 6 source-parity, 2 export-caller audit
```

`tests/export_callers.rs` is the audit that keeps this crate honest about what
the product actually calls. It reads `canopy_launch.h` and every shipped
`.cpp`/`.h` under `prototype/classic/` and fails when an export is classified by
nothing, when a `PRODUCT` entry loses its caller, or when the `PROBE_ONLY`
allowlist names an entry the header no longer declares. The full table, with
each symbol's caller and verdict, is `docs/rust-export-caller-audit-20261210.md`.

The plan module (`src/plan.rs`, C entry `canopy_launch_plan()`) is the one
entry that carries a decision, its id, its token and the sentence that refusal
earns. It is also the shipped dock's launch refusal now: `SystemAppLauncher.cpp`
gathers the facts and `DockLaunchRefusal.cpp` asks this entry, so the C++ fold
that used to answer is compiled only into a tree built without Rust.

It takes a single sheet with two line shapes: `+<desktop-id>` for a shown table
entry, `-<desktop-id>` for a present-but-hidden one, and
`@<+|-><mime>;<categories>;<out|row>;<desktop-id>` for an entry the session's
registry offers for the tile's kind but no table row names - the Calendar case,
where the approved ids are GNOME's and the image may ship KDE's. So the two-list
hybrid that can pass `NULL` for `hidden` has no spelling here: one id stated
twice is a `PlanError`, not a "visibility wins" answer. A row line for an id
outside the label's closed row is refused, a capability clause must name the one
role type the label declares, and a clause that restates a row id is refused
because the row channel already stated it. A plan whose id or sentence does not
fit its buffer is `-1` rather than half an answer. `tests/parity.rs` pins the
sentences to `DockRefusalText.cpp` and the capability table to the three copies
of it; the plan module's own test pins the hidden sentence to
`LauncherOverlay.qml` and `dock_activation_outcome.py`, and
`prototype/classic/tests/RustLaunchProbe.cpp` drives the C entry.

The activation module (`src/activation.rs`, C entry
`canopy_launch_activation_plan()`) is the second such entry: one dock click in,
the intent, the token, the `CANOPY_DOCK_ACTIVATED` line, the refusal sentence,
the companion `CANOPY_DOCK_FOCUS_*` line and the window it named out. It is a
pure fold, which is why it belongs here rather than beside the click handler:
`canopy_features/dock/dock_activation_outcome.py` already says of itself that it
never opens a display, a socket, a file or a process, and the GIO launch, the
xcb raise and the window observer that produce its facts all live in
`prototype/classic/main.cpp`. What moved is the part that decides what the facts
*mean*; what stayed is the part that observes them and performs the one action.

Its inputs come from a single fact sheet, `key=value` per line, and the four
nullable booleans the Python table takes (`raise_accepted`, `read_back`,
`launch_accepted`, `preview_visible`) plus its three launch-observation fields
are closed sets whose unknown member is spelled - `raise=unattempted`,
`read_back=unobserved`, `launch=unattempted`,
`launch_observation=unobserved`, `preview=unobserved` - so no caller can pass
`NULL` for "I did not look". An accepted launch without an observed live process
answers `requested`; only `launch_observation=started` earns `launched`.
Presence is one value (`absent|hidden|visible`), so Python's impossible
`installed=false, hidden=true` has no spelling, and a sentence is derived from a
`Cause` rather than paired with a reason by hand, so `unavailable` can never be
shown with the wrong one of its two sentences. A sheet that names an unknown key,
states one twice, invents a window id, or attributes a window against its own
evidence is refused whole: every output is cleared and the call answers `-1`.

`rust/canopy-launch-capi` compiles these modules into a `staticlib` and is what
the `CANOPY_RUST_LAUNCH` CMake option builds; it also holds its own C-face tests
for `canopy_launch_candidates()`, run by the same gate as
`canopy-rust-launch-capi-crate-tests`, and for the activation entry too -
including the three buffer-size refusals and the panic-after-success case.

To build the table probe without the option, for the ON/OFF comparison, compile
the same source against the same translation unit with no definition:

```
c++ -std=c++17 -I prototype/classic $(pkg-config --cflags Qt6Core) \
    prototype/classic/tests/RustLaunchTableProbe.cpp \
    prototype/classic/SystemAppLauncher.cpp prototype/classic/SafeUriOpen.cpp \
    $(pkg-config --libs Qt6Core) -o table-probe-off
```

Deleting the C++ literal is a later PR, after a fake-GIO subject can prove the
ON build's launches end to end; this one keeps both tables and proves they
agree.

`tests/activation_parity.rs` holds the activation table to the Python one two
ways. It parses the Python module's `TILES`, `SURFACES`, `REASONS`,
`BARE_OUTCOMES` and `PREVIEW_STATES` and compares them to this crate's
vocabulary and sentences (with the C++ composer covering the causes it
renders), and it *runs* the Python table over 77,832 worlds - every combination
of presence, running, backend, grant, launcher, raise, read-back, launch,
launch observation, window list and surface state, for every tile - comparing the intent, token,
line, sentence, companion log, window id, verification basis and preview
direction case by case. The oracle is the Python module itself, so the test
fails rather than skipping when there is no interpreter: a parity claim nobody
checked is not a claim. `tests/activation_matrix.rs` states the properties that
survive the migration, so the guarantee is still written down after the Python
table is gone.
