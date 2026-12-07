# Contributing to Canopy

Canopy is an experimental Plasma 6 and KWin shell. This file covers branch and
merge rules, review, pins, protected assets and the Rust lane.
[docs/QUALITY.md](docs/QUALITY.md) holds the gate inventory, pin table and commands.

## Branch and merge rules

- Branch from the trunk and open one PR against
  `integration/canopy-plasma6-20261127`. That is the only merge target.
- Never open a PR against `main`. It is protected and nothing integrates there.
- Do not open a draft PR. Keep incomplete work on its branch.
- Never force-push a shared branch. Rebase onto the current trunk instead of
  merging the trunk into your branch.
- Every required check must be green at the exact head SHA that merges. Status
  checks are strict, so the head must also contain the current trunk tip; a
  push after a green run discards that run.
- Required checks: `foundation`, `qt-evidence`, `fake-gio-launch-fixture`.
  Query the live values instead of trusting this page:

```bash
git ls-remote origin refs/heads/integration/canopy-plasma6-20261127
gh api repos/DevTunaSoft/Canopy/branches/integration%2Fcanopy-plasma6-20261127/protection
```

- Green checks are not merge authorization. A protected visual change and a
  high-risk security change still need owner approval.
- The current trunk SHA, the day's merge count and the traps that cost cycles
  are in [docs/MERGE_LEDGER.md](docs/MERGE_LEDGER.md); read it before planning
  a landing.

## Independent review

- The author never reviews or merges their own change, and states the SHA reviewed.
- Trunk protection requires zero approving reviews with `enforce_admins=true`
  (checked 2026-12-03); independent review is still required, by this section.
- `main` protection requires one distinct human approving review with
  `enforce_admins=true`. One account, `DevTunaSoft`, is authenticated and
  authors the PRs, so a single collaborator cannot satisfy that rule: GitHub
  does not let an author approve their own PR. Handling: never self-approve,
  never impersonate a reviewer, never request a bypass. Leave the PR unmerged,
  record the exact owner action it needs in the PR body, and continue with
  unrelated work.
- Holds #151, #278 and #279 remain binding; general authorization does not
  waive them.

## Pins

- A pin is a checked-in digest or count that fails when a guarded input changes,
  printing the actual value next to the pinned one.
- Do not edit a pin to match your own change unless the guarded input changed on
  purpose and is reviewed. When a pin must move, the PR body names the pin, its
  file, the old value, the new value and why the input changed. A visual change
  also needs owner approval.
- Pins: `BASE_VISUAL_PROJECTION_SHA256`
  ([tests/test_classic_status_a11y.py](tests/test_classic_status_a11y.py)),
  `RENDERED_VISUAL_SHA256`
  ([tests/test_nd041_native_settings_controls_wiring.py](tests/test_nd041_native_settings_controls_wiring.py)),
  `PROTECTED_FILES`
  ([tools/protected_asset_guard.py](tools/protected_asset_guard.py)), the git
  blob pins ([tests/test_classic_qt_source.py](tests/test_classic_qt_source.py)),
  `REVIEWED_LAUNCH_SITES`
  ([tests/test_safe_uri_open_gate_matrix.py](tests/test_safe_uri_open_gate_matrix.py))
  and the toolchain channel in `rust/rust-toolchain.toml`. What each records and
  when it may move: [docs/QUALITY.md](docs/QUALITY.md#pins).

## Protected assets

Owner-approved and pinned byte for byte: `prototype/classic/DockTile.qml` and
`prototype/classic/Theme.qml`; both wallpaper copies under
`assets/approved/wallpaper/` and `assets/wallpapers/`; the eight icon masters
in `assets/owner_icons_20261126/icons/`; the eight approved PNGs in
`assets/approved/icons/`; and `assets/approved/manifest.json`.

A change to any protected file or either manifest needs owner approval before
merge. A green guard only proves the bytes are pinned; it is not approval of a
replacement. Never add, replace, recompress, symlink or regenerate art, and the
owner-icons manifest is a preview opt-in, not approval of the default UI.

## Run the full verdict, the suite, or one gate

`python tools/check_foundation.py` is the whole `foundation` verdict: the shape
checks, the CI evidence steps and the full unittest suite, run through
`tools/run_tests.py`'s shards. It prints `PASS` only when every step passed,
and it prints the suite's wall time and shard count.

Run one gate at a time. The gate holds the merge train's lock
(`tools/qa/integrator_lock.py`) while it runs, because nine suite modules use a
machine-wide resource; a second gate on the same host refuses to start and
names the holder (`--lock-wait SECONDS` waits instead). A failure inside one of
the units listed under `LOAD_SENSITIVE` is reported as neither a pass nor a
product failure — re-run on an idle host for the product verdict. That list is
currently empty: the units it named bounded a child by a fixed timeout and now
wait for its exit or output under a stated deadline.

The suite on its own:

```bash
python tools/run_tests.py
```

This executes every test that `python -m unittest discover -s tests` executes,
sharded over `os.cpu_count()` worker processes on module boundaries, and prints
one verdict with the failing test ids. A shard that dies, times out or writes
no result is a failure. `--jobs 1` is the serial reference run; see
[docs/TEST_RUNNER.md](docs/TEST_RUNNER.md) for the serial-phase rules.

## Run the gates without the full suite

```bash
python tools/check_foundation.py --shape-only
python -m unittest tests.test_classic_status_a11y
python -m unittest tests.test_nd041_native_settings_controls_wiring
python -m unittest tests.test_safe_uri_open_gate_matrix
python -m unittest tests.test_classic_qt_source
python -m unittest tests.test_protected_asset_guard
python tools/protected_asset_guard.py verify --root .
python tools/protected_asset_guard.py selftest
tools/ci/run_qt_tests.sh --require-toolchain
```

Each line runs alone. The last compiles the Classic tree, runs ctest and the
SafeUriOpen matrix against local Qt6; `--require-toolchain` fails rather than
reporting `NOT RUN` when Qt6 is absent.

## Windows host: native paths

MSYS2 does not translate path arguments for native programs. This interpreter
reports `os.name == "nt"` with `os.sep == "/"`, so `str(Path)` renders
`C:/Users/...` and a native program receives exactly those bytes. `git.exe`
accepts that spelling and rejects the POSIX one (`git -C C:/Users/x` works,
`git -C /c/Users/x` does not), so no ambient fix exists.

**Pass native `C:/...` paths to native programs; pass POSIX `/c/...` only to
bash builtins.** `cmd.exe` builtins are the exception: `type`, `>>`, `copy` and
`del` reject even a forward-slash absolute path ("The system cannot find the
file specified."), so a path written into a `.bat`/`.cmd` body or a `cmd /c`
string goes through a `_native_path()` conversion (backslashes) first. A
wrapper that exits 0 after a failed builtin turns that into a silent wrong
answer: `rc=0`, empty stdout, blamed on the binary.

`tests/test_msys_cmd_path_boundary.py` is the guard: it sweeps every live module
that writes a batch body or builds a `cmd /c`, and fails on a new raw `Path`
spelling. The `tools/qa/*.sh` scripts already convert at the boundary with
`cygpath -m`/`-w` for the same reason.

## Rust lane

New core code that ports an existing, test-pinned contract goes in Rust under
`rust/`.

- Cargo workspace, one crate: `canopy-core`. Standard library only;
  `canopy-core/Cargo.toml` has an empty `[dependencies]` and CI fails if
  `cargo tree` lists anything else.
- `#![forbid(unsafe_code)]` is crate-wide. The kernels do no I/O, hold no global
  state and do not panic on any `&str` input.
- The toolchain is pinned in `rust/rust-toolchain.toml`, `Cargo.lock` is
  committed and CI runs with `--locked`. `.github/workflows/rust.yml` runs when
  `rust/**` changes and is not a required context elsewhere.
- Python stays the source of truth for a ported contract; a required difference
  is named in the crate docs and `rust/README.md`, not left implicit.

```bash
cd rust
cargo test --locked --all-targets
cargo fmt --all --check
cargo clippy --all-targets --locked -- -D warnings
```

Open PRs, not yet in `a7b6378e`: #853 adds `rust/`; #852 adds the acceptance
script and its eight guest screenshots, which still need owner review.
