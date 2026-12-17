# Next Tasks

## Immediate

1. Review PR #821 (`feat/c100-consolidated-integration-20261129` @ `120dbd5`, holds all 100 c100 tasks) and promote to ready only after exact-SHA checks. PRs #811-#818 and #820 are closed as superseded; no separate review needed.
2. Keep PR #821 (`integrate: consolidate all 100 c100 tasks into plasma6`) as the integration/consolidation entry point; do not merge without a distinct human approving review.
3. Record any remaining acceptance gates (Mint guest, owner visual) as `NOT RUN` until executed.

## Completed

- All 100 c100 tasks implemented.
- Full suite on `120dbd5`: 5531 tests run, 0 failures, 52 skipped.
- Docs-only c100 completion status recorded (this change).

## Blocked tasks

- Owner visual approval: not granted.

## Not blocking (NOT RUN)

- Linux Mint is no longer a target, so Mint acceptance does not block current work.
- Linux Mint guest acceptance: NOT RUN.
- Real installed-application launch and window focus on Mint: not tested.
- Five-minute idle measurement on Mint hardware: NOT RUN.

## Do not do

- Do not generate or modify artwork or assets.
- Do not merge to `main` without owner authorization and all release gates.
- Do not treat green CI as release approval.
- Do not create duplicate documentation-only PRs beyond this status update.

## Superseded point-in-time statements

- SUPERSEDED_POINT_IN_TIME: the Mint acceptance notes above were a point-in-time queue item. Mint is no longer a target; those notes are retained as historical text, not as current tasks, and no Mint guest run is claimed.
