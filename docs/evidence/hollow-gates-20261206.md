# Three green but hollow gates, closed — 2026-12-06

Implements the top three items of `docs/evidence/gate-inventory-20261206.md`
(#1214), and nothing else. Base `5d2ffeba`; every output below was produced in
the worktree at that tip.

Each fix has a test that is red on the old behaviour (mutation applied, test
observed red, mutation reverted) and green on the new one.

## 1. `pr-claim-check`: a body that claims nothing failed the gate

`check_pr_claims` returned `_skip(... NO_CLAIMS ...)`, which the gate counts as
green, so deleting every claim was the cheapest way to satisfy a required check.
On a gate host (`claim_required(env)` — `CANOPY_REQUIRE_PR_CLAIM=1`, or
Actions on a `pull_request` event) it is now `_input_fail`. The interactive CLI
is untouched: `tools/qa/pr_claim_check.py` still reports `NO_CLAIMS`.

Body `This PR adds a ledger.`, `CANOPY_REQUIRE_PR_CLAIM=1`, head `5d2ffeba…`:

before

```
SKIP: pr-claim-check: reason=NO_CLAIMS: the body makes no claim the checker recognises
```

after

```
FAIL: pr-claim-check: the checker did not run: NO_CLAIMS: the body makes no claim the
checker recognises; a gate run must name something it can check, so write the head
commit ("Commit tested: <40-hex>") or a check/test count in the body
```

Mutation: the `_skip` branch restored →
`test_a_body_that_claims_nothing_fails_the_gate`
`AssertionError: 'SKIP' != 'FAIL'`.

## 2. `foss-evidence`: the SBOM was compared with a constant, not with the tree

`check_foss_evidence.py` compared `generated_for.base_commit` to
`EXPECTED_BASE_COMMIT` — a string in one file against a string in another. The
foundation step now resolves `git rev-parse HEAD` and passes it as
`--head-commit`; the checker fails when the SBOM names a different commit, and
the message names both. `tools/check_foss_evidence.py` stays dependency-free
(no `subprocess`), so the resolution lives in `tools/check_foundation.py`.

The remaining waiver is explicit evidence, not a default: `SBOM.accepted-bases.json`
names the owner, the reason and an expiry (`2027-03-06`). Without that record the
real tree fails today; with it the step prints a `NOTE` naming the acceptance.

Real tree, head `5d2ffeba…`, SBOM base `5ac9badf…` (1,887 commits behind):

before

```
$ python tools/check_foss_evidence.py --root .
STEP foss-evidence: ok (0.6s) — exit 0
PASS: FOSS evidence files present, license texts verified, UNKNOWN preserved
```

after (no accepted base)

```
$ python tools/check_foss_evidence.py --root . --head-commit 5d2ffebabe48...
FAIL: SBOM describes 5ac9badf55a98b818077e09301b33097247a5e90 but this tree is
5d2ffebabe488116ab4234a5a3c0882fc84209f1; regenerate SBOM.json
(generated_for.base_commit and the components it inventories) for
5d2ffebabe488116ab4234a5a3c0882fc84209f1 and re-run `python
tools/check_foss_evidence.py --root . --head-commit 5d2ffebabe488116ab4234a5a3c0882fc84209f1`;
or record an accepted base in SBOM.accepted-bases.json with accepted_by, reason
and expires_on
STEP foss-evidence: FAILED (0.8s) — exit 1
```

after (accepted base recorded)

```
STEP foss-evidence: ok (0.8s) — exit 0
NOTE: SBOM base 5ac9badf55a98b818077e09301b33097247a5e90 is an accepted base until
2027-03-06 (repository owner ...)
PASS: FOSS evidence files present, license texts verified, UNKNOWN preserved
```

Mutation: the head comparison disabled → `test_stale_base_against_the_tree_fails_and_an_accepted_base_passes`
`AssertionError: False is not true : []` (the check returned no problem for a
different commit).

## 3. Keyboard gate: eleven steps rested on seven distinct markers

The map had 7 distinct prefixes for 11 steps (`#1214` counted six at `1e4b3926`;
the table at `5d2ffeba` has seven): four launcher steps shared
`… opens, searches and closes` and two dock steps shared the centring marker.
`_compiled_step_lines` now refuses a map that is not injective — a shared marker,
one marker that prefixes another, or a marker count that is not the step count.

`main.cpp` emits five per-step markers at the state each step asserts, so the
map can be injective; the aggregate launcher marker is still required, it just
no longer stands in for four steps.

before

```
steps=11 distinct_markers=7
sharing: ['SELF_TEST_PASS: actual Qt launcher opens, searches and close' x4,
          'SELF_TEST_PASS: dock icons horizontally/vertically centred' x2]
$ python -m unittest tests.test_c100_classic_keyboard_accessibility
Ran 21 tests in 44.365s
OK
```

after

```
steps=11 distinct_markers=11
sharing: []
$ python -m unittest tests.test_c100_classic_keyboard_accessibility
Ran 23 tests in 47.621s
OK
```

Mutation: `dock_arrow_next` repointed back at the centring marker →
`GateError: compiled step markers are not injective: dock_tab_focus and
dock_arrow_next share one marker`, and `test_every_pinned_step_owns_a_distinct_marker`
`AssertionError: 10 != 11`.

## What was not done

The Qt markers are emitted by `prototype/classic/main.cpp`, which this host
cannot compile (no Qt 6, no Xvfb). They are proven at the level the rest of this
file uses — the QML functions and properties each step asserts are invoked and
read, and the #1207 shape (one marker satisfying several steps) is now a gate
error rather than a green run. `qt-evidence` is the step that exercises the
binary; `DockTile.qml` was not touched. The Linux runner compiled the same
`main.cpp` and printed all five markers — see the last section.

`prototype/classic/main.cpp` is byte-pinned twice
(`tests/test_native_display_response.py:MERGED_SHA256` and
`tests/test_c100_dock_intent_wiring.py:MAIN_CPP_SHA256/_GIT_BLOB`); both digests
are refreshed in commits separate from the source change, because
`tools/qa/pin_refresh.py` refuses to write a pin over an uncommitted change
(48/48 after the refresh).

## The full gate on this host

`python tools/check_foundation.py`, one run on this branch before the rebase
onto `5632be7a` (the last source change; later commits only move pin digests
and read the grid selection back):
```
STEP shape: ok
STEP state-matrix: ok — 1280 total, 524 reachable, 756 impossible, 1 covered, 523 missing
STEP foss-evidence: ok (0.4s) — exit 0
STEP foss-evidence-tests: ok (1.0s) — OK
STEP asset-pins: ok (0.3s) — exit 0
STEP asset-pin-selftest: ok (1.3s) — exit 0
STEP fault-injection: ok (2.3s) — OK
STEP status-probe-build: ok (34.8s) — exit 0
STEP suite: FAILED (2700.2s) — 8 shard(s), 10567 tests run, 12 failed, 83 skipped
```

Twelve failures, none of them in a module this change touches: six are
`test_c100_notification_row_end_to_end.BusHarnessTests`, which need a private
DBus unix socket and a C helper this Windows host cannot link
(`HarnessError: fake notification service compile failed` — the same six fail
on the base checkout, verified), and six are shard-only ids that pass on a
serial rerun (`serial confirmation: 6 of 12 … did not reproduce without
shards`). The step also reports 13 discovered ids never executed in
`test_c100_classic_startup_timing` and `test_c100_launcher_state_probe`, both of
which build the Qt binary that does not exist on this host. This is the same
wall the inventory hit: the local full suite was killed after 23 minutes there.

## The same tree on the Linux runner

`.github/workflows/foundation.yml`, run `47754331900`, at `a29ea3c5`:

```
PASS: pr-claim-check: claims=3 contradicted=0 unverifiable=2
STEP shape: ok
STEP foss-evidence: ok (0.0s) — exit 0
STEP foss-evidence-tests: ok (0.2s) — OK
STEP asset-pins: ok (0.1s) — exit 0
STEP fault-injection: ok (0.1s) — OK
STEP suite: ok (170.4s) — 4 shard(s), 10582 tests run, 0 failed, 108 skipped
```

So the red `suite` above is this sample, not the tree: the guest image has the
DBus socket and the Qt build the suite needs. `qt-evidence` in the same push
(`47754331887`) printed the five new markers from the compiled binary, which is
the one thing this host could not do:

```
SELF_TEST_PASS: launcher overlay opens with the search field present
SELF_TEST_PASS: launcher grid selection starts at the first tile
SELF_TEST_PASS: launcher dismissal leaves the overlay closed
SELF_TEST_PASS: launcher reopens after the dismissal
SELF_TEST_PASS: dock Browser tile takes keyboard focus
```

The two unverifiable claims in the body are the local test counts: that job
cannot see a run on this host, and says so instead of absorbing them.

