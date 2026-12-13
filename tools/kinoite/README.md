# Kinoite validation tools

`fetch_sources.py` supports `docs/archive/DO_NOT_USE_HISTORICAL_ONLY/LACOS_KINOITE_VALIDATION.md`:

```sh
python3 tools/kinoite/fetch_sources.py --out scratch/kinoite_validation
```

`fetch_sources.py` retrieves only official upstream URLs (Fedora, Flatpak,
freedesktop.org, KDE, libostree, rpm-ostree and the upstream SDDM repository),
stores each response with LF-normalized line endings and builds a whitespace-normalized text projection
plus `sources.json` with HTTP status, final URL and digests.

## Retired: `validate_evidence.py`

The evidence validator was retired on 2026-12-07 (decision record:
`docs/evidence/orphan-gate-dispositions-20261207.md`). It was a gate that no
job, tool or test executed, and it could not report a verdict on the tree it
shipped in:

* the committed `scratch/kinoite_validation/sources.json` names its inputs by
  absolute path inside a deleted worktree
  (`...\wt-kinoite-foundation-20261127\...`), so the run dies with
  `FileNotFoundError` before the first quote check;
* re-deriving those inputs needs network access to a dozen upstream sites plus a
  host planner run, which no CI job may do;
* it stamps `generated_utc` into its evidence, so two runs are never
  byte-identical;
* its subject is an archived `DO_NOT_USE_HISTORICAL_ONLY` document, not the
  shipped desktop.

`scratch/kinoite_validation/**` is therefore frozen: it is the historical record
behind the archived document, not a live gate's output. The previously
documented `--exact-head` / `--reviewed-head` flags went with the validator.

The validator's one user-visible claim — the install plan is a dry run that
performs no change and needs no privilege — is asserted by
`tests/test_mint_install_recovery_plan.py`, which the `foundation` job runs.

