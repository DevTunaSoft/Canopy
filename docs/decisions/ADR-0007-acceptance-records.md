# ADR-0007: A guest acceptance record may only say what was observed

Status: proposed, 2026-12-04

The normative tool for this decision is `tools/qa/acceptance_record.py` at
commit `2b5b4079` (PR #979), the head of this branch. The first committed
record written with it is `docs/evidence/accept-20261204/RECORD.json` at
commit `22edf3c3` (PR #987). That record is not on this branch; the commit and
path are given so every claim below can be read without depending on either PR
being merged. Line numbers refer to the tool at `2b5b4079`.

## Context

A guest run produces files, not conclusions. `tools/qa/acceptance_record.py`
writes one run as `canopy.acceptance-record/1`: five named gates in run order
(`host_doctor`, `vm_preflight`, `launch`, `capture`, `bundle`), exactly one of
three outcomes per gate (`passed`, `failed`, `not-run`), an evidence path for
every `passed` gate, a 40-hex `host_sha`, a guest identity, a positive
`window_seconds`, and a `not_observed` list. `--verify` refuses a passed gate
with no existing evidence, a missing or duplicate gate, a passing gate also
named in `not_observed`, a malformed SHA, and a zero or negative window.

The first record of the 2026-12-04 cycle was committed at 00:51 CST and
corrected at 00:56, 01:04 and 01:06. All four committed versions pass
`--verify` against the tool at this head. The three corrections were not
schema changes; they removed statements the schema had no way to see. That is
the reason for this ADR: the record's value is not that it validates, it is
that it can be corrected in public without the correction being mistaken for
the run.

The record is written by the operator who ran the gates, minutes after the
run, and that operator wants the run to have succeeded. The failure mode is
not forgery. Every file cited below exists. The failure mode is retrospective
coherence: the author knows the result they need, chooses the SHA and the
artefacts that make one story, and the verifier confirms the story is
internally consistent. A record written by the person who wants the run to
have succeeded will pass every check that only asks whether the record agrees
with itself.

## Decision

### 1. The rules

**R1 — A record may only say what was observed.** A gate outcome, an evidence
path and a `not_observed` entry must each point to something the operator saw
or to a file that carries it. Intent, expectation and "by design" are not
observations. *Tool check:* the gate names and outcomes are closed
(`tools/qa/acceptance_record.py:81-83`) and an outcome outside them is refused
(`:220-225`); `not_observed` entries must be non-empty unique strings
(`:182-193`). The tool cannot read the prose, so R1 remains an operator
obligation; Case 3 below is what happens when it is treated as one.

**R2 — `host_sha` names the code that produced the artefacts, not the tip at
the time of writing.** It must be the commit the guest built or checked out
for the run whose artefacts the gates cite. *Tool check:* the field must be
present and exactly 40 hex characters (`:123-127`); the help text defines it
as "the 40-hex commit installed in the guest" (`:457`). Ancestry, checkout and
build are not checked. If the binary's provenance is unknown, no SHA can
honestly fill the field; that fact belongs in `not_observed` (see §3).

**R3 — A gate passes only with an existing artefact.** A `passed` gate needs a
path, and the path must resolve, exist and be a regular file. *Tool check:*
`:234-252`, resolved relative to the directory holding the record (`:240-242`,
`:411-412`). Existence is the whole test: an empty file, an unrelated file, or
a file from another run all pass. Relevance is §3.

**R4 — `not_observed` is mandatory and is the most important field.** It must
name every claim the run did not establish, including the ones the author
wanted to make. *Tool check:* the field must be present and a list (`:176-179`),
entries must be non-empty and unique (`:182-193`), and a gate cannot be both
`passed` and named here (`:254-258`). An empty list is accepted: a probe
record with `not_observed: []` verified `OK`. The tool enforces that the field
exists, not that the operator looked. An empty list is a positive claim that
nothing was left unobserved; for a five-gate guest run that claim is almost
always false.

**R5 — An all-`not-run` record is valid and must be distinguishable from no
record.** *Tool check:* outcomes are a closed set (`:83`) and nothing requires
a `passed` gate; `--verify` prints `NOTE all five gates are not-run: this
record documents a run that did not happen` (`:423-428`); a missing file exits
2 with `cannot read record` (`:275-283`, `:405-409`). The file is the record
of a run that did not happen; absence is not a record at all. For an
all-`not-run` record, `host_sha` is the SHA the run would have exercised, as
the module docstring says (`:19-24`), not a SHA that was observed.

**R6 — `not-run` is not `failed`.** A gate that was not executed is `not-run`;
`failed` means it ran and did not pass. The distinction is what tells a reader
whether a gap is in the product or in the run. *Tool check:* the outcome
vocabulary is closed (`:83`, `:220-225`), but the tool cannot tell which
outcome is true.

**R7 — A committed record is corrected by a new commit, never by `--force`.**
*Tool check:* a write refuses an existing path without `--force` (`:363-369`),
and `--force` is available (`:486-490`); the tool cannot stop it. Git history
is the audit trail. The four versions of the 2026-12-04 record are what made
§2 possible. A correction commit must quote the sentence it replaces and name
the evidence that replaces it.

A verification pass therefore means one thing: the record does not contradict
itself. It does not mean the run happened as written.

### 2. The three corrections, as cases

All four versions below pass `--verify` against the tool at this head (checked
2026-12-04). These are not schema violations. They are statements the schema
could not test.

#### Case 1 — `host_sha` named a commit the guest never observed

*The record said:* `"host_sha":
"4ab27a5037187a8d57c6adafb493e83b173a17bf"` in the 00:51 and 00:56 versions
(`61140767`, `3d38caf1`). The 00:51 README called it "the integration trunk
commit this evidence is committed on top of".

*What was true:* in the 00:56 version the gated frames were produced by a
binary the guest built from `c470bccfdc31b7d9d9938b652d9d63cae6abdfd4` at
00:48; `4ab27a50` was the trunk tip at 00:51 and was never checked out or
built in the guest. In the 00:51 version the gated frames came from a
pre-existing binary whose provenance was unknown, so neither version's
`host_sha` named an observed commit. The 00:56 README already admitted that
the record "carries both values without reconciling them".

*Rule that now prevents it:* R2. `host_sha` must equal the commit named by the
build log or capture manifest, not the tip at write time.

*Why the verifier passed it:* 40 hex characters (`:123-127`). A SHA that
exists satisfies the field whether or not it ran.

#### Case 2 — Screenshots were attributed to a build they predated

*The record said:* the 00:51 version put `guest-03.png` in the `capture` gate
and `overlay-capture.log` in `launch`, under `host_sha` `4ab27a50`. `guest-03`
was captured at 00:15; the first guest build was at about 00:48, thirty-three
minutes later. The README said the binary's provenance was unknown, but the
record's passed gate still attached those frames to the record's SHA.

*What was true:* `guest-01`–`guest-06` came from
`./build/canopy-classic-spike` already present in the guest; no install or
build produced it (`installed_from: []`). Only `guest-07`–`guest-09` and
`trunk-run-c470bccf.log` came from the `c470bcc` build. The 00:56 commit fixed
the evidence set (`capture` → `guest-08-trunk-desktop.png`, `launch` →
`trunk-run-c470bccf.log`) but left `host_sha` at `4ab27a50`, so the
screenshots still named a commit they predated; the 01:04 commit fixed the
SHA.

*Rule that now prevents it:* R3, plus the binding rule that gate evidence must
be produced by the same run and build as `host_sha`, not merely exist.
`guest-03` existed, so `:243-247` passed it; that was the problem.

*Why the verifier passed it:* `exists()` and `is_file()` (`:243-252`). It
never reads a timestamp, a hash or a run identifier.

#### Case 3 — "Transparent by design" was a claim about intent, not an observation

*The record said:* `not_observed[0]` in the 00:51 version: "the window body
with no overlay open renders nothing: the 1200x750 surface is transparent by
design, so the empty body in guest-03 is not evidence of a fault." The README
described an "empty, fully transparent body".

*What was true:* `prototype/classic/Main.qml:32` anchors
`Wallpaper { anchors.fill: parent }` as the first full-size child;
`Wallpaper.qml` draws screen-sized artwork at the window's global position, so
the client area is a viewport into the wallpaper, and
`ApplicationWindow.color: "#eef2f8"` sits behind it and is never visible. The
window is opaque. The 00:56 commit retracted the claim to an "unresolved
discrepancy" because body pixels read wallpaper colours instead of `#eef2f8`;
that reading was also wrong, because it still inferred the paint from pixels.
The 01:06 commit settled it from the source.

*Rule that now prevents it:* R1. A design claim needs the source line that
implements it. A screenshot cannot distinguish an opaque window painting a
screen-aligned wallpaper from a transparent window. When pixels and source
disagree, record both and do not choose the explanation that makes the run
look clean.

*Why the verifier passed it:* `not_observed` strings are checked only for
non-emptiness and uniqueness (`:182-193`); "transparent by design" is a valid
string. The most important field is the least checked.

#### The common failure mode

Each false statement was plausible, passed the verifier, and was written with
the evidence in front of the author. The 00:51 record does not look like a lie;
it looks like a successful run, which is what its author needed. The
corrections happened because the author kept reading the artefacts and then
the source, not because any gate fired. The schema can enforce that a record
agrees with itself. It cannot enforce that the record agrees with the guest.

### 3. What the schema cannot do

**It cannot tell whether an artefact is relevant.** A passed gate needs a path
that exists (`:243-252`); nothing checks that the file was produced by this
run, by this build, or that it contains what the gate claims. The committed
record's `capture` gate cites one desktop frame and its `launch` gate cites
one application log. The record's own README says the eight-state harness's
`manifest.json` — carrying the built `git_sha`, the binary SHA-256 and the
`wmctrl` window list — is absent, "so the runs cannot be tied to a binary
hash, a capture trigger, or a window list." A different PNG of the same
desktop would pass just as well. *What would be needed:* a gate manifest per
artefact with the run identifier, production time, producing tool, artefact
SHA-256, `git_sha` and binary SHA-256, verified by the record tool; rejection
of zero-byte files; and a `capture` gate that requires the harness manifest
rather than any frame.

**It cannot tell whether the observation window was long enough.**
`window_seconds` only has to be a positive integer (`:162-174`); a one-second
window verifies (probe, 2026-12-04). The committed record declares 900
seconds, but its evidence spans two runs from 00:14 to 00:51 with a guest
build and a lock-screen re-entry between them, and the first README states
that the frames "are not a continuous recording of the declared window". The
tool cannot see either fact. *What would be needed:* `started_at` and
`ended_at` in the record, a timestamped event log or continuous capture per
gate, a verifier that checks each artefact's time or digest against the
window, and a minimum window per gate (the eight-state capture must cover all
eight states, not one frame). A still image cannot establish an observation
window; only a continuous record or a timestamped log can.

**It cannot tell whether the build is the one CI produced.** `host_sha` is
shape-checked only (`:123-127`) and `installed_from` is a list of positive
integers only (`:129-145`); there is no CI build identifier, artefact digest
or attestation. The final record's own `not_observed` says no diff against a
CI artefact exists, and no build log was kept, so the record can say which
commit was built locally but not that CI produced that binary. *What would be
needed:* CI emits an artefact digest with an attestation (for example
`gh attestation verify` against a SLSA provenance file); the guest computes
the SHA-256 of the binary it actually ran; the record carries
`ci_artifact_sha256` and `guest_binary_sha256`; `--verify` compares them and
refuses a mismatch. `installed_from` should be checked against the merge
commits reachable from `host_sha`, not trusted as integers.

**It cannot tell who wrote the record or when.** There is no `recorded_at`,
operator or signature field; the git commit is the only timestamp and
identity. *What would be needed if the record must stand alone:* those schema
fields plus a signed commit. Until then, the README beside `RECORD.json` is
part of the record, and an unsigned record is only as good as its commit.

### 4. The operator's checklist

Write the record as if the next reader will try to falsify it, because that is
what the next reader should do.

Before the run:

- [ ] Resolve the commit before boot and write it down: `git rev-parse HEAD`.
      It is not the tip at the end of the night.
- [ ] Record the guest name, resolution and OS. One record is one run, not one
      directory of related runs.
- [ ] Create an empty evidence directory; every gate writes into it.
- [ ] Set the observation window and start a clock. If you cannot state when
      it starts and ends, you do not have a window.
- [ ] Hash the binary you are about to run; keep the build log even if it is
      noisy.

During the run:

- [ ] Run the five gates in order. When a gate is skipped, mark it `not-run`
      at that moment, not when writing up.
- [ ] For every `passed` gate, put the artefact in the record directory and
      note the command that produced it and its time. For `capture`, use the
      eight-state harness manifest, not a screenshot.
- [ ] Write each thing you wanted to claim but did not see into
      `not_observed` while it is still fresh.

After the run:

- [ ] For each `passed` gate ask: was this file produced by this build, in
      this run? Check its time, hash or run identifier. If it predates the
      build, it cannot be gate evidence.
- [ ] Confirm `host_sha` against the build log. If the binary's provenance is
      unknown, no SHA names it; say so in `not_observed`.
- [ ] Write `not_observed` before the summary. If it is empty, ask again what
      you did not see; the answer is never nothing.
- [ ] Run `--verify`, commit the record and the artefacts together, and state
      the run's limits in the commit message.
- [ ] To correct a committed record, make a new commit that quotes the false
      sentence, states what was true, and cites the evidence. Do not use
      `--force` on history that has been pushed.

## Consequences

- A `--verify` pass is a consistency result, not an acceptance result. The
  record is evidence about what the operator wrote down, and only the
  artefacts and the source can make it evidence about the guest.
- The 2026-12-04 record now carries its corrections in its history and in the
  README's "two wrong readings" section. That is the intended shape: the
  record is a claim under git, and a correction is visible rather than clean.
- The all-`not-run` record remains valid. It must not be "fixed" by marking
  gates `failed`; that would replace a gap in the run with a false claim about
  the product.
- A future `canopy.acceptance-record/2` should add `run_id`, `recorded_at`,
  `started_at`, `ended_at`, per-gate artefact digests, `ci_artifact_sha256`
  and `guest_binary_sha256`. Until then those facts belong in the README and
  in the commit message, not in prose that the schema will validate as true.
- This ADR changes documentation only. The tool and the committed record are
  not modified by it.

## Alternatives rejected

- **A prose report with no schema.** It cannot refuse a passing gate with no
  file, and the 00:51 record would have been a paragraph rather than a
  checkable claim. The schema caught the mechanical omissions; it did not
  catch the three statements above, but it made them locatable in history.
- **Omit `not_observed` and record only what passed.** That converts every
  untested claim into an implied pass. The all-`not-run` record exists
  precisely so that a run that observed nothing can still be written down.
- **Trust `--verify` as proof of the run.** All four versions of the 00:51
  record pass; the first three contain a false statement. Verification is
  necessary and not sufficient.
- **Refuse all-`not-run` records.** It would make the honest record of a
  failed attempt impossible, and the next best option — no record — is
  indistinguishable from a run nobody tried.
- **Let `host_sha` be null or "unknown".** Tempting for the first run's
  pre-existing binary, but it would make a run with no provenance look like a
  record with a SHA-shaped hole. If that case needs first-class support, add
  an explicit `provenance: unknown` field in version 2; do not weaken the
  field that names the observed code.
- **Force-push corrections so the record looks clean.** It would erase the
  only evidence that the record was corrected, which is the most useful thing
  in it.
