# Build campaign — pinned Classic Linux build (CDX-ops queue)

- Source repo: `C:/Users/X2/CDX-src` on the Windows host; the campaign runs **inside** the
  Linux guest against a checkout at the same commit.
- Branch: `integration/canopy-plasma6-20261127`.
- Campaign pin (the only commit this campaign may build):
  `6cd4f264cd82fce4232f619fb40d2d73a3d504da` (40-hex; verified by `git ls-remote` and local
  `rev-parse` in `queue/MISSION.md`). Older pins in repo docs — `9cf39eb`, `3980d27`,
  `4a57206`, `6424af24` — are historical evidence points and are **not** this campaign's pin.
- Guest: Kubuntu 26.04.1 Plasma 6 VM, 2 parallel build jobs. The script fixes `--parallel 2`
  and has no `--jobs` override.
- Deliverable script: `C:/Users/X2/CDX-ops/scripts/build_campaign.sh`.
- The script never installs packages, never fetches, never writes to the source tree, never
  touches a VM lease/SSH key, never merges and never publishes a release.

## Run shape (execute in the Linux guest)

```sh
bash build_campaign.sh \
  --source /home/canopy/CDX-src \
  --evidence-dir /home/canopy/evidence/campaign-6cd4f264 \
  [--repro]
```

`--source` and `--evidence-dir` are required. The evidence dir is created if absent and must
be **outside** the source worktree. `--repro` adds a second clean configure/build and
compares the binary SHA-256; without it the reproducibility field is recorded `NOT_RUN`,
never PASS.

Guest prerequisites (must already be installed; the script does not install them):
`git`, CMake ≥ 3.21, Ninja, a C++17 compiler (`g++`), Python 3, `rustc`/`cargo` (workspace
`rust-version = "1.85"`), Qt 6.4+ dev packages providing `Quick`, `QuickControls2` and
`Test`, GNU coreutils (`sha256sum`, `stat`, `touch`, `date`), `find`, `grep`, `awk`, `cut`.
`gio-unix-2.0` dev is optional (README: GIO only for `--enable-system-apps`).

## What the script actually runs, in order

| Step | Command / action | Evidence recorded |
|---|---|---|
| `pin_check` | `git -C "$SOURCE" rev-parse HEAD`, `HEAD^{tree}`, `diff --quiet`, `diff --cached --quiet`; HEAD must equal the pin | `HEAD`, pin, tree SHA; fail closed on mismatch or dirty tree |
| `toolchain` | `cmake --version`, `ninja --version`, `g++ --version`, `rustc --version`, `cargo --version`, `python3 --version`; Qt6 via a configure-only CMake probe project (`find_package(Qt6 6.4 REQUIRED COMPONENTS Core Quick QuickControls2)`) | `<run-id>-toolchain.txt`: exact version strings plus `qt6_version_cmake_query`, `qt6_dir`, `qt6_prefix`, `qt6_qmake`, `SOURCE_DATE_EPOCH`, observed `PRETTY_NAME`/kernel |
| `configure` | `cmake -S "$SOURCE/prototype/classic" -B "$EVIDENCE/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -Wno-author`; generated `qmldir` mtimes pinned to epoch 0 | CMake configure stdout in the step log |
| `build` | `cmake --build "$EVIDENCE/build" --parallel 2` | Build stdout in the step log |
| `binary_hash` | Re-check HEAD + clean tree; `sha256sum`, `stat -c %s`, copy binary into evidence dir | `binary.sha256`, `binary.size`, `canopy-classic-spike` copy |
| `repro` (only with `--repro`) | Delete build tree, reconfigure, rebuild `--parallel 2`, compare SHA-256 | `binary-pass2.sha256`, PASS/FAIL of byte equality; `NOT_RUN` otherwise |
| `foundation_gate` | `python3 tools/check_foundation.py --verbose --lock-path "$EVIDENCE/foundation-gate.lock"` from repo root — the **full** verdict, never `--shape-only` | Full gate output including shard coverage and final `PASS:`/`FAIL:` line |
| `rust_tests` | `cd rust && cargo test` (the four-member workspace) | Cargo test output |
| `qt_tests` | `bash tools/ci/run_qt_tests.sh --source … --build-dir "$EVIDENCE/qt-tests-build" --artifacts "$EVIDENCE/qt-tests-artifacts" --jobs 2 --require-toolchain --no-lock` | ctest/junit/self-test logs under `qt-tests-artifacts`; `--require-toolchain` makes a missing Qt6Test/matrix a hard FAIL |

Every step writes a timestamped `<UTC>-<step>.log`; a master `<UTC>-campaign.log` carries
timestamped start/stop lines, and `<UTC>-commands.txt` records the exact command shapes.
`<UTC>-steps.tsv` holds `name / status / rc / seconds / log` per executed step.

`write_manifest()` emits `<UTC>-evidence-manifest.json` (schema 1, canonical sorted JSON)
under the evidence dir with: pin and observed HEAD/tree, expected vs observed guest OS and
`jobs`, the toolchain dict, binary relpath/SHA-256/size, reproducibility state, the full
step list, command list, overall verdict, and an explicit `unresolved_or_not_run` map.

## Verdict semantics

- A step is `PASS` only if its process actually ran and exited 0. A step that was never
  reached is written as `NOT_RUN`; there is no code path that records it as PASS.
- `CAMPAIGN PASS` requires every required step (`pin_check`, `toolchain`, `configure`,
  `build`, `binary_hash`, `foundation_gate`, `rust_tests`, `qt_tests`) to be PASS. `repro`
  is optional; when not requested it is `NOT_RUN` and does not gate the verdict.
- Any failure stops the sequence and the remaining steps are recorded `NOT_RUN` in the
  manifest, with `verdict: FAIL`.
- `--shape-only`, `SKIP`, `NOT RUN` and synthetic/offscreen substitutes are never accepted
  as the foundation verdict. The doc's KF6/Plasma inventory stays `UNRESOLVED`.

## Key dependency risks

1. **KF6/Plasma 6 inventory is UNRESOLVED.** `docs/CI_DEPENDENCY_MANIFEST.md` states there
   is no authoritative package/version/license list in the repo; no CI job installs or
   compiles KF6/Plasma 6. The campaign records no KF6 or Plasma package version and invents
   none. This remains a blocker for an installable beta (`BETA_READINESS_20261214.md`:
   `KF6_INVENTORY_UNRESOLVED`, `NO_LINUX_BINARY` at its own pin).
2. **Qt toolchain must already exist in the VM.** CMake requires Qt 6.4+ `Quick` and
   `QuickControls2` for the app; `run_qt_tests.sh --require-toolchain` additionally requires
   `Qt6Test` and a `pkg-config Qt6Core` for the 24-case matrix. A missing toolchain is a
   hard FAIL, not a green skip. Exact versions are read from the guest at runtime; the
   historical UCRT64 Qt 6.12.0 / Ubuntu 24.04 Qt 6.4.2 figures are not asserted here.
3. **SBOM base-commit check.** `check_foundation.py`'s `foss-evidence` step compares
   `SBOM.json:generated_for.base_commit` with `git rev-parse HEAD` (or a recorded accepted
   base). Repo docs were written at other commits, so this step is a realistic FAIL point
   at `6cd4f264`; it fail-closes rather than being weakened.
4. **Gate lock and load.** The foundation gate holds `tools/qa/integrator_lock.py` and
   refuses to start beside another gate; it takes ~11 min. Do not run a second gate or a
   build on the same machine concurrently. The campaign passes its own lock path under the
   evidence dir.
5. **Rust coverage boundary.** `cd rust && cargo test` covers only the four workspace
   members (`canopy-core`, `canopy-contracts`, `canopy-evidence`, `canopy-shellpack`).
   `canopy-launch` and `canopy-launch-capi` are separate workspace roots; their tests are
   reached only through ctest in `run_qt_tests.sh` with `CANOPY_RUST_LAUNCH=ON` (the CMake
   default). `cargo fmt --all --check` and `cargo clippy` are not run and are recorded
   `NOT_RUN`.
6. **Reproducibility depends on env + mtime pin.** Without `SOURCE_DATE_EPOCH=0` and the
   generated-`qmldir` mtime normalization, two clean builds are not byte-identical; the
   script applies both and `--repro` proves equality rather than assuming it.
7. **Render harness vs real session.** `QT_QPA_PLATFORM=offscreen` plus software/console
   Qt settings are a test harness, not a Plasma 6/KWin acceptance run. The Windows-only
   `classic_release_build.py` / `classic_build_gate.py` are deliberately **not** used here:
   they expect an MZ binary, `pacman` and `qmake6`, so they cannot gate a Linux ELF build.
8. **Explicit non-claims.** No guest install/launch/focus check, no five-minute idle
   CPU/PSS, no soak, no owner visual approval, no installer, no release, no `main` merge.

## Files

- `C:/Users/X2/CDX-ops/scripts/build_campaign.sh` — campaign script (LF bash, `bash -n` clean).
- `C:/Users/X2/CDX-ops/queue/build-campaign.md` — this queue document.

Nothing in the repository `C:/Users/X2/CDX-src` was modified.
