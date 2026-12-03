# Canopy roadmap

Canopy is a desktop shell on KDE Plasma 6 and KWin. This roadmap orders five milestones by what
closes [issue #107](https://github.com/DevTunaSoft/Canopy/issues/107): a standalone window is not a
shell. This is the tree at `207e236f`; what exists is in [ARCHITECTURE.md](ARCHITECTURE.md), and
the direction is in [PLASMA6_PIVOT.md](PLASMA6_PIVOT.md).

**Rust lane.** Rust is the direction for new core code, and three crates hold the first contracts.
`rust/canopy-core` (#853, merged in `5897c93d`) decides whether a URI may be handed to a portal
opener (`uri_gate`) and whether a caller path stays under its root (`path_jail`).
`rust/canopy-contracts` (#859, open, not merged) decides focus order, dock pinned items and running
indicators. `rust/canopy-evidence` (#868, open, not merged) verifies an acceptance manifest against
the bytes on disk and refuses any claim of owner or release approval. All three are std-only and
forbid `unsafe`; the first two do no I/O, and the evidence crate reads only its capture directory.
None is linked into the Classic build or the package, and the Python modules remain the reference.

## 1. Put Classic inside the Plasma session
Issue #107: session, compositor and window ownership. The Classic Qt application is a standalone
`ApplicationWindow`. The applet is a panel item, not a containment.

Done (applet launcher): #864 (merged in `8eb66b2e`) makes each representation a `CanopyPanelItem` that paints the
18 px Canopy mark and the label, and a click starts the packaged
`contents/bin/canopy-classic-spike` once through one fixed absolute path token with no arguments.
The PR records the guest run on Plasma 6.6.7: applet id 27 in the panel, the binary as a child of
plasmashell, one process across repeated clicks, and a tooltip on exit 127. #855 (merged in
`83f874f2`) records the earlier placeholder baseline as cited evidence.

Next: decide whether the panel item hosts the dock surface itself instead of starting a window. A
containment root must be a `ContainmentItem`; this package declares `PANEL_LAUNCHER_APPLET` and
refuses a containment type.

Done when: at an exact SHA on the documented Kubuntu LTS Plasma 6 guest, the installed package
shows the dock or panel in the running session, launches and focuses real applications, opens no
standalone desktop window, and uninstalls to the prior layout.

## 2. Give the host one owner per service
Issue #107: host-owned app, window, task, notification, power, accessibility, settings and input
state.

Landed:
- #857 (merged in `f1fa1785`) shows read-only network, volume and battery state in quick controls;
  #850 (merged in `ac0a59ce`) is the pure producer behind it.
- #856 (merged in `ee6a6d9f`) gives each overlay one focus owner and explicit Escape precedence.
- #840 (merged in `aa9f6555`) makes the notification centre disclose one unavailable state instead
  of inventing rows; #848 (merged in `897ba672`) makes every menu entry act or say why it cannot.

Absent: notification state has no host owner; the modules compute contracts from observations.

Next: feed the centre from the daemon interop contract and delete the preview's local row store.

Done when: each service has one owner, the pure modules feed adapters instead of a second state
store, and a session restart restores window, application and notification state without a second
daemon.

## 3. Make install and recovery reversible on a guest

Issue #107: reversible non-root installation and real guest evidence.

Landed:
- `tools/native/templates/install.sh`, `uninstall.sh` and `verify.sh` install at user scope, verify
  archive hashes, back up the appletsrc and preserve user-modified files.
- `tools/native/build_baseline.py` checks a pinned `SOURCE_ID.json` and two byte-identical
  packagings. At this branch point it still pins `ec910d7a` from 2026-11-18; #877 is open, not
  merged, and advances the pin to `8eb66b2e`, the #864 merge commit, not the current tip.
- #855 (merged in `83f874f2`) records a guest install and load of the placeholder. #864 records a
  `kpackagetool6 --upgrade`, a plasmashell restart and a launch from the panel.

Next: run install, verify, uninstall and rollback at one exact SHA on the documented guest, and
record that a user-modified Plasma configuration survives.

Done when: install, verify, uninstall and rollback are demonstrated at an exact SHA on the guest; a
user-modified Plasma configuration survives uninstall; and a failed start returns to the stock
session.

## 4. Run and switch one second Shell Pack

Issue #107: Shell Pack trust boundaries and in-session mode switching.

Landed:
- #861 (merged in `40445b1c`) adds `canopy_features/shellpack/loader.py`, a pure trusted loader with
  prepare, apply, verify and rollback over caller-supplied values.
- `canopy_core/registry.py` and `canopy_core/scaffold.py` discover and create metadata-only packs; neither loads nor executes QML.
- `canopy_core/shell_host.py` switches in-process `Presentation` adapters with a bounded audit
  record. No compiled entry point calls it.

Next: give the loader a host that owns a real presentation, then switch Classic and one second
built-in pack with applications open.

Done when: Classic and one second built-in pack switch in-session with applications open, no data
loss, no second compositor or shell, and shell-owned memory shows no unbounded growth after
repeated switches; third-party code stays refused.

## 5. Start the Rust core crate
Done. #853 (merged in `5897c93d`) added the Cargo workspace, `canopy-core`, a pinned toolchain and
`.github/workflows/rust.yml`, which runs fmt, clippy with `-D warnings`, tests and doc tests with
`--locked` and refuses any dependency. `uri_gate` replays the Python URI matrix; `path_jail`
joins a relative path under a root without escaping it.

Done when (met): `cargo test` runs in CI, the crate builds on the reference toolchain, and the
ported modules satisfy the same behavioural cases as their Python counterparts while the Python
modules remain authoritative.

Next: #859 and #868 extend the lane, and neither is merged. The crate is linked into no product
target.

## What is still absent
Matching the ARCHITECTURE.md correction in #878 (open, not merged):
- No runtime shell host. `canopy_core.shell_host.ShellHost` is an in-process library exercised by
  tests; no compiled entry point calls it.
- No notification daemon bridge. The notification modules hold contracts and observations; nothing
  opens a bus connection, and Canopy delivers no notification.
- No containment. No package has a `ContainmentItem` root; the applet is a panel launcher.
- No KWin session integration. KWin D-Bus operations exist only as a pure contract in
  `canopy_features/windows/native_window_management.py`; nothing executes them; window activation is a modelled state.
- No third-party Shell Pack loading. The registry is metadata-only and the checker validates
  manifests without executing pack code.
- No automated Plasma 6 guest acceptance in CI. The native smoke driver runs manually against a guest.

## Out of scope for these five
Public release, ISO, LacOS base selection and owner visual acceptance keep their own gates. A
milestone is complete only with exact-SHA guest evidence and independent review.
