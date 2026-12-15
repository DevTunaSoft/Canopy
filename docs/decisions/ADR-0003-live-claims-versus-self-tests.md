# ADR-0003: A green offscreen self-test is not evidence that a click works

Status: proposed, 2026-12-03

## Context

The 2026-12-03 acceptance run at `f1fa178567baee718ca8105b4cb1e7f703223e3f`
finds four of six claims failing in the Plasma 6 guest: no top-bar menu opens,
overlays stack instead of excluding each other, Escape stops after the first
overlay, and the power row shows nothing with `BAT0` at 100 percent. The
offscreen checks are green at the same commit. The self-test drives the menu
API and records `menuCheck menusFound=1 got=1 opened=1 itemFound=1` (the
contract in `docs/perf-deferred-shell-menus-177c380.md`); the two
source-contract tests assert the wiring text, including
`return menusLoader.item.openMenuAt(name, anchor)` and
`onClicked: actionMenu.open()` (`tests/test_classic_menu_geometry.py`,
`tests/test_classic_shell_menus.py`). None of these checks produces a pointer
event.
Evidence: [ACCEPTANCE_REPORT_4_2026-12-03](../evidence/ACCEPTANCE_REPORT_4_2026-12-03.md).

## Decision

A green offscreen self-test is not evidence that a click works. A claim about a
pointer-driven behaviour counts only when a test starts from a real pointer
event in a running window and observes the resulting UI state.

### Cause on the programmatic side

The self-test resolves `canopyShellMenuBar`, calls `menuFor("File").open()`
itself, and reaches the popup set with the loader item already present, which is
why it can report `opened=1 itemFound=1`. Nothing on that path depends on a
button receiving a click, so the check reports the wiring as ready while a click
reaches none of it.

### Cause on the click side

`onClicked: actionMenu.open()` reaches the same proxy, but `openOwnedMenu()` in
`prototype/classic/ShellMenuBar.qml` sets `menusLoader.active` and returns
`false` while `menusLoader.item` is null, before `openMenuAt()` runs. No path
retries the open when the loader finishes, so the click leaves the button
highlight and no popup.

## Alternatives rejected

- **Rely on the self-tests alone.** At f1fa1785 they are green while all six
  menus are inert. A check that calls `open()` inside the process does not
  exercise hit-testing, pointer delivery or the loader's timing at click time.
- **Treat a passing CI as acceptance.** CI reports the offscreen suites that are
  green at f1fa1785, and those suites observe no popup, overlay stack or Escape
  focus hand-off. A green run leaves the four failures unchanged.
- **Harden the self-test instead of the click path.** Stricter assertions on the
  programmatic call make the check harder to satisfy without changing what a
  click does; the defect is that the click path returns before `openMenuAt()`.

## Consequences

- The click path needs its own test that starts from a real pointer event: an
  `xdotool` click at the measured button centre in the guest, asserting a visible
  popup, not a call to `open()`.
- Acceptance runs are repeated after any change to the loader or popup path:
  `prototype/classic/ShellMenuBar.qml`, `prototype/classic/ShellMenuPopupSet.qml`,
  the `Main.qml` click wiring, or the harness states that drive them.
- Overlay exclusivity and Escape focus are accepted on the same terms: guest
  frames after real key and pointer input, never a self-test marker.
- Where a suite is green and the guest disagrees, the guest measurement is the
  acceptance result and the suite is recorded as a self-test.
