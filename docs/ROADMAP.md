# Canopy roadmap

Canopy is a desktop shell on KDE Plasma 6 and KWin. This roadmap orders the next five milestones by what closes [issue #107](https://github.com/DevTunaSoft/Canopy/issues/107): a standalone window is not a shell. What exists today is in [ARCHITECTURE.md](ARCHITECTURE.md).

**Rust lane.** Rust is the direction for new core code. The first step is a crate, not a rewrite. Until milestone 5 lands that crate and proves parity, new core logic stays in Python and the Python modules remain the reference.

## 1. Put Classic inside the Plasma session
Issue #107: session, compositor and window ownership. Today the Classic Qt application is a standalone `ApplicationWindow`, and the Plasma applet has an empty representation.

Work: host the Classic presentation in a real Plasma containment (panel or dock) in a Plasma 6 session, with one plasmashell and one KWin, launching and focusing real applications from that surface.

Done when: at an exact SHA on the documented Kubuntu LTS Plasma 6 guest, the installed package shows the dock or panel in the running session, launches and focuses real applications, opens no standalone desktop window, and uninstalls to the prior layout.

## 2. Give the host one owner per service
Issue #107: host-owned app, window, task, notification, power, accessibility, settings and input state.

Work: connect those services to host adapters over `canopy_core`, and remove parallel producers where Plasma already owns the service.

Done when: each service has one owner, the pure modules feed adapters instead of a second state store, and a session restart restores window, application and notification state without a second daemon.

## 3. Make install and recovery reversible on a guest
Issue #107: reversible non-root installation and real guest evidence.

Work: non-root user-scope install, ownership-aware uninstall, backup and restore of the Plasma layout, failed-start and crash recovery, and no login-manager replacement.

Done when: install, verify, uninstall and rollback are demonstrated at an exact SHA on the guest; a user-modified Plasma configuration survives uninstall; and a failed start returns to the stock session.

## 4. Run and switch one second Shell Pack
Issue #107: Shell Pack trust boundaries and in-session mode switching.

Work: a trusted loader for built-in packs with prepare, apply, verify and rollback; monitor-aware layout; third-party executable QML and JavaScript refused; bounded memory across repeated switches.

Done when: Classic and one second built-in pack switch in-session with applications open, no data loss, no second compositor or shell, and shell-owned memory shows no unbounded growth after repeated switches; third-party code stays refused.

## 5. Start the Rust core crate
The first concrete step of the Rust lane.

Work: add a Cargo workspace and the first core crate for new code, with the same value and decision contract as the Python modules. Port one module first, for example focus intents or dock autohide, behind parity tests.

Done when: `cargo test` runs in CI, the crate builds on the reference toolchain, and the ported module satisfies the same behavioural cases as its Python counterpart while the Python module remains authoritative.

## Out of scope for these five
Public release, ISO, LacOS base selection and owner visual acceptance keep their own gates. A milestone is complete only with exact-SHA guest evidence and independent review.
