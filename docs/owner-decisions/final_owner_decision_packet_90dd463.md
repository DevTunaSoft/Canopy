# Final owner decision packet — exact integration tip `90dd463`

Repository: `C:/Users/X1/Projects/Canopy`. Exact pin:
`90dd463dc96d70bae00cfe4b2391784a86fb0b12` — "Merge pull request #653 from
DevTunaSoft/docs/evidence-pin-wording-4db8fbe", ordered parents
`4db8fbed96833b5899f6a58fba0fc37fa611c0e0` (first) then
`e200cee98cc3a1fd8616d83ed19564bbc5bce69a` (second), verified from local git objects
and the GitHub commit API. This packet **records** the four owner-only decisions; it
**makes none of them**.

**VERDICT: NO-GO — `release_ready=false`, NO MAIN MERGE, NO APPROVAL.** The final closure
`e2cf3b38…` closes integration facts only; the authoritative suite PASS `2f3a70d9…` is
scoped to ancestor `20fb694…`; visual, Mint, resource, screen-reader, compiled-tip and
release-acceptance gates remain PENDING / `NOT_RUN`. Five blockers remain open.

## 0. Pass constraints (observed)

Read-only over the repository; scratch-only writes. No repository edit, commit,
checkout of the main worktree, branch/PR/issue action, promotion, approval, merge,
credential use, guest/VM run, build, test or suite run. Local checkout HEAD stayed
`2835e880c3b23bf2c94fbf7e3f10673114a9c39b` and `git status --short` still shows only
the pre-existing untracked `Fetched`, `postmerge-a3327fb/` and `scratch/`. Git object IDs
are SHA-1; every SHA-256 below is a digest of current on-disk bytes, recomputed this pass.

## 1. Fresh live re-query (2026-11-26T13:18:22Z)

Method: `gh api repos/DevTunaSoft/Canopy/...` (branch refs, PRs, issues, commits,
check-runs), `git ls-remote origin`, and read-only local git object queries. Full raw
output: `scratch/live_requery_90dd463_packet.json`, SHA-256
`2474ce68e0dfedd27566e676e51d13aa474cfccd701de8875b4ee3cdf67233a9` (sidecar verified).

| Item | Exact live value | Reading |
|---|---|---|
| `refs/heads/main` | `65a9e0de107355e04f91356db7358debf751760a` | unchanged; pin is **not** an ancestor of main (`git merge-base --is-ancestor` rc=1). No write to main. |
| `refs/heads/integration/canopy-classic-20261123` | `90dd463dc96d70bae00cfe4b2391784a86fb0b12` | equals the exact pin; `ls-remote` agrees with the API. |
| PR #279 | `state=open`, `draft=true`, head `17bb473e9b9740481f0269440391ab92e528139d` (`ci/visual-lock-gate-20261123`), base `integration/canopy-classic-20261123` at `4c0d742f25208e74d4ceb8ecc30d3da3a2110c1b` | OPEN DRAFT on owner hold, untouched. Two checks at the exact head (`qt-evidence`, `foundation`) are `completed/success` — status, **not** consent or visual approval. |
| PR #278 | `state=open`, `draft=true`, head `90dd463dc96d70bae00cfe4b2391784a86fb0b12`, base `feat/classic-qt-port-buildable-20261121` | OPEN DRAFT on owner hold, untouched. |
| PR #653 | `state=closed`, `merged_at=2026-11-26T12:48:50Z`, head `e200cee…`, base `4db8fbe…`, merge commit `90dd463…` | docs-only integration merge. Three check runs at exact head `e200cee` (`foundation`, `qt-evidence`, `fake-gio-launch-fixture`) all `completed/success` — status only. |
| `git diff --name-status 4db8fbe 90dd463` | `M docs/CLASSIC_LAUNCHER_RUNTIME_CATALOG.md`; `M docs/GUI_ENGINEERING_DOSSIER.md`; `M docs/PRODUCT_COMPLETION_MATRIX.md` | three docs paths only; zero compiled/QML/C++/asset/workflow/test paths. |
| Suite pin ancestry | `git merge-base --is-ancestor 20fb694 90dd463` rc=0 | suite pin is a first-parent ancestor of the exact tip. |

Release blockers — all live `state=open`, `closed_at=null` (no issue action taken):

| Issue | Exact title (live API) | State |
|---|---|---|
| #85 | PARALLEL 1 / Visual: finish optical alignment of approved Canopy Classic icon family | open / `closed_at=null` |
| #94 | Canopy Classic alpha: quality and evidence gates (no fixed deadline) | open / `closed_at=null` |
| #107 | P0 architecture gate: real Mint session/compositor and reversible shell integration | open / `closed_at=null` |
| #132 | RELEASE BLOCKER: integrate and accept one real Canopy Classic Qt build | open / `closed_at=null` |
| #290 | VISUAL: install exact approved alpine-lake MASTER wallpaper as Canopy Classic default | open / `closed_at=null` |

## 2. Final closure `e2cf3b38…` verified

Artifact `R/final_closure_90dd463.json` (`R/` = `C:/Users/X1/Projects/Canopy/scratch/`):
recomputed whole-file SHA-256
`e2cf3b3881c108dab331825158cbdc137eeb5c5a98058b4f9c3053cfb27dd17c`, equal to its
`.sha256` sidecar; `sha256sum -c final_closure_90dd463.json.sha256` returned OK. Its
canonical-JSON self-hash was independently recomputed as
`e3843d3973bdc9a93f03853947d913294d402eebdb2ca12c74676b2a8cb35dcc`, matching the claim
(a different normalization, not a whole-file digest).

The ledger has `verdict=PASS`, 10/10 criteria `PASS`, `errors=[]`, but
`release_ready=false` and this explicit boundary: "Closes integration facts at exact
merge tip 90dd463 only. NOT visual approval, NOT Mint/compiled-tip acceptance, NOT
resource or screen-reader evidence, NOT main-merge authorization and NOT
`release_ready=true`." It does **not** close a product gate or authorize a merge.

## 3. Suite scope `2f3a70d9…` at ancestor `20fb694…`

- Report `S/final_suite_20fb694_rerun.json` (`S/` =
  `C:/Users/X1/AppData/Local/hermes/cache/scratch/`), recomputed SHA-256
  `2f3a70d9bd848b247b834557720fae64aa1526c9fa3473e60ee5ec2524fa27da`, sidecar OK.
- Terminal log `S/final_suite_20fb694_rerun_artifacts/full.log`, SHA-256
  `fe659f5d62bf23330d193b43ef9a5cf45f8a18da7992ba434d45d850bfe52670`, sidecar OK;
  contains `Ran 3774 tests in 1332.755s` and `OK (skipped=48)`.
- Report internals: `target.commit=20fb694f2b4a0ea44e2f3032f316ac8c7e65a23a`,
  `worktree.head=20fb694…`, `exit_code=0`, `ran=3774`, normalized FAIL/ERROR name set
  empty. Classification: `REAL_HOST_RUN_SCOPED_AT_ANCESTOR_20FB694`.
- No full suite, build or VM run at `4db8fbe`, `e200cee` or `90dd463`; post-merge
  ledgers record `full_suite_runs=0`. The log's own performance payload is labelled
  "self-reported numeric idle targets only" with `release_approved=false`,
  `visual_approval=false`, `linux_mint_guest_proven=false` — it is not Mint, resource,
  screen-reader or visual acceptance.

## 4. The four owner-only decisions (recorded, not made)

| ID | Decision | Status | Exact evidence | Missing artifact | Owner action |
|---|---|---|---|---|---|
| D1 | Visual approval — written accept/reject of a named exact-tip compiled capture set for the frozen five-icon dock and alpine-lake MASTER wallpaper, or a continue-correction instruction. | PENDING / `AWAITING_CHATGPT_VISUAL_APPROVAL` | Owner preview PNG `8c978e38…` and binary `bfeecaed…` are `84684a0`-scoped; binary is `SYNTHETIC_OFFSCREEN_COMPILE`; compiled-input identity `743f228a…` at `20fb694` / `1fca2acc…` at `4db8fbe`, 77/77 compiled paths, zero compiled changes to `90dd463`; 2026-11-25 three-icon ZIP rejection in force; visual approval `NOT_RUN`. | Written owner acceptance/rejection naming captures at 1920x1080 / 1200x750 / 760x500; no exact-tip compiled build or capture exists (`compiled_at_tip=NOT_RUN`). Hashes and CI screenshots are not consent. | Owner supplies the written sign-off or continue-correction instruction; Hermes touches no visual path and substitutes no lookalike. |
| D2 | Mint credentials and guest acceptance — choose session/compositor architecture and authorize real Mint 22.3 provisioning and credential use. | PENDING / `BLOCKED_AUTH` | No guest or credentials; native GIO `TOOLCHAIN_BLOCKED` on UCRT64 (no `gio-unix-2.0.pc` / `gdesktopappinfo.h`); `fake-gio-launch-fixture` SUCCESS is `SYNTHETIC, NOT_MINT`; console PNG `c435193d…` and scoped note `7bf58b24…` are VM state only; no automatic CI-on-guest runner; `docs/MINT_SESSION_ARCHITECTURE.md` is a proposal. | Real Mint 22.3 guest acceptance record with chosen architecture and authorized credentials; `U/final_mint_vm_state_84684a0.md` is absent (`sha256=null`); R066/R074/R086 remain BLOCKED / PARTIAL_SCOPED / `NOT_RUN`. | Owner chooses architecture and authorizes provisioning/credentials. Hermes provisions no guest, guesses no credentials, and promotes no scoped/synthetic verdict to `REAL MINT`. |
| D3 | Main merge authorization — explicit authorization before any write to `main`. | **NOT GRANTED** | `main` live `65a9e0d…`, unchanged; pin not its ancestor (rc=1); PRs #648–#653 merged into the integration branch, not main; PR279 and PR278 still OPEN DRAFT; all SUCCESS checks are status; "Main merge" `NOT_RUN / NOT_AUTHORIZED`. | Explicit written owner authorization naming the exact SHA to merge; none exists. | Owner grants or withholds. Hermes performs no merge, promotion, closure or PR edit; green CI is never authorization. |
| D4 | Blocker closure — ALPHA BLOCKED vs release acceptance and close/keep-open disposition of #85/#94/#107/#132/#290; no calendar-date completion. | ALPHA BLOCKED | All five issues live `open`, `closed_at=null` (§1); suite PASS scoped to `20fb694` only; compiled-at-tip, real build/captures, real Mint acceptance, resource and screen-reader gates `NOT_RUN`; PR653 is a three-path docs merge and closes no product gate; `release_ready=false`. | Per-blocker exact-tip gate evidence: full suite at `90dd463`, real compiled-tip build and captures, real Mint acceptance, resource and screen-reader measurements — then the owner's close/keep-open decision. | Owner decides ALPHA BLOCKED vs release acceptance and each issue's disposition; Hermes changes no issue or PR state. |

## 5. Evidence SHA-256 ledger (recomputed this pass from current bytes)

Full machine-readable ledger: `scratch/final_packet_hash_ledger_90dd463.json`, SHA-256
`474480839c661b69d9a0cc50142cee303ecf571d3da7181611247fc1c356e01b` (sidecar verified).
21 rows: 20 present, 1 absent, 16 claims matched, 0 mismatches, 15 sidecars matched,
0 unstable double reads. `MATCH` = recomputed digest equalled both prior claim and
sidecar where one exists; `NO_CLAIM` = digest computed, no prior claim; `MISSING` = no
bytes, `sha256=null`.

| ID | Artifact | SHA-256 | Check |
|---|---|---|---|
| L01 | `R/final_closure_90dd463.json` | `e2cf3b3881c108dab331825158cbdc137eeb5c5a98058b4f9c3053cfb27dd17c` | MATCH |
| L02 | `R/live_requery_90dd463_packet.json` | `2474ce68e0dfedd27566e676e51d13aa474cfccd701de8875b4ee3cdf67233a9` | NO_CLAIM |
| L03 | `S/final_suite_20fb694_rerun.json` | `2f3a70d9bd848b247b834557720fae64aa1526c9fa3473e60ee5ec2524fa27da` | MATCH |
| L04 | `S/final_suite_20fb694_rerun_artifacts/full.log` | `fe659f5d62bf23330d193b43ef9a5cf45f8a18da7992ba434d45d850bfe52670` | MATCH |
| L05 | `R/final_owner_decisions_4db8fbe.md` | `ce8bdca41a2e1e19cc86c15bc989e14178c59e479f24cb19b26765669f497319` | MATCH |
| L06 | `R/final_owner_card_90dd463.md` | `348167462763605525aca1c6c28ec47a8013c2520fbaeed15470cb58e02a76a3` | MATCH |
| L07 | `R/canonical_evidence_index_90dd463.json` | `bf6ca08af5d0f1a7d14735565605ea1428953334a7e7f702d4d6ededaca74a3d` | NO_CLAIM |
| L08 | `R/final_release_gate_90dd463.json` | `b2fd5e6ade0b92af4d5abc331772b11cd6323935af1b6329be6bac278d24fa35` | NO_CLAIM |
| L09 | `R/final_blocker_state_90dd463.json` | `5016cde31ef1c5fea8e8ba11d6d4bf47224807ea86f06e0e5f3f68e78559e8d1` | NO_CLAIM |
| L10 | `R/final_docs_state_90dd463.json` | `16affcaf68a6cfd855a953586dbb8e2363a4d58b7c50da55ac893d956c811751` | MATCH |
| L11 | `R/final_qa_4db8fbe.json` | `11dd6c5c3ac62fed0632087898786ed47445938f25ef80787d9ab6d6799463c4` | MATCH |
| L12 | `R/final_protected_4db8fbe.json` | `3e806d5673ceb3cf8b00944f1f89043a860d79214c517f2faada43f655920a38` | MATCH |
| L13 | `R/release_gate_4db8fbe.json` | `c491e4b78fe53777cc3ffef2e65f52d693553fd21b889e97bc4304dc010148d9` | MATCH |
| L14 | `R/final_closure_4db8fbe.json` | `b9045da36750d28ba4c4bdbe58d71dacaf3c9306559d432743e246ec14133cf1` | MATCH |
| L15 | `R/compiled_identity_4db8fbe.json` | `1fca2accc441e07a8b27340451dafd4f89c9f3fabbe9060f1ead06a535529067` | MATCH |
| L16 | `U/final_compiled_identity_20fb694.json` | `743f228a046f937f59cfc0bf1d99c98a4a6792e809c96aa1e2a85674790c908f` | MATCH, no sidecar |
| L17 | `S/owner_icons_compiled_preview_recovery_84684a0/owner-icons-1920x1080.png` | `8c978e38c7b671b510f17c1651765e2308cd9eaf8602a5a20ceb0acc44af1c4e` | MATCH, no sidecar |
| L18 | `S/consolidated-compiled-84684a0/evidence/binary/canopy-classic-spike.exe` | `bfeecaedf1e5cb5b6f9bf6acfa2290390c06ea046174413bf9c5c1cbebbb7824` | MATCH, no sidecar |
| L19 | `S/mint_recovery_console_20261126_final.png` | `c435193d70710466ed90475faf85cbfe33359148dbaf34de72196d02cf404a68` | MATCH, no sidecar |
| L20 | `U/final_mint_vm_state_84684a0.md` | `MISSING (sha256=null)` | ABSENT |
| L21 | `S/final_mint_vm_state_84684a0.md` | `7bf58b24c911a028e9958c2415e4be739b314cf10f88209c760caf7dac82b02d` | MATCH, no sidecar |

`U/` = `C:/Users/X1/scratch/`. A document cannot contain its own final raw-byte
SHA-256: this packet is written LF-only as `scratch/final_owner_decision_packet_90dd463.md`
with sidecar `scratch/final_owner_decision_packet_90dd463.md.sha256`. Verify from
`C:/Users/X1/Projects/Canopy/scratch` with:

```
sha256sum -c final_owner_decision_packet_90dd463.md.sha256
sha256sum -c final_closure_90dd463.json.sha256
sha256sum -c final_packet_hash_ledger_90dd463.json.sha256
sha256sum -c live_requery_90dd463_packet.json.sha256
```

**Governance:** no gate is closed by this document. `release_ready=false`; the four
decisions await the owner; the five blockers stay open; `main` stays at `65a9e0d…`.
