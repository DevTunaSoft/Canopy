"""Pure join of host snapshot rows and remembered dismissals.

The Classic notification centre renders the rows produced by
:class:`~canopy_features.notifications.host_snapshot_producer.HostSnapshotProducer`
and must honour the user's dismissals persisted by the dismissal store. This
module is the decision layer between the two: it takes one bounded snapshot and
one store handle and returns exactly the rows the panel should draw.

Design rules
------------

* **Pure decision, no I/O.** The model touches no file, socket, clock,
  process, environment, Qt object or QML. It reads the caller's snapshot, asks
  the injected handle four questions and returns frozen value objects. Every
  branch is testable with a fake handle.

* **Narrow store contract.** The handle is used only through
  :class:`DismissalStoreHandle`:

  - ``is_dismissed(identity) -> bool``
  - ``dismiss(identity, *, sequence=None, timestamp=None) -> bool``
  - ``prune(older_than) -> int``
  - ``status: str`` (read-only)
  - ``writable: bool`` (read-only)

  The last two exist because a store can degrade. They match the durable
  store's public surface (``ok``/``missing`` for a usable document,
  ``corrupt``/``oversized``/``unreadable`` for damage,
  ``unsupported_version`` for a newer schema, and ``writable=False`` for a
  read-only store). A fake implements the same five members; no import of the
  concrete store is required.

* **Stable identity.** The host snapshot's ``id`` is the only field the host
  guarantees to be stable and unique per event, so it is the identity input.
  :func:`panel_identity` returns a domain-tagged, length-framed SHA-256 hex
  digest (64 lowercase hex characters) of that id. The digest is what the
  dismissal store remembers, and it is unchanged across restarts because it
  depends on nothing but the id. A row whose ``id`` is absent, blank,
  non-text, oversized or contains a control character has no computable
  identity: it is still rendered, with Dismiss unavailable and the named
  reason ``identity-unavailable``. A row that is not a mapping or a record
  object at all is rendered with empty display fields and the reason
  ``malformed-row``. Neither is ever silently dropped.

* **Dismiss once per identity.** Two rows carrying the same identity would
  offer the same Dismiss action twice and could disagree after one click, so
  only the first occurrence is rendered. The first occurrence keeps its
  position, which also preserves the snapshot's newest-first ordering.

* **Optional store.** The handle is optional. ``NotificationPanelModel()``
  still renders every row the snapshot carries, marks Dismiss unavailable and
  never hides anything; it simply keeps no decision. Passing a handle is what
  makes a dismissal outlive the process, so a caller that has nowhere durable
  to write can omit it instead of losing rows.

* **Degraded store.** If the handle reports ``corrupt``, ``oversized``,
  ``unreadable``, ``unsupported_version`` or ``writable=False``, every row is
  still rendered, every row's Dismiss is unavailable, and the view carries one
  ASCII status line naming the state. The model does not call
  ``is_dismissed`` in that case, so a damaged document can never hide a row.
  An unrecognised state, a handle missing a required member or a handle that
  raises is treated the same way, with the state reported as ``error``: the
  panel degrades loudly instead of failing quietly.

* **A refusal is never a disappearance.**
  :meth:`NotificationPanelModel.dismiss` keeps no optimistic state: a
  dismissal only hides a row once the store says it remembers it. When the
  store names why it refused (``store_full``,
  ``corrupt_document``, ``write_failed``, ``path_unwritable``, ...), the model
  raises :class:`PanelDismissalRefused` with that code instead of returning a
  bare ``False``, and the row stays visible, because silently hiding a
  notification the user did not clear is worse than showing it again. An
  invalid identity, an absent handle and an unnamed handle failure still
  return ``False``.

* **Bounded.** At most :data:`MAX_ROWS` (200) input rows are considered, in
  snapshot order, and at most that many are returned. Display strings are
  clamped to the notification-centre model bounds (app 64, summary 120, body
  280, topic 64 characters) and control characters are removed from display
  text only; they never change identity. No exception from a malformed row or
  a misbehaving store escapes :meth:`NotificationPanelModel.render`.

* **One prune at construction.** ``prune(older_than)`` is called exactly once
  from ``__init__``, so opening the panel is the only time the model asks the
  store to forget old decisions. The default horizon ``0`` forgets nothing;
  the host supplies a real sequence or timestamp horizon when it has one.

This module does not draw pixels, wire QML, connect a daemon or claim visual
acceptance. Those remain separate host-owned steps.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

__all__ = [
    "IDENTITY_DOMAIN",
    "MAX_APP_CHARS",
    "MAX_BODY_CHARS",
    "MAX_HORIZON_CHARS",
    "MAX_ID_BYTES",
    "MAX_ID_CHARS",
    "MAX_ROWS",
    "MAX_SEQUENCE",
    "MAX_SUMMARY_CHARS",
    "MAX_TOPIC_CHARS",
    "REASON_IDENTITY_UNAVAILABLE",
    "REASON_MALFORMED_ROW",
    "REASON_NONE",
    "REASON_STORE_DEGRADED",
    "STATUS_CORRUPT",
    "STATUS_ERROR",
    "STATUS_LINES",
    "STATUS_OK",
    "STATUS_OVERSIZED",
    "STATUS_READ_ONLY",
    "STATUS_UNAVAILABLE",
    "STATUS_UNREADABLE",
    "STATUS_UNSUPPORTED_VERSION",
    "DismissalStoreHandle",
    "NotificationPanelModel",
    "PanelDismissalRefused",
    "PanelModelError",
    "PanelRow",
    "PanelView",
    "panel_identity",
]

# One panel can never render more rows than this, whatever the snapshot size.
MAX_ROWS = 200

# The host snapshot's own id bound; the digest input is never larger.
MAX_ID_CHARS = 64
MAX_ID_BYTES = 64

# The Classic notification-centre model's accepted display bounds.
MAX_APP_CHARS = 64
MAX_SUMMARY_CHARS = 120
MAX_BODY_CHARS = 280
MAX_TOPIC_CHARS = 64

# A prune horizon is either this maximum sequence or one timestamp.
MAX_SEQUENCE = 2**63 - 1
MAX_HORIZON_CHARS = 64

IDENTITY_DOMAIN = b"canopy.notification.panel.v1\x00"
_IDENTITY_RE = re.compile(r"[0-9a-f]{64}\Z")

# Store states the model understands. ``missing`` is a healthy empty store and
# is reported as ``ok``; every other non-ok state makes dismissal unavailable.
STATUS_OK = "ok"
STATUS_CORRUPT = "corrupt"
STATUS_OVERSIZED = "oversized"
STATUS_UNREADABLE = "unreadable"
STATUS_UNSUPPORTED_VERSION = "unsupported_version"
STATUS_READ_ONLY = "read_only"
STATUS_UNAVAILABLE = "unavailable"
STATUS_ERROR = "error"

_HEALTHY_STORE_STATUSES = frozenset({"ok", "missing"})
_DAMAGED_STORE_STATUSES = frozenset({STATUS_CORRUPT, STATUS_OVERSIZED,
                                     STATUS_UNREADABLE})

REASON_NONE = ""
REASON_IDENTITY_UNAVAILABLE = "identity-unavailable"
REASON_MALFORMED_ROW = "malformed-row"
REASON_STORE_DEGRADED = "store-degraded"

STATUS_LINES = {
    STATUS_CORRUPT:
        "Dismissals unavailable - the dismissal store is corrupt",
    STATUS_OVERSIZED:
        "Dismissals unavailable - the dismissal store file is too large",
    STATUS_UNREADABLE:
        "Dismissals unavailable - the dismissal store could not be read",
    STATUS_UNSUPPORTED_VERSION:
        "Dismissals unavailable - the dismissal store uses a newer schema",
    STATUS_READ_ONLY:
        "Dismissals unavailable - the dismissal store is read-only",
    STATUS_UNAVAILABLE:
        "Dismissals unavailable - no dismissal store is connected",
    STATUS_ERROR:
        "Dismissals unavailable - the dismissal store is unusable",
}

_ROW_FIELDS = ("id", "title", "body", "source", "topic")
_UNSAFE_CODES = frozenset(range(0, 32)) | {127}


class PanelModelError(ValueError):
    """A constructor argument is not a valid panel-model argument."""


class PanelDismissalRefused(PanelModelError):
    """The store named why it refused a dismissal.

    ``code`` is the store's own machine-readable code (``store_full``,
    ``corrupt_document``, ``write_failed``, ``path_unwritable``, ...). The
    refusal is raised rather than returned so a click that did not clear the
    row cannot be mistaken for one that did; the row itself stays visible.
    """

    def __init__(self, code, detail=""):
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


# Named codes are short lowercase tokens; anything else is treated as unnamed.
_CODE_RE = re.compile(r"[a-z0-9][a-z0-9_]{0,63}\Z")


def _named_code(value):
    """Return a store-provided failure code, or ``""`` when it is unnamed."""
    if value is None:
        return ""
    try:
        code = getattr(value, "code", "")
    except Exception:
        return ""
    if type(code) is not str or _CODE_RE.fullmatch(code) is None:
        return ""
    return code


class DismissalStoreHandle(Protocol):
    """The only surface the panel model uses on a dismissal store.

    The two read-only state members are what let :meth:`render` decide whether
    dismissal can be offered at all; a fake needs no other behaviour.
    """

    status: str
    writable: bool

    def is_dismissed(self, identity: str) -> bool:
        """True only when this exact 64-hex identity was dismissed."""

    def dismiss(self, identity: str, *, sequence=None, timestamp=None) -> bool:
        """Remember one decision; False means it was not persisted."""

    def prune(self, older_than):
        """Forget decisions older than a sequence or timestamp horizon."""


@dataclass(frozen=True)
class PanelRow:
    """One row the notification centre may draw.

    ``identity`` is the 64-hex dismissal identity, or ``None`` when it could
    not be computed. ``reason`` names why Dismiss is unavailable and is empty
    exactly when ``dismiss_available`` is true.
    """

    identity: object
    app: str
    summary: str
    body: str
    topic: str
    dismiss_available: bool
    reason: str

    def as_dict(self):
        return {"identity": self.identity, "app": self.app,
                "summary": self.summary, "body": self.body,
                "topic": self.topic,
                "dismiss_available": self.dismiss_available,
                "reason": self.reason}


@dataclass(frozen=True)
class PanelView:
    """The whole rendered panel: ordered rows plus one store status line."""

    rows: tuple
    status: str
    status_line: str
    degraded: bool
    truncated: bool

    def as_dict(self):
        return {"rows": [row.as_dict() for row in self.rows],
                "status": self.status, "status_line": self.status_line,
                "degraded": self.degraded, "truncated": self.truncated}


@dataclass(frozen=True)
class _Candidate:
    identity: object
    app: str
    summary: str
    body: str
    topic: str
    reason: str


@dataclass(frozen=True)
class _StoreProbe:
    state: str
    usable: bool


def _validate_horizon(horizon):
    """Return a valid prune horizon or raise for a caller bug."""
    if type(horizon) is int:
        if 0 <= horizon <= MAX_SEQUENCE:
            return horizon
        raise PanelModelError(
            "prune horizon must be an integer in 0..%d" % MAX_SEQUENCE)
    if type(horizon) is str:
        if len(horizon) > MAX_HORIZON_CHARS:
            raise PanelModelError("prune horizon is too long")
        for char in horizon:
            code = ord(char)
            if code < 32 or code == 127 or 0xD800 <= code <= 0xDFFF:
                raise PanelModelError("prune horizon contains an unsafe char")
        try:
            horizon.encode("utf-8")
        except UnicodeError:
            raise PanelModelError("prune horizon is not encodable") from None
        return horizon
    raise PanelModelError("prune horizon must be an integer or timestamp")


def panel_identity(host_id):
    """Return the stable 64-hex dismissal identity for one host row id.

    ``None`` means the id cannot identify a notification (absent, blank,
    non-text, oversized, control characters or unencodable). Length-prefixing
    keeps the encoding injective, so no id value can forge a component
    boundary.
    """
    if type(host_id) is not str or not host_id:
        return None
    if len(host_id) > MAX_ID_CHARS:
        return None
    for char in host_id:
        code = ord(char)
        if code in _UNSAFE_CODES or 0xD800 <= code <= 0xDFFF:
            return None
    try:
        raw = host_id.encode("utf-8")
    except UnicodeError:
        return None
    if not raw or len(raw) > MAX_ID_BYTES:
        return None
    payload = b"".join((IDENTITY_DOMAIN,
                        str(len(raw)).encode("ascii"), b":", raw))
    return hashlib.sha256(payload).hexdigest()


def _is_identity(value):
    return type(value) is str and _IDENTITY_RE.fullmatch(value) is not None


def _safe_field(row, name):
    """Read one field without letting a hostile container raise."""
    try:
        if isinstance(row, Mapping):
            return row.get(name)
        return getattr(row, name, None)
    except Exception:
        return None


def _is_structured_row(row):
    if isinstance(row, Mapping):
        return True
    # ``str`` has a ``.title`` method and ``int``/``None`` are never rows;
    # without this guard a plain string would look like a record object.
    if isinstance(row, (str, bytes, bytearray, int, float, bool,
                        type(None))):
        return False
    try:
        return any(hasattr(row, name) for name in _ROW_FIELDS)
    except Exception:
        return False


def _clean_text(value, limit):
    """Clamp one display string and drop control/surrogate characters."""
    if type(value) is not str or not value:
        return ""
    kept = []
    for char in value:
        code = ord(char)
        if code in _UNSAFE_CODES or 0xD800 <= code <= 0xDFFF:
            continue
        kept.append(char)
    return "".join(kept)[:limit]


def _snapshot_rows(snapshot):
    """Extract the row sequence from the accepted snapshot shapes.

    Accepts a ``HostSnapshot``-like object (``.records``), its ``as_dict()``
    mapping, or a plain list/tuple of rows. Anything else yields no rows.
    """
    if snapshot is None:
        return ()
    try:
        if isinstance(snapshot, Mapping):
            candidate = snapshot.get("records")
        elif isinstance(snapshot, (list, tuple)):
            candidate = snapshot
        else:
            candidate = getattr(snapshot, "records", None)
    except Exception:
        return ()
    if isinstance(candidate, (list, tuple)):
        return candidate
    return ()


class NotificationPanelModel:
    """Join one host snapshot with one dismissal store, purely.

    The store is optional: without one the model still renders every row and
    offers no dismissal, so a caller with no durable handle loses no rows.
    Construction performs the single ``prune`` call when a store is present.
    :meth:`render` is repeatable and stateless: a later snapshot re-reads the
    store, so a new dismissal observed through :meth:`dismiss` disappears on
    the next render, and a refused one does not.
    """

    def __init__(self, store: Any = None, *, prune_horizon=0):
        self._store = store
        self._prune_horizon = _validate_horizon(prune_horizon)
        self._init_state = None
        self._prune_once()

    @property
    def store(self):
        """The handle this model reads and writes, or ``None``.

        It is the same object the badge should take as ``read_state``, so the
        panel's visible rows and the dock count are answered by one store.
        """
        return self._store

    # -- construction ----------------------------------------------------
    def _prune_once(self):
        """Call ``prune`` exactly once and record a failure without raising."""
        if self._store is None:
            self._init_state = STATUS_UNAVAILABLE
            return
        prune = getattr(self._store, "prune", None)
        if not callable(prune):
            self._init_state = STATUS_ERROR
            return
        try:
            prune(self._prune_horizon)
        except Exception:
            self._init_state = STATUS_ERROR

    # -- store state -----------------------------------------------------
    def _probe(self):
        """Classify the handle's reported state without ever raising."""
        if self._init_state is not None:
            return _StoreProbe(self._init_state, False)
        try:
            status = getattr(self._store, "status", None)
            writable = getattr(self._store, "writable", None)
        except Exception:
            return _StoreProbe(STATUS_ERROR, False)
        if type(status) is not str:
            return _StoreProbe(STATUS_ERROR, False)
        if status == STATUS_UNSUPPORTED_VERSION:
            return _StoreProbe(STATUS_UNSUPPORTED_VERSION, False)
        if status in _DAMAGED_STORE_STATUSES:
            return _StoreProbe(status, False)
        if status not in _HEALTHY_STORE_STATUSES:
            return _StoreProbe(STATUS_ERROR, False)
        if writable is True:
            try:
                if not callable(getattr(self._store, "is_dismissed", None)):
                    return _StoreProbe(STATUS_ERROR, False)
            except Exception:
                return _StoreProbe(STATUS_ERROR, False)
            return _StoreProbe(STATUS_OK, True)
        if writable is False:
            return _StoreProbe(STATUS_READ_ONLY, False)
        return _StoreProbe(STATUS_ERROR, False)

    # -- render ----------------------------------------------------------
    def render(self, snapshot):
        """Return the bounded rows to draw plus one store status line."""
        rows = _snapshot_rows(snapshot)
        truncated = len(rows) > MAX_ROWS
        if truncated:
            rows = rows[:MAX_ROWS]

        candidates = []
        seen = set()
        for row in rows:
            structured = _is_structured_row(row)
            identity = panel_identity(_safe_field(row, "id"))
            if identity is not None:
                if identity in seen:
                    # Offering Dismiss twice for one identity is a defect.
                    continue
                seen.add(identity)
            reason = REASON_NONE
            if identity is None:
                reason = (REASON_IDENTITY_UNAVAILABLE if structured
                          else REASON_MALFORMED_ROW)
            candidates.append(_Candidate(
                identity=identity,
                app=_clean_text(_safe_field(row, "source"), MAX_APP_CHARS),
                summary=_clean_text(_safe_field(row, "title"),
                                    MAX_SUMMARY_CHARS),
                body=_clean_text(_safe_field(row, "body"), MAX_BODY_CHARS),
                topic=_clean_text(_safe_field(row, "topic"), MAX_TOPIC_CHARS),
                reason=reason))

        probe = self._probe()
        dismissed = set()
        store = self._store
        if probe.usable and store is None:
            probe = _StoreProbe(STATUS_UNAVAILABLE, False)
        if probe.usable:
            try:
                for candidate in candidates:
                    if candidate.identity is None:
                        continue
                    if store.is_dismissed(candidate.identity) is True:
                        dismissed.add(candidate.identity)
            except Exception:
                # A store that raises is not trustworthy: show everything.
                probe = _StoreProbe(STATUS_ERROR, False)
                dismissed = set()

        rendered = []
        for candidate in candidates:
            if candidate.identity is not None and candidate.identity in dismissed:
                continue
            available = probe.usable and candidate.identity is not None
            if available:
                reason = REASON_NONE
            elif candidate.identity is None:
                reason = candidate.reason
            else:
                reason = REASON_STORE_DEGRADED
            rendered.append(PanelRow(
                identity=candidate.identity,
                app=candidate.app,
                summary=candidate.summary,
                body=candidate.body,
                topic=candidate.topic,
                dismiss_available=available,
                reason=reason))

        degraded = probe.state != STATUS_OK
        return PanelView(
            rows=tuple(rendered),
            status=probe.state,
            status_line=STATUS_LINES[probe.state] if degraded else "",
            degraded=degraded,
            truncated=truncated)

    # -- dismissal -------------------------------------------------------
    def visible_rows(self, snapshot):
        """The rows the centre may draw, as :meth:`render` decides them."""
        return self.render(snapshot).rows

    def _store_code(self):
        """The handle's named failure code, or ``""`` when it names none."""
        if self._store is None:
            return ""
        try:
            code = getattr(self._store, "last_error_code", "")
        except Exception:
            return ""
        if type(code) is not str or _CODE_RE.fullmatch(code) is None:
            return ""
        return code

    def dismiss(self, identity):
        """Ask the store to remember one decision.

        ``True`` means the store confirmed it remembers this identity and the
        next render will omit the row. ``False`` covers an invalid identity,
        an absent handle and a handle that failed without naming a reason.

        When the store names a failure code, :class:`PanelDismissalRefused` is
        raised with that code. Nothing is hidden before the store confirms it,
        so a refused click leaves the row visible instead of pretending the
        notification was cleared.
        """
        if not _is_identity(identity):
            return False
        if not self._probe().usable:
            code = self._store_code()
            if code:
                raise PanelDismissalRefused(
                    code, "dismissal refused; the store reports %s" % code)
            return False
        try:
            dismiss = getattr(self._store, "dismiss", None)
            if not callable(dismiss):
                return False
            stored = dismiss(identity)
        except Exception as exc:
            code = _named_code(exc)
            if code:
                raise PanelDismissalRefused(
                    code,
                    "dismissal refused; the store reports %s" % code) from exc
            return False
        if stored is True:
            return True
        code = self._store_code()
        if code:
            raise PanelDismissalRefused(
                code, "dismissal refused; the store reports %s" % code)
        return False
