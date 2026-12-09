# Orphan-gate dispositions — 2026-12-07

`python tools/doctor.py --json` on `integration/canopy-plasma6-20261127` at
`adf556fb` reports `FAIL (7 failed, 4 warning(s))`: six `gate:*` rows plus the
`gates` summary row. The same seven reproduce in a clean worktree at the same
head, so they are inherited, not caused by any change in flight.

Disposition vocabulary, as for every orphan: **invert**, **wire**, **merge into
X**, or **delete with a reason**. "Leave it, it is green" is not one of them —
none of these six was green, and two of them could not be green on any tree.

Reading of each gate is in `docs/evidence/orphan-gates-20261206.md` (the
read-only inventory); this file records what was decided and done.

## Findings and dispositions

| # | Finding (doctor row) | File | Disposition | Evidence | What changed |
|---|---|---|---|---|---|
| 1 | `gate:lacos_app_isolation/run_contract_checks.py` | `tools/lacos_app_isolation/run_contract_checks.py` | **wire**, after removing two dead scope checks | Run at `adf556fb`: `checks total=36 passed=34 failed=2`, and the two failures are `owned_paths_only` and `no_test_tree_modification` — both `git diff ec910d7a…`, the base of the branch that introduced the runner. After that branch merged, every sibling merge lands in the same diff, so both were permanently red and said nothing about the tree. The other 34 checks (static AST policy, fixture pins, 15 negative controls) pass and are deterministic. | Deleted `_owned_paths()` and the `tests/` diff check with a comment naming what was removed and why; `subprocess`/`OWNED_PREFIXES` went with them; `BASE_SHA` stays as the evidence provenance label. Added to `GATE_SCRIPTS` in `tools/check_foundation.py`. Regenerated `scratch/lacos_app_isolation/evidence/**` in the same commit (it pins its own inputs, and it was already stale: it recorded `docs/LACOS_APP_ISOLATION.md` at a hash the file no longer has — further proof nobody reran it). |
| 2 | `gate:lacos_atomic_updates/fixture_gate.py` | `tools/lacos_atomic_updates/fixture_gate.py` | **wire** | `PASS: 7/7 synthetic fixtures matched`; reads only committed fixtures, writes nothing without `--out`, no network, no clock, no git. The contract modules are bridged into `tests/` by `tests/test_c100_orphan_contract_bridge.py`, but the truth table over the seven committed fixtures was executed by nothing. | Added to `GATE_SCRIPTS` in `tools/check_foundation.py`. |
| 3 | `gate:lacos_backup_recovery/run_contract_checks.py` | `tools/lacos_backup_recovery/run_contract_checks.py` | **wire** (the gate could not start at all) | `python tools/lacos_backup_recovery/run_contract_checks.py` → `ImportError: attempted relative import with no known parent package`; only `python -m …` worked, and the doctor has no caller token for a dotted `-m` path. Via `-m`: `checks total=22 passed=22 failed=0`. | Added a direct-invocation arm for the sibling `synthetic_fixtures` import, then registered the script path in `GATE_SCRIPTS`. Evidence under `scratch/lacos_backup_recovery/**` regenerates byte-identically, so nothing else changed. |
| 4 | `gate:lacos_software_center/check_center.py` | `tools/lacos_software_center/check_center.py` | **wire** | `SUMMARY checks=43 pass=43 fail=0 verdict=PASS` for `verify`; read-only, fixture-pinned, no writes unless `verify-write`. | Added `("verify",)` to its `GATE_SCRIPTS` entry. |
| 5 | `gate:lacos_sources/check_sources.py` | `tools/lacos_sources/check_sources.py` | **wire** | `SUMMARY checks=29 pass=29 fail=0 verdict=PASS` for `verify`; 18 negative controls, fixture SHA-256 pin, static AST scan of the production package. Read-only. | Added `("verify",)` to its `GATE_SCRIPTS` entry. |
| 6 | `gate:kinoite/validate_evidence.py` | `tools/kinoite/validate_evidence.py` | **delete with a reason** (retire) | Cannot reach its subject. `scratch/kinoite_validation/sources.json` names every input by absolute path inside a deleted worktree (`…\wt-kinoite-foundation-20261127\…`), so the run dies with `FileNotFoundError` on the first source, before any quote check. Regenerating those inputs needs network fetches plus a planner run on the host; it stamps `generated_utc`, so no two runs are byte-identical. Its subject is `docs/archive/DO_NOT_USE_HISTORICAL_ONLY/LACOS_KINOITE_VALIDATION.md`, an archived document, not the shipped desktop. This is the retirement case in the workflow reference: quote fidelity for an archived `DO_NOT_USE_HISTORICAL_ONLY` document whose fetched-source manifest holds dead absolute paths. | Deleted the 352-line validator (and its row in `docs/ARCHITECTURE.md`), kept `tools/kinoite/fetch_sources.py` so the archived record can still be re-derived, and rewrote `tools/kinoite/README.md` to say the validator is retired, why, and that `scratch/kinoite_validation/**` is frozen. Nothing in `tests/` referenced it. |
| 7 | `gates` summary row | `tools/doctor.py` | **derived** | The row counts the six above. | Clears with them: re-run reports `WARN (6 warning(s), 0 failed)` at 45 gates, and the only `gate:*` row left is the pre-existing audited `gate:qa/acceptance_bundle.py`. |

## What was deliberately not touched

* `.github/` — owner-only. Each wired gate gets its CI edge from
  `tools/check_foundation.py`, which the existing `foundation` job already runs.
* `tools/lacos_software_center/check_center.py` pins the Software Center view to
  the PR753 upstream bytes by comparing the *fixture's* declared digests with
  constants (`SOURCE_PINS`), not by hashing the live `canopy_features/
  software_sources/*.py`. It is not stale today (both hashes match), but a real
  edit to those modules would move the declared bytes without failing the gate.
  Closing that hole changes what the fixture is allowed to claim and will need
  the fixture regenerated whenever upstream moves, so it is an **owner decision**
  and stays as-is here.
* `tools/qa/acceptance_bundle.py` (WARN, audited) — a pre-existing audited
  dormant gate; nothing about this pass changes it.
* `tests/` contract modules — untouched; the contract suites the five wired gates
  duplicate are already bridged into discovery by
  `tests/test_c100_orphan_contract_bridge.py`, and a fold unit owns part of that
  tree right now. Two test modules did have to change, because they stub every
  real foundation step in a throwaway tree and therefore enumerate the step
  list: `tests/test_c100_foundation_runs_the_suite.py` and
  `tests/test_c100_foundation_gate_sharded.py` now write an empty stub for each
  entry in `GATE_SCRIPTS` instead of listing steps by hand. No test method was
  added, removed or renamed, and no assertion was relaxed — without the stub the
  end-to-end case fails on a file that does not exist in its temp tree.

## Cost

No test method was added or removed, so the suite budget is unchanged.
`collect_suite_cost` on this tree reports 617 modules, 10,613 test methods,
95,322 code lines and no module over 200 methods, against ceilings of 15,186
methods and 136,978 lines (1.5 x the 2026-12-03 baseline) — the two test edits
add six statement lines between them and no test. The five new `foundation`
steps are CLI gates; measured end to end on this host as
`sys.executable <script>` they take 1.4 / 2.0 / 3.1 / 3.4 / 2.7 s (12.6 s
together under load, 6.5 s through `run_step` on an idle host), and they run
before the sharded suite step (about 8 min on the same host).
