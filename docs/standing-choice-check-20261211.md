# Quarterly standing-choice check #1 — 2026-12-11

**Check date:** 2026-12-11 (quarterly cadence; next check due 2027-03-11)
**Base:** `integration/canopy-plasma6-20261127` at `cf211f4f` (fetched fresh; `origin/integration/canopy-plasma6-20261127` = `cf211f4f`)
**Standing order:** owner standing order 2026-12-10, skill `canopy-pm-standing-orders` order 1:
"Removal of the choice that remained standing" is checked quarterly — record the
check, its date, and the evidence each time. If the referent of "the choice" is
unclear in a new session, ask the owner rather than guessing; do not invent a candidate.

**Verdict (overall): UNDECIDABLE-needs-owner.** No record in the repo names a single
choice as "the choice that remained standing". The best-evidenced surviving open
decision (candidate C1 below) is explicitly reserved to the owner: the records
present two options and state that no constant changes until the owner picks.
This check therefore removes nothing, applies no patch, and changes no code.
Owner input needed is listed in §4.

## 1. Method and corpus

Searched every Markdown record that could hold a decision:

- Root directives: `CANOPY_HERMES_AUTHORITY.md`, `DEVELOPMENT_STATUS.md`,
  `NEXT_TASKS.md`, `AGENTS.md`.
- `docs/**/*.md` (216 files), including `docs/decisions/ADR-0001` … `ADR-0009`.

Corpus size: 220 Markdown files; 204 active files (16 under
`docs/archive/DO_NOT_USE_HISTORICAL_ONLY/` excluded as historical-only) totalling
35,247 lines.

Patterns searched (case-insensitive): `standing choice`, `choice that remained`,
`remained standing`, `survived narrowing`, `keep … for now`, `for now`, `defer`,
`revisit`, `default-on/off`, `opt-in/opt-out`, `temporary`, `decision log` / ADR,
`pending/awaiting decision`, `choice`, `quarterly`, `standing`, `narrow`,
`survived`, `still open`, `owner decision`, `unapplied/prepared patch`,
`until … owner`.

### Negative result (load-bearing)

| Pattern | Active hits | Meaning |
|---|---:|---|
| `standing choice` / `choice that remained` / `remained standing` | 0 | The literal referent does not exist in repo records. |
| `quarterly` | 0 | No prior quarterly record exists; this is check #1. |
| `for now` | 0 | No "keep X for now" note exists in active docs. |
| `survived narrowing` | 0 | No survival-after-narrowing statement exists. |
| `choice` | 14 | All generic (e.g. base choice, overlay choice) — see §2. |

The skill wording ("the one that survived narrowing") therefore has **no verbatim
repo referent**. Per the standing order itself, the referent must not be invented.
Section 2 lists every evidenced candidate that a reader could reasonably take for
it, with file+line, date set, revisit trigger, and current evidence. Section 3
picks the single best-evidenced candidate and explains why it still cannot be
decided from records alone.

## 2. Candidates

### C1 — Suite duration arm: re-baseline the seconds ceiling, or accept duration is a report (BEST-EVIDENCED)

- **What:** `MAX_SERIAL_SECONDS = 2,400` in `tests/test_c100_suite_duration_budget.py:117`
  names a serial-duration ceiling the gate cannot enforce. The file it reads,
  `tools/ci/suite_timings.json` (`TIMINGS_RELPATH`, line 51), does not exist, so
  `measured_serial_seconds` is always `None` and the ceiling can never be violated.
  A prepared but **unapplied** patch would read `tools/ci/module_timings.json`,
  normalise stem keys, and gate enforcement behind `SERIAL_CEILING_ENFORCED = False`.
- **Set / corrected:** 2026-12-10. `docs/SUITE_BUDGET_INSTRUMENT.md:1` title:
  "what it measures today, and the one decision left"; `:3-4` "first written
  2026-12-09 and corrected 2026-12-10"; `:17-20` "the measurement is defensible
  and the decision was not … What is left is one arm of the instrument that
  cannot fire at all." Corroborated at `docs/TEST_RUNNER.md:55-57` (baseline
  97,685 lines / 10,522 methods at `91db1910` on 2026-12-10, allowance 1.02) and
  `:83-87` "the one decision still open (the duration arm …). The duration patch
  there is prepared and unapplied; no constant changes until its owner decision
  is made." Git history agrees: `aa741a3b` 2026-12-09 (budget-instrument
  correction), `cb6798be` 2026-12-09 (re-baseline), `2f5e3fb6` 2026-12-09 (scope widening).
- **Revisit trigger:** owner pick between the two stated options
  (`docs/SUITE_BUDGET_INSTRUMENT.md:295-304`): (a) re-baseline
  `MAX_SERIAL_SECONDS` on measured data and flip enforcement on, or (b) accept
  duration is a report, not a budget, and delete/rename the constant.
  `:306-308`: flipping `SERIAL_CEILING_ENFORCED` without that decision "fails
  every tree, including the six already in flight".
- **Evidence for removing the standing arrangement (ceiling-that-cannot-fire):**
  - `tools/ci/suite_timings.json` absent; `tools/ci/module_timings.json` present
    (590 entries). Live re-measurement on this check's base:
    `collect_suite_cost()` → 659 modules, 98,664 lines / 10,592 methods
    (ceilings 99,638 / 10,732; slack 974 / 140), `timings_note` =
    "no committed timings file at tools/ci/suite_timings.json; seconds are an
    ESTIMATE …", `measured_serial_seconds = None`, coverage 0.
  - Committed `module_timings.json` sums to **3,946.7 s serial — 64% over the
    2,400 s ceiling** (`docs/SUITE_BUDGET_INSTRUMENT.md:202-205`), and the reader/
    writer key disagreement (stems vs `.py` names) means even committing the
    documented file would still report coverage 0 (`:207-221`). Verified live
    above: the arm still reports `None` today.
- **Evidence against deciding removal/retention from records alone:**
  - The patch exists but is deliberately unapplied
    (`docs/evidence/suite-budget-duration-arm-20261210.patch`; current test file
    has no `SERIAL_CEILING_ENFORCED` / `MODULE_TIMINGS_RELPATH` — grep confirms
    absence). Applying it changes no ceiling and ships enforcement `False`
    (`docs/SUITE_BUDGET_INSTRUMENT.md:277-293`).
  - Both resolutions are presented as owner picks; neither is recorded as taken.
    `docs/TEST_RUNNER.md:87` forbids constant changes before the pick.
- **Candidate verdict: UNDECIDABLE-needs-owner.** The standing-as-is (a named
  ceiling that asserts nothing) is indefensible on the records, but choosing
  *removal* (delete/rename the arm) versus *retention-with-re-baseline*
  (enforce on measured data) is exactly the reserved owner decision.

### C2 — Overlay peer-close (ADR-0008 "The choice")

- **What:** ADR-0008 decides R1 peer-close over stacking: exactly one content
  overlay open at a time; opening B dismisses A with no focus handoff.
- **Set:** `docs/decisions/ADR-0008-overlay-arbitration.md:3` "Status: proposed,
  2026-12-04"; decision at `:190-216` ("## The choice: what each side loses").
  Builds on ADR-0004 (`docs/decisions/ADR-0004-overlay-order.md:3`, proposed
  2026-12-03, rebound 2026-12-04).
- **Revisit trigger:** a future side-by-side request "is a new ADR that must also
  answer which overlay owns Escape while two are open"
  (`ADR-0008:214-216`). No such request is recorded.
- **Evidence for retaining:** stacking's recorded failure at `f1fa1785` — one
  Escape removed focused quick controls while settings stayed visible/unfocused
  (`ADR-0008:200-205`); peer-close costs (lost side-by-side, discarded launcher
  query) are explicitly accepted, not denied (`:207-216`).
- **Evidence current state is incomplete (so neither finished nor removable):**
  `tests/test_c100_overlay_arbitration.py:944,955` still carries two
  `RULE_UNDECIDED` skips (R3 root focus, R4 launcher open) and `RULE_DEBTS`
  (`:135-147`) still lists R3 (quick_controls: 2) and R4 (launcher), while R1/R2
  are marked closed (#1080, #1067). Live grep today: 2 `contentItem.forceActiveFocus`
  sites remain in `QuickControlsOverlay.qml`; `stack.priority` is gone (R2 landed);
  launcher still declares `overlayStackEvent` and emits open/close (R1 landed).
  ADR-0008 is still "proposed", not accepted.
- **Candidate verdict: RETAIN** (do not remove peer-close; finish R3/R4 first).
  Not the quarterly referent: ADR-0008 never calls peer-close "the choice that
  remained standing"; it calls it "The choice" between peer-close and stacking.

### C3 — Shell-pack trust: no third-party executable QML until owner signing decision

- **What:** only first-party packs may declare executable QML; third-party
  executable QML refused until a signing decision exists.
- **Set:** `docs/decisions/ADR-0002-shellpack-trust.md:3` "Status: proposed,
  2026-12-03"; rule at `:103-106` "No third-party pack may install executable QML
  until the owner makes a signing decision … Any relaxation is a new ADR".
- **Revisit trigger:** owner signing/provenance decision. None recorded.
- **Evidence:** fail-closed default still matches ROADMAP milestone 4
  (`ADR-0002:122-126`); no signing mechanism exists in records.
- **Candidate verdict: RETAIN.** A safety gate awaiting an owner decision, not a
  removable leftover; removing it without provenance would invert the trust model.

### C4 — Launcher catalogue bridge stays opt-in (`--launcher-catalog`)

- **What:** compiled desktop-entry catalogue inactive unless `--launcher-catalog`
  is passed; approved default ordering stays `8 : 6`.
- **Set:** `docs/CLASSIC_LAUNCHER_RUNTIME_CATALOG.md:13` (bridge "remains opt-in
  (`--launcher-catalog`), fail-closed and SYNTHETIC"); wiring APPLIED at archived
  tip `af97e116` (#637) per `:48-49`; blocker at `:408` "owner visual review
  before any opt-in catalogue becomes a default". Code today:
  `prototype/classic/main.cpp:8736,8766` opt-in gate intact.
- **Revisit trigger:** owner visual review + real-launch evidence (both `NOT_RUN`
  at `:408`). Neither recorded as done.
- **Candidate verdict: RETAIN opt-in.** No evidence supports promoting to default
  or deleting the bridge.

### C5 — Owner Tux icon preview stays opt-in (not approved)

- **What:** `--owner-icons-preview` shows owner PNGs; without it the approved
  eight-icon runtime is unchanged.
- **Set:** `docs/CLASSIC_OWNER_ICONS_OPTIN.md:1-5` "explicit, not approved …
  AWAITING_CHATGPT_VISUAL_APPROVAL"; opt-in terms `:9-21`; default-unchanged
  evidence `:97-102`; `NOT_RUN` real compositor/approval `:112-113`. Code today:
  `prototype/classic/main.cpp:8831ff` fail-closed opt-in gate intact.
- **Revisit trigger:** owner visual approval. Explicitly not granted by the doc.
- **Candidate verdict: RETAIN opt-in.** Approval state is the owner's to give.

### C6 — Native host-event bridge and Rust launch stay opt-in / off by default

- **What:** `--native-host-events` is the only subscription path; absent flag =
  inert (`docs/NATIVE_HOST_EVENT_BRIDGE.md:12-17`). Rust launch build is opt-in
  `CANOPY_RUST_LAUNCH=ON`, OFF by default (`docs/evidence/untested-surface-20261206.md`
  row 8; `docs/MERGE_LEDGER.md` #1197 VERIFIED opt-in).
- **Revisit trigger:** real platform (xcb/wayland) + guest evidence. Records show
  `NOT_RUN` guest acceptance generally (`DEVELOPMENT_STATUS.md:35-39`).
- **Candidate verdict: RETAIN opt-in/off.** No shipped-default claim exists to remove.

### Explicitly not candidates

- **Budget revisit procedure** (`docs/TEST_RUNNER.md:67-75`): a procedure for
  raising baselines, not a standing choice. It correctly forbids raising the
  allowance for a single PR (`:77-81`).
- **Rev3 workforce cap / A0.1** (`AGENTS.md:12-15`): governing directive, not a
  deferred toggle.
- **Eight-PR owner decisions** (`docs/OWNER_DECISIONS_EIGHT_PRS_20261210.md`):
  seven open PR dispositions awaiting owner letters — a queue, not a single
  standing choice; this check does not re-decide them.

## 3. The ONE best-evidenced candidate

**C1 (suite duration arm) is the best-evidenced proxy** for "the choice that
remained standing", for four record-based reasons — none of which proves identity:

1. It is the only candidate the records themselves call **"the one decision
   still open"** in two independent files (`docs/SUITE_BUDGET_INSTRUMENT.md:1,268`;
   `docs/TEST_RUNNER.md:84`), after the narrowing analyses of §2–§3 of the
   instrument doc eliminated the alternatives (scope widening landed #1290,
   per-change tool landed, ceiling re-baselined — `SUITE_BUDGET_INSTRUMENT.md:270-272`).
   What survived that narrowing is this arm.
2. It has an explicit date set (2026-12-09 → corrected 2026-12-10), an explicit
   revisit trigger (owner pick), and a prepared patch — the full shape the
   standing order asks a candidate to have.
3. Its current state is live-verifiable today (§2 C1: `measured=None`, coverage 0,
   3,946.7 s committed total 64% over) rather than resting on prose alone.
4. Every other candidate is either a settled-direction safety/visual gate
   awaiting external evidence (C3–C6) or an unfinished ADR whose own text
   forbids treating it as settled (C2).

**Why the verdict is still UNDECIDABLE:** best-evidenced proxy ≠ confirmed
referent, and the C1 records reserve the actual pick to the owner in so many
words. Inventing either "C1 is the choice" or "remove C1" would violate the
standing order's own instruction ("ask the owner rather than guessing").
This check therefore records the evidence and stops at the decision boundary.

## 4. Owner input needed (nothing here is guessed)

1. **Confirm the referent:** is "the choice that remained standing" C1 (duration
   arm), C2 (peer-close), another candidate above, or something outside repo
   records? One sentence settles it.
2. **If C1:** pick (a) re-baseline `MAX_SERIAL_SECONDS` on measured data and
   enforce, or (b) accept duration-is-a-report and delete/rename the constant
   (`docs/SUITE_BUDGET_INSTRUMENT.md:301-304`). Until picked, the prepared patch
   stays unapplied and no constant changes (`docs/TEST_RUNNER.md:87`).
3. **If C2/C3–C6:** state the triggering evidence (side-by-side request, signing
   decision, visual approvals, guest evidence) or confirm RETAIN until next
   quarterly check (**2027-03-11**).

No removal is executed by this check in code, config, or constants.

## 5. Verification performed for this check (#1)

- Base verified: `cf211f4f` = `origin/integration/canopy-plasma6-20261127` after
  fresh fetch; worktree `wt-standing2` created from `cf211f4f` on branch
  `docs/standing-choice-check-20261211` (absent beforehand; confirmed by `ls`).
- Corpus counts measured by script over the worktree (220 Markdown files;
  204 active; 35,247 active lines).
- Live suite-cost measurement: 659 modules, 98,664 lines / 10,592 methods,
  slack 974 / 140; duration arm `measured=None`, coverage 0 (see §2 C1).
- Targeted module run (from worktree root):
  `python3 -m unittest tests.test_c100_suite_duration_budget` →
  `Ran 16 tests in 3.598s — OK` (16, not 19: the duration-arm patch is unapplied,
  consistent with §2 C1).
- Growth guard on the base: `python3 tools/qa/suite_growth.py --base
  origin/integration/canopy-plasma6-20261127 --limit 0` →
  `total: +0 statements, +0 test methods — limit 0: within`.
  This change adds one Markdown doc only (suite growth +0 by construction;
  re-measured on the final head before the PR).
- No VM run. No code, test, QML, asset, or constant changed by this check.

## 6. Cadence record

| Check | Date | Base | Best-evidenced candidate | Verdict | Removal executed |
|---|---|---|---|---|---|
| #1 | 2026-12-11 | `cf211f4f` | C1 duration arm | UNDECIDABLE-needs-owner | No |
| #2 | due 2027-03-11 | trunk then | owner-confirmed referent | TBD | TBD |

