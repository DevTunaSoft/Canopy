# Canopy roadmap

Canopy is a desktop shell on KDE Plasma 6 and KWin. This roadmap orders five milestones by what
closes [issue #107](https://github.com/DevTunaSoft/Canopy/issues/107): a standalone window is not a
shell. This is `integration/canopy-plasma6-20261127` at `a0811abd`; what exists is in
[ARCHITECTURE.md](ARCHITECTURE.md), and the direction is in [PLASMA6_PIVOT.md](PLASMA6_PIVOT.md).

**How to read a status.** Every item carries exactly one label:

- **DONE** needs a merged pull request or a path that exists at this head, and both are named.
- **IN PROGRESS** names the work that remains and the open PR where one exists.
- **NOT STARTED** means no code and no decision at this head.
- **BLOCKED** names the fact that must change first, and whether it holds the product claim or only
  polish.

Snapshot at this head: **14 DONE, 9 IN PROGRESS, 3 NOT STARTED, 2 BLOCKED** (28 items).

## 1. Put Classic inside the Plasma session
Issue #107: session, compositor and window ownership.

- **DONE — Panel launcher applet.** #864 (merged `8eb66b2e`) makes each representation a
  `CanopyPanelItem` that paints the 18 px mark and the label; a click starts the packaged
  `contents/bin/canopy-classic-spike` once through one fixed absolute path token with no arguments.
  Files: `tools/native/templates/main.qml`, `tools/native/build_baseline.py`. The PR records the
  Plasma 6.6.7 guest run: applet id 27, the binary as a child of plasmashell, one process across
  repeated clicks, a tooltip on exit 127. #855 (merged `83f874f2`) records the placeholder baseline.
- **NOT STARTED — The panel item hosts the dock surface.** A containment root must be a
  `ContainmentItem`; this package declares `PANEL_LAUNCHER_APPLET` and refuses a containment type at
  `tools/native/build_baseline.py:474`. No `ContainmentItem` exists at this head
  (`tests/test_c100_plasmoid_launcher_contract.py:89` asserts its absence).
- **NOT STARTED — KWin session integration.** KWin D-Bus operations exist only as a pure contract in
  `canopy_features/windows/native_window_management.py`; nothing executes them, and window
  activation remains modelled state.

Done when: at an exact SHA on the documented Kubuntu LTS Plasma 6 guest, the installed package
shows the dock or panel in the running session, launches and focuses real applications, opens no
standalone desktop window, and uninstalls to the prior layout. The record for this gate is §6.4.

## 2. Give the host one owner per service
Issue #107: host-owned app, window, task, notification, power, accessibility, settings and input
state.

- **DONE — Quick controls report read-only host state.** #857 (merged `f1fa1785`) and its producer
  #850 (merged `ac0a59ce`); #884 (merged `660148be`) makes the power row truthful for every battery
  status. Files: `canopy_features/quick_controls/host_status_provider.py`,
  `prototype/classic/QuickControlsOverlay.qml`.
- **IN PROGRESS — One total power row.** #884 reports each battery truthfully, but the single total
  row is not at this head: #938 and #943 are open and add it to
  `prototype/classic/QuickControlsOverlay.qml`. Remaining: merge both and re-measure.
- **DONE — One overlay order and one focus owner.** #930 (merged `d412a79b`) derives stacking and
  Escape focus from one order declared once in `prototype/classic/main.cpp:3103` and injected as
  `overlayPriority`; the overlays declare no second rank (`QuickControlsOverlay.qml:549`,
  `SettingsPanel.qml:268`). #856 (merged `ee6a6d9f`) is the predecessor. The guest re-measure is
  §6.4.
- **DONE — Notification centre states.** #862 (merged `207e236f`) gives the centre an explicit
  empty, filled and all-dismissed machine over one bounded model in
  `prototype/classic/NotificationCenter.qml`; #840 (merged `aa9f6555`) makes one unavailable state
  explicit instead of inventing rows.
- **IN PROGRESS — A menu click opens the popup.** #848 (merged `897ba672`) makes every entry act or
  disclose why it cannot, but the click-to-open path is PR #889, open and not at this head:
  `prototype/classic/ShellMenuBar.qml` has no `pendingMenuRequest` replay. Remaining: merge #889 and
  re-measure.
- **IN PROGRESS — A host owner for notification state.**
  `canopy_features/notifications/daemon_owner.py` is a read-only contract that validates an
  observation; nothing requests the bus name or opens a connection. #915 is open and adds
  `canopy_features/notifications/panel_model.py`, joining host rows with dismissals. Remaining:
  merge #915, then feed the centre from the daemon interop contract and delete the preview's local
  row store.
- **DONE — Dock pin persistence.** #922 (merged `a0811abd`) adds the crash-safe, versioned,
  stale-refusing pin order in `canopy_features/dock/dock_pin_persistence.py` and
  `canopy_features/dock/pin_order_rollback.py`.

Done when: each service has one owner, the pure modules feed adapters instead of a second state
store, and a session restart restores window, application and notification state without a second
daemon.

## 3. Make install and recovery reversible on a guest

Issue #107: reversible non-root installation and real guest evidence.

- **DONE — User-scope install, uninstall and verify.** `tools/native/templates/install.sh`,
  `uninstall.sh` and `verify.sh` install at user scope, verify archive hashes, back up the appletsrc
  and preserve user-modified files. #855 (merged `83f874f2`) records a guest install and load of
  the placeholder; #864 records a `kpackagetool6 --upgrade`, a plasmashell restart and a panel
  launch.
- **BLOCKED — Baseline pin at the applet merge.** `tools/native/build_baseline.py` still defaults to
  `ec910d7a` (committed 2026-11-26), not `8eb66b2e`. Unblocked when PR #877 merges; that PR advances
  the pin and proves the staged hashes. It holds the packaged baseline's currency, not the source
  build or the product claim.

Done when: install, verify, uninstall and rollback are demonstrated at an exact SHA on the guest; a
user-modified Plasma configuration survives uninstall; and a failed start returns to the stock
session. The record for this gate is §6.4.

## 4. Run and switch one second Shell Pack

Issue #107: Shell Pack trust boundaries and in-session mode switching.

- **DONE — Pure trusted loader.** #861 (merged `40445b1c`) adds
  `canopy_features/shellpack/loader.py`: prepare, apply, verify and rollback over caller-supplied
  values, with closed-set refusals and no I/O.
- **DONE — Read-only installed-pack probe.** #891 (merged `1d5c6a5e`) adds
  `canopy_features/shellpack/host.py`, which reports absent, verified, unverified or unreadable
  without mutating the tree.
- **DONE — Inventory across install roots.** #912 (merged `6037db49`) adds
  `canopy_features/shellpack/inventory.py`, listing every pack and duplicate without choosing a
  winner.
- **IN PROGRESS — Installer.** #880 is open, not merged; it adds
  `canopy_features/shellpack/installer.py` with a journal, atomic rename and rollback. At this head
  no production code writes the journal the probe reads; only the test fixture does
  (`tests/test_c100_shellpack_host.py:115`). Remaining: merge #880.
- **IN PROGRESS — Pack command.** #901 is open, not merged; it adds
  `canopy_features/shellpack/cli.py`. At this head the only pack command is the catalog scan in
  `canopy_core/__main__.py`. Remaining: merge #901.
- **IN PROGRESS — A host that owns a real presentation.** #928 (merged `72656952`) bounds and
  observes the Shell Host lifecycle in `canopy_core/shell_host.py`, but the only callers are the
  capability CLI and the synthetic `tools/shell_packs/roundtrip_harness.py`; no compiled entry point
  calls it. Remaining: a compiled host, then switch Classic and one second built-in pack with
  applications open.
- **DONE — Metadata-only registry discovery.** `canopy_core/registry.py`,
  `canopy_core/scaffold.py`, `canopy_core/__main__.py` and `tools/check_shell_pack.py` discover and
  create packs without loading QML; #475 (merged `109d7a53`) fails closed on hostile catalog root
  types.
- **IN PROGRESS — Registry totality and discovery split.** #927 is open (make registration total);
  #934 is open (move discovery to `canopy_core/shell_pack_registry.py`). Remaining: merge both.

Done when: Classic and one second built-in pack switch in-session with applications open, no data
loss, no second compositor or shell, and shell-owned memory shows no unbounded growth after
repeated switches; third-party code stays refused.

## 5. Start the Rust core crate

- **DONE — `canopy-core` and its CI.** #853 (merged `5897c93d`) adds the Cargo workspace,
  `rust/canopy-core`, a pinned toolchain and `.github/workflows/rust.yml`, which runs fmt, clippy
  with `-D warnings`, tests and doc tests with `--locked` and refuses any dependency. `uri_gate`
  replays the Python URI matrix; `path_jail` joins a relative path under a root without escaping it.
- **DONE — `canopy-contracts`.** #859 (merged `ad1f0e8b`) adds `rust/canopy-contracts` for focus
  order, dock pinned items and running indicators, with differential vectors against the Python
  matrices and purity tests.
- **IN PROGRESS — `canopy-evidence`.** #868 is open, not merged; the crate is absent from this head
  (`rust/` holds only `canopy-core` and `canopy-contracts`). Remaining: review and merge #868.
- **NOT STARTED — Link a crate into a product target.** No Cargo dependency appears in the Classic
  CMake build or the package; the Python modules remain the reference.

## 6. Verification and the guest gate

- **DONE — Sharded local suite.** #918 (merged `40f5bceb`) adds
  `tools/ci/run_tests_sharded.py`; the PR records the 26-minute suite at 7m26s.
- **DONE — Acceptance runbook, preflight, artefact bundle and visual gate.**
  `docs/ACCEPTANCE_RUNBOOK.md` (#886, merged `27c8779f`), `tools/qa/vm_preflight.py` (#907, merged
  `177ec3d0`), `tools/qa/acceptance_bundle.py` (#910, merged `ac739992`) and
  `tools/qa/visual_gate.py` (#909, merged `dce70147`).
- **IN PROGRESS — One acceptance command in a fixed order.** #940 is open, not merged; it adds
  `tools/qa/acceptance_run.sh` and `tests/test_c100_acceptance_run_script.py`, which refuses to skip
  a step. At this head the order exists only as prose in the runbook. #932 is open on the doc gate.
  Remaining: merge #940 and #932.
- **BLOCKED — Guest acceptance at an exact SHA.** The last recorded run is acceptance report 5,
  2026-12-03, at `ef4c3b3d` plus PR #889, covering the menu click path and overlay stacking only.
  The last six-claim run is report 4, 2026-12-03, at `f1fa1785`, where four of six claims failed
  (ADR-0003). No recorded run covers install, verify, uninstall and rollback, or a user-modified
  appletsrc surviving uninstall. Unblocked by recording that run with
  `tools/qa/capture_classic_acceptance.sh` on the documented guest. It holds the product claims in
  milestones 1 and 3; polish is unaffected.

## Limits of these labels

A DONE label proves merged code or a file at this head, not guest behaviour. No installed-package
run, owner visual approval or release verdict is claimed. Third-party pack code is executed nowhere:
the registry is metadata-only, the loader refuses capability fields and symlinks, and the probe is
read-only.

## Out of scope for these five
Public release, ISO, LacOS base selection and owner visual acceptance keep their own gates. A
milestone is complete only with exact-SHA guest evidence and independent review.
