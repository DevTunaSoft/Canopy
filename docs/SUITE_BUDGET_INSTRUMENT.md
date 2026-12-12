# The suite growth ceiling: what it measures today, and the one decision left

Read-only analysis, first written 2026-12-09 and **corrected 2026-12-10** against
`integration/canopy-plasma6-20261127` at `566e8400` (the merge of #1290). No gate
constant was changed and no product or test file was moved. Two things are
carried: this document, and a **prepared, unapplied** patch
(`docs/evidence/suite-budget-duration-arm-20261210.patch`) that makes the
duration arm report what it claims to measure.

The 2026-12-09 draft was written against the collector's *narrow* scope and is
wrong in three ways that matter: the glob was `tests/test_*.py` (so
`tests/*_support.py` was free), the ceiling was 95,884 lines / 10,630 methods
(the 91,319/10,124 baseline at a 1.05 allowance), and the per-change tool it
proposed had not landed. All three moved. Every number below is re-measured at
today's scope with the gate's own functions.

The short answer is unchanged: **the measurement is defensible and the decision
was not** — but the measurement now covers the tree, and the decision that hurt
has been replaced by a tool nobody has wired up. What is left is one arm of the
instrument that cannot fire at all.

---

## 1. What the instrument measures today

Since #1290 the collector globs **every `tests/*.py`**, not `tests/test_*.py`:

```python
def collect_suite_cost(root: Path | str = ROOT) -> SuiteCost:
    """Measure every ``tests/*.py`` module under ``root`` plus timings."""
    root = Path(root)
    modules = tuple(module_cost(path) for path in sorted((root / TESTS_DIRNAME).glob("*.py")))
```

That is the point of #1290: there is no zero-cost bucket left in `tests/`, so
moving harness code into `tests/*_support.py` prices it instead of hiding it. The
tree it prices today is **653 modules: 635 `test_*.py` plus 18 support modules
holding 1,922 statement lines and zero test methods.**

The measured quantity is unchanged: the number of distinct source lines, across
those modules, that begin an `ast.stmt`. Nothing is imported, executed or timed.

```
97,685 counted lines  / 10,522 test methods     (BASELINE_CODE_LINES / BASELINE_TEST_METHODS)
99,638 ceiling        / 10,732 ceiling          (int(baseline x GROWTH_ALLOWANCE), allowance 1.02)
 1,953 free           /    210 free             at 566e8400
```

The large-module cap (200 methods, budget zero) is unchanged.

One inaccuracy in the landed constant block, worth fixing where it lives rather
than in this document: the comment above `BASELINE_*` says the tree "is 97_521
lines / 10_469 methods as measured on `91db1910`". Those are `042eeec6`'s
numbers; `91db1910` measures 97,685 / 10,522, which is exactly the baseline. The
constants are right and the commit named in the prose is one merge early — the
same wrong-tree habit this document is about, in miniature.

### The 57:1 discount survives the scope change

A `def` is a statement, so a test method can never be cheap; expression nodes are
free, so a literal table is nearly free. Measured with the collector:

| form | counted lines | test methods | assertions executed |
|---|---:|---:|---:|
| 200 cases as 200 methods | 402 | 200 | 200 |
| the same 200 cases as one row table (7-line loop) | 7 | 1 | 200 |
| the same, minimal 6-line loop | 6 | 1 | 200 |

**57:1, or 67:1 with the smallest loop.** This is still the mechanism behind
#1282 (−85, row tables) and half of #1284 (−200, folded tables), and it is why
"write the cases as data" is the cheapest honest answer the instrument rewards.

### What the scope change did to the rest of the picture

`tests/*_support.py` costs 1,922 lines now (2.0 % of the ceiling), which is what
#1290 paid for when it tightened 1.05 → 1.02. Anyone quoting the old 95,602 is
quoting a tree the gate no longer sees.

Rewarded and punished, with the support row corrected:

| rewarded | punished |
|---|---|
| folding sibling methods into `subTest` row tables | writing one method per case |
| deleting test code | adding a test for a new behaviour |
| consolidating nine copies of a helper into one shared module | moving a helper into `tests/*_support.py` (now priced) |
| moving a reader/printer to `tools/` (outside the glob) | keeping a parser/fixture builder beside its test |
| splitting modules below 200 methods | a fixture that builds a real repository, database or VM |

The judgement the counter cannot make is unchanged: #1044 moved its QML reader
out of the counted tree to `tools/qa/qml_js_lexer.py` (it asserts nothing, names
no test) and, in the same body, refused the adjacent move into
`tests/*_support.py` as a "measurement dodge". Both were right, and only a reader
can tell them apart.

### How much of the count is not tests, at today's scope

Re-measured over all 653 modules (the old 58/42 split was narrow-scope):

| bucket | statements | share |
|---|---:|---:|
| inside a `test_*` function body | 55,720 | 57.0 % |
| inside `setUp`/`tearDown`/`setUpModule` and friends | 1,739 | 1.8 % |
| inside any other function/method | 15,521 | 15.9 % |
| module level, class bodies and `def`/`class` headers | 24,705 | 25.3 % |
| **reachable from a test through the module's own call graph** | **69,463** | **71.1 %** |

So 28.9 % of the priced tree (28,222 statements) is not reachable from any test
under a static reading, and a quarter of the ceiling is data tables, class bodies
and headers. #1287 quoted 30.8 % for the same idea under a different split; the
definitions differ, the conclusion does not.

---

## 2. Where it produced a wrong decision, re-verified

The deltas below are exact: each is the landing merge's first parent against the
merge, so no trunk drift is attributed to the PR. Lines and methods are today's
scope at each revision; "free" is against today's ceiling, not the one in force
at the time.

| revision | role | lines | methods | free today |
|---|---|---:|---:|---:|
| `566e8400` | trunk today (#1290) | 97,685 | 10,522 | 1,953 |
| `91db1910` | merge #1295 (the #877 work); the baseline commit | 97,685 | 10,522 | 1,953 |
| `a4edc667` | after #1284 | 97,524 | 10,462 | 2,114 |
| `c46f64a5` | before #1284 | 97,724 | 10,494 | 1,914 |
| `042eeec6` | trunk when #877 was measured | 97,521 | 10,469 | 2,117 |
| `adb1102` | #877 head | 97,746 | 10,483 | 1,892 |
| `c9214e80` | #1044 merged head | 97,790 | 10,469 | 1,848 |
| `754fdcbb` | #1284 "commit tested" | 97,524 | 10,462 | 2,114 |

### 2.1 A feature PR was refused four times, and paid with someone else's tests

#1044 adds two test modules (+199 and +59) and fixes three cross-panel
disagreements. Its delta is **+266 lines / +7 methods** — confirmed by the landed
growth tool (§3). Under the ceiling then in force (95,884) it landed 16 lines
from the wall, after four refusals and two reclaim PRs (#1282 −85, #1284 −200)
merged the same day. Under today's ceiling the same change has 1,848 lines of
room.

The defect was never the price; it was that the price was paid in *someone
else's test shape* — 285 statements of folding and deletion across a dozen
unrelated modules before a bug fix could land. Those reclaims were worth doing.
They were not worth doing as a toll.

### 2.2 The reclaim PR published headroom that did not exist

#1284's body claimed `95,474 statement lines / 10,451 methods, 410 lines free`
at `754fdcbb`. That commit measures 95,602 / 10,462 under the glob in force that
day (97,524 / 10,462 today) — **128 lines and 11 methods that were not there**,
published inside the PR whose job was to find headroom. Its `tests/` tree is
byte-identical to `a4edc667`, so the −200 delta was right and the absolute figure
was measured on a tree that was not landing. This is the same failure the brief
names.

### 2.3 A fold was worth one statement because the module's cost is fixtures

#877 (landed as #1295, **+225 / +14**) adds a pin-advance feature and a
205-statement test module that builds real git repositories and staged packages.
Its own body says why folding does not pay there: a row carrying a lambda body
has no statements of its own, so folding a sibling returns only the `def` it
replaced — "this module's cost is fixture setup, not repetition." It landed 60
lines from a 95,884 wall.

### 2.4 The gate became a work stream, and the well is dry

Twenty PRs whose stated purpose was to move this number, merged 2026-12-06 to
2026-12-09:

```
1200 1216 1239 1240 1241 1242 1243 1247 1249 1253
1254 1257 1266 1267 1270 1275 1276 1281 1282 1284
```

#1282 records the exhaustion: the sibling-method veins are "already mined" and
"a second method fold pass would have had to invent a difference to fold on".
The measurement agrees: 10,524 test functions carry **9,698 distinct normalised
shapes (92.2 %)**, and the whole duplicated mass is **2,280 statements — 2.3 %**
of the ceiling, largest group 23 copies of a one-statement body. There was never
more than about 2 % to reclaim this way.

### 2.5 A dirty tree moves the number, but the margin now absorbs it

The shared checkout carries four modified test modules and measures 43 lines
below its own `HEAD`. At today's 1,953-line margin that is a *quoting* hazard —
every human number in a PR body can be off by more than a small PR's delta — not
a gate hazard. At the 16-line margin #1044 landed on, it was a gate hazard. The
gate itself is not fooled (CI checks out clean).

### 2.6 The duration arm cannot fire — and not only because the file is missing

The module is named `suite_duration_budget`. It reads
`tools/ci/suite_timings.json`; that file does not exist. With no file,
`measured_serial_seconds` is `None`, `MAX_SERIAL_SECONDS = 2,400` cannot be
violated, and the estimate (10,522 methods × 0.26 s = **2,735.7 s**) is
explicitly never asserted.

Meanwhile the repository commits per-module costs that the shard balancer uses:
`tools/ci/module_timings.json`, 592 entries (2 stale), import + load + run,
measured by `tools/ci/measure_module_timings.py`:

* **3,946.7 s = 65.8 min serial** across the 590 modules it covers; 63 modules
  are unmeasured and can only add;
* against `MAX_SERIAL_SECONDS = 2,400` that is **64 % over**, and 2.5× the
  26-minute figure the module's own docstring derives 0.26 s/test from.

The second defect is the one nobody has written down: **the reader and the
writers disagree about the key.** `run_tests_sharded.py --timings-out` — the only
writer `TIMINGS_RELPATH` names — emits module stems (`test_foo`), because
`discover_modules` returns `p.stem`. The reader looks up `module.name`, which is
`test_foo.py`. So a committed `suite_timings.json` produced by the documented
writer would still yield `timing_coverage = 0` and `measured_serial_seconds =
None`. Verified with the real collector on a fixture tree:

```
key='test_a'     coverage=0 measured=None
key='test_a.py'  coverage=1 measured=10.0
```

Committing the file would not make the arm honest. The arm has never been
connected.

---

## 3. What landed, and the gap it left

#1290 landed `tools/qa/suite_growth.py` (172 lines): per-change delta between two
revisions, read from the object database with `git ls-tree` / `git show`, never a
checkout. Its real output for #1044:

```
base a4edc667977d  head c9214e80723b
  delta methods  module
   +199      +6  test_c100_cross_panel_sentences.py (0 -> 199)
    +59      +1  test_c100_settings_host_status_rows.py (0 -> 59)
     +6      +0  test_classic_quick_controls_a11y.py (392 -> 398)
     +1      +0  test_c100_state_reachability_wiring.py (183 -> 184)
total: +266 statements, +7 test methods
limit 0: within
```

Landed deltas, from the tool's own counters: #1044 **+266 / +7**, #877 **+225 /
+14**, #1282 **−85 / 0**, #1284 **−200 / −32**, #1287 **−440 / 0**.

Three limits on what that fixes:

1. **Nothing calls it.** No workflow and no test module reference it, and until
   this change no document did either. It is a tool a reviewer has to know about.
2. **It duplicates the gate's counters instead of importing them.** The two agree
   today — verified module-by-module at every revision measured for this
   analysis — but nothing pins that, and the gate's `module_cost` is the
   definition of a counted line.
3. **It has no ancestry guard, so it reports trunk drift as a PR's own growth.**
   #1282's branch merged the trunk into itself before landing; measured from its
   merge-base (`--base c7f07dff --head 98c18f7f`) the tool reports **+595**, while
   the merge that actually landed moved the tree **−85**. The tool is exact only
   when the base is the trunk the branch was rebased onto, and it says nothing
   when it is not. That is §2.2's failure mode moved from the absolute to the
   delta; it is why a per-change figure must be quoted from the landing merge.

None of this is a reason to wire it as a blocking gate now. Its default
`--limit 250` is *below* #1044's +266 — the feature change this analysis says the
ceiling wrongly refused would be refused again by the replacement's default, and
six PRs are in flight against the current numbers.

---

## 4. Recommendation — one, and it is still open

**Make the duration arm honest.** Everything else this analysis recommended has
either landed or been overtaken: the zero-cost bucket is closed, the per-change
measurement exists, and the ceiling was re-baselined to the measured tree. The
duration arm is the one part of the instrument that asserts nothing about the
property in its name while committed data says that property is 64 % over
budget.

The prepared patch
(`docs/evidence/suite-budget-duration-arm-20261210.patch`, **unapplied**) does
three things and changes no ceiling:

* reads `tools/ci/module_timings.json` when `suite_timings.json` is absent, and
  records which file it used in `timings_note`;
* normalises timing keys to module stems on read and lookup, which is the format
  both writers emit — this is the defect in §2.6;
* reports the measured total through `SuiteCost.measured_serial_seconds` and
  gates the failure behind one constant, `SERIAL_CEILING_ENFORCED = False`
  (mirrored as `Budget.enforce_serial_seconds`), so no tree turns red while the
  owner decides.

Measured with the patch applied: `3,946.7 s`, coverage `590/653`, note names
`tools/ci/module_timings.json`, and `budget_violations()` is still empty. It costs
**+25 counted lines / +3 methods** (97,710 of 99,638; 1,928 free), and its test
module passes: `Ran 19 tests ... OK`.

### The owner decision it waits on

`MAX_SERIAL_SECONDS = 2,400` was derived from a 26-minute estimate of a suite
that the committed data now says takes 65.8 minutes serial. The owner has to pick
one:

* **re-baseline the seconds ceiling on the measured data** (the patch's constant
  flips to `True` in the same change), or
* **accept that duration is a report, not a budget**, and delete or rename the
  constant so the module's name stops promising an assertion it does not make.

Flipping `SERIAL_CEILING_ENFORCED` without that decision fails every tree,
including the six already in flight; that is why the patch ships it `False` and
says so in the comment above it.

### What is deliberately not recommended

* **No new enforcement on the AST ceilings.** Six PRs are sized against
  97,685 / 99,638 today. #1296 quotes `97,700 / 99,638 (1,938 free)` and is
  right. #1003 still reports `10,675 > 10,630 (over by 45)` and #898 still
  reports "10 statements of headroom" — both were true against the pre-#1290
  ceiling (95,884 / 10,630) and are stale now: the widening gave that work more
  room, not less. Tightening anything today would refuse review that already
  passed.
* **No blocking per-change gate.** The tool exists; the limit is an owner
  decision, and its default is below the feature change that motivated it.

### Risks, stated plainly

* Reporting 3,946.7 s in `timings_note` makes every reviewer see a number 64 %
  over the ceiling. That is the point, but it will be quoted as a regression
  claim unless the note or this document says the ceiling is the stale half.
* Per-module sums are not wall clock and vary across hosts; the patch asserts
  nothing about them, so a refreshed `module_timings.json` can move the reported
  total by hundreds of seconds without anything failing. That is honest for a
  report and would not be honest for a gate.
* `module_timings.json` is refreshed on a different cadence than this gate, so
  the reported total goes stale silently. The note names the file, not its date.

---

## Reproduction

```bash
python -m unittest tests.test_c100_suite_duration_budget -v   # 19 tests with the patch applied
python tools/qa/suite_growth.py --base a4edc667 --head c9214e80 --limit 0
python tools/qa/suite_growth.py --base c7f07dff --head 98c18f7f --limit 0
```

Totals per revision, the bucket split, the reachability pass and the duplication
scan were produced by the scripts left in `scratch/` (`rev_count3.py`,
`audit2.py`, `deltas.py`); they read the tree or the object database and write
only their own JSON. The patch applies with `git apply --check` to `566e8400`.
