"""The menu model proves contents, size and the two-pixel case offscreen."""
from __future__ import annotations

import unittest

from canopy_features.menus.menu_model import (
    CODE_ADJACENT_SEPARATORS,
    CODE_DUPLICATE_ACCELERATOR,
    CODE_INVALID_ACCELERATOR,
    CODE_ITEM_LIMIT_EXCEEDED,
    CODE_LABEL_EMPTY,
    CODE_LABEL_INVALID,
    CODE_LABEL_TOO_LONG,
    CODE_MENU_NAME_EMPTY,
    CODE_MENU_NAME_INVALID,
    CODE_NESTING_TOO_DEEP,
    CODE_SEPARATOR_AT_EDGE,
    CODE_SUBMENU_EMPTY,
    MAX_DEPTH,
    MAX_ITEMS,
    MAX_LABEL_BYTES,
    REJECTION_CODES,
    REASON_ALL_ITEMS_INVISIBLE,
    REASON_NO_VISIBLE_ITEMS,
    REASON_OK,
    Action,
    Checkable,
    Menu,
    MenuGeometry,
    MenuModelError,
    SEPARATOR,
    Separator,
    Submenu,
    measure_items,
    menu_size,
    normalize_accelerator,
)
from tests.subtest_tables_support import assert_one_rows, assert_rows


def _code(callable_, *args, **kwargs):
    """Return the rejection code raised by ``callable_`` (fails if it passes)."""
    try:
        callable_(*args, **kwargs)
    except MenuModelError as error:
        return error.code
    raise AssertionError("expected MenuModelError from %r" % (callable_,))


class PaintedPopup:
    """A popup laid out from the drawing side, independent of the model.

    It walks the declared items once and appends one band per row it can draw
    and one band per rule that has a visible row on *both* sides. A rule with a
    hidden neighbour is simply never appended: there is nothing for the popup
    to paint between. Summing the bands gives the height a popup actually
    occupies, which is what ``measure_items`` must agree with.
    """

    def __init__(self, items, visible=None, row_height=24, separator_height=9):
        self.items = tuple(items)
        self.visible = (lambda item: True) if visible is None else visible
        self.row_height = row_height
        self.separator_height = separator_height

    def shown(self, index):
        """True when the item at ``index`` is a visible, drawable row."""
        if index < 0 or index >= len(self.items):
            return False
        item = self.items[index]
        if isinstance(item, Separator):
            return False
        return bool(self.visible(item))

    def bands(self):
        painted = []
        for index, item in enumerate(self.items):
            if isinstance(item, Separator):
                if self.shown(index - 1) and self.shown(index + 1):
                    painted.append(self.separator_height)
            elif self.shown(index):
                painted.append(self.row_height)
        return tuple(painted)

    @property
    def height(self):
        return sum(self.bands())

    @property
    def rows(self):
        return sum(1 for index in range(len(self.items)) if self.shown(index))

    @property
    def separators(self):
        return sum(
            1
            for index, item in enumerate(self.items)
            if isinstance(item, Separator)
            and self.shown(index - 1)
            and self.shown(index + 1)
        )


class RejectionCodeTests(unittest.TestCase):
    """One test per named rejection code."""

    def test_every_declared_code_has_a_test(self):
        tested = {
            CODE_MENU_NAME_EMPTY,
            CODE_MENU_NAME_INVALID,
            CODE_DUPLICATE_ACCELERATOR,
            CODE_INVALID_ACCELERATOR,
            CODE_LABEL_EMPTY,
            CODE_LABEL_INVALID,
            CODE_LABEL_TOO_LONG,
            CODE_SEPARATOR_AT_EDGE,
            CODE_ADJACENT_SEPARATORS,
            CODE_SUBMENU_EMPTY,
            CODE_NESTING_TOO_DEEP,
            CODE_ITEM_LIMIT_EXCEEDED,
        }
        self.assertEqual(tested, set(REJECTION_CODES))

    def test_empty_menu_name_is_rejected(self):
        for name in ("", "   ", "\t\n"):
            with self.subTest(name=name):
                self.assertEqual(
                    _code(Menu, name), CODE_MENU_NAME_EMPTY)

    def test_non_string_menu_name_is_rejected(self):
        self.assertEqual(_code(Menu, None), CODE_MENU_NAME_EMPTY)
        self.assertEqual(_code(Menu, 7), CODE_MENU_NAME_EMPTY)

    def test_unprintable_or_oversized_menu_name_is_rejected(self):
        self.assertEqual(_code(Menu, "Bad\nName"), CODE_MENU_NAME_INVALID)
        self.assertEqual(_code(Menu, "N" * 65), CODE_MENU_NAME_INVALID)

    def test_duplicate_accelerator_in_one_menu_is_rejected(self):
        self.assertEqual(
            _code(
                Menu,
                "Edit",
                [Action("Open", "Ctrl+O"), Action("Open again", "ctrl+o")],
            ),
            CODE_DUPLICATE_ACCELERATOR,
        )

    def test_duplicate_accelerator_across_a_submenu_is_rejected(self):
        self.assertEqual(
            _code(
                Menu,
                "Edit",
                [
                    Action("Open", "Ctrl+O"),
                    Submenu("More", [Action("Open deep", "CTRL+O")]),
                ],
            ),
            CODE_DUPLICATE_ACCELERATOR,
        )

    def test_illegal_accelerator_shapes_are_rejected(self):
        for accelerator in (
            "Command+O",   # unknown modifier
            "O",           # bare letter fires on typing
            "Ctrl",        # modifier only
            "Ctrl++O",     # empty token
            "Ctrl+O+P",    # two non-modifier keys
            "F36",         # out of the function range
            "Ctrl+O ",     # trailing space is not part of the key
            "Ctrl+Ctrl+O",  # repeated modifier
        ):
            with self.subTest(accelerator=accelerator):
                self.assertEqual(
                    _code(Action, "Open", accelerator), CODE_INVALID_ACCELERATOR)

    def test_item_with_empty_label_is_rejected(self):
        assert_rows(self, (
            ('_code(Action, "")', self.assertEqual, lambda: _code(Action, ""), lambda: CODE_LABEL_EMPTY),
            ('_code(Action, "   ")', self.assertEqual, lambda: _code(Action, "   "), lambda: CODE_LABEL_EMPTY),
            ('_code(Checkable, "")', self.assertEqual, lambda: _code(Checkable, ""), lambda: CODE_LABEL_EMPTY),
            ('_code(Submenu, "", [Action("Open")])', self.assertEqual, lambda: _code(Submenu, "", [Action("Open")]), lambda: CODE_LABEL_EMPTY),
        ))

    def test_item_with_unprintable_label_is_rejected(self):
        self.assertEqual(_code(Action, "Bad\tlabel"), CODE_LABEL_INVALID)
        self.assertEqual(_code(Checkable, "Bad\x00label"), CODE_LABEL_INVALID)

    def test_non_ascii_label_over_64_bytes_is_rejected(self):
        label = "\u00e9" * 33  # 66 UTF-8 bytes, 33 characters
        assert_rows(self, (
            ('len(label.encode("utf-8"))', self.assertEqual, lambda: len(label.encode("utf-8")), lambda: 66),
            ('_code(Action, label)', self.assertEqual, lambda: _code(Action, label), lambda: CODE_LABEL_TOO_LONG),
            ('_code(Checkable, label)', self.assertEqual, lambda: _code(Checkable, label), lambda: CODE_LABEL_TOO_LONG),
        ))

    def test_ascii_label_over_64_bytes_is_rejected(self):
        self.assertEqual(_code(Action, "A" * 65), CODE_LABEL_TOO_LONG)

    def test_separator_first_or_last_is_rejected(self):
        self.assertEqual(
            _code(Menu, "File", [SEPARATOR, Action("Open")]),
            CODE_SEPARATOR_AT_EDGE,
        )
        self.assertEqual(
            _code(Menu, "File", [Action("Open"), Separator()]),
            CODE_SEPARATOR_AT_EDGE,
        )

    def test_two_separators_in_a_row_are_rejected(self):
        self.assertEqual(
            _code(
                Menu,
                "File",
                [Action("Open"), SEPARATOR, SEPARATOR, Action("Close")],
            ),
            CODE_ADJACENT_SEPARATORS,
        )

    def test_submenu_with_no_items_is_rejected(self):
        self.assertEqual(_code(Submenu, "More"), CODE_SUBMENU_EMPTY)
        self.assertEqual(_code(Submenu, "More", []), CODE_SUBMENU_EMPTY)

    def test_nesting_beyond_three_levels_is_rejected(self):
        level_three = Submenu("Level 3", [Action("Deep")])
        level_two = Submenu("Level 2", [level_three])
        level_one = Submenu("Level 1", [level_two])
        self.assertEqual(
            _code(Menu, "File", [Action("Top"), level_one]),
            CODE_NESTING_TOO_DEEP,
        )

    def test_more_than_64_items_is_rejected(self):
        items = [Action("Item %d" % index) for index in range(MAX_ITEMS)]
        Menu("File", items)  # exactly at the bound is legal
        self.assertEqual(
            _code(Menu, "File", items + [Action("One too many")]),
            CODE_ITEM_LIMIT_EXCEEDED,
        )

    def test_item_limit_counts_nested_items(self):
        nested = Submenu("More", [Action("Nested %d" % index) for index in range(4)])
        # 59 top-level actions + 1 submenu + 4 nested items == 64.
        items = [Action("Item %d" % index) for index in range(MAX_ITEMS - 5)]
        Menu("File", items + [nested])
        self.assertEqual(len(items) + 1 + 4, MAX_ITEMS)
        self.assertEqual(
            _code(
                Menu,
                "File",
                items + [Submenu("More", [Action("Over %d" % i) for i in range(5)])],
            ),
            CODE_ITEM_LIMIT_EXCEEDED,
        )


class BoundaryTests(unittest.TestCase):
    def test_three_levels_are_legal(self):
        menu = Menu(
            "File",
            (Submenu("Level 1", (Submenu("Level 2", (Action("Level 3"),)),)),),
        )
        level_one = menu.items[0]
        self.assertIsInstance(level_one, Submenu)
        level_two = level_one.items[0]
        self.assertIsInstance(level_two, Submenu)
        deepest = level_two.items[0]
        self.assertIsInstance(deepest, Action)
        self.assertEqual(deepest.label, "Level 3")
        self.assertEqual(MAX_DEPTH, 3)

    def test_label_at_exactly_64_bytes_is_legal(self):
        label = "\u00e9" * 32  # 64 UTF-8 bytes
        self.assertEqual(len(label.encode("utf-8")), MAX_LABEL_BYTES)
        self.assertEqual(Action(label).label, label)

    def test_menu_accepts_a_list_and_stores_a_tuple(self):
        menu = Menu("File", [Action("Open")])
        self.assertIsInstance(menu.items, tuple)
        self.assertEqual(len(menu.items), 1)

    def test_menu_is_frozen(self):
        menu = Menu("File", [Action("Open")])
        with self.assertRaises(Exception):
            menu.items = ()

    def test_accelerator_is_stored_in_canonical_form(self):
        assert_rows(self, (
            ('Action("Open", "ctrl+o").accelerator', self.assertEqual, lambda: Action("Open", "ctrl+o").accelerator, lambda: "Ctrl+O"),
            ('Action("Save", "shift+ctrl+s").accelerator', self.assertEqual, lambda: Action("Save", "shift+ctrl+s").accelerator, lambda: "Ctrl+Shift+S"),
            ('Action("Help", "f5").accelerator', self.assertEqual, lambda: Action("Help", "f5").accelerator, lambda: "F5"),
            ('Action("Cut", "SHIFT+DELETE").accelerator', self.assertEqual, lambda: Action("Cut", "SHIFT+DELETE").accelerator, lambda: "Shift+Delete"),
        ))

    def test_normalize_rejects_unknown_shapes(self):
        with self.assertRaises(MenuModelError):
            normalize_accelerator("Hyper+O")


class GeometryTests(unittest.TestCase):
    """The size contract the popup lacks, one shape at a time."""

    ROW = 24
    WIDTH = 200

    def test_three_actions_report_three_rows(self):
        menu = Menu(
            "File",
            [Action("Open"), Action("Close"), Action("Quit")],
        )
        geometry = menu.geometry(self.ROW, self.WIDTH)
        self.assertEqual(
            geometry,
            MenuGeometry(width=200, height=72, rows=3, separators=0, reason=REASON_OK),
        )

    def test_separator_adds_its_own_height(self):
        menu = Menu(
            "File", [Action("Open"), SEPARATOR, Action("Close")])
        geometry = menu.geometry(self.ROW, self.WIDTH, separator_height=9)
        assert_rows(self, (
            ('geometry.height', self.assertEqual, lambda: geometry.height, lambda: 2 * self.ROW + 9),
            ('geometry.rows', self.assertEqual, lambda: geometry.rows, lambda: 2),
            ('geometry.separators', self.assertEqual, lambda: geometry.separators, lambda: 1),
        ))

    def test_each_separator_counts_once(self):
        menu = Menu(
            "File",
            [Action("A"), SEPARATOR, Action("B"), SEPARATOR, Action("C")],
        )
        geometry = menu.geometry(self.ROW, self.WIDTH, separator_height=9)
        self.assertEqual(geometry.height, 3 * self.ROW + 2 * 9)
        self.assertEqual(geometry.separators, 2)

    def test_default_separator_height_is_a_hairline(self):
        menu = Menu("File", [Action("A"), SEPARATOR, Action("B")])
        geometry = menu.geometry(self.ROW, self.WIDTH)
        self.assertEqual(geometry.height, 2 * self.ROW + 1)

    def test_checkable_counts_as_a_row(self):
        menu = Menu("Window", [Checkable("Files", True), Action("Close")])
        geometry = menu.geometry(self.ROW, self.WIDTH)
        self.assertEqual(geometry.rows, 2)
        self.assertEqual(geometry.height, 2 * self.ROW)

    def test_submenu_counts_as_one_row_not_its_children(self):
        menu = Menu(
            "File",
            [Submenu("Recent", [Action("a.txt"), Action("b.txt"), Action("c.txt")])],
        )
        geometry = menu.geometry(self.ROW, self.WIDTH)
        self.assertEqual(geometry.rows, 1)
        self.assertEqual(geometry.height, self.ROW)

    def test_submenu_sizes_its_own_popup(self):
        submenu = Submenu("Recent", [Action("a.txt"), Action("b.txt")])
        geometry = submenu.geometry(self.ROW, 120)
        self.assertEqual((geometry.width, geometry.height), (120, 2 * self.ROW))

    def test_menu_with_no_items_reports_zero_with_a_reason(self):
        geometry = Menu("File", []).geometry(self.ROW, self.WIDTH)
        self.assertEqual(geometry, MenuGeometry(0, 0, 0, 0, REASON_NO_VISIBLE_ITEMS))

    def test_zero_visible_count_reports_zero_at_any_width(self):
        geometry = menu_size(self.ROW, self.WIDTH, 0)
        assert_rows(self, (
            ('geometry.width', self.assertEqual, lambda: geometry.width, lambda: 0),
            ('geometry.height', self.assertEqual, lambda: geometry.height, lambda: 0),
            ('geometry.reason', self.assertEqual, lambda: geometry.reason, lambda: REASON_NO_VISIBLE_ITEMS),
        ))

    def test_zero_visible_count_ignores_separator_count(self):
        geometry = menu_size(self.ROW, self.WIDTH, 0, separator_count=3)
        self.assertEqual((geometry.width, geometry.height), (0, 0))
        self.assertEqual(geometry.reason, REASON_NO_VISIBLE_ITEMS)

    def test_menu_size_counts_rows_and_separators(self):
        geometry = menu_size(self.ROW, self.WIDTH, 4, separator_count=2, separator_height=9)
        self.assertEqual(geometry.height, 4 * self.ROW + 18)
        self.assertEqual(geometry.width, self.WIDTH)

    def test_hidden_middle_item_shrinks_the_height(self):
        menu = Menu("File", [Action("A"), Action("B"), Action("C")])
        geometry = menu.geometry(
            self.ROW, self.WIDTH, visible=lambda item: item.label != "B")
        self.assertEqual(geometry.rows, 2)
        self.assertEqual(geometry.height, 2 * self.ROW)

    def test_separator_between_two_hidden_items_is_not_drawn(self):
        menu = Menu(
            "File",
            [Action("Hidden 1"), SEPARATOR, Action("Hidden 2"), Action("Shown")],
        )
        geometry = menu.geometry(
            self.ROW, self.WIDTH, visible=lambda item: item.label == "Shown")
        assert_rows(self, (
            ('geometry.rows', self.assertEqual, lambda: geometry.rows, lambda: 1),
            ('geometry.separators', self.assertEqual, lambda: geometry.separators, lambda: 0),
            ('geometry.height', self.assertEqual, lambda: geometry.height, lambda: self.ROW),
        ))

    def test_separator_with_only_one_visible_neighbour_is_not_drawn(self):
        """A rule cannot be painted beside a single visible row.

        This previously expected ``(1, 1)`` and a height of ``ROW + 9``: the
        old rule counted a separator when *either* neighbour was visible, so
        the model sized a rule the popup never paints. A popup only paints a
        rule between two visible rows, so the correct size is one row.
        """
        menu = Menu("File", [Action("Shown"), SEPARATOR, Action("Hidden")])
        geometry = menu.geometry(
            self.ROW, self.WIDTH, separator_height=9,
            visible=lambda item: item.label == "Shown")
        self.assertEqual((geometry.rows, geometry.separators), (1, 0))
        self.assertEqual(geometry.height, self.ROW)

    def test_geometry_rejects_negative_metrics(self):
        menu = Menu("File", [Action("Open")])
        with self.assertRaises(ValueError):
            menu.geometry(-1, self.WIDTH)
        with self.assertRaises(ValueError):
            menu.geometry(self.ROW, -1)
        with self.assertRaises(ValueError):
            menu_size(self.ROW, self.WIDTH, -1)

    def test_geometry_rejects_a_non_callable_visibility(self):
        menu = Menu("File", [Action("Open")])
        with self.assertRaises(TypeError):
            menu.geometry(self.ROW, self.WIDTH, visible=True)


class SeparatorPaintRuleTests(unittest.TestCase):
    """A rule is measured only where a popup can paint one: between two rows."""

    ROW = 24
    SEP = 9
    WIDTH = 200

    def _geometry(self, items, visible=None):
        return measure_items(items, self.ROW, self.WIDTH, visible, self.SEP)

    def test_rule_between_two_visible_rows_is_painted(self):
        geometry = self._geometry([Action("A"), SEPARATOR, Action("B")])
        self.assertEqual((geometry.rows, geometry.separators), (2, 1))
        self.assertEqual(geometry.height, 2 * self.ROW + self.SEP)

    def test_rule_with_a_hidden_row_before_it_is_not_painted(self):
        geometry = self._geometry(
            [Action("A"), SEPARATOR, Action("B")],
            visible=lambda item: item.label == "B")
        self.assertEqual((geometry.rows, geometry.separators), (1, 0))
        self.assertEqual(geometry.height, self.ROW)

    def test_rule_with_a_hidden_row_after_it_is_not_painted(self):
        geometry = self._geometry(
            [Action("A"), SEPARATOR, Action("B")],
            visible=lambda item: item.label == "A")
        self.assertEqual((geometry.rows, geometry.separators), (1, 0))
        self.assertEqual(geometry.height, self.ROW)

    def test_rule_with_both_neighbours_hidden_is_not_painted(self):
        geometry = self._geometry(
            [Action("A"), SEPARATOR, Action("B"), Action("C")],
            visible=lambda item: item.label == "C")
        self.assertEqual((geometry.rows, geometry.separators), (1, 0))
        self.assertEqual(geometry.height, self.ROW)

    def test_hidden_item_between_two_rules_removes_both_rules(self):
        geometry = self._geometry(
            [Action("A"), SEPARATOR, Action("B"), SEPARATOR, Action("C")],
            visible=lambda item: item.label != "B")
        self.assertEqual((geometry.rows, geometry.separators), (2, 0))
        self.assertEqual(geometry.height, 2 * self.ROW)

    def test_hidden_item_between_two_visible_rows_leaves_no_rule(self):
        geometry = self._geometry(
            [Action("A"), SEPARATOR, Action("B"), Action("C")],
            visible=lambda item: item.label != "B")
        self.assertEqual((geometry.rows, geometry.separators), (2, 0))
        self.assertEqual(geometry.height, 2 * self.ROW)

    def test_only_the_rule_with_two_visible_neighbours_survives(self):
        geometry = self._geometry(
            [Action("A"), SEPARATOR, Action("B"), SEPARATOR, Action("C")],
            visible=lambda item: item.label != "C")
        self.assertEqual((geometry.rows, geometry.separators), (2, 1))
        self.assertEqual(geometry.height, 2 * self.ROW + self.SEP)

    def test_leading_separator_is_never_painted(self):
        # Menu rejects a leading separator, but measure_items must not size one
        # if a caller hands it a raw item list.
        geometry = self._geometry([SEPARATOR, Action("A")])
        assert_rows(self, (
            ('(geometry.rows, geometry.separators)', self.assertEqual, lambda: (geometry.rows, geometry.separators), lambda: (1, 0)),
            ('geometry.height', self.assertEqual, lambda: geometry.height, lambda: self.ROW),
            ('_code(Menu, "File", [SEPARATOR, Action("A")])', self.assertEqual, lambda: _code(Menu, "File", [SEPARATOR, Action("A")]), lambda: CODE_SEPARATOR_AT_EDGE),
        ))

    def test_trailing_separator_is_never_painted(self):
        geometry = self._geometry([Action("A"), SEPARATOR])
        assert_rows(self, (
            ('(geometry.rows, geometry.separators)', self.assertEqual, lambda: (geometry.rows, geometry.separators), lambda: (1, 0)),
            ('geometry.height', self.assertEqual, lambda: geometry.height, lambda: self.ROW),
            ('_code(Menu, "File", [Action("A"), SEPARATOR])', self.assertEqual, lambda: _code(Menu, "File", [Action("A"), SEPARATOR]), lambda: CODE_SEPARATOR_AT_EDGE),
        ))

    def test_leading_and_trailing_separators_add_no_height(self):
        geometry = self._geometry(
            [SEPARATOR, Action("A"), SEPARATOR, Action("B"), SEPARATOR])
        self.assertEqual((geometry.rows, geometry.separators), (2, 1))
        self.assertEqual(geometry.height, 2 * self.ROW + self.SEP)

    def test_three_item_menu_with_hidden_middle_is_two_rows_and_no_rules(self):
        """The worked case: ``A | B | C`` with ``B`` hidden."""
        items = [Action("A"), SEPARATOR, Action("B"), SEPARATOR, Action("C")]
        geometry = self._geometry(items, visible=lambda item: item.label != "B")
        old_height = 2 * self.ROW + 2 * self.SEP  # what the old rule measured
        assert_rows(self, (
            ('old_height', self.assertEqual, lambda: old_height, lambda: 66),
            ('geometry.height', self.assertEqual, lambda: geometry.height, lambda: 48),
            ('(geometry.rows, geometry.separators)', self.assertEqual, lambda: (geometry.rows, geometry.separators), lambda: (2, 0)),
            ('old_height - geometry.height', self.assertEqual, lambda: old_height - geometry.height, lambda: 2 * self.SEP),
        ))


class PaintParityTests(unittest.TestCase):
    """``geometry.height`` is exactly the sum of the bands a popup paints."""

    ROW = 24
    SEP = 9
    WIDTH = 200

    def assert_paint_parity(self, items, visible):
        """Assert the model equals the popup band for band."""
        geometry = measure_items(items, self.ROW, self.WIDTH, visible, self.SEP)
        painted = PaintedPopup(items, visible, self.ROW, self.SEP)
        assert_rows(self, (
            ('geometry.height', self.assertEqual, lambda: geometry.height, lambda: painted.height),
            ('geometry.separators', self.assertEqual, lambda: geometry.separators, lambda: painted.separators),
            ('geometry.rows', self.assertEqual, lambda: geometry.rows, lambda: painted.rows),
        ))
        if painted.rows == 0:
            self.assertEqual(
                geometry.reason,
                REASON_ALL_ITEMS_INVISIBLE if items else REASON_NO_VISIBLE_ITEMS)
            self.assertTrue(geometry.is_zero)
        else:
            self.assertEqual(geometry.reason, REASON_OK)
            self.assertEqual(geometry.width, self.WIDTH)
        return geometry

    def test_geometry_matches_paint_for_a_table_of_menus_and_predicates(self):
        menus = {
            "empty": (),
            "single": (Action("A"),),
            "no_rules": (Action("A"), Action("B"), Checkable("C")),
            "file": (
                Action("Open"),
                SEPARATOR,
                Action("Close"),
                SEPARATOR,
                Action("Home"),
            ),
            "mixed": (
                Checkable("Word Wrap"),
                SEPARATOR,
                Submenu("More", (Action("Deep"),)),
                Action("Quit"),
            ),
            "long": (
                Action("A"),
                SEPARATOR,
                Action("B"),
                Action("C"),
                SEPARATOR,
                Action("D"),
                Action("E"),
                SEPARATOR,
                Action("F"),
            ),
        }
        predicates = {
            "all": lambda item: True,
            "none": lambda item: False,
            "no_b": lambda item: getattr(item, "label", "") != "B",
            "only_a": lambda item: getattr(item, "label", "") == "A",
            "first_and_last": lambda item: getattr(item, "label", "") in {
                "A", "F", "Open", "Home"},
            "actions_only": lambda item: isinstance(item, Action),
        }
        for menu_name, items in menus.items():
            for predicate_name, predicate in predicates.items():
                with self.subTest(menu=menu_name, predicate=predicate_name):
                    self.assert_paint_parity(items, predicate)

    def test_every_visibility_subset_of_a_seven_item_menu_matches_paint(self):
        items = (
            Action("A"),
            SEPARATOR,
            Action("B"),
            SEPARATOR,
            Action("C"),
            SEPARATOR,
            Action("D"),
        )
        self._assert_every_subset(items)

    def test_every_visibility_subset_of_a_five_item_menu_matches_paint(self):
        items = (
            Action("A"),
            Action("B"),
            SEPARATOR,
            Action("C"),
            SEPARATOR,
        )
        self._assert_every_subset(items)

    def _assert_every_subset(self, items):
        rows = [item for item in items if not isinstance(item, Separator)]
        for mask in range(1 << len(rows)):
            chosen = {
                rows[index]: bool(mask >> index & 1)
                for index in range(len(rows))
            }

            def visible(item, chosen=chosen):
                return chosen[item]

            with self.subTest(mask=mask):
                self.assert_paint_parity(items, visible)

    def test_menu_and_submenu_geometry_match_the_paint_for_the_same_items(self):
        items = (Action("A"), SEPARATOR, Action("B"), SEPARATOR, Action("C"))
        predicate = lambda item: item.label != "B"
        painted = PaintedPopup(items, predicate, self.ROW, self.SEP)
        menu = Menu("File", items)
        submenu = Submenu("More", [
            Action("A"), SEPARATOR, Action("B"), SEPARATOR, Action("C")])
        menu_geometry = menu.geometry(self.ROW, self.WIDTH, predicate, self.SEP)
        submenu_geometry = submenu.geometry(
            self.ROW, self.WIDTH, predicate, self.SEP)
        assert_rows(self, (
            ('menu_geometry.height', self.assertEqual, lambda: menu_geometry.height, lambda: painted.height),
            ('submenu_geometry.height', self.assertEqual, lambda: submenu_geometry.height, lambda: painted.height),
            ('menu_geometry.separators', self.assertEqual, lambda: menu_geometry.separators, lambda: painted.separators),
            ('submenu_geometry.separators', self.assertEqual, lambda: submenu_geometry.separators, lambda: painted.separators),
        ))


class TwoPixelRegressionTests(unittest.TestCase):
    """The popup that measured two pixels wide because nothing was visible."""

    def test_menu_with_all_items_invisible_reports_zero_not_a_sliver(self):
        menu = Menu(
            "File",
            [Action("Open"), SEPARATOR, Action("Close"), Checkable("Files")],
        )
        geometry = menu.geometry(24, 200, visible=lambda item: False)
        assert_rows(self, (
            ('geometry', self.assertEqual, lambda: geometry, lambda: MenuGeometry(0, 0, 0, 0, REASON_ALL_ITEMS_INVISIBLE)),
            ('geometry.width', self.assertEqual, lambda: geometry.width, lambda: 0),
            ('geometry.height', self.assertEqual, lambda: geometry.height, lambda: 0),
            ('geometry.width #2', self.assertNotEqual, lambda: geometry.width, lambda: 2),
            ('geometry.reason', self.assertEqual, lambda: geometry.reason, lambda: "all_items_invisible"),
        ))

    def test_all_invisible_submenu_reports_zero_too(self):
        submenu = Submenu("Recent", [Action("a.txt"), SEPARATOR, Action("b.txt")])
        geometry = submenu.geometry(24, 200, visible=lambda item: False)
        self.assertEqual((geometry.width, geometry.height), (0, 0))
        self.assertEqual(geometry.reason, REASON_ALL_ITEMS_INVISIBLE)

    def test_zero_geometry_says_which_zero_it_is(self):
        empty = Menu("File", []).geometry(24, 200)
        hidden = Menu("File", [Action("Open")]).geometry(
            24, 200, visible=lambda item: False)
        self.assertEqual(empty.reason, REASON_NO_VISIBLE_ITEMS)
        self.assertEqual(hidden.reason, REASON_ALL_ITEMS_INVISIBLE)
        self.assertTrue(empty.is_zero and hidden.is_zero)
        self.assertFalse(hidden.is_drawable)


class AcceleratorIndexTests(unittest.TestCase):
    def _menu(self):
        return Menu(
            "Edit",
            [
                Action("Open", "Ctrl+O"),
                Action("Save", "Shift+Ctrl+S"),
                Separator(),
                Checkable("Word Wrap", True, "Ctrl+W"),
                Submenu("More", [Action("Find", "F5"), Action("Delete", "Shift+Delete")]),
                Action("Quit", "Ctrl+Q", enabled=False),
            ],
        )

    def test_index_keys_are_canonical_and_ordered(self):
        index = self._menu().accelerators()
        self.assertEqual(
            index.keys(),
            ("ctrl+o", "ctrl+shift+s", "ctrl+w", "f5", "shift+delete", "ctrl+q"),
        )
        self.assertEqual(len(index), 6)

    def test_find_is_case_insensitive_on_the_modifier(self):
        menu = self._menu()
        for query in ("Ctrl+O", "ctrl+o", "CTRL+O", "CtRl+O"):
            with self.subTest(query=query):
                self.assertEqual(menu.find(query).label, "Open")

    def test_find_is_case_insensitive_on_named_keys(self):
        menu = self._menu()
        self.assertEqual(menu.find("shift+DELETE").label, "Delete")
        self.assertEqual(menu.find("SHIFT+Delete").label, "Delete")

    def test_find_ignores_modifier_order(self):
        menu = self._menu()
        self.assertEqual(menu.find("ctrl+shift+s").label, "Save")
        self.assertEqual(menu.find("shift+ctrl+s").label, "Save")

    def test_find_indexes_nested_submenu_items(self):
        self.assertEqual(self._menu().find("f5").label, "Find")

    def test_find_unknown_or_illegal_returns_none(self):
        menu = self._menu()
        assert_one_rows(self, (
            ('menu.find("Ctrl+Z")', self.assertIsNone, lambda: menu.find("Ctrl+Z")),
            ('menu.find("O")', self.assertIsNone, lambda: menu.find("O")),
            ('menu.find("")', self.assertIsNone, lambda: menu.find("")),
            ('menu.find(None)', self.assertIsNone, lambda: menu.find(None)),
        ))

    def test_index_contains_and_get(self):
        index = self._menu().accelerators()
        assert_rows(self, (
            ('"CTRL+Q"', self.assertIn, lambda: "CTRL+Q", lambda: index),
            ('"Ctrl+Z"', self.assertNotIn, lambda: "Ctrl+Z", lambda: index),
            ('"O"', self.assertNotIn, lambda: "O", lambda: index),
            ('index.get("ctrl+q").enabled', self.assertEqual, lambda: index.get("ctrl+q").enabled, lambda: False),
        ))
        self.assertIsNone(index.get("ctrl+z"))
        self.assertEqual(index.find("f5").label, "Find")

    def test_index_items_keep_declaration_order(self):
        pairs = self._menu().accelerators().items()
        self.assertEqual(
            [label for label, _ in pairs],
            ["ctrl+o", "ctrl+shift+s", "ctrl+w", "f5", "shift+delete", "ctrl+q"],
        )
        self.assertEqual(pairs[0][1].label, "Open")


class ShellMenuShapeTests(unittest.TestCase):
    """The approved top-bar menus, described as data rather than widgets."""

    def test_file_menu_shape_matches_the_shell_menu(self):
        # ShellMenuPopupSet.qml: Open Files, Close Files, separator, Go Home.
        menu = Menu(
            "File",
            (
                Action("Open Files", "Ctrl+O"),
                Action("Close Files", "Ctrl+W", enabled=False),
                Separator(),
                Action("Go Home"),
            ),
        )
        self.assertEqual(menu.labels(), ("Open Files", "Close Files", "Go Home"))
        geometry = menu.geometry(24, 200, separator_height=9)
        self.assertEqual((geometry.rows, geometry.separators), (3, 1))
        self.assertEqual(geometry.height, 3 * 24 + 9)

    def test_window_menu_shape_keeps_the_checkable_state(self):
        menu = Menu(
            "Window",
            (Checkable("Files", True), Separator(), Action("Close Files")),
        )
        first = menu.items[0]
        self.assertIsInstance(first, Checkable)
        self.assertTrue(first.checked)
        self.assertEqual(menu.geometry(24, 200).rows, 2)

    def test_six_approved_menu_names_are_unique_and_accepted(self):
        names = ("File", "Edit", "View", "Go", "Window", "Help")
        menus = [Menu(name, (Action("First"), Action("Second"))) for name in names]
        self.assertEqual([menu.name for menu in menus], list(names))
        self.assertEqual(len({menu.name for menu in menus}), 6)


class OrderingStabilityTests(unittest.TestCase):
    def test_labels_keep_declaration_order_and_skip_separators(self):
        menu = Menu(
            "File",
            [Action("Open"), Separator(), Action("Close"), Submenu("More", [Action("x")])],
        )
        self.assertEqual(menu.labels(), ("Open", "Close", "More"))

    def test_items_are_never_reordered(self):
        items = [Action("Z"), Action("A"), SEPARATOR, Action("M")]
        menu = Menu("File", items)
        self.assertEqual(menu.items, tuple(items))
        self.assertEqual(menu.labels(), ("Z", "A", "M"))

    def test_repeated_measurement_is_stable(self):
        menu = Menu("File", [Action("Open"), SEPARATOR, Action("Close")])
        first = menu.geometry(24, 200, separator_height=9)
        second = menu.geometry(24, 200, separator_height=9)
        self.assertEqual(first, second)

    def test_index_order_is_stable_across_calls(self):
        menu = Menu("Edit", [Action("A", "Ctrl+A"), Action("B", "Ctrl+B")])
        # Oracle: declaration order, as a literal.  dict_keys compare
        # order-insensitively, so the old self-comparison also could not see
        # a reordered index.
        self.assertEqual(menu.accelerators().keys(), ("ctrl+a", "ctrl+b"))
        self.assertEqual([item.label for _, item in menu.accelerators().items()],
                         ["A", "B"])


if __name__ == "__main__":
    unittest.main()
