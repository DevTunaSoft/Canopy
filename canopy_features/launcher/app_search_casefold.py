"""Bounded, Unicode-aware application-name matching primitive.

Pure standard-library matching for the Classic launcher. It does not load Qt,
launch processes, poll, open sockets, keep caches or hold state between calls.
A caller supplies a bounded candidate list and receives a bounded, deterministic
ranking. This module alone is not a working desktop; wiring it into the
compiled Qt application is a separate integration task.
"""
from dataclasses import dataclass
import unicodedata

MAX_QUERY_CHARS = 128
MAX_NAME_CHARS = 256
# NFKC can expand one code point into a compatibility sequence, so the
# normalized form needs its own bound beyond the 3x maximum of casefold.
MAX_NORMALIZED_QUERY_CHARS = 512
MAX_NORMALIZED_NAME_CHARS = 1024
MAX_CANDIDATES = 4096
MAX_RESULTS = 64

EXACT = 3
PREFIX = 2
SUBSTRING = 1
ANY = 0


class AppSearchError(ValueError):
    """Invalid, malformed or oversized application search input."""


@dataclass(frozen=True)
class Match:
    """One ranked candidate. Keeps the caller's original name and index."""

    name: str
    score: int
    index: int


# Python's str.casefold() is Unicode *full* folding: it folds one code point
# into a sequence, so 'ß' becomes 'ss' and 'ﬅ' becomes 'st'. Qt's
# QString::toCaseFolded() is Unicode *simple* (1:1) folding, and the compiled
# shell is the shipping behaviour: the C++ LauncherModel.h and the QML
# LauncherOverlay.qml both fold with Qt, so a query of 'strasse' finds nothing
# named 'Straße' there. A Python superset is not a second opinion, it is a
# different product -- the same query returning different rows depending on
# which path runs.
#
# So this module performs Qt's fold, not Python's. The two rules agree on every
# code point Python's Unicode tables and Qt 6.12 share except three, where Qt
# uses the simple mapping and the full fold is still a sequence; those are
# pinned by measurement in _SIMPLE_FOLD and cross-checked against the real
# toolchain by tests/test_c100_launcher_casefold_qt_parity.py.
_SIMPLE_FOLD = {
    0x1FD3: "\u0390",   # GREEK SMALL LETTER IOTA WITH DIALYTIKA AND OXIA
    0x1FE3: "\u03B0",   # GREEK SMALL LETTER UPSILON WITH DIALYTIKA AND OXIA
    0xFB05: "\uFB06",   # LATIN SMALL LIGATURE LONG S T
}


def _fold_char(char):
    """One code point, folded the way Qt folds it: at most one character."""
    folded = char.casefold()
    if len(folded) == 1:
        return folded
    overridden = _SIMPLE_FOLD.get(ord(char))
    if overridden is not None:
        return overridden
    # A 1:1 simple mapping that is not the full fold is the lowercase form for
    # every remaining code point (U+1E9E -> ß, U+0149 -> ŉ, ...). Where even
    # that expands (U+0130 İ), the code point has no simple fold and stays.
    lowered = char.lower()
    return lowered if len(lowered) == 1 else char


def fold(text):
    """Return the 1:1 caseless form Qt's QString::toCaseFolded() returns.

    This is the single folding rule the Python matcher, the C++ LauncherModel
    and the QML overlay share. ASCII is unchanged by it, and a string whose
    full fold is the same length folds in one C call -- casefold never
    contracts, so equal length proves every code point mapped 1:1.
    """
    if text.isascii():
        return text.lower()
    folded = text.casefold()
    if len(folded) == len(text):
        return folded
    return "".join(_fold_char(char) for char in text)


def _normalize(text, max_chars, max_normalized, label):
    if type(text) is not str:
        raise AppSearchError(label + " must be a string")
    if len(text) > max_chars:
        raise AppSearchError(label + " exceeds " + str(max_chars) + " characters")
    try:
        text.encode("utf-8", "strict")
    except UnicodeError as exc:
        raise AppSearchError(label + " is not valid Unicode") from exc
    if text.isascii():
        # ASCII folding and NFKC are identity, so one pass is already
        # exact and keeps the bounded-allocation path for blank queries.
        key = unicodedata.normalize("NFKC", fold(text)).strip()
    else:
        # Compatibility decomposition can create a cased character after the
        # fold has already run (U+1D2C -> 'A'), leaving an uppercase key that
        # is not idempotent. Fold the NFKC form instead.
        key = unicodedata.normalize(
            "NFKC", fold(unicodedata.normalize("NFKC", text))).strip()
    if len(key) > max_normalized:
        raise AppSearchError("normalized " + label + " exceeds bound")
    return key


def _validate_any_name(name):
    """Validate a name for score ANY without allocating a normalized key.

    An empty search key gives every candidate the same score, so its caseless
    form is never compared. All type, UTF-8 and size checks still apply. For
    ASCII input, casefold cannot expand a code point, NFKC is the identity and
    strip only removes characters, so the original length bound already proves
    the normalized bound. Non-ASCII input keeps the full normalization path.
    """
    if type(name) is not str:
        raise AppSearchError("name must be a string")
    if len(name) > MAX_NAME_CHARS:
        raise AppSearchError("name exceeds " + str(MAX_NAME_CHARS) + " characters")
    try:
        name.encode("utf-8", "strict")
    except UnicodeError as exc:
        raise AppSearchError("name is not valid Unicode") from exc
    if name.isascii():
        return
    _normalize(name, MAX_NAME_CHARS, MAX_NORMALIZED_NAME_CHARS, "name")


def normalize_for_search(query):
    """Return the bounded caseless key for a launcher search query."""
    return _normalize(query, MAX_QUERY_CHARS, MAX_NORMALIZED_QUERY_CHARS, "query")


def normalize_name(name):
    """Return the bounded caseless key for one application name."""
    return _normalize(name, MAX_NAME_CHARS, MAX_NORMALIZED_NAME_CHARS, "name")


def matches(query, name):
    """Return True if the query occurs in the name after bounded normalization."""
    return normalize_for_search(query) in normalize_name(name)


def rank_matches(query, names, *, limit=MAX_RESULTS):
    """Rank bounded candidates as exact, prefix, substring, then input order.

    An empty query returns every candidate at score ANY, in input order.
    """
    if type(limit) is not int or isinstance(limit, bool) or not 1 <= limit <= MAX_RESULTS:
        raise AppSearchError("invalid result limit")
    if type(names) not in (tuple, list):
        raise AppSearchError("candidates must be a list or tuple")
    if len(names) > MAX_CANDIDATES:
        raise AppSearchError("candidate count exceeds bound")

    key = normalize_for_search(query)
    ranked = []
    for index, name in enumerate(names):
        if not key:
            _validate_any_name(name)
            # Every remaining name is still validated, but only the bounded
            # result is materialized. Input order already equals final order
            # because all scores are ANY and indices ascend.
            if len(ranked) < limit:
                ranked.append(Match(name=name, score=ANY, index=index))
            continue
        name_key = normalize_name(name)
        if name_key == key:
            score = EXACT
        elif name_key.startswith(key):
            score = PREFIX
        elif key in name_key:
            score = SUBSTRING
        else:
            continue
        ranked.append(Match(name=name, score=score, index=index))
    if key:
        ranked.sort(key=lambda match: (-match.score, match.index))
        return tuple(ranked[:limit])
    return tuple(ranked)
