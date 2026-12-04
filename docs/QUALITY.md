# Quality gates: what each one proves

Fourteen gates can fail a Canopy change. Three are required contexts on a pull
request: `foundation`, `qt-evidence` and `fake-gio-launch-fixture`. The rest run
on a path filter, locally, in the acceptance harness, or not yet on the trunk.
A gate is listed only where its command exists in this tree; the one exception
is marked.

## Gate map

| Gate | What it runs | Failing means | Passing does not prove |
|---|---|---|---|
| Foundation | `foundation.yml`: `python tools/check_foundation.py`; `python tools/check_foss_evidence.py`; `python -m unittest discover -s tests -p 'test_foss_evidence.py'`; `python tools/protected_asset_guard.py verify --root .` and `selftest`; `python -m unittest discover -s tests -p 'test_ci_fault_injection_regressions.py'`; `python -m unittest discover -s tests -v` | a required file is missing or empty, a local Markdown link is broken, the tagline is gone, license or SBOM evidence drifted, an asset pin moved, or any Python test failed | Qt compiles, the app runs, a guest exists, a pixel is correct, or owner approval |
| Classic Qt build | `classic-qt.yml`: `cmake -S prototype/classic -B build/classic -G Ninja`; `cmake --build build/classic --parallel 2`; `tools/ci/run_qt_tests.sh --no-configure --no-build --build-dir build/classic --require-toolchain` | configure, compile, a missing Qt6Test component, a stale test binary, an unregistered ctest name, a skipped ctest, or a failing test | the binary renders correctly, a real desktop session exists, or a click does anything |
| Qt test execution | `tools/ci/run_qt_tests.sh`: `ctest -V -R '^(canopy-safe-uri-open-test\|canopy_single_instance_guard)$'` with JUnit parsing; then the SafeUriOpen behaviour matrix with zero skips | a registered test did not run, was skipped, failed, produced no JUnit, or the matrix skipped because the toolchain was absent | real GIO, a Plasma session, application launch, or visual behaviour |
| Classic Qt runtime evidence | `classic-qt.yml`: export and validate the v3 five-icon pack; run the real-GIO launcher fixtures and require their marker files; `tools/qt_smoke.py`; three `--self-test-screenshot` captures at 1920x1080, 1200x750 and 760x500 checked by `tools/check_screenshot.py`; frozen-icon identity diff; `tools/measure_qt.py ... --seconds 300` | the pack falls back or mismatches, a launcher marker is absent, no window appears, a screenshot has the wrong size, the frozen pixels moved, or the idle sample fails | a Mint or Plasma desktop, a human-visible click, owner visual approval, real PSS, GPU use, or wakeups; this is Xvfb and a software renderer |
| Fake-GIO launch fixture | `classic-launch-fixture.yml`: `tools/qa/fake_gio_launch_fixture/run_fixture.sh`, then `tools/qa/fake_gio_evidence_gate.py`; 11 cases plus the no-GIO fallback, six mappings, four refusals, and production source SHA-256 checks | a mapping or refusal changed, a case did not pass, the no-GIO build launched, or the tested production source is not the pinned source | real GLib or GIO, an installed application, an actual launch, a desktop, visual output, or screen-reader output. The workflow labels the evidence SYNTHETIC |
| Rust workflow | `.github/workflows/rust.yml`: pinned `rust-toolchain.toml` channel, `cargo tree --workspace --locked`, `cargo fmt --all --check`, `cargo clippy --all-targets --locked -- -D warnings`, `cargo test --locked --all-targets`, `cargo test --locked --doc` | the compiler differs from the pin, a third-party dependency appears, formatting or a lint fails, or a test fails | Python, Qt, desktop or Shell Pack behaviour. It runs only when `rust/**` or the workflow changes, so a docs or Python PR gets no Rust result |
| Protected asset guard | `tools/protected_asset_guard.py verify --root .` and `selftest`: 12 literal SHA-256 and byte-count pins for two wallpapers, eight icon masters, `DockTile.qml` and `Theme.qml`; rejects symlinks, missing files, wrong bytes and unexpected members | any pinned byte, byte count, file type or directory member differs | that the artwork is approved, original, correctly licensed, or visually good. It proves only that the bytes equal the pin |
| Visual projection pins | `tests/test_classic_status_a11y.py`: `BASE_VISUAL_PROJECTION_SHA256` hashes five QML files after removing every `Accessible.*` line and the A11Y-ANNOUNCE block | a line outside the accessibility projection changed in one of those five files | that accessibility works, that a screen reader announces, or that a real render matches. An accessibility-only edit is deliberately invisible to this pin |
| Rendered-half pins | `tests/test_nd041_native_settings_controls_wiring.py`: `RENDERED_VISUAL_SHA256` hashes `SettingsPanel.qml` and `QuickControlsOverlay.qml` from the first `visible: opened` line to EOF at base `7535c0e9` | any byte in the rendered half of either panel changed | runtime behaviour, a click, or the code above the boundary. The pin says the rendered half is byte-identical, not that it is correct |
| Blob pins | `tests/test_classic_qt_source.py` and `tests/test_classic_dock_frozen.py`: `git show HEAD:<path>` then git blob SHA-1 for the approved manifest, eight approved PNGs, three wallpaper copies and `DockTile.qml`; also a dock FNV-1a hash | a committed blob changed or is missing, or the dock block changed | that the working tree matches HEAD, that replacement art is approved, or that the app renders. An uncommitted local edit still passes because the gate reads `HEAD:` |
| Acceptance harness manifest | `tools/qa/capture_classic_acceptance.sh` drives a reachable guest over SSH and writes eight named states plus `manifest.json`; `tests/test_c100_acceptance_script_contract.py` checks `bash -n`, required flags, triggers and manifest keys | the script contract drifted, a required flag lost its fail-closed check, or a state trigger disappeared | that a capture ran, that the guest was reachable, that the frames show the named states, or that any image is the right image. No CI job runs the capture |
| canopy-evidence verifier | Not on the trunk. PR #868 adds `rust/canopy-evidence`; on that branch `cargo test --locked -p canopy-evidence` exercises strict JSON, the closed manifest schema, state counts, complete-PNG checks, path containment and refusal of approval claims | on that branch, a verifier test fails. On this trunk it cannot fail because it is absent | that any real manifest was verified. It is a library with no CI step that consumes a capture; today's writer records no image digest, so a valid PNG swapped for another valid PNG passes, and metadata such as triggers and window lists is unbound |
| Shell Pack metadata and trust checks | `tools/check_shell_pack.py` plus `tests/test_check_shell_pack.py` and `tests/test_c100_shellpack_loader.py`; the loader's `prepare`, `apply`, `verify` and `rollback` decisions | the manifest shape is wrong, a path escapes, a symlink appears, a digest or mode mismatches, an untrusted QML file is executable, or a rollback would delete unowned or modified content | that a pack is trusted, signed, installable or runnable. `trust` is a declaration, not proof; the checker never executes pack code and no signature is verified |
| Classic user menu | `classic-user-menu.yml`: `tests/test_classic_preview_menu.py` plus `tools/register_classic_preview.py install`, `status`, `uninstall` in a disposable XDG home, `desktop-file-validate`, and a modified-file refusal | registration, validation, reversibility or the modified-file guard fails | that the application starts or that a menu entry appears in a real desktop. It is pull-request-only and path-filtered, and it executes no application |

## The discipline that keeps biting

1. A green check is not approval. Only `foundation`, `qt-evidence` and
   `fake-gio-launch-fixture` are required contexts, and green at a SHA says
   those checks ran there. It does not say the change should merge, that a
   visual is approved, or that a release is authorised.
2. A passing offscreen self-test is not evidence that a click works.
   `--self-test-*` invokes the app's own code path under Xvfb; it does not
   deliver a pointer event through the scene, and it cannot see a popup that
   is painted at zero size.
3. A pin moving is a decision, not a chore. Each pin records a reviewed visual
   input, asset or count. Updating it to match your own diff turns the gate into
   a rubber stamp. The PR body names the pin, its file, the old value, the new
   value and the reason.

The live example is the top-bar menus. On trunk `ef4c3b3`, all six buttons
highlighted on a real click and painted nothing. PR #889 measured the cause: the
popup was open at 2 px because `menuPopupSize()` skipped entries that stay
`visible: false` until the popup is mapped. The offscreen self-test and the
source contracts were green while the real click did nothing.

## Test integrity

Three rules about tests, each learned from a defect a green run did not catch.
They hold for every file under `tests/` and for any `tools/` check that reports
pass or fail. The [Qt test execution gate](#gate-map) already fails a skipped
ctest; these rules are how that standard survives review in the files that gate
does not run.

### 1. A test that cannot run must say so

**Prevents:** absence reported as `OK`. A module that defines its classes after
`if __name__ == "__main__": unittest.main()` never runs as a script and still
exits 0; an `except ImportError: return` turns a missing toolchain into a pass;
a skip placed after an early `return` is never seen.

**Write instead:** a named skip at the point of absence, with the reason and
what would make it run, e.g.
`@unittest.skipUnless(has_qt6_test(), "Qt6Test not found; install qt6-base-dev")`.
Skip the case, not the module, and keep the `main()` guard last in the file.
Never `return`, `pass` or swallow an import to mean "unavailable", and never
let a module-level import die: an error is not a skip. A skip nobody counts is
a pass with extra steps, so keep it countable. A lane that is supposed to have
the toolchain fails on any skip (`tools/ci/run_qt_tests.sh --require-toolchain`);
a lane that may legitimately lack it records NOT RUN, never PASS.

**Reviewer sees:** an added `except` or `return` around an import or
`subprocess`; `@skipIf(True, ...)`; a class or `def test_` after the `main()`
guard; a skip with no reason string; new skips with no lane named that covers
the case.

### 2. A test asserts behaviour, not the implementation's shape

**Prevents:** the suite becoming a veto on redesign. A change replaced an
embedded implementation; the tests that pinned the old shape went red on 25 of
33 assertions, and passing them would have meant keeping the thing the change
removed.

**Write instead:** the observable: the decision, the file written, the emitted
event, the returned contract. Do not import a private helper to assert its
internals, grep the source for a line, or pin a class name, internal path or
message literal that a refactor may move. When a design change retires the old
shape, retire its tests in the same PR and record the mapping (old test, the
behaviour it protected, the test that now proves it) in the PR body and the
owning `docs/` contract. A mapping is a claim until something reads it back, so
add that check; `tests/test_authority_manifest.py` is the pattern for asserting
a document.

**Reviewer sees:** `tests/` changing only an expected string or number beside
a rename; `from ... import _private` in a test; `assertIn("...", source_text)`;
a deleted test with no mapping; a mapping no test reads.

### 3. A test asserts intent across platforms

**Prevents:** an intent ("refused") quietly becoming a platform number.
`returncode == 1` is a refusal on one path, an ordinary crash on another, and
on POSIX a killed process returns `-SIGKILL` (137 from a shell), so a signal
death reads as a wrong answer.

**Write instead:** the meaning (refused, succeeded, rejected, still running)
and the observable that carries it. Exclude what means something else: a
negative return code is a signal death, not a refusal; a timeout is not a
refusal; Windows `STATUS_*` and `128+N` are not the POSIX codes. Where the
intent genuinely differs by platform, name the assumption
(`@skipUnless(os.name == "posix", ...)`) instead of encoding one platform's
number and calling it universal.

**Reviewer sees:** `returncode ==` a bare literal with no statement of what it
means; `!= 0` as "failed" when a kill satisfies it; `-9` or `SIGKILL` inside an
assertion about policy; a Linux-only number with no skip on the platform that
disagrees.

## Claims and the gate that would catch them

| A reader might claim | Gate that catches it |
|---|---|
| My edit changed no rendered pixel. | The visual projection and rendered-half pins, except for code above `visible: opened` in unscanned panels and lines removed by the accessibility projection |
| I did not replace approved art. | The protected asset guard and the blob pins, for committed bytes |
| The code compiles and its tests pass. | Foundation and `qt-evidence` |
| The app launches the application a tile names. | None. Fake-GIO proves a shim, the CI GIO fixture proves one desktop file's `Exec` under Xvfb, and neither is a real installed application on Mint |
| A real click opens a top-bar menu. | None. No gate synthesises a pointer click; PR #889 adds a click-path test but it is unmerged and evaluates a size rule in node |
| The acceptance screenshots are from this commit and show the eight states. | None today. Contract tests only parse the script, the canopy-evidence verifier is unmerged and not wired to a capture, and no image digest is written |
| The Shell Pack is trusted or signed. | None. The checker and loader enforce policy over a declared `trust`; no signature check, install or execution |
| Idle memory and CPU meet the 200 MiB and 1% budgets. | None. `measure_qt.py` records a 300 second synthetic Xvfb proxy; nothing asserts either budget |
| Every dependency licence is known. | None. `check_foss_evidence.py` checks required files and SBOM `UNKNOWN` markers, not a dependency inventory |
| Status changes are announced to a screen reader. | None. The accessibility gate is static; no AT-SPI or screen reader runs |
| The Rust verifier checked my manifest. | None on a docs or Python PR. `rust.yml` runs only for `rust/**` changes, and PR #868 is not merged |
| These docs links resolve. | `tools/check_foundation.py` |
