"""Pure translation of one ``org.freedesktop.Notifications.Notify`` call.

The Classic notification centre renders rows in the field contract published
by :mod:`canopy_features.notifications.panel_model`. This module is the step
between the two: it takes the eight raw arguments of a ``Notify`` call
(``app_name``, ``replaces_id``, ``app_icon``, ``summary``, ``body``,
``actions``, ``hints``, ``expire_timeout``) and returns either one
:class:`NotifyRow` in that contract or a :class:`NotifyRefusal` carrying a
fixed code.

Design rules
------------

* **No bus, no dependency.** This module opens no D-Bus connection, requests
  no bus name, starts no daemon or process, creates no socket, timer, thread
  or Qt object, reads no file or environment and announces nothing. It needs
  no D-Bus library: it parses and validates values that a transport layer has
  already received. The transport itself is someone else's workstream.

* **Limits come from the model.** Every carried string is clamped to the
  bound the panel model publishes (:data:`MAX_APP_CHARS`,
  :data:`MAX_SUMMARY_CHARS`, :data:`MAX_BODY_CHARS`, :data:`MAX_TOPIC_CHARS`,
  :data:`MAX_ID_CHARS`). This module introduces no display-length number of
  its own, so a future model change moves both sides together.

* **Refuse, never sanitise.** An oversized string, a control character, a
  NUL, a surrogate or a zero-width formatter is refused with a named code.
  Nothing is trimmed, substituted or silently dropped to make hostile input
  look plausible. The refusal carries the code only; no caller text is
  echoed back into a log line or an exception message.

* **Identity survives a replacement.** The identity is
  :func:`panel_model.panel_identity` of the notification id, expressed as
  decimal text. A ``Notify`` with ``replaces_id`` set keeps that id, so it
  keeps the identity a dismissal was stored against and a dismissed
  notification does not reappear when its sender updates it. A new
  notification (``replaces_id == 0``) must be given the id the service
  assigned, which yields a different identity. Re-delivering the identical
  call yields the identical identity because the id is the only input.

  A nonzero ``replaces_id`` is accepted only when the caller supplies
  ``known_id`` and it confirms that id names a live notification. Without
  that proof the call is refused: a replacement that names nothing would
  resurrect a dismissal under a dead identity.

* **Discarded fields are still validated.** ``app_icon``, ``actions`` and
  every hint other than ``urgency`` and ``category`` never enter the row -
  the model has no field for them - so they are shape- and character-checked
  and then dropped. No length bound is invented for data the row never
  carries; refusing a NUL is still mandatory.

* **0 and -1 expire differently.** ``expire_timeout == 0`` means *never
  expires*; ``-1`` means *the server default*. The row keeps both the raw
  value and the resolved policy so an expiry scheduler cannot confuse them.

* **Producer is not content.** A ``Notify`` call comes from one producer -
  the trusted host bridge - and is about arbitrary content. The wire record
  therefore carries both, in different fields:

  - ``source`` is the **producer identity** and is always
    :data:`host_event_source.SOURCE` (``"host-events"``). The snapshot gate
    admits a record by this field, so no application name can appear here.
  - ``app`` is the **application name** from ``app_name`` (what the panel
    draws as the sender).
  - ``title``/``body`` are the summary and body.
  - ``topic`` is the freedesktop ``category`` hint: display content, not a
    host-event bus topic.
  - ``arrival`` is the epoch second at which the notification was received.

  :meth:`NotifyRow.as_dict` returns exactly ``id``, ``title``, ``body``,
  ``source``, ``topic``, ``app`` and ``arrival`` - the notification record
  contract the snapshot and panel model read - and the object can be handed
  to :meth:`NotificationPanelModel.render` directly. ``urgency``, ``expiry``
  and ``expire_timeout`` travel alongside the contract for the host's expiry
  and priority decisions; they are not part of what the panel draws.

This module does not wire QML, connect a daemon, schedule expiry, show an
urgency badge or claim Mint acceptance. Those remain separate host steps.
"""
from __future__ import annotations

import time
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import ClassVar

from canopy_features.notifications.freedesktop_notifications import MAX_ID
from canopy_features.notifications.host_event_source import SOURCE
from canopy_features.notifications.panel_model import (
    MAX_APP_CHARS,
    MAX_ARRIVAL,
    MAX_BODY_CHARS,
    MAX_SUMMARY_CHARS,
    MAX_TOPIC_CHARS,
    panel_identity,
)

__all__ = [
    "APP_NAME_OVERSIZED",
    "ARRIVAL_OUT_OF_RANGE",
    "BODY_OVERSIZED",
    "DEFAULT_URGENCY",
    "EXPIRES_AFTER_SECONDS",
    "EXPIRES_NEVER",
    "EXPIRES_SERVER_DEFAULT",
    "INVALID_ARGUMENT_TYPE",
    "INVALID_NOTIFICATION_ID",
    "MAX_ARRIVAL",
    "MAX_TIMEOUT",
    "MISSING_TEXT",
    "MODEL_FIELDS",
    "NEGATIVE_TIMEOUT",
    "NotifyRefusal",
    "NotifyRow",
    "REFUSAL_CODES",
    "REPLACES_ID_MISMATCH",
    "SOURCE",
    "SUMMARY_OVERSIZED",
    "TIMEOUT_OUT_OF_RANGE",
    "TOPIC_OVERSIZED",
    "UNKNOWN_REPLACES_ID",
    "UNKNOWN_URGENCY",
    "UNSAFE_TEXT",
    "URGENCY_CRITICAL",
    "URGENCY_LOW",
    "URGENCY_NORMAL",
    "translate_notify",
]

# The seven keys the notification record carries: producer identity, display
# content and arrival time. Nothing else is put into ``as_dict()`` so an
# accepted row can never smuggle an extra field into the centre's contract.
MODEL_FIELDS = ("id", "title", "body", "source", "topic", "app", "arrival")


# ``Notify``'s expire_timeout is a D-Bus ``i``: a signed 32-bit int.
MAX_TIMEOUT = 2**31 - 1

# The freedesktop urgency hint, per the specification: 0 low, 1 normal,
# 2 critical. The hint is optional and defaults to normal.
URGENCY_LOW = 0
URGENCY_NORMAL = 1
URGENCY_CRITICAL = 2
DEFAULT_URGENCY = URGENCY_NORMAL
_KNOWN_URGENCIES = frozenset({URGENCY_LOW, URGENCY_NORMAL, URGENCY_CRITICAL})

# Resolved expiry policies. ``expire_timeout`` itself is kept on the row.
EXPIRES_NEVER = "never"
EXPIRES_SERVER_DEFAULT = "server-default"
EXPIRES_AFTER_SECONDS = "after-seconds"

# Fixed refusal codes. No rejected value is ever appended to them.
INVALID_ARGUMENT_TYPE = "INVALID_ARGUMENT_TYPE"
ARRIVAL_OUT_OF_RANGE = "ARRIVAL_OUT_OF_RANGE"
APP_NAME_OVERSIZED = "APP_NAME_OVERSIZED"
SUMMARY_OVERSIZED = "SUMMARY_OVERSIZED"
BODY_OVERSIZED = "BODY_OVERSIZED"
TOPIC_OVERSIZED = "TOPIC_OVERSIZED"
UNSAFE_TEXT = "UNSAFE_TEXT"
MISSING_TEXT = "MISSING_TEXT"
UNKNOWN_URGENCY = "UNKNOWN_URGENCY"
NEGATIVE_TIMEOUT = "NEGATIVE_TIMEOUT"
TIMEOUT_OUT_OF_RANGE = "TIMEOUT_OUT_OF_RANGE"
UNKNOWN_REPLACES_ID = "UNKNOWN_REPLACES_ID"
INVALID_NOTIFICATION_ID = "INVALID_NOTIFICATION_ID"
REPLACES_ID_MISMATCH = "REPLACES_ID_MISMATCH"

REFUSAL_CODES = frozenset({
    INVALID_ARGUMENT_TYPE,
    ARRIVAL_OUT_OF_RANGE,
    APP_NAME_OVERSIZED,
    SUMMARY_OVERSIZED,
    BODY_OVERSIZED,
    TOPIC_OVERSIZED,
    UNSAFE_TEXT,
    MISSING_TEXT,
    UNKNOWN_URGENCY,
    NEGATIVE_TIMEOUT,
    TIMEOUT_OUT_OF_RANGE,
    UNKNOWN_REPLACES_ID,
    INVALID_NOTIFICATION_ID,
    REPLACES_ID_MISMATCH,
})

# Same unsafe-category rule the host snapshot producer applies to row text:
# control, format, surrogate, private-use, unassigned and line/paragraph
# separators are refused rather than rewritten.
_UNSAFE_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


@dataclass(frozen=True)
class NotifyRefusal:
    """A call that cannot become a row, identified by a fixed code.

    ``refused`` is a class attribute so a caller can branch on either
    ``isinstance(result, NotifyRefusal)`` or ``result.refused`` without
    reinterpreting an empty-string or empty-code edge case.
    """

    code: str
    refused: ClassVar[bool] = True

    def as_dict(self):
        return {"refused": True, "code": self.code}

    def __str__(self):
        return self.code


@dataclass(frozen=True)
class NotifyRow:
    """One accepted notification in the panel model's record contract.

    ``identity`` is the 64-hex dismissal identity and is always present: a
    row without a usable notification id is refused before construction, so
    the panel never has to render an undismissable D-Bus row.

    ``source`` is a class attribute because it is the fixed producer identity,
    not caller content: every accepted notification is produced by the
    trusted host bridge, and the application name lives in ``app``.
    """

    identity: str
    id: str
    title: str
    body: str
    app: str
    topic: str
    arrival: int
    urgency: int
    expiry: str
    expire_timeout: int
    refused: ClassVar[bool] = False
    source: ClassVar[str] = SOURCE

    def as_dict(self):
        return {"id": self.id, "title": self.title, "body": self.body,
                "source": self.source, "topic": self.topic, "app": self.app,
                "arrival": self.arrival}


def _unsafe(value):
    """True when ``value`` carries a character the row contract refuses."""
    for char in value:
        if unicodedata.category(char) in _UNSAFE_CATEGORIES:
            return True
    return False


def _text(value, limit, oversized_code):
    """Validate one carried string; return the text or a refusal.

    The string is returned unchanged - bounding is a rejection rule here, not
    a silent truncation - so the caller never mistakes a shortened value for
    the sender's text.
    """
    if type(value) is not str:
        return NotifyRefusal(INVALID_ARGUMENT_TYPE)
    if len(value) > limit:
        return NotifyRefusal(oversized_code)
    if _unsafe(value):
        return NotifyRefusal(UNSAFE_TEXT)
    return value


def _discarded_text(value):
    """Validate a string that is not carried into the row (icon, actions)."""
    if type(value) is not str:
        return NotifyRefusal(INVALID_ARGUMENT_TYPE)
    if _unsafe(value):
        return NotifyRefusal(UNSAFE_TEXT)
    return None


# ``hints.get`` returns these instead of a value: absent and unreadable are
# different refusals, so a hint explicitly set to None is not "absent".
_MISSING_HINT = object()
_HINT_READ_FAILED = object()


def _hint(hints, name):
    """Read one hint without letting a hostile mapping raise."""
    try:
        return hints.get(name, _MISSING_HINT)
    except Exception:
        return _HINT_READ_FAILED


def _resolve_identity(replaces_id, assigned_id, known_id):
    """Return the notification's stable id text, or a refusal."""
    if replaces_id == 0:
        if type(assigned_id) is not int or not 1 <= assigned_id <= MAX_ID:
            # A new notification has no identity until the service names it.
            return NotifyRefusal(INVALID_NOTIFICATION_ID)
        return str(assigned_id)

    if assigned_id is not None:
        if type(assigned_id) is not int:
            return NotifyRefusal(INVALID_NOTIFICATION_ID)
        if assigned_id != replaces_id:
            # Two ids for one notification would fork the dismissal identity.
            return NotifyRefusal(REPLACES_ID_MISMATCH)
    if not callable(known_id):
        return NotifyRefusal(UNKNOWN_REPLACES_ID)
    try:
        if known_id(replaces_id) is not True:
            return NotifyRefusal(UNKNOWN_REPLACES_ID)
    except Exception:
        return NotifyRefusal(UNKNOWN_REPLACES_ID)
    return str(replaces_id)


def translate_notify(app_name, replaces_id, icon, summary, body, actions,
                     hints, expire_timeout, *, assigned_id=None,
                     known_id=None, arrival=None):
    """Translate the raw arguments of one ``Notify`` call.

    ``assigned_id`` is the id the notification service returned for a brand
    new notification (``replaces_id == 0``); a replacement must omit it or
    pass the id it replaces. ``known_id`` is a callable ``(int) -> bool``
    that proves a nonzero ``replaces_id`` names a live notification; without
    it a replacement is refused rather than guessed.

    ``arrival`` is the epoch second at which the transport received the
    message. When the caller does not supply it the translation moment is
    used; the value is carried on the row as display content and is never
    used for identity or ordering.

    Returns :class:`NotifyRow` or :class:`NotifyRefusal`; it never raises for
    hostile input and performs no I/O beyond reading the wall clock when
    ``arrival`` is omitted.
    """
    # -- structural typing ------------------------------------------------
    if type(replaces_id) is not int:
        return NotifyRefusal(INVALID_ARGUMENT_TYPE)
    if type(expire_timeout) is not int:
        return NotifyRefusal(INVALID_ARGUMENT_TYPE)
    if not isinstance(hints, Mapping):
        return NotifyRefusal(INVALID_ARGUMENT_TYPE)
    if type(actions) not in (list, tuple):
        return NotifyRefusal(INVALID_ARGUMENT_TYPE)
    for action in actions:
        refusal = _discarded_text(action)
        if refusal is not None:
            return refusal
    if type(icon) is not str:
        return NotifyRefusal(INVALID_ARGUMENT_TYPE)
    if _unsafe(icon):
        return NotifyRefusal(UNSAFE_TEXT)

    if replaces_id < 0 or replaces_id > MAX_ID:
        return NotifyRefusal(UNKNOWN_REPLACES_ID)

    # -- arrival time: display content from the transport ------------------
    if arrival is None:
        arrival = int(time.time())
    elif type(arrival) is not int:
        return NotifyRefusal(INVALID_ARGUMENT_TYPE)
    elif not 0 <= arrival <= MAX_ARRIVAL:
        return NotifyRefusal(ARRIVAL_OUT_OF_RANGE)

    # -- carried text, bounded by the model's own constants ----------------
    app = _text(app_name, MAX_APP_CHARS, APP_NAME_OVERSIZED)
    if isinstance(app, NotifyRefusal):
        return app
    title = _text(summary, MAX_SUMMARY_CHARS, SUMMARY_OVERSIZED)
    if isinstance(title, NotifyRefusal):
        return title
    text = _text(body, MAX_BODY_CHARS, BODY_OVERSIZED)
    if isinstance(text, NotifyRefusal):
        return text
    if not title.strip() and not text.strip():
        return NotifyRefusal(MISSING_TEXT)

    # -- hints: only urgency and category are read -------------------------
    raw_urgency = _hint(hints, "urgency")
    if raw_urgency is _HINT_READ_FAILED:
        return NotifyRefusal(INVALID_ARGUMENT_TYPE)
    if raw_urgency is _MISSING_HINT:
        urgency = DEFAULT_URGENCY
    elif type(raw_urgency) is int and raw_urgency in _KNOWN_URGENCIES:
        urgency = raw_urgency
    else:
        return NotifyRefusal(UNKNOWN_URGENCY)

    raw_category = _hint(hints, "category")
    if raw_category is _HINT_READ_FAILED:
        return NotifyRefusal(INVALID_ARGUMENT_TYPE)
    if raw_category is _MISSING_HINT:
        topic = ""
    else:
        topic = _text(raw_category, MAX_TOPIC_CHARS, TOPIC_OVERSIZED)
        if isinstance(topic, NotifyRefusal):
            return topic

    # -- expiry ------------------------------------------------------------
    if expire_timeout < -1:
        return NotifyRefusal(NEGATIVE_TIMEOUT)
    if expire_timeout > MAX_TIMEOUT:
        return NotifyRefusal(TIMEOUT_OUT_OF_RANGE)
    if expire_timeout == 0:
        expiry = EXPIRES_NEVER
    elif expire_timeout == -1:
        expiry = EXPIRES_SERVER_DEFAULT
    else:
        expiry = EXPIRES_AFTER_SECONDS

    # -- stable identity ---------------------------------------------------
    id_text = _resolve_identity(replaces_id, assigned_id, known_id)
    if isinstance(id_text, NotifyRefusal):
        return id_text
    # panel_identity enforces the model's MAX_ID_CHARS/MAX_ID_BYTES bound;
    # only ASCII digits reach it, so it cannot fail here.
    identity = panel_identity(id_text)
    if identity is None:  # pragma: no cover - defensive, unreachable
        return NotifyRefusal(INVALID_NOTIFICATION_ID)

    return NotifyRow(identity=identity, id=id_text, title=title, body=text,
                     app=app, topic=topic, arrival=arrival, urgency=urgency,
                     expiry=expiry, expire_timeout=expire_timeout)
