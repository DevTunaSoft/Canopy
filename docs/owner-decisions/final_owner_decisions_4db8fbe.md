# Final owner decision sheet — exact integration tip `4db8fbe`

Prepared in a **read-only-over-repository / scratch-only-writes** pass. Exact pin
`4db8fbed96833b5899f6a58fba0fc37fa611c0e0` ("Merge pull request #652 from
DevTunaSoft/docs/current-tip-20fb694-v2"). Repository `C:/Users/X1/Projects/Canopy`.

**VERDICT: NO-GO — `release_ready=false`. NO OWNER APPROVAL IS GRANTED BY THIS SHEET.
NO MAIN MERGE.** The suite PASS and the PR652 merge close only scoped integration/fact
gates: the authoritative full-suite PASS is scoped to ancestor `20fb694`, PR652 is a
10-path docs-only evidence-pin merge, and every product, visual, Mint, resource and
release-acceptance gate remains OPEN or `NOT_RUN`. This sheet presents the four
owner-only decisions with their exact current evidence, the missing artifact and the
required action. It records decisions; it does not make them.

**Boundary:** no repository edit, commit, checkout of the main worktree, branch,
PR/issue action, promotion, approval, merge, credential use, guest/VM run, build or new
suite run. Checkout HEAD stayed `2835e880c3b23bf2c94fbf7e3f10673114a9c39b` (a later local
commit); pin facts came from git objects and read-only `gh` / `git ls-remote` queries, not
from that checkout. Git object IDs here are SHA-1; SHA-256 values are whole-file digests
recomputed from current on-disk bytes unless explicitly labeled canonical-JSON.

## Verified exact state (facts, re-queried read-only in this pass)

| Item | Exact current value |
|---|---|
| Merge commit / pin | `4db8fbed96833b5899f6a58fba0fc37fa611c0e0`; parents `20fb694f2b4a0ea44e2f3032f316ac8c7e65a23a` (first) and `5c61bbb3fe3a77a21f74b2abf72becf8eaf4bd09` (second); `20fb694` is a first-parent ancestor (rc=0) |
| Integration ref (live remote) | `4db8fbed96833b5899f6a58fba0fc37fa611c0e0` — equals the pin |
| `main` (live remote) | `65a9e0de107355e04f91356db7358debf751760a` — unchanged; pin is **not** an ancestor of main (rc=1); no main merge |
| PR652 | CLOSED / MERGED at `2026-11-26T11:56:17Z`, head `5c61bbb…`, merge commit `4db8fbe…`, base `integration/canopy-classic-20261123`, non-draft at merge |
| PR652 checks | `foundation`, `qt-evidence`, `fake-gio-launch-fixture` all `completed/success` at exact head `5c61bbb` — status only, **not** acceptance or merge authorization |
| PR652 delta | 10 docs paths, all `M`; zero source/QML/C++/asset/workflow/test changes; 81 protected paths byte-identical between pin and merge tree |
| Full suite | Terminal PASS `Ran 3774 tests … OK (skipped=48)`, rc=0; report `2f3a70d9…`, log `fe659f5d…` — **scoped to `20fb694` only; `NOT_RUN` at `4db8fbe`** |
| Bounded QA at `4db8fbe` | `final_qa_4db8fbe.json`: docs-only delta PASS, cited-evidence integrity PASS, 7 scoped test groups PASS; full suite / build / VM / Mint `NOT_RUN` |
| PR279 | OPEN DRAFT, head `17bb473e9b9740481f0269440391ab92e528139d`, integration base — protected owner hold; SUCCESS checks are not consent |
| PR278 | OPEN DRAFT, head `4db8fbe…`, base `feat/classic-qt-port-buildable-20261121` — owner-held stacked draft |
| Release blockers | #85, #94, #107, #132, #290 all **OPEN** (`closed_at=null`, live gh re-query) |
| Release gate | NO-GO / RELEASE BLOCKED; `release_ready=false`. Gates `NOT_RUN`: Mint guest acceptance, owner final visual approval, real resource profiling, screen-reader behavior, native GIO on Mint, main merge |

## Owner decisions — only the owner can decide

| ID | Decision | Status | Exact current evidence | Missing artifact | Action |
|----|----------|--------|------------------------|------------------|--------|
| D1 | **Visual approval** — written accept/reject of a named exact-tip compiled capture set for the frozen five-icon dock and alpine-lake master wallpaper, or an instruction to continue correction. | PENDING / `AWAITING_CHATGPT_VISUAL_APPROVAL` | Owner preview PNG `8c978e38…` (render, not consent); compiled binary `bfeecaed…` is `SYNTHETIC_OFFSCREEN_COMPILE` from `84684a0`; compiled-input source identity `743f228a…` at `20fb694`, carried forward over the docs-only delta; frozen wallpaper/manifest blobs byte-identical at `4db8fbe`; visual approval in gates `NOT_RUN`; owner's 2026-11-25 rejection of the three-icon ZIP remains in force. | Written exact-tip acceptance or rejection naming a compiled capture set (1920x1080 / 1200x750 / 760x500); no compiled build exists at `4db8fbe` (`compiled_at_tip=NOT_RUN`). | Owner supplies the written sign-off or an explicit continue-correction instruction. Hermes makes no artwork/icon/QML/wallpaper/dock-geometry change; hash identity and CI screenshots are not treated as consent; no lookalike substitution. |
| D2 | **Mint credentials and guest acceptance** — choose session/compositor architecture and authorize real Mint 22.3 guest provisioning and credential use. | PENDING / `BLOCKED_AUTH` | No guest session or credentials; native GIO `TOOLCHAIN_BLOCKED` (missing `gio-unix-2.0.pc` / `gdesktopappinfo.h` on UCRT64); fake-gio fixture is `SYNTHETIC, NOT_MINT` despite SUCCESS; Mint console PNG `c435193d…` and scoped state note `7bf58b24…` are VM-state evidence, not acceptance; no automatic CI-on-guest runner; `docs/MINT_SESSION_ARCHITECTURE.md` is a proposal, not an accepted design. | Real Mint 22.3 guest acceptance record with a chosen session/compositor architecture and authorized credentials; R066/R074/R086 remain BLOCKED / PARTIAL_SCOPED / `NOT_RUN`. | Owner chooses the architecture and authorizes provisioning/credentials. Hermes provisions no guest, guesses/uses no credentials, and promotes no host-orchestrated or synthetic report to `REAL MINT`. |
| D3 | **Main merge authorization** — explicit authorization before any write to `main`. | **NOT GRANTED** | `main` (live remote) `65a9e0d…` unchanged and pin not an ancestor; PR652 was merged into the integration branch by the integrator, not into main; #648–#651 merges are not consent; PR279 and PR278 remain OPEN DRAFT on owner hold; all three PR652 checks SUCCESS is not authorization; "Main merge" is in gates `NOT_RUN`. | Explicit written owner authorization to write to `main`. | Owner grants or withholds authorization. Hermes performs no merge, promotion, closure or PR edit; `main` stays at `65a9e0d…`. |
| D4 | **Blocker closure** — decide ALPHA BLOCKED vs release acceptance and the disposition of #85/#94/#107/#132/#290 once applicable gates have evidence; no calendar-date completion. | ALPHA BLOCKED | All five issues OPEN (live gh, `closed_at=null`); suite PASS is `20fb694`-only (`2f3a70d9…`), `full_suite_at_tip=NOT_RUN`; compiled-at-tip, Mint acceptance, visual approval, resource/screen-reader `NOT_RUN`; PR652 is docs-only and closes no product gate (governance C10). | Per-blocker gate-closing evidence at the exact tip: full suite at `4db8fbe`, a real compiled-tip build and captures, real Mint acceptance, and resource/screen-reader measurements — followed by the owner's close/keep-open decision. | Owner decides ALPHA BLOCKED vs release acceptance and each issue's disposition. Hermes changes no issue/PR state; verdict stays ALPHA BLOCKED while exact-tip suite, build, real captures and Mint acceptance are absent. |

### D1 — Visual approval (PENDING)

- **Exact current evidence:** the only rendered owner preview is
  `owner-icons-1920x1080.png` (`8c978e38c7b671b510f17c1651765e2308cd9eaf8602a5a20ceb0acc44af1c4e`),
  a 1920x1080 capture from the `84684a0` offscreen candidate; a matching SHA-256 pair proves
  a render, not consent. The binary `canopy-classic-spike.exe`
  (`bfeecaedf1e5cb5b6f9bf6acfa2290390c06ea046174413bf9c5c1cbebbb7824`) is
  `SYNTHETIC_OFFSCREEN_COMPILE`, pinned to `84684a0`, not a tip build. Compiled-input
  source identity `743f228a046f937f59cfc0bf1d99c98a4a6792e809c96aa1e2a85674790c908f`
  is PASS at `20fb694` and carries forward because zero compiled/protected paths changed
  across `20fb694..4db8fbe`; it is source-identity only, no rebuild, no behavior claim.
  Frozen wallpaper and approved manifest blobs are byte-identical at `4db8fbe`
  (`protected_paths_changed=[]`). `final_closure_4db8fbe.json` C9 lists "Owner final
  visual approval" as `NOT_RUN`. The owner's 2026-11-25T00:14:05Z rejection of the
  three-icon correction ZIP remains in force; no later written sign-off exists.
- **Missing artifact:** a written owner acceptance/rejection naming a compiled capture
  set at 1920x1080 / 1200x750 / 760x500 for the frozen five-icon dock and alpine-lake
  master wallpaper, or an explicit continue-correction instruction. `compiled_at_tip` is
  `NOT_RUN`; no exact-`4db8fbe` compiled capture exists to approve.
- **Action:** owner provides that written decision. Hermes changes no visual path, does
  not treat hashes or CI screenshots as approval, and does not substitute lookalikes.
  Visual approval pending is not a development blocker.

### D2 — Mint credentials and guest acceptance (PENDING / BLOCKED_AUTH)

- **Exact current evidence:** no Mint guest session or credentials were provisioned or
  used; `final_closure_4db8fbe.json` C9 lists "Mint guest acceptance" and "Native GIO
  launch on Mint" as `NOT_RUN`. Native GIO is `TOOLCHAIN_BLOCKED` on UCRT64 (authoritative
  MSYS2 glib2 ships `gio-2.0.pc` but not `gio-unix-2.0.pc` / `gdesktopappinfo.h`); the
  `fake-gio-launch-fixture` check is `SYNTHETIC, NOT_MINT` even though it is SUCCESS at
  `5c61bbb`. `mint_recovery_console_20261126_final.png`
  (`c435193d70710466ed90475faf85cbfe33359148dbaf34de72196d02cf404a68`) and
  `final_mint_vm_state_84684a0.md`
  (`7bf58b24c911a028e9958c2415e4be739b314cf10f88209c760caf7dac82b02d`) are scoped VM-state
  evidence with acceptance `NOT_RUN / BLOCKED_AUTH`; R066/R074/R086 remain BLOCKED /
  PARTIAL_SCOPED / `NOT_RUN`. No automatic CI-on-guest runner provisions the guest, and
  `docs/MINT_SESSION_ARCHITECTURE.md` is a proposal only.
- **Missing artifact:** a real Mint 22.3 guest acceptance record — chosen
  session/compositor architecture, provisioned guest, and authorized credentials — with
  host-orchestrated evidence kept separate from automatic CI-on-guest acceptance.
- **Action:** owner selects the architecture and authorizes real guest provisioning and
  credential use. Hermes provisions no guest, never guesses or types credentials, and
  does not launder a scoped or synthetic verdict into `REAL MINT`.

### D3 — Main merge authorization (NOT GRANTED)

- **Exact current evidence:** live remote `main` is `65a9e0de107355e04f91356db7358debf751760a`,
  unchanged; the pin is not its ancestor (rc=1), verified again this pass by `git
  ls-remote`. PR652 merged at `4db8fbe` into `integration/canopy-classic-20261123` by the
  integrator — a merge into the integration branch, not consent to merge to main. The
  #648–#651 integration merges carry no authorization; PR279 (`17bb473…`) and PR278
  (`4db8fbe…`, base `feat/…`) are still OPEN DRAFT on owner hold; three SUCCESS checks at
  `5c61bbb` are status, not permission. `final_closure_4db8fbe.json` C9 lists "Main
  merge" as `NOT_RUN`, and `final_qa_4db8fbe.json` records
  `main_merge=NOT_PERFORMED / NOT_AUTHORIZED`.
- **Missing artifact:** an explicit owner authorization to write to `main` (none exists).
- **Action:** owner grants or withholds it. Hermes makes no merge, promotion, closure or
  PR edit; `main` remains at `65a9e0d…`. Green CI alone is never authorization.

### D4 — Blocker closure (ALPHA BLOCKED)

- **Exact current evidence:** all five issues are OPEN with `closed_at=null` on live
  re-query: #85 (icon optical alignment), #94 (quality/evidence gates), #107 (real Mint
  session/compositor), #132 (integrate and accept one real Qt build), #290 (approved
  alpine-lake master wallpaper as default). The authoritative suite PASS is the
  `20fb694` rerun (`2f3a70d9…` / `fe659f5d…`), explicitly not a `4db8fbe` suite claim;
  `final_qa_4db8fbe.json` records `full_suite_at_tip=NOT_RUN`, `compiled_at_tip=NOT_RUN`,
  `build=NOT_RUN`, `vm=NOT_RUN`. PR652's 10-path docs-only merge closes no product gate
  under the recorded governance directive (C10). `release_ready=false`.
- **Missing artifact:** exact-tip gate evidence per blocker — a full suite at `4db8fbe`,
  a real compiled-tip build and captures, real Mint acceptance, and resource/screen-reader
  measurements — before any close decision can be evidence-based.
- **Action:** owner decides ALPHA BLOCKED vs release acceptance and each issue's
  disposition; no calendar-date completion. Hermes changes no issue or PR state and
  holds the verdict at ALPHA BLOCKED while those artifacts are absent.

## SHA-256 ledger (recomputed this pass from current on-disk bytes)

Paths: `S/` = `C:/Users/X1/AppData/Local/hermes/cache/scratch/`; `U/` = `C:/Users/X1/scratch/`;
`R/` = `C:/Users/X1/Projects/Canopy/`. Sidecar "MATCH" means a companion `.sha256` was
read and equaled the recomputed whole-file digest.

| ID | Artifact | SHA-256 | Scope / classification | Sidecar |
|----|----------|---------|------------------------|---------|
| A1 | `R/scratch/final_closure_4db8fbe.json` | `b9045da36750d28ba4c4bdbe58d71dacaf3c9306559d432743e246ec14133cf1` | FINAL_CLOSURE ledger at `4db8fbe`; `release_ready=false`; CLOSED_OK over facts only | MATCH |
| A2 | `R/scratch/final_qa_4db8fbe.json` | `34556d2aa7bfb0c2225d298ab06c0e34e51e9f63e765aa6e0fe78c91cd3acd80` | BOUNDED_QA at `4db8fbe`; gates still open | MATCH |
| A3 | `R/scratch/final_post652_closure.json` | `842bb1ed4640eb818cb478eb4af70f0a63b6f037bed85e998e1a1bb36ef12a22` | POST-PR652 closure; PR facts only | MATCH |
| A4 | `R/scratch/postmerge_pr652_verification.json` | `0817a297fe1a3d5835e070730bd3633d7cbd8ee028d2fd19bddf2427247699dc` | Post-merge integration verification | MATCH |
| A5 | `S/final_suite_20fb694_rerun.json` | `2f3a70d9bd848b247b834557720fae64aa1526c9fa3473e60ee5ec2524fa27da` | Authoritative full-suite PASS report; **scoped to `20fb694`** | MATCH |
| A6 | `S/final_suite_20fb694_rerun_artifacts/full.log` | `fe659f5d62bf23330d193b43ef9a5cf45f8a18da7992ba434d45d850bfe52670` | Terminal suite log `Ran 3774 tests … OK` at `20fb694` | MATCH |
| A7 | `U/final_compiled_identity_20fb694.json` | `743f228a046f937f59cfc0bf1d99c98a4a6792e809c96aa1e2a85674790c908f` | `SYNTHETIC_OFFSCREEN_COMPILE`; source identity only, no rebuild | NONE |
| A8 | `S/owner_icons_compiled_preview_recovery_84684a0/owner-icons-1920x1080.png` | `8c978e38c7b671b510f17c1651765e2308cd9eaf8602a5a20ceb0acc44af1c4e` | OWNER_PREVIEW, scoped `84684a0`; render, not consent | NONE |
| A9 | `S/consolidated-compiled-84684a0/evidence/binary/canopy-classic-spike.exe` | `bfeecaedf1e5cb5b6f9bf6acfa2290390c06ea046174413bf9c5c1cbebbb7824` | Synthetic offscreen binary from `84684a0`, not a tip build | NONE |
| A10 | `S/mint_recovery_console_20261126_final.png` | `c435193d70710466ed90475faf85cbfe33359148dbaf34de72196d02cf404a68` | MINT_VM_STATE evidence; not real Mint acceptance | NONE |
| A11 | `S/final_mint_vm_state_84684a0.md` | `7bf58b24c911a028e9958c2415e4be739b314cf10f88209c760caf7dac82b02d` | MINT_VM_STATE_SCOPED; `NOT_RUN / BLOCKED_AUTH` | NONE |
| A12 | `S/final_blocker_closure_plan_20fb694.json` | `04e1fa3140a482453f3f90dc0e66112392efebee8a81e3b84fdb38c8eab2440c` | OWNER_CLOSURE_PLAN; all five blockers OPEN | MATCH |
| A13 | `S/final_evidence_index_20fb694.json` | `89ed31ea80f8daac3d421b2da766500340b965294da64bec1966dcb103f0ed18` | FINAL_EVIDENCE_INDEX | MATCH |
| A14 | `S/final_owner_card_649_650_651.md` | `b2b5ca43d9208fa7918422c279b94987837521c0c98eddd4e3f6c7f165e4f621` | OWNER_STATUS_CARD; no approval granted | MATCH |
| A15 | `S/final_owner_decision_20fb694.md` | `d7d71c35b13766fdd0054664f2b87d49bde23068cd8f379cbefcab29c80fb397` | Prior owner decision sheet (superseded by this one at `4db8fbe`) | NONE |
| A16 | `S/final_compiled_candidate_84684a0.json` | `b087c94f8b98274caec03ab5d579af10a23d12af4d198afda4aff166d6215411` | Compiled-candidate ledger, scoped `84684a0` | NONE |

Canonical-JSON self-hashes under a different normalization, **not** whole-file digests and
not mismatches: A1 `payload_sha256=82411fdad1403d1b98f2ea525f259a1ecd9618fff578731aaa848e5b69cb0c77`;
A2 `payload_sha256=29c94cc1535468cacbe5e811e4d87b458ab9477d967d65458e483306f2f274dc`.

## Integrity and governance notes

- Every whole-file digest above was recomputed with `sha256sum` from current bytes this
  pass; A1–A6 and A12–A14 sidecars matched. No digest was copied from a claim.
- This document cannot contain its own final raw-byte SHA-256; it is written to the
  companion `final_owner_decisions_4db8fbe.md.sha256` after finalization. Verify with
  `sha256sum -c final_owner_decisions_4db8fbe.md.sha256` from `R/scratch`.
- Git object IDs (`4db8fbe`, `20fb694`, `5c61bbb`, `65a9e0d`, `17bb473`) are SHA-1 and are
  never presented as SHA-256.
- Governance (closure C10): any PR merged after `4db8fbe` whose diff is docs/evidence-pin
  only closes no product gate — not Mint/compiled acceptance, visual approval, resource or
  screen-reader behavior, native GIO, PR279 release, or main-merge authorization — and does
  not change `release_ready`.
- `release_ready=false`. All five blockers remain OPEN; no owner approval is granted;
  this sheet closes nothing and authorizes nothing.
