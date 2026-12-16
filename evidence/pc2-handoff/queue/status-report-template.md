<!--
Draft GitHub status-report issue body for the Canopy beta mission.
Title suggestion: "Canopy beta status — <UTC> — pin 6cd4f264cd82fce4232f619fb40d2d73a3d504da"

DRAFT ONLY. Not posted to GitHub. Every field below defaults to UNEXECUTED:
replace a value only with real tool output (command + artefact path + verdict).
Never promote a value from --dry-run, --shape-only, an offscreen self-test,
a synthetic fixture, a unit test, or a resource target.
Verdict legend: UNEXECUTED | RUN | PASS | FAIL | INCOMPLETE | BLOCKED | NOT COVERED.
"NOT COVERED" means the repo has no tool for the requirement (see qa-checklist.md);
it is a gap, not a delayed PASS.
-->

## Canopy beta status — <UTC timestamp>

**Integration SHA:** `6cd4f264cd82fce4232f619fb40d2d73a3d504da`
Branch: `integration/canopy-plasma6-20261127` · Repo checkout: `C:/Users/X2/CDX-src`
**Overall status:** UNEXECUTED
(Record the SHA read from the checkout actually built; `git rev-parse HEAD` on the guest build tree.
Do not name a SHA from a different worktree or a stale pin — baseline builder pins `8eb66b2…`,
beta-readiness doc names `4a572067…` / `a6464a0e…`; neither is this campaign's pin.)

### 1. Integration SHA
- Status: UNEXECUTED
- Exact commit: UNEXECUTED
- Commit/tree proof: UNEXECUTED (`git rev-parse HEAD` and `HEAD^{tree}`, clean status)
- Binary SHA-256 and compile evidence SHA-256: UNEXECUTED

### 2. Infra readiness
- Status: UNEXECUTED
- Host doctor (`python tools/doctor.py --json`): UNEXECUTED — artefact: UNEXECUTED
- VM preflight Pass A / Pass B (`python tools/qa/vm_preflight.py ...`): UNEXECUTED — artefact: UNEXECUTED
- Required preflight rows (`session`, `screen`, `session_type=x11`, `disk_guest`): UNEXECUTED
- SSH key / VM lease: UNEXECUTED
- Orchestrator dry run (`bash tools/qa/acceptance_run.sh --dry-run`): UNEXECUTED
- Harness self-check / capture verify: UNEXECUTED

### 3. Active assignments
- Status: UNEXECUTED
- Workers/owners, branches/worktrees, exact checkpoints, dependencies, pending tests, review obligations: UNEXECUTED
- State at time of report (do not disrupt workers to obtain the inventory): UNEXECUTED

### 4. Build status
- Status: UNEXECUTED
- Exact-pin build command and terminal-success evidence: UNEXECUTED
- Linux CMake/Ninja compile of `6cd4f26…`: UNEXECUTED / **NOT COVERED** at this pin
- Windows `classic_release_build.py` at `6cd4f26…`: UNEXECUTED (host evidence only, not a Linux package)
- Native KPackage (`tools/native/build_baseline.py`, pinned `8eb66b2…`): UNEXECUTED — not this pin
- KF6/Plasma 6 toolchain + inventory: UNEXECUTED / **NOT COVERED**

### 5. Test results / failures
- Status: UNEXECUTED
- Foundation verdict (`python tools/check_foundation.py`): UNEXECUTED — output/path: UNEXECUTED
- Python suite (`python tools/run_tests.py --jobs 1` as needed): UNEXECUTED
- Rust checks / compiled Qt gates: UNEXECUTED
- Five acceptance gates (doctor, preflight, launch, capture, bundle): UNEXECUTED
- Dock click round (`tools/qa/guest_click_round.sh --approved-dock`): UNEXECUTED
  (Expected honest shape on this guest is `offered=7 pass=7 fail=0 withheld=1` — Calendar withheld.
  A `pass=8` without a calendar handler is a contradiction, not a better result.)
- Failures and their exact tokens/failed step: UNEXECUTED
- Steps skipped and their recorded reasons: UNEXECUTED (a skip makes the verdict `incomplete`)

### 6. Resource measurements
- Status: UNEXECUTED
- Idle RAM / RSS / PSS (`tools/perf/native_idle_sampler.sh` + `native_idle_report.py`): UNEXECUTED — artefact: UNEXECUTED
- Incremental over Plasma `STOCK` baseline (same report, two aggregates): UNEXECUTED
- CPU / idle % (same report; `native_wakeup_probe.py` proxy): UNEXECUTED
- Startup time (`classic_startup_measure.py` wall/stage/pre-main): UNEXECUTED
- App launch latency (dock round `launch_window=` vs `window=<id>`): UNEXECUTED
- Peak memory (PSS/RSS max; soak): UNEXECUTED
- Wakeups (`PROXY_NOT_FRAME_TIMESTAMPS` — label as proxy): UNEXECUTED
- Reclamation: **NOT COVERED** (no repo tool defines the trigger/assertion)
- Soak (`tools/stability/run_native_soak.sh` + `native_soak_report.py`): UNEXECUTED
- Resource targets (<100 MiB idle PSS, 0.1 % idle CPU): targets only, **not measurements**; no PASS gate

### 7. Defects
- Status: UNEXECUTED
- Named defect id / exact observed token / repro command / affected pin / severity: UNEXECUTED
- Known structural limits (not new defects): Classic is an `ApplicationWindow`, not a containment;
  notifications have no daemon bridge; Quick Controls are read-only; no CI native guest acceptance.
- Do not convert a withheld dock tile or a late cold-start window into a defect without the §35f/§35g checks.

### 8. Package readiness
- Status: UNEXECUTED
- Beta recipe (`tools/build/beta_package_recipe.py plan|verify`): UNEXECUTED — artefact: UNEXECUTED
  (Recipe output is readiness-only: `COMPILE_NOT_RUN`, `installable=false`, `release_ready=false`.)
- Deterministic tarball digest / manifest digest: UNEXECUTED
- Installable beta with Linux binary at `6cd4f26…`: **NOT COVERED** — no compile evidence at this pin
- Install / uninstall / rollback of beta on a real Plasma guest: **NOT COVERED**
- Release / tag / publication / `main` promotion: UNEXECUTED and owner-gated (not performed)

### 9. Genuine blockers
- Status: UNEXECUTED
- `GUEST_ACCEPTANCE_NOT_RUN`: UNEXECUTED
- `NOT_MEASURED_AT_PIN`: UNEXECUTED
- `NO_SOAK_AT_PIN`: UNEXECUTED
- `NO_LINUX_BINARY` / `KF6_INVENTORY_UNRESOLVED`: UNEXECUTED
- `NO_SSH_KEY` / `NO_VM_LEASE`: UNEXECUTED
- `OWNER_VISUAL_ACCEPTANCE_NOT_RUN`: UNEXECUTED
- `RELEASE_NOT_PUBLISHED`: UNEXECUTED
- Anything recorded as a blocker must name the missing artefact or authorization. No blocker is cleared
  by a green CI job, an offline self-test, a synthetic fixture, or a target value.

### 10. Evidence links
- Doctor JSON: UNEXECUTED
- Preflight JSON (Pass A and Pass B): UNEXECUTED
- Launch log / ready line: UNEXECUTED
- Capture manifest (`manifest.json`, `complete`, `state_count: 8`) and 8 PNGs: UNEXECUTED
- Capture `--verify` and `--self-check` output: UNEXECUTED
- Dock round `table.tsv` / `VERDICT`: UNEXECUTED
- Bundle JSON (verdict, `missing`, `cannot_prove`): UNEXECUTED
- Resource raw TSV + report JSONs: UNEXECUTED
- Soak raw TSV + report: UNEXECUTED
- Build/compile evidence and binary SHA-256: UNEXECUTED
- Beta tarball + manifest digests: UNEXECUTED
- Owner visual acceptance record: UNEXECUTED

---

### Reporting rules (keep with the issue)
- A green manifest, `clean` bundle and green run mean only: recorded digests match bytes for the
  attempted states and named build. They do **not** prove the frame shows the claimed state, guest
  provenance, bytes unaltered after hashing, or human review.
- Record `UNEXECUTED` verbatim for anything not run; record `NOT COVERED` where no tool exists.
  Do not write "N/A", "pending", "likely fine" or an inferred PASS in their place.
- Resource numbers must carry the tool, command, elapsed time, sample count and artefact path;
  synthetic/offscreen values must be labelled as such (`SYNTHETIC`, `PROXY_NOT_FRAME_TIMESTAMPS`).
- Re-run acceptance after changes to popup loaders, overlay focus rules, capture/launch scripts or
  contract tests, to the pinned package/binary, or to the dock action/window-token tables
  (runbook §43–46a). Re-derive dock tile centres in the round that clicks.
