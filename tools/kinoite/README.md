# Kinoite validation tools — retired

`tools/kinoite/validate_evidence.py` was retired in **#1086**. It is not on
disk, and its row in `docs/ARCHITECTURE.md` reads `retired (#1086)`.

## Why

The gate checked verbatim upstream quotes for
`docs/archive/DO_NOT_USE_HISTORICAL_ONLY/LACOS_KINOITE_VALIDATION.md`, a
document that is archived and must not guide current engineering. Its manifest
was also unrelocatable: all 20 `text_path` entries in
`scratch/kinoite_validation/sources.json` were absolute paths into a scratch
worktree that no longer exists, so the gate failed with `FileNotFoundError`
before it checked anything.

Repairing those paths by hand did not make it pass. With the manifest repaired
it ran for **33.7 s** (including two planner subprocesses) and still failed its
E09 checks on two structural grounds, not product ones: the dependency scan
counts 29 hits because the LacOS P0 modules it shipped beside now live under
`canopy_features/`, and its planner expectation disagrees with the committed
planner artifacts. A gate that can only run after hand-editing its own evidence
inputs, and then still fails for reasons unrelated to the product, is not a
gate.

## What replaced its one user-visible claim

The gate made exactly one claim about Canopy itself: the install plan is a dry
run that performs no change and needs no privilege. That claim is asserted, and
runs, in `tests/test_mint_install_recovery_plan.py:61,68` —
`plan["performs_changes"] is False`, `plan["privileged"] is False`. The
`foundation` job runs that test, so nothing was lost with the gate.

## What remains

`tools/kinoite/fetch_sources.py` remains as a fetch helper. It is not a gate
(`tools/doctor.py --json` does not list it), it retrieves only official
upstream URLs, and no CI claim rests on it. The recorded evidence under
`scratch/kinoite_validation/` is historical; treat it the way the archived
document is treated.
