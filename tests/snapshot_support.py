"""Shared encoding helpers for the immutable-snapshot contract modules.

Eleven modules turned ``MappingProxyType`` views into plain JSON structures and
nine of them encoded a snapshot record the same way. Both bodies were copies;
the only differences were the local variable name in ``_plain``.

These helpers keep the exact encoding the tests asserted: sorted keys, compact
separators, UTF-8 bytes. A change to the encoding contract still has to be made
here once and shows up in every snapshot module's assertions.
"""
from __future__ import annotations

import json
from types import MappingProxyType


def plain(value):
    """Recursively turn MappingProxyType views into plain dicts for JSON."""
    if isinstance(value, MappingProxyType):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return tuple(plain(item) for item in value)
    return value


def encode(record) -> bytes:
    """Deterministic compact UTF-8 encoding of a snapshot record."""
    return json.dumps(plain(record.to_dict()), sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def switcher_snapshot():
    """The switcher record every window/reliability snapshot module composes."""
    from canopy_features.windows import switcher_state as switcher

    state = switcher.SwitcherState([10, 20, 30], current=10)
    state.begin()
    state.next()
    return state.snapshot()


def close_lifecycle_module():
    """The close-lifecycle snapshot module, imported where it is first used."""
    from canopy_features.windows import close_lifecycle_snapshot as module

    return module


def close_intent_model():
    """A close-intent model with the one window the close tests register."""
    from canopy_features.windows import window_close_intents as close

    model = close.CloseIntentModel()
    model.register("files.win", "shell.owner", state={"page": "home"})
    return model


def quiet_focus_broker():
    """A focus broker that grants every request; the close tests' double."""
    from canopy_features.windows import focus_intents as focus

    return focus.FocusBroker(lambda *_: True)
