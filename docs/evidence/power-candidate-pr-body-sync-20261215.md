# PR #1388 event-body sync (2026-12-15)

The foundation gate reads the pull-request body from the push event payload, not from a live API call. A body edit after a push is therefore invisible to that run and produces a false `COMMIT_SHA` contradiction. This commit exists solely to carry a fresh push event after the body was updated to the exact head in the `Commit tested` line.

No source behavior changes in this commit. All engineering evidence is in `docs/evidence/power-candidate-order-20261215.md`; all gate results must be read at the exact head named there.
