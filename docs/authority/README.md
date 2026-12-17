> **SUPERSESSION — effective 2026-12-16.** The "sole controlling Rev3 directive"
> wording below is historical, not controlling. Merged **PR #1405** authority
> commit `47fb48d4181970fd94034e4681bfdc19d0697c38` (merge `e6ff12b`) is canonical:
> `CANOPY_HERMES_AUTHORITY.md` + `docs/EXECUTION_HANDOFF_AND_TASK_QUEUE.md`, which
> `AGENTS.md` points to. **PC1 is sole owner; PC2 is retired.** All text below is
> preserved verbatim as point-in-time history only.
>

# Authority: the controlling Rev3 directive

One page of precedence rules. If anything in this directory disagrees with this
page, this page wins; if this page disagrees with the directive text itself, the
directive text wins.

## What controls

- `MASTER_EXECUTION_DIRECTIVE_2026-11-28_Rev3.md` is the **sole controlling**
  Canopy/LacOS execution directive. It is a byte-for-byte copy of
  `C:/Users/X1/Downloads/Canopy_LacOS_Master_Execution_Directive_2026-11-28_Rev3.md`,
  taken 2026-12-02, SHA-256
  `1fba4b1e7128b6bc33aba577c05fdccfa45fcac56ee714f02e9d8b43e32a0f2a`
  (short `1fba4b1e`).
- `MANIFEST.sha256` records that hash, the provenance path it was copied from,
  and the copy date. `AGENTS.md` records the same SHA-256; the in-repo copy is
  the authority, and any Downloads path named there is provenance of the bytes.
- Verify with `python tools/check_authority_manifest.py` (stdlib only); the
  regression test is `tests/test_authority_manifest.py`. A hash mismatch means
  the copy was edited or corrupted: restore it from provenance instead of
  "fixing" the manifest.
- Do not edit the copy to resolve a conflict. Conflicts are resolved by
  superseding wording in `AGENTS.md` or by an explicit owner decision.

## Superseded wording

Older master, supplemental and 2026-11-27 directives, older caps, permanent
draft-only rules and earlier integration-authority wording are
`SUPERSEDED_POINT_IN_TIME` where Rev3 changes them. They stay in the repository
as history: marked, not deleted, not retracted, and not silently rewritten.

Workforce count: Rev3 sets **8 concurrent Canopy/LacOS subagents + Hermes**
(nine project roles total, a ceiling and not a quota). Any `9 + Hermes`
(ten-role) reckoning is `SUPERSEDED_POINT_IN_TIME`. Current assignments still
finish on their authorized branch and worktree under A0.1; other Hermes projects
and global agent settings are out of scope (no-global-change).

## What Rev3 does not weaken

- Named holds **#151, #278 and #279** stand, with their specific hold reasons.
  #151 and #278 are never merged into `main`.
- Branch protection, independent review (no self-approval), security and
  high-risk approval gates, approved visual assets and hash locks, and final
  owner visual acceptance remain binding.
- **No agent merges to `main`.** Promotion to ready is not merge authorization;
  green CI alone is never merge authorization. Integration into a designated
  integration branch follows the review and exact-SHA checks in `AGENTS.md`.
- An independent agent review never substitutes for a required human approval,
  and a missing distinct human approver is recorded as an external blocker, not
  worked around.

## Precedence order

1. The Rev3 directive copy in this directory (controlling goal and procedure).
2. `AGENTS.md` (repository execution contract; points here and carries the
   `SUPERSEDED_POINT_IN_TIME` markers).
3. `docs/QUALITY.md`, `docs/ARCHITECTURE.md`, roadmap and product docs.
4. Anything older, including prior directives retained as history.
