# Pin workflow

Read this before changing a QML file, an approved asset, or any file named in
a pin table. A pin is a literal digest recorded in a test or guard: a record
of an approved state, not a cache to update until CI is green.

## The five pin kinds

| Kind | Where it lives | What it records and computes | A wrong value means |
|---|---|---|---|
| Projection | `BASE_VISUAL_PROJECTION_SHA256`, `tests/test_classic_status_a11y.py:45` | The five Classic QML panels with every `Accessible.*` line and the A11Y-ANNOUNCE block removed; `visual_projection()` line 464 sha256s the UTF-8 text. | A rendered byte moved, or a raw digest was pasted in. It is line based, so removing a continuation line of an `Accessible` binding also moves it. |
| Rendered half | `RENDERED_VISUAL_SHA256`, `tests/test_nd041_native_settings_controls_wiring.py:37` | `SettingsPanel.qml` and `QuickControlsOverlay.qml` from the first `visible: opened` line to EOF; `rendered_visual_half()` line 125 sha256s that half. | Geometry, colour, font, label or order moved below the boundary, or the boundary line moved. Above it is state wiring only. |
| Raw sha256 | `MERGED_SHA256`, `tests/test_native_display_response.py:26`; `MAIN_CPP_SHA256`, `tests/test_c100_dock_intent_wiring.py` | Whole-file bytes of 8 paths: four display modules, `main.cpp`, its test, a vectors JSON and the doc; `test_merged_display_modules_byte_identical_at_tip` line 618. The dock-intent table records one path, `main.cpp`, the same way. | Any byte changed, comments and whitespace included. It cannot tell visual from nonvisual. |
| Git blob | `pinned`, `tests/test_classic_qt_source.py:101`; `MAIN_CPP_GIT_BLOB_SHA1`, `tests/test_c100_dock_intent_wiring.py` | SHA-1 of `HEAD:<path>` for 12 approved art and manifest paths; `committed_blob_sha1s()` line 29 reads `git show`, not the working tree. The dock-intent table pins `main.cpp` the same way. | The commit's bytes differ, by content or line endings. A working-tree digest is the wrong value. `DockTile.qml` and `manifest.json` also carry scalar git-blob pins in `tests/test_classic_dock_frozen.py`. |
| Protected asset | `PROTECTED_FILES`, `tools/protected_asset_guard.py:37` | SHA-256 plus exact byte count for 12 owner-approved files; `sha256_file()` line 117, `check()` line 128. | Approved artwork or theme bytes moved, or a substitute, symlink, missing or extra file appeared. The guard fails closed. |

A whole-file digest belongs in a table keyed by the path it covers, so the
audit can recompute it. A scalar constant that names its file only in a comment
is either recomputed by `tools/qa/pin_audit.py` or listed in `GAP` in
`tests/test_c100_pin_audit_live.py` -- and the second list is visible to the
census but invisible to `check`. That is how the dock-intent module's `main.cpp`
digest failed in CI five times in one trunk day while the audit printed 48/48:
`check` never recomputed it, so no one saw it go stale. `MAIN_CPP_SHA256` and
`MAIN_CPP_GIT_BLOB_SHA1` are tables now, and `pin_refresh.py` moves both in one
refresh commit.

## A change does not refresh its own pin

The commit that edits a pinned file must not edit its pin. Refresh it in a separate commit. The reasons:

- A pin records an approved state, not a convenience for a green build. If the same commit writes it, the check proves only that the file equals itself.
- Review needs the byte delta. A pin-only diff hides what moved; the old value, the new value and the reason are the evidence.
- The approved baseline is the comparison. `PIN_TIP_COMMIT` and the recorded values are what was approved; overwriting them in the change erases it.
- It invites the wrong function. Pasting any 64-hex value to get green is how a raw digest lands in a projection table; that happened once this cycle and had to be corrected.
- Protected assets need a separate owner decision, which a self-refresh bypasses.

Who may move an ordinary pin: the contributor may prepare the refresh commit
after independent review accepts the visual delta; the reviewer and integrator
authorize it, not the author alone. Who may move a protected pin: only the
repository owner, after an explicit decision recorded in the PR. An agent may
prepare that patch and may not move the pin on its own authority.

## When N pull requests share one pin: the merge queue

Four open PRs can edit `prototype/classic/main.cpp` in one night while
`tests/test_native_display_response.py:58` holds one value for that file. A pin
holds one value, so the queue, not the PRs, decides it.

**The rule.** The integrator refreshes a pin from the bytes at the head that is
about to merge, and records the old and the new value in the refresh commit.
"The head that is about to merge" is the merge result - current trunk plus the
PR - not the PR head alone. The author does not refresh it.

An agent must never refresh a pin to match its own change:

- It makes the assertion vacuous. `sha256(file)` equals the value just computed
  from that file, so the test proves only that the file still has the bytes the
  agent hashed.
- It hides the delta review needs. The pin diff is the one place that states
  old and new; folding it into the change erases the evidence.
- It cannot be right in a queue. The value is computed against a trunk that is
  already moving; by merge time it is stale by construction. That is what
  turned #997, #1003 and #1004 red on one line tonight.
- Protected pins need an owner decision, and a self-refresh bypasses it.

The author's job is to leave the pin stale and say so in the PR body. #995 and
#1005 did that: each carries a separate refresh commit (`70bc28c4`,
`1886339d`) that the integrator may drop and redo, and each body states that
the integrator owns the value.

**The collision procedure.** With N open PRs touching one pinned path:

1. Order them. Merge one at a time; never run two merges of PRs that share the
   path.
2. Merge the first only after checking its pin on the merge commit. Its refresh
   was computed against the pre-queue trunk, so if trunk moved it is already
   stale.
3. For each remaining PR: bring current trunk into the branch (rebase or
   merge), resolve the non-pin conflicts, then recompute the digest from the
   merge result and edit only the pin line.
4. Run the owning pin test and both audit tests on the merge head. Merge.
   Repeat for the remaining N-1.
5. Never carry a branch's digest forward. After a merge the file is a new blob;
   the next PR's recorded value is stale by definition.

### Resolving the pin conflict itself

Step 3's "recompute the digest from the merge result and edit only the pin
line" is mechanical now:

```
python tools/qa/pin_merge_resolve.py \
    --reason "the merged panel carries #1234's keyboard contract and #1250's
              deleted declaration, so neither side's projection describes it"
```

With no module argument it scans every sha256 pin module that still carries
conflict markers. For each conflicted entry it:

- names the entry and the file it pins;
- recomputes the digest from that file's bytes in the working tree, using the
  module's own `visual_projection()` / `rendered_visual_half()` exactly as
  `pin_audit.py` does -- the merge result, not a branch value;
- keeps the comment lines from both sides of the conflict, and records each
  side's old digest as an `# Old pin (<side>)` line rather than dropping it;
- prints a table of ours / theirs / merged for each entry.

A conflict block whose two sides are only provenance comments records no value
of its own, and those comments normally sit *above* the key of the next entry.
The tool merges them in place and writes no digest for them; inventing one for
the entry above would put a bare string literal in the dict, and the table would
stop parsing. If the entry those comments describe also moved, the block that
holds its value conflicts too, and that is the block the digest is written into.
After a resolution that had comment-only blocks, `pin_audit.py check` is what
proves the table is current.

Every rewrite is proved before it is written -- no marker survives, the file
parses, each written entry reads back as the value written, every preserved
comment is still present -- and if a write fails part-way, every file this run
already wrote is restored byte for byte.

A conflict set is **not** all-or-nothing. Each module is attempted on its own:
the ones this tool owns are resolved, and a module it does not own -- a wiring
test that carries no pin table, or a pin table whose conflict it cannot prove --
is left exactly as git left it, markers and all, and named. That run exits 3
and its stdout ends with `PIN-RESOLVE RESULT: partial resolved=N remaining=M`
and `PIN-RESOLVE REMAINING: <path> ...`. Only the named paths need a human; the
rest of the merge is finished and does not have to be redone. Exit 1 means
nothing at all could be resolved and nothing was written -- the message names
every remaining path and why. Exit 2 means the tool itself failed (an
unreadable module, or a write that was rolled back). Resolved files are written
clean and left **unstaged**: staging, committing and finishing the merge stay
the caller's, because a resolver that also commits hides which half it decided.

It leaves a module unresolved when the pinned file itself still carries
conflict markers: a digest over a file with `<<<<<<<` in it is meaningless.
Resolve the QML conflict first, then rerun it. It also leaves unresolved a
conflict outside a table it may rewrite (git-blob and protected-asset pins are
owner-gated), a block that carries code rather than comments and a digest, and a
value block that follows a value already recorded for the same key.
It does not decide that the change was approved; the merge review still owns
that, and the resolution belongs in the merge commit or the refresh commit
that follows it (never folded into the change being reviewed).

**Measured, 2026-12-04.** `prototype/classic/main.cpp`, pinned at
`tests/test_native_display_response.py:58`:

| bytes | sha256 | where |
|---|---|---|
| base both branches started from (`b8e60fb5`) | `9b1bce7bf4c382118b43066a3d4e14abdb4531c7fa7213b3a37a1ee2e20b2d17` | old value in both refresh commits |
| #995 head | `df9edb8398f10286f69848ed4426cf07bad5d629ea806be79a282d5b0c968fe9` | `70bc28c4` |
| #1005 head | `24b8114c098a38111d378304efd5106aac822f01ec80be536639e5354111837b` | `1886339d` |
| merge of the two heads | `3cc74e590075fbae32c5f5863bb71c9392add14118dc862225b9eaee61226ea5` | `git merge-tree --write-tree pr995 pr1005` |
| current trunk + both | `14e6be49132883084fed0293bdc82c3b7f1ab622973e1beb98f2ee10c47b17ad` | trunk `f841ee61`, then #995, then #1005 |

`3cc74e59` matches neither branch, and `14e6be49` matches neither that nor
the trunk's own pin. Trunk had already moved to
`d1b3f461dbf494f83511e75b1fbb8c30bfef24f4958db1674ee4b0dbc2a49aa0` in
`3d4415f6` (00:02) while both branches refreshed against `9b1bce7b`. The merge
of the two branches conflicts in exactly one file, the pin file; `main.cpp`
auto-merges. The conflict is the queue, not a code disagreement, and no branch
value survives it.

The same arithmetic applies to `QuickControlsOverlay.qml`, which carries two
pins. #1010 records projection `1034d8f0 -> 931cd264` and rendered half
`ad2a2189 -> 06cdebc1`; #1012 records `1034d8f0 -> 00229078` and leaves the
half at `ad2a2189`; merging the two produces projection `68db967b` and half
`06cdebc1`. One line holds one value, and it is the merged file's.

## Computing a digest without a Qt build

```bash
# the whole file, exactly the bytes git stores
git show <ref>:prototype/classic/main.cpp | sha256sum

# the merge result that is about to land
git worktree add --detach ../pinprobe origin/integration/canopy-plasma6-20261127
cd ../pinprobe
git merge --no-commit --no-ff <pr-head>
git show :prototype/classic/main.cpp | sha256sum
git merge --abort
```

The index holds the merge result, so `git show :<path>` hashes the bytes the
merge would commit even while the pin file itself is unresolved. For a
projection table, do not hash by hand: `python tools/qa/pin_audit.py report`
prints recorded, computed and candidate, and
`python -m unittest tests.test_c100_pin_kind_contract` recomputes every entry
with its own table's function.

**Never `sha256sum <path>` on the working tree without checking line
endings.** Git hashes the blob; `sha256sum` hashes what the filesystem
returned. `prototype/classic/main.cpp` is committed CRLF: at `f841ee61` it is
272,222 bytes with 5,490 CR bytes (`git ls-files --eol` reports
`i/crlf w/crlf`), while the same text with LF endings is 266,732 bytes hashing
to `923165f916c702d8987adc36fcd888b6f5e42f67ec778dc3d183dc56c602d5f9`, not the
recorded `d1b3f461...`. A checkout with `core.autocrlf` or a `text` attribute
that normalises on checkout produces the LF digest, and the pin goes red for a
reason unrelated to the change. Check `git ls-files --eol <path>`: when `i/...`
and `w/...` disagree, the worktree digest is the wrong value.

## When the pin is a projection, not a whole file

Two projections are pinned tonight, and they answer different questions.

| Table | Function | Files | Includes | Excludes |
|---|---|---|---|---|
| `BASE_VISUAL_PROJECTION_SHA256`, `tests/test_classic_status_a11y.py:45` | `visual_projection()`, `:464` | `PreviewWindow.qml`, `LauncherOverlay.qml`, `QuickControlsOverlay.qml`, `SettingsPanel.qml`, `NotificationCenter.qml` | every line left after the two removals, CRLF normalised to LF | any line containing `Accessible.`, and every line between `// A11Y-ANNOUNCE-BEGIN` and `// A11Y-ANNOUNCE-END` |
| `RENDERED_VISUAL_SHA256`, `tests/test_nd041_native_settings_controls_wiring.py:37` | `rendered_visual_half()`, `:125` | `SettingsPanel.qml`, `QuickControlsOverlay.qml` | from the first line whose `strip()` is `visible: opened` to EOF: geometry, colours, fonts, labels, component order | everything above that line: properties, functions, state bindings |

A rendered-half digest can stay unchanged while the projection moves, because
the half starts at `visible: opened` and the projection does not. #1012 edited
the row status bindings above that boundary: projection `1034d8f0 -> 00229078`,
rendered half `ad2a2189` unchanged. #1010 edited both regions: `1034d8f0 ->
931cd264` and `ad2a2189 -> 06cdebc1`. "The half did not move" locates the edit;
it does not say the file did not change, and it is not a reason to skip the
projection pin. The reverse also holds: an edit that only adds or removes
`Accessible.*` lines is invisible to the projection, but it moves the rendered
half when the line sits below the boundary, because the half strips nothing.

Two open PRs can disagree on the same projection line. #881 records
`d64f7f99c7c4fc9c99f22fbb014f39151d204fa9f34edf28be97aa8217f8bf5f` and #982
records `a09c3794f5417f7b308a008fba8747b2abe909629c164eafe92e4c7431bfc67a`
for `QuickControlsOverlay.qml`, with the same rendered half
`a1da4f9af408511fdb92982c17a80921c69158385a2288dc8bf9e148c5040521`. One line
holds one value; only the queue can choose which PR supplies it.

## Failure modes measured on 2026-12-04

1. **Three PRs red on one line.** #997, #1003 and #1004 each failed
   `test_merged_display_modules_byte_identical_at_tip
   (path='prototype/classic/main.cpp')` with the same recorded value
   `9b1bce7b...` and three different computed values: `4b523787...` (#997),
   `2a6b734f...` (#1003), `908b7bff...` (#1004). The same runs also failed
   `test_audit_recomputes_every_pin_it_reports` and
   `test_every_pin_is_computed_by_its_own_tables_function` on the same entry.
   One stale pin looked like three defects; the remedy is one refresh per
   merge, not one per PR.

2. **A test that pinned the bug.** `tests/test_c100_badge_context_property.py
   ::test_property_is_registered_exactly_once` asserts
   `MAIN_CPP.count("canopyNotificationBadges") == 1` and the module also
   requires the old inline seed `QVariantMap notificationBadges;`. That is the
   seed-only registration #1003 exists to replace. The test landed on trunk in
   `81cb41e7` and is not in #1003's history, so the author never ran it.
   Applying #1003's `main.cpp` to trunk `f841ee61` gives four failures in that
   module; the first is `AssertionError: 2 != 1`, because the new code names
   the property in a comment while still making exactly one
   `setContextProperty` call. The test counted the name, not the registration.
   Assert `len(REGISTRATION.findall(...)) == 1` (the test already does, on the
   next line) and the new contract - one publisher, absent initial view -
   instead of the old seed literal. A test that encodes the defect is not a
   pin; it is the defect with a test around it.

3. **A digest from a worktree at different line endings.** `main.cpp` at
   `f841ee61` is 272,222 blob bytes with 5,490 CR bytes; the LF-normalised text
   is 266,732 bytes and hashes to `923165f9...`, not the recorded `d1b3f461...`.
   If the worktree was checked out with line-ending conversion,
   `sha256sum prototype/classic/main.cpp` returns the second value and the pin
   is STALE with no content byte changed. The symptom is a computed value that
   differs both from the recorded pin and from
   `git show <ref>:<path> | sha256sum`. Hash the blob or the index entry, and
   check `git ls-files --eol` before trusting any worktree digest.

## Protected assets

`tools/protected_asset_guard.py` pins 12 files by sha256 and exact byte count:

| File | Bytes |
|---|---:|
| `prototype/classic/assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png` | 3,107,170 |
| `prototype/classic/assets/wallpapers/Canopy_Classic_Master_Wallpaper_1920x1080.png` | 3,107,170 |
| `prototype/classic/assets/owner_icons_20261126/icons/Browser.png` | 1,486,089 |
| `prototype/classic/assets/owner_icons_20261126/icons/Calendar.png` | 1,335,224 |
| `prototype/classic/assets/owner_icons_20261126/icons/Files.png` | 1,361,122 |
| `prototype/classic/assets/owner_icons_20261126/icons/Mail.png` | 1,349,678 |
| `prototype/classic/assets/owner_icons_20261126/icons/Music.png` | 1,376,747 |
| `prototype/classic/assets/owner_icons_20261126/icons/Photos.png` | 1,753,021 |
| `prototype/classic/assets/owner_icons_20261126/icons/Settings.png` | 1,399,959 |
| `prototype/classic/assets/owner_icons_20261126/icons/Terminal.png` | 1,349,088 |
| `prototype/classic/DockTile.qml` | 3,043 |
| `prototype/classic/Theme.qml` | 899 |

`python tools/protected_asset_guard.py verify --root .` checks every file is
regular, not a symlink, with the exact sha256 and byte count, and scans the
three asset directories for unexpected members. `selftest` proves the negative
controls on synthetic copies only. The pins were taken at `PIN_TIP_COMMIT`
`3980d279bc8225fb310b28c18b8a50dbb6acfbe0`. A green guard is not permission to drift.

Any value here, or `PIN_TIP_COMMIT`, moves only after the owner decides and the decision is recorded in the PR.

## Tools

The refresh flow is three commands, in this order:

```sh
python tools/qa/pin_refresh.py check
python tools/qa/pin_refresh.py explain prototype/classic/QuickControlsOverlay.qml
python tools/qa/pin_refresh.py refresh --reason "what moved and why it is acceptable"
python tools/qa/pin_refresh.py check          # expect 0
```

`check` names every stale pin with its recorded and computed digest and exits 1
(2 when the audit cannot complete). It calls `pin_audit.audit()`, the same
function `.github/workflows/pins.yml` runs, so it cannot disagree with CI about
what is stale. `explain <file>` says which pin covers a file, which modules read
that table, and what a change to the file means for each reader; it exits 1 when
no pin covers the file.

`refresh --reason "<sentence>"` moves exactly the stale entries of the three
plain sha256 tables (`MERGED_SHA256`, `BASE_VISUAL_PROJECTION_SHA256`,
`RENDERED_VISUAL_SHA256`), prints the pin-table diff and a suggested commit
message, then re-reads the tables it wrote. It refuses an empty or
whitespace-only reason, an unknown table, a pin whose file is missing, a
recorded value that moved since `check`, an edit larger than the file it
describes, and - this is the rule, enforced - a pinned source file that is
dirty in the worktree. **A pin moves in its own commit**: commit the change
first, then refresh, then commit only the pin table the tool touched. The tool
refuses because the two commits are the record of what moved; squashing them
destroys the only evidence a reviewer can check. It also never touches a
matching pin, so a second `refresh` is a no-op.

`refresh` and `explain` do not decide whether a change was approved. They make
the recorded value equal the bytes on disk and cannot tell a changed file from a
mistyped pin. The reviewer still needs the diff of the pinned file, a rendering
or projection diff for a visual change, and the owner's recorded decision for
approved art.

The read-only audit stays available for a whole-tree view:

```
python tools/qa/pin_audit.py report
python tools/qa/pin_audit.py check
python tools/qa/pin_refresh.py check
python tools/qa/pin_merge_resolve.py --reason "<sentence>" [PATH ...]
```

`pin_merge_resolve` takes the whole conflict set, not just the pin modules:
anything it does not own is reported on the `PIN-RESOLVE REMAINING:` line and
exit 3, so a lander can report the modules it resolved and hand only the named
paths to a human instead of aborting the merge it could mostly finish. Its exit
codes are 0 (all resolved), 1 (nothing resolved, nothing written), 2 (the tool
failed) and 3 (partial). A lander acting on 3 should read the `REMAINING:` line,
log those paths verbatim, and skip the PR as "needs a human for these files"
rather than as a tool failure. It cannot commit the resolved modules -- git
refuses a commit while any path is still unmerged -- so 3 buys a distinct,
honest outcome and a precise list, not a resumable worktree.

`report` prints every pin with its recorded and computed value plus a
copy-paste replacement; it exits 0 even when stale. `check` exits 1 on stale
and 2 when the audit cannot complete, so it is the CI form. On the merged
trunk tree it reports 50 pins in 6 kinds, all MATCH apart from the rostered
gaps it names; the sixth kind is the approved-art manifest.

```sh
python -m unittest tests.test_c100_pin_kind_contract
```

This recomputes every entry with its own table's function. A raw digest for
`QuickControlsOverlay.qml` in a projection table fails as:

```
PIN_KIND_CONTRACT_FAILURE
  kind:   projection:visual_projection
  table:  BASE_VISUAL_PROJECTION_SHA256 (tests/test_classic_status_a11y.py)
  pin:    'c0a3961d6afa28e449e4f975d13ce6319081da57494cbd05372b8286e522cba0'
  actual: '543c699ea13f2bf7978f6b42581c422e955fb215c86de5811a0478beb56c7fdf'
  reason: this table pins sha256(visual_projection(text)); a raw-bytes hash or a different projection is the wrong kind here
```

If `tools/qa/pin_refresh.py` or `tools/qa/pin_audit.py` is absent on your
checkout, it has not reached your branch; run the owning test modules instead
of hand-computing.

None of the commands above is the foundation verdict. After a pin refresh run
`python tools/check_foundation.py`: it runs the shape checks and then the same
`python -m unittest discover -s tests -v` suite the `foundation` job runs,
prints `PASS` only when both pass, and exits non-zero naming the failing test
otherwise. `python tools/check_foundation.py --shape-only` prints
`SHAPE PASS (suite not run)`; it is a fast shape check and is not a green
verdict for a pin change.

## Worked example

`c867b0ae` changed `prototype/classic/QuickControlsOverlay.qml` (badge,
subheading, 70% scrim) and touched no pin. `7709d9ba` refreshed two pins:

| Table | Old | New |
|---|---|---|
| Projection | `7754bd824a6dda993609b264be16dfc8b884cc211f68f9bdb4cc262ff4d92cef` | `330fcf2875597cd66a83c8f5ba8e085e63036d8deb32f716bccd180025583405` |
| Rendered half | `257e00bb5f337495bcd46ba97c34cbdb33d68ac99566802e7bd92f0e4d4fd02b` | `0beb7ecada80299c0cbafbacf2d9e99cfaf7b4e3640af3e7bad89243c2dd0a46` |

A refresh commit message must record both moves, with abbreviated values:

```
test(classic): refresh the two QuickControlsOverlay visual pins

The quick-controls panel gained a per-row state badge, a summary
subheading and a 70% scrim, so both recorded digests moved.
projection 7754bd82 -> 330fcf28 (tests/test_classic_status_a11y.py)
rendered   257e00bb -> 0beb7eca (tests/test_nd041_native_settings_controls_wiring.py)
```
