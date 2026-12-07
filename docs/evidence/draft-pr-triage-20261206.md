# Draft PR triage against `integration/canopy-plasma6-20261127`

Date: 2026-12-06. Queue read: the 241 open **draft** PRs. Trunk tip at the
first pass: `dbae33e4`; every number below is the second pass at `6b34b8d3`, which
added only the five doc commits of the old-PR triage and changed no
classification (the two passes agreed on ancestry, conflicts and added-file
presence for all 241).

Measured in a throwaway worktree at `C:/tmp/draft-pr-triage-wt`. No product
code, no `.github/`, no pin and no `DockTile.qml` was touched; no PR was
merged. This pass comments on every draft and closes only the ones whose
content is provably already at trunk.

The non-draft queue was triaged separately (`docs/evidence/old-pr-triage-20261206.md`);
this document reuses its method and does not revisit its 86 PRs.

## Method

One fetch, then local remote-tracking refs  -  no per-PR fetch:

```
git fetch origin '+refs/heads/*:refs/remotes/origin/*' --prune
git merge-base --is-ancestor origin/<branch> <trunk>          # contained?
git rev-list --count <trunk> ^origin/<branch>                 # commits it lacks
git rev-list --count origin/<branch> ^<trunk>                 # commits unique to it
git merge-tree --write-tree --name-only <trunk> origin/<branch>
git diff --name-status --diff-filter=A <merge-base> origin/<branch>
git cat-file -e <trunk>:<path>                                # does each added file exist?
```

`gh pr list --state open --draft --limit 500` was read once; the queue was
measured by a script that writes one JSON record per PR, and all blob reads
were batched through `git cat-file --batch` / `--batch-check` rather than one
process per PR.

Two parsing facts that matter for anyone repeating this:

* `merge-tree --write-tree --name-only` prints the tree OID **followed by the
  conflicted paths**, then a blank line, then the auto-merge/CONFLICT message
  block. Counting lines in the *message* block roughly doubles the conflict
  count; the paths are the lines after the tree OID, and one `CONFLICT (` line
  per path is the cross-check used here.
* `headRefOid` drift was checked against every branch tip: 0 of 241 heads
  moved between the measurement and the comments.

### The supersession test used here

A draft could only be closed when all four of these held, each mechanically
checkable:

1. every path it changes is a path it *adds* (so the PR is only new files);
2. every one of those paths exists at trunk;
3. every `class`/`def` the branch defines also exists in trunk's copy of the
   file, and trunk's file is at least as long;
4. at least 90% of the branch's non-blank lines appear verbatim in trunk's
   copy, or the blob is byte-identical.

That is the same standard the non-draft triage used (name the trunk file and
line that does the work), made reproducible for a 241-row table. It is
deliberately conservative: 46 more drafts (group B below) carry a module at a
path trunk also has, but trunk's copy diverged enough that the test cannot
prove supersession, so they stay open.

## Summary

| Class | Count | Action |
|---|---:|---|
| Contained (head is an ancestor of trunk, or an empty diff) | 0 | nothing to close |
| Superseded (trunk carries the same files from another commit) | 50 | closed, with proof |
| Unique but stale | 191 | commented, **not** closed |

The contained class is empty, and that is a finding rather than an omission:
of the 241 draft heads, none is an ancestor of trunk (`merge-base
--is-ancestor` fails for all 241), none has zero commits unique to it
(`rev-list --count <branch> ^<trunk>` is 0 for none), and `git diff <trunk>
<head>` is empty for none. These drafts never entered a merge train; they are
the branches that were abandoned, not branches that landed.

Trunk advanced by six commits while this document was being written
(`2793fc7f`). The drafts that stay open were re-checked at that tip and none
is an ancestor of it either, so no draft became closable in the meantime.

## Closed: superseded (50)

Each was read back after closing (`gh pr view <n> --json state,closedAt`);
the read-back is in the last section. Nothing was merged and every branch and
commit is untouched.

| PR | head | behind | conflicts | trunk file:line | symbol | trunk lines / branch lines | branch lines present in trunk |
|---:|---|---:|---:|---|---|---:|---:|
| #210 | `e2c91a37` | 2730 | 2 | `canopy_features/launcher/launcher_keyboard_navigation.py:35` | `Grid` | 177 / 154 | 100% |
| #211 | `63fc090f` | 2730 | 2 | `canopy_features/dock/dock_running_indicators.py:19` | `AppStarted` | 189 / 127 | 93% |
| #212 | `4b3cf6f7` | 2730 | 2 | `canopy_features/dock/dock_pinned_items.py:17` | `PinnedItems` | 126 / 111 | 100% |
| #213 | `77f0a1de` | 2730 | 1 | `canopy_features/launcher/app_categories.py:37` | `CategoryError` | 302 / 215 | 99% |
| #214 | `835d3f28` | 2730 | 2 | `canopy_features/launcher/launcher_favorites.py:52` | `FavoritesError` | 279 / 168 | 98% |
| #216 | `5d118aee` | 2730 | 0 | `canopy_features/dock/notification_badges.py:22` | `BadgeError` | 136 / 136 | 100% (byte-identical) |
| #217 | `304a1025` | 2730 | 2 | `canopy_features/dock/display_geometry_contract.py:41` | `round_half_up` | 151 / 141 | 95% |
| #218 | `52b8eedb` | 2730 | 1 | `canopy_features/apps/file_manager_intent.py:42` | `IntentRejected` | 151 / 144 | 99% |
| #219 | `2d7e9f04` | 2730 | 2 | `canopy_features/apps/working_directory_policy.py:36` | `WorkingDirectoryPolicyError` | 176 / 146 | 98% |
| #220 | `70060b77` | 2730 | 2 | `canopy_features/apps/environment_allowlist.py:81` | `EnvironmentAllowlistError` | 164 / 141 | 99% |
| #221 | `e00017b8` | 2730 | 2 | `canopy_features/windows/focus_intents.py:38` | `FocusIntentError` | 235 / 213 | 99% |
| #222 | `6e06830a` | 2730 | 2 | `canopy_features/windows/window_state_capabilities.py:57` | `WindowStateAction` | 456 / 237 | 98% |
| #223 | `822d253f` | 2730 | 1 | `canopy_features/windows/workspace_inventory.py:41` | `WorkspaceInventoryError` | 264 / 209 | 97% |
| #224 | `2b5bf056` | 2730 | 1 | `canopy_features/windows/switcher_state.py:28` | `SwitcherError` | 249 / 206 | 98% |
| #225 | `1a9bae33` | 2730 | 2 | `canopy_features/mint/qt_plugin_discovery.py:34` | `normalize_plugin_name` | 228 / 205 | 97% |
| #226 | `9219e2ad` | 2730 | 1 | `canopy_features/installer/uninstall_integrity.py:59` | `UninstallIntegrityError` | 430 / 221 | 94% |
| #227 | `289255b8` | 2730 | 1 | `canopy_features/reliability/theme_transition_rollback.py:49` | `Snapshot` | 183 / 148 | 99% |
| #228 | `d9ef1b14` | 2730 | 1 | `canopy_features/reliability/lock_session_events.py:46` | `LockSessionEventError` | 205 / 175 | 98% |
| #229 | `76c203b3` | 2730 | 1 | `canopy_features/security/path_jail_checks.py:20` | `PathJailError` | 165 / 92 | 93% |
| #230 | `ddf37802` | 2730 | 2 | `canopy_features/security/untrusted_uri_schemes.py:31` | `UntrustedUriError` | 94 / 82 | 97% |
| #231 | `aa9d6857` | 2730 | 2 | `canopy_features/security/log_size_caps.py:15` | `LogSizeCapError` | 119 / 114 | 99% |
| #232 | `ac42aa3f` | 2730 | 2 | `canopy_features/security/pack_manifest_metadata.py:116` | `SafePackMetadata` | 243 / 190 | 99% |
| #233 | `a1de22bf` | 2730 | 2 | `canopy_features/performance/memory_delta.py:20` | `SampleError` | 101 / 100 | 94% |
| #234 | `7aab23f7` | 2730 | 0 | `canopy_features/performance/frame_pacing.py:20` | `FramePacingError` | 108 / 108 | 100% (byte-identical) |
| #235 | `034255ca` | 2730 | 1 | `canopy_features/accessibility/reduced_motion_contract.py:41` | `MotionContractError` | 234 / 229 | 99% |
| #236 | `0e88b313` | 2730 | 2 | `canopy_features/accessibility/screen_reader_metadata.py:70` | `Issue` | 167 / 108 | 93% |
| #237 | `6a3a257b` | 2730 | 1 | `canopy_features/accessibility/contrast_audit.py:39` | `Color` | 303 / 253 | 98% |
| #238 | `fd543702` | 2730 | 1 | `canopy_features/accessibility/text_scale_bounds.py:31` | `Layout` | 190 / 159 | 99% |
| #239 | `ffdd5a5f` | 2730 | 1 | `canopy_features/accessibility/shortcut_conflict_check.py:48` | `ShortcutConflictError` | 207 / 182 | 99% |
| #240 | `c45f4e54` | 2730 | 1 | `canopy_features/launcher/desktop_entry_parser.py:78` | `DesktopEntryError` | 267 / 214 | 99% |
| #241 | `69554fca` | 2730 | 1 | `canopy_features/launcher/desktop_entry_tryexec.py:59` | `is_tryexec_available` | 134 / 70 | 98% |
| #242 | `93f09f2d` | 2730 | 1 | `canopy_features/launcher/app_search_casefold.py:27` | `AppSearchError` | 137 / 98 | 99% |
| #243 | `3fab8266` | 2730 | 1 | `canopy_features/launcher/app_search_ranking.py:44` | `RankedMatch` | 161 / 121 | 92% |
| #245 | `f1ab4cd8` | 2730 | 2 | `canopy_features/dock/keyboard_navigation.py:21` | `DockFocusError` | 178 / 175 | 100% |
| #246 | `bf5773e2` | 2730 | 1 | `canopy_features/apps/desktop_actions.py:65` | `DesktopAction` | 216 / 168 | 99% |
| #247 | `0aa1665d` | 2730 | 0 | `canopy_features/windows/wayland_portal_capabilities.py:37` | `PortalCapabilityError` | 160 / 160 | 100% (byte-identical) |
| #248 | `9f4ca4e3` | 2730 | 1 | `canopy_features/apps/launch_argv.py:32` | `LaunchArgvError` | 112 / 102 | 98% |
| #249 | `e9cacab8` | 2730 | 1 | `canopy_features/windows/window_close_intents.py:45` | `CloseRequestError` | 235 / 218 | 99% |
| #250 | `518591e3` | 2730 | 1 | `canopy_features/mint/dependency_probe.py:16` | `DependencyProbeError` | 140 / 127 | 99% |
| #251 | `5266dd33` | 2730 | 1 | `canopy_features/mint/vbox_guest_readiness.py:36` | `EvidenceError` | 237 / 219 | 99% |
| #254 | `59069c17` | 2730 | 1 | `canopy_features/installer/xdg_user_paths.py:17` | `UnsafeXdgPath` | 187 / 130 | 96% |
| #257 | `f7615494` | 2730 | 1 | `canopy_features/mint/guest_acceptance_summary.py:66` | `SummaryError` | 181 / 169 | 99% |
| #258 | `5dfdee33` | 2730 | 1 | `canopy_features/installer/preview_install_plan.py:26` | `PlanError` | 301 / 280 | 99% |
| #261 | `20e5b401` | 2730 | 2 | `canopy_features/installer/mint_dependency_contract.py:33` | `Finding` | 141 / 130 | 99% |
| #263 | `207cf39d` | 2730 | 2 | `canopy_features/reliability/event_delivery_loss.py:31` | `DeliveryError` | 222 / 204 | 99% |
| #264 | `7521f167` | 2730 | 2 | `canopy_features/installer/session_entry_validation.py:56` | `SessionEntryError` | 274 / 218 | 96% |
| #265 | `48904ee5` | 2730 | 1 | `canopy_features/reliability/startup_checkpoints.py:38` | `CheckpointError` | 301 / 252 | 98% |
| #266 | `4a2604ca` | 2730 | 2 | `canopy_features/reliability/screen_topology_change.py:51` | `TopologyError` | 325 / 282 | 95% |
| #267 | `d9a83246` | 2730 | 1 | `canopy_features/security/symlink_component_defense.py:27` | `UnsafePathError` | 125 / 121 | 99% |
| #268 | `86cde422` | 2730 | 1 | `canopy_features/security/privilege_boundary.py:79` | `Decision` | 177 / 139 | 98% |

## Decision list: the 191 drafts that stay open

Grouped by what reviving one would cost. Every row was commented with its own
numbers; none was closed.

### A. The `main.cpp` trap (47)

These rewrite `prototype/classic/main.cpp`. Trunk's copy is 10009 lines; the
branch copies are 113 to 4242. A conflict resolved toward the branch deletes
every line trunk added after that branch point, so "take theirs" is not a
rebase, it is a revert. None of them can be revived by merging the branch
version of that file; each would have to be re-expressed as a small patch
against trunk's copy.

| PR | branch `main.cpp` | trunk `main.cpp` | lines lost by "take theirs" | behind | conflicts |
|---:|---:|---:|---:|---:|---:|
| #52 | 113 | 10009 | 9896 | 2772 | 36 |
| #53 | 129 | 10009 | 9880 | 2772 | 38 |
| #54 | 129 | 10009 | 9880 | 2772 | 38 |
| #55 | 129 | 10009 | 9880 | 2772 | 38 |
| #56 | 129 | 10009 | 9880 | 2772 | 38 |
| #57 | 129 | 10009 | 9880 | 2772 | 38 |
| #58 | 129 | 10009 | 9880 | 2772 | 38 |
| #59 | 129 | 10009 | 9880 | 2772 | 38 |
| #60 | 158 | 10009 | 9851 | 2772 | 40 |
| #61 | 158 | 10009 | 9851 | 2772 | 46 |
| #62 | 158 | 10009 | 9851 | 2772 | 46 |
| #63 | 158 | 10009 | 9851 | 2772 | 46 |
| #69 | 180 | 10009 | 9829 | 2772 | 42 |
| #70 | 187 | 10009 | 9822 | 2772 | 42 |
| #64 | 189 | 10009 | 9820 | 2772 | 46 |
| #65 | 217 | 10009 | 9792 | 2772 | 46 |
| #66 | 217 | 10009 | 9792 | 2772 | 46 |
| #67 | 237 | 10009 | 9772 | 2772 | 46 |
| #71 | 251 | 10009 | 9758 | 2772 | 50 |
| #72 | 257 | 10009 | 9752 | 2772 | 52 |
| #73 | 257 | 10009 | 9752 | 2772 | 52 |
| #68 | 280 | 10009 | 9729 | 2772 | 46 |
| #74 | 378 | 10009 | 9631 | 2772 | 54 |
| #75 | 378 | 10009 | 9631 | 2772 | 54 |
| #77 | 420 | 10009 | 9589 | 2772 | 56 |
| #78 | 472 | 10009 | 9537 | 2772 | 56 |
| #76 | 517 | 10009 | 9492 | 2772 | 54 |
| #79 | 563 | 10009 | 9446 | 2772 | 58 |
| #80 | 579 | 10009 | 9430 | 2772 | 54 |
| #81 | 634 | 10009 | 9375 | 2772 | 52 |
| #83 | 675 | 10009 | 9334 | 2772 | 54 |
| #84 | 675 | 10009 | 9334 | 2772 | 62 |
| #100 | 675 | 10009 | 9334 | 2762 | 38 |
| #109 | 689 | 10009 | 9320 | 2762 | 38 |
| #119 | 707 | 10009 | 9302 | 2762 | 40 |
| #102 | 722 | 10009 | 9287 | 2762 | 44 |
| #120 | 793 | 10009 | 9216 | 2762 | 42 |
| #123 | 903 | 10009 | 9106 | 2762 | 46 |
| #124 | 1009 | 10009 | 9000 | 2762 | 54 |
| #390 | 1193 | 10009 | 8816 | 2730 | 40 |
| #151 | 1214 | 10009 | 8795 | 2730 | 39 |
| #572 | 1214 | 10009 | 8795 | 2730 | 38 |
| #574 | 1214 | 10009 | 8795 | 2730 | 36 |
| #665 | 3621 | 10009 | 6388 | 1986 | 5 |
| #673 | 3636 | 10009 | 6373 | 1914 | 5 |
| #730 | 3829 | 10009 | 6180 | 1874 | 6 |
| #278 | 4242 | 10009 | 5767 | 1874 | 49 |

### B. A module already at trunk, content diverged (46)

Each adds one module (`canopy_features/...`, `canopy_core/...`) and its test;
both paths exist at trunk, but trunk's copy has moved far enough (renamed symbols, extra guards,
different structure) that the mechanical supersession test above cannot run.
These are the cheapest to adjudicate: a reviewer who opens both files can
usually close them, and if the branch's version is better there is nothing to
rebase  -  the file is already at trunk.

| PR | behind | conflicts | changed | adds | absent at trunk | title |
|---:|---:|---:|---:|---:|---:|---|
| #152 | 2748 | 2 | 2 | 2 | 0 | DRAFT: Implement bounded shared shell event queue |
| #160 | 2730 | 2 | 2 | 2 | 0 | DRAFT: launcher: apply Hidden, NoDisplay and OnlyShowIn/NotSh... |
| #161 | 2730 | 2 | 2 | 2 | 0 | DRAFT: launcher: parse Desktop Entry Exec field codes into sa... |
| #162 | 2730 | 2 | 2 | 2 | 0 | DRAFT: launcher: resolve freedesktop icon theme names without... |
| #163 | 2730 | 2 | 2 | 2 | 0 | DRAFT: dock: validate/revert interrupted pin reordering trans... |
| #164 | 2730 | 2 | 2 | 2 | 0 | DRAFT: dock: represent optional user-controlled dock visibili... |
| #165 | 2730 | 2 | 2 | 2 | 0 | DRAFT: dock: map focused window IDs to trusted dock tiles |
| #166 | 2730 | 2 | 2 | 2 | 0 | DRAFT: apps: prepare explicit terminal app intents without im... |
| #167 | 2730 | 2 | 2 | 2 | 0 | DRAFT: apps: validate portal-backed opening requests for URI ... |
| #168 | 2730 | 2 | 2 | 2 | 0 | DRAFT: apps: classify actionable process-launch errors withou... |
| #169 | 2730 | 2 | 2 | 2 | 0 | DRAFT: apps: represent application process lifecycle as bound... |
| #170 | 2730 | 2 | 2 | 2 | 0 | DRAFT: apps: probe executability and session capabilities rea... |
| #171 | 2730 | 2 | 2 | 2 | 0 | DRAFT: windows: detect X11/Wayland runtime capabilities witho... |
| #172 | 2730 | 2 | 2 | 2 | 0 | DRAFT: windows: normalize read-only X11 window inventory inpu... |
| #173 | 2730 | 2 | 2 | 2 | 0 | DRAFT: windows: describe Wayland portal capabilities without ... |
| #174 | 2730 | 2 | 2 | 2 | 0 | DRAFT: windows: bound and sanitize labels derived from extern... |
| #175 | 2730 | 2 | 2 | 2 | 0 | DRAFT: windows: map trusted window role types for dock groupi... |
| #178 | 2730 | 2 | 2 | 2 | 0 | DRAFT: mint: report required Qt packages without attempting i... |
| #179 | 2730 | 2 | 2 | 2 | 0 | DRAFT: mint: normalize existing VirtualBox guest preflight ev... |
| #183 | 2730 | 2 | 2 | 2 | 0 | DRAFT: installer: stage escaped desktop launch entries with o... |
| #184 | 2730 | 2 | 2 | 2 | 0 | DRAFT: installer: validate user-level XDG target paths withou... |
| #185 | 2730 | 2 | 2 | 2 | 0 | DRAFT: installer: reconcile reversals of partially installed ... |
| #186 | 2730 | 2 | 2 | 2 | 0 | DRAFT: installer: verify old/new installation ownership befor... |
| #187 | 2730 | 2 | 2 | 2 | 0 | DRAFT: installer: model opt-in-only session autostart registr... |
| #188 | 2730 | 2 | 2 | 2 | 0 | DRAFT: reliability: implement bounded application relaunch ba... |
| #189 | 2730 | 2 | 2 | 2 | 0 | DRAFT: reliability: recover focus selection when the current ... |
| #190 | 2730 | 2 | 2 | 2 | 0 | DRAFT: reliability: validate versioned config backup and safe... |
| #191 | 2730 | 2 | 2 | 2 | 0 | DRAFT: reliability: record bounded, redacted and structured s... |
| #192 | 2730 | 2 | 2 | 2 | 0 | DRAFT: reliability: validate lock and takeover policy for she... |
| #193 | 2730 | 2 | 2 | 2 | 0 | DRAFT: reliability: model display connect/disconnect recovery... |
| #194 | 2730 | 2 | 2 | 2 | 0 | DRAFT: security: reject unsafe executable field expansion and... |
| #195 | 2730 | 2 | 2 | 2 | 0 | DRAFT: security: redact secrets in environment diagnostics an... |
| #196 | 2730 | 2 | 2 | 2 | 0 | DRAFT: security: validate versioned, bounded trusted shell IP... |
| #197 | 2730 | 2 | 2 | 2 | 0 | DRAFT: security: define non-executing integrity contracts for... |
| #198 | 2730 | 2 | 2 | 2 | 0 | DRAFT: performance: calculate idle CPU percentages using mono... |
| #199 | 2730 | 2 | 2 | 2 | 0 | DRAFT: performance: analyze bounded event queue latency evide... |
| #200 | 2730 | 2 | 2 | 2 | 0 | DRAFT: performance: parse Linux /proc PSS evidence without es... |
| #201 | 2730 | 2 | 2 | 2 | 0 | DRAFT: performance: enforce image size/dimension limits befor... |
| #202 | 2730 | 2 | 2 | 2 | 0 | DRAFT: performance: encode policy for optional effects with h... |
| #203 | 2730 | 2 | 2 | 2 | 0 | DRAFT: performance: validate resource-profile feature overrid... |
| #204 | 2730 | 2 | 2 | 2 | 0 | DRAFT: accessibility: verify deterministic focus navigation f... |
| #205 | 2730 | 2 | 2 | 2 | 0 | DRAFT: performance: summarize actual cold/warm startup runs w... |
| #206 | 2730 | 2 | 2 | 2 | 0 | DRAFT: accessibility: define screen-independent keyboard acti... |
| #207 | 2730 | 2 | 2 | 2 | 0 | DRAFT: accessibility: validate accessible high-contrast token... |
| #215 | 2730 | 2 | 2 | 2 | 0 | DRAFT: recover c100-dock-window-grouping-r2  -  dock: group mul... |
| #256 | 2730 | 2 | 2 | 2 | 0 | DRAFT: recover c100-mint-screenshot-capture-manifest-r2  -  min... |

### C. Unique content that still merges cleanly (21)

Zero conflicts against today's trunk. Reviving one is a rebase, a test run and
a refreshed claim  -  the cheapest class in the queue, but none of them is
superseded, so none was closed.

| PR | behind | conflicts | changed | adds | absent at trunk | title |
|---:|---:|---:|---:|---:|---:|---|
| #133 | 2748 | 0 | 1 | 1 | 1 | docs: establish Canopy coordination and release evidence ledg... |
| #134 | 2748 | 0 | 1 | 1 | 1 | docs: controlled Windows continuous-agent setup for Canopy |
| #153 | 2748 | 0 | 1 | 1 | 1 | DRAFT: Exercise trusted Shell Host failure and recovery paths |
| #154 | 2748 | 0 | 1 | 1 | 1 | DRAFT: Expand Shell Pack registry security negative controls |
| #155 | 2748 | 0 | 2 | 2 | 2 | DRAFT: Validate screenshot evidence provenance metadata offli... |
| #156 | 2737 | 0 | 2 | 2 | 2 | DRAFT: Strengthen compiled Qt runtime interaction smoke matrix |
| #157 | 2737 | 0 | 2 | 2 | 2 | DRAFT: Build safe Linux Mint guest runtime acceptance runner |
| #176 | 2730 | 0 | 2 | 2 | 2 | DRAFT: mint: read Linux Mint version and distro compatibility... |
| #177 | 2730 | 0 | 2 | 2 | 2 | DRAFT: mint: validate safe guest SSH command construction wit... |
| #180 | 2730 | 0 | 2 | 2 | 2 | DRAFT: mint: probe safe X11/Wayland availability for Mint tes... |
| #181 | 2730 | 0 | 2 | 2 | 2 | DRAFT: mint: normalize CMake/Ninja/Qt compiler probes |
| #182 | 2730 | 0 | 2 | 2 | 2 | DRAFT: mint: classify actual runtime QML/Qt logs and missing ... |
| #669 | 1925 | 0 | 2 | 1 | 1 | perf(qa): event-driven Qt smoke readiness wait (PE-018) |
| #671 | 1982 | 0 | 5 | 1 | 1 | DRAFT: fix(a11y): expose dock tooltip on keyboard focus (PE-0... |
| #672 | 1982 | 0 | 4 | 1 | 1 | DRAFT: fix(a11y): real dock arrow-key focus movement (PE-035) |
| #676 | 1914 | 0 | 3 | 2 | 2 | fix(qa): bound Qt helper cleanup on all smoke exit paths (PE-... |
| #778 | 1795 | 0 | 11 | 11 | 11 | docs(visual): provenance-linked no-op owner icon derivative p... |
| #781 | 1795 | 0 | 15 | 15 | 15 | docs(evidence): corrected owner-icon real compiled visual cap... |
| #787 | 1795 | 0 | 17 | 16 | 16 | docs(owner-icons): repair committed capture links and SHA pins |
| #793 | 1768 | 0 | 12 | 12 | 12 | visual(approved-icons): byte-exact approved-master successor ... |
| #796 | 1768 | 0 | 23 | 23 | 23 | docs(evidence): approved-master real desktop captures (correc... |

### D. Unique content, conflicted (74)

| PR | behind | conflicts | changed | adds | absent at trunk | title |
|---:|---:|---:|---:|---:|---:|---|
| #1 | 2772 | 5 | 9 | 8 | 4 | Establish Canopy project foundation and engineering requireme... |
| #2 | 2772 | 5 | 15 | 14 | 10 | Prototype shared Classic settings and performance profile pol... |
| #3 | 2772 | 5 | 20 | 19 | 15 | Prototype Canopy Classic GTK top bar and dock |
| #4 | 2772 | 5 | 24 | 23 | 19 | Complete Codex takeover dossier and verified Canopy status |
| #5 | 2772 | 5 | 26 | 25 | 21 | Add searchable Canopy Classic application launcher |
| #6 | 2772 | 5 | 26 | 25 | 21 | Fix Classic preview startup and dock placement |
| #7 | 2772 | 5 | 27 | 26 | 22 | Add original Classic penguin menu emblem |
| #8 | 2772 | 5 | 28 | 27 | 23 | Evaluate Canopy Classic session integration candidates |
| #9 | 2772 | 5 | 28 | 27 | 23 | Recover Classic preview from invalid settings safely |
| #10 | 2772 | 5 | 32 | 31 | 27 | Add project-scoped Ponytail skill for Codex and Claude |
| #11 | 2772 | 5 | 28 | 27 | 23 | Sync settings directory after atomic replacement |
| #12 | 2772 | 5 | 28 | 27 | 23 | Complete Classic launcher search keyboard actions |
| #13 | 2772 | 5 | 28 | 27 | 23 | Fix Classic dock background without a compositor |
| #14 | 2772 | 5 | 28 | 27 | 23 | Refresh Canopy takeover dossier and PR stack |
| #15 | 2772 | 5 | 28 | 27 | 23 | Add versioned Classic dock pins and editor |
| #16 | 2772 | 5 | 31 | 30 | 26 | Add unattended Mint test-lab command runner and JSON evidence |
| #17 | 2772 | 5 | 33 | 32 | 28 | Capture isolated Canopy Classic visual evidence in CI |
| #18 | 2772 | 5 | 36 | 35 | 31 | Add bounded Linux process-memory measurements for Mint test l... |
| #19 | 2772 | 5 | 36 | 35 | 31 | Validate Classic visual artifact PNGs and dimensions |
| #20 | 2772 | 5 | 36 | 35 | 31 | Add immutable approved-commit plan validation for Mint runner |
| #21 | 2772 | 5 | 39 | 38 | 34 | Measure bounded Linux process CPU usage for Mint acceptance |
| #22 | 2772 | 5 | 36 | 35 | 31 | Make screenshot PNG structural validation a required GTK CI s... |
| #23 | 2772 | 5 | 36 | 35 | 31 | Reject dirty worktrees in approved Mint test plans |
| #24 | 2772 | 3 | 16 | 15 | 13 | Establish Canopy Classic premium design and low-resource foun... |
| #25 | 2772 | 5 | 36 | 35 | 31 | Add read-only Linux Mint Cinnamon VM readiness preflight |
| #26 | 2772 | 5 | 39 | 38 | 34 | Connect approved immutable checkout gate to bounded test runn... |
| #27 | 2772 | 5 | 36 | 35 | 31 | Add read-only Windows VirtualBox test-lab prerequisite checker |
| #28 | 2772 | 5 | 33 | 32 | 28 | Reject false-green GTK tests when graphical dependencies are ... |
| #29 | 2772 | 5 | 36 | 35 | 31 | Audit stacked Canopy PR dependencies without modifying GitHub |
| #30 | 2772 | 5 | 36 | 35 | 31 | Cross-check Mint test reports against subprocess and unittest... |
| #31 | 2772 | 5 | 36 | 35 | 31 | Require multi-oracle evidence for high-risk Mint acceptance s... |
| #32 | 2772 | 5 | 36 | 35 | 31 | Prove test runner detects deliberate failures with live negat... |
| #33 | 2772 | 5 | 36 | 35 | 31 | Add restricted Windows-host VirtualBox lab controller |
| #34 | 2772 | 5 | 36 | 35 | 31 | Enforce multi-path Linux Mint release acceptance standard |
| #35 | 2772 | 5 | 37 | 36 | 32 | Prepare safe one-command Windows Canopy Test Lab bootstrap |
| #36 | 2772 | 5 | 36 | 35 | 31 | Record independent host-owned run IDs, retries and artifact h... |
| #37 | 2772 | 5 | 36 | 35 | 31 | Bind bounded Mint guest reports to run identity without trust... |
| #38 | 2772 | 5 | 68 | 67 | 63 | Integrate Canopy Mint Test Lab foundations and cross-check CI |
| #42 | 2772 | 5 | 78 | 77 | 73 | Integrate Windows VM creation, Mint guest setup, and approved... |
| #45 | 2772 | 5 | 82 | 81 | 77 | Consolidate Mint VM commissioning probes with integrated Test... |
| #46 | 2772 | 5 | 81 | 80 | 76 | Safely attempt unattended Mint installation only after verifi... |
| #47 | 2772 | 5 | 87 | 86 | 82 | Coordinate unattended host-side Mint test cycles with bounded... |
| #48 | 2772 | 5 | 92 | 91 | 87 | Integrate bounded Mint installer attempt, host supervisor, an... |
| #49 | 2772 | 5 | 84 | 83 | 79 | Prevent syntax tests from dirtying approved Mint checkout |
| #50 | 2772 | 5 | 121 | 120 | 116 | Reject stale guest and host evidence before approved VM test ... |
| #118 | 2755 | 1 | 4 | 3 | 3 | DRAFT: private byte-exact before/after review of real Classic... |
| #135 | 2748 | 5 | 33 | 29 | 26 | DRAFT: bounded Windows multi-agent Canopy supervisor |
| #136 | 2748 | 3 | 19 | 15 | 14 | DRAFT: Qt build and Mint acceptance evidence |
| #137 | 2748 | 3 | 19 | 15 | 14 | DRAFT: Compiled Qt visual QA evidence |
| #138 | 2748 | 3 | 19 | 15 | 14 | DRAFT: Regression and security evidence notes |
| #139 | 2748 | 3 | 20 | 16 | 15 | DRAFT: Consolidate Qt and Mint blocker evidence |
| #140 | 2748 | 3 | 20 | 16 | 15 | DRAFT: Record compiled-Qt visual evidence gaps |
| #141 | 2748 | 3 | 20 | 16 | 15 | DRAFT: Record performance and security gate gaps |
| #142 | 2748 | 3 | 20 | 16 | 15 | DRAFT: Audit CI and review queue ownership |
| #143 | 2748 | 3 | 20 | 16 | 15 | DRAFT: Summarize autonomous wave handoff |
| #144 | 2748 | 3 | 20 | 16 | 15 | DRAFT: Document supervisor recovery evidence |
| #145 | 2748 | 3 | 20 | 16 | 15 | DRAFT: Enable Qt build toolchain |
| #146 | 2748 | 3 | 20 | 16 | 15 | DRAFT: Attempt real Qt source compilation |
| #147 | 2748 | 3 | 20 | 16 | 15 | DRAFT: Capture genuine compiled-Qt runtime evidence |
| #148 | 2748 | 3 | 20 | 16 | 15 | DRAFT: Verify original approved icon assets |
| #149 | 2748 | 3 | 20 | 16 | 15 | DRAFT: Attempt Linux Mint guest acceptance |
| #150 | 2748 | 3 | 20 | 16 | 15 | DRAFT: Run offline security and resource gates |
| #209 | 2748 | 5 | 32 | 28 | 25 | DRAFT: fix supervisor artifact SHA-256 false verification fai... |
| #244 | 2730 | 1 | 2 | 2 | 1 | DRAFT: recover c100-dock-click-intents-r2  -  dock: map dock ac... |
| #276 | 2748 | 5 | 32 | 28 | 25 | DRAFT: require verifiable artifact hashes in supervisor |
| #277 | 2748 | 5 | 34 | 30 | 27 | DRAFT: read-only supervisor recovery audit tool |
| #279 | 2728 | 1 | 2 | 0 | 0 | ci(qa): enforce read-only visual lock gate in Foundation CI |
| #422 | 2748 | 5 | 33 | 29 | 26 | fix(supervisor): fail closed on wrong-type task refs |
| #423 | 2748 | 5 | 33 | 29 | 26 | fix(supervisor): fail closed on non-string credential argumen... |
| #424 | 2748 | 5 | 33 | 29 | 26 | fix(supervisor): fail closed on wrong-type worker PIDs |
| #425 | 2748 | 5 | 32 | 28 | 25 | docs(supervisor): correct evidence SHA and NOT RUN claims |
| #426 | 2748 | 5 | 32 | 28 | 25 | docs(supervisor): correct verification counts and PR 135 head |
| #462 | 2748 | 5 | 32 | 28 | 25 | fix(supervisor): reject duplicate JSON keys in backlog roadmap |
| #660 | 1933 | 1 | 5 | 2 | 2 | DRAFT fix(a11y): name launcher menu items and focus the Files... |

### E. Documentation and evidence, conflicted (3)

| PR | behind | conflicts | changed | adds | absent at trunk | title |
|---:|---:|---:|---:|---:|---:|---|
| #208 | 2748 | 1 | 1 | 0 | 0 | Protect owner-approved Canopy GUI and artwork from autonomous... |
| #636 | 2748 | 5 | 5 | 0 | 0 | docs: refresh public homepage for Canopy Classic, Modern, She... |
| #797 | 2748 | 5 | 5 | 0 | 0 | docs: refresh public Canopy and LacOS overview |

## Duplicate families

Fifteen draft heads reuse another draft's exact file set, so "close one of
these" is a choice between siblings rather than a decision about unique work.
The largest: PRs #8, #9, #11, #12, #13, #14, #15 all add the same workflow
pair; #55/#56/#57/#58 and #62/#63/#64/#65 the same `classic-qt.yml`/`foundation.yml`
pair; #209/#276/#425/#426/#462 the same supervisor file set.

## Owner-gated, out of scope for closing

Fourteen drafts touch approved artwork, wallpaper, owner-icon evidence or the
visual-lock gate (#26, #38, #42, #45, #46, #47, #48, #49, #50, #778, #781,
#787, #793, #796), and #208 rewrites `AGENTS.md`. They were measured like the
rest and commented, but none of them is in this pass's closure scope: the
visual lock and the instruction files are owner decisions.

## What this means

* The draft queue is not a work-in-progress surface. 217 of the 241 conflict
  with today's trunk, and the 24 that merge cleanly are old enough that their
  own claims (`Ran N tests` at a head from November) no longer describe the
  tree they would land on.
* The expensive mistakes are all in group A. Forty-seven drafts would delete
  between 5,767 and 9,896 lines of `main.cpp` if their side of a conflict were
  taken. Any revival of those has to start from trunk's file, not the branch.
* Group B is where the queue can shrink cheaply: 46 drafts whose module is
  already at trunk under the same path.
* The remaining 98 carry content that is genuinely absent
  from trunk. Closing them would be a judgement about intent, which is why
  they are commented rather than closed.

## Comments and read-back

One comment per draft (241). 50 of them state the supersession proof
and those PRs were closed; the rest say in terms that they are not closed and
that closing them is an owner decision.

The closed set, read back after the close:

| PR | state after close | closedAt |
|---:|---|---|
| #210 | CLOSED | 2026-12-06T14:46:34Z |
| #211 | CLOSED | 2026-12-06T14:46:40Z |
| #212 | CLOSED | 2026-12-06T14:46:45Z |
| #213 | CLOSED | 2026-12-06T14:46:51Z |
| #214 | CLOSED | 2026-12-06T14:46:58Z |
| #216 | CLOSED | 2026-12-06T14:47:10Z |
| #217 | CLOSED | 2026-12-06T14:47:20Z |
| #218 | CLOSED | 2026-12-06T14:47:29Z |
| #219 | CLOSED | 2026-12-06T14:47:35Z |
| #220 | CLOSED | 2026-12-06T14:47:41Z |
| #221 | CLOSED | 2026-12-06T14:47:46Z |
| #222 | CLOSED | 2026-12-06T14:47:52Z |
| #223 | CLOSED | 2026-12-06T14:47:58Z |
| #224 | CLOSED | 2026-12-06T14:48:06Z |
| #225 | CLOSED | 2026-12-06T14:48:11Z |
| #226 | CLOSED | 2026-12-06T14:48:17Z |
| #227 | CLOSED | 2026-12-06T14:48:23Z |
| #228 | CLOSED | 2026-12-06T14:48:47Z |
| #229 | CLOSED | 2026-12-06T14:49:06Z |
| #230 | CLOSED | 2026-12-06T14:49:15Z |
| #231 | CLOSED | 2026-12-06T14:49:19Z |
| #232 | CLOSED | 2026-12-06T14:49:36Z |
| #233 | CLOSED | 2026-12-06T14:49:52Z |
| #234 | CLOSED | 2026-12-06T14:49:59Z |
| #235 | CLOSED | 2026-12-06T14:50:14Z |
| #236 | CLOSED | 2026-12-06T14:50:27Z |
| #237 | CLOSED | 2026-12-06T14:50:38Z |
| #238 | CLOSED | 2026-12-06T14:50:46Z |
| #239 | CLOSED | 2026-12-06T14:50:52Z |
| #240 | CLOSED | 2026-12-06T14:50:59Z |
| #241 | CLOSED | 2026-12-06T14:51:15Z |
| #242 | CLOSED | 2026-12-06T14:51:25Z |
| #243 | CLOSED | 2026-12-06T14:51:30Z |
| #245 | CLOSED | 2026-12-06T14:51:43Z |
| #246 | CLOSED | 2026-12-06T14:51:53Z |
| #247 | CLOSED | 2026-12-06T14:51:57Z |
| #248 | CLOSED | 2026-12-06T14:52:06Z |
| #249 | CLOSED | 2026-12-06T14:52:14Z |
| #250 | CLOSED | 2026-12-06T14:52:18Z |
| #251 | CLOSED | 2026-12-06T14:52:24Z |
| #254 | CLOSED | 2026-12-06T14:52:29Z |
| #257 | CLOSED | 2026-12-06T14:52:42Z |
| #258 | CLOSED | 2026-12-06T14:52:50Z |
| #261 | CLOSED | 2026-12-06T14:52:57Z |
| #263 | CLOSED | 2026-12-06T14:53:03Z |
| #264 | CLOSED | 2026-12-06T14:53:11Z |
| #265 | CLOSED | 2026-12-06T14:53:21Z |
| #266 | CLOSED | 2026-12-06T14:53:26Z |
| #267 | CLOSED | 2026-12-06T14:53:36Z |
| #268 | CLOSED | 2026-12-06T14:53:42Z |

## Limits

* The queue size (241 drafts) is the count read from `gh pr list` at the
  start of the pass; every other number is per-category and re-derivable from
  the commands above.
* The supersession test proves *file-level* presence, not behavioural
  equivalence. For the three byte-identical pairs that distinction does not
  arise; for the other 47 it is the reason the test also requires
  every definition and 90% of the lines.
* Nothing here is a merge decision and nothing was merged.
