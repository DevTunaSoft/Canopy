"""The Rust launch table and the C++ launch table must be one table.

``SystemAppLauncher.cpp`` is still the shipped table for a default build;
``rust/canopy-launch`` is the table a ``CANOPY_RUST_LAUNCH=ON`` build reads.
Until the C++ literal is deleted both files exist, so the window for drift is
open every time a distro id is added to one of them. This module closes it:

* every C++ row exists in Rust, with the same ids in the same launch order;
* every Rust row exists in C++, with the same ids in the same launch order;
* no label appears in one file only.

Order is part of the contract, not formatting: the launcher starts the first
resolvable id and never falls through, so a reordered row is a different
program. The parse is this module's own regexes, not a mirror module's, so a
bug in a shared parser cannot vouch for itself.

Source contract only. The behavioural half - the shipped launcher answering
from Rust with the option ON and from the literal with it OFF - is
``prototype/classic/tests/RustLaunchTableProbe.cpp``, and the Rust crate holds
its own parity test in ``rust/canopy-launch/tests/parity.rs``.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
LAUNCHER_SOURCE = CLASSIC / "SystemAppLauncher.cpp"
RUST_ALLOWLIST = ROOT / "rust" / "canopy-launch" / "src" / "allowlist.rs"
CAPI_LIB = ROOT / "rust" / "canopy-launch-capi" / "src" / "lib.rs"

# The C++ entry shape, as tests/test_c100_window_token_table_parity.py reads it.
_CPP_LABEL_BLOCK = re.compile(
    r'\{\s*QStringLiteral\("([A-Za-z]+)"\),\s*\{(.*?)\}', re.S)
_CPP_ID_LITERAL = re.compile(r'QStringLiteral\("([^"]+\.desktop)"\)')
# The Rust entry shape: ("Browser", &["firefox.desktop", ...]).
_RUST_ENTRY = re.compile(r'\(\s*"([A-Za-z]+)"\s*,\s*&\[(.*?)\]\s*,?\s*\)', re.S)
_RUST_ID_LITERAL = re.compile(r'"([^"]+\.desktop)"')
# Comments quote ids as examples; a scanner that read them would invent rows.
_LINE_COMMENT = re.compile(r"//[^\n]*")

# The buffer SystemAppLauncher.cpp gives canopy_launch_candidates().
_CPP_TABLE_BUFFER = re.compile(r"char table\[(\d+)\];")


def _strip_comments(text: str) -> str:
    return _LINE_COMMENT.sub("", text)


def cpp_table(text: str = None) -> dict:
    """``{label: (id, ...)}`` from the C++ literal, in source order."""
    source = _strip_comments(
        LAUNCHER_SOURCE.read_text(encoding="utf-8") if text is None else text)
    return {label: tuple(_CPP_ID_LITERAL.findall(block))
            for label, block in _CPP_LABEL_BLOCK.findall(source)}


def _rust_table_body(text: str) -> str:
    """The bracketed body of ``CANDIDATE_IDS``; fails loudly if it is absent."""
    start = text.index("CANDIDATE_IDS")
    # Skip the type annotation (`: [(&str, &[&str]); 8]`) to the value's `= [`.
    opening = text.index("[", text.index("=", start))
    depth = 0
    for index in range(opening, len(text)):
        char = text[index]
        if char in "[(":
            depth += 1
        elif char in "])":
            depth -= 1
            if depth == 0:
                return text[opening : index + 1]
    raise AssertionError("CANDIDATE_IDS has no balanced closing bracket")


def rust_table(text: str = None) -> dict:
    """``{label: (id, ...)}`` from ``allowlist.rs``, in source order."""
    source = _strip_comments(
        RUST_ALLOWLIST.read_text(encoding="utf-8") if text is None else text)
    body = _rust_table_body(source)
    return {label: tuple(_RUST_ID_LITERAL.findall(block))
            for label, block in _RUST_ENTRY.findall(body)}


CPP = cpp_table()
RUST = rust_table()


class ParserSelfCheckTests(unittest.TestCase):
    """The parse must be complete before it can judge a difference."""

    def test_both_parsers_see_every_literal_in_their_file(self):
        for path, literal, parsed in (
                (LAUNCHER_SOURCE, _CPP_ID_LITERAL, CPP),
                (RUST_ALLOWLIST, _RUST_ID_LITERAL, RUST)):
            with self.subTest(source=path.name):
                text = _strip_comments(path.read_text(encoding="utf-8"))
                self.assertGreater(sum(len(ids) for ids in parsed.values()), 0)
                self.assertEqual(sum(len(ids) for ids in parsed.values()),
                                 len(literal.findall(text)),
                                 "%s carries an id no row parser placed" % path.name)

    def test_eight_labels_and_no_trash(self):
        for name, table in (("SystemAppLauncher.cpp", CPP), ("allowlist.rs", RUST)):
            with self.subTest(source=name):
                self.assertEqual(len(table), 8, sorted(table))
                self.assertNotIn("Trash", table)

    def test_no_row_is_empty_or_repeats_an_id(self):
        for name, table in (("SystemAppLauncher.cpp", CPP), ("allowlist.rs", RUST)):
            for label, ids in table.items():
                with self.subTest(source=name, label=label):
                    self.assertTrue(ids)
                    self.assertEqual(len(ids), len(set(ids)))


class BothDirectionsTests(unittest.TestCase):
    def test_every_cpp_row_is_in_rust(self):
        missing_labels = sorted(set(CPP) - set(RUST))
        self.assertEqual(missing_labels, [],
                         "labels the C++ names and Rust does not: %r" % missing_labels)
        for label, cpp_ids in CPP.items():
            with self.subTest(label=label):
                self.assertIn(label, RUST)
                rust_ids = RUST[label]
                missing = [i for i in cpp_ids if i not in rust_ids]
                self.assertEqual(missing, [],
                                 "ids the C++ names for %s and Rust does not: %s"
                                 % (label, missing))
                self.assertEqual(rust_ids, cpp_ids,
                                 "the %s row differs in order or length" % label)

    def test_every_rust_row_is_in_cpp(self):
        extra_labels = sorted(set(RUST) - set(CPP))
        self.assertEqual(extra_labels, [],
                         "labels Rust names and the C++ does not: %r" % extra_labels)
        for label, rust_ids in RUST.items():
            with self.subTest(label=label):
                self.assertIn(label, CPP)
                cpp_ids = CPP[label]
                extra = [i for i in rust_ids if i not in cpp_ids]
                self.assertEqual(extra, [],
                                 "ids Rust names for %s and the C++ does not: %s"
                                 % (label, extra))

    def test_no_label_differs(self):
        self.assertEqual(set(RUST), set(CPP))
        self.assertEqual(sorted(RUST), sorted(CPP))


class OptInWiringTests(unittest.TestCase):
    """The table is only honoured if the ON build actually asks for it."""

    def test_the_launcher_reads_the_c_face_only_under_the_option(self):
        text = LAUNCHER_SOURCE.read_text(encoding="utf-8")
        on_branch = text[text.index("#ifdef CANOPY_RUST_LAUNCH"):text.index("#else")]
        self.assertIn("canopy_launch_candidates(", on_branch)
        # And the literal is the other branch, not a fallback after a failed
        # call: a runtime fallback would hide a divergence instead of refusing.
        self.assertNotIn("canopy_launch_candidates(", text[text.index("#else"):])

    def test_the_probe_budget_covers_the_whole_table(self):
        text = LAUNCHER_SOURCE.read_text(encoding="utf-8")
        budget = int(_CPP_TABLE_BUFFER.search(text).group(1))
        widest = max(sum(len(i) + 1 for i in ids) + 1 for ids in RUST.values())
        self.assertLess(widest, budget,
                        "a row no longer fits the launcher's buffer (%d bytes)" % widest)

    def test_the_c_rate_compiles_this_exact_table_file(self):
        lib = CAPI_LIB.read_text(encoding="utf-8")
        self.assertIn('#[path = "../../canopy-launch/src/allowlist.rs"]', lib,
                      "the C face stopped compiling allowlist.rs by path")


if __name__ == "__main__":
    unittest.main()
