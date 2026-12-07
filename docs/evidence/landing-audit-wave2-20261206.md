# Landing audit, wave 2 — the ten most recent merges

Tip read: `88ef66740b5604b30f277cdbe76498461a236a4b`
(`Merge pull request #1181 from DevTunaSoft/fix/pin-partial-resolve-20261206`,
2026-12-06T19:08:05Z, first parent `0f1827ca`).

Every merge below is checked against the tree at that tip, not against its PR body.
For each one I read `git show --first-parent --stat` and the diff, found the
mechanism by `file:line`, re-ran the modules whose counts it prints, and
re-measured every number it quotes. Test modules were run in a private detached
worktree at the tip with `PYTHONPATH` set to it.

Host at audit time: Windows 11, 8 logical CPUs, `/proc/loadavg` **13.00** (a
competing VM and other agents). That matters only for wall-clock claims: the
suite-cost numbers are static counts, and `test_worktree_reclaim` (174 s) is
reported for its verdict, not its duration. No Qt build was produced here
(`qmake6` absent), so the prototype's measured-millisecond claims were
**re-derived from the PR's own committed raw records** rather than re-run; that
is stated per row instead of being passed off as a fresh campaign.

Verdicts: `held` (code at the cited place, claim reproduces), `drifted` (the
mechanism exists, the number/line moved — both given), `false` (the mechanism
does not exist, never ran, or the number was never true at the commit it names).

---

## 1. The table

| PR | Claim | Verdict | Evidence |
|---:|---|---|---|
| **#1181** `88ef6674` | `tests.test_c100_pin_merge_resolve` runs 28 tests, OK | **held** | `Ran 28 tests … OK` at the tip. `ScopeTests` present in `tests/test_c100_pin_merge_resolve.py`. |
| #1181 | Exit contract 0/1/2/3, `3` = partial with `PIN-RESOLVE RESULT:` / `PIN-RESOLVE REMAINING:` on stdout | **held** | `tools/qa/pin_merge_resolve.py:105-110` (`EXIT_OK`…`EXIT_PARTIAL=3`), `:239-240` returns partial only when `self.modules` were written, `:113-114` the two tags. |
| #1181 | Five new names added: `Unresolved`, `WriteError`, `_relative_module`, `_marker_state`, `_nothing_resolved`; `_candidate_modules` returns `(owned, foreign)` | **held** | `pin_merge_resolve.py:163, 215, 857, 897, 969`; `:875` `def _candidate_modules(...)` returning the pair. |
| #1181 | `collect_suite_cost`: 595 modules, **95,710** code lines / **10,512** test methods, 0 violations | **false** | Re-measured at the merged tree (`git diff e09b3482 88ef6674` is empty, so the head tree *is* the merge tree): **595 modules, 95,745 lines, 10,518 methods**. `0 violations` survives (ceilings 95,884 / 10,630). |
| #1181 | `patch -p1 --dry-run` against `landN4.sh` "applies clean, **3 hunks**" | **false** | `lander-partial-resolve.patch` carries **4** hunks (`@@` at lines 26, 39, 62, 77). Its own preamble says "Two hunks". `landN4.sh` is not in this repository, so the dry-run itself is `NOT_REPRODUCIBLE`. |
| **#1179** `0f1827ca` | `tests/test_c100_pr_claim_check.py`: 58 tests, all passing | **held** | `Ran 58 tests in 0.085s … OK`. |
| #1179 | `TEST_COUNT` now requires a run shape; `10,455` can never yield `455` | **held** | New regex `tools/qa/pr_claim_check.py:102-106` (`(?<![\w.,])` + thousands-separated `_COUNT` + `tests?`/`test cases?`). Old regex at `606dcc54:81-84` (`(?<![\w.])(?P<n>[0-9]{1,6})\s+tests?\b`) does match `455 test` inside `10,455 test methods` — the RED is real. |
| #1179 | Adjacent modules: `pr_claim_gate_wired` 35; `doctor_dormant_gates` + `suite_duration_budget` 37; `foundation` + `foundation_gate_sharded` 43 | **held** | 35; 21+16=37; 5+38=43, all `OK`. |
| #1179 | Budget on this tree: **95,298** code lines, **10,482** test methods | **false** | At its head `ab775f2d`: **95,671 / 10,511**. The claimed pair is 373 lines / 29 methods below the tree it names (and 29 / 5 below even its base `ada10e57`). |
| **#1178** `ada10e57` | "Final head: `936f13bcbddca5476151f6d364f2836f21d187ea`" | **false** | Head merged is `bcfce979e318` (second parent of `ada10e57`); `headRefOid` also `bcfce979`. `936f13bc` is an earlier commit ("test(classic): count the fixture's comment mention of the dispatcher") inside the branch's merged history, not its head. |
| #1178 | One construction-time `settingsTarget` for every entry point; no opener writes it | **held** | `SettingsPanel.qml:31` initial property; `main.cpp:7863` `initial.insert("settingsTarget", …)`; `main.cpp:7478-7485` comment; `setProperty("settingsTarget"` absent from `prototype/`. `test_c100_settings_target_binding` 18/18. |
| #1178 | `test_classic_settings_target_entrypoints`: "4 passed (2 compiled, 2 source)" | **false** | `Ran 2 tests … OK (skipped=1)`: the compiled class is a single skipped `setUpClass` item ("no configured build directory"), and only the 2 source tests execute. No compiled test passes on this host. |
| #1178 | `test_classic_lazy_host_panels` 9 passed | **false** | `Ran 6 tests … FAILED (errors=1)`: `setUpClass` raises `measured artifact missing: … canopy-classic-spike(.exe)`. The file defines 9 test methods; its 3 compiled ones collapse into that one `setUpClass` error, and no compiled test runs. |
| #1178 | `test_classic_host_self_test_rows` 3 passed | **false** | `Ran 0 tests … OK (skipped=1)` — class-level skip for the absent build directory. |
| #1178 | Suite budget **95,102 / 95,884 lines**, **10,450 / 10,630 methods** | **false** | At its head `bcfce979`: **95,642 / 10,506**. `no violations` survives. |
| #1178 | Corrected comment at `prototype/classic/main.cpp:1603-1610` | **drifted** | The replacement sentence is at `main.cpp:1615-1618` (1603-1610 is `}`/`public slots:`/`activate()`); the old sentence is gone. |
| #1178 | Other per-module counts (binding 18, publish 36, launcher_argv 29, cli_argument 16+1 skip, reachability 29+2 skip, dock_intent_wiring 36, native_display 13, pin_audit_live 16, a11y 15, status_a11y 14, five_icon 8) | **held** | All reproduce exactly. `pin_audit.py check` → 48/48 match. |
| **#1160** `3755eb49` | `run_qt_tests.sh` "ran **2 of 2** registered tests before" | **false** | At its base `abb33f3d`, `prototype/classic/CMakeLists.txt` already registers **3** tests — `canopy_single_instance_guard:75`, `canopy-safe-uri-open-test:96`, `canopy-file-manager-backend-test:115`. The script ran 2 of 3. At the tip it is **4 registered / 3 run**: `canopy-file-manager-backend-test` (`CMakeLists.txt:121`) is still registered and still executed by nothing (`grep -rn canopy-file-manager-backend-test tools/ci .github/workflows` → empty; `run_qt_tests.sh:242-243` names only the other three). |
| #1160 | `test_refusal_truth_audit` 21 checks; the 22 per-module counts in its table | **held** | 21, and every module reproduces (13, 14, 10, 34, 18, 36, 29, 37, 74+3 skip, 60, 36, 42, 16, 9, 19+1 skip, 9, 8, 8, 29+2 skip, 6, 7). `test_c100_settings_target_binding` is 18 now, 17 then — later #1178 added one. |
| #1160 | Files/launcher sentences derived from the checked cause; `Files could not be launched` removed; handler sentence reworded | **held** | `DockRefusalText.cpp/.h`, `CMakeLists.txt:69-70,131-138`; `grep "Files could not be launched"` empty; `PreviewWindow.qml:92,181-182`; `native_file_open.py:79` and `file_browse_feedback.py:73` both read "could not be found on this system."; `main.cpp` only delegates to `launchRefusalSentence`/`activationRefusal`. |
| #1160 | Compiled truth table (`DockRefusalTextTest.cpp`, 64 combinations, "332 checks, 0 failures" via a QString shim) | **NOT_RUN** | No Qt toolchain on this host; the shim build was not reproduced. File and its 13 slots exist. |
| **#1177** `abb33f3d` | "the merged-vs-pre-#1164 `frame.first` delta (5/8, **sign flips with order**) is reported as unresolved" | **false** | Re-derived from its own `raw/campA.json` / `raw/campA2.json` (paired by cycle): merged−pre = **−96.0 ms, 5/8** and **−96.5 ms, 5/8**. Same sign in both orders; the second campaign puts merged first (the disadvantaged slot) and merged still wins. Nothing flips. |
| #1177 | Table cell: campaign 2 `frame.first` "**+96.5 ms, 5/8**" under the row label "merged − pre-#1164" | **false** | `campA2.json` medians: merged 1056.0, pre1164 1302.0 → merged is **96.5 ms faster**; the printed `+96.5` is the pre−merged direction under a merged−pre label. |
| #1177 | Quick Controls first open 49.0 → 118.0 (**+80.0, 8/8**); Settings 8.0 → 67.5 (**+62.5, 8/8**); reopens +4.5 (4/8), +1.5 (5/8); construction 50.0+66.0=116.0 vs 95.5 hidden | **held** | Recomputed from `raw/probeQC2.json`, `raw/probeST2.json`: 49.0/118.0/+80.0 8/8; 62.5/68.0/+4.5 4/8; 8.0/67.5/+62.5 8/8; 0.0/1.5/+1.5 5/8. |
| #1177 | Merged startup table (engine.load 837.5/1015.0/2656.5; panel leg 6.0/113.5/256.0; frame 1004.0/1333.0/3320.5; pre_main 144.2/195.8/169.9) and "−105 ms, 8/8, both orderings" | **held** | Every median recomputes exactly from `campA`/`campA2`; paired leg −105.0 (0/8 positive) in both campaigns. "No panel mark before the loop in 16/16 merged runs" also holds (0 of 16 merged runs carry `quick_controls_created`/`settings_created`; 8/8 in each eager arm). |
| **#1176** `b182da01` | `tests.test_worktree_reclaim` 33 tests, OK | **held** | `Ran 33 tests in 173.938s … OK`. |
| #1176 | Suite budget **95,114** code lines, **10,455** test methods | **false** | At its head `222554cf`: **95,302 / 10,480** (base `27e37277`: 95,081 / 10,452 — the claim matches neither). |
| #1176 | "Measured 2026-12-06T15:53Z … `git worktree list \| wc -l` gives **615**" | **drifted** | Re-measured at the tip: **641** (`641` porcelain lines too). Dated measurement, 26 arrivals since; the arithmetic around it is sound: 1448−852=596 kept, 596+2=598 at the end, +16=614, +1 own = 615. |
| #1176 | "852 is removals performed, not a registry delta; from the owner's pre-tool 1443 the registry fell **829**" | **held** | `docs/evidence/worktree-registry-20261206.md:21-44` carries 1443/1448/852/596/598 and the same −829 derivation. Consistent with the established correction to #1170. |
| **#1175** `606dcc54` | C++ table: 8 labels, **35** ids (**34** distinct, Evolution shared) | **held** | `SystemAppLauncher.cpp:21-99`: 7+4+3+2+5+5+6+3 = 35, `org.gnome.Evolution.desktop` twice. |
| #1175 | `DEFAULT_OWNER_TILES` 33 entries; `APP_CLASSES` 51 tokens over 8 rows; the 9 previously missing ids | **held** | 33 / 51 / the exact 9 ids (the 10th absent id is `org.gnome.Evolution.desktop`, intentionally ambiguous). Base had 24 entries. |
| #1175 | `APP_EXECUTABLES`: "29 tokens over 8 rows → **39** tokens over 8 rows" | **false** | Measured at the tip: **36** tokens (12+4+3+2+4+4+4+3) over 8 rows, `x11_client_list.py:173`. The C++ mirror the "before" column describes is still at 29. |
| #1175 | "The dock launches Elisa on the guest … the shell cannot attribute that window: the tile never lights, `refused:no_window`" + "The attribution defect is fixed at the source of truth" | **false** | Guest attribution is C++: `main.cpp:1137` ("the tree has no Python runtime in the shell"), and the shell's own tables are `main.cpp:2032` `kExecutableTokens[]` / `:2052` `kClassTokens[]`. Neither contains `elisa`, `org.kde.elisa`, `gwenview`, `org.kde.gwenview` — and #1175 says it did not touch `main.cpp`. The Python modules it changed have **no production importer** outside `canopy_features` itself (`grep -rn "active_window_mapping\|x11_client_list" --include=*.py` returns only tests and the modules). Carried from #1167; not re-litigated here, just cited. |
| #1175 | `test_no_mirror_contains_a_desktop_id_string_literal` "makes the drift structurally impossible" | **false** | True only for the five Python modules the test walks. The compiled mirror still restates the table and has already drifted from the Python derivation it claims to mirror — `main.cpp:2029` "Mirrors … APP_EXECUTABLES" is missing **7** executable tokens (`chromium_chromium`, `elisa`, `firefox_firefox`, `gwenview`, `navigator`, `rhythmbox3`, `thunderbird_thunderbird`) and the class table is missing **20** of 49. |
| #1175 | Parity module 25 tests, OK; all 25 listed module counts | **held** | `Ran 25 … OK`; every count in its table reproduces (13, 27, 8, 7, 74+3, 19, 60, 42, 36, 16, 22, 8, 6, 15, 16, 52, 34, 10+2, 52, 12, 7, 10, 25, 15, 15). |
| **#1173** `20c31dec` | "Current head: `f808777b6c4f518da6a8dda9384094b316c0980d`" | **false** | Merged head is `83f5a373cd3f` (second parent of `20c31dec`; `headRefOid` also `83f5a373`). |
| #1173 | 50 superseded drafts closed (not merged), with a read-back | **held** | All 50 listed numbers answer `state=closed, merged=false` via `gh api …/pulls/<n>`; e.g. #210 closed 14:46:34Z, #216 14:47:10Z, #247 14:51:57Z — matching its read-back table. Spot-checked proofs hold: `notification_badges.py` 136 lines with `BadgeError` at :22; `launcher_keyboard_navigation.py` 177 lines with `Grid` at :35. |
| #1173 | Section A: 47 drafts, branch `main.cpp` 113–4242, 5,767–9,896 lines lost, trunk 10009 | **held** | 47 rows parsed; min 113 / max 4242; losses 5767–9896; all trunk column values 10009 (which was true at that pin). |
| #1173 | "Trunk's copy is 10009 lines" (read today) | **drifted** | `prototype/classic/main.cpp` is **10,119** at the tip (10,009 was correct at `b182da01`/`20c31dec`). |
| **#1172** `f1bc61d7` | The wave is 24 merges (`git log --first-parent 862ca6e5..2793fc7f`) | **held** | `git rev-list --count --first-parent 862ca6e5..2793fc7f` → 24. |
| #1172 | Tree size at `2793fc7f`: **591** modules, **95,026** lines, **10,445** methods; 858/185 slack | **held** | Re-measured at that commit: 591 / 95,026 / 10,445 exactly. 95,884−95,026=858; 10,630−10,445=185. |
| #1172 | Row #1157: "`cargo test --locked`: lib 60, main 3, cli_contract 14, probe_contract 46, status_contract 35, volume_contract 13 — all ok" | **false** | The six counts are right — reproduced in `rust/canopy-status` (60/3/14/46/35/13, 0 failed). But `cargo test --locked` in `rust/` cannot produce them: `rust/Cargo.toml` members are contracts/core/evidence only, and `canopy-status` is its own workspace root (`rust/canopy-status/Cargo.toml`), so that command runs **0** of those tests. The cited command is wrong for the cited numbers. |
| #1172 | "`tests.test_worktree_reclaim` … of the 30 it collects, 12 pass, 2 fail and 16 error" | **drifted** | True at its pin; #1176 fixed it three merges later. Today: `Ran 33 … OK`. |
| #1172 | "no Qt 6 toolchain (`g++` present, `qmake6` absent)" | **held** | `qmake6` absent, `g++` present on this host. |
| **#1171** `f9bb4085` | 7 workflow files, 64 steps reviewed, 10 findings, **49** steps sound | **held** | 7 files in `.github/workflows`; per-file sound/total (5/5, 4/5, 8/8, 2/3, 21/31, 3/5, 6/7) sums to **49/64**. |
| #1171 | Patch: **13 hunks in 5 files (+97/−28)**, applies to `dbae33e4` | **held** | `grep -c '^@@'` = 13; 5 `diff --git`; `git apply --numstat` = 97/28; `git apply --check` against a `dbae33e4` `.github` export → clean. |
| #1171 | `.github/` byte-identical to `dbae33e4` | **held** | `git diff dbae33e4 HEAD -- .github` empty at the tip. |

Tally: **17 false, 4 drifted, 25 held, 1 NOT_RUN** across the ten merges (47 claims checked).

---

## 2. Corrections list

Each entry is the sentence to edit and the sentence that replaces it. Bodies are
merged and immutable, so these are ledger/doc corrections, not PR edits.

### #1181 — budget counts

**Wrong:** "`collect_suite_cost`: 595 modules, **95,710** code lines / **10,512** test methods against the 95,884 / 10,630 ceiling -> 0 violations."

**Replace with:** "`collect_suite_cost`: 595 modules, **95,745** code lines / **10,518** test methods against the 95,884 / 10,630 ceiling -> 0 violations (re-measured at `88ef6674`, whose tree is `e09b3482`'s tree)."

### #1181 — the lander patch

**Wrong:** "Verified with `bash -n` on the patched copy and `patch -p1 --dry-run` against the current `landN4.sh` (applies clean, 3 hunks)."

**Replace with:** "The patch carries **4** hunks (3 in `resolve_pin_conflict`, 1 in the caller), it declares two logical changes, and `landN4.sh` is not in this repository — the dry-run was performed outside the tree and is not reproducible here."

### #1179 — budget counts

**Wrong:** "`collect_suite_cost` on this tree: 95,298 code lines of a 95,884 ceiling, 10,482 test methods of a 10,630 ceiling, no violations."

**Replace with:** "`collect_suite_cost` on this tree: **95,671** code lines of a 95,884 ceiling, **10,511** test methods of a 10,630 ceiling, no violations (measured at `ab775f2d`)."

### #1178 — final head

**Wrong:** "Final head: `936f13bcbddca5476151f6d364f2836f21d187ea`"

**Replace with:** "Final head: `bcfce979e3189fdbe36daa84ba59781a153d8b64` (the second parent of `ada10e57`; `936f13bc` is an older commit inside the branch's history, not its head)."

### #1178 — entry-point tests

**Wrong:** "`tests.test_classic_settings_target_entrypoints.py`: 4 passed (2 compiled, 2 source)."

**Replace with:** "`tests.test_classic_settings_target_entrypoints.py`: **2 source tests passed, 1 skipped class (2 compiled tests never collected, no configured build)** — printed as `Ran 2 tests … OK (skipped=1)`."

### #1178 — lazy panels and self-test rows

**Wrong:** "| `tests.test_classic_lazy_host_panels` | 9 passed |" and "| `tests.test_classic_host_self_test_rows` | 3 passed |"

**Replace with:** "| `tests.test_classic_lazy_host_panels` | **`Ran 6 tests … FAILED (errors=1)` — `setUpClass`: built `canopy-classic-spike(.exe)` not found; no compiled test runs** |" and "| `tests.test_classic_host_self_test_rows` | **`Ran 0 tests … OK (skipped=1)` — class skipped, no build directory** |"

### #1178 — budget counts

**Wrong:** "Suite budget (`collect_suite_cost`): **95,102 / 95,884 lines**, **10,450 / 10,630 methods**, no violations."

**Replace with:** "Suite budget (`collect_suite_cost`): **95,642 / 95,884 lines**, **10,506 / 10,630 methods**, no violations (measured at `bcfce979`)."

### #1178 — comment citation

**Wrong:** "`prototype/classic/main.cpp:1603-1610` | … "The published target is already on the panel…" | "The panel was constructed with the published target…""

**Replace with:** "`prototype/classic/main.cpp:1615-1618` | … | "The panel was constructed with the published target, so the action it shows is the page the host decided; opening the panel does not display that page — the action starts system Settings, which draws it in its own window.""

### #1160 — registered tests

**Wrong:** "`tools/ci/run_qt_tests.sh` now builds, staleness-checks and runs `canopy-dock-refusal-text-test` in `qt-evidence` (it ran 2 of 2 registered tests before; a compiled test that is never executed is not evidence)."

**Replace with:** "`tools/ci/run_qt_tests.sh` now builds, staleness-checks and runs `canopy-dock-refusal-text-test` in `qt-evidence`. It ran **2 of 3** registered tests before (`canopy-file-manager-backend-test`, `CMakeLists.txt:115`, was already registered and executed by nothing), and at the merge it runs **3 of 4**: `canopy-file-manager-backend-test` (`CMakeLists.txt:121`) is still registered and still never executed — so the sentence after the parenthesis is still false of this tree."

### #1177 — the frame.first conclusion

**Wrong:** "So `frame.first` differences below ~100 ms mean nothing here, and the merged-vs-pre-#1164 `frame.first` delta (5/8, sign flips with order) is reported as unresolved rather than as a win."

**Replace with:** "So `frame.first` differences below ~100 ms mean nothing here. The merged-vs-pre-#1164 `frame.first` delta does **not** flip sign with order: paired by cycle it is −96.0 ms (5/8) in campaign 1 and −96.5 ms (5/8) in campaign 2, i.e. the same direction twice, with the second campaign running merged in the disadvantaged first slot. It is still not quotable as a win at this sample size, but the sign-flip argument for that is wrong."

### #1177 — the campaign-2 table cell

**Wrong:** "| merged − pre-#1164 | `frame.first` | −96.0 ms, 5/8 | +96.5 ms, 5/8 |"

**Replace with:** "| merged − pre-#1164 | `frame.first` | −96.0 ms, 5/8 | −96.5 ms, 5/8 (the column is computed merged−pre in both campaigns; `campA2` medians are merged 1056.0, pre1164 1302.0) |"

### #1176 — budget counts

**Wrong:** "`collect_suite_cost` on this tree: 95,114 code lines and 10,455 test methods against ceilings 95,884 / 10,630."

**Replace with:** "`collect_suite_cost` on this tree: **95,302** code lines and **10,480** test methods against ceilings 95,884 / 10,630 (measured at `222554cf`; its base `27e37277` was 95,081 / 10,452)."

### #1176 — the registry census

**Wrong:** "Measured 2026-12-06T15:53Z on the primary worktree, `git worktree list | wc -l` gives 615 and `git worktree list --porcelain | grep -c '^worktree '` gives 615 (614 before this unit's own worktree)."

**Replace with:** "Measured 2026-12-06T15:53Z on the primary worktree, `git worktree list | wc -l` gave 615 and `git worktree list --porcelain | grep -c '^worktree '` gave 615 (614 before this unit's own worktree); re-measured at `88ef6674` the same commands give **641**, so the census is dated, not current."

### #1175 — executable tokens

**Wrong:** "| `x11_client_list.APP_EXECUTABLES` | 29 tokens over 8 rows | 39 tokens over 8 rows |"

**Replace with:** "| `x11_client_list.APP_EXECUTABLES` | 29 tokens over 8 rows | **36** tokens over 8 rows |"

### #1175 — the guest attribution claim (the load-bearing one)

**Wrong:** "The dock launches Elisa correctly on the guest (window `elisa.elisa`), and the shell then cannot attribute that window to the Music tile: the tile never lights and the outcome is `refused:no_window` for an application the person can see running. That is the owner's own standard failing — the click worked, the shell denied it happened."

**Replace with:** "The Python attribution mirror did not know 9 ids. It has no production consumer: the shell does not execute Python (`main.cpp:1137`) and attributes focus with its own tables (`main.cpp:2032`, `:2052`), which this PR did not touch and which still contain no `elisa`/`gwenview` entry. Whatever produced the guest's `refused:no_window` was not this module, and this change cannot alter it; it aligns five offline mirrors with the compiled table for their Python-side and test consumers."

### #1175 — "source of truth" / "structurally impossible"

**Wrong:** "The attribution defect is fixed at the source of truth, not by adding two ids by hand." and "…which is what makes the drift structurally impossible rather than merely fixed today."

**Replace with:** "The five Python mirrors are now derived instead of restated, so their drift from the compiled table is structurally impossible. The compiled mirror in `main.cpp` is **not** covered by that test and is already behind the derivation it claims to mirror (`main.cpp:2029`: 28 executable tokens vs the module's 36; class table 29 vs 49) — it is the one that runs on the guest and it is untouched."

### #1173 — head

**Wrong:** "Current head: f808777b6c4f518da6a8dda9384094b316c0980d"

**Replace with:** "Current head: `83f5a373cd3f8eb27c3de520e998aec734feca79` (the second parent of `20c31dec`; `f808777b` is stale)."

### #1173 — trunk line count

**Wrong:** "Trunk's copy is 10009 lines; the branch copies are 113 to 4242."

**Replace with:** "Trunk's copy was 10009 lines at this measurement (`b182da01`); the branch copies were 113 to 4242. `main.cpp` is 10,119 lines at `88ef6674`, so the 5,767–9,896 loss figures now understate by 110 lines."

### #1172 — the cargo command

**Wrong:** "| #1157 | … | `cargo test --locked`: lib 60, main 3, cli_contract 14, probe_contract 46, status_contract 35, volume_contract 13 — all ok. |"

**Replace with:** "| #1157 | … | `cd rust/canopy-status && cargo test --locked`: lib 60, main 3, cli_contract 14, probe_contract 46, status_contract 35, volume_contract 13 — all ok. (`cargo test --locked` at `rust/` does not build this crate: `canopy-status` is its own workspace root.) |"

### #1172 — the reclaim suite

**Wrong:** "`tests.test_worktree_reclaim`, landed with #1170, does not pass on this host: of the 30 it collects, 12 pass, 2 fail and 16 error with `KeyError`…"

**Replace with:** "`tests.test_worktree_reclaim`, landed with #1170, did not pass on this host at this pin: of the 30 it collected, 12 passed, 2 failed and 16 errored with `KeyError`. #1176 fixed the path spelling three merges later; at `88ef6674` the module is `Ran 33 tests … OK`."

---

## 3. What held, and why that is worth saying

Three of the ten are clean: **#1171** (every count and both patch claims reproduce, and the patch still applies), **#1173** (50 closures verified against the API, 47-row table reconciles, both spot-checked supersession proofs exist at the cited lines), and **#1172**'s measurements (24 merges, 591/95,026/10,445 exact at its pin, cargo counts exact once run in the right crate).

**#1160**'s behavioural work is real: the sentences are derived, `Files could not be launched` is gone, the two Python strings moved, and all 22 module counts print what it said. Its one false sentence is the audit's own principle turned against it — a registered compiled test (`canopy-file-manager-backend-test`) is still never executed.

**#1178**'s mechanism is real and correctly tested at the source level; what is false is the test evidence table (three modules reported from a build that does not exist on this host) and the head SHA.

**#1181**'s scope fix is real and its 28 tests pass; its two false claims are both documentary (budget counts, hunk count).

The two that matter for product truth are **#1175** and **#1177**:

- #1175 changed only modules with no runtime consumer, and left the compiled attribution table — the one the guest actually uses — untouched and already behind. A reader of that PR would believe the Elisa `refused:no_window` symptom was fixed. It was not.
- #1177's panel prices are solid and reproduce exactly from its own raw records; its `frame.first` conclusion is built on a sign flip that its own data does not contain, and one table cell has the wrong sign under its own row label.

---

## 4. Method, commands, and per-module counts

Tip verification: `git ls-remote origin refs/heads/integration/canopy-plasma6-20261127`
→ `88ef66740b5604b30f277cdbe76498461a236a4b`; private detached worktree at that
sha; `git status --short` empty; no merge, no lander, no VM, `.github/` and
`DockTile.qml` untouched, no product or pin file modified.

Tree identity per PR (so a head's numbers are the merge's numbers):

```
git diff --stat <merge> <headRefOid>   # empty for all ten
```

Suite cost (the tool the PRs cite, `tests/test_c100_suite_duration_budget.py:282`,
`collect_suite_cost(root)`) run over a `git archive <sha> tests` export of each
commit:

| commit | role | modules | code lines | test methods |
|---|---|---:|---:|---:|
| `27e37277` | #1176 base | 592 | 95,081 | 10,452 |
| `222554cf` | #1176 head | 593 | 95,302 | 10,480 |
| `3755eb49` | #1178 base | 594 | 95,566 | 10,501 |
| `bcfce979` | #1178 head | 595 | 95,642 | 10,506 |
| `ada10e57` | #1179 base | 595 | 95,642 | 10,506 |
| `ab775f2d` | #1179 head | 595 | 95,671 | 10,511 |
| `0f1827ca` | #1181 base | 595 | 95,671 | 10,511 |
| `e09b3482` | #1181 head (= tip tree) | 595 | 95,745 | 10,518 |
| `2793fc7f` | #1172 pin | 591 | 95,026 | 10,445 |

Test modules re-run at the tip (`python -m unittest tests.<module>`), printed
counts as each module printed them:

```
test_c100_pin_merge_resolve 28 OK
test_c100_pr_claim_check 58 OK
test_classic_settings_target_entrypoints 2 OK (skipped=1)
test_c100_settings_target_binding 18 OK
test_c100_settings_target_publish 36 OK
test_c100_launcher_argv 29 OK
test_classic_cli_argument_validation 16 OK (skipped=1)
test_classic_lazy_host_panels 6 FAILED (errors=1)
test_classic_settings_reachability 29 OK (skipped=2)
test_classic_host_self_test_rows 0 OK (skipped=1)
test_classic_dock_panel_a11y 15 OK
test_classic_status_a11y 14 OK
test_classic_five_icon_runtime_mode 8 OK
test_c100_dock_intent_wiring 36 OK
test_native_display_response 13 OK
test_c100_pin_audit_live 16 OK
test_refusal_truth_audit 21 OK
test_nd041_native_settings_controls_wiring 10 OK
test_c100_settings_launch_wiring 34 OK
test_c100_qml_tree_integrity 37 OK
test_c100_dock_activation_actions 74 OK (skipped=3)
test_c100_dock_focus_outcome 60 OK
test_c100_dock_intent_coverage 42 OK
test_c100_suite_duration_budget 16 OK
test_classic_error_feedback_consistency 9 OK
test_classic_file_manager_intent 19 OK (skipped=1)
test_classic_window_activation_host 9 OK
test_classic_shell_menus 8 OK
test_classic_files_file_manager_launch 8 OK
test_agent55_visual_defect_regression 6 OK
test_fake_gio_evidence_gate 7 OK
test_c100_pr_claim_gate_wired 35 OK
test_c100_doctor_dormant_gates 21 OK
test_foundation 5 OK
test_c100_foundation_gate_sharded 38 OK
test_worktree_reclaim 33 OK
test_c100_launch_allowlist_mirror_parity 25 OK
(+ the 18 other #1175 rows: 13, 27, 8, 7, 19, 16, 22, 8, 6, 15, 16, 52, 10+2, 52, 12, 10, 15 OK)
```

Measurements re-derived from committed raw records (not re-run, no Qt build
here): `docs/evidence/classic-startup-postmerge-20261206/raw/campA.json`,
`campA2.json`, `probeQC2.json`, `probeST2.json` — paired by cycle, medians and
sign counts recomputed. Rust: `cd rust && cargo test --locked` (contracts 24+3+18+5+19,
core 8+6+20+4+3, evidence 42+3+40, plus doc-tests) and
`cd rust/canopy-status && cargo test --locked` (60/3/14/46/35/13).

`python tools/qa/pin_audit.py check` → `6 pin kind(s), 48 pin(s): 48 match, 0 stale,
0 source-missing`.

Not reproduced, and not claimed: the Qt builds and `prototype/classic/tests/*`
binaries (no `qmake6` on this host), the #1160 QString-shim run (332 checks), and
any fresh startup/timing campaign (`NOT_RUN`; only the raw records above were
re-read).
