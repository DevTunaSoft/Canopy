"""One table, every mirror: the launch allowlist may not drift.

``prototype/classic/SystemAppLauncher.cpp`` is the authority. Eight places
repeat part of its content, and four of them had already gone stale: Elisa
(``#1163``) and the Thunderbird snap id (``#1110``) reached the C++ table and
no Python mirror, so a window the dock had just launched could not be
attributed back to its tile.

Every assertion here is a source contract, not runtime evidence. The table is
parsed from the C++ *by this module's own regexes*, deliberately independent of
``canopy_features.system.launch_allowlist``: a shared parser would agree with a
bug in itself, so the test carries a second opinion and the two are compared.

Both directions are checked, because a stale extra id is the same bug wearing
the other coat: every ``(label, id)`` in the C++ must appear in every mirror,
and no mirror may carry a label or id the C++ does not name.

Named gaps (not asserted, because the answer cannot be derived here):

* ``x11_client_list`` keys on ``WM_CLASS`` and executable basenames, which are
  facts about packaging, not about a desktop id. Its derived tokens cover the
  reverse-DNS stem and the trailing component; nine distro names
  (``navigator``, ``firefox-esr`` ...) are carried as an explicit alias table
  in that module. The aliases cannot be parity-checked against the C++ and are
  listed there with the measurement each one came from.
* Whether Elisa reports ``WM_CLASS`` as ``elisa\\0elisa`` (class half
  ``elisa``) or the joined ``elisa.elisa`` the click round printed: MEASURED
  on the guest as instance ``elisa``, class ``elisa`` -> normalises to
  ``elisa``. The joined ``elisa.elisa`` is *not* what the normaliser accepts
  (feed it the joined string and it returns ``None``); the compiled
  ``kClassTokens`` table is held to the derived tokens by
  ``tests/test_c100_window_token_table_parity.py``.
"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
LAUNCHER_SOURCE = CLASSIC / "SystemAppLauncher.cpp"
SUFFIX = ".desktop"

# A label entry opens with the label literal and its list; the block ends at
# the inner list's closing brace. Comments are stripped first so an id quoted
# in a comment can never be mistaken for a candidate.
_LABEL_BLOCK = re.compile(
    r'\{\s*QStringLiteral\("([A-Za-z]+)"\),\s*\{(.*?)\}\}', re.S)
_ID_LITERAL = re.compile(r'QStringLiteral\("([^"]+\.desktop)"\)')
_LINE_COMMENT = re.compile(r"//[^\n]*")
_ANY_ID_LITERAL = re.compile(r'QStringLiteral\("([^"]+\.desktop)"\)')


def strip_comments(source: str) -> str:
    return _LINE_COMMENT.sub("", source)


def parsed_table(source: str = None) -> dict:
    """``{label: (desktop id, ...)}`` in source order, parsed independently."""
    text = strip_comments(
        LAUNCHER_SOURCE.read_text(encoding="utf-8") if source is None else source)
    table = {}
    for label, block in _LABEL_BLOCK.findall(text):
        ids = _ID_LITERAL.findall(block)
        if ids:
            table[label] = tuple(ids)
    return table


TABLE = parsed_table()


def stem(desktop_id: str) -> str:
    return desktop_id[: -len(SUFFIX)].lower()


def class_tokens(desktop_id: str) -> tuple:
    """WM_CLASS candidates a desktop id implies: full stem, then tail, snap parts."""
    base = stem(desktop_id)
    tokens = [base]
    tail = base.rsplit(".", 1)[-1]
    if tail != base:
        tokens.append(tail)
    if "_" in base:
        tokens.extend(part for part in base.split("_") if part)
    return tuple(dict.fromkeys(tokens))


def executable_tokens(desktop_id: str) -> tuple:
    """Executable basenames a desktop id implies: last component, snap parts."""
    tail = stem(desktop_id).rsplit(".", 1)[-1]
    tokens = [tail]
    if "_" in tail:
        tokens.extend(part for part in tail.split("_") if part)
    return tuple(dict.fromkeys(tokens))


def labels_for_id(desktop_id: str) -> tuple:
    return tuple(label for label, ids in TABLE.items() if desktop_id in ids)


AMBIGUOUS = frozenset(
    desktop_id for ids in TABLE.values() for desktop_id in ids
    if len(labels_for_id(desktop_id)) > 1)

ALL_IDS = tuple(dict.fromkeys(i for ids in TABLE.values() for i in ids))


class TableParseTests(unittest.TestCase):
    """The test's own parse must be complete before it can judge anything."""

    def test_every_literal_in_the_table_is_inside_a_label_block(self):
        # A reformat that defeats _LABEL_BLOCK would make every mirror check
        # below vacuous: this compares the parser's own count with a count
        # taken from the whole file.
        text = strip_comments(LAUNCHER_SOURCE.read_text(encoding="utf-8"))
        whole_file = len(_ANY_ID_LITERAL.findall(text))
        parsed = sum(len(ids) for ids in TABLE.values())
        self.assertGreater(parsed, 0, "the table did not parse at all")
        self.assertEqual(parsed, whole_file,
                         "the label-block parser lost ids the file carries")

    def test_the_table_names_eight_dock_labels(self):
        # The owner's dock contract, quoted by every mirror's docstring.
        self.assertEqual(len(TABLE), 8, sorted(TABLE))
        self.assertNotIn("Trash", TABLE)

    def test_no_label_is_empty_and_no_row_repeats_an_id(self):
        for label, ids in TABLE.items():
            with self.subTest(label=label):
                self.assertTrue(ids, "a label with no candidate can never launch")
                self.assertEqual(len(ids), len(set(ids)), "duplicate id in a row")
                for desktop_id in ids:
                    self.assertTrue(desktop_id.endswith(SUFFIX))
                    self.assertNotIn("/", desktop_id)


class OwnerTileParityTests(unittest.TestCase):
    """``active_window_mapping`` is the attribution path: id -> tile."""

    def setUp(self):
        from canopy_features.dock import active_window_mapping as module
        self.module = module
        self.entries = dict(module.DEFAULT_OWNER_TILES)

    def test_every_unambiguous_id_resolves_to_its_label(self):
        for desktop_id in ALL_IDS:
            if desktop_id in AMBIGUOUS:
                continue
            with self.subTest(desktop_id=desktop_id):
                self.assertEqual(self.entries.get(desktop_id), labels_for_id(desktop_id)[0])

    def test_an_ambiguous_id_is_absent_and_fails_closed(self):
        for desktop_id in sorted(AMBIGUOUS):
            with self.subTest(desktop_id=desktop_id):
                self.assertNotIn(desktop_id, self.entries)
                self.assertIsNone(self.module.DEFAULT_ALLOWLIST.tile_for(desktop_id))

    def test_the_mirror_carries_nothing_the_table_does_not(self):
        self.assertEqual(set(self.entries), set(ALL_IDS) - AMBIGUOUS)

    def test_the_mirror_targets_the_same_labels(self):
        self.assertEqual({tile for _, tile in self.module.DEFAULT_OWNER_TILES},
                         set(TABLE))

    def test_elisa_reaches_music_through_the_attribution_path(self):
        # The live defect: the dock launched Elisa and the mirror had never
        # heard of it, so the window could not be attributed to Music.
        for desktop_id in ("org.kde.elisa.desktop", "elisa.desktop"):
            with self.subTest(desktop_id=desktop_id):
                state, result = self.module.apply_focus(
                    self.module.FocusState(),
                    self.module.FocusEvent(7, desktop_id, 1))
                self.assertEqual(result.status, self.module.MAPPED)
                self.assertEqual(state.tile, "Music")


class LabelMirrorParityTests(unittest.TestCase):
    def test_click_intents_names_exactly_the_table_labels(self):
        from canopy_features.dock import click_intents as module
        self.assertEqual(set(module.APPROVED_DOCK_NAMES), set(TABLE))

    def test_settings_candidates_are_the_settings_row(self):
        from canopy_features.system import app_launcher as module
        self.assertEqual(tuple(module.SETTINGS_CANDIDATES), TABLE["Settings"])

    def test_terminal_ids_are_the_terminal_row(self):
        from canopy_features.apps import terminal_intent as module
        self.assertEqual(tuple(module.TERMINAL_DESKTOP_IDS), TABLE["Terminal"])


class X11AttributionParityTests(unittest.TestCase):
    """``x11_client_list`` keys on WM_CLASS and executable, not on desktop ids."""

    def setUp(self):
        from canopy_features.windows import x11_client_list as module
        self.module = module

    def test_the_indexed_apps_are_the_table_labels(self):
        self.assertEqual(set(self.module.APP_CLASSES), set(TABLE))
        self.assertEqual(set(self.module.APP_EXECUTABLES), set(TABLE))
        self.assertEqual(set(self.module.APPROVED_APPS), set(TABLE))

    def test_every_id_stem_attributes_to_its_label(self):
        # The full reverse-DNS stem is the token such a window reports, and
        # every id must have one that reaches its own tile -- except an
        # ambiguous id, which must reach none.
        for desktop_id in ALL_IDS:
            expected = "" if desktop_id in AMBIGUOUS else labels_for_id(desktop_id)[0]
            with self.subTest(desktop_id=desktop_id):
                self.assertEqual(self.module.app_for_class(stem(desktop_id)), expected)

    def test_every_executable_row_attributes_at_least_one_token(self):
        for label, tokens in self.module.APP_EXECUTABLES.items():
            with self.subTest(label=label):
                self.assertTrue(tokens, "a row with no token can never attribute")
                self.assertIn(label, {self.module.app_for_executable(t) for t in tokens},
                              "no executable token for %r resolves to it" % (label,))

    def test_no_row_claims_a_token_another_tile_owns(self):
        # The other direction: a token must resolve to the tile whose row
        # carries it, or fail closed. A cross-claim is a silently wrong tile.
        for table in (self.module.APP_CLASSES, self.module.APP_EXECUTABLES):
            for label, tokens in table.items():
                for token in tokens:
                    with self.subTest(label=label, token=token):
                        resolver = (self.module.app_for_class if table is self.module.APP_CLASSES
                                    else self.module.app_for_executable)
                        self.assertIn(resolver(token), (label, ""))

    def test_elisa_classes_and_executable_are_attributable(self):
        self.assertEqual(self.module.app_for_class("elisa"), "Music")
        self.assertEqual(self.module.app_for_class("org.kde.elisa"), "Music")
        self.assertEqual(self.module.app_for_executable("elisa"), "Music")
        self.assertEqual(self.module.app_for_executable("/usr/bin/elisa"), "Music")

    def test_gwenview_and_konsole_are_attributable(self):
        self.assertEqual(self.module.app_for_class("org.kde.gwenview"), "Photos")
        self.assertEqual(self.module.app_for_executable("gwenview"), "Photos")
        self.assertEqual(self.module.app_for_executable("konsole"), "Terminal")

    def test_a_packaging_alias_is_anchored_to_a_table_id(self):
        # The named gap: aliases are the only tokens no derivation can reach,
        # so each one must at least belong to an id the table really carries.
        stray = set(self.module.PACKAGING_ALIASES) - set(ALL_IDS)
        self.assertEqual(stray, set(),
                         "aliases anchored to ids the table does not name: %r"
                         % (sorted(stray),))

    def test_no_packaging_alias_is_already_derivable(self):
        # An alias that IS derivable is a stale duplicate of the table.
        derived = {token for ids in TABLE.values() for desktop_id in ids
                   for token in class_tokens(desktop_id) + executable_tokens(desktop_id)}
        overlapping = derived & set(self.module.packaging_alias_tokens())
        self.assertEqual(overlapping, frozenset(),
                         "these aliases are derivable and must be dropped: %r"
                         % (sorted(overlapping),))


class SampleGateParityTests(unittest.TestCase):
    """The synthetic fake-GIO gate samples one id per row; keep it the first."""

    def test_the_gate_samples_the_first_id_of_each_row(self):
        from tools.qa import fake_gio_evidence_gate as gate
        for label, desktop_id in gate._MAPPING_CALLS.items():
            with self.subTest(label=label):
                self.assertIn(label, TABLE)
                self.assertEqual(desktop_id, TABLE[label][0])


class NoRestatedIdsTests(unittest.TestCase):
    """The structural proof: a mirror may not carry an id in its own bytes.

    One exception is allowed and named: the packaging alias table anchors an
    alias to the id it belongs to, so the id appears as a *key* there. That is
    checked from the table side by
    ``X11AttributionParityTests.test_a_packaging_alias_is_anchored_to_a_table_id``
    -- a stray key fails there -- so the exception cannot hide a stale copy.
    """

    MIRRORS = (
        "canopy_features/dock/active_window_mapping.py",
        "canopy_features/dock/click_intents.py",
        "canopy_features/system/app_launcher.py",
        "canopy_features/apps/terminal_intent.py",
        "canopy_features/windows/x11_client_list.py",
    )

    def test_no_mirror_contains_a_desktop_id_string_literal(self):
        table_ids = set(ALL_IDS)
        for relative in self.MIRRORS:
            path = ROOT / relative
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docstrings = set()
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                     ast.AsyncFunctionDef)) and node.body:
                    first = node.body[0]
                    if isinstance(first, ast.Expr) and isinstance(
                            first.value, ast.Constant):
                        docstrings.add(id(first.value))
            literals = {
                node.value for node in ast.walk(tree)
                if isinstance(node, ast.Constant) and isinstance(node.value, str)
                and id(node) not in docstrings and node.value.endswith(SUFFIX)
            }
            # An id may appear only as a packaging-alias anchor.
            anchored = set()
            if "x11_client_list" in relative:
                from canopy_features.windows import x11_client_list as x11
                anchored = set(x11.PACKAGING_ALIASES)
            with self.subTest(module=relative):
                self.assertEqual(
                    (literals & table_ids) - anchored, set(),
                    "%s restates ids instead of deriving them: %r"
                    % (relative, sorted((literals & table_ids) - anchored)))


class DerivationSourceTests(unittest.TestCase):
    """The production parser must read the same bytes this test read."""

    def test_the_shared_parser_agrees_with_this_test(self):
        from canopy_features.system import launch_allowlist as shared
        self.assertEqual(dict(shared.TABLE), TABLE)

    def test_the_shared_parser_reports_the_ambiguity_it_excludes(self):
        from canopy_features.system import launch_allowlist as shared
        self.assertEqual(frozenset(shared.AMBIGUOUS_IDS), AMBIGUOUS)

    def test_an_unparseable_source_fails_closed(self):
        from canopy_features.system import launch_allowlist as shared
        with self.assertRaises(shared.AllowlistError):
            shared.parse_table("int main() { return 0; }")

    def test_a_missing_source_fails_closed(self):
        from canopy_features.system import launch_allowlist as shared
        with self.assertRaises(shared.AllowlistError):
            shared.load_table(ROOT / "prototype" / "classic" / "absent.cpp")


if __name__ == "__main__":
    unittest.main()
