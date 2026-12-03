# Canopy roadmap

Canopy is a desktop shell prototype on KDE Plasma 6 and KWin. This roadmap
orders five milestones by what closes [issue #107](https://github.com/DevTunaSoft/Canopy/issues/107):
a standalone window is not a shell. The current state is in
[README.md](../README.md); the layer contract is in [ARCHITECTURE.md](ARCHITECTURE.md).

**Rust lane.** Rust is the direction for new core code. The first crate exists
(`rust/canopy-core`, #853), but the Python modules remain the reference until a
port passes the same behavioural cases. Until then, new core logic stays in
Python.

## 1. Put Classic inside the Plasma session

Issue #107: session, compositor and window ownership.

Done so far:
- `tools/native/build_baseline.py` builds a user-scope KPackage,
  `org.kde.plasma.canopyclassic`, with the compiled binary, approved assets,
  FOSS documents and a SHA-256 manifest. It does not install or launch.
- #855 recorded the installed applet in the guest: id 26 loads, paints nothing,
  and plasmashell refuses the package as a containment because its root is not
  a `ContainmentItem`.
- #864, in review, makes the applet a panel launcher: an 18 px Canopy mark and
  a label, one fixed path token with no arguments, one launch in flight, and a
  tooltip on failure. The PR reports a guest run on Plasma 6.6.7 where a click
  starts the packaged binary as a child of plasmashell.

Next single step: land #864 after review, then decide whether the panel item
should host the dock surface instead of starting a window. That containment
question is the milestone, and it is still open.

Done when: at an exact SHA on the documented Kubuntu LTS Plasma 6 guest, the
installed package shows the dock or panel in the running session, launches and
focuses real applications, opens no standalone desktop window, and uninstalls
to the prior layout.

## 2. Give the host one owner per service

Issue #107: host-owned app, window, task, notification, power, accessibility,
settings and input state.

Done so far:
- #857 shows read-only network, volume and battery state in quick controls;
  `canopy_features/quick_controls/host_status_producer.py` (#850) is the pure
  producer behind it and reuses the existing `capabilities.report` topic.
- #856 gives each overlay one focus owner and explicit Escape precedence.
- #840 makes the notification centre disclose one unavailable state instead of
  inventing rows.
- #848 makes every menu entry act or disclose why it cannot.
- `canopy_features/notifications/daemon_interop.py`, `host_snapshot_producer.py`
  and `delivery_lifecycle.py` are pure contracts and producers over one trusted
  source. They are not a D-Bus client.
- `canopy_core/window_focus_adapter.py` mints the single host authority for
  focus decisions.

Next single step: give notifications the first real host owner. Feed the centre
from the daemon interop contract and delete the preview's local row store, so
notification state has one producer.

Done when: each service has one owner, the pure modules feed adapters instead
of a second state store, and a session restart restores window, application and
notification state without a second daemon.

## 3. Make install and recovery reversible on a guest

Issue #107: reversible non-root installation and real guest evidence.

Done so far:
- `tools/native/templates/install.sh`, `uninstall.sh` and `verify.sh` install at
  user scope, verify archive hashes, back up
  `plasma-org.kde.plasma.desktop-appletsrc`, and preserve user-modified files.
- `tools/native/build_baseline.py` checks a pinned `SOURCE_ID.json` and two
  byte-identical packagings before an archive is shipped.
- #855 records a guest install and load of the placeholder (`ADD_RESULT=ok
  id=26`). #864, in review, records a `kpackagetool6 --upgrade`, a plasmashell
  restart and a launch from the panel.

Next single step: run install, verify, uninstall and rollback at one exact SHA
on the documented guest, and record that a user-modified Plasma configuration
survives.

Done when: install, verify, uninstall and rollback are demonstrated at an exact
SHA on the guest; a user-modified Plasma configuration survives uninstall; and
a failed start returns to the stock session.

## 4. Run and switch one second Shell Pack

Issue #107: Shell Pack trust boundaries and in-session mode switching.

Done so far:
- #861 adds `canopy_features/shellpack/loader.py`, a pure trusted loader with
  prepare, apply, verify and rollback over caller-supplied values.
- `canopy_core/registry.py` and `canopy_core/scaffold.py` discover and create
  metadata-only packs; neither loads or executes QML.
- `canopy_core/shell_host.py` switches in-process `Presentation` adapters with a
  bounded audit record.

Next single step: bind the loader to two real presentation adapters in-process,
Classic and one second built-in pack, and keep third-party QML refused at the
boundary.

Done when: Classic and one second built-in pack switch in-session with
applications open, no data loss, no second compositor or shell, and shell-owned
memory shows no unbounded growth after repeated switches; third-party code
stays refused.

## 5. Start the Rust core crate

The first concrete step of the Rust lane, now started.

Done so far:
- #853 adds the `rust/` workspace and `canopy-core`, a std-only crate with
  `uri_gate` and `path_jail`, a pinned toolchain (1.100.1), and `rust.yml`
  running `cargo fmt --check`, `clippy` and `cargo test` with `--locked`.
- Parity is pinned by a 191-row URI matrix, a path-jail contract and a no-panic
  corpus; deliberate divergences are named in `rust/README.md`.

Next single step: port one module with runtime state, such as dock autohide or
focus intents, behind the same behavioural corpus, and leave the Python module
authoritative until parity is shown.

Done when: `cargo test` runs in CI, the crate builds on the reference toolchain,
and the ported module satisfies the same behavioural cases as its Python
counterpart while the Python module remains authoritative.

## Out of scope for these five

Public release, ISO, LacOS base selection and owner visual acceptance keep their
own gates. A milestone is complete only with exact-SHA guest evidence and
independent review.
