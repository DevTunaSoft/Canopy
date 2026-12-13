# ADR-0006: The merge train refuses rather than guesses

Status: proposed, 2026-12-04

## Context

`tools/qa/merge_train.py` merges pull requests into an integration trunk: it
keeps every admitted branch's CI in flight at once and spends the serial part
only on the merge itself. That is worth doing because the serial shell loop pays
a full Qt evidence rebuild per pull request, so throughput was bounded by build
time rather than by reviewable supply.

The price is that the tool holds no credentials and no model of GitHub beyond
five calls (`GitHubClient`, lines 190-201): the trunk head, one pull request, its
changed paths, a server-side merge of the trunk into the branch, and the merge
of the branch into the trunk. Everything else it knows, it inferred, and it
inferred it wrong seven different ways on 2026-12-03 and 2026-12-04. Each
failure was repaired under pressure by adding a refusal, and every one of those
refusals looks like friction to the next person who sees it. This record exists
so that the friction is legible before someone removes it.

The failures, in the order the runs produced them:

- **the missing confirmation** — halted `MERGE_UNCONFIRMED` with `merges=0`
  after a real merge, twice.
- **the ambiguous sync** — halted every admitted branch because a no-op sync
  answered "merged" with the same head.
- **the phantom head** — refused eleven branches seconds after syncing them;
  the next run refused twenty-six of twenty-nine.
- **the twenty-seven refusals** — merged two of thirty-three; refused the rest
  at heads the train itself had created.
- **the sixteen lost pulls** — sixteen queued pulls lost to one `gh` exit 1
  with no HTTP status.
- **the eighteen lost pulls** — eighteen queued pulls lost to one `HTTP_409`
  about a single branch.
- **the two trains** — two trains interleaved on one trunk; eleven refusals and
  a merge nobody could attribute.

One more failure has no batch number because it was not a crash: a branch
carrying a stale pin merged while the trunk was red. It is the reason for rule 7
below, and it is the one failure this tool cannot fix by refusing harder.

Read at `1dc8f251` (`tools/qa/merge_train.py`, 1409 lines;
`tests/test_c100_merge_train.py`, 53 tests). Part of the repair for three of
these (the twenty-seven refusals, the sixteen and the eighteen) sits on
`fix/merge-train-merge-confirmation-lf` and is not yet in this trunk; the gaps
are named under rules 3, 4 and 5 rather than papered over.

## Decision

### 1. One train per trunk, and the lock names its holder

`train_lock()` (`tools/qa/merge_train.py:1314`) is entered in `main()` before the
first API call (`:1389`). The lock file contains the holder's pid; a lock whose
pid is dead is reclaimed once (`:1332-1340`), a live one raises `TrainLockError`
and `main` returns 3 (`:1393-1395`). The default path is derived from the trunk
name (`_default_lock_path`, `:1354`), so two trunks do not contend and two trains
on one trunk cannot both start.

**Failure, the two trains.** Two live runs interleaved their syncs and merges on
one trunk. Each read the other's merge commit as an unexplained head move;
eleven branches were refused `HEAD_CHANGED`, and the log contained a merge
neither run could claim. No amount of per-pull strictness fixes this: the
strictness is what turned the interference into eleven refusals. The rule is
that a second train must fail before it writes, and that the file it trips over
says whose process to look at.

The lock is a local file, so it excludes trains on one machine, not two
operators on two machines. That limit is real and is not covered by this ADR.

### 2. Refuse at merge when the head moved for any reason other than the train's own sync

`_merge_one` (`:544`) re-reads the pull immediately before merging and requires
the state to be `OPEN` and the head to be the exact SHA it tracked (`:572-578`);
anything else is `HEAD_CHANGED` and the pull is dropped from the run. The merge
call also carries `sha=expected_head` (`GhClient.merge`, `:1218`), so GitHub
refuses atomically if the head moves between the read and the write; a `409` on
that call becomes `HEAD_CHANGED` (`:1224-1225`). The same comparison is enforced
in `_poll_once` (`:502`), in `_recheck_after_merge` (`:657`) and in `_sync`,
where a stale expected head returns `SyncResult("STALE")` without writing
(`GhClient.sync_branch`, `:1189`).

**Failure, the phantom head.** The sync call answers with the merge commit it
made before the branch index publishes it, so a read taken immediately after a
sync returned the pre-sync head. The train recorded a head the branch no longer
had and then refused the real one as somebody else's change: eleven branches in
one run, twenty-six of twenty-nine in the next. The strictness is not the bug
and is unchanged. What changed is which head is adopted: `_adopt_head`
(`:844-858`) waits up to twelve one-second reads for the index to agree with the
head the sync reported, and falls back to the reported head. The same family
produced a second halt: GitHub answers a sync that had nothing to do as merged
with an unchanged head, which is up to date, not ambiguous (`:749-759`).

The rule is that a sync answer is not branch state. Only the pull's own reported
head is compared, and only after the index has had a chance to publish it.

### 3. Re-evaluate a head the train created, bounded

When the head differs from the tracked one, `_merge_one` asks whether this run
published that head (`_sync_heads`, populated in `_sync`, `:766`). If it did,
the head is adopted and the pull goes back to `EVALUATE` instead of being
refused (`:560-571`). A head from anyone else is still `HEAD_CHANGED`.

**Failure, the twenty-seven refusals.** Batch ten merged two of thirty-three.
The trunk advanced while branches waited, the train re-synced them, and the
merge phase saw a head it had just created and called it a change by a stranger.
Twenty-seven branches with green checks at the head they now had were discarded.
The distinguishing fact is not "the head moved" but "did this run move it", and
that is a question only the train can answer because only the train holds the
set of heads it published.

**Bound, and the gap at this head.** Membership in `_sync_heads` is bounded
today only by `per_pr_deadline_s` and the poll-round ceiling; there is no count
cap, so a branch pushed in a loop is re-evaluated until the deadline. The cap
(`MAX_READMISSIONS = 2`, then `HEAD_KEPT_MOVING` with both heads and the attempt
count) and the shared path across poll and post-merge recheck are in
`43aa514e` on `fix/merge-train-merge-confirmation-lf`. At `1dc8f251` the
re-admission exists only on the merge path; `_poll_once` and
`_recheck_after_merge` still refuse a moved head unconditionally.

### 4. A 4xx is a verdict about one pull, not a verdict about the client

`GhClient.merge` maps `409` to `HEAD_CHANGED`, `405` to `NOT_CLEAN` and `422` to
`CONFLICT` (`:1224-1229`); `sync_branch` maps `409` to `CONFLICT` (`:1200-1201`),
which the train turns into `SYNC_CONFLICT` (`:729-731`). Each of those answers is
a verdict about that branch: it moved, it may not be merged, it conflicts.
Everything else raises and halts.

**Failure, the eighteen lost pulls.** One `HTTP_409` raised on #874 ended the
run and skipped the eighteen queued pulls behind it, although the 409 was about
that one branch's conflict. A batch is a list of independent decisions; a
verdict about one of them must not be able to end the list.

**Gap at this head.** The mapping is on the write path only. A `409` or a `404`
raised on a *read* (`pull`, `changed_paths`) still reaches `_call` and halts the
run as `CLIENT_ERROR` (`:918-928`); a probe confirms the token is `HTTP_409`
while `merge` returns a verdict for the same status. `08def3e9` adds `404
NOT_OPEN` and applies the four tokens wherever a result is in hand, keeping the
halt when no result exists.

### 5. Retry transport failures only

The rule: a failure that says nothing about the pull request may be asked again;
a failure that is a verdict may not.

**Failure, the sixteen lost pulls.** One `gh` invocation exited 1 with no HTTP
status. That is the CLI or the network hiccuping; the train treated it as fatal
and skipped sixteen queued pulls. Nothing about the sixteen had changed.

**Gap at this head.** No retry exists. `GhClient._run` raises `GH_TRANSPORT` on
the first failure (`:1071-1082`) and `_json` raises on any non-zero exit
(`:1084-1087`), so one invocation is one attempt and `_error_token` reports
`GH_EXIT_1` (`:1099-1103`). A probe confirms: one read, one invocation,
`GH_EXIT_1`. `19dbc5e8` adds three attempts with a doubling backoff for
transport failures, exit 1 without an HTTP status, and 5xx/429/408, and keeps a
4xx raised on the first read.

The asymmetry is the point. Retrying a verdict turns a clear refusal into a slow
one and can hide a permission or path error behind three identical failures.

### 6. Confirm a merge by polling both the pull and the trunk inside a bound

After the merge call returns, `_merge_one` requires two facts before counting it:
`_await_merge` (`:860`) polls the pull until its state is `MERGED` at the exact
head, and `_await_trunk` (`:882`) polls the trunk until its SHA differs from the
one recorded before the merge. Both run inside `confirm_seconds` (default 180,
`TrainLimits`, `:219`); expiry halts `MERGE_UNCONFIRMED`. `GhClient.pull` maps
REST's `state: closed` with `merged_at` set to `MERGED` (`:1134-1135`), because
REST never returns the word.

**Failure, the missing confirmation.** Run one halted `MERGE_UNCONFIRMED` with
`merges=0` after #895 had merged at 21:54:33Z and the trunk had moved to
`07943b25`: a single immediate read is not a confirmation. Run three merged #886
at 22:17:23Z and halted seven seconds later for the other reason: the
confirmation read saw `CLOSED` and called it a failed merge. A 200 from the
merge API is not evidence. The trunk moving is.

### 7. Green CI is never merge authorization on its own

`_merge_one` requires `OPEN`, the exact evaluated head, and
`merge_state == clean`, in that order (`:572-584`). `_admit` refuses a draft, a
wrong base, and a diff touching a pinned owner asset before any CI state is read
(`:682-695`, `protected_asset_hit`, `:309`). No CI result can satisfy those
gates, and the trunk-moved assertion in rule 6 is required before the merge is
counted.

**Failure, the stale pin on a red trunk.** A branch carrying a stale pin merged
while the trunk was red. Its checks were green at its own head. Nothing in this
tool reads trunk check state, and nothing in it reads pin state. CI answered a
question about the branch; the merge was a question about the trunk.

This rule is a boundary, not an enforcement. The train cannot become the thing
that decides a trunk is healthy, and it must not pretend a green branch implies
one.

## What the train does not do

- **It does not judge whether a change is good.** `merge_state == clean` is
  GitHub's required-check verdict at that head. The tool never reads a diff for
  meaning; `PROTECTED_ASSET` is a path match against a fixed tuple (`:83-106`),
  not a review.
- **It cannot see a red trunk's cause.** The client's trunk call returns one
  SHA (`trunk_head`, `:1116`); there is no check-run, status or commit-status
  call anywhere in the file. `_await_trunk` proves the trunk moved, not that it
  is healthy.
- **It does not move pins.** It refuses a diff that touches a pinned asset,
  which is the opposite operation. No pin value is read, compared or written.
- **It does not resolve conflicts.** `422`, `409` and a conflicting sync are
  refusals (`MERGE_CONFLICT`, `SYNC_CONFLICT`). Nothing rebases, edits or
  force-pushes; the only branch write is the server-side merge commit in
  `sync_branch`.
- **A clean run does not mean the product works.** The suite is 53 tests against
  an injected fake client with no network and no window. A clean run means those
  pulls merged, in that order, at those heads, and nothing more. Acceptance is
  [ADR-0003](ADR-0003-live-claims-versus-self-tests.md)'s problem.

## The operator's checklist

Before the run:

1. `--dry-run` with the same `--prs` list. It makes no write; it prints
   `WOULD_MERGE`, `WOULD_SYNC`, `WOULD_WAIT`, `WOULD_CONFLICT` and the refusals.
2. Know which lock you will take: `--lock-path`, or the default under the temp
   directory named for the trunk. Exit 3 means another live train; read the pid
   in the file before deleting anything.
3. Always pass `--events PATH`. stdout is a convenience; the file is the record.
4. Treat `--max-merges` as a budget, not a target. Start below what you believe
   you can land.

In the log:

- `run_start` carries the trunk, the pull list and every limit in force. The run
  ends with `run_stop` then `run_summary`; `seq` is dense, so a gap means a
  truncated file.
- `pr_synced` with `attempt` above 1 means the trunk moved while the branch
  waited. Normal, but the count is the signal: a branch syncing repeatedly is
  losing a race, not making progress.
- `pr_uptodate` in place of `pr_synced` means GitHub had nothing to merge: the
  branch already contained the trunk. It is not an error and it is not a skip.
- `pr_merged` must carry a `merge_commit` and a `trunk_sha` that differs from
  the previous one. If either is missing, the run halted rather than counted it.
- `pr_refused` carries the whole story: `HEAD_CHANGED` on a head you did not
  push means something else is writing to the branch; `PROTECTED_ASSET` names
  the file.
- `run_halted` plus exit 2 means the train stopped to avoid guessing. Read
  `reason` and `detail` before touching anything.

Stop the train instead of letting it grind when:

- it has halted at all: do not re-run to get past a halt, fix what it named;
- the same reason appears twice in a row, or one refusal reason covers more than
  a few pulls: the environment changed, not the pulls;
- a full batch ends with `merges=0` after one sync round: heads are moving for a
  reason the train cannot see, and the next step is to find who else is writing;
- it reports `MERGE_UNCONFIRMED`: check the trunk by hand first, because the
  merge may well have landed;
- branches that were clean earlier start timing out: CI is not progressing, and
  the runner is the problem, not the train.

## Alternatives rejected

- **Trust CI's SHA instead of re-reading the head at merge time.** Rejected
  because a head can move between the check and the write, and a green verdict
  would then authorize a commit nobody evaluated. The merge API's `sha`
  parameter is the only atomic check available to a client with five calls.
- **Adopt whatever head the branch reports after a sync.** Rejected because
  that is the phantom head with the sign flipped: the train would follow any
  push, including one that invalidated the CI it was about to trust. The head
  must be one this run published, and the count of moves must be capped.
- **Treat every 4xx as fatal.** Rejected: eighteen pulls.
- **Retry everything.** Rejected because a 404 on a path is not improved by
  asking again, and a retried verdict is a slow refusal with a worse log.
- **One train per trunk by convention.** Rejected: two trains, eleven refusals,
  one unattributable merge.
- **Block merges on a green trunk.** Rejected because the client cannot read
  trunk check state at all, and because the branch that fixes a red trunk must
  be able to merge while it is red. Trunk health belongs to a gate that can see
  it; the train can only record that the trunk moved.
- **Let the train update pins so a stale pin cannot merge.** Rejected because a
  merge tool that edits pins can make its own input green. Pin movement is a
  separate authority with its own evidence.

## Consequences

- A refusal is not a retry. Each one costs an operator a look; that is the
  accepted price of a trunk that only ever merged something evaluated.
- Every new refusal needs a test and a named symptom, or it is a preference
  wearing a stop reason.
- Bounds are budgets. Raising `--max-merges` or `--confirm-seconds` changes how
  long the train tries, never what it accepts. Raising `--max-concurrent`
  changes how much CI is in flight, not the merge order.
- If a rule here is wrong, amend this record with the failure that proves it.
  Do not delete the rule quietly; every rule in this file was bought with a
  lost batch.
- Until `fix/merge-train-merge-confirmation-lf` lands, rules 4 and 5 are only
  partly enforced at `1dc8f251`, and rule 3 has no count cap. An operator on
  this head must assume that a 4xx on a read, or a bare `GH_EXIT_1`, still ends
  the batch.
