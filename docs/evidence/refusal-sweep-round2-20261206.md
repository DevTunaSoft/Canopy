# Refusal-text sweep, round 2 — 2026-12-06

Base: `cb1995f2` (`origin/integration/canopy-plasma6-20261127`, past `0b1b0fc5`).
Branch: `fix/refusal-sweep-round2-20261206`.
Worktree: `C:/tmp/refusal-sweep2-20261206`.

Same question as round 1 (`#1205`, `docs/evidence/refusal-text-sweep-20261206.md`,
which is **not** on this trunk): **does the sentence name a reason the code
actually checked, and can the code reach that branch?** A sentence asserting
absence for a case that is not absence is the defect class.

This round surveyed exactly the paths round 1 listed as not surveyed. It skipped,
deliberately, the paths round 1 cleared: `DockRefusalText.cpp`,
`LauncherOverlay.qml`, `PreviewWindow.qml`, `SettingsPanel.qml`,
`TerminalBackend.cpp`, `FileManagerBackend.cpp`, `panel_model.py`,
`quick_controls_state.py`, `file_browse_feedback.py`, `native_file_open.py`,
`x11_client_list.py`, `ShellMenuPopupSet.qml`. `DockTile.qml` was not touched.

Line numbers are at this branch's head, after the fixes.

## Fixed in this round (8)

| # | Surface | Sentence (before → after) | Names the reason checked? | Reachable? | Verdict |
|---|---|---|---|---|---|
| F1 | `tools/qa/guest_click_sequence.sh:335` (parser), `:379` (classify) | asserted `CANOPY_DOCK_ACTIVATED "<tile>" <outcome>` **must end** after the outcome; the product has appended a detail on the same line since `#1185` (`main.cpp:107-119`, `:715/729/738` `launch_window=…`, `:1703/1783` `preview opened\|closed`) | **no** — the assertion pinned a line shape the product no longer writes, so `Terminal` could only ever be `SILENT` | yes, every launch | **FIXED**: optional `[<detail …>]`; the outcome is `BASH_REMATCH[2]`, never the last token |
| F2 | `tests/test_c100_guest_click_sequence.py:53-66,212` | the simulated `Terminal` line dropped the detail to fit the broken parser | **no** — a hand-written line, not the product's | yes | **FIXED**: uses the exact recorded trunk line from `tests/fixtures/dock_round_20261205_activation_lines.tsv`; new `files_preview_opened` case |
| F3 | `docs/GUEST_CLICK_SEQUENCE.md:13,32-36,150` | documented the same suffix-free shape | **no** | n/a | **FIXED**: shape documented; the `f000eef7` table is labelled as a pre-`#1185` measurement rather than rewritten as if re-measured |
| F4 | `canopy_features/installer/uninstall_integrity.py:341-352` | `MISSING owned file: <p>` was emitted from `Path.exists()`, which answers `False` for **any** `OSError` (EACCES on a parent, ELOOP) | **no** — absence was asserted from a failed probe | yes, via `lstat` | **FIXED**: `os.lstat` in the existing `try`; `FileNotFoundError` → MISSING, any other `OSError` → `unprobeable owned file (PermissionError)` |
| F5 | `canopy_features/installer/autostart_consent.py:575` | `not exact-byte owned; removed nothing` for **any** state ≠ `REGISTERED`, including `UNSAFE` raised by a *different* app's symlink in the same directory | **no** — this app's ownership was never evaluated in that branch | yes: `assess_status` returns `UNSAFE` if any observed file is unsafe (`:358`) | **FIXED**: `not in the exact-byte owned state (<STATE>); removed nothing` |
| F6 | `canopy_features/installer/upgrade_ownership.py:171-178` | `old installation not owned: MODIFIED` / `: UNREADABLE` — "not owned" is false for both (MODIFIED is ours-but-edited; UNREADABLE is a marker that could not be read) | **no** for two of the three states | yes (`InstalledOwnership.state`) | **FIXED**: `old installation ownership state is <STATE>; only an OWNED copy may be upgraded` |
| F7 | `canopy_features/mint/install_recovery_plan.py:354-369` | `owned entry is not installed and exact` for an unsafe path **or** `MODIFIED_OR_UNMANAGED` | **no** — `not installed` for an entry that is installed and edited, and for one whose path is merely unexpected | yes (`plan_uninstall`) | **FIXED**: two branches — `owned entry state is not exact-owned: <reasons>` (checksum mismatch / unexpected path) and `owned entry is not in the exact-owned installed state: <status>` |

One more sentence fix, in the sibling harness:

| # | Surface | Sentence | Names the reason? | Reachable? | Verdict |
|---|---|---|---|---|---|
| F8 | `tools/qa/guest_click_round.sh:637-649` | `no_trash_location` was checked against `<data>/Trash` existing; the product refuses unless `<data>/Trash/files` **is a directory** (`main.cpp:1741-1753`) | **no** — a looser probe than the product's, so an honest refusal could be scored `PRODUCT_REFUSAL_CONTRADICTION` | yes (Trash present, `files/` absent) | **FIXED**: checks `<data>/Trash/files` with `-d`; evidence says `trash_files_dir=` / `no_trash_files_dir=` |

F8's test was updated (`test_c100_guest_click_round.py:717-721,760-765,820-836`):
`trash_present` now needs `Trash/files`, and a new `trash_no_files` case proves
`Trash/` without `files/` is `consistent`, not a contradiction.

F7's sentence is asserted in two places, because the same refusal reaches two
entry points: `canopy_features/mint/install_recovery_plan.py:plan_uninstall`
directly (`tests/test_mint_install_recovery_plan.py:171-188`) and through the
CLI's dry run (`tools/register_classic_preview.py:307` →
`tests/test_register_classic_preview.py:82-95`). Both assertions pin a whole
sentence now. The second one still pinned `not installed and exact` — the
wording F7 removed — so the change was half-propagated: the sentence improved
and one of its two assertions kept demanding the false claim. It is updated to
`^owned entry state is not exact-owned: ownership_checksum_mismatch$`; the
first case of the direct test pins
`^owned entry is not in the exact-owned installed state: NOT_INSTALLED$`.
Anchoring both ends is deliberate: the old sentence must not be able to satisfy
either assertion, and a message that adds or drops a recorded reason fails.

## Ledger — reported, deliberately not patched (5)

**L1 `Refusal::NotADirectory` for `manifest.json` that is not a regular file.**
`rust/canopy-evidence/src/verify.rs:446-450` returns `NotADirectory { path:
manifest.json }` when `metadata.is_file()` is false, so `code()` is
`not_a_directory` and the sentence (`:397-406`) says "manifest root
<...>/manifest.json is not a directory or does not exist". The display text was
fixed for the root-is-absent branch; this branch needs its own refusal (for
example `NotARegularFile`) so the sentence and the code name what was checked.
Needs a variant plus the two tests that match `NotADirectory`.

**L2 `MissingAppTracker.state()` reports `not_in_catalog` for an app it never
looked up.** `canopy_features/catalog/missing_app_availability.py:232-238`.
`launch_permitted` is correctly `False`, but the reason token claims a catalog
lookup that did not happen. `REASON_*` is a closed vocabulary the host reads
(`to_dict`), and `tests/test_pe063_missing_app_availability.py:62-70` pins the
current answer, so the fix is a new token (`unobserved`) plus the consumers —
a contract change, the same shape as round 1's `NotInstalled` entry.

**L3 `_safe_status` turns a probe failure into `UNSAFE`.**
`canopy_features/mint/install_recovery_plan.py:180-184` maps any
`OSError`/`ValueError`/`TypeError` to the string `"UNSAFE"`, and
`snapshot_desktop_entry` then records the reason `managed path is unsafe`
(`:201-202`). A path that could not be inspected is not evidence that it is
unsafe. Needs a distinct status value (or a distinct reason) threaded through
`plan_install` / `plan_recovery`.

**L4 `assess_status` returns `UNSAFE` for every app when one file is unsafe.**
`canopy_features/installer/autostart_consent.py:358-359`. The directory-wide
refusal is deliberate and documented, but `status(root, app_id)` then reports
`UNSAFE` for an app whose own entry was never judged. Fixing the sentence (F5)
removed the false "not owned" claim; the token itself is a behaviour change
(per-entry state plus a directory-level flag).

**L5 `guest_click_sequence.sh` still expects `Browser|refused:unavailable`.**
`tools/qa/guest_click_sequence.sh:117`. The recorded trunk fixture
(`tests/fixtures/dock_round_20261205_activation_lines.tsv:9`) shows `Browser
launched launch_window=not_found` on a session that has a browser, and
`guest_click_round.sh` now refuses to run unless the session names a resolvable
http handler. On a conforming guest the table's expected cell is therefore
`launched`, and a correct product run scores `WRONG`. Changing the cell needs a
guest measurement, not a reading of the source; the same row is carried in
`docs/GUEST_CLICK_SEQUENCE.md:22` and `tests/test_c100_guest_click_sequence.py:71`.

Related, outside this sweep's paths: `tools/register_classic_preview.py:310`
carries the same `not exact-byte owned; removed nothing` sentence F5 fixed, in
the same shape. It belongs with the next pass over that module.

## Cleared — honest, derivable, reachable

| Surface | Sentence(s) | Names reason | Notes |
|---|---|---|---|
| `rust/canopy-contracts/src/focus_order.rs:111-121,130-141` | all 13 error strings | yes | each is produced by the check that names it; `DuplicateTarget` reports the **view**, matching the Python reference (`focus_order_contract.py:103`) it is a port of |
| `rust/canopy-contracts/src/pinned_items.rs:58-71` | `duplicate app_id` / `invalid app_id` / `too many operations` | yes | `invalid app_id` covers empty/over-long/whitespace exactly as `is_valid_app_id` |
| `rust/canopy-contracts/src/running_indicators.rs:65-80` | five strings | yes | `DuplicateOwnerPid`, `NegativeSequence`, `InvalidAppId`, `InvalidPid`, `TooManyEvents` each match their constructor check |
| `rust/canopy-evidence/src/verify.rs:314-405` | 22 refusal displays | yes | each display restates its variant's checked fact (`bytes`/`limit`, `path`/`reason`, `expected`/`actual`); `MissingImage` says "not a readable file", which is what `fs::metadata` returned |
| `canopy_features/shellpack/installer.py` (96 `raise _Refusal` sites) | path-and-errno sentences, e.g. `permission denied at %s`, `%s is not a regular file`, `no journal at %s; refusing to guess what was installed` | yes | `_lstat` (`:423-431`) returns `None` only for `FileNotFoundError`/`NotADirectoryError`, so "missing" is reachable only when missing; `_os_refusal` (`:313-331`) names errno class, never `str(exc)` |
| `canopy_features/installer/uninstall_integrity.py:325,339-366` | `install root unprobeable (…)`, `OWNERSHIP MISMATCH: …`, `symlinked parent directory for …`, `unrelated file preserved: …` | yes | each names the probe that produced it |
| `canopy_features/installer/autostart_consent.py:507,569` | `unsafe autostart entry: <reason>`, `duplicate entries; removed nothing` | yes | `reason` is the recorded `ObservedEntry.reason` |
| `canopy_features/mint/install_recovery_plan.py:309,357,411` | `install refused: <reasons>`, `recovery refused: <blockers>` | yes | the recorded reasons are joined into the sentence |
| `tools/qa/guest_click_round.sh:245-255,489-499` | outcome vocabulary + `refused:<token>` family | yes | every token still emitted at this trunk; `launch_window=unsupported` (`main.cpp:716`) is not named in the header but falls through to `claim=none`, so it cannot pass or fail wrongly |

## Test evidence

All run in this worktree, `-j1`, under the machine-wide
`bash C:/Users/X1/canopy-work/onlyone.sh --wait …` lock:

- one `python -m unittest` run over `tests.test_c100_guest_click_sequence`,
  `tests.test_c100_guest_click_round`, `tests.test_c100_installer_uninstall_integrity`,
  `tests.test_c100_uninstall_integrity_error_bound_pe122`,
  `tests.test_c100_uninstall_integrity_root_ancestor`,
  `tests.test_c100_uninstall_integrity_wrong_type_path_0328fae`,
  `tests.test_c100_installer_autostart_consent`,
  `tests.test_c100_autostart_consent_gate`,
  `tests.test_c100_installer_upgrade_ownership`,
  `tests.test_mint_install_recovery_plan`, `tests.test_refusal_truth_audit` — **290
  tests, OK**. Run at `6552fc25`; the branch was then rebased onto `cb1995f2`
  and that rebase rewrote no line of the twelve code and test files this branch
  touches, so the result covers the current head. A rerun at the head was
  queued behind the shared `onlyone.sh` lock, which another unit's VM
  regression job held for the rest of this session.
- `cargo test -j1 -p canopy-evidence` — 40 integration + 5 doc tests, **OK**;
  `cargo fmt -p canopy-evidence` applied
- `python tools/qa/pin_refresh.py check` (read-only) — **48 pins, 48 match**; no
  pin moved, so no pin-refresh commit is part of this branch
- suite budget, read structurally from the AST — 10 569 test methods / 95 806
  code lines against ceilings 10 630 / 95 884: 61 methods and 78 lines of
  headroom, no violation

Negative control for F1: with the pre-fix `ACTIVATION_RE`, the recorded
`Terminal` line `… "Terminal" launched launch_window=found window=54525965
raise=accepted` does not match, so `classify_tile` leaves the tile `SILENT` —
the assertion could only fail. Post-fix it is `PASS | launched`.

## What remains

1. L1 — a distinct refusal for a `manifest.json` that is not a regular file.
2. L2 — `unobserved` as a first-class availability reason.
3. L3 — a probe-failure status distinct from `UNSAFE` in the recovery planner.
4. L4 — per-entry autostart status instead of a directory-wide `UNSAFE`.
5. L5 — re-measure the six-tile dock and update the `Browser` expected cell.
6. `tools/register_classic_preview.py:310` — same sentence as F5, different module.
