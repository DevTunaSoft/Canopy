# Beta package recipe (readiness only)

`beta_package_recipe.py` stages a bounded, pinned byte set and emits a
deterministic tarball. It is the beta counterpart of the alpha-package evidence
workflow. It **does not** compile, download, install, publish, touch a VM, use
SSH, or claim guest/visual acceptance. The manifest it writes carries
`build.status = COMPILE_NOT_RUN`, `installable = false` and
`release_ready = false`.

## Gated entry point

One build slot, serialized machine-wide through the shared wrapper:

```sh
bash C:/Users/X1/canopy-work/onlyone.sh --wait 2400 \
  python tools/build/beta_package_recipe.py plan \
    --source <pinned clean worktree> --source-sha <40-hex> \
    --staging <fresh absolute scratch dir> \
    --tarball <fresh absolute .gz path> \
    --package-id <token> --jobs 1

bash C:/Users/X1/canopy-work/onlyone.sh --wait 2400 \
  python tools/build/beta_package_recipe.py verify \
    --source <pinned clean worktree> --source-sha <40-hex> \
    --staging <staging dir> --tarball <tarball> --jobs 1
```

`python tools/build/beta_package_recipe.py recipe --jobs 1` prints the same
recipe without executing it.

## Inputs

The caller supplies the exact source commit; nothing is inferred from a branch
name. The source worktree must be clean (no tracked or staged changes) and its
`HEAD` must equal `--source-sha`. Staged bytes are read from git blobs, never
from the worktree, so local EOL settings cannot change the result.

The pinned file set is:

- `docs/BETA_READINESS_20261214.md`
- `tools/build/BETA_PACKAGE_RECIPE.md`
- `tools/build/beta_package_recipe.py`
- `tools/build/classic_release_build.py`
- `tools/build/repro_build_helper.py`
- `tools/build/REPRO_HELPER.md`

## Outputs

- `MANIFEST.json` — canonical JSON (sorted keys, indent 2, trailing LF).
- `CHECKSUMS.sha256` — SHA-256 of each staged source file plus the manifest.
- `TARBALL_SHA256.txt` — SHA-256 of the tarball, staged beside it. A tarball
  cannot contain its own digest, so this sidecar is deliberately **not** a
  tarball member and is not a `CHECKSUMS.sha256` key.
- A USTAR tarball with gzip `mtime = 0`, member `mtime = 0`, `uid/gid = 0`,
  empty `uname/gname`, and sorted member order.

`verify` re-derives every byte from the pinned git blobs, re-checks the manifest
and checksums, and re-opens the tarball member by member. Anything missing or
different is a `VERIFY_FAIL` (exit 1); no result is inferred from a previous
successful run.

## Still required for an installable beta

`COMPILE_NOT_RUN`, `NO_LINUX_BINARY`, `NO_SSH_KEY`, `NO_VM_LEASE`,
`GUEST_ACCEPTANCE_NOT_RUN`, `OWNER_VISUAL_ACCEPTANCE_NOT_RUN`,
`RELEASE_NOT_PUBLISHED`. See `docs/BETA_READINESS_20261214.md`. No release is
made by this recipe.
