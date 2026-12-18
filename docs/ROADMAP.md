# Canopy roadmap

> **HISTORICAL MILESTONE SNAPSHOT — not the active task queue.** The owner-authorized [CDX authority](../CANOPY_HERMES_AUTHORITY.md) and [living execution queue](EXECUTION_HANDOFF_AND_TASK_QUEUE.md) govern current work on both Cupertino and Redmond; the milestone evidence below is preserved at its stated original SHA. Revalidate against live code. Older priority/ownership/merge language is superseded.

Canopy is a desktop shell on KDE Plasma 6 and KWin. This roadmap orders five milestones by what
closes [issue #107](https://github.com/DevTunaSoft/Canopy/issues/107): a standalone window is not a
shell. This is `integration/canopy-plasma6-20261127` at `6424af24`; what exists is in
[ARCHITECTURE.md](ARCHITECTURE.md), and the direction is in [PLASMA6_PIVOT.md](PLASMA6_PIVOT.md).

**How to read a status.** Every item carries exactly one label:

- **DONE** needs a merged pull request or a path that exists at this head, and both are named.
- **IN PROGRESS** names the work that remains and the open PR where one exists.
- **NOT STARTED** means no code and no decision at this head.
- **BLOCKED** names the fact that must change first, and whether it holds the product claim or only
  polish.

Snapshot at this head: **24 DONE, 7 IN PROGRESS, 2 NOT STARTED, 2 BLOCKED** (35 items).

## 1. Put Classic inside the Plasma session
Issue #107: session, compositor and window ownership.

- **DONE — Panel launcher applet.** #864 (merged `8eb66b2e`) makes each representation a
  `CanopyPanelItem` that paints the 18 px mark and the label; a click starts the packaged
  `contents/bin/canopy-classic-spike` once through one fixed absolute path token with no arguments.
  Files: `tools/native/templates/main.qml`, `tools/native/build_baseline.py`. The PR records the
  Plasma 6.6.7 guest run: applet id 27, the binary as a child of plasmashell, one process across
  repeated clicks, a tooltip on exit 127. #855 (merged `83f874f2`) records the placeholder baseline.
- **NOT STARTED — The panel item hosts the dock surface.** A containment root must be a
  `ContainmentItem`; the shipped applet declares `PANEL_LAUNCHER_APPLET` and refuses a containment
  type at `tools/native/build_baseline.py:528-530`; `tests/test_c100_plasmoid_launcher_contract.py:63-71`
  keeps that applet root. The inert source slice declares a type-correct `ContainmentItem` root at source-contract scope only, not an installed containment.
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
  `prototype/classic/QuickControlsOverlay.qml`; the host binds the provider at
  `prototype/classic/main.cpp:8983`.
- **DONE — One total power row.** #943 (merged `53cb4c36`) renders a total row in
  `prototype/classic/QuickControlsOverlay.qml:126` from `power_state` and `power_row`, and the
  compiled host now produces both: `prototype/classic/main.cpp:6583` inserts `power_state`,
  `power_state_label` and `power_row` from `canopy_power::mapBatteryStatus`, whose total mapper is
  called at `:6915`. The two kernel observations a three-token mapper cannot spell are carried onto
  the published vocabulary at `:6921-6933`: `full` and `not_charging` render as "Fully charged" and
  "Plugged in, not charging" instead of `unknown`. #1255 (merged `5d15bc19`) is the change.
- **DONE — One overlay order and one focus owner.** #930 (merged `d412a79b`) derives stacking and
  Escape focus from one order declared once in `prototype/classic/main.cpp:7620` and injected as
  `overlayPriority`; the overlays declare no second rank (`QuickControlsOverlay.qml:756`,
  `SettingsPanel.qml:515`). #856 (merged `ee6a6d9f`) is the predecessor. The guest re-measure is
  §6.4.
- **IN PROGRESS — Notification centre states.** #862 (merged `207e236f`) and #840 (merged
  `aa9f6555`) still give `prototype/classic/NotificationCenter.qml` an explicit empty, filled and
  all-dismissed machine, but #956 (merged `9d3f1bdb`) made a `panelModel` its only row source and no
  compiled path binds one: `prototype/classic/main.cpp` sets no `panelModel` property, so `reload()`
  takes `no-notification-panel-model` and clears the panel. Filled and all-dismissed are unreachable
  in the shipped binary. Remaining: bind the model, then re-measure.
- **DONE — A menu click opens the popup.** #848 (merged `897ba672`) makes every entry act or
  disclose why it cannot; #889 (merged `0cd706fc`) adds the click-to-open path to
  `prototype/classic/ShellMenuBar.qml`, replaying a request that arrives before the deferred loader
  has an item (`pendingMenuRequest`, line 73). Acceptance report 5 measured all six menus opening on
  one click. The guest re-measure after #930 is §6.4.
- **IN PROGRESS — A host owner for notification state.**
  `canopy_features/notifications/daemon_owner.py` is a read-only contract that validates an
  observation; nothing requests the bus name or opens a connection. #915 (merged `8e801ac4`) adds
  `canopy_features/notifications/panel_model.py`, joining host rows with the dismissals it is given.
  Remaining: feed the centre from the daemon interop contract and bind the model above.
- **IN PROGRESS — A durable dismissal store.** `panel_model.py:203` defines the five-member
  `DismissalStoreHandle` protocol (`is_dismissed`, `dismiss`, `prune`, `status`, `writable`) and a
  closed set of degraded-store reasons, but no implementation exists at this head: only the
  `FakeStore` classes in the notification test modules satisfy it. Remaining: the store, then wire
  it into the centre.
- **DONE — A pointer entry point for quick controls.** The shape #992 proposed is at this head:
  `prototype/classic/Main.qml:517` defines `openQuickControls()`, which resolves the
  overlay through the host's one bridge and calls `openControls()`, the same entry point
  `Ctrl+Alt+Q` ends in. The dock-adjacent control at `:534`-`:549` is the pointer affordance
  (`onClicked: root.openQuickControls()`), so the panel that reports network, sound, power and
  session is reachable by mouse. The last guest measurement (2026-12-04) predates it.
- **IN PROGRESS — A per-application badge with a producer.** #955 (merged `5013d53d`) adds the pure
  join in `canopy_features/notifications/badge_model.py:422`: the rendered panel rows are the
  authority, so a dismissed row cannot inflate a count and a stale view degrades to zero with a
  reason. Nothing in `prototype/classic/` or `canopy_features/` calls `build_badge`, so the dock
  still draws no per-application unread count. Remaining: a producer that supplies rendered rows and
  read state.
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
- **DONE — Installer.** #880 (merged `7f88c383`) adds
  `canopy_features/shellpack/installer.py` with a journal written before every mutation, atomic
  rename and rollback; `canopy_features/shellpack/cli.py:326` is its caller.
- **DONE — Pack command.** #901 (merged `bc83eab0`) adds
  `canopy_features/shellpack/cli.py`: four verbs (`status`, `verify`, `install`, `recover`), argparse
  only, each printing one fact per line. `install` calls the installer and prints the journal path;
  `canopy_core/__main__.py` still carries the catalog scan.
- **IN PROGRESS — A host that owns a real presentation.** #928 (merged `72656952`) bounds and
  observes the Shell Host lifecycle in `canopy_core/shell_host.py`, but the only callers are the
  capability CLI and the synthetic `tools/shell_packs/roundtrip_harness.py`; no compiled entry point
  calls it. Remaining: a compiled host, then switch Classic and one second built-in pack with
  applications open.
- **DONE — Metadata-only registry discovery.** `canopy_core/shell_pack_registry.py` (split out of
  `registry.py` by #934, merged `4ab27a50`), `canopy_core/scaffold.py`, `canopy_core/__main__.py`
  and `tools/check_shell_pack.py` discover and create packs without loading QML; #475 (merged
  `109d7a53`) fails closed on hostile catalog root types.
- **DONE — Registry totality and discovery split.** #927 (merged `19f41bd5`) makes registration
  total: a bad name, foreign module path or non-callable factory cannot reach the guest. #934
  (merged `4ab27a50`) moves discovery to `canopy_core/shell_pack_registry.py`.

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
- **DONE — `canopy-evidence`.** #868 (merged `c629eada`) adds `rust/canopy-evidence` to the
  workspace: `json`, `manifest`, `png`, `sha256` and `verify`, dependency-free, and `rust.yml`'s
  dependency assertion admits it.
- **IN PROGRESS — A Rust product binary, not yet in the workspace.** #975 (merged `f841ee61`)
  adds `rust/canopy-status`: it reads the four quick-controls domains and prints one
  `canopy.quick-controls.host-status.v2` document, every key present and every read bounded by
  bytes read rather than `st_size`. `rust/canopy-status/README.md` documents the wire contract.
  #981 (open) would add it to the `rust/` workspace so `.github/workflows/rust.yml` builds it; until
  that merges the crate keeps its own `[workspace]` root and the lane's dependency assertion admits
  only `canopy-core`, `canopy-contracts`, `canopy-evidence` and `canopy-shellpack`. #991 (merged
  `1b65718c`) adds `canopy_features/quick_controls/rust_status_adapter.py`, and
  `host_status_provider.read_document()` now prefers the binary's v2 document, whole, when an
  installed binary answers (`tests/test_c100_status_probe_contract.py` measures a binary
  `tools/ci/build_status_probe.py` built). `tools/qa/rust_status_install.sh` installs it at a
  documented prefix; no package ships it and no CMake target links it. Remaining: merge #981, then
  measure the installed package. The previous NOT STARTED line — "link a crate into a product
  target" — is retired only in part: there is a product binary, and no target links it.

## 6. Verification and the guest gate

- **DONE — Sharded local suite.** #918 (merged `40f5bceb`) adds
  `tools/ci/run_tests_sharded.py`; the PR records the 26-minute suite at 7m26s.
- **DONE — Parallel-CI merge train.** #895 (merged `07943b25`) adds `tools/qa/merge_train.py`: it
  syncs, evaluates and merges one pull request at a time while every admitted branch's CI runs in
  parallel, re-reads the head immediately before merging and passes it as the merge API's `sha`.
  Before any write it refuses a `DRAFT`, `WRONG_BASE`, `PROTECTED_ASSET`, `NOT_OPEN`,
  `MERGE_CONFLICT`, `SYNC_CONFLICT` or `HEAD_CHANGED` branch, and it halts rather than guesses on
  `MERGE_CAP`, `GLOBAL_DEADLINE`, `CLEARED`, `POLL_BUDGET`, `AMBIGUOUS_STATE`, `MERGE_UNCONFIRMED`
  or `CLIENT_ERROR`. It is hand-run — no workflow calls it — holds no credentials and shells out to
  an authenticated `gh`. #966 (merged `7ebe2dcd`) records why it refuses what it refuses.
- **DONE — State matrix.** #942 (merged `d22e7bec`) adds `tools/qa/state_matrix.py`: six declared
  dimensions give 1280 combinations, five named rules exclude 756, leaving 524 reachable states,
  each COVERED, MISSING or IMPOSSIBLE; a COVERED state always carries the claim that names it.
  `tools/qa/state_claims.json` is committed, and at this head the audit reports 1 covered
  (`settings/none/idle/overlays/unlocked/none`, driven by the compiled settings shortcut fixture) and
  523 missing. #967 (open) adds launcher, notifications and settings open over the window; #976
  (open) turns the ten acceptance-critical gaps into a driver plan without claiming them. Remaining:
  merge #967 and #976, then grow the claims file.
- **IN PROGRESS — A line-ending gate.** `.gitattributes` declares `*.sh text eol=lf` (#957, merged
  `1dc8f251`), which covers 49 tracked scripts and no other kind. #962 (open) adds
  `tests/test_c100_line_endings.py`, which reads index blobs, fails any new CRLF and pins the
  existing debt at 55 files and 11,842 lines, `docs/ROADMAP.md` among them. #963 (open) converts 22
  Python files to LF and leaves 33 pinned rows. Ten text kinds still have no `eol=lf` rule.
  Remaining: merge both and widen `.gitattributes`.
- **DONE — Acceptance runbook, preflight, artefact bundle and visual gate.**
  `docs/ACCEPTANCE_RUNBOOK.md` (#886, merged `27c8779f`), `tools/qa/vm_preflight.py` (#907, merged
  `177ec3d0`), `tools/qa/acceptance_bundle.py` (#910, merged `ac739992`) and
  `tools/qa/visual_gate.py` (#909, merged `dce70147`).
- **DONE — One acceptance record with named blind spots.** `tools/qa/acceptance_bundle.py` takes
  four optional inputs — a capture manifest, a startup log, a before/after PNG pair and a build SHA
  — and refuses to overstate them: an absent part is `missing` with a null verdict, `clean` requires
  every part present and clean, and `failed` outranks `incomplete`. It cannot see what its inputs do
  not contain: it never starts the VM, never reads the screen, and cannot tell whether a passing
  frame showed the claimed state. Acceptance report 5 (`docs/evidence/ACCEPTANCE_REPORT_5_2026-12-03.md`
  §6) names the rest of that frame's blind spots: no screen reader, no keyboard menu navigation, no
  menu taller than the window, and offscreen tests that cannot observe stacking or focus transfer.
- **DONE — One acceptance command in a fixed order.** #940 (merged `0b02ead7`) adds
  `tools/qa/acceptance_run.sh` and `tests/test_c100_acceptance_run_script.py`, which refuses to skip
  a step. #941 (merged `70a88f55`) gates the runbook's flag inventory against its tools, #932
  (merged `c470bccf`) states the five gates in order, and #903 (merged `3b000c81`) is the doctor the
  run starts with, `tools/doctor.py` plus `tools/qa/doctor_preflight.py`. No workflow runs
  `acceptance_run.sh`; it is a hand-run front door.
- **BLOCKED — Guest acceptance at an exact SHA.** The last recorded run is acceptance report 5,
  2026-12-03, at `ef4c3b3d` plus PR #889, covering the menu click path and overlay stacking only;
  its §6 names what it could not see. The last six-claim run is report 4, 2026-12-03, at `f1fa1785`,
  where four of six claims failed (ADR-0003). No recorded run covers install, verify, uninstall and
  rollback, or a user-modified appletsrc surviving uninstall. Unblocked by recording that run with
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
