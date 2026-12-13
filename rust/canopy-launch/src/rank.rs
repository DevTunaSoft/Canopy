//! Launcher search ranking: the shipped QML tiers as one pure function.
//!
//! This mirrors `LauncherOverlay.qml` — `queryState`, `searchKey`,
//! `matchScore` and `filteredApps` — which is the ranking the shipped shell
//! actually runs: the overlay's grid is bound to `filteredApps` and Enter
//! launches `filteredApps[0]`, so this order is a launch decision, not a
//! display preference. `docs/launcher-ranking-divergence-20261211.md` traces
//! the four historical implementations; of those, only the QML contract is
//! reproduced here:
//!
//! * **Browse** — an empty or whitespace-only query (and not a rejected one)
//!   returns every title verbatim, in catalogue order, including titles a
//!   search would skip. The overlay slices the catalogue untouched.
//! * **Search** — titles are bucketed exact, then prefix, then substring,
//!   each bucket in catalogue order, and concatenated best tier first. There
//!   is no result cap: the C++ mirror caps at 64, the overlay does not, and
//!   the overlay is the shipped behaviour.
//! * **Per-title rejection only** — a title that is empty or longer than
//!   [`MAX_NAME_CHARS`] chars is skipped on its own; the rest of the search
//!   still answers. (The C++ `filter()` rejects the whole call for one bad
//!   title; the overlay never did.)
//! * **Rejected query** — a query longer than [`MAX_QUERY_CHARS`] chars, or
//!   containing a control char (`U+0000`–`U+001F`, `U+007F`), matches
//!   nothing. The overlay checks this before browse, so a tab-only query is
//!   rejected, not browsing.
//!
//! Deliberate exclusions, each pinned by a test below: there is no fuzzy
//! (subsequence) tier and no length/alphabetical tie-ranking — within a tier
//! the catalogue order stands, which is why `mus` over
//! `[Music, Muse, Musical]` keeps `Music` first — and there is no NFKC
//! normalisation, so the ligature in `ﬁle` never matches `file`.
//!
//! # Folding and lengths
//!
//! Titles and the trimmed query are folded with `str::to_lowercase`, which
//! is the Unicode default case conversion `String.prototype.toLowerCase()`
//! uses, including the contextual Final_Sigma rule (`ΟΣ` folds to `ος`).
//! The mapping is the standard library's; no hand-built fold table lives
//! here to drift from it. Trimming is by `char::is_whitespace`. All lengths
//! are counted in chars: JavaScript's `length` counts UTF-16 code units, so
//! a title of astral characters is measured once per character here, not
//! twice. That is the stated contract for this module, and on the probe
//! corpus (all-BMP titles) the two counts coincide.
//!
//! This is a validated shadow with no product caller yet: the host bridge
//! that would consume it (`LauncherCatalogBridge`) does not expose ranking
//! today, and the overlay still computes `filteredApps` itself. Wiring is a
//! separate change; until then this module exists so the shipped semantics
//! have one testable owner beside the QML.

/// Longest accepted query, in chars. Longer queries are rejected wholesale.
pub const MAX_QUERY_CHARS: usize = 128;

/// Longest title a search will consider, in chars. Longer titles (and empty
/// ones) are skipped individually; browse keeps them verbatim.
pub const MAX_NAME_CHARS: usize = 256;

/// One match tier, best last so the derived ordering reads worst-to-best.
///
/// The values are the overlay's `matchExact`/`matchPrefix`/
/// `matchSubstring` scores (3/2/1); the overlay's `0` ("not a match") is
/// `None` here.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Tier {
    /// The folded title merely contains the query.
    Substring,
    /// The folded title starts with the query.
    Prefix,
    /// The folded title is the query.
    Exact,
}

/// The tier `title` reaches against an already-folded query key, if any.
///
/// `folded_key` must be the trimmed query after `str::to_lowercase` — the
/// same key [`rank`] builds — because the comparison is against the folded
/// title and a mixed-case key would silently never be exact. An empty title,
/// a title over [`MAX_NAME_CHARS`] chars, or an empty key reaches no tier,
/// which is `matchScore`'s guard verbatim.
#[must_use]
pub fn match_tier(title: &str, folded_key: &str) -> Option<Tier> {
    let chars = title.chars().count();
    if chars == 0 || chars > MAX_NAME_CHARS || folded_key.is_empty() {
        return None;
    }
    let folded = title.to_lowercase();
    if folded == folded_key {
        Some(Tier::Exact)
    } else if folded.starts_with(folded_key) {
        Some(Tier::Prefix)
    } else if folded.contains(folded_key) {
        Some(Tier::Substring)
    } else {
        None
    }
}

/// Rank `titles` for `query`, mirroring the overlay's `filteredApps`.
///
/// Browse (empty or whitespace-only query) returns every title verbatim in
/// catalogue order. Search returns exact, prefix and substring matches,
/// each bucket in catalogue order, skipping empty titles and titles over
/// [`MAX_NAME_CHARS`] chars, with no cap on the number of results. A query
/// over [`MAX_QUERY_CHARS`] chars or containing a control char matches
/// nothing. The borrowed titles are the caller's own strings, reordered.
#[must_use]
pub fn rank<'a>(query: &str, titles: &[&'a str]) -> Vec<&'a str> {
    if query.chars().count() > MAX_QUERY_CHARS
        || query
            .chars()
            .any(|c| matches!(c, '\u{0}'..='\u{1f}' | '\u{7f}'))
    {
        return Vec::new();
    }
    let trimmed = query.trim_matches(char::is_whitespace);
    if trimmed.is_empty() {
        return titles.to_vec();
    }
    let key = trimmed.to_lowercase();
    let mut exact: Vec<&'a str> = Vec::new();
    let mut prefix: Vec<&'a str> = Vec::new();
    let mut substring: Vec<&'a str> = Vec::new();
    for title in titles {
        match match_tier(title, &key) {
            Some(Tier::Exact) => exact.push(title),
            Some(Tier::Prefix) => prefix.push(title),
            Some(Tier::Substring) => substring.push(title),
            None => {}
        }
    }
    exact.extend(prefix);
    exact.extend(substring);
    exact
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_query_browses_all_titles_verbatim_including_invalid_ones() {
        let long = "x".repeat(257);
        let titles: Vec<&str> = vec!["", "Fire", long.as_str()];
        assert_eq!(rank("", &titles), titles);
    }

    #[test]
    fn whitespace_only_query_browses() {
        let titles = ["", "Fire"];
        assert_eq!(rank("   ", &titles), titles);
        // An em space is whitespace for char::is_whitespace and is not a
        // control char, so the overlay browses; only the ASCII controls
        // reach the rejected state first.
        assert_eq!(rank("\u{2003}", &titles), titles);
    }

    #[test]
    fn tiers_are_exact_then_prefix_then_substring_in_catalogue_order() {
        // The overlay's motivating case: "Terminal Emulator" sits ahead of
        // "Term" in the catalogue, but the exact title must win the tier,
        // because Enter launches the first result. Prefixes keep catalogue
        // order, then substrings keep catalogue order.
        let titles = ["Terminal Emulator", "Term", "Terms", "ATerm", "Other"];
        assert_eq!(
            rank("term", &titles),
            ["Term", "Terminal Emulator", "Terms", "ATerm"]
        );
    }

    #[test]
    fn within_a_tier_catalogue_order_stands_not_length() {
        // All three are prefix matches. Python's length-ordered ranker
        // would put the shortest ("Muse") first and change what Enter
        // launches; the overlay keeps "Music" first.
        let titles = ["Music", "Muse", "Musical"];
        assert_eq!(rank("mus", &titles), titles);
    }

    #[test]
    fn query_is_trimmed_then_folded_and_titles_are_folded() {
        assert_eq!(rank("  FiRe ", &["firefox", "Other"]), ["firefox"]);
        assert_eq!(rank("FIRE", &["fire"]), ["fire"]);
    }

    #[test]
    fn fold_is_contextual_final_sigma() {
        // str::to_lowercase applies the Final_Sigma rule, as JS does:
        // word-final Σ becomes ς, medial Σ stays σ. A per-char fold table
        // mapping Σ to σ would get the first case wrong.
        assert_eq!(rank("ος", &["ΟΣ"]), ["ΟΣ"]);
        assert_eq!(rank("ΟΣ", &["ΟΣ"]), ["ΟΣ"]);
        assert_eq!(rank("ΟΣΑ", &["οσα"]), ["οσα"]);
        // The medial-sigma spelling is a different folded string and does
        // not match the word-final folded title.
        assert!(rank("οσ", &["ΟΣ"]).is_empty());
    }

    #[test]
    fn empty_title_is_skipped_in_search_but_kept_in_browse() {
        assert_eq!(rank("fire", &["", "Fire"]), ["Fire"]);
        assert_eq!(rank("", &["", "Fire"]), ["", "Fire"]);
    }

    #[test]
    fn title_over_256_chars_is_skipped_and_length_is_chars() {
        let over = "é".repeat(257);
        let at_limit = "é".repeat(256);
        assert_eq!(
            rank("é", &[over.as_str(), at_limit.as_str()]),
            [at_limit.as_str()]
        );
        // Astral characters are one char each here (JS length would count
        // two UTF-16 units); 257 of them is still over the limit.
        let over_astral = "🦀".repeat(257);
        let at_limit_astral = "🦀".repeat(256);
        assert_eq!(
            rank("🦀", &[over_astral.as_str(), at_limit_astral.as_str()]),
            [at_limit_astral.as_str()]
        );
    }

    #[test]
    fn results_are_not_capped() {
        // The C++ mirror stops at 64; the overlay shows every match. One
        // hundred prefix matches all survive, in catalogue order.
        let owned: Vec<String> = (0..100).map(|i| format!("App{i:03}")).collect();
        let titles: Vec<&str> = owned.iter().map(String::as_str).collect();
        let got = rank("app", &titles);
        assert_eq!(got.len(), 100);
        assert_eq!(got, titles);
    }

    #[test]
    fn overlong_or_control_query_matches_nothing() {
        let too_long = "a".repeat(129);
        assert!(rank(&too_long, &["aaa"]).is_empty());
        let at_limit = "a".repeat(128);
        let title = "a".repeat(128);
        assert_eq!(rank(&at_limit, &[title.as_str()]), [title.as_str()]);
        assert!(rank("fi\u{7}re", &["Fire"]).is_empty());
        // Rejection is checked before browse in the overlay, so a tab-only
        // query (a control char) is rejected rather than browsing.
        assert!(rank("\t", &["Fire"]).is_empty());
    }

    #[test]
    fn no_fuzzy_tier_and_no_nfkc() {
        // "Startup Disk Creator" contains s…e…t as a subsequence, which
        // Python's fuzzy ranker matches for "set"; the overlay's tiers do
        // not, so only the real prefix/substring matches remain.
        assert_eq!(
            rank("set", &["Startup Disk Creator", "Settings", "Sunset"]),
            ["Settings", "Sunset"]
        );
        // No NFKC: the ﬁ ligature (U+FB01) is not decomposed to "fi", so
        // only the plain title matches.
        assert_eq!(rank("file", &["\u{fb01}le", "File"]), ["File"]);
    }

    #[test]
    fn match_tier_carries_the_overlay_guards() {
        assert_eq!(match_tier("Fire", "fire"), Some(Tier::Exact));
        assert_eq!(match_tier("Firewall", "fire"), Some(Tier::Prefix));
        assert_eq!(match_tier("Hayfire", "fire"), Some(Tier::Substring));
        assert_eq!(match_tier("Other", "fire"), None);
        assert_eq!(match_tier("", "fire"), None);
        assert_eq!(match_tier("Fire", ""), None);
        let over = "x".repeat(257);
        assert_eq!(match_tier(&over, "x"), None);
        assert!(Tier::Substring < Tier::Prefix && Tier::Prefix < Tier::Exact);
    }
}
