#!/usr/bin/env python3
"""Launcher-ranking divergence probe (throwaway spike harness).

Compares, over generated name sets x queries:
  * PY-A  canopy_features.launcher.app_search_ranking.rank_applications
          (tiers exact>prefix>substring>fuzzy; within: pos/span, len, fold, idx)
  * PY-B  canopy_features.launcher.app_search_casefold.rank_matches
          (tiers exact>prefix>substring; within: catalog index; NFKC+fold+strip)
          -- the ranker actually used by launcher_search_view.compose_search_view
  * CPP   transliteration of prototype/classic/LauncherModel.h filter()
          (tiers 3/2/1 exact/prefix/substring; stable_sort score desc -> index;
           limit 64; reject whole call if any name invalid/empty/>256 or
           query empty/whitespace/>128/control chars)
  * QML   transliteration of prototype/classic/LauncherOverlay.qml
          matchScore/filteredApps (tiers 3/2/1; catalogue order within tier;
           NO limit; JS toLowerCase; skips invalid names individually;
           query rejected only if >128 or control chars; browse if blank)

QML-vs-CPP fold difference (JS toLowerCase vs QString::toCaseFolded) is
faithfully modelled only approximately: Python .lower() is used for both
plus the repo's 1:1 `fold()` for CPP/PY-A. On the generated ASCII sets they
coincide; on non-ASCII they can differ (documented, probed separately).
"""
import itertools, json, random, sys
from collections import Counter

import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from canopy_features.launcher.app_search_ranking import rank_applications
from canopy_features.launcher.app_search_casefold import rank_matches, fold

# ---------- transliterations ----------
def cpp_rank(query, names, limit=64):
    # validCandidates: reject whole call on any empty/>256/control; >4096 -> reject
    if len(names) > 4096:
        return None
    def readable(t):
        return all(ord(c) >= 0x20 and ord(c) != 0x7f for c in t)
    for n in names:
        if not n or len(n) > 256 or not readable(n):
            return None
    if not query or len(query) > 128 or not readable(query):
        return None
    t = query.strip()
    if not t:
        return None
    key = fold(t)
    if not key or len(key) > 512:
        return None
    scored = []
    for i, n in enumerate(names):
        f = fold(n)
        s = 3 if f == key else 2 if f.startswith(key) else 1 if key in f else 0
        if s > 0:
            scored.append((s, i, n))
    scored.sort(key=lambda x: -x[0])  # python sort stable == std::stable_sort
    return [n for _, _, n in scored[:limit]]

def qml_rank(query, names):
    if len(query) > 128 or any(ord(c) < 0x20 or ord(c) == 0x7f for c in query):
        return []
    key = query.strip().lower()
    if not key:
        return list(names)
    buckets = [[], [], []]
    for n in names:
        if not n or len(n) > 256:
            if isinstance(n, str) and n == "":
                continue
            if isinstance(n, str) and len(n) > 256:
                continue
        f = n.lower()
        s = 3 if f == key else 2 if f.startswith(key) else 1 if key in f else 0
        if s > 0:
            buckets[3 - s].append(n)
    return buckets[0] + buckets[1] + buckets[2]

def pyA_rank(query, names):
    try:
        return [m.name for m in rank_applications(query, list(names))]
    except Exception:
        return None

def pyB_rank(query, names):
    try:
        return [m.name for m in rank_matches(query, list(names))]
    except Exception:
        return None

def order_key(names_want, got):
    return tuple(names_want[:len(got)]) == tuple(got) if got is not None else None

# ---------- generated corpora ----------
WORDS = ["Firefox", "Fire", "firefox", "FireFox", "Transport", "Terminal",
         "Term", "Terminal Emulator", "File", "Files", "Profile", "Prefile",
         "Mail", "Gmail", "Calendar", "Camera", "Photos", "Photo",
         "Settings", "System Settings", "Startup Disk Creator", "Browser",
         "XBrowser", "Browsers", "Music", "Muse", "Musical", "Code",
         "Codec", "Encore", "Core", "Score"]
QUERIES = ["fire", "file", "term", "mail", "photo", "set", "browser", "mus",
           "co", "e", "fi", "ffs", "fie", "ter", "cal", "xyz", "a", "tt"]
FIXED_SETS = [
    list(WORDS),
    ["Terminal Emulator", "Term", "Terminal"],
    ["xFirefox", "Firefox", "Fire"],
    ["Profile", "File", "Files"],
    ["Aab", "Ab", "Aaaaab"],
    ["Gmail", "Mail", "Mailbox"],
    ["Muse", "Musical", "Music"],
    ["Codec", "Encore", "Code", "Core"],
    ["ZZTop", "Top", "Stop"],
]

def gen_random_sets(n=60, seed=20261211):
    rng = random.Random(seed)
    out = []
    pool = WORDS + ["Straße", "STRASSE", "strasse", "ﬀile", "ﬁle", "Köln",
                    "Übel", "ﬀ", "A"*40, "Terminal-" + "x"*30]
    for _ in range(n):
        k = rng.randint(3, 14)
        out.append([rng.choice(pool) for _ in range(k)])
    return out

def main():
    sets = FIXED_SETS + gen_random_sets()
    impls = {"PY-A(fuzzy)": pyA_rank, "PY-B(casefold)": pyB_rank,
             "CPP": cpp_rank, "QML": qml_rank}
    total = 0
    pair_counts = {}
    pair_examples = {}
    membership_counts = Counter()
    order_disagree = Counter()
    top1_counter = Counter()
    for names in sets:
        for q in QUERIES:
            total += 1
            res = {k: f(q, names) for k, f in impls.items()}
            keys = list(res)
            for a, b in itertools.combinations(keys, 2):
                ra, rb = res[a], res[b]
                if ra is None or rb is None:
                    pair_counts[(a, b)] = pair_counts.get((a, b), 0) + 1
                    continue
                if sorted(ra) != sorted(rb):
                    membership_counts[(a, b)] += 1
                    pair_examples.setdefault(("MEMBER", a, b),
                        (q, names, ra, rb))
                elif ra != rb:
                    order_disagree[(a, b)] += 1
                    pair_examples.setdefault(("ORDER", a, b),
                        (q, names, ra, rb))
                    if ra and rb and ra[0] != rb[0]:
                        top1_counter[(a, b)] += 1
                        pair_examples.setdefault(("TOP1", a, b),
                            (q, names, ra, rb))
    print(f"sets={len(sets)} queries={len(QUERIES)} total_cases={total}")
    print("\n-- MEMBERSHIP divergence (same set+query, different result sets) --")
    for k, v in sorted(membership_counts.items(), key=lambda x: -x[1]):
        print(f"{k[0]} vs {k[1]}: {v}/{total} ({100*v/total:.1f}%)")
    print("\n-- ORDER divergence (same members, different order) --")
    for k, v in sorted(order_disagree.items(), key=lambda x: -x[1]):
        print(f"{k[0]} vs {k[1]}: {v}/{total} ({100*v/total:.1f}%)")
    print("\n-- TOP1 divergence (Enter would launch different app; ordered pairs) --")
    seen = set()
    for (a, b), v in sorted(top1_counter.items(), key=lambda x: -x[1]):
        print(f"{a} top1 != {b} top1: {v} cases")
        seen.add((a, b)); seen.add((b, a))
    print("\n-- None/error cases (CPP reject / PY exception) pair counts --")
    for k, v in sorted(pair_counts.items(), key=lambda x: -x[1]):
        print(k, v)
    print("\n-- EXAMPLES --")
    for kind in ("MEMBER", "ORDER", "TOP1"):
        for (k2, a, b), (q, names, ra, rb) in pair_examples.items():
            if k2 == kind:
                print(f"\n[{kind}] {a} vs {b} query={q!r}")
                print(f"  set={names}")
                print(f"  {a}={ra}")
                print(f"  {b}={rb}")
    # CPP vs QML pure-order claim check: same members when no fuzzy, ASCII?
    cpp_qml_order = order_disagree.get(("CPP", "QML"), 0)
    cpp_qml_member = membership_counts.get(("CPP", "QML"), 0)
    print(f"\nCPP-vs-QML: member={cpp_qml_member} order={cpp_qml_order}")

if __name__ == "__main__":
    main()
