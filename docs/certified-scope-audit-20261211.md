# Certified-scope audit — 2026-12-11

Analysis only. No code, gate, manifest or claiming file was changed by this
audit. Base: `integration/canopy-plasma6-20261127` at the tip named in the
task brief; all line citations are to that tree.

> Correction (CDX-FIX-QA06, measured at exact head
> `05273f286b4cca959efe4eebd2de0fbb94f1b064`): the shipped-archive absence
> claims in the §SBOM section and in Non-claim 6 were stale. They are marked
> `SUPERSEDED_POINT_IN_TIME` below. The tracked KPackage at this head embeds
> the four FOSS documents and `SHA256SUMS`; no signature, trusted
> distribution, release or owner acceptance is claimed here.
>
The audit searched the whole tracked tree (`git grep`, excluding `scratch/`
working artefacts and `docs/runtime_evidence_20261129/` snapshots) for
`certif*`, `attest*`, `accepted base(s)`, and the certification-adjacent
vocabulary that readers misread as certification (`approved`, `verified`,
`acceptance`, `CI-SCOPED`, Shell-Pack `trust`).

## Verdict

**There is no positive “certified” claim in the tree.** The string
`certified` occurs zero times in tracked files. Every `certif*` hit is one
of: (a) an explicit *negation* (“not a … certification”, “does not certify …
”), (b) the credential-field denylist tokens `cert` / `certificate`, or
(c) the idiom “a test that certifies a defect/stale value”. No gate, manifest
or workflow issues a certificate, and no doc asserts certified scope for the
product, a component, a base, an asset or a release.

The one certification-*adjacent* mechanism that can be misread as a
certification is the SBOM accepted-base waiver. Its live claim text is
careful and its gate is real, but it is a **time-boxed waiver of a stale
base**, not a certification of the current tree — and it lapses on
`2027-03-06`. Two wording risks remain where a reader (or a future editor)
could overstate a gate: the prototype README’s “five-second” smoke duration
(no longer the gate’s shape), and any shorthand that drops the SBOM’s
`DRAFT_EVIDENCE_NOT_RELEASE` status, its file-presence scope, or the waiver’s
expiry/agent authorship. Exact replacement wording is proposed below; the
claiming files were **not** edited in this lane.

## Claim table

“Claim” = the strongest assertion a reasonable reader takes from the cited
text. Verdicts: **holds** (gate proves exactly that), **holds-as-negation**
(the text correctly denies certification), **overstates** (text runs ahead
of its gate; replacement wording given), **thin** (gate exists but proves
less than the surrounding prose implies).

| # | Claim (as a reader takes it) | Source | Proving gate / test | Verdict |
|---|---|---|---|---|
| 1 | The Ubuntu Actions run is “not a visual-quality certification, KDE Plasma 6/KWin acceptance, desktop-session test, or performance measurement” | `prototype/classic/README.md:142` | `.github/workflows/classic-qt.yml` (“Headless startup smoke test”, Xvfb) + `docs/PLASMA6_PIVOT.md` | **holds-as-negation** — scope correctly denied. One factual slip in the same sentence: “five-second” (see §Proposed wording A). |
| 2 | The Mint classic-QT smoke PASS “does not certify visual quality, optical icon alignment, Nemo/Firefox launch/focus, window management, accessibility, crash resilience, 5-minute RAM/CPU performance, reboot/rollback, or a full alternative desktop session” | `docs/archive/DO_NOT_USE_HISTORICAL_ONLY/MINT_CLASSIC_QT_SMOKE.md:57-65` | Historical runner description in the same file; archived, DO_NOT_USE | **holds-as-negation** — correctly scoped; archived status prevents live reliance. Do not promote this PASS definition to a current gate. |
| 3 | “A test that certifies a defect is worse than no test” / “the copy can certify the stale value” / “not certifying a defect on trunk” | `docs/evidence/BUG_PINNING_TESTS_20261204.md:8,81`; `docs/evidence/banned-tests-audit-20261206.md:96`; `tools/qa/bug_pinning_tests.py:30,533`; `tests/test_classic_settings_reachability.py:382` | `tools/qa/bug_pinning_tests.py` + `tests/test_c100_bug_pinning_audit.py` (classifier contract) | **holds (idiom, not a certificate)** — “certify” here means “vouch for by asserting”. No certification claim about the product. Note `docs/QUALITY.md:461-463`: the audit classifiers are contract-tested but have no caller in a workflow, so green says the classifiers work, not that this repo is defect-free. |
| 4 | Field names `cert` / `certificate` (and `private`, `signature`, `accesskey`, …) are refused as credential-bearing IPC/event field names | `canopy_core/host_events.py:57`; `canopy_features/apps/environment_allowlist.py:52`; `canopy_features/security/ipc_message_schema.py:59`; mirrored in `prototype/classic/NativeHostEventContract.h:88` | `tests/test_c100_security_host_event_credential_fields.py:27` (`SHORT_CREDENTIAL_ALIASES`; compound names rejected) | **holds** — this is a denylist *against* credential-shaped names. It certifies nothing; it refuses names. Benign names containing the substring (`monkey_count`, `keyboard_layout`) stay accepted — the alias refusal is whole-component, not substring. |
| 5 | The URI gate “does not accept or reject on the basis of remote state, certificates, reputation lists, proxies or environment variables” | `rust/canopy-core/src/uri_gate.rs:19` | Rust port contract vs `canopy_features/apps/safe_uri_open.py`; no I/O by design | **holds-as-negation** — correctly denies any certificate-based decision. There is no TLS/certificate verification in this gate and none should be implied. |
| 6 | The PNG header reader “reads no pixel data and never certifies a file” | `tools/qa/frame_measure.py:178` | `decode_png` below it still produces the named error; header read only bounds allocation | **holds-as-negation** — explicitly refuses certification semantics. |
| 7 | SBOM describes the current tree (`foss-evidence` green ⇒ SBOM is current) | `SBOM.json:3,7-8` (`status: DRAFT_EVIDENCE_NOT_RELEASE`, `base_commit: 5ac9badf…`, scope “…evidence only; no rebuild of an existing archive”); gate contract `tools/check_foundation.py:9-13` | `tools/check_foss_evidence.py:46 acceptance()`, `:78 validate()`; `tests/test_foss_evidence.py` (9 tests) | **thin / overstates if the status is dropped** — see §SBOM below. The gate proves file presence, byte-exact licence digests and `UNKNOWN` preservation, plus *either* base==HEAD *or* a dated accepted base. It does **not** prove the SBOM inventories this tree. |
| 8 | The accepted base `5ac9badf…` is accepted for `SBOM.json` until `2027-03-06` | `SBOM.accepted-bases.json:5-9` | `acceptance()` requires non-empty `accepted_by`/`reason`/`expires_on` and unexpired date; `test_stale_base_against_the_tree_fails_and_an_accepted_base_passes` | **holds (as a waiver, not a certification)** — live check on this tree prints the `NOTE:` naming expiry and author, then `PASS`. Distance at audit tip: 2,761 commits (`git rev-list --count 5ac9badf…cf211f4f`). Expires `2027-03-06`; after that the gate is red until re-reviewed or the SBOM is regenerated. |
| 9 | Dependencies are inventoried / licences verified for shipped code | `CANOPY_HERMES_AUTHORITY.md:113,160` (requirement, not a claim of completion); `docs/QUALITY.md:477-478` (explicit non-proof) | `tools/check_foss_evidence.py` checks required files + `UNKNOWN` markers, “not a resolved dependency list” (`docs/QUALITY.md:477`) | **holds as a requirement; does-not-prove as a result** — 12 of 14 SBOM components are `UNKNOWN`; gaps `THIRD_PARTY_LICENSES_UNVERIFIED` and `SHIPPED_ARCHIVE_HAS_NO_LICENSE_NOTICE_SBOM` are `OPEN`/`UNKNOWN` in `SBOM.json`. Never paraphrase as “licence-verified dependencies”. |
| 10 | Green CI / `CI-SCOPED` evidence implies whole-product, native-session, security or visual correctness | `AGENTS.md:98-101` (“CI-SCOPED means tested only in the stated source/Ubuntu Actions context; it is not a whole-product success or proof of native Plasma session, compositor, usability, security or visual correctness”) | Workflow step labels are themselves scoped (`classic-qt.yml:489` “SYNTHETIC CI-SCOPED … (real 5-min PSS/GPU/wakeups NOT_RUN)”) | **holds-as-negation** — the repo consistently refuses this inference. Any external summary that upgrades CI green to product certification contradicts `AGENTS.md` and `CANOPY_HERMES_AUTHORITY.md:12` (“Never promote synthetic or CI-scoped evidence into native desktop, guest, release or visual acceptance”). |
| 11 | Approved assets / visual baselines are “approved” because a pin/digest gate is green | `prototype/classic/assets/approved/manifest.json:3`; `tools/qa/visual_baselines/manifest.json` (“Approved acceptance captures stay outside the repository…”); `tools/protected_asset_guard.py:1-16`; `tools/check_screenshot.py` header | Pin guards prove bytes==pin; `check_screenshot.py` proves counts (“never decides whether a frame looks right”); `docs/QUALITY.md:447-449,479-480` | **thin — overstates if “approved” is read off the gate alone.** The guard proves identity, not approval, originality or quality: “A green protected-asset guard says the bytes equal the pin, not that the artwork is approved, original or good” (`docs/QUALITY.md:447`). Approval is an owner/human act (`AGENTS.md:61`, `CANOPY_HERMES_AUTHORITY.md:95,175`); the gates only freeze the approved bytes. |
| 12 | A Shell Pack with `trust: "first-party"` is trusted/certified | `canopy_features/shellpack/loader.py:29` (“The `trust` field is a *declaration*, not proof”); `host.py:61` (“It does not authenticate `trust`”); `installer.py:24` (“Trust is never decided here”); `docs/QUALITY.md:475` | Loader enforces policy over the *declared* value; no signature verified, no pack code executed (`tools/check_shell_pack.py` is metadata validation only, `AGENTS.md` Shell-Pack paragraph) | **holds-as-negation** — correctly denied in code and docs. `trust` must never be described as authentication, signing or certification. |
| 13 | Snapshot records establish Mint/Qt/visual acceptance | `canopy_features/windows/window_session_snapshot.py:23-25` and siblings (`acceptance` always `NOT_ESTABLISHED`, `MINT_ACCEPTANCE_PROVEN = False`); forbidden-key assertions in `tests/test_c100_windows_window_session_snapshot.py:280`, `tests/test_c100_reliability_host_reliability_snapshot.py:260`, `tests/test_c100_reliability_session_lifecycle_snapshot.py:285` | Snapshot constructors hard-code the negative constants; tests assert `approved`/`mint_ran`/`qt_accepted` never appear in encoded output | **holds-as-negation** — the strongest anti-certification pattern in the tree: acceptance cannot be flipped by caller input. |
| 14 | Production-ready / release-ready product | `AGENTS.md:91` (precondition for *claiming*); `CANOPY_HERMES_AUTHORITY.md:162` (“No public release or production-ready claim until all applicable P0 gates pass and the owner accepts the final visual/product result”) | `docs/RELIABILITY_99_GATE_AUDIT.md` (99 review *questions*, not 99 passed tests, `AGENTS.md:93-95`) | **holds-as-negation** — readiness is explicitly gated on P0 evidence + owner acceptance. No doc asserts it. |

### Certification-adjacent tests (grep `certif` in `tests/`)

Exactly two hits, neither a certification gate:

- `tests/test_c100_security_host_event_credential_fields.py:27` — the
  credential denylist (row 4). Proves refusal of `cert`/`certificate` field
  names; proves nothing about certificates.
- `tests/test_classic_settings_reachability.py:382` — comment explaining why
  the test re-scans production sources instead of quoting a copied inventory
  (“would certify a copy that can go stale”). A test-design rationale, not a
  claim.

There is **no** test whose subject is certification of a base, asset,
product or release. The nearest proving tests are
`tests/test_foss_evidence.py` (row 7/8) and the snapshot forbidden-key tests
(row 13) — both prove the *absence* or *narrowness* of a claim.

## The SBOM accepted base in detail (the only live waiver)

What the gate actually proves (`tools/check_foss_evidence.py`):

- `LICENSE`, `LICENSE.GPL-3.0` match pinned SHA-256 digests; `NOTICE` carries
  `GPL-2.0-or-later`, `UNKNOWN` markers and the shipped-archive gap note.
- `SBOM.json` parses, carries schema `canopy.foss-sbom/1` and status
  `DRAFT_EVIDENCE_NOT_RELEASE`, keeps `UNKNOWN` where no licence was
  verified, and records the shipped-archive gap.
- Base currency: `generated_for.base_commit` must equal the tree’s
  `git rev-parse HEAD` **or** match an unexpired entry in
  `SBOM.accepted-bases.json` with non-empty `accepted_by`, `reason` and
  `expires_on`. `tools/check_foundation.py` always passes `--head-commit`
  (bound by `test_the_foundation_step_binds_the_check_to_the_tree`), so the
  legacy constant-only path is not the foundation verdict. The
  dependency-free CLI path (no `--head-commit`) still compares against
  `EXPECTED_BASE_COMMIT` — do not quote that path as tree-current evidence.

What the waiver is: `accepted_by` is “Hermes (acting project manager) …
this is an agent decision, not an owner sign-off” (`SBOM.accepted-bases.json:6`),
accepted `2026-12-06`, expiring `2027-03-06`, because “there is no generator
to re-base it” — the SBOM inventories first-party licence/NOTICE texts plus
environment packages. The `NOTE:` line printed by the checker names all of
this on every accepted-base pass; that is the honest form of the claim.

Where overstatement creeps in: describing the accepted base as a
“certified base”, describing `foss-evidence` green as “the SBOM is current /
dependencies are verified”, or omitting that the acceptor was an agent, that
the SBOM is `DRAFT_EVIDENCE_NOT_RELEASE`, or that the waiver expires
`2027-03-06`. Each omission upgrades a scoped waiver into a certification
the gate never issued. See Proposed wording B.

Evidence is thin here by the file’s own admission: 12 of 14 components are
`UNKNOWN` and component hashes are not compared to any package set
(`docs/evidence/gate-inventory-20261206.md`). The pre-rebuild 2026-11-28
KPackage `ec9e44cf…ece35` carried no licence text/NOTICE/SBOM; that is a
`SUPERSEDED_POINT_IN_TIME` statement, not the current shipped archive. At exact
head `05273f286b4cca959efe4eebd2de0fbb94f1b064` the shipped KPackage
`4ff33d0172a3dba30da2af12224e3d4692033b9e45d082fed0123d61deb27e17` carries a
21-member inner `SHA256SUMS` and embeds `LICENSE`, `LICENSE.GPL-3.0`, `NOTICE`,
`SBOM.json` and `SHA256SUMS`: `tools/native/build_baseline.py` stages those four
byte-exact documents at source and writes the integrity list. The gate is
honest about the thinness that remains (unresolved third-party licences,
`DRAFT_EVIDENCE_NOT_RELEASE` SBOM, dated agent-authored base waiver);
summaries must not be less honest than the gate or restate the superseded
absence claim as current.

> Correction (CDX-FIX-QA05-ARCHIVE-1217, rebuild measured 2026-12-17): the shipped
> KPackage was rebuilt from the HEAD source templates so its `verify.sh` no
> longer writes diagnostics at `/` on a bare invocation. Its digest is now
> `4d90a29aaa7fe57b4f54b90dc11f012e39763e15968c063b521c57a76be39d7b`, and it still embeds the same four byte-exact FOSS documents and a
> 21-member inner `SHA256SUMS`; the earlier digest above is
> `SUPERSEDED_POINT_IN_TIME`. This records byte identity only: no signature,
> provenance chain, release or owner acceptance is claimed.

## Non-claims — what must NEVER be described as certified

Nothing in this tree certifies, and no text may be written to imply
certification of, any of the following. Each item names the gate that a
reader might mistake for the certifier, and why it does not certify.

1. **The product, a release, or “production-ready” status.** No release gate
   has passed end-to-end and owner acceptance is outstanding
   (`CANOPY_HERMES_AUTHORITY.md:162`). Green `foundation`/`classic-qt` CI is
   `CI-SCOPED` evidence only (`AGENTS.md:98`).
2. **Native Plasma 6/KWin session, compositor, desktop-session or guest
   acceptance.** The Xvfb smoke proves headless startup; Mint/Plasma guest
   evidence is legacy/comparison only (`CANOPY_HERMES_AUTHORITY.md:37`).
3. **Visual quality, owner visual approval, or “approved” artwork quality.**
   Pin/digest/content-count gates prove byte identity and non-blankness,
   never approval or goodness (`docs/QUALITY.md:447-449`).
4. **The current tree’s dependency inventory or third-party licences.**
   `check_foss_evidence.py` proves file presence, two licence digests and
   `UNKNOWN` preservation — “not a resolved dependency list”
   (`docs/QUALITY.md:477`). The SBOM is `DRAFT_EVIDENCE_NOT_RELEASE` on a
   waived stale base.
5. **The accepted SBOM base as a certified base.** It is a dated, expiring,
   agent-authored waiver (`2027-03-06`), not an owner sign-off and not a
   certification of the current tree.
6. **Any shipped archive / KPackage as a trusted, signed or certified
   distribution.** The current shipped KPackage embeds the four FOSS documents
   and `SHA256SUMS` at source, so the earlier `OPEN_NOT_REBUILT` statement that
   the archive lacked licence text, NOTICE and SBOM is
   `SUPERSEDED_POINT_IN_TIME` and must not be quoted as current. File presence
   and a local SHA-256 list are not a signature, a verified provenance chain,
   a public release or owner acceptance; none of those exist at this head.
7. **Shell Packs, their `trust` value, signatures or code safety.**
   `trust` is an unauthenticated declaration; no signature is verified and
   no pack code is executed by the checker.
8. **Performance budgets (idle PSS/CPU, GPU, wakeups), accessibility
   behaviour (screen-reader announcements), real pointer/click behaviour, or
   real application launch on a real desktop.** Each is listed as
   human-check-only in `docs/QUALITY.md:465-480`; the synthetic Xvfb proxy
   “does not assert either budget”.
9. **Security correctness of the whole product.** Denylists and source
   contracts prove shaped text / refused names. TLS certificates in
   particular are *refused* as field names and *ignored* by the URI gate;
   neither is certificate verification of anything.
10. **Snapshot/contract records as observations.** Window/session/reliability
    snapshots hard-code `NOT_ESTABLISHED`; they prove a caller cannot mint
    an acceptance claim, not that any acceptance occurred.

## Proposed replacement wording (not applied in this lane)

**A. `prototype/classic/README.md:142` — fix the stale duration.**
Current: “runs a five-second Xvfb smoke test that requires the QML root to
create a visible window. This is automated headless startup verification,
**not** a screenshot review, visual-quality certification, …”
The workflow’s smoke step (`tools/qt_smoke.py`, ready deadline 12 s,
step timeout 2 min) has no five-second bound; the number invites a reader to
treat the step as a timed certification run.
Replacement:
> GitHub Actions on Ubuntu 24.04 compiles the Qt application and runs a
> headless Xvfb startup smoke test that requires the QML root to create a
> visible window. This is automated headless startup verification, **not**
> a screenshot review, visual-quality certification, KDE Plasma 6/KWin
> acceptance, desktop-session test, or performance measurement. See
> `.github/workflows/classic-qt.yml` and `docs/PLASMA6_PIVOT.md` for the
> remaining acceptance work.

**B. Any summary of the SBOM/`foss-evidence` result — keep all four qualifiers.**
Required form (paraphrase freely, drop nothing):
> `foss-evidence` passes on this tree under a dated accepted-base waiver:
> `SBOM.json` (`DRAFT_EVIDENCE_NOT_RELEASE`) names base `5ac9badf…`, accepted
> by Hermes (agent decision, not owner sign-off) until `2027-03-06`. The
> gate proves the required evidence files are present, the two verbatim
> licence texts match their digests, and unverified licences stay `UNKNOWN`.
> It does not prove the SBOM inventories this tree (2,761 commits ahead at
> audit tip) or that third-party licences are verified.

Forbidden shorthand: “certified base”, “SBOM verified/current”, “dependencies
licence-verified”, “FOSS-certified”.

**C. `docs/ARCHITECTURE.md` tools table (`check_foss_evidence.py` row) — optional tightening.**
Current: “FOSS license, NOTICE and SBOM evidence present and consistent”.
Add the scope the gate itself states:
> FOSS license, NOTICE and SBOM evidence present and consistent (file
> presence, licence digests and `UNKNOWN` markers; SBOM base currency via
> `--head-commit` or a dated accepted base — not a resolved dependency
> inventory)

## Method and reproducibility

- Scope: `git grep -n -i certif` over all tracked files; plus `attest*`,
  `accepted base(s)`, and targeted greps of `AGENTS.md`,
  `CANOPY_HERMES_AUTHORITY.md`, `README.md`, `docs/ARCHITECTURE.md`,
  `docs/QUALITY.md`, `SBOM.json`, `SBOM.accepted-bases.json`,
  `prototype/classic/`, `canopy_features/`, `canopy_core/`, `tools/`,
  `tests/`. Excluded: `scratch/` (untracked working artefacts) and
  `docs/runtime_evidence_20261129/` (point-in-time snapshots quoting the
  same denylist).
- Live verification on the audit tree (no VM, no build):
  `python tools/check_foss_evidence.py --root . --head-commit <tip>` →
  `NOTE: … accepted base until 2027-03-06 …` + `PASS`, exit 0;
  `python -m unittest tests.test_foss_evidence` → 9 tests OK;
  `git rev-list --count 5ac9badf…<tip>` → 2,761.
- Limitation: this audit reads claim text and gate code; it does not re-run
  CI. A claim marked “holds” means the cited gate/test, when run, proves
  exactly the cited text — not that the last CI run was green.
