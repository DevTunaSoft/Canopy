# Claim-checker error rate against 30 merged PRs — 2026-12-06

Status: **measurement only**. Nothing in `tools/qa/pr_claim_check.py` or
`tools/check_foundation.py` changes in this PR; the two recommendations at the
end are for separate PRs. Doc-only: no product code, no `.github/`, no
`DockTile.qml`, no pin file.

Base: `45f17c87`. Checker measured: `tools/qa/pr_claim_check.py` in this
worktree at that commit (907 lines — the post-#1179 copy). The harness around
it: `tools/check_foundation.py:428-476`.

> A stale copy matters. The working checkout at `C:/Users/X1/Projects/Canopy`
> carries a 870-line `pr_claim_check.py` that predates #1179 and still reads
> `10,455 test methods` as `455 tests`. Every number below comes from the
> 907-line trunk copy; running the other copy reproduces the fixed bug.

## What was run

Corpus: `gh pr list --state merged --limit 30 --json number,title,mergeCommit,body`
→ **#1199 … #1162**, the 30 most recent merges on trunk. All 30 merged on
2026-12-06 between 10:28 and 23:58 UTC.

> `gh pr list` orders by **creation**, not by merge. Running the command as
> written returned #1194…#1161 — a contiguous block that silently omits
> #1199, #1196 and #1189, all merged inside the last half hour of the window,
> and includes #1166, #1163 and #1161, which merged nine hours earlier. The
> corpus here is sorted by `mergedAt` descending across the 40 merged PRs in
> #1155–#1199; anyone re-running this should sort, not trust the flag.

Each body was measured twice, because the tool has two modes and they do not
agree:

| mode | invocation | observables |
|---|---|---|
| **CLI** | `python tools/qa/pr_claim_check.py <n> --json` | pull request, check runs at head, up to 3 job logs |
| **Gate** | `check_foundation.check_pr_claims(env)` with `PR_CLAIM_CHECK_BODY` | the body only — **no check runs** (`check_foundation.py:453-458`) |

The gate mode is the one the repository runs. `_observations()` builds
`checks: []`, `test_counts: []` (`check_foundation.py:409-425`), so every
`CHECK_GREEN` and `TEST_COUNT` claim is `UNVERIFIABLE` there by construction,
and `:471-475` prints `SKIP: pr-claim-check: reason=claims=N but none could be
checked from the available observations (N unverifiable)`.

## Verification oracle

"Right or wrong" is decided against the tree at the PR's own head, not against
the author's word:

- **Per-module counts** — `count_test_methods` from
  `tests/test_c100_suite_duration_budget.py`, run over
  `git archive <head> tests` for each PR head. This is the same AST count the
  repo's budget gate uses, so a body's "40 tests" is checked against the 40
  test methods that exist at that commit.
- **Commit lines** — `git merge-base --is-ancestor` between the named commit
  and the merged head, plus `rev-list --count` for the distance.
- **Check state** — the check runs the CLI already read at head.

A method count is not a run count where a module has a collection error: PR
#1191's `probe_consumption` reports `69 tests, 1 setUpClass error` against 77
methods, and `notification_compose` reports `0 run` against 24. Both are
recorded as the body states them and counted as true. Where the two differ and
the body does not explain it, the row is marked undecided.

Snapshot note (re-anchored at the exact integration head `7a777aa3`): the
`notification_compose` "0 run against 24" row is the 2026-12-06 observation;
the module has **25** AST test methods at that head, re-derived from the HEAD
blob. The other row in this paragraph is left as written. No test was run and
no pass, CI or guest verdict is claimed here.

## Headline

58 claims over 30 PRs: **21 MATCH, 12 CONTRADICTED, 25 UNVERIFIABLE**.
40 verdicts are sound. 18 are not.

| question | answer |
|---|---|
| How often does it fabricate? | **9/58 claims (15.5%)**, in **6/30 PRs** |
| How often does it miss? | **10/30 PRs (33.3%)** carried a false statement; **0 of 10 reported** |
| How often does it abstain? | **25/58 claims (43.1%)** — 22 legitimate, 3 on invented claims |
| Is a CONTRADICTED verdict trustworthy? | **0 of 12 correct.** 6 refute a true claim, 3 refute a claim nothing can decide, 3 are not claims at all |
| Does the gate catch any of it? | **No.** 30/30 produce no FAIL: 16 PASS, 14 SKIP |

The single most expensive number: in gate mode the checker emits **no
contradiction on any of the 30 bodies**. Every one of the 16 PASSes rests on
the `Commit tested:` line matching the head — the author pasted the head, the
tool confirms the author pasted the head — and `:476` treats that as a pass.
The 12 CLI contradictions all become `UNVERIFIABLE` because the gate supplies
no check runs, so the mode the repo runs cannot see the class of error the
CLI mode gets wrong.

## The 30 rows

`M/C/U` = MATCH / CONTRADICTED / UNVERIFIABLE from the CLI run. `gate` = the
harness outcome for the same body. `result` is my adjudication.

| PR | merge | head | M/C/U | gate | result |
|---:|---|---|---|---|---|
| 1199 | `8846111a` | `a1fe4ab1` | 2/0/0 | PASS | **fabricated** `CHECK_GREEN`; **missed** `Head:` 11 behind |
| 1189 | `cafcb266` | `cc69f36a` | 1/1/1 | PASS | **unsupported contradiction** (`162` — undecided) |
| 1196 | `8f9b3a60` | `19c2e8d9` | 0/0/0 | SKIP (NO_CLAIMS) | **missed** — `Full head:` 19 behind |
| 1194 | `7a083210` | `92f1300a` | 0/0/1 | SKIP (1 unverifiable) | **fabricated** `26 tests`; **missed** `Current head:` 12 behind |
| 1193 | `45f17c87` | `97523b17` | 1/0/0 | PASS | sound (SHA) |
| 1191 | `62bfd80b` | `9ab52410` | 2/4/13 | SKIP (19 unverifiable) | **4 false contradictions** (40, 43, 69, 52 all true); 2 MATCH and 13 abstentions right; **missed** `Final head:` 21 behind |
| 1190 | `6d890ef6` | `044d4788` | 0/0/0 | SKIP (NO_CLAIMS) | **missed** — `Final head:` 5 behind |
| 1188 | `cb7ee002` | `93010843` | 1/0/0 | SKIP (NO_CLAIMS) | **fabricated** `qt-evidence` green read out of a negation; **missed** `Head:` 2 behind |
| 1187 | `05686fef` | `0aada12f` | 1/0/0 | PASS | sound (SHA) |
| 1186 | `5b81429b` | `33401377` | 1/0/0 | PASS | sound (SHA) |
| 1185 | `997675ec` | `04c6bba8` | 0/0/1 | SKIP (1 unverifiable) | abstention sound (`3 tests` = 3 methods); **missed** `Head:` 25 behind |
| 1183 | `6a1a957f` | `9860f19f` | 0/0/0 | SKIP (NO_CLAIMS) | no confirmed error; 11 per-module rows in `N passed` form invisible |
| 1182 | `0cea58ff` | `dc7d11d7` | 1/0/0 | PASS | sound (SHA) |
| 1181 | `88ef6674` | `e09b3482` | 1/1/1 | PASS | **false contradiction** — `51 tests` = 26+9+16 methods, exactly |
| 1179 | `0f1827ca` | `ab775f2d` | 2/4/0 | PASS | **5 errors**: `58 tests` true and refuted; `42`, `1,234`, `cases=6099`, `9 test cases` read out of a quoted example block |
| 1178 | `ada10e57` | `bcfce979` | 0/0/0 | SKIP (NO_CLAIMS) | **missed** — `Final head:` **43 commits** behind |
| 1177 | `abb33f3d` | `078ef51a` | 1/0/0 | PASS | sound (SHA) |
| 1176 | `b182da01` | `222554cf` | 1/0/4 | PASS | sound (SHA + 4 true local counts, 33/16/14 verified) |
| 1175 | `606dcc54` | `8e84c38a` | 0/0/0 | SKIP (NO_CLAIMS) | no confirmed error; ratio tables (`24/33`, `51 tokens`) invisible |
| 1174 | `27e37277` | `0b233b51` | 0/0/0 | SKIP (NO_CLAIMS) | **missed** — `Final head:` 12 behind |
| 1173 | `20c31dec` | `83f5a373` | 0/0/0 | SKIP (NO_CLAIMS) | **missed** — `Current head:` 17 behind |
| 1172 | `f1bc61d7` | `7f903fdd` | 1/0/0 | PASS | sound (SHA) |
| 1171 | `f9bb4085` | `d6d4e0cd` | 0/0/0 | SKIP (NO_CLAIMS) | no confirmed error; `64 steps / 10 findings / 49 sound` does not add up — undecided |
| 1170 | `2793fc7f` | `2b92a638` | 0/0/1 | SKIP (1 unverifiable) | sound abstention (`30 tests` = 30 methods) |
| 1169 | `6b34b8d3` | `54c1f4e1` | 0/0/1 | SKIP (1 unverifiable) | **fabricated** — `5 tests` belongs to PR #1044 in a triage row |
| 1168 | `1187b995` | `439d3dbf` | 1/0/0 | PASS | sound (SHA) |
| 1167 | `ce214502` | `9b0ab96f` | 1/0/1 | PASS | **fabricated** — `14 tests` is #1156's drifted claim, quoted as a finding |
| 1164 | `f5173a1a` | `5e77a50e` | 1/1/0 | PASS | **unsupported contradiction** (`242 tests pass` — undecided) |
| 1165 | `4993b453` | `86ded7ea` | 1/1/1 | PASS | **unsupported contradiction** (`395` across 16 unnamed modules — undecided) |
| 1162 | `c62f3b49` | `e2555cec` | 1/0/0 | PASS | sound (SHA) |

## Every disagreement, with the sentence

### `false-claim` — the checker contradicted a claim that is true (6)

These are the worst class: the tool exits 1 and a lander stops.

**#1191, four of them.** The body runs every edited module and publishes the
result:

> All edited modules were run individually:
> | module | result |
> | `audio_volume_probe` | 40 tests OK |
> | `notification_closed_buffer` | 43 tests OK |
> | `probe_consumption` | 69 tests, 1 setUpClass error — see below |
> | `window_observer` | 52 tests OK |

At `9ab52410`, `count_test_methods` returns 40, 43, 77 and 52 for those four
modules. The body is right on all four (`69` ran of 77 because of the
setUpClass error it names). The checker refuted all four with "the largest
count the head printed was 39".

**#1181.**

> `tests.test_c100_no_conflict_markers`, `tests.test_c100_pin_kind_contract`,
> `tests.test_c100_suite_duration_budget`: 51 tests, OK.

26 + 9 + 16 = 51 at `e09b3482`. CONTRADICTED.

**#1179 — the fix PR for this tool, refuted on its own body.**

> `tests/test_c100_pr_claim_check.py`: 58 tests, all passing in this worktree.

58 test methods in that file at `ab775f2d`. CONTRADICTED.

### `false-claim` — the checker invented the claim (9)

**#1194** — a hyphen is not a noun boundary:

> `python tools/doctor.py --json` → 46 gates: 14 reached from a workflow,
> **26 tests-only**, 6 nothing

Claim extracted: `26 tests`. The body counts gate *reachability classes*.

**#1188** — a negation is not an assertion:

> A trigger-level `paths:`/`paths-ignore:` rule **does not make the check
> pass** — it stops the run existing, so the check is never reported and the
> PR is blocked permanently.

Claim extracted: `CHECK_GREEN qt-evidence … MATCH`. The sentence says the
opposite; `GREEN_NEAR` has no negation handling.

**#1199** — a description of the bug, read as this PR's status:

> `foundation` is a required check. On a body whose claims the job cannot
> observe, it printed a `SKIP` and **stayed green**

Claim extracted: `CHECK_GREEN foundation … MATCH`. The sentence describes the
defect the PR exists to fix — the gate staying green on an unobservable body.
This PR is the second of today's two checker fixes; the checker read its
description of the bug as a claim about its own head.

**#1179, four** — indented example blocks are quoted text, not claims:

> POSITIVE A wrong full-suite count is a claim: `'42 tests'` -> claimed=42 verdict=CONTRADICTED
> POSITIVE A thousands-separated count is read whole: `'1,234 tests'` -> claimed=1234 verdict=MATCH
> POSITIVE cases=N is a count: `'cases=6099'` -> claimed=6099 verdict=MATCH
> POSITIVE N test cases is a count: `'9 test cases'` -> claimed=9 verdict=UNVERIFIABLE

All four were extracted and judged; three were CONTRADICTED and one MATCHed
(the head happened to print 9). `_in_inline_code` only knows single backticks
and is not applied to `TEST_COUNT` anyway; indented blocks have no guard at
all. This is the same failure the PR was written to fix, one layer out: the
number is real, the *claim* is not.

**#1169** — another PR's number, in a triage row:

> | #1044 | stale, 6 conflicts; its premise gate (#1036) never landed; … |
> 6 conflicts in 2 QML panels **+ 5 tests**; drops `stateReadOnly`; moves 4 pins |

`_names_other_pr` guards `MERGE`, `CHECK_GREEN` and `GUEST_RUN`; it is not
applied to `TEST_COUNT`.

**#1167** — a drift finding, quoted as a claim:

> 52 claims **held**, 2 **drifted** (… **#1156 says 14 tests, 15 are
> collected**), 3 **false on the tr[ee]**

The sentence's whole point is that #1156's `14 tests` is wrong. The checker
recorded `14 tests` as this PR's claim and abstained on it.

### `missed-claim` — the body was wrong and the checker was silent (10)

Ten of 30 bodies state a head commit that is not the merged head. None was
reported; four of the ten returned `NO_CLAIMS`.

| PR | sentence | distance behind merged head |
|---:|---|---:|
| 1178 | `Final head: 936f13bcbddca5476151f6d364f2836f21d187ea` | **43 commits** |
| 1185 | `Head: 2da294cb61918d9af0f51ca986230a708f15ecc2` | 25 |
| 1191 | `Final head: fbc10c168673626f1407e99730bac9383463f347` | 21 |
| 1196 | `Full head: 3affaa473da6a4e7dfd14aeaa78c2ff2b84826da` | 19 |
| 1173 | `Current head: f808777b6c4f518da6a8dda9384094b316c0980d` | 17 |
| 1174 | `Final head: adc66cebad3b73aaa7ad1f0b4c5b2e1f2e8ba15d` | 12 |
| 1194 | `**Current head:** b4b52ea08073319501a2fa349725d8cf2d75ad29` | 12 |
| 1199 | `**Head:** b6ed54b64ae62373940ed1f8afe124a4b3cbd726` (two lines above `**Commit tested:** a1fe4ab1…`, the real head) | 11 |
| 1190 | `**Final head: 02eafce891de0b9b9a0f1f4129b0382782eddc2d** — this body is written against that exact commit` | 5 |
| 1188 | `**Head:** 1bbef944f0c7de74b8cbff455f16aedf5f59824b` | 2 |

#1178 is the sharpest: it says the body is written against an exact commit and
that every measurement in it belongs to that commit, while the merged head is
43 commits later. #1199 is the most ironic: it carries `Head: b6ed54b6` and
`Commit tested: a1fe4ab1` in adjacent lines, and only the second is the head.

The checker cannot see the class because `SHA_CLAIM`'s cue list
(`commit tested|tested commit|head commit|at commit|verified at commit|commit
under test`) does not contain `Final head:`, `Current head:`, `Full head:` or
a bare `Head:` — the four phrasings 10 of 30 authors actually used.

Two merged PRs record the same drift by hand, which is how a human notices it
and the tool does not. #1187 (a docs audit): "each name a final head that is
not the merged head (`936f13bc` vs `bcfce979…`, `f808777b` vs …)". #1189, the
ledger: "#1178 and #1173 each name a head that is not the merged head
(`bcfce979…` and `83f5a373…`); both rows carry the right sha now."

### `unverifiable-by-design` — abstention was the right answer (22)

22 claims were true and only one thing could have said so: the tree. All of
them were decidable there — 21 are exact `count_test_methods` matches at the
PR's head (`3`, `5`, `28`, `30`, `33`, `16`, `14`, `9`, and #1191's thirteen),
and the last is #1189's `33`. No claim in this corpus needed an observation
that does not exist; the tool abstained on 22 answerable questions.

### Undecided (3)

`395 tests across the 16 affected modules` (#1165), `242 tests pass, 2 skipped,
354 subtests` (#1164), and #1189's `Eight-module aggregate at 05686fef: Ran
162 tests, OK (skipped=1)` are aggregates over module sets the bodies do not
name. I tried to reconstruct them: the PR's changed test modules sum to 52, 48
and 119, not the claimed numbers. For #1189 the eight rows are nameable and
their methods sum to 164 at `05686fef` against a claimed `162` run with one
skip — inside the methods-versus-collected gap the body's own `2 | OK
(skipped=1)` row shows, so it cannot be called false. **All three are marked
undecided, not counted as errors.** What is decided is that the evidence the
checker printed — "the largest count the head printed was 39" — cannot refute
any of them.

## What class of claim it cannot see at all

Counted over the same 30 bodies — stated, falsifiable, and invisible:

| class | example | bodies |
|---|---|---:|
| head line with a non-`Commit tested:` cue | `Final head: 936f13bc…` | 10 |
| ratios | `pins 48/48`, `build 77/77`, `33/33 unambiguous ids` | 8 carry `N/48`; 15 carry some `N/M` |
| suite-tree measures | `95,102 / 95,884 lines`, `10,450 / 10,630 methods` | 4 |
| per-module results in `N passed` form | #1178's 14-row table, `36 passed` | 4 |
| arithmetic inside a sentence | `77 + 253 + 63 tests` (only `63` extracted) | 1 |
| hyphenated compounds | `26 tests-only` | 1 (misread, not missed) |
| negations | `does not make the check pass` | 1 (misread) |

The checker reads exactly one shape — `N tests`, `N test cases`, `cases=N` —
and the corpus mostly does not write it. #1178 reports `NO_CLAIMS` while
carrying 14 per-module results, a pin count and a suite-budget line; #1190
reports `NO_CLAIMS` four lines above its own `Final head:` sentence; #1189
reports a contradiction on a `162` whose eight rows it could have subtracted.

## Rates

| measure | value |
|---|---:|
| claims extracted | 58 |
| verdicts sound | 40 (69.0%) |
| fabricated claims | 9 (15.5% of claims; 6/30 PRs) |
| contradictions of true claims | 6 (10.3% of claims; 3/30 PRs) |
| contradictions nothing could decide | 3 |
| CONTRADICTED precision | **0/12** |
| bodies with a false statement, undetected | 10/30 (33.3%) |
| abstentions | 25/58 (43.1%), 22 legitimate and all 22 tree-decidable |
| gate-mode FAILs over 30 bodies | **0** |
| gate-mode PASSes resting only on the SHA echo | 16/16 |

Two numbers summarise the state: on this corpus the only verdict with
consequences (`CONTRADICTED`) was never once right, and the gate never fired.

## Recommendations

Two, for separate PRs. Neither is implemented here.

### 1. Delete the "larger than anything printed" branch

`pr_claim_check.py:468-475` turns `claimed > max(observed)` into
`CONTRADICTED` on the reasoning that "a count larger than anything the head
printed cannot have come from the head run". The premise is false in this
repository, and the consequence is measured above.

The head's observable set was `{9, 21, 25, 32, 39}` for every one of the 13
PRs that printed anything — two sets, no variation. Those come from the
fixed-module `python -m unittest` steps (`classic-qt.yml:399, 402, 436`;
`classic-user-menu.yml:31`; `pins.yml:132`; `review-supervisor.yml:43`). The
full suite does not print `Ran N tests` at all: it runs sharded through
`tools/run_tests.py --json` (`foundation.yml:21`), which writes per-shard JSON.
So no full-suite total exists in CI output at any commit, `max(observed)` is
one module list's largest step, and every local or sharded count above 39 is
refuted by arithmetic that has nothing to do with it.

Evidence: 12 CONTRADICTED verdicts, **0 correct**; 6 true claims refuted,
including 1181's exact 26+9+16 and 1179's exact 58; the fix PR for this tool
is one of the refuted. A count the head never printed is the definition of
`UNVERIFIABLE` the module's own docstring already gives (`:18-19`). Deleting
the branch costs nothing real: the three claims in this corpus that a
refutation could catch were all invented, and fabrication is fixed where it
starts, in extraction.

### 2. Read the head line, and take claims from prose only

Two extraction rules, one PR, both evidence-backed:

- **Add `Final head:`, `Current head:`, `Full head:` and bare `Head:` to
  `SHA_CLAIM`**, and compare a named-commit line with `headRefOid` like any
  other. Evidence: 10/30 bodies name a commit 2–43 behind the merged head and
  0 were reported; 4 of those 10 produced `NO_CLAIMS`. This is the
  highest-value claim in the corpus — a stale head line invalidates every
  measurement under it — and it is the cheapest to check: one regex, one
  string comparison already implemented. #1187 and #1189 both had to find
  these by hand.
- **Skip non-prose.** Indented/fenced example blocks, hyphenated compounds,
  and any sentence that names another pull request. Evidence: 9/58 fabricated
  claims, all from those three shapes plus one negation (`#1199`). The
  `10,455`-style defect was fixed in #1179; these are the same defect in
  different clothes, and #1179 itself is misread four times by the checker its
  own tests pin.

Do not add a fourth verdict to hold these. A claim the parser invented is an
extraction bug; a claim the tree cannot decide is already `UNVERIFIABLE`.

## Limits

- **CLI mode reads the head now, not at merge.** Check runs at a merged PR's
  head are stable, but a check re-run between the body's writing and its merge
  could turn a CLI CONTRADICTED into MATCH. This measurement is therefore of
  the tool against *settled* heads.
- **`MERGE` is anachronistic post hoc.** `_evaluate_claim` compares a merge
  assertion with the PR's current state, so for any merged PR a `MERGE` claim
  can only read MATCH. No body in this corpus made one, so no row is affected;
  the defect is latent and will fire the first time a body says "merged" while
  it is open.
- **Three rows are undecided**, listed above. They are not counted as errors
  in the rates.
- **Method counts are not run counts** where a module collects fewer tests
  than it defines; every case of that in this corpus is named by the body
  itself and was read as true, except #1189's `162`, which is undecided for
  that reason.
- **The corpus is merge-ordered, not creation-ordered** (see the note under
  *What was run*). #1166, #1163 and #1161 fall outside the window; the
  excluded #1163 is the only body in #1155–#1199 that makes a guest-run claim,
  so this corpus contains no claim that is undecidable in principle.
- **Gate mode was driven directly** through `check_pr_claims(env)` with
  `PR_CLAIM_CHECK_BODY`/`_PR`/`_HEAD_SHA`/`_STATE`, i.e. the same entry point
  `GITHUB_EVENT_PATH` reaches, with the body handed over rather than read from
  an event file. The resulting `_observations` are identical (`checks: []`).
- No VM, no merge, no lander, own worktree only.

## Reproduction

```
gh pr list --state merged --limit 40 --json number,mergedAt,mergeCommit,body
# sort by mergedAt desc, take 30
for n in $(...); do python tools/qa/pr_claim_check.py $n --json > out/$n.json; done
# per-claim ground truth: count_test_methods over `git archive <head> tests`
# gate mode: check_foundation.check_pr_claims with PR_CLAIM_CHECK_BODY + head
```
