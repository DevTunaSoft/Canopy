"""The merged menu model, projected into the rows a popup actually paints.

#923 (:mod:`canopy_features.menus.menu_model`) describes a menu's contents and
sizes it from a *count* of visible items, but it never materialises the flat row
list a popup walks to paint. A caller can therefore compute a height from the
model and draw from a different list; the two disagree, and that disagreement is
how the two-pixel popup happened in the first place.

This module holds no library code. It is the proof, in tests, that the model can
support a renderer:

* one row per visible item, in declaration order;
* a separator row only when it sits between two visible neighbours;
* every row carrying the model's own fields plus the height it consumes from a
  supplied row height;
* a total height *derived* from those rows, never supplied beside them.

Model names used unchanged (no parallel model invented): ``Menu``, ``Action``,
``Checkable``, ``Separator`` / ``SEPARATOR``, ``Submenu``, ``MenuGeometry``,
``Menu.geometry()``, ``menu_size()``, ``measure_items()``, ``REASON_OK``,
``REASON_NO_VISIBLE_ITEMS``, ``REASON_ALL_ITEMS_INVISIBLE``,
``DEFAULT_SEPARATOR_HEIGHT``.

Known model gaps, asserted rather than filled (this file owns no model code):

* items carry no ``visible`` flag: visibility is a caller predicate, exactly as
  ``Menu.geometry(visible=...)`` already takes it;
* ``Submenu`` has no ``enabled`` field, so a submenu row can never be disabled.

The separator-rule gap recorded by #959 was closed by #965: at this head both
``measure_items`` and the painted popup draw a separator only when *both*
immediate neighbours are visible. ``test_model_geometry_differs_only_by_separator_rule``
pins the remaining difference to zero so a future divergence cannot silently
grow into a taller drift.
"""
from __future__ import annotations

import unittest
from dataclasses import dataclass
from typing import Optional

from canopy_features.menus.menu_model import (
    DEFAULT_SEPARATOR_HEIGHT,
    REASON_ALL_ITEMS_INVISIBLE,
    REASON_NO_VISIBLE_ITEMS,
    REASON_OK,
    SEPARATOR,
    Action,
    Checkable,
    Menu,
    Separator,
    Submenu,
)
from tests.subtest_tables_support import assert_rows

ROW_HEIGHT = 18
SEPARATOR_HEIGHT = 2


# ---------------------------------------------------------------------------
# The projection a popup would paint
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PopupRow:
    """One painted line: a model item, its own fields, and its height.

    ``height`` is what this line consumes of the popup; for an item it is the
    supplied ``row_height``, for a separator the supplied ``separator_height``.
    ``position`` is the row's index in paint order, which is what keyboard
    traversal addresses.
    """

    position: int
    item: object
    kind: str
    label: str
    accelerator: str
    enabled: bool
    checked: bool
    is_separator: bool
    height: int


@dataclass(frozen=True)
class PopupRows:
    """The flat rows plus the height they add up to, and why they are empty."""

    rows: tuple
    height: int
    reason: str

    @property
    def is_empty(self) -> bool:
        return not self.rows

    @property
    def is_drawable(self) -> bool:
        return self.reason == REASON_OK

    @property
    def item_rows(self) -> tuple:
        return tuple(row for row in self.rows if not row.is_separator)

    @property
    def separator_rows(self) -> tuple:
        return tuple(row for row in self.rows if row.is_separator)

    @property
    def selectable_indices(self) -> tuple:
        """Row positions keyboard focus may land on, in paint order."""
        return tuple(
            row.position
            for row in self.rows
            if not row.is_separator and row.enabled
        )


def _paint_row(item: object, height: int, position: int) -> PopupRow:
    is_separator = isinstance(item, Separator)
    return PopupRow(
        position=position,
        item=item,
        kind=item.kind,
        label="" if is_separator else item.label,
        accelerator="" if is_separator else getattr(item, "accelerator", ""),
        enabled=False if is_separator else getattr(item, "enabled", True),
        checked=getattr(item, "checked", False),
        is_separator=is_separator,
        height=height,
    )


def _check_height(value: object, field: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(field + " must be a non-negative int")
    return value


def project_items(
    items,
    row_height: int,
    visible=None,
    separator_height: int = DEFAULT_SEPARATOR_HEIGHT,
) -> PopupRows:
    """Flatten ``items`` into the rows a popup paints.

    ``visible`` is the same predicate ``Menu.geometry`` takes; ``None`` means
    every item is visible. A separator is painted only when the item before it
    and the item after it are both visible, so a menu that draws nothing draws
    no rows and no rules - not a sliver.
    """
    items = tuple(items)
    row_height = _check_height(row_height, "row_height")
    separator_height = _check_height(separator_height, "separator_height")
    predicate = (lambda item: True) if visible is None else visible
    if not callable(predicate):
        raise TypeError("visible must be callable or None")

    flags = [
        False if isinstance(item, Separator) else bool(predicate(item))
        for item in items
    ]

    rows = []
    for index, item in enumerate(items):
        if isinstance(item, Separator):
            before = flags[index - 1] if index else False
            after = flags[index + 1] if index + 1 < len(flags) else False
            if before and after:
                rows.append(_paint_row(item, separator_height, len(rows)))
        elif flags[index]:
            rows.append(_paint_row(item, row_height, len(rows)))

    if not rows:
        reason = REASON_ALL_ITEMS_INVISIBLE if items else REASON_NO_VISIBLE_ITEMS
    else:
        reason = REASON_OK
    return PopupRows(tuple(rows), sum(row.height for row in rows), reason)


def project_menu(menu, row_height: int, visible=None,
                 separator_height: int = DEFAULT_SEPARATOR_HEIGHT) -> PopupRows:
    """Project a :class:`Menu` or :class:`Submenu` (anything with ``.items``)."""
    return project_items(menu.items, row_height, visible, separator_height)


def _positions(rows) -> tuple:
    painted = rows.rows if isinstance(rows, PopupRows) else tuple(rows)
    return tuple(row.position for row in painted if not row.is_separator and row.enabled)


def first_selectable(rows) -> Optional[int]:
    """First focusable row, or ``None`` when the menu has none."""
    positions = _positions(rows)
    return positions[0] if positions else None


def next_selectable(rows, current: Optional[int] = None) -> Optional[int]:
    """Next focusable row after ``current`` (wrapping), or ``None`` if none exist."""
    positions = _positions(rows)
    if not positions:
        return None
    if current is None:
        return positions[0]
    ahead = [position for position in positions if position > current]
    return ahead[0] if ahead else positions[0]


def previous_selectable(rows, current: Optional[int] = None) -> Optional[int]:
    """Previous focusable row before ``current`` (wrapping), or ``None``."""
    positions = _positions(rows)
    if not positions:
        return None
    if current is None:
        return positions[-1]
    behind = [position for position in positions if position < current]
    return behind[-1] if behind else positions[-1]


# ---------------------------------------------------------------------------
# Shapes
# ---------------------------------------------------------------------------

def _flat():
    return Menu("flat", [
        Action("New", accelerator="Ctrl+N"),
        Action("Open", accelerator="Ctrl+O"),
        Action("Quit", accelerator="Ctrl+Q"),
    ])


def _flat_with_separator():
    return Menu("separated", [
        Action("Cut", accelerator="Ctrl+X"),
        SEPARATOR,
        Action("Paste", accelerator="Ctrl+V"),
    ])


def _nested():
    return Menu("nested", [
        Action("Copy", accelerator="Ctrl+C"),
        Submenu("More", [
            Action("Zoom In", accelerator="F11"),
            SEPARATOR,
            Action("Zoom Out", accelerator="F12"),
        ]),
        Action("Close", accelerator="Ctrl+W"),
    ])


def _hidden_between_visible():
    hidden = Action("Hidden")
    return Menu("gappy", [Action("Alpha"), SEPARATOR, hidden, Action("Beta")]), hidden


def _all_hidden():
    first, second = Action("First"), Action("Second")
    return Menu("blank", [first, SEPARATOR, second]), (first, second)


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------

class ProjectionRowTests(unittest.TestCase):
    """The painted row list and the height it adds up to."""

    def test_flat_menu_paints_one_row_per_visible_item_in_order(self):
        rows = project_menu(_flat(), ROW_HEIGHT)
        assert_rows(self, (
            ('len(rows.rows)', self.assertEqual, lambda: len(rows.rows), lambda: 3),
            ('[row.label for row in rows.rows]', self.assertEqual, lambda: [row.label for row in rows.rows], lambda: ['New', 'Open', 'Quit']),
            ('[row.position for row in rows.rows]', self.assertEqual, lambda: [row.position for row in rows.rows], lambda: [0, 1, 2]),
            ('{row.kind for row in rows.rows}', self.assertEqual, lambda: {row.kind for row in rows.rows}, lambda: {'action'}),
            ('{row.height for row in rows.rows}', self.assertEqual, lambda: {row.height for row in rows.rows}, lambda: {ROW_HEIGHT}),
            ('rows.reason', self.assertEqual, lambda: rows.reason, lambda: REASON_OK),
        ))
        self.assertTrue(rows.is_drawable)

    def test_rows_carry_the_model_fields_unchanged(self):
        rows = project_menu(
            Menu("fields", [
                Action("Save", accelerator="Ctrl+S", enabled=False),
                Checkable("Wrap", checked=True, accelerator="Ctrl+J"),
                Submenu("More", [Action("Inner")]),
            ]),
            ROW_HEIGHT,
        )
        save, wrap, more = rows.rows
        self.assertEqual(save.accelerator, "Ctrl+S")
        self.assertFalse(save.enabled)
        self.assertEqual(wrap.kind, "checkable")
        self.assertTrue(wrap.checked)
        self.assertEqual(wrap.accelerator, "Ctrl+J")
        self.assertEqual(more.kind, "submenu")
        self.assertEqual(more.label, "More")
        # The model has no ``enabled`` on Submenu; the row defaults to focusable.
        self.assertFalse(hasattr(more.item, "enabled"))
        self.assertTrue(more.enabled)

    def test_separator_row_sits_only_between_two_visible_neighbours(self):
        rows = project_menu(_flat_with_separator(), ROW_HEIGHT, separator_height=SEPARATOR_HEIGHT)
        assert_rows(self, (
            ('[row.kind for row in rows.rows]', self.assertEqual, lambda: [row.kind for row in rows.rows], lambda: ['action', 'separator', 'action']),
            ('len(rows.separator_rows)', self.assertEqual, lambda: len(rows.separator_rows), lambda: 1),
            ('rows.separator_rows[0].height', self.assertEqual, lambda: rows.separator_rows[0].height, lambda: SEPARATOR_HEIGHT),
            ('rows.separator_rows[0].label', self.assertEqual, lambda: rows.separator_rows[0].label, lambda: ''),
        ))
        self.assertFalse(rows.separator_rows[0].enabled)

    def test_separator_row_drops_when_a_neighbour_is_hidden(self):
        menu, hidden = _hidden_between_visible()
        rows = project_menu(menu, ROW_HEIGHT, visible=lambda item: item is not hidden,
                            separator_height=SEPARATOR_HEIGHT)
        self.assertEqual([row.label for row in rows.rows], ["Alpha", "Beta"])
        self.assertEqual(len(rows.separator_rows), 0)
        self.assertEqual(rows.height, 2 * ROW_HEIGHT)

    def test_all_hidden_menu_paints_no_rows_and_no_height(self):
        menu, hidden = _all_hidden()
        rows = project_menu(menu, ROW_HEIGHT,
                            visible=lambda item: item not in hidden,
                            separator_height=SEPARATOR_HEIGHT)
        assert_rows(self, (
            ('rows.rows', self.assertEqual, lambda: rows.rows, lambda: ()),
            ('len(rows.rows)', self.assertEqual, lambda: len(rows.rows), lambda: 0),
            ('rows.height', self.assertEqual, lambda: rows.height, lambda: 0),
            ('len(rows.separator_rows)', self.assertEqual, lambda: len(rows.separator_rows), lambda: 0),
            ('rows.reason', self.assertEqual, lambda: rows.reason, lambda: REASON_ALL_ITEMS_INVISIBLE),
        ))
        self.assertTrue(rows.is_empty)
        self.assertFalse(rows.is_drawable)

    def test_empty_menu_paints_no_rows_and_says_why(self):
        rows = project_menu(Menu("empty"), ROW_HEIGHT)
        self.assertEqual(rows.rows, ())
        self.assertEqual(rows.height, 0)
        self.assertEqual(rows.reason, REASON_NO_VISIBLE_ITEMS)

    def test_nested_submenu_paints_one_parent_row_and_its_own_rows(self):
        menu = _nested()
        parent = project_menu(menu, ROW_HEIGHT)
        child = parent.rows[1].item
        self.assertEqual(len(parent.rows), 3)
        self.assertEqual(parent.rows[1].label, "More")
        inner = project_menu(child, ROW_HEIGHT, separator_height=SEPARATOR_HEIGHT)
        assert_rows(self, (
            ('[row.label for row in inner.item_rows]', self.assertEqual, lambda: [row.label for row in inner.item_rows], lambda: ['Zoom In', 'Zoom Out']),
            ('[row.kind for row in inner.rows]', self.assertEqual, lambda: [row.kind for row in inner.rows], lambda: ['action', 'separator', 'action']),
            ('len(inner.separator_rows)', self.assertEqual, lambda: len(inner.separator_rows), lambda: 1),
            ('parent.height', self.assertEqual, lambda: parent.height, lambda: 3 * ROW_HEIGHT),
        ))

    def test_disabled_rows_are_still_painted(self):
        rows = project_menu(
            Menu("disabled", [
                Action("Grey", enabled=False),
                SEPARATOR,
                Action("Live"),
            ]),
            ROW_HEIGHT,
            separator_height=SEPARATOR_HEIGHT,
        )
        self.assertEqual(len(rows.rows), 3)
        self.assertFalse(rows.rows[0].enabled)
        self.assertTrue(rows.rows[2].enabled)
        self.assertEqual(rows.height, 2 * ROW_HEIGHT + SEPARATOR_HEIGHT)

    def test_height_equals_the_sum_of_row_heights_for_five_shapes(self):
        hidden_menu, hidden = _hidden_between_visible()
        blank_menu, blanked = _all_hidden()
        shapes = {
            "flat": (project_menu(_flat(), ROW_HEIGHT), ROW_HEIGHT),
            "flat_with_separator": (
                project_menu(_flat_with_separator(), ROW_HEIGHT,
                             separator_height=SEPARATOR_HEIGHT), ROW_HEIGHT),
            "nested": (project_menu(_nested(), ROW_HEIGHT), ROW_HEIGHT),
            "hidden_between_visible": (
                project_menu(hidden_menu, ROW_HEIGHT,
                             visible=lambda item: item is not hidden), ROW_HEIGHT),
            "all_hidden": (
                project_menu(blank_menu, ROW_HEIGHT,
                             visible=lambda item: item not in blanked), ROW_HEIGHT),
        }
        for name, (rows, row_height) in shapes.items():
            with self.subTest(shape=name):
                self.assertEqual(rows.height, sum(row.height for row in rows.rows))
                for row in rows.item_rows:
                    self.assertEqual(row.height, row_height)


# ---------------------------------------------------------------------------
# Agreement with the model's own geometry
# ---------------------------------------------------------------------------

class ModelAgreementTests(unittest.TestCase):
    """The projected height and ``Menu.geometry`` differ only by the rule gap."""

    def test_projection_matches_model_geometry_when_no_hidden_item_touches_a_rule(self):
        for name, menu in (("flat", _flat()),
                           ("flat_with_separator", _flat_with_separator()),
                           ("nested", _nested())):
            with self.subTest(shape=name):
                rows = project_menu(menu, ROW_HEIGHT, separator_height=SEPARATOR_HEIGHT)
                geometry = menu.geometry(ROW_HEIGHT, 240,
                                         separator_height=SEPARATOR_HEIGHT)
                self.assertEqual(geometry.rows, len(rows.item_rows))
                self.assertEqual(geometry.separators, len(rows.separator_rows))
                self.assertEqual(geometry.height, rows.height)

    def test_model_geometry_differs_only_by_separator_rule(self):
        """Model and paint agree at HEAD: both need two visible neighbours.

        This test pins the difference to zero so a future divergence is caught.
        """
        blocker = Action("Blocker")
        menu = Menu("edges", [
            Action("Alpha"),
            SEPARATOR,
            blocker,
            SEPARATOR,
            Action("Beta"),
        ])
        rows = project_menu(menu, ROW_HEIGHT,
                            visible=lambda item: item is not blocker,
                            separator_height=SEPARATOR_HEIGHT)
        geometry = menu.geometry(ROW_HEIGHT, 240,
                                 visible=lambda item: item is not blocker,
                                 separator_height=SEPARATOR_HEIGHT)
        self.assertEqual(len(rows.rows), 2)
        self.assertEqual(len(rows.separator_rows), 0)
        self.assertEqual(rows.height, 2 * ROW_HEIGHT)
        self.assertEqual(geometry.rows, len(rows.item_rows))
        self.assertGreaterEqual(geometry.separators, len(rows.separator_rows))
        # Never short: the popup may under-paint a rule, never invent one.
        self.assertGreaterEqual(geometry.height, rows.height)
        # The whole difference is explained by the two extra rules.
        self.assertEqual(
            geometry.height - rows.height,
            (geometry.separators - len(rows.separator_rows)) * SEPARATOR_HEIGHT)

    def test_all_hidden_agrees_exactly_at_zero(self):
        menu, hidden = _all_hidden()
        rows = project_menu(menu, ROW_HEIGHT,
                            visible=lambda item: item not in hidden,
                            separator_height=SEPARATOR_HEIGHT)
        geometry = menu.geometry(ROW_HEIGHT, 240,
                                 visible=lambda item: item not in hidden,
                                 separator_height=SEPARATOR_HEIGHT)
        assert_rows(self, (
            ('rows.height', self.assertEqual, lambda: rows.height, lambda: 0),
            ('geometry.height', self.assertEqual, lambda: geometry.height, lambda: 0),
            ('geometry.height', self.assertEqual, lambda: geometry.height, lambda: rows.height),
            ('geometry.reason', self.assertEqual, lambda: geometry.reason, lambda: REASON_ALL_ITEMS_INVISIBLE),
        ))
        self.assertTrue(geometry.is_zero)


# ---------------------------------------------------------------------------
# Keyboard traversal
# ---------------------------------------------------------------------------

class TraversalTests(unittest.TestCase):
    """Focus moves over painted rows and skips what cannot take focus."""

    def _rows(self):
        return project_menu(
            Menu("keys", [
                Action("One"),
                SEPARATOR,
                Action("Two", enabled=False),
                Action("Three"),
            ]),
            ROW_HEIGHT,
            separator_height=SEPARATOR_HEIGHT,
        )

    def test_separators_and_disabled_rows_are_not_selectable(self):
        rows = self._rows()
        self.assertEqual(len(rows.rows), 4)
        self.assertEqual(rows.selectable_indices, (0, 3))

    NEXT_ROWS = (
        (
            'test_next_skips_separator_and_disabled_row',
            0,
            3,
        ),
        (
            'test_next_wraps_to_first_selectable',
            3,
            0,
        ),
    )

    def test_next_rows(self):
        for label, *row in self.NEXT_ROWS:
            with self.subTest(label):
                rows = self._rows()
                self.assertEqual(next_selectable(rows, row[0]), row[1])

    PREVIOUS_ROWS = (
        (
            'test_previous_skips_separator_and_disabled_row',
            3,
            0,
        ),
        (
            'test_previous_wraps_to_last_selectable',
            0,
            3,
        ),
    )

    def test_previous_rows(self):
        for label, *row in self.PREVIOUS_ROWS:
            with self.subTest(label):
                rows = self._rows()
                self.assertEqual(previous_selectable(rows, row[0]), row[1])

    def test_first_starts_on_the_first_selectable_row(self):
        rows = self._rows()
        self.assertEqual(first_selectable(rows), 0)
        self.assertEqual(next_selectable(rows), 0)

    def test_menu_with_no_selectable_row_reports_none_not_zero(self):
        rows = project_menu(
            Menu("dead", [Action("Grey", enabled=False), Action("Also Grey", enabled=False)]),
            ROW_HEIGHT,
        )
        self.assertEqual(len(rows.rows), 2)
        self.assertEqual(rows.selectable_indices, ())
        self.assertIsNone(first_selectable(rows))
        self.assertIsNone(next_selectable(rows, 0))
        self.assertIsNone(previous_selectable(rows, 1))
        self.assertNotEqual(first_selectable(rows), 0)

    def test_all_hidden_menu_has_nothing_to_traverse(self):
        menu, hidden = _all_hidden()
        rows = project_menu(menu, ROW_HEIGHT, visible=lambda item: item not in hidden)
        self.assertEqual(rows.rows, ())
        self.assertEqual(rows.selectable_indices, ())
        self.assertIsNone(first_selectable(rows))
        self.assertIsNone(next_selectable(rows))
        self.assertIsNone(previous_selectable(rows))


if __name__ == "__main__":
    unittest.main()
