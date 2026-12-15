# Rust status install — verdict: NO PR (doc-only) — 2026-12-11

**Verdict: NO PR.** No performance cut is proposed for
`tests/test_c100_rust_status_install.py`. The build-once edit was measured
same-session against the pristine module and came out slower (+0.38 s),
so the >=20 s gate is not met and the edit was reverted clean. The wall
is the 22 per-test `run_install` bash installer subprocesses (37-50 s of
a ~53 s run), not the cargo build — and restructuring those subprocesses
means rewriting test bodies, which is out of this lane's scope. This
document is the deliverable: docs-only (cost 0), suite growth 0.

## Recorded vs live warm

- Module stem: `test_c100_rust_status_install`
  (file `tests/test_c100_rust_status_install.py`, 35 test methods,
  counted from source).
- Recorded cost: **158.615 s** — `tools/ci/module_timings.json`, stem key
  `test_c100_rust_status_install` = 158.615194 (re-read at HEAD for this
  verdict; trunk already contained, no merge required).
- Live warm baseline (settled measurement, prior lane): **25.297 s**.
- The two differ by ~133 s and both can be true: the recorded table is
  CI-side, measured under contention on shared runners; the live number
  is a warm-cache run on this host. The recorded figure must not be read
  as this host's cost, and the live figure must not be read as CI's. The
  pair below is same-session back-to-back, so its delta is the controlled
  comparison either way.

## The build-once pair (settled, same-session)

Verbatim settled numbers, not re-run for this verdict:

- Edited (build-once): **53.653 s**
- Baseline (pristine): **53.276 s**
- Delta: **+0.38 s slower** (53.653 - 53.276 = +0.377 s)
- Gate: **>=20 s saving NOT met**

The edit was reverted clean after the pair; no PR was opened for it. The
pair absolutes (~53 s) sit well above the 25.297 s live warm baseline,
which is why only the delta is decision-grade: a build-once change that
measures slower than baseline in the same session is not a cut under any
reading.

## Ranked wall (settled profile)

| # | Sink | Wall | Source anchor in this module |
|---|---|---:|---|
| 1 | 22 x `run_install` bash installer subprocesses | ~1.7-2.4 s each; **37-50 s** of the ~53 s pair run | `InstallerCase.run_install` at `tests/test_c100_rust_status_install.py:217-225`, driving the real `tools/qa/rust_status_install.sh` |
| 2 | `VersionContractTests` cargo build | ~0.25 s warm | Already once per class in `setUpClass` (`tests/test_c100_rust_status_install.py:103-119`); the build-once edit targeted this and gained nothing |
| 3 | Per-test `write_stub` | <0.1 s total | Definition at `tests/test_c100_rust_status_install.py:210-215`, called from `setUp` (line 206) |

Deleting the cargo build outright would cap the saving at ~0.25 s warm —
two orders of magnitude below the gate. The installer subprocesses are
the only >=20 s headroom in the module.

## Verdict

**NO PR.** Build-once cannot clear a 20 s gate here: the cargo build it
removes already runs once per class (~0.25 s warm), and the measured edit
was +0.38 s slower same-session. The only cut with >=20 s headroom is
restructuring the installer-subprocess pattern (22 `run_install` calls,
37-50 s) — for example installing once per class instead of once per
test. That changes what the tests prove: each invocation currently drives
the real installer script against a fresh temporary prefix, and several
tests pin second-invocation behaviour (idempotence, refusal exit codes).
Rewriting those bodies is a contract change, not a performance tweak, and
is out of this lane's scope; it would need its own lane with the refusal
contract re-proven.

## Pristine refusal tests (anchors for any future lane)

Three tests stayed pristine across the pair — the build-once edit did not
touch them — and they pin the installer behaviour any restructuring must
preserve:

1. `ForeignBinaryTests.test_refuses_to_overwrite_a_binary_without_a_manifest`
   — foreign binary at the target with no manifest: installer exits 3
   ("refusing to overwrite"), target bytes unchanged, no manifest written.
2. `ForeignBinaryTests.test_refuses_a_symlink_at_the_target` — symlink at
   the target: installer exits 3 and names the symlink; a host without
   symlink support skips instead of asserting.
3. `ManagedUpgradeTests.test_refuses_a_source_that_does_not_speak_the_version_contract`
   — source `--version` shape wrong: installer exits 4 ("version
   contract"), target never created.

## NOT RUN

- **`onlyone` (gated single-module run): NOT RUN in the pair runs — lock
  queue.** The pair numbers above are settled measurements from the prior
  lane; the sanctioned gated runner was skipped because the shared
  build/test lock queue was occupied. This doc lane re-ran nothing.
- **Full suite: NOT RUN.** Standing rule (named modules only); this
  verdict needed no suite run — every number above is either settled and
  cited, or re-read from `tools/ci/module_timings.json` and this module's
  source at HEAD.
- **VM: NOT RUN** (standing rule: NO VM).

## Scope of this change

Docs-only: this file, `docs/rust-install-verdict-20261211.md`, is the only
changed path. No test, ceiling, timings table, or product source is
modified. Suite growth within limit 0 (+0 statements, +0 test methods).
Trunk (`integration/canopy-plasma6-20261127`) was already contained in
HEAD at lane start; no merge was required.
