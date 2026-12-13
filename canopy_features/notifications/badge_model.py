"""Pure per-application unread badge counts over what the centre shows.

The dock draws one badge per application. The Classic notification centre
draws the rows returned by
:class:`~canopy_features.notifications.panel_model.NotificationPanelModel`,
which already honours the user's dismissals. Nothing joined the two, so the
dock could show three while the panel showed two and a dismissed row kept
counting. This module is that join, and nothing else.

Design rules
------------

* **Pure, no I/O.** No file, socket, clock, process, environment, Qt object or
  QML is touched. The caller supplies plain rows, the panel's rendered rows and
  a read state; the result is a frozen value object. Every branch is testable
  offline.

* **The rendered rows are the authority.** A candidate row counts only when the
  panel rendered a row with the same ``identity`` (and, when the rendered row
  names an application, the same ``app``). A dismissed row is absent from the
  rendered rows, so it cannot inflate the badge. A row that is not rendered is
  never counted, whatever its urgency or read state.

* **Degrade to zero, never to everything.** An absent rendered list (``None``
  or not a list/tuple) reports ``status="absent"`` and a total of zero with one
  ASCII status line. A rendered list that shares no identity with the current
  rows is ``status="stale"``: the two views describe different snapshots, so
  the honest badge is zero plus the reason, never a count of the whole inbox.
  An empty but present rendered list is a normal state - everything on screen
  was dismissed - and reports ``ok`` with zero counts.

* **Read state.** ``read_state`` is per notification: ``None`` (nothing is
  marked read, so every rendered row is unread), a mapping of
  ``identity -> True/False/"read"/"unread"``, or an object exposing
  ``is_read(identity)``. Absent and ``False``/``"unread"`` mean unread; the
  badge counts unread rows only. An answer outside that set is counted as
  unread and reported once, because a badge that silently loses a notification
  is worse than one that shows it.

* **Three urgency levels.** :data:`URGENCY_LEVELS` is ``low``, ``normal``,
  ``urgent``. A row with no urgency field is normal. A row whose urgency is
  present but not one of the three is counted as normal and reported once in
  ``notices`` - never dropped and never counted as urgent.

* **Bounded and explicit.** At most :data:`MAX_ROWS` (500) rows and
  :data:`MAX_APPS` (64) distinct application ids are accepted. Application ids
  follow the dock contract (``[A-Za-z0-9][A-Za-z0-9._-]{0,63}``, at most 64
  UTF-8 bytes). A bad input raises :class:`BadgeModelError` carrying one of
  the documented ``CODE_*`` values; it is never guessed at.

Output shape
------------

:func:`build_badge` returns a :class:`BadgeView`::

    {
      "status": "ok" | "stale" | "absent",
      "reason": "none" | "rendered-stale" | "rendered-absent",
      "status_line": "" or one ASCII line naming why the badge is zero,
      "total": <sum of every counted row>,
      "counts": {"<app id>": <unread count>, ...},
      "breakdown": [{"app_id": ..., "unread": ..., "urgent": ...,
                     "suppressed": ...}, ...],
      "unrendered": <rows the panel did not render; never counted>,
      "notices": [<one line per anomaly class>, ...],
    }

``suppressed`` is a per-application count of rows skipped because that same
identity was already rendered and counted once elsewhere in the list; a
duplicate cannot raise the badge twice. ``total`` always equals the sum of the
per-application counts.

This module does not draw pixels, wire QML, join a dismissal store or claim
visual acceptance. Those remain host-owned steps.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

__all__ = [
    "CODE_APP_ID_TOO_LONG",
    "CODE_BAD_READ_STATE",
    "CODE_BAD_ROWS",
    "CODE_EMPTY_APP_ID",
    "CODE_INVALID_APP_ID",
    "CODE_INVALID_IDENTITY",
    "CODE_MISSING_IDENTITY",
    "CODE_RENDERED_EXCEEDS_ROWS",
    "CODE_TOO_MANY_APPS",
    "CODE_TOO_MANY_ROWS",
    "MAX_APPS",
    "MAX_APP_ID_BYTES",
    "MAX_IDENTITY_BYTES",
    "MAX_ROWS",
    "REASON_NONE",
    "REASON_RENDERED_ABSENT",
    "REASON_RENDERED_STALE",
    "STATUS_ABSENT",
    "STATUS_LINES",
    "STATUS_OK",
    "STATUS_STALE",
    "URGENCY_LEVELS",
    "URGENT",
    "AppBadge",
    "BadgeModelError",
    "BadgeView",
    "build_badge",
]

# One badge view can never consider more rows or applications than this.
MAX_ROWS = 500
MAX_APPS = 64

# The dock's application-id bound, in UTF-8 bytes.
MAX_APP_ID_BYTES = 64

# A notification identity is an opaque short token; the panel emits 64-hex.
MAX_IDENTITY_BYTES = 64

URGENCY_LEVELS = ("low", "normal", "urgent")
URGENT = "urgent"
NORMAL = "normal"

STATUS_OK = "ok"
STATUS_STALE = "stale"
STATUS_ABSENT = "absent"

REASON_NONE = "none"
REASON_RENDERED_STALE = "rendered-stale"
REASON_RENDERED_ABSENT = "rendered-absent"

STATUS_LINES = {
    REASON_RENDERED_STALE:
        "Badge unavailable - the notification centre rendered rows are stale",
    REASON_RENDERED_ABSENT:
        "Badge unavailable - the notification centre has no rendered rows",
}

# Named rejection codes. One code per condition so a caller (and a test) can
# branch on the cause without parsing prose.
CODE_EMPTY_APP_ID = "empty-app-id"
CODE_INVALID_APP_ID = "invalid-app-id"
CODE_APP_ID_TOO_LONG = "app-id-too-long"
CODE_MISSING_IDENTITY = "missing-identity"
CODE_INVALID_IDENTITY = "invalid-identity"
CODE_TOO_MANY_ROWS = "too-many-rows"
CODE_TOO_MANY_APPS = "too-many-apps"
CODE_RENDERED_EXCEEDS_ROWS = "rendered-exceeds-rows"
CODE_BAD_ROWS = "bad-rows"
CODE_BAD_READ_STATE = "bad-read-state"

# Same shape the dock already accepts for a trusted application id.
_APP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_UNSAFE_CODES = frozenset(range(0, 32)) | {127}


class BadgeModelError(ValueError):
    """A caller input is not a valid badge-model input.

    ``code`` is one of the ``CODE_*`` values; ``detail`` is a short ASCII note
    and never contains caller data beyond a character count.
    """

    def __init__(self, code, detail=""):
        self.code = code
        self.detail = detail
        super().__init__("%s: %s" % (code, detail) if detail else code)

    def __str__(self):
        if self.detail:
            return "%s: %s" % (self.code, self.detail)
        return self.code


@dataclass(frozen=True)
class AppBadge:
    """One application's share of the dock badge."""

    app_id: str
    unread: int
    urgent: int
    suppressed: int

    def as_dict(self):
        return {"app_id": self.app_id, "unread": self.unread,
                "urgent": self.urgent, "suppressed": self.suppressed}


@dataclass(frozen=True)
class BadgeView:
    """The whole badge projection; frozen, deterministic, no back-reference."""

    status: str
    reason: str
    status_line: str
    total: int
    badges: tuple
    unrendered: int
    notices: tuple

    @property
    def counts(self):
        """``{app id: unread count}`` for every application with a badge."""
        return {badge.app_id: badge.unread for badge in self.badges}

    def count(self, app_id):
        """The unread count for one application; zero when it has no badge."""
        for badge in self.badges:
            if badge.app_id == app_id:
                return badge.unread
        return 0

    def as_dict(self):
        return {"status": self.status, "reason": self.reason,
                "status_line": self.status_line, "total": self.total,
                "counts": self.counts,
                "breakdown": [badge.as_dict() for badge in self.badges],
                "unrendered": self.unrendered,
                "notices": list(self.notices)}


@dataclass(frozen=True)
class _Candidate:
    app_id: str
    identity: str
    urgency: str


def _field(row, name):
    """Read one field without letting a hostile container raise."""
    try:
        if isinstance(row, Mapping):
            return row.get(name)
        return getattr(row, name, None)
    except Exception:
        return None


def _describe(value):
    """A short ASCII description of an unexpected value."""
    if type(value) is str:
        return repr(value.encode("ascii", "backslashreplace").decode("ascii"))
    return "<%s>" % type(value).__name__


def _encode(value):
    try:
        return value.encode("utf-8")
    except UnicodeError:
        return None


def _check_app_id(value):
    """Return the validated application id or raise a named code."""
    if type(value) is not str:
        raise BadgeModelError(CODE_INVALID_APP_ID,
                              "application id is not text")
    if not value:
        raise BadgeModelError(CODE_EMPTY_APP_ID, "application id is empty")
    raw = _encode(value)
    if raw is None:
        raise BadgeModelError(CODE_INVALID_APP_ID,
                              "application id is not encodable")
    if len(raw) > MAX_APP_ID_BYTES:
        raise BadgeModelError(CODE_APP_ID_TOO_LONG,
                              "application id exceeds %d bytes"
                              % MAX_APP_ID_BYTES)
    if _APP_ID.fullmatch(value) is None:
        raise BadgeModelError(CODE_INVALID_APP_ID,
                              "application id has invalid characters")
    return value


def _check_identity(value):
    """Return the validated identity or raise a named code."""
    if value is None:
        raise BadgeModelError(CODE_MISSING_IDENTITY,
                              "a notification row has no identity")
    if type(value) is not str:
        raise BadgeModelError(CODE_MISSING_IDENTITY,
                              "identity is not text")
    if not value:
        raise BadgeModelError(CODE_MISSING_IDENTITY, "identity is empty")
    for char in value:
        code = ord(char)
        if code in _UNSAFE_CODES or 0xD800 <= code <= 0xDFFF:
            raise BadgeModelError(CODE_INVALID_IDENTITY,
                                  "identity contains an unsafe character")
    raw = _encode(value)
    if raw is None:
        raise BadgeModelError(CODE_INVALID_IDENTITY,
                              "identity is not encodable")
    if len(raw) > MAX_IDENTITY_BYTES:
        raise BadgeModelError(CODE_INVALID_IDENTITY,
                              "identity exceeds %d bytes"
                              % MAX_IDENTITY_BYTES)
    return value


def _normalise_urgency(candidate, unknown):
    """Map one urgency onto the three levels, recording unknown values once."""
    value = _field(candidate, "urgency")
    if value is None:
        return NORMAL
    if type(value) is str and value in URGENCY_LEVELS:
        return value
    unknown[_describe(value)] = unknown.get(_describe(value), 0) + 1
    return NORMAL


def _sequence(value):
    """Return a list/tuple unchanged; anything else is not a row sequence."""
    if isinstance(value, (list, tuple)):
        return value
    return None


def _rendered_index(rendered):
    """Map identity -> set of application ids the panel rendered.

    A rendered row without an application id contributes an empty set, so the
    join still works on identity alone when the caller omits ``app``.
    """
    index = {}
    for row in rendered:
        identity = _field(row, "identity")
        if type(identity) is not str or not identity:
            continue
        app = _field(row, "app")
        apps = index.setdefault(identity, set())
        if type(app) is str and app:
            apps.add(app)
    return index


def _check_read_state(read_state):
    """Reject a read-state argument that cannot answer per identity."""
    if read_state is None or isinstance(read_state, Mapping):
        return
    if callable(getattr(read_state, "is_read", None)):
        return
    raise BadgeModelError(
        CODE_BAD_READ_STATE,
        "read state must be None, a mapping or an is_read() provider")


def _unknown_read_notice(unknown):
    """One line for every unexpected read-state value, or nothing."""
    if not unknown:
        return []
    return ["%d notification(s) had an unknown read state (%s); "
            "counted as unread"
            % (sum(unknown.values()), ", ".join(sorted(unknown)))]


def _read_index(read_state, identities):
    """Resolve the read state for the given identities, once per identity.

    Returns ``(read_identities, notices)``. Unknown read values and a raising
    source count as unread; each anomaly class is reported once.
    """
    read = set()
    if read_state is None:
        return read, []

    if isinstance(read_state, Mapping):
        unknown = {}
        for identity in identities:
            try:
                value = read_state.get(identity)
            except Exception:
                unknown["<unreadable mapping>"] = (
                    unknown.get("<unreadable mapping>", 0) + 1)
                continue
            if value is None or value is False or value == "unread":
                continue
            if value is True or value == "read":
                read.add(identity)
                continue
            label = _describe(value)
            unknown[label] = unknown.get(label, 0) + 1
        return read, _unknown_read_notice(unknown)

    probe = getattr(read_state, "is_read", None)
    if callable(probe):
        errors = 0
        unknown = {}
        for identity in identities:
            try:
                value = probe(identity)
            except Exception:
                errors += 1
                continue
            if value is True:
                read.add(identity)
            elif value is False or value is None:
                continue
            else:
                label = _describe(value)
                unknown[label] = unknown.get(label, 0) + 1
        notices = []
        if errors:
            notices.append(
                "the read state source raised for %d notification(s); "
                "counted as unread" % errors)
        notices.extend(_unknown_read_notice(unknown))
        return read, notices

    raise BadgeModelError(
        CODE_BAD_READ_STATE,
        "read state must be None, a mapping or an is_read() provider")


def _zero_view(status, reason, unrendered):
    return BadgeView(status=status, reason=reason,
                     status_line=STATUS_LINES[reason], total=0, badges=(),
                     unrendered=unrendered, notices=())


def build_badge(rows, rendered_rows, *, read_state=None):
    """Return the pure badge view for ``rows`` filtered by ``rendered_rows``.

    ``rows`` are the notification rows (``app_id``, ``identity``, optional
    ``urgency``); ``rendered_rows`` are the panel model's rendered rows, which
    already exclude dismissals. ``read_state`` is per-identity, as described in
    the module docstring. Raises :class:`BadgeModelError` for a documented
    input defect; every other condition degrades to a zero badge with a reason.
    """
    row_sequence = _sequence(rows)
    if row_sequence is None:
        raise BadgeModelError(CODE_BAD_ROWS, "rows must be a list or tuple")
    if len(row_sequence) > MAX_ROWS:
        raise BadgeModelError(CODE_TOO_MANY_ROWS,
                              "at most %d rows are accepted" % MAX_ROWS)
    _check_read_state(read_state)

    candidates = []
    applications = set()
    unknown_urgency = {}
    for row in row_sequence:
        app_id = _check_app_id(_field(row, "app_id"))
        identity = _check_identity(_field(row, "identity"))
        applications.add(app_id)
        candidates.append(_Candidate(
            app_id=app_id, identity=identity,
            urgency=_normalise_urgency(row, unknown_urgency)))
    if len(applications) > MAX_APPS:
        raise BadgeModelError(
            CODE_TOO_MANY_APPS,
            "at most %d applications are accepted" % MAX_APPS)

    rendered_sequence = _sequence(rendered_rows)
    if rendered_sequence is None:
        return _zero_view(STATUS_ABSENT, REASON_RENDERED_ABSENT,
                          len(candidates))
    if len(rendered_sequence) > len(candidates):
        raise BadgeModelError(
            CODE_RENDERED_EXCEEDS_ROWS,
            "the rendered rows outnumber the rows they filter")

    rendered = _rendered_index(rendered_sequence)
    if rendered_sequence and not any(candidate.identity in rendered
                                     for candidate in candidates):
        # Two views with nothing usable in common describe different snapshots.
        return _zero_view(STATUS_STALE, REASON_RENDERED_STALE,
                          len(candidates))

    identities = []
    seen_identity = set()
    for candidate in candidates:
        if candidate.identity in seen_identity:
            continue
        seen_identity.add(candidate.identity)
        if candidate.identity in rendered:
            identities.append(candidate.identity)
    read, read_notices = _read_index(read_state, identities)

    unread = {}
    urgent = {}
    suppressed = {}
    seen = set()
    unrendered = 0
    mismatched = 0
    for candidate in candidates:
        apps = rendered.get(candidate.identity)
        if apps is None:
            unrendered += 1
            continue
        if apps and candidate.app_id not in apps:
            # The panel shows this notification under another application.
            unrendered += 1
            mismatched += 1
            continue
        if candidate.identity in seen:
            suppressed[candidate.app_id] = (
                suppressed.get(candidate.app_id, 0) + 1)
            continue
        seen.add(candidate.identity)
        if candidate.identity in read:
            continue
        unread[candidate.app_id] = unread.get(candidate.app_id, 0) + 1
        if candidate.urgency == URGENT:
            urgent[candidate.app_id] = urgent.get(candidate.app_id, 0) + 1

    # An application keeps an entry while it has a count or a suppressed
    # duplicate, so no reported number is silently dropped.
    badges = tuple(
        AppBadge(app_id=app_id, unread=unread.get(app_id, 0),
                 urgent=urgent.get(app_id, 0),
                 suppressed=suppressed.get(app_id, 0))
        for app_id in sorted(set(unread) | set(suppressed)))

    notices = []
    if unknown_urgency:
        notices.append(
            "%d notification(s) had an unknown urgency (%s); counted as normal"
            % (sum(unknown_urgency.values()),
               ", ".join(sorted(unknown_urgency))))
    notices.extend(read_notices)
    if mismatched:
        notices.append(
            "%d notification(s) matched a rendered identity under a different "
            "application id; not counted" % mismatched)

    return BadgeView(
        status=STATUS_OK, reason=REASON_NONE, status_line="",
        total=sum(badge.unread for badge in badges), badges=badges,
        unrendered=unrendered, notices=tuple(notices))
