# Dry run: `ACCEPTANCE_RUNBOOK.md`, executed literally

Head: `8d44a973fe10ce2a4b49c911c22be55fa4f960fd`
Runbook blob: `82ed8291010d3d40abc3f9a56d8d2b78d84ff5d0` (849 lines) — the blob
PR #1196 merged as `8f9b3a60`.
Run at: 2026-12-06 19:22–20:20 CST. Worktree: detached at the head above,
`git status` clean, no VM start/stop, no merge, no lander, no lock taken,
`.github/` untouched.

This file executes the procedure and records where it is wrong. It does not
rewrite the procedure.

## Verdict in one paragraph

The runbook cannot be completed as written, and it fails before the guest is
reached. Section 0 says three of its five gates do not exist; all five do, and
the pull requests it names merged two days before it did. A reader who believes
section 0 stops. A reader who ignores it runs gate 0 and stops again, because
`tools/doctor.py` exits `1` on a clean checkout of this head: the `gates` check
finds six gates with no caller, and step 3 says any FAIL ends the run. Neither
stop is described, and both are permanent at this tree. Past them, four more
statements are false in a way that changes what an operator does: the lock row
gate 1 tolerates is not the lock gate 2 clears; `launch_window=not_found` no
longer exists in the binary; the live-lock path exits `4`, not `2`; and
`startup_report.py`/`visual_gate.py` are both at this head, not absent.

## What is outright wrong or dangerous (read first)

1. **Section 0 blocks every literal run.** It marks gate 0 (`tools/doctor.py`,
   "PR #903"), gate 2 (`tools/qa/guest_launch.sh`, "PR #920") and gate 4
   (`tools/qa/acceptance_bundle.py`, "PR #910") as absent, then says "a run that
   cannot execute gate 0, 2 or 4 is not an acceptance run". All three files are
   in the tree at this head, and the three PRs merged 2026-12-04
   (#903 15:56Z, #910 00:11Z, #920 03:29Z) — two days before #1196 merged
   (2026-12-06 23:24Z). Following the document ends the run in its own
   preamble.
2. **Gate 0 cannot pass at this head.** `python tools/doctor.py` prints 21
   checks and `VERDICT: FAIL (7 failed, 4 warning(s))`. Seven FAIL rows: the
   `gates` audit plus six uncovered gate files (`kinoite/validate_evidence.py`,
   `lacos_app_isolation/…`, `lacos_atomic_updates/…`, `lacos_backup_recovery/…`,
   `lacos_software_center/…`, `lacos_sources/…`). Step 3 says "a FAIL row stops
   the run before the VM is touched". This is not a saturated-host artefact; it
   is the tracked tree.
3. **Steps 10 and 24 act on different lock files.** The preflight's `lock` row
   watches `…/canopy-classic-spike.lock` under the guest runtime dir (today:
   `live canopy process holds /run/user/1000/canopy-classic-spike.lock: 72385`).
   `guest_launch.sh --lock-path` defaults to
   `/home/canopy/.cache/canopy/canopy-classic.lock`, and nothing sets
   `CANOPY_SINGLE_INSTANCE_LOCK`. So step 10's one tolerable WARN ("step 2c
   removes that file") is tolerable for a file step 2c never looks at, and the
   app's own guard (`STALE_LOCK_BLOCKED`) is what decides the launch. This is
   the silent-pass shape the document elsewhere forbids.
4. **Step 22 blocks the operator's shell for 30 minutes.**
   `sudo -n systemd-inhibit … --mode=block sleep 1800` does not return until
   the sleep ends; the runbook never says to background it (`… &`). A literal
   operator loses the session they are driving the run from.
5. **Step 35g greps for a string the product no longer emits.**
   `launch_window=not_found` was replaced by #1193 (merged 2026-12-06 22:41Z,
   before this head): the binary now emits `launch_window=pending poll_ms=`,
   `launch_window=unattributable` or `launch_window=found window=`. The section
   that says "the suffix is true about the poll" cites a token that cannot
   appear.
6. **Step 27's exit-code claim is wrong.** It says a lock held by a live process
   "exits through the same `die`" (i.e. `2`). `guest_launch.sh` prints the error
   and `exit 4`. The header's `4` is the truth; the prose contradicts it.

## Method

- Every step was followed in order, in a detached worktree at the head above.
  Where the literal command failed for a host-mechanical reason, the reason is
  recorded and the step was re-run with the minimum change needed to see the
  rest of it; that deviation is called out in the table.
- "Gate can fail?" was answered by breaking the subject in a scratch copy and
  watching the gate: eight forged-manifest variants for `--verify`, six bundle
  fixtures for `acceptance_bundle.py`, a neutered dispatcher for `--self-check`,
  a missing key, an impossible disk minimum and a bogus VM name for the
  preflight.
- Guest-side steps (12–28, 31–33, 35d–35i, 37) were not executed: the run
  requires starting/driving the VirtualBox guest, which this task forbids. For
  those, the named command and its claimed output were checked against the tool
  source at the same head, and the table says so instead of implying a run.
- No CI workflow invokes any of the five gate tools (`.github/workflows/` has no
  reference to `doctor.py`, `vm_preflight.py`, `guest_launch.sh`,
  `capture_classic_acceptance.sh` or `acceptance_bundle.py`; the doctor itself
  reports `qa/acceptance_bundle.py … tools/qa/acceptance_run.sh calls it, but no
  workflow runs acceptance_run.sh`). The runbook never says the procedure is
  manual-only or that CI cannot run it.

## Step table

68 rows: steps 1–58, lettered steps 35a–35i, and 46a.
`CO` = the named command/flag exists at this head. `OUT` = the output is as
stated. `FAIL` = the gate fails when its subject is broken.
`sec` = wall-clock seconds on this host, first run (host saturated; ±50%).

| # | CO | OUT | FAIL | sec | note |
|---|---|---|---|---|---|
| 1 | yes | **no** | proven (it is red) | 91 | 21 checks, not "thirteen"; `VERDICT: FAIL`; see above |
| 2 | yes | partial | proven | 35 | `--json` is the only flag and the JSON is valid, but it carries 21 checks and also exits 1 |
| 3 | — | **no** | n/a | — | the FAIL rows are gate coverage, not "work impossible"; the run stops here every time |
| 4 | yes | yes | n/a | — | all five env overrides exist in `tools/doctor.py` |
| 5 | yes | **no** | proven | 9 | literal `"$HOME/.ssh/…"` reaches Python as `\c\Users\X1\.ssh\…` → `FAIL key`, `VERDICT BLOCKED`, exit 1; 29 s with `C:/Users/X1/.ssh/…` |
| 6 | yes | partial | n/a | — | Pass A assumes a powered-off VM; the doctor said "not started" while `VBoxManage showvminfo` said `VMState="running"` |
| 7 | yes | n/a | n/a | — | `startvm` not executed (task forbids starting the VM) |
| 8 | yes | partial | proven | 29 | rows match except `key` (`mode 0666 (432 bytes; Windows mode not enforced)` — not `mode 0600`, and the note is inside the parens) and `session_type` (extra ` (logind type=x11)`) |
| 9 | — | yes | n/a | — | the four stand-on rows are the right four |
| 10 | — | **no** | **NO — silent pass** | — | tolerable lock is a different file from the one step 24 clears |
| 11 | — | yes | n/a | — | `WARNINGS` is not read as ready — correct |
| 12 | yes | not run | not testable | — | guest-only; remote/branch exist on origin |
| 13 | yes | not run | not testable | — | guest-only |
| 14 | yes | not run | not testable | — | guest-only |
| 15 | yes | **no** | not testable | — | "on the one vCPU" then `-j 2` — the two halves contradict |
| 16 | yes | not run | not testable | — | guest-only |
| 17 | yes | not run | not testable | — | guest-only |
| 18 | yes | not run | not testable | — | guest-only |
| 19 | yes | not run | not testable | — | guest-only |
| 20 | yes | not run | not testable | — | guest-only |
| 21 | yes | not run | not testable | — | guest-only |
| 22 | yes | **no** | not testable | — | blocks 1800 s with no `&`; see above |
| 23 | yes | partial | proven | 1 | `--help` works but ends with a stray `set -euo pipefail` (its `usage()` slices lines 3–38 of itself) and has no `usage:` line; `--ssh-key` default is `$HOME/.ssh/canopy_plasma6_ed25519`, not `/home/canopy/.ssh/id_ed25519`; bad `--lock-path` fails before SSH, exit 2 |
| 24 | yes | partial | static | — | two probes, `LOCK=cleared stale_pid=… path=…`, `exit 4` — all as stated; the path it operates on is the wrong one (step 10) |
| 25 | yes | yes | n/a | — | `QT_QPA_PLATFORM=xcb`, `XDG_SESSION_TYPE=x11`, `unset WAYLAND_DISPLAY`, `setsid -f` all present |
| 26 | yes | yes | static | — | `xdotool search --onlyvisible --pid`, `TIMEOUT reason=ready_not_seen …`, exit 5 |
| 27 | yes | **no** | static | — | live lock exits `4`, not `2`; `frame capture failed` is real (through `die`) |
| 28 | — | yes | n/a | — | — |
| 29 | yes | yes | not run | 1 | flag list matches `--help` exactly; capture itself not run (guest) |
| 30 | yes | yes | proven | 3 | dies before SSH: `output directory already holds a run (manifest.json)`, exit 2 |
| 31 | yes | yes | n/a | — | eight states and eight triggers match the script byte for byte |
| 32 | yes | yes | n/a | — | every named field, including the two menu `click_*` fields, is written |
| 33 | yes | yes | n/a | — | `complete` is `rc==0 && states==declared` |
| 34 | yes | yes | proven | 35 | ten forged manifests; nine reasons fire by name: `screenshot_sha256_mismatch`, `screenshot_missing`, `state_count_mismatch`, `screenshot_path_unsafe`, `manifest_empty`, `manifest_missing`, `screenshot_dimension_mismatch`, `screenshot_size_mismatch`, `screenshot_not_png` all fire by name. It exits `2` on failure (not 1) — unstated. It never compares `capture_script_sha256` |
| 35 | yes | partial | proven | 30 | 9 checks, not the four claimed; neutering the empty-output guard makes it `FAILED checks=1`, exit 2 |
| 35a | yes | yes | n/a | — | `CLASSIC_OVERLAY_EVENT <action> overlay=… target=… rank= N` is the emitted shape |
| 35b | — | **no** | n/a | 17 | `Main.qml:32` is `function startupMark(name)`; `Wallpaper { anchors.fill: parent }` is line 43. `Wallpaper.qml:29-30/52-53/87` are right. The snippet cannot run: `guest-03.png` and `guest-08-trunk-desktop.png` exist nowhere in the tree |
| 35c | yes | yes | n/a | — | `pgrep -x "canopy-classic-"` is exactly the 15 `comm` characters |
| 35d | yes | partial | aborts on host | 1 | `--approved-dock` exists and the in-script table really is 731/796/861/926/991/1056/1121/1186; `--dry-run` exists (host-checkable) and is not mentioned; on this host it aborts `HARNESS_ENV_INVALID: probe_missing=xdg-settings`, exit 3 |
| 35e | **no** | yes | n/a | — | `tools/qa/guest_derive_tiles.py` is genuinely absent, as stated; the eight centres have no generator at this head |
| 35f | yes | yes | static | — | `VERDICT: REFUSED tiles=… pass=… harness=… product=… refused=…`, and `REFUSED` returns 0 |
| 35g | **no** | **no** | n/a | — | `launch_window=not_found` is gone; #1193 merged before this head |
| 35h | yes | yes | n/a | — | `tests/test_c100_window_token_table_parity.py` exists; `awaitWindowForTile(name, before, 2000)` matches `kLaunchWindowObservationMs = 2000` |
| 35i | yes | yes | not run | — | `--self-test-settings-entrypoint` exists with modes dock/keyboard/qml and prints `SETTINGS_ENTRYPOINT_FIXTURE_PASS: <mode> target=… …`; binary not built on this host |
| 36 | — | yes | n/a | — | the five admissibility conditions are consistent with the tools |
| 37 | yes | partial | n/a | 1 | flags match; `--json /c/Users/…` fails (`cannot write record: … '\c\Users\…'`, exit 2); `--json C:/Users/…` works |
| 38 | — | yes | proven | 2 | a manifest with `complete:false` → `capture_incomplete`; a wrong per-state digest → `screenshot_digest_mismatch`; a log with a QML asset failure → `asset_open_failure` |
| 39 | — | yes | proven | 2 | `0` clean, `1` failed, `3` incomplete (no args), `2` IO error — all four observed |
| 40 | **no** | **no** | n/a | — | `tools/qa/startup_report.py` and `tools/qa/visual_gate.py` are both at this head; the gate actually runs (`method: ran_visual_gate`), so the fallback paragraph describes a path that does not execute |
| 41 | — | yes | n/a | — | the four `cannot_prove` strings match the bundle output exactly |
| 42 | — | yes | n/a | — | — |
| 43 | yes | yes | n/a | — | `ShellMenuBar.qml`, `ShellMenuPopupSet.qml`, `menusLoader` all exist |
| 44 | — | yes | n/a | — | — |
| 45 | yes | **no** | **NO — silent pass** | — | neither `--verify` nor the bundle compares `capture_script_sha256`; a manifest claiming `deadbeef` verified `OK`, so an old capture passes under a new harness |
| 46 | — | yes | n/a | — | — |
| 46a | yes | yes | n/a | — | — |
| 47 | yes | yes | n/a | — | the fifteen-character truncation is real |
| 48 | yes | yes | n/a | — | — |
| 49 | yes | yes | n/a | — | — |
| 50 | yes | yes | n/a | — | — |
| 51 | yes | yes | n/a | — | — |
| 52 | yes | yes | n/a | — | default window is 1200×750 (`m_last{…,1200,750,…}`) |
| 53 | yes | yes | proven | 1 | `PIN_ON_TRUNK`, then `PIN_PATH_OK` |
| 54 | yes | yes | proven | 1 | conflict grep: no output, exit 1; `git diff --stat … -- .github/workflows`: empty |
| 55 | yes | yes | proven | 1 | `git show <sha>:<path> \| sha256sum` equals `sha256sum <path>` on a clean tree |
| 56 | — | yes | n/a | — | advisory; keys match the panel model |
| 57 | — | yes | n/a | — | advisory |
| 58 | — | yes | n/a | — | advisory |

Row counts: 68 total. 17 rows carry a measured time — executed against real tool
output, including deliberate breaks in scratch copies (ten forged manifests, ten
bundle fixtures, a neutered dispatcher, a bogus VM name, an impossible disk
minimum). 13 rows are guest-side and were not executable here. The
remaining 38 were checked against the tool source at this head or are advisory
text. 11 rows assert output that is false; 8 more are partly true. Three gates
would pass with their subject broken: the lock row (10), the self-check's
coverage assertion (35), and the harness-digest claim shared by 34, 39 and 45.

## Ranked: what needs rewriting (follow-up, not this PR)

1. **Section 0's tool table** — the only section that a reader meets first and
   the only one that ends the run. It must list all five gates as present, with
   the PRs that landed them, and drop the "cannot execute → not an acceptance
   run" sentence or make it conditional on a missing file, checked at runtime.
2. **Steps 1–3, the doctor** — replace "thirteen checks" with the count the tool
   prints (21 today, and it will grow), name the `gates` check and its seven
   rows, and separate "this machine cannot do the run" (key/VM) from "this tree
   has an uncovered gate" (a repo defect that is not about the host). As
   written, step 3 makes the procedure unrunnable on the trunk it shipped on.
3. **Steps 10 and 24, the lock** — one path, named once, or an explicit
   statement that the preflight watches `$XDG_RUNTIME_DIR/canopy-classic-spike.lock`
   while `guest_launch.sh` clears `~/.cache/canopy/canopy-classic.lock`, because
   the app only moves its lock to that path if `CANOPY_SINGLE_INSTANCE_LOCK` is
   set, and nothing in the procedure sets it. Today the one tolerable WARN is
   tolerable for nothing.
4. **Step 35g** — the whole `launch_window=` section describes the pre-#1193
   token. It should quote the strings the binary emits at this head
   (`pending poll_ms=`, `unattributable`, `found window=`) and drop the claim
   that #1193 is "in review".
5. **Step 5 and every `<out>` path** — `"$HOME/…"` and `/c/Users/…` reach the
   native Python as `\c\Users\…`; the runbook is written for a POSIX host and is
   being followed on Windows in git-bash. One sentence on the path form, or the
   commands use `C:/…`.
6. **Step 27** — say `4` for the live-lock path (the code does), and stop
   claiming that path goes through `die`.
7. **Step 40** — `startup_report.py` and `visual_gate.py` are at this head.
   Either point at them or delete the fallback paragraph; as written a reader
   believes the bundle is guessing when it is actually running the gate.
8. **Steps 34, 39 and 45** — the harness digest is recorded and never compared.
   If step 45's "repeat after any change" is meant to be enforced, `--verify`
   and the bundle must compare `capture_script_sha256` to the script they are
   running; today `deadbeef` verifies `OK`.
9. **Step 22** — background the inhibitor, or say that it must not be run in the
   session that drives the capture.
10. **Step 35b** — `Main.qml:32` → `:43`, and either ship the two sample frames
    or drop the snippet; it cannot run from a checkout.
11. **Step 23** — the `--ssh-key` default is wrong, and `--help` prints a source
    line (`set -euo pipefail`) because `usage()` slices itself; the runbook's
    "`--help` prints this list" is therefore not quite true.
12. **Step 8's row formats** — `mode 0600` vs the `0666` a Windows host reports,
    and the unmentioned ` (logind type=x11)` suffix: a reader who string-compares
    the table to the output sees two mismatches that are not defects.
13. **Step 6 / the doctor's `vm` row** — the doctor prints `registered (not
    started)` for a running VM. Either the detail becomes state-aware or the
    runbook stops implying the doctor's `vm` detail tells you whether Pass A or
    Pass B applies.
14. **Step 35d** — mention `--dry-run` (the only host-checkable mode) and say
    what it needs (`xdg-settings`), so the round is not presented as
    guest-or-nothing.
15. **Step 35** — "proves the dispatch table covers every `cmd_*` verb" is a
    comparison of `declare -F` against itself: it cannot fail for a verb whose
    name has a digit. Keep the other three assertions, which do fail when the
    subject is broken.

## Evidence kept

- `tools/doctor.py` table and `--json` (21 checks, 7 FAIL, exit 1)
- `vm_preflight.py`: literal-command run (BLOCKED), native-path run (BLOCKED on
  a live lock), bogus VM (exit 1), impossible disk minimum
- `capture_classic_acceptance.sh --verify`: 10 forged manifests, each reason
  reproduced by name; the `deadbeef` harness digest accepted
- `capture_classic_acceptance.sh --self-check`: pass, and `FAILED checks=1`
  after neutering the empty-output guard
- `acceptance_bundle.py`: clean/0, failed/1 (three shapes), incomplete/3,
  IO error/2, plus the MSYS path failure
- `guest_click_round.sh --dry-run --approved-dock`: `HARNESS_ENV_INVALID`, exit 3
- steps 53–55 executed verbatim at this head
