# Launcher ranking divergence — spike probe (2026-12-11)

Base: `integration/canopy-plasma6-20261127` @ `5ead39820adc2ffd4f295ae0be6e17592adbab6a`.
Branch: `spike/launcher-rank-probe-20261211`. Throwaway spike; no production code changed.
Reproducer: `tools/qa/launcher_rank_probe.py` (seeded, zero-cost; run from repo root).

## Implementations found (four, not three)

| ID | Location | Tiers | Within-tier order | Fold | Limits / rejection |
|---|---|---|---|---|---|
| PY-A | `canopy_features/launcher/app_search_ranking.py:124` `rank_applications` | exact>prefix>substring>**fuzzy (subsequence, span-minimal)** | tier, match pos/span, **len(folded)**, folded title, index | 1:1 Qt fold (`app_search_casefold.fold`, no NFKC) | none in function; blank query → all, catalog order, **unbounded** |
| PY-B | `canopy_features/launcher/app_search_casefold.py:153` `rank_matches` | exact>prefix>substring | tier, **catalog index only** | NFKC + 1:1 fold + strip | ≤4096 candidates, ≤64 results, query ≤128, name ≤256 (raises) |
| CPP | `prototype/classic/LauncherModel.h:88` `LauncherModel::filter` | 3/2/1 exact/prefix/substring | `stable_sort` score desc → **catalog index** | `QString::toCaseFolded` (1:1) | ≤4096, ≤64; **whole call Rejected** if any name empty/>256/control or query blank/>128/control |
| QML | `prototype/classic/LauncherOverlay.qml:202,222` `matchScore`/`filteredApps` | 3/2/1 | **catalogue order** (bucket concat) | JS `toLowerCase` | query >128/control → `[]`; name empty/>256 → skipped individually; **no result cap** |

No implementation has a recency/MRU tier (`grep recency|recent|mru|lastUsed` over all
four files: 0 hits). PY-B is the ranker `launcher_search_view.compose_search_view`
actually calls (`launcher_search_view.py:115`); PY-A is used by `catalog_search`,
`native_launcher_search`, `launcher_intent_summary`.

## Probe results (69 generated sets × 18 queries = 1242 cases)

Membership = different result sets; Order = same set, different order;
Top1 = first result differs (Enter launches a different app).

| Pair | Membership | Order | Top1 differs |
|---|---|---|---|
| PY-A vs PY-B | 158 (12.7%) | 130 (10.5%) | 91 |
| PY-A vs CPP | 124 (10.0%) | 136 (11.0%) | 97 |
| PY-A vs QML | 124 (10.0%) | 136 (11.0%) | 97 |
| PY-B vs CPP | 34 (2.7%) | 0 | 0 |
| PY-B vs QML | 34 (2.7%) | 0 | 0 |
| CPP vs QML | **0** | **0** | **0** |

All PY-A divergence is the fuzzy tier + length/alpha tie-ranking. All PY-B-vs-CPP/QML
divergence is NFKC: PY-B matches ligature `ﬁle` for query `file`; CPP/QML do not
(neither NFKC-normalizes; Qt `toCaseFolded` and JS `toLowerCase` are 1:1).

Representative cases (`tools/qa/launcher_rank_probe.py` prints full examples):

- **Fuzzy membership:** set `[…, "Startup Disk Creator"]`, query `set` —
  PY-A `[Settings, System Settings, Startup Disk Creator]`;
  PY-B/CPP/QML `[Settings, System Settings]`.
- **Fuzzy ordering:** query `file`, set `[…, "Profile", "Prefile"]` —
  PY-A `[File, Files, Prefile, Profile]` (substring pos 3 < 4);
  others `[File, Files, Profile, Prefile]` (catalogue order).
- **Top-1 (launch divergence):** query `mus`, set `[…, "Music", "Muse", "Musical"]` —
  PY-A `[Muse, Music, Musical]` (shorter title wins);
  PY-B/CPP/QML `[Music, Muse, Musical]` (catalogue order). Enter launches
  different apps depending on which implementation a host wires in.
- **NFKC:** query `file` matches `ﬁle` (U+FB01) in PY-B only.

## Sharp edges outside the generated corpus (targeted probes)

- Blank query: PY-A returns all (100/100); PY-B returns ≤64; CPP `filter()` returns
  **Rejected/empty** (blank is `browse()`, not `filter()`, `LauncherModel.h:98`);
  QML returns all as browse (`queryState=="browse"`). PY-A/PY-B have no browse/search split.
- Result cap: PY-A unbounded (100/100 for query `app` over 100 `AppNNN` names);
  PY-B and CPP cap at 64; QML uncapped (100 shown). Existing parity test already
  pins the Model-vs-QML 64-vs-grid difference.
- One invalid name (`""`) in the set: CPP rejects the **entire** call (`None`);
  QML skips it; PY-A/PY-B return matches for the rest.
- Control-char query: CPP whole-call reject; QML `[]`; PY-A/PY-B raise
  (`AppSearchError`) or never match.
- PY-A and PY-B agree with CPP/QML on `STRASSE` ≠ `Straße` (shared 1:1 fold);
  PY-B alone adds NFKC on top.

## Runtime authority verdict

**The shipped shell runs QML ranking, not C++ and not Python.**

Trace: `Main.qml:308` instantiates `LauncherOverlay` → its `filteredApps`
(`LauncherOverlay.qml:222`) drives the grid (`model: launcher.filteredApps`,
line 755) and Enter launches `filteredApps[0]` via `selectedName()` (lines 266, 693).
The C++ `LauncherModel::filter` has **no QML caller**: the host bridge
`LauncherCatalogBridge` (`main.cpp:3946`) exposes only `active`, `rowCount`,
`applications()` — never `filter()`/`browse()`. `LauncherCatalogModel::filter`
is reached only from `selfTest()` (`LauncherModel.cpp:435`). C++ is a host-side
mirror kept honest by `tests/test_classic_launcher_search_ranking_parity.py`
and `tests/test_c100_launcher_casefold_qt_parity.py`; it computes nothing at runtime.

**Python has no runtime caller in the shipped shell.** `rank_applications` is
registered in the pure capability catalog (`canopy_core/capabilities.py:32`,
`launcher.search.rank`) — metadata/lookup only, lazy import, nothing invokes it
(no caller outside `canopy_features` pure modules and tests; zero hits in
`prototype/`). PY-A/PY-B callers (`catalog_search`, `native_launcher_search`,
`launcher_search_view`, `launcher_intent_summary`, `shell_action_decision`) are
pure-Python compositions exercised by tests, not by the Qt process. So the
fuzzy tier and the length/alpha tie-ranking exist **only** in Python: if a future
host wired `catalog_search`/`compose_search_view` results into the overlay,
Enter-to-launch would change on 97/1242 probe cases with no visual change.

## The single Rust sheet that would subsume all four

One pure function, called by the host bridge and consumed by QML as an opaque
ordered list (QML keeps rendering/selection only):

```
rank(query: &str, titles: &[String], limit: u32) -> RankResult
  tier(query_folded, title_folded):
    Exact | Prefix | Substring(pos) | Fuzzy(span) | None   // 1:1 fold, no NFKC by default
  order: tier desc, fuzzy-span/pos asc, folded-len asc, folded asc, index asc
  browse: blank query -> catalog order (explicit, separate from search)
  reject: control chars, query >128, any name empty/>256/>4096 candidates -> fail closed
```

Decisions the owner must make explicitly (they are behaviour changes, not cleanup):
(1) adopt or drop the fuzzy tier — dropping it makes Rust ≡ today's CPP/QML on
membership and keeps only the ordering change; (2) adopt PY-A's length/alpha
tie-ranking or keep catalogue order — this alone flips Top-1 on the `mus` case;
(3) NFKC on/off (PY-B-only today); (4) result cap 64 everywhere (QML is uncapped);
(5) whole-call vs per-name rejection of one bad title. Until those are decided,
the honest statement is: **CPP≡QML≡PY-B (modulo NFKC/cap/rejection edges) is the
de-facto contract; PY-A is a divergent superset with no runtime caller.**

## Reproduce

```
python tools/qa/launcher_rank_probe.py   # from repo root; seeded (20261211)
```

## Status

- Probe: PASS (numbers above reproduced from a clean run of the committed harness).
- Docs/harness only; suite_growth +0 expected (no test added).
- NOT RUN: full foundation suite, C++ compile probe, QML runtime — no code changed,
  so there is nothing for them to prove; marked NOT RUN rather than implied green.
