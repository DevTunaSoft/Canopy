# Banned and quarantined tests: audit (2026-12-06)

Base: `a32503bc` (`Merge pull request #1217`), the trunk this lands on. The
audit was first written against `06b0880a`; every figure below was re-derived
on `a32503bc` on 2026-12-07, in a worktree with trunk merged in and only this
change applied on top. Section 5 lists each re-derived figure and the command
that produced it, and marks the things that could not be re-run here.
Host: Windows 11, Python 3.14.9.

Trigger: a budget unit reported

```
BANNED tests/test_c100_settings_panel_keyboard.py ['#1044']
```

## 1. Where the ban list actually lives

There is no banned/quarantined module list in this repository.

| search | result |
|---|---|
| `git ls-files \| grep -iE 'banned\|quarantin\|skip_manifest'` | only this document's own path; no module, list or manifest |
| `git grep -n "BANNED"` at `a32503bc` | only `desktop_entry_staging._BANNED` (a character blacklist) and manifest-token tuples; no test module is named |
| `git grep -n "LOAD_SENSITIVE"` at `a32503bc` | prose only (`README.md`, `CONTRIBUTING.md`, `docs/QUALITY.md`, two evidence docs; each says the list is empty) plus the gate's tests; **no table assignment remains** |
| `find` for `*banned*`, `*quarantin*`, `*skip*manifest*` | only this document's own filename; no roster, manifest or module |

So `BANNED <module> ['#1044']` is emitted by the caller's budget unit, keyed
on the open pull request rather than on a file the suite can read. "Lifting
the ban" therefore means scheduling the module; that is what the probes below
do. The verdict is a coordination flag, not a suite exclusion: the module runs
on trunk today.

Two related names from the task do not exist as files here. There is no
`expected-source-missing` marker: that shape is a runtime `skipTest` whose
reason names the absent source or PR (section 3.3). The only roster in the
tooling is the pin audit's `GAP` roster (`tools/qa/pin_audit.py` and
`tests/test_c100_pin_audit_live.py`), 24 entries on `a32503bc`, all of which
describe non-recomputed *pins*; it names no test module.

The suite's own exclusion mechanisms at this commit are exactly these:

1. two unconditional `@unittest.skip(...)` decorators (R3/R4, section 3.2);
2. one runtime `skipTest` whose reason names an open PR (#1003, section 3.3);
3. host-capability skips (symlinks, POSIX mode bits, `node`, `bash`, a Qt
   toolchain, a private D-Bus harness). These are facts about the machine,
   named at run time; they are not a quarantine (section 3.6);
4. `check_foundation`'s "never executed" check, which has no roster and fails
   closed (section 3.7).

## 2. Register

| module | ban mechanism | reason (quoted) | still broken? | revived / kept | proof |
|---|---|---|---|---|---|
| `tests/test_c100_settings_panel_keyboard.py` | external budget unit: `BANNED ... ['#1044']`; no in-repo entry | #1044 is OPEN and must edit one assertion: trunk pins `parts.join(", ")`, the PR's cross-panel reconciliation uses `parts.join(" — ")` | **No.** 33/33 pass on `a32503bc`; the module fails only if the PR's corrected separator is applied without its test edit | **Kept, justified** + comment at the assertion | `Ran 33 tests ... OK`; 3 mutation probes each FAIL (section 3.1) |
| `test_c100_overlay_arbitration.RuleDecisionPendingTests.test_rule3_decided_focus_never_targets_the_window_root` | `@unittest.skip("RULE_UNDECIDED R3: base can focus contentItem (4 sites)")` | owner rule undecided; debt pinned in `RULE_DEBTS["R3_ROOT_FOCUS_FALLBACK"]` | **Yes.** Unskipped: `AssertionError: 'contentItem.forceActiveFocus' unexpectedly found` | **Kept, justified** + comment | unwrapped call fails on `a32503bc` |
| `test_c100_overlay_arbitration.RuleDecisionPendingTests.test_rule4_decided_every_open_entry_is_idempotent` | `@unittest.skip("RULE_UNDECIDED R4: launcher open unguarded")` | owner rule undecided; debt pinned in `RULE_DEBTS["R4_UNGUARDED_LEGACY_OPEN"] = ["launcher"]` | **Yes.** Unskipped: `AssertionError: False is not true : LauncherOverlay.qml:539` | **Kept, justified** + comment | unwrapped call fails on `a32503bc` |
| `test_c100_badge_document_writer.…test_refusal_tokens_match_the_compiled_watcher_when_present` | runtime `skipTest` (expected-source-missing) | `"the badge publisher (#1003) is not on this base"`; #1003 is OPEN | **Yes, by design.** `NotificationBadgePublisher` is absent from `main.cpp`; the token comparison has no subject | **Kept, justified**; auto-lifts when #1003 lands | `50 tests, 4 skipped` (3 POSIX + this); `publisher_present False` |
| `test_c100_badge_tick.…test_serialisation_and_absence_match_the_writer` | `@skipIf(BADGE_DOCUMENT is None, "badge_document (#1006) is not on this base")` | #1006 merged 2026-12-04 | **No.** Skip is dead: `badge_document.py` exists | **Revived by the merge**; no edit needed | `Ran 46 tests ... OK`, zero skips |
| `test_c100_overlay_unbound_claims` (ADR live checks, 2 tests) | runtime `skipTest` if `docs/decisions/ADR-0004-overlay-order.md` is absent | `"PR #925 ... is not merged"` | **No.** #925 merged 2026-12-04; the ADR exists | **Revived by the merge** | `Ran 24 tests ... OK`, zero skips |
| `test_classic_quick_controls_a11y.ReadOnlyRowAnnouncementTests` | runtime `skipTest` if the overlay still merges status and disclosure | `"overlay still merges status and disclosure (the pre-#1012 panel)"` | **No.** #1012 merged 2026-12-05; guard is false | **Revived by the merge** | `Ran 30 tests ... OK`, zero skips |
| `test_classic_quick_controls_state.…test_row_sentence_table_matches_the_host_state` | runtime `skipTest` if an observed row still reads `unavailable` | `"an observed denied row still reads UNAVAILABLE; the read-only row state lands with PR #1012"` | **No.** Guard is false on `a32503bc` | **Revived by the merge** | `Ran 56 tests ... OK`, zero skips |
| `test_c100_launcher_runtime_catalog`, `test_c100_acceptance_run_script`, `test_c100_acceptance_script_contract_capture.StubCaptureTests` | `LOAD_SENSITIVE_MODULES` / `LOAD_SENSITIVE_CLASSES` in `tools/check_foundation.py` (older bases only) | fixed timeouts changed outcome between an idle and a busy host (#1125) | **No.** Both tables are removed at `a32503bc`; the gate asserts they are empty and treats these units as ordinary product failures | **Revived by conversion** | `grep` finds no assignment; `test_c100_foundation_gate_sharded`: `Ran 40 tests ... OK` |
| all discovered test ids | `check_foundation.evaluate_shards` "never executed" check | an id discovery holds but the run did not execute, with no `setUpClass` skip | **No roster.** The check fails closed and names up to 10 ids | **Mechanism documented**, not a list | gate tests assert both the failing and the zero case (section 3.7) |

## 3. Per-entry evidence

### 3.1 `test_c100_settings_panel_keyboard.py` and #1044

`#1044` (`fix(classic): reconcile the two status panels' sentences, volume
detail and row names`) is **OPEN**, based on
`integration/canopy-plasma6-20261127`, and carries eight files. On its older
base the PR's diff shows `tests/test_c100_settings_panel_keyboard.py` as a new
file (+324); trunk already carries it (`f4d9dea`). Relative to trunk the PR
changes exactly one assertion:

```diff
-        self.assertIn('parts.join(", ")', name)
+        self.assertIn('parts.join(" — ")', name)
```

The PR's copy also re-adds a local `function_block`, because its base predates
`tests/qml_source_support.py`; a rebase onto trunk keeps the shared import. No
other assertion differs.

The PR body explains why: its new cross-panel gate
(`tests/test_c100_cross_panel_sentences.py`, from #1036, also unmerged)
requires both panels to join a row's parts identically, and quick controls
uses the em dash. On `a32503bc`:

* `prototype/classic/SettingsPanel.qml` still returns `parts.join(", ")`
  (line 740);
* `QuickControlsOverlay.qml` has no `rowAccessibleName` on trunk;
* `tests/test_c100_cross_panel_sentences.py` does not exist.

The separator contract that makes the comma wrong exists only inside the open
PR stack. The module is therefore not certifying a defect on trunk; it pins
the trunk's actual separator, and the PR updates the assertion in the same
commit that changes the QML. The `BANNED ['#1044']` entry is a correct
attribution and a stale exclusion at the same time: the module is green and
should be scheduled.

Proof, on `a32503bc` with this change applied:

```
python -m unittest tests.test_c100_settings_panel_keyboard
Ran 33 tests in 0.042s
OK
```

Three mutation probes, each applied to `SettingsPanel.qml`, run against one
named test, then restored to the original digest
`7003326f30c7debb9dfd68205009dfe0c93d13cfdff0618d490cc4c8b22fb6ae`
(the digest moved from `3a5496f8…` when trunk added two lines to the panel
after `06b0880a`; the probes were re-run on the new bytes):

| probe | mutation | result |
|---|---|---|
| row tab stop | all 4 `activeFocusOnTab: true` → `false` | `FAIL: test_every_domain_row_is_a_tab_stop`, `FAILED (failures=1)` |
| Escape binding | delete `Keys.onEscapePressed: settingsPanel.closePanel()` | `FAIL: test_the_panel_is_dismissable_without_a_pointer` |
| #1044 separator | `parts.join(", ")` → `parts.join(" — ")` | `FAIL: test_the_name_is_domain_then_badge_then_sentence` |

The third probe is the exact #1044 delta: it shows both why the PR must touch
this file and that the module genuinely observes the join. The assertion now
carries a comment naming #1044 and this register, so the coupling is visible
instead of folklore.

### 3.2 R3 and R4: skipped by owner decision, not by accident

The class docstring states the contract: *"Tests for the stronger rule.
Enable each when the owner decides it. They are skipped, not expected
failures: an expected failure would turn into a suite failure the day the
rule is fixed."* The debt is pinned in the same module:

```python
RULE_DEBTS = {
    "R3_ROOT_FOCUS_FALLBACK": {"quick_controls": 2},
    "R4_UNGUARDED_LEGACY_OPEN": ["launcher"],
    ...
}
```

and a **running** test,
`Rule4IdempotenceTests.test_rule4_named_rule_debts_are_exact_and_closed`,
asserts those exact debts still exist. A silent fix therefore fails the suite
even while the decided test is skipped; the skip is not an unpoliced hole.

Lifting each skip (calling the undecorated function on `a32503bc`):

```
test_rule3_decided_focus_never_targets_the_window_root
  UNSKIPPED-FAIL AssertionError 'contentItem.forceActiveFocus' unexpectedly found
test_rule4_decided_every_open_entry_is_idempotent
  UNSKIPPED-FAIL AssertionError False is not true : LauncherOverlay.qml:539
```

The line moved from `:533` as `LauncherOverlay.qml` changed upstream; the
assertion is the same one and it still fails.

The cause is present; reviving would be a product focus decision (change
`QuickControlsOverlay` release/close and the launcher's open guard), not a
test repair. Kept, with a comment naming the ledger test and this register.

### 3.3 #1003: a self-lifting source check

`test_refusal_tokens_match_the_compiled_watcher_when_present` is a drift guard:
*if* the C++ publisher is present, its reason tokens must match Python's. The
publisher is not on trunk (`NotificationBadgePublisher` is absent from
`prototype/classic/main.cpp`), so the test skips with the PR named. That is
the intended shape of an `expected-source-missing` entry: the guard cannot
weaken, and it starts checking by itself when #1003 lands. #1003 is **OPEN**
(2026-12-06). Kept.

### 3.4 Entries already revived by merges

| entry | PR | state | evidence on `a32503bc` |
|---|---|---|---|
| `test_c100_badge_tick` serialisation test | #1006 | MERGED 2026-12-04 | `canopy_features/notifications/badge_document.py` exists; `Ran 46 tests ... OK`, zero skips |
| `test_c100_overlay_unbound_claims` ADR checks | #925 | MERGED 2026-12-04 | `docs/decisions/ADR-0004-overlay-order.md` exists; `Ran 24 tests ... OK`, zero skips |
| both `test_classic_quick_controls_a11y` / `_state` guards | #1012 | MERGED 2026-12-05 | both conditions false; `30 + 56 tests, OK`, zero skips |

No edit was needed for these; the conditional `skipTest` remains as a
fail-safe for a checkout that lacks the merged bytes.

### 3.5 `LOAD_SENSITIVE` is gone at this base

`tools/check_foundation.py` at `a32503bc` has no `LOAD_SENSITIVE_MODULES` or
`LOAD_SENSITIVE_CLASSES` assignment. The gate's own contract test pins that
state:

```python
def test_no_production_unit_is_listed_as_load_sensitive(self):
    self.assertEqual(cf.LOAD_SENSITIVE_MODULES, {})
    self.assertEqual(cf.LOAD_SENSITIVE_CLASSES, {})
    ...
    for converted in ("test_c100_launcher_runtime_catalog",
                      "test_c100_acceptance_run_script",
                      "test_c100_acceptance_script_contract_capture.StubCaptureTests"):
        self.assertNotIn(converted, text,
                         "a converted unit must not be excused as load")
```

`python -m unittest tests.test_c100_foundation_gate_sharded` → `Ran 40 tests
... OK`. The three units named in older reports were converted to ordinary
product failures; a stale report that still lists them is reading an older
tree (the local pre-audit branch `3508fa40` still carried the table). The
prose agrees: `README.md:111`, `CONTRIBUTING.md:91` and `docs/QUALITY.md:138`
each say the list is empty and name the converted units.

### 3.6 Capability skips are not quarantines

The remaining skips are host facts, each named at run time: symlink creation
denied, POSIX mode bits absent on Windows, `node` not installed, `bash`
missing, no Qt 6 C++ toolchain, no private D-Bus harness, no
`CANOPY_CLASSIC_BINARY`. They gate a real assertion on a capability the
machine lacks; none of them hides a module from the suite. Every
issue-referenced skip is enumerated in section 2; a capability skip is named
in the run-time `skipped '<reason>'` line of the module that carries it.

### 3.7 "Never executed" fails closed and has no roster

`tools/check_foundation.py` (`evaluate_shards`, line 1119 at
`a32503bc`) compares the ids discovery holds with the ids the shards executed:

```python
missing = [test_id for test_id in discovered if test_id not in executed]
uncovered = [test_id for test_id in missing
             if not any(test_id.startswith(owner + ".") for owner in excused_classes)]
if uncovered:
    verdict.problems.append(
        f"{len(uncovered)} discovered test(s) never executed and no setUpClass skip "
        f"covers them: {shown}{more}")
```

There is no static list to audit: the gate names the ids at run time and fails.
`tests/test_c100_foundation_gate_sharded.py` pins both directions (`2
discovered test(s) never executed` → FAIL; `0 never executed` → pass). The
full gate was **not** run for this audit: `python tools/check_foundation.py`
takes the repository integrator lock and runs the whole sharded suite, and the
task forbids taking that lock on a saturated host. Every module audited here
was executed directly, and each collected id either ran or skipped with a
named reason.

## 4. Accounting and reproduction

* **Budget**: `python -m unittest tests.test_c100_suite_duration_budget` →
  `Ran 16 tests ... OK`. `collect_suite_cost()` on this tree reports 609
  modules, **10,625 / 10,630** test methods and **95,819 / 95,884** code
  lines — 5 methods and 65 lines of headroom, zero violations. This change
  adds eleven comment lines and no AST statement, so the count is the same as
  `a32503bc` without it.
* **Pins**: `python tools/qa/pin_audit.py check` → rc 0, **6 pin kind(s), 50
  pin(s): 50 match, 0 stale, 0 source-missing**. The wider inventory is 74
  pins — 50 recomputed by the audit and **24 rostered as not recomputed** (2
  `git-blob`, 16 `sha256`, 2 `text-sha256`, 3 `unverified`, 1
  `rendered-half-sha256`), each with a reason in
  `tests/test_c100_pin_audit_live.py`. No pin was touched by this change.
* **Skips**: no skip added or removed. R3, R4 and the #1003 guard remain; every
  other skip is a capability gate.
* **Files changed**: `tests/test_c100_settings_panel_keyboard.py` (comment),
  `tests/test_c100_overlay_arbitration.py` (comment), this document. No
  `.github/`, no `DockTile.qml`, no product QML, no pin, no merge.
* **Reproduce the inventory**:

```
python -m unittest tests.test_c100_settings_panel_keyboard
python -m unittest tests.test_c100_overlay_arbitration
python -m unittest tests.test_c100_badge_tick tests.test_c100_badge_document_writer
python -m unittest tests.test_c100_overlay_unbound_claims
python -m unittest tests.test_classic_quick_controls_a11y tests.test_classic_quick_controls_state
python -m unittest tests.test_c100_foundation_gate_sharded
python -m unittest tests.test_c100_suite_duration_budget
python tools/qa/pin_audit.py check
```

## 5. What was re-derived at `a32503bc`

Every figure that moved between the original audit base `06b0880a` and
`a32503bc`. The left column is what the original audit recorded on that base;
the right column is measured today on `a32503bc` with this change applied. The
command in the last column produced the new value.

| figure | value at `06b0880a` | value at `a32503bc` | command |
|---|---|---|---|
| discovered modules | 597 | **609** | `python -c "from tests.test_c100_suite_duration_budget import collect_suite_cost as c; s=c(); print(len(s.modules), s.total_test_methods, s.total_code_lines)"` |
| test methods | 10,544 / 10,630 | **10,625 / 10,630** | same |
| code lines | 95,769 / 95,884 | **95,819 / 95,884** | same |
| pin kinds / pins | 6 / 48 | **6 / 50** | `python tools/qa/pin_audit.py check` |
| pins matching | **48 of 48 match; 25 rostered as not recomputed** | **50 of 50 match; 24 rostered as not recomputed** | same (`Inventory:` line) |
| pin `GAP` roster entries | **25** | **24** | `python -c "import tests.test_c100_pin_audit_live as m; print(len(m.GAP))"` |
| `SettingsPanel.qml` digest | `3a5496f8…` | **`7003326f…`** | `sha256sum prototype/classic/SettingsPanel.qml` |
| `parts.join(", ")` line | 738 | **740** | `grep -n 'parts.join' prototype/classic/SettingsPanel.qml` |
| R4 unskipped failure site | `LauncherOverlay.qml:533` | **`LauncherOverlay.qml:539`** | undecorated call, see 3.2 |
| `docs/QUALITY.md` prose line | 75 | **138** | `grep -n LOAD_SENSITIVE docs/QUALITY.md` |
| `evaluate_shards` definition | ~1131 | **1119** | `grep -n "def evaluate_shards" tools/check_foundation.py` |

Two figures the 2026-12-06 draft stated loosely are corrected in that table.
It said `44 are recomputed and match, and the 3 unverified and 1 rendered-half
gaps are explicitly rostered`; re-running the same command on the same base
prints `48 pin(s): 48 match, 0 stale` and `Inventory: 73 pin(s) - 48
recomputed, 25 not recomputed (2 git-blob, 17 sha256, 2 text-sha256, 3
unverified, 1 rendered-half-sha256)`. So no pin was unmatched, and the roster
held 25 entries, not 4 — the draft had read the `unverified` and
`rendered-half-sha256` groups as if they were all the non-recomputed pins.
Both counts moved again on trunk, to 50 pins (all matching) and 24 rostered.

Module counts re-run one at a time at `a32503bc` with this change applied:

```
tests.test_c100_settings_panel_keyboard      Ran 33 tests ... OK
tests.test_c100_overlay_arbitration          Ran 32 tests ... OK (skipped=2)
tests.test_c100_badge_document_writer        Ran 50 tests ... OK (skipped=4)
tests.test_c100_badge_tick                   Ran 46 tests ... OK
tests.test_c100_overlay_unbound_claims       Ran 24 tests ... OK
tests.test_classic_quick_controls_a11y       Ran 30 tests ... OK
tests.test_classic_quick_controls_state      Ran 56 tests ... OK
tests.test_c100_foundation_gate_sharded      Ran 40 tests ... OK
tests.test_c100_suite_duration_budget        Ran 16 tests ... OK
```

Unchanged and re-checked: `LOAD_SENSITIVE_MODULES`/`LOAD_SENSITIVE_CLASSES`
are both `{}`; `NotificationBadgePublisher` still absent from `main.cpp`;
`QuickControlsOverlay.qml` still has no `rowAccessibleName`;
`tests/test_c100_cross_panel_sentences.py` still absent (`ls`); #1044 and
#1003 still OPEN (`gh pr view`). #1044 is now `CONFLICTING` against the trunk,
which is a rebase concern for that PR and does not change the register: the
assertion it must edit is still the one quoted in 3.1.

`tests/test_c100_overlay_arbitration.py` was reclaimed by #1242 (−9
statements). The hunk this change adds sits immediately above
`@unittest.skip("RULE_UNDECIDED R3: ...")` in `RuleDecisionPendingTests` and
still applies: `git diff a32503bc -- tests/test_c100_overlay_arbitration.py`
shows the six comment lines and nothing else, so no assertion was dropped or
rewritten in the reclaim.

**NOT_RUN, and why:**

* full `python tools/check_foundation.py` — takes the repository integrator
  lock and runs the whole sharded suite; the owner directive allows one test
  at a time through `onlyone.sh`, not the lock-taking gate. Three of its
  modules were run directly and are listed above.
* any Qt runtime or QML harness — this host has no Qt 6 C++ toolchain, so
  nothing here was executed in a running shell. Every QML claim is a source
  claim.
* guest VM — excluded by the directive.

The short answer to the trigger: `test_c100_settings_panel_keyboard.py` is not
a hole. It is a green 33-test source gate whose only coupling to an open PR is
one separator literal that #1044 edits in the same commit that changes the
separator. The external `BANNED` tag is stale; no in-repo list hides the
module, and the two decision-pending quarantines (R3/R4) are pinned by a
running ledger test and now carry their measured unskipped failures here,
while the #1003 guard lifts itself when its publisher lands.
