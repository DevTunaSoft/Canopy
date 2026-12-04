# ERRATA FD-831 — stale inline SHA-256 values in retained `compile.log`

**Additive erratum only.** This file records a documentary reconciliation; it does
not modify, retract, re-seal or reinterpret any retained artifact. Submitted as a
**NEW DRAFT PR** against `integration/canopy-plasma6-20261127` at exact base
`52f5690f5e5ba2d9081b02a8bddee523f19206e8`. No merge, approval, undraft,
release, CI-approval, visual-acceptance or other-project claim is made.

## 1. Scope labels

| Label | Meaning in this erratum |
| --- | --- |
| `INLINE_CLAIM_IN_IMMUTABLE_LOG` | A hash string printed inside the retained guest capture `agent122_runtime_artifacts/logs/compile.log`. It is a historical claim *about* guest bytes, not an editable tracked value. |
| `GUEST_PRE_FIX_SNAPSHOT` | The inline values were printed by `sha256sum` in the guest working copy `/home/canopy/canopy_stress_122` at `2026-11-29T03:40:07+00:00`, before two explicit subscriptions were added to one script and before transfer normalization on two modules. |
| `SEALED_PUBLICATION_BYTES` | The corrected hashes are SHA-256 of the retained, published file bytes at the exact base tip; they are present in both sealed manifests and are independently recomputed here. |
| `DERIVED_RECONSTRUCTION_SYNTHETIC` | The byte-level reconstructions below are computed in scratch from sealed bytes with Python `hashlib`; they are **not** new guest runs, new compiles or newly observed `sha256sum` output. |
| `NOT_RUN` | Fresh compile/guest execution, VM action, stress/adversarial operation, CI conclusions, release and visual acceptance. |

Predecessor finding: `reports/FD-831.md` (SHA-256
`ceec4203fc6265b31d49846083511b608cd21fbcf8257d6b539245ef8f91f27a`), which
classified the log as immutable retained evidence and recommended an additive
erratum. No sealed byte was changed between that finding and this erratum.

## 2. Exact stale values and corrected sealed values

All line numbers are 1-based from the retained files at the exact base tip.
Paths are relative to `docs/runtime_evidence_20261129/`.

| Log line | Subject | Stale inline SHA-256 (`GUEST_PRE_FIX_SNAPSHOT`) | Corrected sealed SHA-256 (`SEALED_PUBLICATION_BYTES`) | Sealed bytes |
| ---: | --- | --- | --- | ---: |
| `agent122_runtime_artifacts/logs/compile.log:17` | `agent122_scripts/host_event_bridge.py` | `7b0e2e171cd3dbcb325b76ad7ab4f5d8b6bba122ee93fc9766124d76f5ea2e7d` | `366916d3c9f72ef7f4c27233e93b6c5e00c449842fa410f6ac11b6c354a834db` | 3163 |
| `agent122_runtime_artifacts/logs/compile.log:22` | `agent122_scripts/pkg/canopy_core/host_events.py` | `2515da1ba93c7bf2218637fa4aa10261dcb4feb55d7e62bad41c2f37dcb576f4` | `6d4b31b7e268f375f3f8548e02be863c2afa728fce6458628077c1a8c8e1b895` | 16261 |
| `agent122_runtime_artifacts/logs/compile.log:23` | `agent122_scripts/pkg/canopy_features/reliability/native_host_event_ceilings.py` | `9a83191028dad99632383e19ccadbf58330a39365ad8fc958bebd1b591145b72` | `4dba15f5cc8336d0385168746cdb9b9d7b87fcd7fc9b7ce25f33dd84a86dc51d` | 10744 |

The corrected values occur independently at
`SHA256SUMS_agent122_20261129.txt:62/66/69` (original 79-entry agent122
manifest) and `SHA256SUMS.txt:85/89/92` (106-entry publisher manifest). Recomputing
SHA-256 from the three retained source files reproduces all three corrected
values. The other seven inline hash lines in the log and the binary line
`ca9f6ac4aa8f98e6021fd0573d6aa2f1155165396a9ca7b709ff3b376b778e8a` already agree
with the seals; only the three rows above disagree.

## 3. Byte reconstruction of each stale value (`DERIVED_RECONSTRUCTION_SYNTHETIC`)

`agent122_scripts/setup_compile.sh:12` runs a plain `sha256sum …` over the
**guest working copy** and pipes the result into `logs/compile.log`; the `===
HASHES` block is stamped `2026-11-29T03:40:07+00:00` at `compile.log:14`. It is
therefore a point-in-time guest snapshot, not a digest of the later sealed git
tree. Starting from the sealed bytes and applying only the stated byte edits
reproduces each stale value exactly:

1. **`7b0e2e17…` — bridge script.** Remove exactly lines 35–36 of the sealed
   `agent122_scripts/host_event_bridge.py`:
   `bus.subscribe("window.state.changed", on_window)` and
   `bus.subscribe("app.catalog.changed", on_catalog)` (98 bytes; final LF
   retained). The 3065-byte result hashes to
   `7b0e2e171cd3dbcb325b76ad7ab4f5d8b6bba122ee93fc9766124d76f5ea2e7d`.
   The 3163-byte sealed file with those two subscriptions hashes to
   `366916d3…`. This is an earlier guest copy captured before the subscriptions
   were present in the copy that was sealed and published.
2. **`2515da1b…` — `host_events.py`.** Remove only the final LF byte from the
   sealed 16261-byte file. The 16260-byte result hashes to
   `2515da1ba93c7bf2218637fa4aa10261dcb4feb55d7e62bad41c2f37dcb576f4`;
   the unmodified sealed bytes hash to `6d4b31b7…`. This is a transfer /
   normalization variant, not a historical repository revision.
3. **`9a831910…` — `native_host_event_ceilings.py`.** Remove only the final LF
   byte from the sealed 10744-byte file. The 10743-byte result hashes to
   `9a83191028dad99632383e19ccadbf58330a39365ad8fc958bebd1b591145b72`;
   the unmodified sealed bytes hash to `4dba15f5…`. Also a transfer variant.

FD-831 additionally reports that all 17 historical revisions of
`host_events.py` and all 8 revisions of `native_host_event_ceilings.py` were
hashed and none equals the two stale values; that historical sweep is inherited
from FD-831 and is not re-run here. The reconstructions above are exact byte
matches computed at the exact base tip and are the reason the inline values are
classified as stale guest snapshots rather than evidence of a wrong contract
source. The sealed copies remain byte-equal to the compile pin recorded in
FD-797 §3 / FD-831.

## 4. Integrity proof and preservation boundary

- `agent122_runtime_artifacts/logs/compile.log`: SHA-256
  `4531be939aab21a36cf79815a85af7d01a09d3550479b6c9d4f9dc36d4711dbb`
  (2488 bytes), git blob SHA-1 `32315daaaf89c856c0043db02a4c7e723eb9c716`
  at `52f5690…`. Sealed at `SHA256SUMS_agent122_20261129.txt:5` and
  `SHA256SUMS.txt:28`. Unchanged by this erratum (`INLINE_CLAIM_IN_IMMUTABLE_LOG`).
- `SHA256SUMS_agent122_20261129.txt`, its `.sha256` sidecar, both contract
  copies, all sealed scripts, all other sidecars and every pre-existing publisher
  `SHA256SUMS.txt` line: byte-for-byte unchanged.
- The publisher `SHA256SUMS.txt` gains **one added line** for this new erratum
  file, inserted as the first row to keep the manifest in filename sort order,
  as required by the publication README rule "every published file except
  SHA256SUMS.txt itself". All 106 pre-existing lines are preserved verbatim and
  in order; the original 79-entry agent122 manifest is not edited or recomputed.
- Rewriting the log would break both seals and falsify what the 03:40:07Z
  `sha256sum` actually printed; no backfill of corrected values into
  `compile.log` was performed or authorized.

## 5. Resource impact / evidence scope

Docs-only additive change. Measurements: `NOT_RUN` (no microbenchmark; no
runtime RSS, CPU or timing claim; `SYNTHETIC` applies only to the scratch
`hashlib` reconstructions, which are deterministic byte operations, not a
performance result). Screen-reader behavior: unchanged, `NOT_RUN` for any
assistive-technology test. No stability, security, accessibility or approved
visual property is traded for a gain. `NOT_RUN`: fresh compile, VM/guest
execution, CI conclusions, merge/approval, release and visual acceptance.

Evidence artifacts (outside the repository, SHA-256 from current bytes):
- `evidence/fd838_reconstruction.json` — SHA-256
  `fb1936953909fca885b956fe74f3e65097a56f0a371c4df02463890a4f9a7f46`
- `evidence/fd838_reconstruct.py` — the exact reconstruction script used.
Final commit/PR/report digests are recorded in `reports/FD-838.md`.
