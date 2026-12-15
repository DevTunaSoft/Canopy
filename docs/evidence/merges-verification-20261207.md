# Merge verification, 2026-12-07 — the merges the ledger does not record

Measured at trunk `539711ea0980c9f95bc3598c387a0dcbffe2d46a` in a detached
worktree (`C:/tmp/ledger-audit-20261207b`), pins 48/48. No merge, no lander, no
lock, no VM, no `.github/` edit, no `DockTile.qml` byte touched.

## What the ledger actually says

`docs/MERGE_LEDGER.md` at this trunk ends at **#1187 (`05686fef`)**. Its last
table row is line 140 and its last wave heading is *second wave — the 15 merges
since `2793fc7f`*. Nothing after that merge is recorded.

That is not a scope choice by this audit; it is a lost entry:

| fact | value | command |
|---|---|---|
| First-parent merges since the ledger's last entry | **19** | `git log --first-parent --oneline 05686fef..539711ea \| wc -l` |
| The PR that was to record #1191 | #1189, merged as `cafcb266` | `git log -1 cafcb266` |
| The head that merged | `cc69f36ab39edf9fbd77ee86943b6430693337ce` | `gh pr view 1189 --json headRefOid` |
| The branch tip that carries "record #1191 as the sixteenth merge" | `890c20e8`, **five commits ahead of the merged head** | `git log --oneline cc69f36a..890c20e8` |
| Is that tip on the trunk? | **no** | `git merge-base --is-ancestor 890c20e8 539711ea` → 1 |

So the ledger's sixteenth entry (#1191) and the corrections committed with it
were written, pushed, and merged **one head too early**: the merge took
`cc69f36a`, the branch tip is `890c20e8`, and `890c20e8` is not an ancestor of
this trunk (`git cat-file -s`: 57,560 bytes at `cc69f36a`, 58,921 at
`890c20e8`). Every merge after #1187 is therefore absent — 19 of them, not the
seven this document measures.

The claims below are therefore read from the places they were actually written:
the pull-request bodies, and `docs/evidence/independent-review-20261206.md`
(#1203) for the PRs it reviewed.

## Method

* **Suite cost** — the repository's own `collect_suite_cost`
  (`tests/test_c100_suite_duration_budget.py:282`), called on `tests/` exported
  with `git archive <sha> tests` into an empty directory. Control: at
  `05686fef` it returns **95,868 code lines / 10,524 methods / 596 modules**,
  the number the ledger already records for that sha, so the method reproduces
  the ledger's own measurement.
* **Gate total** — `tools/check_foundation.py:estimated_timings()`, the function
  behind the gate's `suite balance: … balancing Ns` line, over the same export.
* **What the diff does** — `git show --stat`, `git diff --numstat`, and
  `git diff <merge>^2 <merge>` to separate what the PR brought from what the
  merge added.
* **Merge state** — `gh pr view <n> --json state,mergedAt,mergeCommit,headRefOid`
  and `git merge-base --is-ancestor <head> 539711ea`.
* **Rust** — `cargo test --locked` in `rust/canopy-launch-capi`.
* Every heavy command ran under `C:/Users/X1/canopy-work/onlyone.sh`.

## Verdicts

Twelve entries: **5 VERIFIED, 4 CONTRADICTED, 3 UNVERIFIABLE**. The three
UNVERIFIABLE entries are not merges at this trunk at all — that is the finding,
not a missing measurement.

| PR | Landed as | Claim as written | Measured at the merge | Verdict |
|---|---|---|---|---|
| #1203 | `4778368f` | Documentation only, one file, "no product code, no workflow, no pin, no gate touched"; reviews eight PRs, including #1193 at 95,706 / 178 slack, #1192 at 95,730 / 10,527, #1198 at 95,993 (over by 109) | 1 file, +447/−0. Each of those numbers reproduced at the sha it names (`45f17c87`, `db9c9c98`, `c5c8e469`) | **VERIFIED** |
| #1206 | `8d44a973` | 58 claims over 30 PRs: 21 MATCH / 12 CONTRADICTED / 25 UNVERIFIABLE; 9 fabricated in 6 PRs; 6 true claims refuted; 10 bodies with a false statement missed; gate mode 16 PASS / 14 SKIP / 0 FAIL | 1 file, +394/−0. The 30-row table sums to exactly 21/12/25 = 58; rows marked fabricated are 6 PRs and 9 claims; refuted-true rows total 6 (4 in #1191, 1 in #1181, 1 in #1179); missed rows total 10 | **VERIFIED** |
| #1195 | `06b0880a` | "3 registered / 2 executed / 1 orphan"; "5 compiled test binaries / 4 executed / 1 orphan"; `add_test` "appears in exactly one CMake file … `:67,75,95,96,115`" | At the merge `add_test` appears **five** times (`81, 102, 121, 188, 204`); four are configured by default (the Rust probe is behind `CANOPY_RUST_LAUNCH`, default OFF); `run_qt_tests.sh` names **four** ctest names. The target state is **4 registered / 3 executed / 1 orphan** before this PR's wiring, 4/4/0 after | **CONTRADICTED** (3/2/1 vs 4/3/1) |
| #1197 | `5d2ffeba` | `cargo test --locked` → 5 passed, 0 failed; `tests.test_c100_rust_launch_optin` 3/3; five files | `cargo test --locked` → `5 passed; 0 failed`; opt-in tests 3/3 OK; 5 files, +448/−26 | **VERIFIED** |
| #1192 | `0b1b0fc5` | "Suite budget at this head … 95,730 / 95,884 code lines, 10,527 / 10,630 methods, 597 modules; 103 methods and 154 lines of slack"; no QML, asset or `Main.qml` byte changed | At its head `db9c9c98`: 95,730 / 10,527 ✓. **At the merge `0b1b0fc5`: 95,802 / 10,544** — 82 lines / 86 methods of slack. `main.cpp` +238, no QML in the diff | **CONTRADICTED** (95,730 vs 95,802 lines; 10,527 vs 10,544 methods) |
| #1216 | `a165fa83` | Trunk `5d2ffeba` measures 95,769 / 10,544 (115 lines of room); this head `7baf991b` measures 95,609 / 10,544 (−160 lines, 275 room); methods unchanged; support modules +77/+38/+23 | 5d2ffeba 95,769 / 10,544 ✓; 7baf991b 95,609 / 10,544 ✓; the merged tree `a165fa83` is **95,642 / 10,544** (242 room) because #1192's +33 landed between the base and this merge; support modules exactly +77/+38/+23 | **VERIFIED** |
| #1211 | `12d7bfc9` | 62 modules attempted, 55 measured, 7 left estimated; `module_timings.json` 537 → 592 entries; gate total 2374 s → 3951 s | Entries 537 → 592; `estimated_timings` reports 62 → 7 unmeasured and **2373.7 s → 3950.9 s** (prints 2374 / 3951) | **VERIFIED** |
| #1214 | `539711ea` | "54 step-level checks across the seven workflows": 10 in `check_foundation.py` + 44 more; pins 48/48; `.github/` read only | 10 foundation rows ✓; the seven workflow sections enumerate 3 + 7 + 25 + 2 + 4 + 2 = **43**, so the document's own section headers total **53**, not 54; pins 48/48 ✓; 1 file, +323/−0, nothing under `.github/` | **CONTRADICTED** (54 vs 53) |
| #1193 | `45f17c87` | "Suite cost: **95,873 / 95,884** code lines, **10,526 / 10,630** methods, no violations … Slack is 11 lines" | **95,706 / 10,529**, 597 modules, slack **178** | **CONTRADICTED** (95,873 vs 95,706; 10,526 vs 10,529; 11 vs 178 slack) |
| #1198 | not merged | 95,877 / 95,884, 10,548 / 10,630, 600 modules; previous head 95,993 (over by 109) | At head `1da491c7`: 95,877 / 10,548 / 600 ✓; at the older head `c5c8e469`: 95,993, over by 109 ✓. `gh pr view 1198 --json state` → **OPEN**; head not an ancestor | **UNVERIFIABLE** (no merge exists) |
| #1205 | not merged | Pin consumers 27 tests OK; 48/48 pins claimed; pin refreshed "in its own commit" | Head `5f7f4f59` is **OPEN** and not an ancestor of `539711ea`; its suite measures 95,821 / 10,545. No merge to verify | **UNVERIFIABLE** (no merge exists) |
| #1220 | not merged | "Suite budget after the change: 95,783 / 95,884 code lines (101 spare), 10,545 / 10,630 methods (85 spare)"; pin refreshed against the merged bytes | 95,783 / 10,545 at the cited head `7768f863` ✓; 95,656 / 10,545 at the later head `1149a564`. `gh pr view 1220 --json state` → **OPEN**; head not an ancestor | **UNVERIFIABLE** (no merge exists) |

## The claims that did not hold

**#1193: the body's budget number was never the tree's.** 95,873 / 11 slack is
what the body prints; the merged tree measures **95,706 / 10,529**, i.e. 178
lines of slack. The body's own parenthetical says "the tree at `6a1a957f`
already measured 95,864 here" — but 95,864 + this PR's 9 lines is 95,873 at a
base that is not the base it merged onto. The independent review (#1203) had
the right number (95,706 / 178) and merged at 00:52; #1193 merged at 22:41:17Z,
before that review existed. The entry has to record both facts: the number is
false, and the process claim — "merged before its independent review" — is true.

**#1192: the measurement was dated; the merge was not.** The claim is exact at
its head `db9c9c98` and false at the merge `0b1b0fc5`. `git diff
0b1b0fc5^2 0b1b0fc5` is empty, so the merge itself added nothing: the branch's
own later commits (`a7fe1e1a`, `a4b66250`) moved the tree to 95,802 / 10,544
after the number was written. This is Trap 3 with a merge attached: a dated
measurement quoted as the merge's cost.

**#1195: the audit table was written at a base that no longer existed.** Its
"3 registered / 2 executed / 1 orphan" is the state before
`canopy-dock-refusal-text-test` joined the script. At the merge the counts are
4 / 3 / 1 — the PR's own *Resolution* section says so, which makes the original
body contradict itself. The code change is real: `run_qt_tests.sh` gains
`canopy-file-manager-backend-test` in the build list, the `QTESTS` array, the
`ctest -R` regex and `CTEST_NAMES`.

**#1214: 54 checks, 53 enumerated.** The document's headline and PR body say
54 (10 + 44). Its seven section headings say 10 + 3 + 7 + 25 + 2 + 4 + 2 = 53.
One check is claimed and unnamed. Everything else in the document that this
host can read out of source holds — including pins 48/48 and "`.github/` read
only".

**#1198, #1205, #1220 are not merges.** `gh pr view` reports all three OPEN at
2026-12-07T04:18Z, and none of their heads is an ancestor of `539711ea`
(`1da491c7`, `5f7f4f59`, `1149a564`). Their budget claims are true at the heads
they name — #1198's 95,877 is the *fixed* number after its old head's 95,993 —
but a ledger entry that calls them merged would be inventing a merge. The
review's `95,993 > 95,884` for #1198 was true of `c5c8e469`, a head that no
longer exists on the branch.

## The three `main.cpp` byte pins: no test failed because of a pin

The question is not whether the pin moved — it moved in all three — but whether
anything failed for a reason other than the digest. Nothing did.

* **#1192 (`0b1b0fc5`).** Nothing was refreshed *in the merge*:
  `git diff 0b1b0fc5^2 0b1b0fc5` is empty, and the merge tree is byte-identical
  to the PR head `bcfd9051`. The refresh is two branch commits: `9a79006e`
  (the `MERGED_SHA256` entry in `tests/test_native_display_response.py`) and
  `a4b66250` (`MAIN_CPP_SHA256` in `tests/test_c100_dock_intent_wiring.py`).
  At `0f5b465d`, before the second, the module collects 36 tests and fails
  exactly one:
  `test_main_cpp_bytes_are_the_base_bytes` →
  `AssertionError: 'c390ed87…' != '33863ca3…'`. After the refresh it is
  `Ran 36 tests … OK`. The only failing assertion in the module was the digest.
* **#1205.** `fb5997e6` is not a merge to the trunk — it is an integration
  merge *inside the branch* (`Merge remote-tracking branch
  'origin/integration/canopy-plasma6-20261127' into HEAD`). It leaves the pin at
  `33863ca3…` against `main.cpp` `289f78c3…`; `5f7f4f59` ("refresh the whole-file
  main.cpp digest to the merge result") rewrites the literal. The PR is open.
* **#1220.** `1149a564` rewrites both digests to `d632cf77…` immediately after
  `dda28a3a`'s integration merge. The PR is open.

So: **the pin merely needed a new value.** `MAIN_CPP_SHA256` asserts
`sha256(main.cpp) == <literal>`; the literal is recomputed from the same bytes
that made the assertion fail, so the refresh proves the file changed, never that
the change is right. A byte pin refreshed with the change it pins is a
tautology, and it is worse here: `tests/test_c100_pin_audit_live.py:132`
rosters `MAIN_CPP_SHA256` as a `GAP` ("this audit does not recompute it"), so
`pin_audit.py check`'s 48/48 does not independently check this pin either. The
48/48 is a count of consistent literals, not a test of the merged behaviour.

## The budget at `539711ea`

`collect_suite_cost` at this trunk reads **95,642 code lines / 10,544 methods /
597 modules** against the 95,884 / 10,630 ceilings — **242 lines and 86 methods
of slack**. The ledger's last measured point, `05686fef`, reads 95,868 / 10,524
/ 596, so the 19 unrecorded merges moved the tree −226 lines and +20 methods
net. #1216 took out 127 lines at its merge (160 at its head) and #1192 put 33
back; #1200's own effect was not measured here.

## What this host could not measure

No Qt 6 toolchain (`qmake6` absent), so no compiled Classic binary: the
compiled halves of #1192's 9/9 lazy-panel test, #1195's 10-case file-manager
binary and the Qt smoke work are `NOT_RUN`, not passed. No Plasma guest and no
VM were used, so every guest or frame-time number in these PRs is theirs, not
reproduced here. Rust was runnable (`~/.cargo/bin/cargo`, 5/5), which is why
#1197's central claim is VERIFIED rather than borrowed.

## Reproduction

```bash
git -C C:/Users/X1/Projects/Canopy worktree add --detach C:/tmp/ledger-audit-20261207b 539711ea
cd C:/tmp/ledger-audit-20261207b
python cost.py 4778368f 8d44a973 06b0880a 5d2ffeba 0b1b0fc5 \
    a165fa83 12d7bfc9 539711ea 45f17c87 1da491c7 c5c8e469 db9c9c98 7baf991b
python gatetotal.py 12d7bfc9^1 12d7bfc9
python tools/qa/pin_refresh.py check          # 48 pins: 48 match
python -m unittest tests.test_c100_dock_intent_wiring tests.test_native_display_response
```

`cost.py` is the repository's own function, not a re-implementation:

```python
# cost.py <sha>... — collect_suite_cost over tests/ exported from each commit
import subprocess, sys, tempfile, shutil
from pathlib import Path
sys.path.insert(0, ".")
from tests.test_c100_suite_duration_budget import collect_suite_cost, budget_violations
for sha in sys.argv[1:]:
    d = Path(tempfile.mkdtemp())
    p1 = subprocess.Popen(["git", "archive", sha, "tests"], stdout=subprocess.PIPE)
    subprocess.run(["tar", "-x", "-C", str(d)], stdin=p1.stdout, check=True)
    p1.wait(); c = collect_suite_cost(d)
    print(sha, len(c.modules), c.total_code_lines, c.total_test_methods,
          budget_violations(c))
    shutil.rmtree(d, ignore_errors=True)
```

`gatetotal.py` does the same export (`tests/` plus
`tools/ci/module_timings.json`) and prints
`estimated_timings(dir) → (path, unmeasured, total)`.

The shas `0f5b465d` and `a4b66250` are exported with `git archive` and the one
module run on each; `cargo test --locked` runs in `rust/canopy-launch-capi`.
