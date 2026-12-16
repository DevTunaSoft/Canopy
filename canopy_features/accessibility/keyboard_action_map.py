"""Screen-independent keyboard action intents for Canopy accessibility.

An intent names an action, not a screen, window or widget; the host owns the
binding. This module never loads QML, opens a window, installs a global hook,
reads a key event, polls or observes real input, and proves nothing about the
compiled application. Availability is host-supplied and explicit; every change
rebuilds an immutable :class:`KeyboardActionMap`, so no background state or
polling is involved.

Shortcuts normalize to one canonical ``Ctrl+Alt+Shift+Meta+Key`` spelling;
rebuilding refuses duplicate ids and shortcuts so one chord is never claimed
twice. The default catalog mirrors Classic Qt preview menus and shortcuts but
does not replace or modify that source.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Tuple

MAX_ACTIONS = 64
MAX_ID_LENGTH = 64
MAX_LABEL_BYTES = 128
MAX_SHORTCUT_TOKENS = 4

_ID = re.compile(r"[a-z][a-z0-9_]{0,31}(\.[a-z][a-z0-9_]{0,31}){0,3}\Z")
_MODIFIERS: Tuple[str, ...] = ("Ctrl", "Alt", "Shift", "Meta")
_MODIFIER_LOOKUP = {name.casefold(): name for name in _MODIFIERS}
_NAMED_KEYS = frozenset((
    "Escape Space Return Enter Tab Backtab Home End PageUp PageDown "
    "Up Down Left Right Delete Backspace Insert"
).split()) | frozenset("F%d" % number for number in range(1, 13))
_KEY_LOOKUP = {name.casefold(): name for name in _NAMED_KEYS}


class KeyboardActionError(ValueError):
    """Invalid intent, keyboard sequence or catalog definition."""


class DuplicateShortcutError(KeyboardActionError):
    """Two accessible intents claim the same normalized shortcut."""

    def __init__(self, shortcut: str, first_id: str, second_id: str) -> None:
        super().__init__(
            "duplicate shortcut %r: %s, %s" % (shortcut, first_id, second_id))
        self.shortcut = shortcut
        self.first_id = first_id
        self.second_id = second_id


class InaccessibleActionError(KeyboardActionError):
    """Intent has no usable accessible name, so it cannot be exposed."""


def normalize_shortcut(sequence: object) -> str:
    """Return canonical ``Ctrl+Shift+F`` form for one keyboard sequence.

    Modifier order is fixed, keys case-normalized, and repeated or unsupported
    tokens refused so one physical chord cannot be spelt two ways.
    """
    if type(sequence) is not str:
        raise KeyboardActionError("shortcut must be a string")
    tokens = [token.strip() for token in sequence.split("+")]
    if (not 1 <= len(tokens) <= MAX_SHORTCUT_TOKENS
            or any(not token for token in tokens)):
        raise KeyboardActionError("malformed keyboard shortcut")

    modifiers = set()
    for token in tokens[:-1]:
        modifier = _MODIFIER_LOOKUP.get(token.casefold())
        if modifier is None or modifier in modifiers:
            raise KeyboardActionError("unsupported or repeated modifier")
        modifiers.add(modifier)

    key = tokens[-1]
    folded = key.casefold()
    if folded in _MODIFIER_LOOKUP:
        raise KeyboardActionError("shortcut needs a non-modifier key")
    if len(key) == 1 and key.isascii() and (key.isalpha() or key.isdigit()):
        key = key.upper() if key.isalpha() else key
    elif folded in _KEY_LOOKUP:
        key = _KEY_LOOKUP[folded]
    else:
        raise KeyboardActionError("unsupported shortcut key")

    ordered = [name for name in _MODIFIERS if name in modifiers]
    return "+".join(ordered + [key])


@dataclass(frozen=True)
class KeyboardActionIntent:
    """One screen-independent action with an accessible name and shortcut."""

    action_id: str
    label: str
    shortcut: Optional[str] = None
    available: bool = True

    def __post_init__(self) -> None:
        if (type(self.action_id) is not str
                or len(self.action_id) > MAX_ID_LENGTH
                or not _ID.fullmatch(self.action_id)):
            raise KeyboardActionError("invalid keyboard action id")
        if type(self.label) is not str or not self.label.strip():
            raise InaccessibleActionError("action needs an accessible name")
        if any(ord(char) < 32 or ord(char) == 127 for char in self.label):
            raise InaccessibleActionError("accessible name has a control character")
        try:
            label_bytes = len(self.label.encode("utf-8", "strict"))
        except UnicodeError as exc:
            raise InaccessibleActionError("invalid accessible name") from exc
        if label_bytes > MAX_LABEL_BYTES:
            raise InaccessibleActionError("accessible name exceeds bound")
        if type(self.available) is not bool:
            raise KeyboardActionError("availability must be a bool")
        if self.shortcut is not None:
            object.__setattr__(self, "shortcut", normalize_shortcut(self.shortcut))


# Intent ids mirror actions in the Classic QML shell; the host owns the
# binding. Availability mirrors QML: "discloses" items expose no callable action.
DEFAULT_ACTIONS: Tuple[KeyboardActionIntent, ...] = (
    KeyboardActionIntent("launcher.toggle", "Toggle application launcher",
                         "Ctrl+Space"),
    KeyboardActionIntent("launcher.dismiss", "Dismiss application launcher",
                         "Escape"),
    KeyboardActionIntent("files.open", "Open Files", "Ctrl+Shift+F"),
    KeyboardActionIntent("files.close", "Close Files", "Ctrl+W"),
    KeyboardActionIntent("files.find", "Find in Files", available=False),
    KeyboardActionIntent("files.focus_search", "Focus Files search field",
                         available=False),
    KeyboardActionIntent("files.go_home", "Go to Files home"),
    KeyboardActionIntent("files.go_back", "Go back in Files"),
    KeyboardActionIntent("files.go_up", "Go up in Files"),
    KeyboardActionIntent("help.about", "About Canopy Classic"),
    KeyboardActionIntent("notifications.toggle", "Toggle notification center",
                         "Ctrl+Alt+N"),
    KeyboardActionIntent("window.menu", "Open Window menu", "Alt+W"),
    KeyboardActionIntent("help.menu", "Open Help menu", "Alt+H"),
    # Disabled in the existing View menu: catalogued but not accessible.
    KeyboardActionIntent("files.location", "Current Files location",
                         available=False),
)


@dataclass(frozen=True)
class KeyboardActionMap:
    """Immutable, bounded catalog of screen-independent action intents."""

    intents: Tuple[KeyboardActionIntent, ...] = DEFAULT_ACTIONS
    max_actions: int = MAX_ACTIONS

    def __post_init__(self) -> None:
        if not isinstance(self.intents, (tuple, list)):
            raise KeyboardActionError("intents must be a tuple of intents")
        if (type(self.max_actions) is not int
                or not 1 <= self.max_actions <= MAX_ACTIONS):
            raise KeyboardActionError("invalid action catalog bound")
        if len(self.intents) > self.max_actions:
            raise KeyboardActionError("action catalog exceeds bound")

        by_id = {}
        by_shortcut = {}
        for intent in self.intents:
            if not isinstance(intent, KeyboardActionIntent):
                raise KeyboardActionError("catalog holds only action intents")
            if intent.action_id in by_id:
                raise KeyboardActionError("duplicate keyboard action id")
            by_id[intent.action_id] = intent
            if intent.available and intent.shortcut is not None:
                if intent.shortcut in by_shortcut:
                    raise DuplicateShortcutError(
                        intent.shortcut,
                        by_shortcut[intent.shortcut].action_id,
                        intent.action_id,
                    )
                by_shortcut[intent.shortcut] = intent
        object.__setattr__(self, "intents", tuple(self.intents))

    def __len__(self) -> int:
        return len(self.intents)

    def __iter__(self):
        return iter(self.intents)


def intent_for(action_map: object, action_id: object) -> Optional[KeyboardActionIntent]:
    """Return a cataloged intent, accessible or not, or None when unknown."""
    if not isinstance(action_map, KeyboardActionMap):
        raise KeyboardActionError("action map required")
    if type(action_id) is not str:
        raise KeyboardActionError("action id must be a string")
    for intent in action_map.intents:
        if intent.action_id == action_id:
            return intent
    return None


def resolve_shortcut(
    action_map: object, shortcut: object,
) -> Optional[KeyboardActionIntent]:
    """Return the available intent bound to ``shortcut``, or None. Disabled
    intents keep their entry but never resolve, so a menu shortcut cannot
    trigger an action the host marked unavailable.
    """
    if not isinstance(action_map, KeyboardActionMap):
        raise KeyboardActionError("action map required")
    normalized = normalize_shortcut(shortcut)
    for intent in action_map.intents:
        if intent.available and intent.shortcut == normalized:
            return intent
    return None


def is_accessible(action_map: object, action_id: object) -> bool:
    """True only when the cataloged intent exists and is available."""
    intent = intent_for(action_map, action_id)
    return bool(intent is not None and intent.available)


def accessible_intents(
    action_map: object,
) -> Tuple[KeyboardActionIntent, ...]:
    """Available intents in catalog order."""
    if not isinstance(action_map, KeyboardActionMap):
        raise KeyboardActionError("action map required")
    return tuple(intent for intent in action_map.intents if intent.available)


def accessible_shortcuts(
    action_map: object,
) -> Tuple[Tuple[str, str], ...]:
    """Immutable ``(shortcut, action_id)`` pairs for available intents only."""
    return tuple(
        (intent.shortcut, intent.action_id)
        for intent in accessible_intents(action_map)
        if intent.shortcut is not None
    )


def with_availability(
    action_map: object, action_id: object, available: object,
) -> KeyboardActionMap:
    """Return a new map with one intent's availability replaced. The catalog
    is rebuilt, not mutated, so an old map cannot observe the change and an
    invalid combination is refused here.
    """
    if not isinstance(action_map, KeyboardActionMap):
        raise KeyboardActionError("action map required")
    if type(available) is not bool:
        raise KeyboardActionError("availability must be a bool")
    if intent_for(action_map, action_id) is None:
        raise KeyboardActionError("unknown keyboard action id")
    updated = tuple(
        KeyboardActionIntent(intent.action_id, intent.label, intent.shortcut,
                             available)
        if intent.action_id == action_id else intent
        for intent in action_map.intents
    )
    return KeyboardActionMap(updated, len(action_map.intents))
