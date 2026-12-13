# Orphan gates O3, session_recovery, O4 — closed by discovery, 2026-12-06

Base commit: `5632be7a` (trunk). Worktree: `C:/tmp/untested-surface-wave2-20261206`,
branch `test/untested-surface-wave2-20261206`. No merge, no lander, no lock, no
VM; `.github/` and `DockTile.qml` untouched; no pin edited.

Follows `docs/evidence/untested-surface-20261206.md` (rows 4–6) and the gate
table in `docs/evidence/orphan-gates-20261206.md` (O3, O4).

## What O3 and O4 actually assert

| Gate | Path | Invariant | Exercised by |
|---|---|---|---|
| O3 | `tools/lacos_app_isolation/run_contract_checks.py` + `test_app_isolation_contract.py` | A request that is unsigned, foreign, host-scoped, forbidden-permission or real-guest is refused or `NOT_RUN`; nothing is ever launched (`launch_permitted` is `False` for every decision) | 20 methods, nothing outside `tools/` |
| O4 | `tools/lacos_atomic_updates/fixture_gate.py` | Every committed fixture's `expect` equals the decision the contract computes, and no step is executed | 10 in-package methods + the gate, nothing discovered |

**Why a module only `tools/` imports is a risk.** `python -m unittest discover
-s tests` and `run_tests_sharded.py` both walk `tests/` only
(`tools/ci/run_tests_sharded.py:73-84`), and no workflow names either path
(`grep -rn lacos_app_isolation tools/ci .github/workflows` is empty). The
assertions are real; nothing executes them. A break in `policy.py` or
`fixture.py` therefore leaves the suite green — the guard is documentation
until something runs it. That was the honest finding of the previous audit:
"not new tests but **discovery** … it costs a path, not a budget."

## The three surfaces

| Surface | Failure it prevents | Input | State |
|---|---|---|---|
| `app_isolation/{contract,policy,upstream}` | An app described as isolatable when the caller's own facts say isolation was not enforced, the source is foreign/unsigned, or the request is host-scoped or real-guest | Untrusted JSON request bytes (`parse_request_document`, duplicate-key hook, huge-int and non-finite rejection) | None; pure decision, `launch_permitted` is always `False` |
| `session_recovery/{contracts,logind_upower,native_integration}` | A suspend/resume recovery claim earning `PASS` without native runtime evidence, or a partial/`None` observation being read as success | Host-supplied `Mapping` facts and already-captured logind/UPower/Plasma text (duplicate fields, unknown values, unbounded lines) | Checkpoint history (bounded deque), pre/post captures, boundary availability, closed flag |
| `atomic_updates/fixture` | A fixture asserting a decision nobody wrote down, or encoding a real-guest result | Fixture JSON text (duplicate keys, unknown keys, hostile key names, real-guest status) | None; pure parse + one `plan_update` call |

## What changed

`tests/test_c100_orphan_contract_bridge.py` — `load_tests` discovers the three
suites and returns them with this module's own tests. No orphan suite was
edited. The bridge deliberately fails discovery (not a skip) when a suite
directory loses its `test_*.py` files, so deleting a suite cannot silently
shrink coverage.

Two assertions are new, because both suites prove their duplicate-key guard
*vacuously*: `F024_hostile_duplicate_key.json` is `{"a":1,"a":2}` and
`hostile/duplicate-key.json` is `{"schema":…,"schema":…}`, so they fail schema
validation with or without the hook. Nothing noticed a *valid* document that
names a field twice — the case where last-key-wins silently changes the
decision:

* `test_request_that_names_host_context_twice_is_refused` — a request that
  reads `"host_context":"guest"` is evaluated as `host` when the hook is gone.
* `test_fixture_that_names_its_expectation_twice_is_refused` — the gate would
  compare against an `expect` value that appears after the visible one.

## Mutation proof

Each mutation applied to the module, one test run, reverted (file hash checked
after every revert).

| # | Mutation | Failure |
|---|---|---|
| O3 | `contract.py`: `parse_bounded_document` loses `object_pairs_hook=_pairs` | `FAIL: test_request_that_names_host_context_twice_is_refused` — `AssertionError: AppIsolationError not raised` (bridge, line 52) |
| O4 | `fixture.py`: `parse_fixture` loses `object_pairs_hook=_reject_duplicate_keys` | `FAIL: test_fixture_that_names_its_expectation_twice_is_refused` — `AssertionError: AtomicUpdatesError not raised` (bridge, line 62) |
| session_recovery | `contracts.py`: `Verdict.__post_init__` loses `PASS ⇒ NATIVE_RUNTIME` | `FAIL: test_verdict_direct_construction_refuses_non_native_pass` — `AssertionError: SessionRecoveryError not raised` (`tools/session_recovery/test_contracts.py:142`, reaching the orphan suite through the bridge) |

The third mutation is the one that proves reachability rather than a new
assertion: it fails inside the 33-method orphan suite, which the discovered
suite did not run before this change.

## Verification

```
python -m unittest tests.test_c100_orphan_contract_bridge     # Ran 87 tests, OK
python -m unittest discover -s tests -p 'test_c100_orphan_contract_bridge.py'   # Ran 87, OK
python -m unittest tests.test_c100_suite_duration_budget      # OK
python tools/qa/pin_audit.py check    # 6 pin kind(s), 48 pin(s), no mismatch
```

Counted cost (`tests/test_c100_suite_duration_budget.py`, AST): **+2 methods,
+36 code lines.**

| | before `5632be7a` | after |
|---|---|---|
| methods | 10,559 / 10,630 (71 spare) | 10,561 / 10,630 (**69 spare**) |
| code lines | 95,734 / 95,884 (150 spare) | 95,770 / 95,884 (**114 spare**) |

Runtime: +85 methods, about 0.2 s of assertions and ~3-5 s including import of
the three modules. The structural metric does not see the bridged methods
because it walks `tests/` only — that is disclosed rather than claimed as free.

## Still open

1. `WindowActivationIndicators.qml` (0 inner-symbol references) — needs a QML
   harness, not more source grep.
2. `rust/canopy-launch-capi` — no test target; opt-in build, OFF by default.
3. `run_tests_sharded.py` still has one discovery root. The bridge is a
   per-suite fix; a second root would remove the need for it.
