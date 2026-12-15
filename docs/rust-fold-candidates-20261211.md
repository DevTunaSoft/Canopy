# Rust-fold candidates audit — 2026-12-11

Base: trunk `integration/canopy-plasma6-20261127` tip at audit time.
Scope: audit only. No code changes; this document ranks what could be folded
into Rust (`rust/canopy-launch` / `rust/canopy-launch-capi`) behind the existing
C face, in the shape the two completed folds already use: caller builds one
sheet, Rust answers, caller copies the answer out. Every file/function citation
below was verified by grep in the audit worktree. Suite growth for this change:
+0 (docs only).

## Ranking at a glance

| # | Candidate | Copies today | Sheet-shaped? | Verdict |
| --- | --- | --- | --- | --- |
| 1 | Launcher ranking | 3 (+1 Python near-parity copy) | Yes, with one stated decision | **Fold first** — only candidate with three live implementations and a user-visible divergence |
| 2 | Withheld text | Rust (decision) + C++ composer + QML fallback literal | Already folded | Complete the fold: retire the two residue wordings |
| 3 | Notification dismissal | Python model + inert C++ stub | Render join yes; persistence no | Fold the render join only, after a hash-dependency decision |
| 4 | Quick-controls selection | Python `decide()` + QML mirror/precedence | `decide()` yes; precedence no | Fold `decide()` only |
| 5 | Window-token table | Python-derived + C++ hand tables + launcher map | No — it is data | Do not fold as logic; low value, high blast radius |
| 6 | OFF mirrors | C++ copies of two Rust folds | Already sheets | Not fold candidates. Retirement = deleting OFF support, separately gated |

The prior finding is **verified, with one refinement**: ranking has three
implementations, but Python holds two of them. `rank_matches` already agrees
with the shipped C++/QML order; `rank_applications` is the divergent superset.

## 1. Launcher ranking — three implementations, known divergence

### The implementations

| Copy | Where | Tiers | Within-tier order | Bounds / failure |
| --- | --- | --- | --- | --- |
| Python (rich) | `canopy_features/launcher/app_search_ranking.py` — `rank_applications()` (:124), `_classify()` (:84), `_subsequence_span()` (:55) | exact > prefix > substring > **fuzzy** > all (`_TIER_RANK` :32) | substring: match position; fuzzy: minimal subsequence span; then folded length, folded name, catalog index (sort key :155-161) | No query/name/candidate bounds; type errors raise `TypeError` |
| Python (parity) | `canopy_features/launcher/app_search_casefold.py` — `rank_matches()` (:153) | exact(3) > prefix(2) > substring(1); empty = ANY(0) | score desc, then catalog index | query ≤128, name ≤256, candidates ≤4096, results ≤64; violations raise `AppSearchError` |
| C++ (compiled, uncalled by product) | `prototype/classic/LauncherModel.h` — `LauncherModel::filter()` (:88); wrapper `LauncherCatalogModel::filter()` in `LauncherModel.cpp` (:99) | exact(3) > prefix(2) > substring(1) | `stable_sort` on score alone → catalog order | `MaxResults` 64 default cap; invalid input → `Rejected` view, 0 results. Compiled into `canopy-classic-spike` (`CMakeLists.txt`:13) but grep finds no product caller in `main.cpp` — only the catalog bridge, `selfTest()`, and probes call it |
| QML (live shipped path) | `prototype/classic/LauncherOverlay.qml` — `matchScore()` (:202), `filteredApps` (:222), `searchKey` (:136), `selectedName()` (:266) | exact(3) > prefix(2) > substring(1), via three buckets | catalog order within tier | No result cap, no candidate cap; rejected input → `[]` (:224) |

The QML copy is the one a user sees: Enter launches `filteredApps[0]` through
`selectedName()` (`LauncherOverlay.qml`:196, :266-269), so its order *is* the
launch decision. The C++ copy exists to mirror it off the QML thread and is
pinned to it by `tests/test_classic_launcher_search_ranking_parity.py`. The
Python copies have no shipped caller: `rank_applications` is called only from
`catalog_search.py`, `launcher_intent_summary.py`, `native_launcher_search.py`;
`rank_matches` only from `launcher_favorites_projection.py` and
`launcher_search_view.py`.

### Divergence list (rich Python vs shipped C++/QML)

- **D1. Fuzzy tier (match-set divergence).** `rank_applications` matches an
  ordered subsequence with gaps (`_subsequence_span`, :55-81); the shipped
  paths return no match. Different *rows*, not just different order.
- **D2. Within-tier keys.** Rich Python orders substring hits by first-match
  position and fuzzy hits by span, then by folded length and folded name.
  Shipped paths keep catalog order within a tier. Same tier, different order —
  and therefore a different Enter target.
- **D3. Result cap.** C++ truncates at `MaxResults` (64); QML and rich Python
  are uncapped. Pinned as "prefix, not parity" by
  `test_result_cap_is_a_prefix_not_parity`
  (`test_classic_launcher_search_ranking_parity.py`:545).
- **D4. Fold and normalization.** Rich/parity Python fold with the Qt simple
  1:1 fold (`fold()`, `app_search_casefold.py`:84) and `rank_matches` also
  applies NFKC (`_normalize()`, :92). C++ uses `toCaseFolded()`
  (`LauncherModel.h`:101, :108). QML uses JS `toLowerCase()` (:137, :206) —
  not a casefold: a word-final sigma matches in the model and not in the
  overlay, pinned by `test_final_sigma_match_divergence_is_named`
  (`test_classic_launcher_search_ranking_parity.py`:571). No shipped path does
  NFKC, so Python is a superset on compatibility characters too.
- **D5. Bounds and failure shape.** Rich Python has no length bounds and
  raises; parity Python bounds and raises `AppSearchError`; C++ bounds and
  returns a `Rejected` view; QML bounds and returns `[]`. The two Python
  copies disagree with each other on bounds.
- **D6. Empty query.** Rich Python returns tier `all` in catalog order (:140).
  C++ `filter()` rejects empty input; browsing is the separate `browse()`
  (`LauncherModel.h`:73). QML returns the full catalog only in `browse`
  query state (:223). "Empty" is three different contracts.
- **D7. Trimming is the only agreement.** All paths trim the query
  (`strip()` / `trimmed()` / `trim()`); internal whitespace is retained
  everywhere.

### Inputs / outputs

- Inputs: query string; ordered catalog of title strings; (C++/parity) limit.
- Outputs: ordered titles with tier/score and original index; first entry is
  the Enter-selection in every copy that has one.

### Sheet-shaped?

Yes — query + catalog is one bounded input, the answer is a pure ordering.
One decision must be stated on the sheet or in the fold: which ordering is
*the* ordering (see parity plan). Bounds are sheet facts, not fold logic.

### Tests today

- `tests/test_c100_launcher_app_search_ranking.py` — rich-Python tiers, fuzzy
  tightness, tie determinism (`test_tier_order_exact_prefix_substring_fuzzy`
  :24, `test_fuzzy_subsequence_excludes_out_of_order_and_ranks_tighter` :52).
- `tests/test_c100_launcher_app_search_minimal_span.py` — span minimality
  (`test_exhaustive_parity_with_brute_force` :50).
- `tests/test_c100_launcher_casefold_qt_parity.py` — fold parity against the
  real Qt toolchain (`test_the_compiled_model_does_not_fold_sharp_s` :315,
  `test_the_qml_leg_folds_the_same_way` :321).
- `tests/test_classic_launcher_search_ranking_parity.py` — QML vs C++ over one
  shared query table (`test_overlay_and_model_agree_on_every_query` :478);
  names D3 and the sigma half of D4 instead of fixing them.
- `tests/test_classic_launcher_search.py` — compiled `filter()`/`browse()`
  bounds and selection.

### Risk

Medium. The fold changes Enter behaviour if it adopts rich-Python order
silently. Done as "measure first, adopt by stated decision", the risk is
contained: the shipped order is the conservative default and the probe can
price the rich order exactly (full plan below).

## 2. Notification dismissal

### Copies

| Copy | Where | Role |
| --- | --- | --- |
| Python decision | `canopy_features/notifications/panel_model.py` — `panel_identity()` (:304), `NotificationPanelModel.render()` (:468), `.dismiss()` (:550); store handle protocol `DismissalStoreHandle` (:203); persistence in `dismissal_store.py` (`apply_dismiss()` :421) | Authoritative: identity derivation, dedupe, dismissed exclusion, degraded-store behaviour |
| C++ shipped stub | `prototype/classic/main.cpp` — `NotificationPanelModelBridge` (:3894): `render()` maps records to rows with null identity, `dismiss_available=false`, reason `store-degraded` (:3918-3920); `dismiss()` always returns false (:3934) | Deliberately inert: the comment (:3889-3892) states the Python model is authoritative and no dismissal store is connected in the compiled preview |
| QML surface | `prototype/classic/NotificationCenter.qml` — `dismissNotification()` (:620), `dismissRow()` (:650), `dismissAllNotifications()` (:656), `dismissedCount` derived as delivered − rendered (:140) | Asks the model, reloads, announces, restores focus; never removes a row itself |

### Inputs / outputs

- Inputs: bounded snapshot rows (`id`, `title`, `body`, `source`/`app`,
  `topic`, `arrival`); store state (`status`, `writable`, dismissed set).
- Outputs: `PanelView` — ordered `PanelRow`s (64-hex identity,
  `dismiss_available`, reason), one status line, `degraded`, `truncated`.
  Bounds: 200 rows; display clamps app 64 / summary 120 / body 280 / topic 64
  (`panel_model.py`:135-145). Identity is a domain-tagged, length-framed
  SHA-256 of the host `id` only (:334-336) — text edits and re-deliveries do
  not resurrect a dismissed row.

### Sheet-shaped?

The `render()` join is: snapshot + stated store facts → rows. The
`dismiss()` half is not: it persists (atomic document, FIFO cap, one prune at
construction, `panel_model.py`:85-88). A fold owns the join; the store stays
host-side. Note the identity hash needs a SHA-256 implementation in Rust; the
workspace `Cargo.lock` carries no `sha2` entry today (grep-verified), so this
candidate starts with a dependency decision the ranking fold does not need.
Also note QML derives `dismissedCount` arithmetically (:140), conflating
dedupe/truncation with dismissal; a fold must state whether it reproduces or
replaces that derivation.

### Tests today

- `tests/test_c100_notification_panel_model.py` — render/dismiss/dedupe/
  degraded matrix (`test_some_dismissed_are_excluded_in_order` :175,
  `test_ordering_is_preserved_with_mixed_duplicates_and_dismissals` :219).
- `tests/test_c100_notification_dismissal_store.py` — persistence
  (`test_dismissal_survives_a_restart` :303).
- `tests/test_c100_notification_center_model_wiring.py` — QML asks the model
  (`test_dismissal_is_asked_of_the_model` :170).
- `tests/test_c100_notification_row_end_to_end.py` — compiled-path dismissal
  (`test_close_notification_dismissal_removes_the_row_and_count` :698).
- `tests/test_c100_identity_unification.py` — one identity everywhere
  (`test_redelivered_notification_stays_dismissed` :191).

### Risk

Medium-high. The identity scheme is load-bearing across the badge model, the
DBus source and the dismissal store (single derivation,
`panel_model.py`:33-40). A byte-different Rust hash silently resurrects every
dismissed row. Foldable, but only behind a parity probe over identity inputs
and with the dependency question answered first — hence rank 3, not 2.

## 3. Quick-controls selection

There is no selected-row state in the shipped panel; the decision is per
domain: *may this row offer its control / its Settings page, and why not.*

### Copies

| Copy | Where | Role |
| --- | --- | --- |
| Python decision | `canopy_features/system/quick_controls_state.py` — `QuickControlsState.decide()` (:358), `_decision()` (:335), `view()` (:364); `Decision` (:228); availability = control **or** settings allowed (:264); privileged actions always refused (:347-350) | Pure policy over interfaces/observations/grants |
| QML mirror + precedence | `prototype/classic/QuickControlsOverlay.qml` — `trustedView()` (:618) validates an adapter view against the same labels/disclosures ("mirrors `quick_controls_state.py`", :616-617); `fallbackView()` (:591) synthesizes a fail-closed view; `viewFor()` (:673) precedence: host state → context object → controller → probe → fallback; `canControl()` (:748) additionally requires a live `actionBridge.request`; `requestControl()` (:918) | The shipped gate a click actually passes |

### Inputs / outputs

- Inputs: domain (network/audio/power/session), action, interface flags
  (settings bridge, per-action bridges), observations, grants, adapter
  presence, action-bridge presence.
- Outputs: `(allowed, reason, disclosure)` per domain/action; row
  availability; selection message text in QML.

### Sheet-shaped?

`decide()` is a small closed table (4 domains × closed actions) — squarely
sheet-shaped. The QML precedence chain and the `actionBridge` presence fact
are adapter selection, not policy; `canControl()` conjoins them, so a Rust
fold that answers only `decide()` answers a *different question* than the
click asks. The sheet must state bridge presence or the fold's caller must
keep that conjunct — say which.

### Tests today

- `tests/test_agent55_visual_defect_regression.py` —
  `test_quick_controls_four_domains_stay_fail_closed_and_disabled` (:105).
- `tests/test_c100_quick_controls_host_status.py` — domain vocabulary parity
  (`test_domains_match_the_existing_quick_controls_vocabulary` :692).
- `tests/test_c100_status_contract_consumers.py` — gate-name accounting
  (:336).

### Risk

Low-medium. Small surface, fail-closed on both sides. The risk is
question-drift (folding `decide()` while QML keeps gating on bridge presence
and adapter precedence), not behaviour drift. Rank 4: cheap to fold, little
duplication debt retired beyond one mirror table.

## 4. Window-token table

### Copies

| Copy | Where | Role |
| --- | --- | --- |
| Python (derived) | `canopy_features/windows/x11_client_list.py` — `APP_EXECUTABLES` (:225), `APP_CLASSES` (:231), derived in `_row()` (:200) from `launch_allowlist` tokens + kind-split aliases (`EXECUTABLE_ALIASES` :152, `CLASS_ALIASES` :164) + capability programs (`_capability_tokens()` :209), minus `GENERIC_TOKENS` (:191); ambiguity → `None` in `_index()` (:240); `app_for_executable()` (:300), `app_for_class()` (:304) | Single-source derivation: allowlist → tokens |
| C++ (hand tables) | `prototype/classic/main.cpp` — `kExecutableTokens` (:2595), `kClassTokens` (:2632), `appForToken()` (:2686, ambiguous → empty), `appForExecutable()` (:2710), `appForWindowClass()` (:2722) | Restated copy, kept equal by parity tests |
| Launcher map (third source) | `SystemAppLauncher::capabilityAppForToken()` (`SystemAppLauncher.cpp`:446), consulted by `appForToken()` when both tables miss (`main.cpp`:2705) | Covers capability-backend programs with no desktop id |

### Inputs / outputs

Token (executable basename or WM_CLASS class half) → approved dock label or
empty/None. The content is a lookup table; there is no decision logic beyond
ambiguity and fallback.

### Sheet-shaped?

No. Folding this means *moving data* into Rust and deleting two restatements
— the opposite of the allowlist's single-source derivation. The parity tests
already pin all copies against each other, so the drift risk the fold would
retire is already gated.

### Tests today

- `tests/test_c100_window_token_table_parity.py` — both-direction table
  equality (`test_the_python_tables_match_the_compiled_ones_exactly` :179),
  kind split (:212, :220, :230), capability coverage (:253, :260, :272).
- `tests/test_c100_launch_allowlist_mirror_parity.py` — allowlist mirrors.

### Risk

High for near-zero logic win: any Rust-owned table must preserve ambiguity
semantics, the capability fallback, generic-token exclusion and the
executable/class kind split, and deleting the C++ tables touches the shipped
observer path in `main.cpp`. Rank 5.

## 5. OFF mirrors — already folded; retirement is a separate decision

These are not fold candidates. Both Rust folds (launch refusal, dock
activation) are shipped owners today; the C++ mirrors exist only so
`-DCANOPY_RUST_LAUNCH=OFF` still answers a click, and as the differential
oracle that proves the Rust owner.

| Mirror | Rust owner | Product caller (ON) | Probe | OFF wiring |
| --- | --- | --- | --- | --- |
| `canopy::dock::mirrorDecide()` (`DockActivationMirror.cpp`:254, `.h`:18) | `activation_plan()` (`rust/canopy-launch/src/activation.rs`:1137) via `canopy_launch_activation_plan()` (`capi.rs`:563) | `canopy::dock::decide()` (`DockActivation.cpp`:212) | `canopy-rust-launch-activation-probe` (`CMakeLists.txt`:304) over the documented 19,512-world matrix (`DockActivationProbe.cpp`:5, fail-on-count-change :435) | Added to `canopy-classic-spike` only under `if(NOT CANOPY_RUST_LAUNCH)` (`CMakeLists.txt`:379-385) |
| `canopy::launch::mirrorAnswer()` (`SystemAppLauncherRefusalMirror.cpp`:80, `.h`:27) | `launch_plan()` (`rust/canopy-launch/src/plan.rs`:457) via `canopy_launch_plan()` (`capi.rs`:311) | `canopy::launch::refuse()` (`DockLaunchRefusal.cpp`:82) | `canopy-rust-launch-refusal-probe` (`CMakeLists.txt`:275) over every row world × availability arm + capability worlds (`LaunchRefusalProbe.cpp`:7-13; count computed and printed :376) | Same OFF branch (`CMakeLists.txt`:379-392), plus the capability probe's OFF arm |

Caller classification is enforced mechanically:
`rust/canopy-launch/tests/export_callers.rs` lists both plan entries as
`PRODUCT` (:25-39) and fails if a product caller disappears. The prior audit
(`docs/rust-export-caller-audit-20261210.md`) records both ownership swaps as
verified against the configured build.

**Retirement condition:** deleting a mirror deletes OFF support *and* its
differential oracle in the same commit. That is only defensible when OFF is
itself retired as a supported configuration — a product decision, not a fold.
Until then the correct action is: none. Rank 6 (do not fold; already folded).

## 6. Withheld text — decision folded, two residue wordings remain

### Copies

| Copy | Where | Role |
| --- | --- | --- |
| Rust (owner of the decision's sentence) | `launch_sentence()` (`rust/canopy-launch/src/refusal.rs`:102), reached via `LaunchPlan::sentence()` (`plan.rs`:295) and the `sentence_out` of `canopy_launch_plan()` | The sentence the plan earns, copied out by `canopy::launch::refuse()` (`DockLaunchRefusal.cpp`:18-20) |
| C++ composer (OFF + fallback) | `DockRefusalText::launchRefusal()` / `activationRefusal()` (`DockRefusalText.cpp`:5, :34); `SystemAppLauncher::refusalSentence()` (`SystemAppLauncher.cpp`:497) returns the Rust sentence on the ON arm (:502-504) and falls back to the composer otherwise (:510) | Live on OFF builds; dead-but-pinned text on ON builds |
| QML fallback literal | `tileRefusalSentence()` (`Main.qml`:573): bridge present → `withheldSentence()` (`main.cpp`:5084); bridge absent → `"<name> has no destination on this system"` (:577) | **A third wording owned by neither table** — reachable whenever the host bridge is missing |
| Rust test mirror | `focus_sentence()` (`refusal.rs`:127) — "No product caller… delete it when `DockRefusalText.cpp` goes" (:120-125) | Pins activation sentences sentence-for-sentence via `tests/parity.rs` |

### Inputs / outputs

Label + refusal code (+ running/state-ready/intent for the activation family)
→ one sentence. The withheld set itself is decided by
`SystemAppLauncher::tileOffered()` (`SystemAppLauncher.cpp`:513) through the
same plan; QML only partitions candidates (`withheldDockTiles()`,
`Main.qml`:554).

### Sheet-shaped?

Already folded: the sentence rides inside the plan answer. What remains is
residue removal, not a new fold: (a) the QML fallback literal, (b)
`DockRefusalText` as a second composer on the ON path.

### Tests today

- `tests/test_c100_dock_activation_actions.py` — withheld tiles keep a
  reachable reason (`test_every_declared_tile_is_clicked_or_withheld_with_a_reason`
  :1539, `test_a_withheld_tile_keeps_its_reason_reachable` :1687).
- `prototype/classic/tests/DockRefusalTextTest.cpp` — offline truth table for
  every refusal sentence (target wiring `CMakeLists.txt`:399).
- `rust/canopy-launch/tests/parity.rs` — Rust sentences pinned to the C++
  composer tables.

### Risk

Medium-low. Sentence text is user-visible and byte-pinned, so removal must
move the pins with the text — but both oracles (Qt truth table, Rust parity)
already exist. The one real defect here is the QML fallback literal naming a
cause ("no destination") the launcher never checked. Rank 2: smallest real
work, mostly done.

## Top pick: launcher ranking fold, with parity-probe plan

Ranking is the only candidate with three implementations, two of which are
shipped-adjacent and disagree on match set, order, cap and fold. The fold:
one Rust ranking function behind a new C face; C++
`LauncherModel::filter()` and QML `matchScore()`/`filteredApps` become
callers that render its answer; rich Python `rank_applications` becomes the
specification oracle (then retires), parity Python `rank_matches` retires
with it. No new crate needed beyond the existing `canopy-launch*` shape.

### Decision gate (before any code)

The probe below measures divergence; it must not silently pick a winner.
State the adopted semantics explicitly: recommended default is the **shipped**
semantics (3 tiers, catalog tie-break, C++ cap made uniform) because that is
the order users currently launch by. Adopting rich-Python semantics (fuzzy
tier, within-tier keys) is a product change — Enter targets change — and
should be a separate, named decision with its own probe expectations, not a
side effect of folding.

### Parity probe: world matrix over synthetic app sets

One query table, asked of every implementation in one run, in the shape
`test_classic_launcher_search_ranking_parity.py` already uses (real QML in a
real engine + compiled C++ probe), extended with a Rust leg once the fold
exists and with rich Python as the recorded oracle:

- **Catalogue worlds:** permutations/subsets of a fixed title pool covering
  exact/prefix/substring/fuzzy collisions; repeated-character titles (the
  `ab` in `aab` span case, `app_search_ranking.py`:58-59); equal-score ties
  in both catalog orders; duplicate titles; single-character titles and
  queries; titles differing only by case; >64 matches (cap world); >4096
  candidates (bounds world, parity copy only).
- **Query worlds:** empty, whitespace-only, over-length (129 chars),
  control-character, one-char, subsequence-only (`tm`), compatibility
  characters, non-ASCII (sharp-s, word-final sigma, ligatures), and the
  documented defect row (`term` over `Terminal Emulator` before `Term`).
- **Recorded per world:** ordered names, tier/score per entry, count, and
  the Enter-selection (`selectedName()` / `selectedIndex == 0` equivalent).
  Divergence is recorded per world as *accepted* (named, with the D-number
  from §1) or *failure*; the accepted set is the fold's contract.

### Flip tests per tier key

For each ordering key, a minimal pair whose order flips iff the key is
dropped or reversed; assert the fold follows the adopted semantics on the
pair (and, where adoption is shipped semantics, assert it *differs* from
rich Python — proving the divergence is priced, not hidden):

| Key | Flip pair shape | Pins |
| --- | --- | --- |
| Tier rank | exact title after a prefix title in catalog | exact beats prefix beats substring |
| Substring position | two substring hits, later catalog entry matches earlier in the title | D2 (rich only) |
| Fuzzy span | two subsequence hits, tighter span later in catalog | D1/D2 (rich only) |
| Folded length | same-tier titles of different lengths, shorter later | D2 (rich only) |
| Folded name | same-tier, same-length titles in reverse alpha catalog order | D2 (rich only) |
| Catalog index | identical titles / full ties | stable everywhere |
| Cap | 65+ matches | C++ result is a prefix of QML order (D3) |
| Fold | sharp-s and final-sigma queries per leg | D4 per implementation |

### OFF retirement condition

Mirror the two completed folds' pattern. Retire the QML/C++ ranking copies
only when all of the following hold in the same change set:

1. The Rust ranking entry is classified `PRODUCT` (export-callers gate,
   `export_callers.rs` pattern) with a caller on the shipped overlay path —
   QML asks Rust; there is no JS tier arithmetic left to pin.
2. Source-scan assertions (LaunchRefusalProbe pattern) prove no tier/score
   literals remain in `LauncherOverlay.qml` or `LauncherModel.h`, and the
   shipped target's source list does not quietly re-add a ranking copy.
3. The world-matrix probe is green with every remaining divergence in the
   accepted set named by D-number; the cap behaviour is one stated rule on
   all legs.
4. Python `rank_applications`/`rank_matches` are deleted or demoted to test
   oracle in a suite-growth-neutral change (folding must reclaim their
   lines, not add a fourth copy).

Until 1–3 hold, all implementations stay. Deleting the QML copy first would
remove the shipped behaviour the fold is meant to preserve.
