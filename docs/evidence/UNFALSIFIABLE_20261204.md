# Unfalsifiable equality assertions — 2026-12-04

Static audit of `tests/**/test_*.py` for equality assertions that cannot fail.
The scanner is [`tools/qa/unfalsifiable_helpers.py`](../../tools/qa/unfalsifiable_helpers.py);
its contract tests are [`tests/test_c100_unfalsifiable_helpers.py`](../../tests/test_c100_unfalsifiable_helpers.py).

This is a **static** result (`STATIC_AST_ONLY`): the scanner parses source with
`ast` and never imports or executes the modules under test. No runtime,
screen-reader, or VM evidence is claimed (`NOT_RUN`).

## Result

Base: `df390347` (`integration/canopy-plasma6-20261127` at generation).
Scope: 501 test files and 7,837 test functions.

| class | findings | distinct tests | files |
| --- | ---: | ---: | ---: |
| `tautology` | 34 | 32 | 31 |
| `self-referential` | 4 | 4 | 1 |
| `legitimate` (excluded) | 1 | 1 | 1 |
| **total candidates** | **39** | **37** | **32** |

36 distinct tests (0.46% of the suite) contain an unfalsifiable equality
assertion. Shape breakdown: `same-expression` 31, `variable-rebind` 3,
`fixture-expectation` 4, `round-trip` 1.

The largest cluster is not a copied mistake: 31 of the 34 tautologies are
determinism tests of the form `assertEqual(f(x), f(x))` (or
`assertEqual(f(x), json.dumps(f(x)))`). They read as evidence that a renderer,
snapshot composer or summariser is stable, but both operands are the same
evaluation path. They cannot detect cross-process instability (hash seed, time,
locale) because both calls share one process state; they can only fail if the
call itself mutates something between the two evaluations.

## Classification rules

- `tautology` — both operands are the same expression, directly, through a
  variable bound earlier in the same test with no intervening call, or through a
  test-local helper whose whole body is `return <param>`.
- `self-referential` — the expected operand is produced by the module under
  test through a different path: a test-local helper or fixture that calls the
  module, a value built from a module call, or a `setUp` attribute. It tracks
  the module instead of an independent contract, so a format or behaviour
  change moves both sides together.
- `legitimate` — an oracle that is genuinely independent of the code under
  test.

**The round-trip rule, stated once.** A round trip is legitimate when the
expected value comes from the *input* fixture or literal and the actual value is
the module's forward+inverse pair applied to it (`decode(encode(doc)) == doc`).
The contract is that the pair returns the input unchanged, so the input — not a
second call to the module — is the oracle. If the expected side is itself
produced by the module under test, the round trip is short-circuited and is
reported as `self-referential`. Idempotence checks such as
`normalise(normalise(x)) == normalise(x)` are likewise excluded: the two sides
apply the function to different inputs, so the assertion can fail when the
property does not hold.

## Three most convincing-looking tautologies

Ranked by apparent coverage: `2 × unfalsifiable equality assertions + distinct
production calls + 2 when the test name claims breadth`.

### 1. `tests/test_c100_state_matrix.py:367` — `test_render_is_deterministic_for_the_same_claims`

```python
claims = {"launcher/none/idle/overlays/unlocked/none": "tests/a.py::test"}
self.assertEqual(render_summary(build_matrix(claims)), render_summary(build_matrix(claims)))
self.assertEqual(render_json(build_matrix(claims)), render_json(build_matrix(claims)))
```

The only assertions are two exact repeats, one per renderer. The test name
promises determinism of both renderers and the two-line body looks like a
paired guarantee; it exercises each renderer twice and compares nothing it did
not just produce. Highest score (9): two unfalsifiable assertions, three
production calls, and breadth words in the name.

### 2. `tests/test_c100_reliability_app_launch_backoff.py:152` — `test_identical_inputs_produce_identical_states`

```python
def run():
    state = backoff.new_state(backoff.BackoffConfig(max_keys=4))
    for step, key in enumerate(("a", "b", "a", "c")):
        state = backoff.admit(state, key, step * 1.5).state
        state = backoff.report_failure(state, key, step * 1.5).state
    return state
self.assertEqual(run(), run())
```

A five-call state-machine scenario builds two fresh states and compares them.
The scenario looks substantive, but there is no literal, fixture or independent
oracle anywhere in the assertion; the expected value is the second run.

### 3. `tests/test_c100_notification_panel_model.py:136` — `test_identity_is_stable_across_instances_and_calls`

```python
first = NotificationPanelModel(FakeStore()).render(snapshot(row))
second = NotificationPanelModel(FakeStore()).render(snapshot(row))
self.assertEqual(first.rows[0].identity, second.rows[0].identity)
self.assertEqual(panel_identity("stable-id"), panel_identity("stable-id"))
```

The two-instance setup reads as a real consistency check, but both instances
run the same deterministic path, and the second assertion is a direct repeat.
The identity *format* is never pinned to a literal, so a change to the format
passes both sides.

## The #1041 shape in this tree

`tests/test_c100_notification_panel_model.py:95` defines:

```python
def identity_of(row_id):
    return panel_identity(row_id)
```

and then builds expectations with it in four tests, e.g. line 103:

```python
self.assertEqual([row.identity for row in view.rows],
                 [identity_of("a"), identity_of("b"), identity_of("c")])
```

`identity_of` is a test-local wrapper around the module under test. The
expectation is generated by the same function whose output is asserted, which
is the `#1041` shape: it can only fail if the wrapped helper is
non-deterministic or two call paths disagree. It cannot catch a change to the
identity format, which is the regression the test appears to cover.

## Exclusions and false-positive controls

- Equality only. `assertNotEqual(f(x), f(x))` is an assertion that can never
  *pass* — a different defect and out of scope.
- Full-expression equality, including receiver and keywords. `left.read_bytes()`
  vs `right.read_bytes()`, `f(1)` vs `f(2)` and `"Α".casefold()` vs
  `"α".casefold()` are not findings.
- Before/after invariants. A variable rebind is only reported when the binding
  and assertion are adjacent in the same test, the variable is not named like a
  prior snapshot (`before`, `original`, `baseline`, …), the test name does not
  claim an invariant, and no intervening statement invokes code. Two reads that
  straddle a real mutation are legitimate.
- Fixtures build inputs, not oracles. A helper used as an argument of the
  actual call is ignored; only a helper that *is* the expected value counts.
  Helpers that only construct data classes (uppercase callee) are ignored.
- Round trips and idempotence are excluded by the rule above.
- Non-test helpers, `setUp`/`tearDown`, and files that fail to parse are skipped.

Limits: this is a syntax-level heuristic, not a dataflow prover. It cannot see
mutation through a shared mutable object, aliasing, or values reassembled across
helper calls, and it is deliberately conservative around loops (a determinism
repeat inside a `for` loop is not reported). Counts are a floor on the defect,
not a ceiling. This PR only detects and reports; it changes no test.

## Reproduction

```bash
python tools/qa/unfalsifiable_helpers.py tests
python tools/qa/unfalsifiable_helpers.py tests --json --min-score 4
python -m unittest tests.test_c100_unfalsifiable_helpers
python tools/check_foundation.py
```

Artifact hashes at this branch's first commit are recorded in the PR body.
