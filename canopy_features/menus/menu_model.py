"""Compositor-free model of a shell menu: contents, legality and geometry.

The top-bar menus in ``prototype/classic/ShellMenuPopupSet.qml`` are drawn from
a ``Menu`` element whose popup size is measured from the widgets that already
exist. Nothing described a menu's contents on its own, so a popup measured
while its items were still invisible collapsed to a two-pixel sliver.

This module is that description. A :class:`Menu` is a name and an ordered list
of :class:`Action`, :class:`Separator`, :class:`Submenu` and :class:`Checkable`
items, bounded the way the shell needs it (three nesting levels, 64 items) and
rejected with a named code when it is not. It also owns the geometry contract
the popup lacks: given a row height, a width and a count of visible items it
returns the size a menu needs, counting a separator at its own height only
where both neighbouring rows are visible - the only place a popup can paint a
rule - and it returns zero, with a named reason, when nothing is visible
instead of a sliver.

It imports no Qt, reads no QML, opens no window, starts nothing and touches no
compositor, so a menu can be proven offscreen. Honest limit: this proves the
model, not the painted popup. The compiled shell must build its menus from the
same items and pass the same visibility for the measured size to match what is
drawn.
"""
from __future__ import annotations

import re
from collections.abc import Iterable as IterableABC
from collections.abc import Iterator as IteratorABC
from dataclasses import dataclass
from typing import Callable, ClassVar, Iterable, Optional, Sequence, Tuple, Union

CONTRACT_VERSION = 1

# Bounds. ``MAX_DEPTH`` counts the top-level menu as depth 1, so a submenu's
# own items are depth 2 and a submenu inside that is depth 3.
MAX_DEPTH = 3
MAX_ITEMS = 64
MAX_LABEL_BYTES = 64
MAX_NAME_LENGTH = 64
MAX_ACCELERATOR_LENGTH = 32

# Rejection codes. Every rejection carries one of these on ``MenuModelError``.
CODE_MENU_NAME_EMPTY = "menu_name_empty"
CODE_MENU_NAME_INVALID = "menu_name_invalid"
CODE_DUPLICATE_ACCELERATOR = "duplicate_accelerator"
CODE_INVALID_ACCELERATOR = "invalid_accelerator"
CODE_LABEL_EMPTY = "label_empty"
CODE_LABEL_INVALID = "label_invalid"
CODE_LABEL_TOO_LONG = "label_too_long"
CODE_SEPARATOR_AT_EDGE = "separator_at_edge"
CODE_ADJACENT_SEPARATORS = "adjacent_separators"
CODE_SUBMENU_EMPTY = "submenu_empty"
CODE_NESTING_TOO_DEEP = "nesting_too_deep"
CODE_ITEM_LIMIT_EXCEEDED = "item_limit_exceeded"

REJECTION_CODES: Tuple[str, ...] = (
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
)

# Geometry reasons. A menu that draws nothing reports zero *and* says why.
REASON_OK = "ok"
REASON_NO_VISIBLE_ITEMS = "no_visible_items"
REASON_ALL_ITEMS_INVISIBLE = "all_items_invisible"

GEOMETRY_REASONS: Tuple[str, ...] = (
    REASON_OK,
    REASON_NO_VISIBLE_ITEMS,
    REASON_ALL_ITEMS_INVISIBLE,
)

# A separator is a hairline of its own; callers with a measured hairline pass
# ``separator_height=`` and never rely on this default.
DEFAULT_SEPARATOR_HEIGHT = 1

MODIFIERS: Tuple[str, ...] = ("Ctrl", "Alt", "Shift", "Meta")
_MODIFIER_LOOKUP = {name.lower(): name for name in MODIFIERS}

_FUNCTION_KEY = re.compile(r"[Ff](?:[1-9]|[1-2][0-9]|3[0-5])\Z")
_SINGLE_KEY = re.compile(r"[A-Za-z0-9]\Z")
_NAMED_KEYS = frozenset({
    "Delete", "Insert", "Home", "End", "PageUp", "PageDown", "Escape",
    "Tab", "Space", "Backspace", "Return", "Enter",
    "Up", "Down", "Left", "Right",
})
_NAMED_LOOKUP = {name.lower(): name for name in _NAMED_KEYS}


class MenuModelError(ValueError):
    """A menu shape the shell must not draw.

    ``code`` is one of the ``CODE_*`` constants in this module; ``detail`` is
    a short human-readable note and never part of the contract.
    """

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        message = code if not detail else code + ": " + detail
        super().__init__(message)


# ---------------------------------------------------------------------------
# Accelerators
# ---------------------------------------------------------------------------

def normalize_accelerator(accelerator: object) -> str:
    """Return the canonical spelling of ``accelerator`` or reject it.

    Legal shapes are a modifier chord (``Ctrl+O``, ``Shift+Delete``) or a bare
    function key (``F5``). A bare letter or digit is rejected: it would fire on
    plain typing. Modifiers are aliased case-insensitively and emitted in a
    fixed ``Ctrl, Alt, Shift, Meta`` order so two spellings of the same chord
    compare equal.
    """
    if type(accelerator) is not str:
        raise MenuModelError(CODE_INVALID_ACCELERATOR, "not a string")
    if not accelerator or len(accelerator) > MAX_ACCELERATOR_LENGTH:
        raise MenuModelError(CODE_INVALID_ACCELERATOR, "empty or oversized")
    if any(not char.isprintable() or char.isspace() for char in accelerator):
        raise MenuModelError(CODE_INVALID_ACCELERATOR, "non-printable or space")

    parts = accelerator.split("+")
    if len(parts) < 2:
        # Bare key: only a function key is a legal accelerator on its own.
        key = parts[0]
        if _FUNCTION_KEY.match(key):
            return key.upper()
        raise MenuModelError(
            CODE_INVALID_ACCELERATOR, "bare key is not a legal accelerator")

    key_token = parts[-1]
    modifier_tokens = parts[:-1]
    if any(not token for token in parts):
        raise MenuModelError(CODE_INVALID_ACCELERATOR, "empty token")
    if len(modifier_tokens) > len(MODIFIERS):
        raise MenuModelError(CODE_INVALID_ACCELERATOR, "too many modifiers")

    modifiers = []
    for token in modifier_tokens:
        canonical = _MODIFIER_LOOKUP.get(token.lower())
        if canonical is None:
            raise MenuModelError(
                CODE_INVALID_ACCELERATOR, "unknown modifier %r" % (token,))
        if canonical in modifiers:
            raise MenuModelError(CODE_INVALID_ACCELERATOR, "duplicate modifier")
        modifiers.append(canonical)

    if _FUNCTION_KEY.match(key_token):
        key = key_token.upper()
    elif _SINGLE_KEY.match(key_token):
        key = key_token.upper()
    elif key_token.lower() in _NAMED_LOOKUP:
        key = _NAMED_LOOKUP[key_token.lower()]
    else:
        raise MenuModelError(
            CODE_INVALID_ACCELERATOR, "unknown key %r" % (key_token,))

    ordered = [name for name in MODIFIERS if name in modifiers]
    return "+".join(ordered + [key])


def accelerator_key(accelerator: object) -> str:
    """Return the case-folded index key for an accelerator (or ``""``)."""
    try:
        return normalize_accelerator(accelerator).lower()
    except MenuModelError:
        return ""


# ---------------------------------------------------------------------------
# Field checks
# ---------------------------------------------------------------------------

def _label_bytes(label: str) -> int:
    return len(label.encode("utf-8"))


def _check_label(label: object) -> str:
    if type(label) is not str:
        raise MenuModelError(CODE_LABEL_EMPTY, "label is not a string")
    if not label.strip():
        raise MenuModelError(CODE_LABEL_EMPTY)
    if any(not char.isprintable() for char in label):
        raise MenuModelError(CODE_LABEL_INVALID, "non-printable character")
    if _label_bytes(label) > MAX_LABEL_BYTES:
        raise MenuModelError(
            CODE_LABEL_TOO_LONG,
            "%d bytes exceeds %d" % (_label_bytes(label), MAX_LABEL_BYTES))
    return label


def _check_name(name: object) -> str:
    if type(name) is not str:
        raise MenuModelError(CODE_MENU_NAME_EMPTY, "name is not a string")
    if not name.strip():
        raise MenuModelError(CODE_MENU_NAME_EMPTY)
    if len(name) > MAX_NAME_LENGTH:
        raise MenuModelError(CODE_MENU_NAME_INVALID, "name is too long")
    if any(not char.isprintable() for char in name):
        raise MenuModelError(CODE_MENU_NAME_INVALID, "non-printable character")
    return name


def _check_flag(value: object, field: str) -> bool:
    if type(value) is not bool:
        raise TypeError(field + " must be a bool")
    return value


def _check_accelerator(value: object) -> str:
    if type(value) is not str:
        raise MenuModelError(CODE_INVALID_ACCELERATOR, "not a string")
    return "" if value == "" else normalize_accelerator(value)


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Action:
    """A command: a label, an optional accelerator and an enabled flag."""

    label: str
    accelerator: str = ""
    enabled: bool = True

    kind: ClassVar[str] = "action"

    def __post_init__(self) -> None:
        _check_label(self.label)
        _check_flag(self.enabled, "enabled")
        object.__setattr__(self, "accelerator", _check_accelerator(self.accelerator))


@dataclass(frozen=True)
class Checkable:
    """A toggle: a label and the checked state it is drawn with."""

    label: str
    checked: bool = False
    accelerator: str = ""
    enabled: bool = True

    kind: ClassVar[str] = "checkable"

    def __post_init__(self) -> None:
        _check_label(self.label)
        _check_flag(self.checked, "checked")
        _check_flag(self.enabled, "enabled")
        object.__setattr__(self, "accelerator", _check_accelerator(self.accelerator))


@dataclass(frozen=True)
class Separator:
    """A divider between items. It has no label and never an accelerator."""

    kind: ClassVar[str] = "separator"


@dataclass(frozen=True)
class Submenu:
    """A labelled item that opens its own bounded item list."""

    label: str
    items: Sequence["MenuItem"] = ()

    kind: ClassVar[str] = "submenu"

    def __post_init__(self) -> None:
        _check_label(self.label)
        items = _as_items(self.items)
        object.__setattr__(self, "items", items)
        if not items:
            raise MenuModelError(CODE_SUBMENU_EMPTY, "submenu %r" % (self.label,))
        # Depth is only knowable from the parent, so nesting is enforced there.
        _validate_items(items, depth=1)

    def geometry(
        self,
        row_height: int,
        width: int,
        visible: Optional[Callable[[object], bool]] = None,
        separator_height: int = DEFAULT_SEPARATOR_HEIGHT,
    ) -> "MenuGeometry":
        """Size the submenu's own popup, from its items alone."""
        return measure_items(self.items, row_height, width, visible, separator_height)


SEPARATOR = Separator()

MenuItem = Union[Action, Checkable, Separator, Submenu]

_ITEM_TYPES = (Action, Checkable, Separator, Submenu)


def _as_items(items: object) -> Tuple[MenuItem, ...]:
    if isinstance(items, (str, bytes)) or not isinstance(items, IterableABC):
        raise TypeError("items must be a sequence of menu items")
    materialized = tuple(items)
    for item in materialized:
        if not isinstance(item, _ITEM_TYPES):
            raise TypeError("unsupported menu item %r" % (type(item).__name__,))
    return materialized


def _count_items(items: Sequence[MenuItem]) -> int:
    total = 0
    for item in items:
        total += 1
        if isinstance(item, Submenu):
            total += _count_items(item.items)
    return total


def _accelerators_in(items: Sequence[MenuItem]) -> Tuple[Tuple[str, object], ...]:
    """Depth-first canonical accelerator pairs in declaration order."""
    pairs = []
    for item in items:
        accelerator = getattr(item, "accelerator", "")
        if accelerator:
            pairs.append((accelerator.lower(), item))
        if isinstance(item, Submenu):
            pairs.extend(_accelerators_in(item.items))
    return tuple(pairs)


def _validate_items(items: Sequence[MenuItem], depth: int) -> None:
    """Enforce list-level rules: depth, edges, separator runs, duplicates."""
    if depth > MAX_DEPTH:
        raise MenuModelError(
            CODE_NESTING_TOO_DEEP,
            "depth %d exceeds %d" % (depth, MAX_DEPTH))
    if not items:
        return
    if isinstance(items[0], Separator) or isinstance(items[-1], Separator):
        raise MenuModelError(CODE_SEPARATOR_AT_EDGE)
    for previous, current in zip(items, items[1:]):
        if isinstance(previous, Separator) and isinstance(current, Separator):
            raise MenuModelError(CODE_ADJACENT_SEPARATORS)

    seen = {}
    for accelerator, item in _accelerators_in(items):
        if accelerator in seen:
            raise MenuModelError(
                CODE_DUPLICATE_ACCELERATOR, "accelerator %r" % (accelerator,))
        seen[accelerator] = item

    for item in items:
        if isinstance(item, Submenu):
            _validate_items(item.items, depth + 1)


# ---------------------------------------------------------------------------
# Menu
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Menu:
    """A named, ordered, bounded list of items. Immutable once built."""

    name: str
    items: Sequence[MenuItem] = ()

    def __post_init__(self) -> None:
        _check_name(self.name)
        items = _as_items(self.items)
        object.__setattr__(self, "items", items)
        total = _count_items(items)
        if total > MAX_ITEMS:
            raise MenuModelError(
                CODE_ITEM_LIMIT_EXCEEDED,
                "%d items exceeds %d" % (total, MAX_ITEMS))
        _validate_items(items, depth=1)

    # -- contents ---------------------------------------------------------
    def labels(self) -> Tuple[str, ...]:
        """Labels in declaration order; separators are not labelled."""
        return tuple(
            item.label for item in self.items if not isinstance(item, Separator))

    def accelerators(self) -> "AcceleratorIndex":
        """Canonical accelerator index over this menu and its submenus."""
        return AcceleratorIndex(_accelerators_in(self.items))

    def find(self, accelerator: object) -> Optional[object]:
        """Return the item bound to ``accelerator``, or ``None``.

        Matching is case-insensitive, including the modifier spelling, so
        ``ctrl+o`` and ``Ctrl+O`` find the same item. An accelerator that is
        not a legal key sequence finds nothing rather than raising.
        """
        key = accelerator_key(accelerator)
        if not key:
            return None
        return self.accelerators().get(key)

    # -- geometry ---------------------------------------------------------
    def geometry(
        self,
        row_height: int,
        width: int,
        visible: Optional[Callable[[object], bool]] = None,
        separator_height: int = DEFAULT_SEPARATOR_HEIGHT,
    ) -> "MenuGeometry":
        """Size the popup this menu needs, independent of any widget."""
        return measure_items(self.items, row_height, width, visible, separator_height)


class AcceleratorIndex:
    """Immutable ``canonical accelerator -> item`` map in declaration order.

    Keys are lowercased canonical spellings, so matching is case-insensitive
    and ``ctrl+o`` finds an item declared as ``Ctrl+O``. Duplicates anywhere in
    one menu tree are rejected when the menu is built; the constructor still
    drops repeats defensively, keeping the first declaration.
    """

    __slots__ = ("_entries", "_by_key")

    def __init__(self, entries: Iterable[Tuple[str, object]]) -> None:
        ordered = []
        by_key = {}
        for key, item in entries:
            if not key or key in by_key:
                continue
            ordered.append((key, item))
            by_key[key] = item
        self._entries = tuple(ordered)
        self._by_key = by_key

    def __len__(self) -> int:
        return len(self._entries)

    def __iter__(self) -> "IteratorABC[str]":
        return iter(self._by_key)

    def __contains__(self, accelerator: object) -> bool:
        key = accelerator_key(accelerator)
        return bool(key) and key in self._by_key

    def __repr__(self) -> str:
        return "AcceleratorIndex(%r)" % (list(self._by_key),)

    def get(self, accelerator: object, default: Optional[object] = None):
        key = accelerator_key(accelerator)
        if not key:
            return default
        return self._by_key.get(key, default)

    def find(self, accelerator: object) -> Optional[object]:
        """Alias for :meth:`get`; matches case-insensitively."""
        return self.get(accelerator)

    def items(self) -> Tuple[Tuple[str, object], ...]:
        """``(canonical key, item)`` pairs in declaration order."""
        return self._entries

    def keys(self) -> Tuple[str, ...]:
        return tuple(self._by_key)


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MenuGeometry:
    """The size a menu needs, plus how it was reached.

    ``rows`` counts visible item rows; ``separators`` counts painted
    separators, which add ``separator_height`` each. A separator is painted
    only between two visible rows, so ``height`` is exactly the sum of the
    bands a popup draws. ``reason`` is :data:`REASON_OK` for a drawable menu
    and a zero size otherwise.
    """

    width: int
    height: int
    rows: int
    separators: int
    reason: str

    @property
    def is_zero(self) -> bool:
        """True when the menu draws nothing at all."""
        return self.width == 0 and self.height == 0

    @property
    def is_drawable(self) -> bool:
        return self.reason == REASON_OK


def _non_negative_int(value: object, field: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(field + " must be a non-negative int")
    return value


def menu_size(
    row_height: int,
    width: int,
    visible_count: int,
    separator_count: int = 0,
    separator_height: int = DEFAULT_SEPARATOR_HEIGHT,
) -> MenuGeometry:
    """Return the size for ``visible_count`` rows plus ``separator_count`` rules.

    ``visible_count`` counts drawable item rows (actions, checkables,
    submenus); separators are counted separately because each is its own
    height. Zero visible rows reports width 0 and height 0 with
    :data:`REASON_NO_VISIBLE_ITEMS` - never a width left over from the widget
    and never a two-pixel sliver.
    """
    row_height = _non_negative_int(row_height, "row_height")
    width = _non_negative_int(width, "width")
    visible_count = _non_negative_int(visible_count, "visible_count")
    separator_count = _non_negative_int(separator_count, "separator_count")
    separator_height = _non_negative_int(separator_height, "separator_height")

    if visible_count == 0:
        return MenuGeometry(0, 0, 0, 0, REASON_NO_VISIBLE_ITEMS)
    return MenuGeometry(
        width=width,
        height=visible_count * row_height + separator_count * separator_height,
        rows=visible_count,
        separators=separator_count,
        reason=REASON_OK,
    )


def _always_visible(item: object) -> bool:
    return True


def measure_items(
    items: Sequence[MenuItem],
    row_height: int,
    width: int,
    visible: Optional[Callable[[object], bool]] = None,
    separator_height: int = DEFAULT_SEPARATOR_HEIGHT,
) -> MenuGeometry:
    """Size a popup for ``items`` given which of them are visible.

    ``visible`` is a predicate over each item; ``None`` means all are visible.
    A separator is painted only between two visible rows, so it is counted only
    when both immediate neighbours are visible: a rule beside a hidden item is
    never drawn and must not be measured. A menu whose items are all hidden
    therefore draws no rows and no rules: the two-pixel regression. That case
    reports zero with :data:`REASON_ALL_ITEMS_INVISIBLE`.
    """
    items = _as_items(items)
    row_height = _non_negative_int(row_height, "row_height")
    width = _non_negative_int(width, "width")
    separator_height = _non_negative_int(separator_height, "separator_height")
    predicate = _always_visible if visible is None else visible
    if not callable(predicate):
        raise TypeError("visible must be callable or None")

    flags = [
        None if isinstance(item, Separator) else bool(predicate(item))
        for item in items
    ]
    rows = 0
    separators = 0
    for index, item in enumerate(items):
        if isinstance(item, Separator):
            before = flags[index - 1] if index else False
            after = flags[index + 1] if index + 1 < len(flags) else False
            # A popup can only paint a rule between two visible rows; a rule
            # with a hidden neighbour is not drawn, so it must not be sized.
            if before and after:
                separators += 1
        elif flags[index]:
            rows += 1

    if rows == 0:
        reason = REASON_ALL_ITEMS_INVISIBLE if items else REASON_NO_VISIBLE_ITEMS
        return MenuGeometry(0, 0, 0, 0, reason)
    return MenuGeometry(
        width=width,
        height=rows * row_height + separators * separator_height,
        rows=rows,
        separators=separators,
        reason=REASON_OK,
    )


__all__ = [
    "CONTRACT_VERSION",
    "MAX_DEPTH",
    "MAX_ITEMS",
    "MAX_LABEL_BYTES",
    "MAX_NAME_LENGTH",
    "MAX_ACCELERATOR_LENGTH",
    "MenuModelError",
    "Action",
    "Checkable",
    "Separator",
    "SEPARATOR",
    "Submenu",
    "Menu",
    "AcceleratorIndex",
    "MenuGeometry",
    "MenuModelError",
    "normalize_accelerator",
    "accelerator_key",
    "menu_size",
    "measure_items",
    "REJECTION_CODES",
    "GEOMETRY_REASONS",
    "REASON_OK",
    "REASON_NO_VISIBLE_ITEMS",
    "REASON_ALL_ITEMS_INVISIBLE",
    "DEFAULT_SEPARATOR_HEIGHT",
    "CODE_MENU_NAME_EMPTY",
    "CODE_MENU_NAME_INVALID",
    "CODE_DUPLICATE_ACCELERATOR",
    "CODE_INVALID_ACCELERATOR",
    "CODE_LABEL_EMPTY",
    "CODE_LABEL_INVALID",
    "CODE_LABEL_TOO_LONG",
    "CODE_SEPARATOR_AT_EDGE",
    "CODE_ADJACENT_SEPARATORS",
    "CODE_SUBMENU_EMPTY",
    "CODE_NESTING_TOO_DEEP",
    "CODE_ITEM_LIMIT_EXCEEDED",
]
