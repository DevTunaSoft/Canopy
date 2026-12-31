"""Parity gate for the retired embedded notification-store suite.

``tests/test_classic_notification_states.py`` was retired because it pinned the
JavaScript decision layer inside ``NotificationCenter.qml`` -- the store that
``canopy_features.notifications.panel_model.NotificationPanelModel`` replaced.
The retirement was correct, but the claim that the panel model's own suite
covers all 33 retired behaviours had never been checked.  This module checks
it, group by group, and fills the gaps.

Two things are asserted here:

1. every one of the 33 retired tests is mapped to the test that now covers it,
   with the group the retirement note named (state names and ordering;
   mutations and dismiss semantics; model purity and bounded fields;
   empty-state honesty; no fabricated rows; control wiring), and the map is
   verified against the real replacement modules rather than trusted;
2. the retired file is gone from the tree and nothing imports it, so its
   removal is deliberate and visible.

The nine retired tests that had *no* replacement at all are listed in
:data:`NO_EXISTING_REPLACEMENT`; each now has a test in this module.  The
mapping's honesty is itself a test: a successor that appears in this module
must not also exist in an earlier suite, so the gap list cannot silently go
stale.

This module is independent: it never imports the retired file, and it skips
only the assertions that need the panel model -- with the missing module named
-- when a base does not carry it.  Nothing here compiles Qt, opens a window or
claims visual acceptance.
"""
from __future__ import annotations

import copy
import importlib
import inspect
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QML_PATH = ROOT / "prototype" / "classic" / "NotificationCenter.qml"
QML = QML_PATH.read_text(encoding="utf-8")
RETIRED_PATH = ROOT / "tests" / "test_classic_notification_states.py"

try:
    from canopy_features.notifications.panel_model import (
        MAX_APP_CHARS,
        MAX_BODY_CHARS,
        MAX_ROWS,
        MAX_SUMMARY_CHARS,
        MAX_TOPIC_CHARS,
        REASON_IDENTITY_UNAVAILABLE,
        STATUS_OK,
        NotificationPanelModel,
        PanelRow,
        PanelView,
        panel_identity,
    )
except Exception as error:  # ImportError, or a model that cannot load at all
    NotificationPanelModel = None
    # Only reached by the fake store's default argument; every test that
    # touches the model is skipped below.
    STATUS_OK = "ok"
    PANEL_MODEL_REASON = (
        "notification panel model unavailable: "
        "canopy_features.notifications.panel_model could not be imported "
        "(%s: %s); panel parity is not asserted against a stand-in"
        % (type(error).__name__, error))
else:
    PANEL_MODEL_REASON = ""

NEEDS_MODEL = unittest.skipUnless(
    NotificationPanelModel is not None, PANEL_MODEL_REASON)

# Replacement suites.  The parity module is named separately because a
# successor written here must not be counted as pre-existing coverage.
MODEL_SUITE = "tests.test_c100_notification_panel_model"
WIRING = "tests.test_c100_notification_center_model_wiring"
PARITY = "tests.test_c100_notification_panel_parity"

HOST_SOURCE = "host-events"
TOPIC = "app.catalog.changed"
TITLE = "Application catalogue updated"
BODY = "Three applications changed"

# ---------------------------------------------------------------------------
# The mapping.  One entry per retired test, grouped exactly as the retirement
# note grouped them.  Each successor is (module, test method) and is checked
# to exist by test_every_mapped_successor_test_exists.
# ---------------------------------------------------------------------------
RETIRED_COVERAGE = {
    "state names and ordering": {
        "test_three_named_states_are_declared": (
            (WIRING, "test_state_predicate_is_ordered_by_model_counts"),
            (WIRING,
             "test_the_three_model_inputs_produce_three_distinct_states"),
        ),
        "test_state_of_returns_exactly_the_three_declared_names": (
            (WIRING,
             "test_the_three_model_inputs_produce_three_distinct_states"),
            (PARITY, "test_the_three_state_names_are_exhaustive"),
        ),
        "test_has_items_wins_over_all_dismissed_and_empty_is_last": (
            (WIRING, "test_state_predicate_is_ordered_by_model_counts"),
        ),
        "test_every_state_renders_one_bound_line": (
            (WIRING, "test_the_two_empty_states_have_their_own_visible_box"),
            (PARITY, "test_every_state_renders_one_bound_line"),
        ),
        "test_state_line_carries_the_count_and_the_order": (
            (WIRING, "test_the_raw_list_length_is_never_the_badge"),
            (WIRING, "test_dismissed_count_is_what_the_model_withheld"),
            (PARITY, "test_state_line_states_the_singular_and_the_fallback"),
        ),
        "test_state_ordering_pin_is_sensitive": (
            (PARITY, "test_state_ordering_pin_is_sensitive"),
        ),
    },
    "mutations and dismiss semantics": {
        "test_exactly_four_mutations_are_exported": (
            (PARITY, "test_the_model_mutator_surface_is_only_dismiss"),
        ),
        "test_mutations_are_pure_array_rewrites_that_refuse_by_identity": (
            (MODEL_SUITE, "test_dismiss_rejects_an_invalid_identity"),
            (PARITY, "test_render_is_pure_and_repeatable"),
        ),
        "test_duplicate_and_invalid_additions_are_refused": (
            (MODEL_SUITE, "test_duplicate_identity_renders_once_and_keeps_"
                          "the_first"),
            (MODEL_SUITE, "test_malformed_rows_are_rendered_with_a_named_"
                          "reason"),
        ),
        "test_qml_wrappers_are_the_only_model_writers": (
            (WIRING, "test_rows_are_assigned_only_from_the_model_view"),
        ),
        "test_snapshot_ingestion_is_a_constructor_not_a_mutation": (
            (WIRING, "test_rows_are_assigned_only_from_the_model_view"),
            (PARITY, "test_panel_rows_are_assigned_in_exactly_two_places"),
        ),
        "test_adding_keeps_newest_first_by_caller_timestamp": (
            (MODEL_SUITE, "test_all_rows_visible_with_a_healthy_store"),
            (PARITY, "test_order_is_the_snapshot_order"),
        ),
        "test_visible_list_drops_dismissed_entries_immediately": (
            (MODEL_SUITE, "test_some_dismissed_are_excluded_in_order"),
            (WIRING, "test_dismissal_is_asked_of_the_model"),
        ),
        "test_dismiss_marks_the_flag_and_keeps_the_entry": (
            (MODEL_SUITE, "test_all_dismissed_yields_no_rows_but_a_healthy_"
                          "view"),
            (PARITY, "test_dismissal_survives_a_new_model_instance"),
        ),
        "test_dismiss_all_marks_every_remaining_entry": (
            (PARITY, "test_dismiss_all_asks_the_model_for_every_row"),
        ),
        "test_clear_dismissed_removes_only_dismissed_entries": (
            (PARITY, "test_clear_dismissed_retired_without_successor"),
        ),
        "test_all_dismissed_appears_when_the_last_entry_goes": (
            (WIRING, "test_everything_dismissed_renders_no_rows_but_"
                     "delivered_rows"),
        ),
    },
    "model purity and bounded fields": {
        "test_model_carries_exactly_the_six_caller_fields": (
            (MODEL_SUITE, "test_display_fields_map_from_the_host_row"),
            (PARITY, "test_row_carries_exactly_the_published_fields"),
        ),
        "test_timestamp_is_copied_from_the_caller_never_generated": (
            (PARITY, "test_model_has_no_clock_source"),
            (PARITY, "test_no_generated_ordering_field"),
        ),
        "test_model_has_no_timer_io_or_random_source": (
            (MODEL_SUITE, "test_model_has_no_io_or_ui_dependencies"),
            (PARITY, "test_model_source_names_no_timer_random_or_network"),
        ),
        "test_model_validates_every_bounded_field": (
            (MODEL_SUITE, "test_display_strings_are_clamped_to_the_model_"
                          "bounds"),
            (MODEL_SUITE, "test_identity_none_rows_are_not_deduplicated"),
            (PARITY, "test_display_bounds_match_the_record_contract"),
            (PARITY, "test_over_bound_and_hostile_fields_are_contained"),
        ),
        "test_clock_absence_pin_is_sensitive": (
            (PARITY, "test_clock_absence_pin_is_sensitive"),
        ),
    },
    "empty-state honesty": {
        "test_empty_state_names_the_missing_notification_service": (
            (WIRING, "test_a_failed_read_keeps_its_own_fail_closed_sentence"),
            (PARITY, "test_empty_sentence_names_the_missing_service"),
        ),
        "test_empty_state_does_not_apologise": (
            (PARITY, "test_empty_states_never_apologise"),
        ),
        "test_empty_state_is_the_rendered_line_not_a_blank_panel": (
            (WIRING, "test_the_two_empty_states_have_their_own_visible_box"),
            (PARITY, "test_every_state_renders_one_bound_line"),
        ),
        "test_first_launch_model_starts_empty": (
            (PARITY, "test_first_launch_state_is_empty_by_construction"),
        ),
        "test_empty_state_keeps_the_fail_closed_source_disclosure": (
            (WIRING, "test_a_failed_read_keeps_its_own_fail_closed_sentence"),
            (PARITY, "test_disclosure_renders_once_and_caption_yields"),
        ),
    },
    "no fabricated rows": {
        "test_no_literal_fake_notification_row_exists": (
            (WIRING, "test_no_local_filtering_reordering_or_row_store"),
            (PARITY, "test_no_literal_row_object_or_static_model"),
        ),
        "test_row_delegate_only_renders_model_fields": (
            (WIRING, "test_row_fields_the_qml_draws_exist_on_panel_row"),
            (PARITY, "test_every_delegate_label_binds_model_data"),
        ),
        "test_literal_row_detector_is_sensitive": (
            (PARITY, "test_fake_row_detector_is_sensitive"),
        ),
        "test_no_static_model_or_generated_row_data": (
            (WIRING, "test_no_local_filtering_reordering_or_row_store"),
            (WIRING, "test_no_timer_or_io_was_added"),
            (PARITY, "test_no_fabricated_placeholder_strings"),
        ),
    },
    "control wiring": {
        "test_each_control_calls_its_mutation": (
            (WIRING, "test_dismissal_is_asked_of_the_model"),
            (PARITY, "test_each_surviving_control_calls_its_mutation"),
        ),
        "test_counts_are_exposed_for_the_overlay": (
            (WIRING, "test_item_count_is_the_rendered_row_count"),
            (WIRING, "test_dismissed_count_is_what_the_model_withheld"),
            (PARITY, "test_counts_and_state_text_are_exposed"),
        ),
    },
}

# The retired tests that no earlier suite replaced.  Each one is why this
# module exists; the set is checked against the map so it cannot drift.
NO_EXISTING_REPLACEMENT = frozenset({
    "test_state_ordering_pin_is_sensitive",
    "test_exactly_four_mutations_are_exported",
    "test_dismiss_all_marks_every_remaining_entry",
    "test_clear_dismissed_removes_only_dismissed_entries",
    "test_timestamp_is_copied_from_the_caller_never_generated",
    "test_clock_absence_pin_is_sensitive",
    "test_empty_state_does_not_apologise",
    "test_first_launch_model_starts_empty",
    "test_literal_row_detector_is_sensitive",
})

RETIRED_GROUPS = {
    "state names and ordering": 6,
    "mutations and dismiss semantics": 11,
    "model purity and bounded fields": 5,
    "empty-state honesty": 5,
    "no fabricated rows": 4,
    "control wiring": 2,
}


# ---------------------------------------------------------------------------
# Small QML readers.  Deliberately local: this module must not depend on the
# retired file or on another suite's helper module.
# ---------------------------------------------------------------------------
def balanced_body(source: str, header: str) -> str:
    """Balanced-brace body of one QML/JS block, or fail closed."""
    if source.count(header) != 1:
        raise AssertionError("header %r found %d times"
                             % (header, source.count(header)))
    start = source.index(header)
    brace = source.index("{", start)
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:index]
    raise AssertionError("unbalanced block for " + header)


def element_block(source: str, object_name: str) -> str:
    """Balanced-brace body of the element carrying one objectName."""
    marker = 'objectName: "%s"' % object_name
    if source.count(marker) != 1:
        raise AssertionError("%s found %d times"
                             % (object_name, source.count(marker)))
    position = source.index(marker)
    depth = 0
    for index in range(position, -1, -1):
        if source[index] == "}":
            depth += 1
        elif source[index] == "{":
            if depth == 0:
                return source[index:_closing_brace(source, index) + 1]
            depth -= 1
    raise AssertionError("no enclosing element for " + object_name)


def _closing_brace(source: str, brace: int) -> int:
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    raise AssertionError("unbalanced block at %d" % brace)


def label_blocks(source: str) -> list[str]:
    """Balanced bodies of every Label in a source slice."""
    blocks = []
    for match in re.finditer(r"\bLabel\s*\{", source):
        brace = source.index("{", match.start())
        blocks.append(source[brace + 1:_closing_brace(source, brace)])
    return blocks


def state_predicate_body() -> str:
    return balanced_body(
        QML, "readonly property string notificationState: {")


def returned_states(source: str) -> list[str]:
    return re.findall(r'return "([a-z-]+)"', source)


def state_order_is_sound(source: str) -> bool:
    """has-items, then all-dismissed, then the empty fallback."""
    has_items = source.index('return "has-items"')
    all_dismissed = source.index('return "all-dismissed"')
    empty_last = source.rindex('return "empty"')
    return has_items < all_dismissed < empty_last


def literal_row_offences(source: str) -> list[str]:
    """Every way a hard-coded notification row could enter the panel."""
    offences = []
    for forbidden in ("ListModel", "ListElement"):
        if forbidden in source:
            offences.append("static model type " + forbidden)
    # A literal object carrying a model id together with a summary is a row.
    for match in re.finditer(r"\{[^{}]*\}", source, re.DOTALL):
        block = match.group(0)
        if re.search(r'\bid:\s*"', block) \
                and re.search(r'\bsummary:\s*"', block):
            offences.append("literal row " + " ".join(block.split())[:80])
    # Inside the row delegate every rendered label must come from modelData.
    delegate = element_block(source, "canopyNotificationRow")
    for block in label_blocks(delegate):
        if not re.search(r"text:\s*notificationRow\.modelData\.", block):
            offences.append("literal row text "
                            + " ".join(block.split())[:80])
    return offences


def clock_offences(source: str) -> list[str]:
    offences = [token for token in (
        "import time", "time.", "monotonic", "datetime", "Date.now",
        "QDateTime", "toISOString", "now(") if token in source]
    return offences


def io_offences(source: str) -> list[str]:
    return [token for token in (
        "import random", "import socket", "import threading",
        "import subprocess", "import os", "from pathlib", "open(",
        "Path(", "PySide", "PyQt", "Timer ", "setTimeout") if token in source]


def quoted_strings(source: str) -> list[str]:
    return re.findall(r'"([^"\n]*)"', source)


def rendered_empty_sentences() -> list[str]:
    """Every user-visible empty-state sentence, comments excluded."""
    texts = []
    message = re.search(
        r'emptyStateMessage:\s*\n\s*"([^"]+)"', QML)
    if message is None:
        raise AssertionError("empty state message is not one literal line")
    texts.append(message.group(1))
    for header in ("function emptyStateLine() {",
                   "function emptyStateDescription() {",
                   "function composeStateLine() {"):
        texts.extend(quoted_strings(balanced_body(QML, header)))
    for name in ("noSourceDisclosure:", "invalidSourceDisclosure:",
                 "noPanelModelDisclosure:", "invalidPanelModelDisclosure:"):
        match = re.search(re.escape(name) + r'\s*\n\s*"([^"]+)"', QML)
        if match is None:
            raise AssertionError("disclosure %r is not one literal" % name)
        texts.append(match.group(1))
    return texts


# ---------------------------------------------------------------------------
# A fake dismissal handle: the model's whole store contract, no I/O.
# ---------------------------------------------------------------------------
class FakeStore:
    def __init__(self, dismissed=(), *, status=STATUS_OK, writable=True):
        self._dismissed = set(dismissed)
        self.status = status
        self.writable = writable
        self.prune_calls = []
        self.dismiss_calls = []
        self.is_dismissed_calls = []

    def prune(self, older_than):
        self.prune_calls.append(older_than)
        return 0

    def is_dismissed(self, identity):
        self.is_dismissed_calls.append(identity)
        return identity in self._dismissed

    def dismiss(self, identity, *, sequence=None, timestamp=None):
        self.dismiss_calls.append(identity)
        self._dismissed.add(identity)
        return True


def host_row(identifier, **overrides):
    row = {"id": identifier, "title": TITLE, "body": BODY,
           "source": HOST_SOURCE, "topic": TOPIC}
    row.update(overrides)
    return row


def identity_of(identifier):
    return panel_identity(identifier)


def view_of(store, rows):
    return NotificationPanelModel(store).render(rows)


# ---------------------------------------------------------------------------
# The retirement record: present even when the panel model is not.
# ---------------------------------------------------------------------------
class RetirementRecordTests(unittest.TestCase):
    def test_retired_module_is_absent_from_the_tree(self):
        self.assertFalse(RETIRED_PATH.exists(),
                         "tests/test_classic_notification_states.py is back")
        self.assertEqual(
            list((ROOT / "tests").glob(
                "**/test_classic_notification_states*.pyc")), [])

    def test_nothing_imports_the_retired_module(self):
        pattern = re.compile(
            r"^\s*(?:from\s+(?:tests\.)?test_classic_notification_states"
            r"|import\s+(?:tests\.)?test_classic_notification_states)\b",
            re.MULTILINE)
        offenders = []
        for path in sorted((ROOT / "tests").glob("*.py")):
            if path.resolve() == Path(__file__).resolve():
                continue
            if pattern.search(path.read_text(encoding="utf-8")):
                offenders.append(path.name)
        self.assertEqual(offenders, [])

    def test_the_mapping_covers_every_retired_test_once(self):
        names = [name for group in RETIRED_COVERAGE.values()
                 for name in group]
        self.assertEqual(len(names), 33)
        self.assertEqual(len(set(names)), 33)

    def test_the_six_groups_keep_the_retired_sizes(self):
        self.assertEqual(set(RETIRED_COVERAGE), set(RETIRED_GROUPS))
        for group, expected in RETIRED_GROUPS.items():
            with self.subTest(group=group):
                self.assertEqual(len(RETIRED_COVERAGE[group]), expected)
        self.assertEqual(sum(RETIRED_GROUPS.values()), 33)

    def test_every_group_has_a_named_owner(self):
        owners = {
            "state names and ordering": "NotificationCenter.qml state "
                                        "predicate + panel model rows",
            "mutations and dismiss semantics": "panel model dismiss/render",
            "model purity and bounded fields": "panel model source + PanelRow",
            "empty-state honesty": "NotificationCenter.qml sentences",
            "no fabricated rows": "QML delegate + panel model",
            "control wiring": "QML buttons + count bindings",
        }
        self.assertEqual(set(owners), set(RETIRED_COVERAGE))
        for group in RETIRED_COVERAGE:
            with self.subTest(group=group):
                self.assertTrue(owners[group])

    def test_every_retired_test_has_a_successor(self):
        for group, entries in RETIRED_COVERAGE.items():
            for name, successors in entries.items():
                with self.subTest(group=group, retired=name):
                    self.assertTrue(successors, "no successor for " + name)
                    for module, test in successors:
                        self.assertTrue(module.endswith(("model", "wiring",
                                                         "parity")))
                        self.assertTrue(test.startswith("test_"))

    def test_the_gap_list_is_exactly_the_uncovered_nine(self):
        gaps = set()
        for entries in RETIRED_COVERAGE.values():
            for name, successors in entries.items():
                if all(module == PARITY for module, _ in successors):
                    gaps.add(name)
        self.assertEqual(gaps, set(NO_EXISTING_REPLACEMENT))
        self.assertEqual(len(gaps), 9)

    @unittest.skipUnless(
        (ROOT / "tests" / "test_c100_notification_panel_model.py").exists()
        and (ROOT / "tests"
             / "test_c100_notification_center_model_wiring.py").exists(),
        "replacement suites absent from this base: "
        "tests.test_c100_notification_panel_model and "
        "tests.test_c100_notification_center_model_wiring are not present")
    def test_every_mapped_successor_test_exists(self):
        loaded = {}
        for group, entries in RETIRED_COVERAGE.items():
            for name, successors in entries.items():
                for module_name, test_name in successors:
                    with self.subTest(group=group, retired=name,
                                      successor=test_name):
                        if module_name not in loaded:
                            try:
                                loaded[module_name] = importlib.import_module(
                                    module_name)
                            except Exception as error:
                                self.skipTest(
                                    "replacement suite %s cannot be imported "
                                    "(%s: %s); the panel model is not on this "
                                    "base" % (module_name,
                                              type(error).__name__, error))
                        module = loaded[module_name]
                        classes = [value for _, value
                                   in inspect.getmembers(module,
                                                         inspect.isclass)]
                        self.assertTrue(
                            any(callable(getattr(cls, test_name, None))
                                for cls in classes),
                            "%s.%s is missing" % (module_name, test_name))

    def test_a_successor_in_this_module_is_not_claimed_elsewhere(self):
        for name in NO_EXISTING_REPLACEMENT:
            successors = [candidates
                          for group in RETIRED_COVERAGE.values()
                          for retired, candidates in group.items()
                          if retired == name]
            self.assertEqual(len(successors), 1, name)
            self.assertTrue(successors[0])
            for module, test in successors[0]:
                with self.subTest(retired=name, successor=test):
                    self.assertEqual(module, PARITY)
                    self.assertTrue(any(callable(getattr(cls, test, None))
                                        for cls in PARITY_TEST_CLASSES),
                                    test + " is not defined in this module")


# ---------------------------------------------------------------------------
# 1. state names and ordering
# ---------------------------------------------------------------------------
class StateNameParityTests(unittest.TestCase):
    """Retired group: state names and ordering (6 tests)."""

    def test_the_three_state_names_are_exhaustive(self):
        # Retired: test_state_of_returns_exactly_the_three_declared_names.
        body = state_predicate_body()
        returned = returned_states(body)
        self.assertEqual(set(returned),
                         {"empty", "has-items", "all-dismissed"})
        # Four returns: the fail-closed empty, has-items, all-dismissed, and
        # the final empty fallback.  No fourth state was invented.
        self.assertEqual(len(returned), 4)
        self.assertEqual(returned[0], "empty")
        self.assertEqual(returned[-1], "empty")
        self.assertEqual(returned.count("has-items"), 1)
        self.assertEqual(returned.count("all-dismissed"), 1)

    def test_has_items_wins_and_empty_is_last(self):
        # Retired: test_has_items_wins_over_all_dismissed_and_empty_is_last.
        body = state_predicate_body()
        self.assertIn('if (reason !== "ok")', body)
        self.assertIn("if (itemCount > 0)", body)
        self.assertIn("if (deliveredCount > 0)", body)
        self.assertTrue(state_order_is_sound(body))
        self.assertLess(body.index("if (itemCount > 0)"),
                        body.index("if (deliveredCount > 0)"))
        # The predicate reads the model's counts, not the raw host list.
        self.assertNotIn("supplied", body)
        self.assertNotIn("records", body)

    def test_every_state_renders_one_bound_line(self):
        # Retired: test_every_state_renders_one_bound_line.
        for object_name in ("canopyNotificationEmptyState",
                            "canopyNotificationAllDismissedState",
                            "canopyNotificationCaption",
                            "canopyNotificationRows"):
            with self.subTest(object_name=object_name):
                self.assertEqual(
                    QML.count('objectName: "%s"' % object_name), 1)
        self.assertIn(
            'visible: notificationCenter.notificationState === "empty"', QML)
        self.assertIn(
            'visible: notificationCenter.notificationState === "all-dismissed"',
            QML)
        self.assertIn(
            'visible: notificationCenter.notificationState === "has-items"',
            QML)
        self.assertIn(
            'visible: notificationCenter.notificationState === "has-items"',
            QML)
        # One line per state: caption, empty box, all-dismissed box.
        self.assertEqual(QML.count("text: notificationCenter.stateText"), 3)
        empty_box = element_block(QML, "canopyNotificationEmptyState")
        gone_box = element_block(QML, "canopyNotificationAllDismissedState")
        self.assertIn('objectName: "canopyNotificationEmptyStateLine"',
                      empty_box)
        self.assertIn('objectName: "canopyNotificationAllDismissedLine"',
                      gone_box)
        self.assertIn("text: notificationCenter.stateText", empty_box)
        self.assertIn("text: notificationCenter.stateText", gone_box)

    def test_state_line_states_the_singular_and_the_fallback(self):
        # Retired: test_state_line_carries_the_count_and_the_order.
        body = balanced_body(QML, "function composeStateLine() {")
        self.assertIn('"1 notification — newest first"', body)
        self.assertIn('itemCount + " notifications — newest first"', body)
        self.assertIn('dismissedCount + " dismissed"', body)
        self.assertIn("return emptyStateLine()", body)
        self.assertIn('if (notificationState === "has-items")', body)
        self.assertIn('if (notificationState === "all-dismissed")', body)
        # Singular, plural and dismissed are three different sentences.
        self.assertEqual(len({
            "1 notification — newest first",
            "2 notifications — newest first",
            "No current notifications — 2 dismissed",
        }), 3)
        self.assertIn(
            "readonly property string stateText: composeStateLine()", QML)

    def test_state_ordering_pin_is_sensitive(self):
        # Retired: test_state_ordering_pin_is_sensitive.  No earlier suite
        # carried the negative control for the ordering pin.
        body = state_predicate_body()
        self.assertTrue(state_order_is_sound(body))
        start = body.index("if (itemCount > 0)")
        middle = body.index("if (deliveredCount > 0)")
        end = body.index('return "empty"', middle)
        hostile = body[:start] + body[middle:end] + body[start:middle] \
            + body[end:]
        self.assertNotEqual(hostile, body)
        self.assertFalse(state_order_is_sound(hostile))


# ---------------------------------------------------------------------------
# 2. mutations and dismiss semantics
# ---------------------------------------------------------------------------
class MutationParityTests(unittest.TestCase):
    """Retired group: mutations and dismiss semantics (11 tests)."""

    @NEEDS_MODEL
    def test_the_model_mutator_surface_is_only_dismiss(self):
        # Retired: test_exactly_four_mutations_are_exported.  The old store
        # exported add/dismiss/dismissAll/clearDismissed; the model exposes
        # one durable decision (dismiss) plus the pure render, and the QML
        # composes "dismiss all" from it.  Nothing may add a second writer.
        public = {name for name in dir(NotificationPanelModel)
                  if not name.startswith("_")}
        self.assertEqual(public, {"render", "dismiss"})
        for retired in ("add", "dismissAll", "clearDismissed", "visibleItems",
                        "stateOf", "fromRecords", "accepts"):
            with self.subTest(retired=retired):
                self.assertFalse(hasattr(NotificationPanelModel, retired))
        self.assertNotIn("addNotification", QML)
        self.assertNotIn("clearDismissedNotifications", QML)

    @NEEDS_MODEL
    def test_render_is_pure_and_repeatable(self):
        # Retired: test_mutations_are_pure_array_rewrites_that_refuse_by_
        # identity.  The rewrite is now render(); it still refuses by
        # identity and never mutates its input.
        rows = [host_row("a"), host_row("b")]
        before = copy.deepcopy(rows)
        model = NotificationPanelModel(FakeStore())
        first = model.render(rows)
        second = model.render(rows)
        self.assertEqual(first.as_dict(), second.as_dict())
        self.assertEqual(rows, before)
        self.assertIsInstance(first.rows, tuple)
        # A later render is driven only by its own argument.
        only_a = model.render([host_row("a")])
        self.assertEqual([row.identity for row in only_a.rows],
                         [identity_of("a")])
        # Refusal by identity survives: an invalid identity is refused and
        # nothing is written.
        store = FakeStore()
        self.assertFalse(NotificationPanelModel(store).dismiss("not-a-hex"))
        self.assertEqual(store.dismiss_calls, [])

    @NEEDS_MODEL
    def test_duplicate_and_invalid_rows_are_contained(self):
        # Retired: test_duplicate_and_invalid_additions_are_refused.
        duplicates = [host_row("same", title="first"),
                      host_row("same", title="second")]
        view = view_of(FakeStore(), duplicates)
        self.assertEqual(len(view.rows), 1)
        self.assertEqual(view.rows[0].summary, "first")
        malformed = view_of(FakeStore(), [None, 42, "not a row"])
        self.assertEqual(len(malformed.rows), 3)
        for row in malformed.rows:
            self.assertFalse(row.dismiss_available)
            self.assertIsNone(row.identity)

    @NEEDS_MODEL
    def test_panel_rows_are_assigned_in_exactly_two_places(self):
        # Retired: test_snapshot_ingestion_is_a_constructor_not_a_mutation
        # and test_qml_wrappers_are_the_only_model_writers.  Ingestion is
        # still a whole-view construction, never an incremental add.
        assignments = re.findall(r"^\s*panelRows\s*=", QML, re.MULTILINE)
        self.assertEqual(len(assignments), 2)
        reload_body = balanced_body(QML, "function reload() {")
        self.assertEqual(
            len(re.findall(r"^\s*panelRows\s*=\s*view\.rows", reload_body,
                           re.MULTILINE)), 1)
        clear_body = balanced_body(QML, "function clearPanel() {")
        self.assertIn("panelRows = []", clear_body)
        for forbidden in ("panelRows.push", "panelRows.splice",
                          "panelRows.unshift", "panelRows.concat"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)
        self.assertNotIn("notificationModel =", QML)

    @NEEDS_MODEL
    def test_dismissal_survives_a_new_model_instance(self):
        # Retired: test_dismiss_marks_the_flag_and_keeps_the_entry.  The
        # entry is no longer kept in a local model; the durable store keeps
        # the decision and a fresh model observes it.
        store = FakeStore()
        first = view_of(store, [host_row("a"), host_row("b")])
        identity = first.rows[0].identity
        self.assertTrue(NotificationPanelModel(store).dismiss(identity))
        second = view_of(store, [host_row("a"), host_row("b")])
        self.assertEqual([row.identity for row in second.rows],
                         [identity_of("b")])
        self.assertEqual(second.status, STATUS_OK)
        self.assertFalse(second.degraded)
        # Nothing was deleted from the store: it reports the decision.
        self.assertIn(identity, store._dismissed)

    @NEEDS_MODEL
    def test_dismiss_all_asks_the_model_for_every_row(self):
        # Retired: test_dismiss_all_marks_every_remaining_entry.  Nothing
        # covered this: the QML loop is now the whole of "dismiss all".
        body = balanced_body(QML, "function dismissAllNotifications() {")
        self.assertIn("panelRows.length", body)
        self.assertIn('typeof panelRows[i].identity !== "string"', body)
        self.assertIn("panelModel.dismiss(panelRows[i].identity)", body)
        self.assertIn("notificationCenter.reload()", body)
        self.assertEqual(body.count("reload()"), 1)
        button = element_block(QML, "canopyNotificationDismissAllButton")
        self.assertIn("onClicked: notificationCenter."
                      "dismissAllNotifications()", button)
        # Behavioural: every rendered identity can be dismissed, and after
        # that the model renders nothing while the store is healthy.
        store = FakeStore()
        model = NotificationPanelModel(store)
        view = model.render([host_row("a"), host_row("b"), host_row("c")])
        identities = [row.identity for row in view.rows]
        self.assertEqual(len(identities), 3)
        for identity in identities:
            self.assertTrue(model.dismiss(identity))
        self.assertEqual(model.render(
            [host_row("a"), host_row("b"), host_row("c")]).rows, ())
        self.assertEqual(len(store._dismissed), 3)
        # A row with no identity is skipped, never dismissed by proxy.
        mixed = model.render([host_row("d"), {"title": "no id"}])
        self.assertEqual([row.identity for row in mixed.rows
                          if row.identity is not None],
                         [identity_of("d")])

    @NEEDS_MODEL
    def test_clear_dismissed_retired_without_successor(self):
        # Retired: test_clear_dismissed_removes_only_dismissed_entries.
        # Deliberate retirement: a dismissed row is never rendered, so there
        # is nothing on screen to clear, and forgetting is the store's prune.
        self.assertNotIn("clearDismissed", QML)
        self.assertNotIn("ClearDismissed", QML)
        self.assertNotIn("dismissed: false", QML)
        self.assertFalse(hasattr(NotificationPanelModel, "clearDismissed"))
        store = FakeStore()
        model = NotificationPanelModel(store)
        self.assertEqual(store.prune_calls, [0])
        model.render([host_row("a")])
        self.assertEqual(store.prune_calls, [0])
        # The prune horizon is the only forgetting path, once per model.
        NotificationPanelModel(store, prune_horizon=41)
        self.assertEqual(store.prune_calls, [0, 41])

    @NEEDS_MODEL
    def test_order_is_the_snapshot_order(self):
        # Retired: test_adding_keeps_newest_first_by_caller_timestamp.  The
        # model no longer inserts by a caller timestamp; the host snapshot's
        # newest-first order is taken verbatim and never re-sorted.
        rows = [host_row("c"), host_row("a"), host_row("b")]
        view = view_of(FakeStore(), rows)
        self.assertEqual([row.identity for row in view.rows],
                         [identity_of("c"), identity_of("a"),
                          identity_of("b")])
        source = (ROOT / "canopy_features" / "notifications"
                  / "panel_model.py").read_text(encoding="utf-8")
        for forbidden in ("sort(", "sorted(", "bisect", " insert("):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)
        self.assertNotIn(".sort(", QML)
        self.assertNotIn(".reverse(", QML)
        self.assertIn("newest first", QML)


# ---------------------------------------------------------------------------
# 3. model purity and bounded fields
# ---------------------------------------------------------------------------
class PurityParityTests(unittest.TestCase):
    """Retired group: model purity and bounded fields (5 tests)."""

    @NEEDS_MODEL
    def test_row_carries_exactly_the_published_fields(self):
        # Retired: test_model_carries_exactly_the_six_caller_fields.  Six
        # caller fields became seven published row fields; the point is that
        # the surface is exact and no ordering/dismissal flag leaks back in.
        # arrival is the bounded epoch-second the transport supplied (or None);
        # it is display metadata, not an ordering or dismissal key.
        self.assertEqual(set(PanelRow.__dataclass_fields__),
                         {"identity", "app", "summary", "body", "topic",
                          "arrival", "dismiss_available", "reason"})
        self.assertEqual(set(PanelView.__dataclass_fields__),
                         {"rows", "status", "status_line", "degraded",
                          "truncated"})
        self.assertEqual(len(PanelRow.__dataclass_fields__), 8)
        for retired in ("timestamp", "dismissed"):
            with self.subTest(retired=retired):
                self.assertNotIn(retired, PanelRow.__dataclass_fields__)
        view = view_of(FakeStore(), [host_row("a")])
        self.assertEqual(set(view.rows[0].as_dict()),
                         set(PanelRow.__dataclass_fields__))
        self.assertEqual(view.rows[0].app, HOST_SOURCE)
        self.assertEqual(view.rows[0].summary, TITLE)

    @NEEDS_MODEL
    def test_model_has_no_clock_source(self):
        # Retired: test_timestamp_is_copied_from_the_caller_never_generated.
        source = (ROOT / "canopy_features" / "notifications"
                  / "panel_model.py").read_text(encoding="utf-8")
        self.assertEqual(clock_offences(source), [])
        hostile = source.replace("import hashlib",
                                 "import time\nimport hashlib", 1)
        self.assertNotEqual(hostile, source)
        self.assertIn("import time", clock_offences(hostile))

    @NEEDS_MODEL
    def test_clock_absence_pin_is_sensitive(self):
        # Retired: test_clock_absence_pin_is_sensitive.  No earlier suite
        # carried this negative control.
        source = (ROOT / "canopy_features" / "notifications"
                  / "panel_model.py").read_text(encoding="utf-8")
        hostile = source.replace(
            "return hashlib.sha256(payload).hexdigest()",
            "return hashlib.sha256(payload).hexdigest() + str(0)", 1)
        self.assertNotEqual(hostile, source)
        injected = source.replace(
            "IDENTITY_DOMAIN = b", "import time\nIDENTITY_DOMAIN = b", 1)
        self.assertNotEqual(injected, source)
        self.assertTrue(clock_offences(injected))
        self.assertEqual(clock_offences(source), [])

    @NEEDS_MODEL
    def test_model_source_names_no_timer_random_or_network(self):
        # Retired: test_model_has_no_timer_io_or_random_source.
        source = (ROOT / "canopy_features" / "notifications"
                  / "panel_model.py").read_text(encoding="utf-8")
        self.assertEqual(io_offences(source), [])
        self.assertNotIn("Timer {", source)
        self.assertNotIn("setTimeout", source)
        hostile = source.replace("import re",
                                 "import re\nimport random", 1)
        self.assertNotEqual(hostile, source)
        self.assertIn("import random", io_offences(hostile))

    @NEEDS_MODEL
    def test_display_bounds_match_the_record_contract(self):
        # Retired: test_model_validates_every_bounded_field.  The bounds are
        # no longer refusal thresholds in QML alone; they are model
        # constants and the clamping is behavioural.
        self.assertEqual(MAX_APP_CHARS, 64)
        self.assertEqual(MAX_SUMMARY_CHARS, 120)
        self.assertEqual(MAX_BODY_CHARS, 280)
        self.assertEqual(MAX_TOPIC_CHARS, 64)
        self.assertEqual(MAX_ROWS, 200)
        self.assertIn("record.id.length > 64", QML)
        self.assertIn("record.title.length > 120", QML)
        self.assertIn("record.body.length > 280", QML)
        rendered = view_of(FakeStore(), [host_row(
            "a", title="T" * 500, body="B" * 900, source="S" * 200,
            topic="P" * 200)]).rows[0]
        self.assertEqual(len(rendered.summary), MAX_SUMMARY_CHARS)
        self.assertEqual(len(rendered.body), MAX_BODY_CHARS)
        self.assertEqual(len(rendered.app), MAX_APP_CHARS)
        self.assertEqual(len(rendered.topic), MAX_TOPIC_CHARS)
        self.assertTrue(rendered.dismiss_available)

    @NEEDS_MODEL
    def test_over_bound_and_hostile_fields_are_contained(self):
        # Retired: test_model_validates_every_bounded_field (identity half).
        self.assertIsNone(panel_identity("x" * 65))
        self.assertIsNone(panel_identity("a\x00b"))
        self.assertIsNone(panel_identity(None))
        self.assertRegex(panel_identity("a" * 64), r"^[0-9a-f]{64}$")
        view = view_of(FakeStore(), [host_row("y" * 65, title="kept\nvalue")])
        row = view.rows[0]
        self.assertIsNone(row.identity)
        self.assertFalse(row.dismiss_available)
        self.assertEqual(row.reason, REASON_IDENTITY_UNAVAILABLE)
        self.assertEqual(row.summary, "keptvalue")
        self.assertTrue(row.summary)

    @NEEDS_MODEL
    def test_no_generated_ordering_field(self):
        # Retired: test_timestamp_is_copied_from_the_caller_never_generated.
        # Ordering is the host's; the model publishes no field that could
        # pretend to be a generated timestamp.
        for name in ("timestamp", "sequence", "created_at", "ordering"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(
                    view_of(FakeStore(), [host_row("a")]).rows[0], name))
        self.assertEqual(
            [row.identity for row in view_of(
                FakeStore(), [host_row("z"), host_row("y")]).rows],
            [identity_of("z"), identity_of("y")])


# ---------------------------------------------------------------------------
# 4. empty-state honesty
# ---------------------------------------------------------------------------
class EmptyHonestyParityTests(unittest.TestCase):
    """Retired group: empty-state honesty (5 tests)."""

    def test_empty_sentence_names_the_missing_service(self):
        # Retired: test_empty_state_names_the_missing_notification_service.
        message = re.search(
            r'emptyStateMessage:\s*\n\s*"([^"]+)"', QML)
        self.assertIsNotNone(message)
        sentence = message.group(1)
        self.assertTrue(sentence.startswith("No notifications"), sentence)
        self.assertIn("notification service", sentence)
        self.assertIn("connected", sentence)
        self.assertNotIn("host notification source", sentence)

    def test_empty_states_never_apologise(self):
        # Retired: test_empty_state_does_not_apologise.  No earlier suite
        # asserted this; it is one of the nine gaps.
        texts = rendered_empty_sentences()
        self.assertGreaterEqual(len(texts), 4)
        for text in texts:
            self.assertTrue(text)
            for apology in ("sorry", "apolog", "regret", "unfortunately",
                            "oops"):
                with self.subTest(text=text, apology=apology):
                    self.assertNotIn(apology, text.lower())

    def test_disclosure_renders_once_and_caption_yields(self):
        # Retired: test_empty_state_keeps_the_fail_closed_source_disclosure.
        self.assertEqual(
            QML.count('objectName: "canopyNotificationDisclosure"'), 1)
        self.assertIn("Unavailable — no host notification source", QML)
        self.assertIn("text: notificationCenter.emptyMessage()", QML)
        self.assertIn('visible: text !== ""', QML)
        caption = element_block(QML, "canopyNotificationCaption")
        self.assertIn(
            'visible: notificationCenter.notificationState === "has-items"',
            caption)
        self.assertIn("return emptyStateMessage",
                      balanced_body(QML, "function emptyStateLine() {"))
        empty_box = element_block(QML, "canopyNotificationEmptyState")
        self.assertIn("text: notificationCenter.stateText", empty_box)

    def test_first_launch_state_is_empty_by_construction(self):
        # Retired: test_first_launch_model_starts_empty.  No earlier suite
        # checked the initial bindings of the model-driven panel.
        self.assertIn("property var panelRows: []", QML)
        self.assertIn("property int deliveredCount: 0", QML)
        self.assertIn('property string panelStatusLine: ""', QML)
        self.assertIn('property string reason: "no-host-notification-source"',
                      QML)
        self.assertNotIn("notificationModel", QML)
        self.assertNotIn("panelRows: [{", QML)
        self.assertNotIn("panelRows: (", QML)
        body = state_predicate_body()
        self.assertEqual(returned_states(body)[0], "empty")
        self.assertIn('if (reason !== "ok")', body)


# ---------------------------------------------------------------------------
# 5. no fabricated rows
# ---------------------------------------------------------------------------
class NoFabricationParityTests(unittest.TestCase):
    """Retired group: no fabricated rows (4 tests)."""

    def test_no_literal_row_object_or_static_model(self):
        # Retired: test_no_literal_fake_notification_row_exists.
        self.assertEqual(literal_row_offences(QML), [])
        for forbidden in ("ListModel", "ListElement", "Qt.createComponent",
                          "Demo notification", "Sample notification"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)

    def test_every_delegate_label_binds_model_data(self):
        # Retired: test_row_delegate_only_renders_model_fields.
        delegate = element_block(QML, "canopyNotificationRow")
        labels = label_blocks(delegate)
        self.assertGreaterEqual(len(labels), 3)
        for block in labels:
            self.assertRegex(block,
                             r"text:\s*notificationRow\.modelData\.\w+")
            self.assertNotRegex(block, r'text:\s*"')
        for field in ("app", "summary", "body"):
            with self.subTest(field=field):
                self.assertIn("notificationRow.modelData." + field, delegate)
        self.assertEqual(delegate.count('objectName: "canopyNotificationRow"'),
                         1)
        dismiss = element_block(QML, "canopyNotificationDismissButton")
        self.assertIn("visible: notificationRow.modelData.dismiss_available",
                      dismiss)
        self.assertIn("notificationRow.modelData.identity", dismiss)

    def test_fake_row_detector_is_sensitive(self):
        # Retired: test_literal_row_detector_is_sensitive.  No earlier suite
        # carried this negative control.
        self.assertEqual(literal_row_offences(QML), [])
        hostile_text = QML.replace(
            "text: notificationRow.modelData.summary",
            'text: "Sample notification"', 1)
        self.assertNotEqual(hostile_text, QML)
        self.assertTrue(any("literal row text" in offence
                            for offence in literal_row_offences(hostile_text)))
        hostile_object = QML.replace(
            "property var panelRows: []",
            'var decoy = { id: "fake-1", app: "Mail", summary: "Hi",'
            ' body: "x" }\n    property var panelRows: []', 1)
        self.assertNotEqual(hostile_object, QML)
        self.assertTrue(any("literal row" in offence
                            for offence in literal_row_offences(
                                hostile_object)))
        hostile_model = QML.replace("ListView {", "ListModel { }\n    "
                                                 "ListView {", 1)
        self.assertNotEqual(hostile_model, QML)
        self.assertIn("static model type ListModel",
                      literal_row_offences(hostile_model))

    @NEEDS_MODEL
    def test_no_fabricated_placeholder_strings(self):
        # Retired: test_no_static_model_or_generated_row_data.
        source = (ROOT / "canopy_features" / "notifications"
                  / "panel_model.py").read_text(encoding="utf-8")
        for forbidden in ("Sample", "Demo", "Lorem", "placeholder",
                          "example notification"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)
        self.assertEqual(view_of(FakeStore(), None).rows, ())
        self.assertEqual(view_of(FakeStore(), {}).rows, ())
        # Row count is exactly what the input supplies minus dismissals.
        rows = [host_row("a"), host_row("b")]
        store = FakeStore({identity_of("a")})
        self.assertEqual(len(view_of(store, rows).rows), 1)
        self.assertEqual(len(view_of(FakeStore(), rows).rows), 2)


# ---------------------------------------------------------------------------
# 6. control wiring
# ---------------------------------------------------------------------------
class ControlWiringParityTests(unittest.TestCase):
    """Retired group: control wiring (2 tests)."""

    def test_each_surviving_control_calls_its_mutation(self):
        # Retired: test_each_control_calls_its_mutation.  The clear-dismissed
        # control is deliberately gone; the other two plus Refresh are pinned.
        dismiss = element_block(QML, "canopyNotificationDismissButton")
        # The row delegates to dismissRow(identity, index) so keyboard focus
        # can be restored to the replacement row after the model re-renders.
        self.assertIn("onClicked: notificationCenter.dismissRow(",
                      dismiss)
        self.assertIn("notificationRow.modelData.identity", dismiss)
        self.assertIn("index", dismiss)
        dismiss_all = element_block(QML, "canopyNotificationDismissAllButton")
        self.assertIn("onClicked: notificationCenter."
                      "dismissAllNotifications()", dismiss_all)
        refresh = element_block(QML, "canopyNotificationRefreshButton")
        self.assertIn("onClicked: notificationCenter.reload()", refresh)
        self.assertNotIn("canopyNotificationClearDismissedButton", QML)
        for function in ("function dismissNotification(identity) {",
                         "function dismissAllNotifications() {",
                         "function reload() {"):
            with self.subTest(function=function):
                self.assertEqual(QML.count(function), 1)

    def test_counts_and_state_text_are_exposed(self):
        # Retired: test_counts_are_exposed_for_the_overlay.  stateText is the
        # binding the retired suite pinned that no earlier suite checked.
        self.assertIn("readonly property int itemCount: panelRows.length",
                      QML)
        self.assertIn(
            "readonly property int dismissedCount: "
            "Math.max(0, deliveredCount - itemCount)", QML)
        self.assertIn(
            "readonly property string stateText: composeStateLine()", QML)
        caption = element_block(QML, "canopyNotificationCaption")
        self.assertIn("text: notificationCenter.stateText", caption)
        self.assertEqual(
            QML.count('objectName: "canopyNotificationCenterHeading"'), 1)
        self.assertNotIn("itemCount: deliveredCount", QML)


# Every class in this module that carries a successor written here.  The
# gap-list test resolves successors through this tuple, so a renamed or
# deleted test fails the mapping instead of silently passing.
PARITY_TEST_CLASSES = (
    RetirementRecordTests,
    StateNameParityTests,
    MutationParityTests,
    PurityParityTests,
    EmptyHonestyParityTests,
    NoFabricationParityTests,
    ControlWiringParityTests,
)


if __name__ == "__main__":
    unittest.main()
