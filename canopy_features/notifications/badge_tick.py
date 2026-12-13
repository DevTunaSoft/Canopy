"""Decide when the dock badge document has to be written.

Three pieces already exist and deliberately do not know about each other:

* :mod:`canopy_features.notifications.badge_model` projects notification rows
  onto per-application unread counts;
* ``badge_document`` (#1006) writes that projection atomically to the file the
  compiled shell watches;
* the shell watches the file and republishes it as
  ``canopyNotificationBadges``.

Nothing decided *when* the document should be written, so the writer had no
caller. This module is that decision, and only that decision.

Design rules
------------

* **Pure and clock-free.** :func:`tick` opens no file, starts no thread, reads
  no environment and calls no clock. The caller passes the rows, the current
  dismissals, its own ``now`` and the digest of the last document it wrote; the
  function returns a decision or ``None``. It is fully testable without a
  filesystem, a Qt object or time passing.

* **Change-driven, not tick-driven.** A write is proposed only when the
  projected document's bytes differ from the bytes of the last document
  written.
  Equality is decided by a SHA-256 digest carried in from the previous call, so
  an unchanged tick costs one projection and no write. The document has no
  timestamp field, so ``now`` can never make an identical document differ.

* **Every real change writes.** A row appearing, a row disappearing, a
  dismissal being applied, an urgency/count/status change and a read-state
  change all change the projected bytes and therefore produce a write the first
  time they are seen. Seeing the same change again is not a second write.

* **A refused build publishes absence.** If the model rejects a hostile row or
  an invalid application id, returning ``None`` would leave the previous good
  count on the dock. :func:`tick` instead returns the ``absent`` document with
  ``reason: "build-failed"`` and carries the model's named code separately in
  :attr:`TickDecision.refusal`. The absent document is byte-for-byte the one
  ``badge_document.absent_badge_document()`` produces (#1006), because the
  watcher accepts exactly that shape.

* **Two memories, both the caller's.** ``tick`` keeps no module state and no
  cache. The only input that remembers anything is ``last_digest``; the only
  output that must be remembered is :attr:`TickDecision.digest`. At most one
  document is returned per call.

* **Dismissals are applied, never guessed.** ``dismissed`` accepts a collection
  of identities, an ``identity -> state`` mapping, a single dismissal record or
  a store-like object exposing ``is_dismissed(identity)``. A record may carry
  an ``at``/``dismissed_at``/``timestamp``; it is applied once ``now`` reaches
  it, so the caller can schedule and the tick stays clock-free. A record
  without a timestamp is due immediately, and an incomparable clock applies the
  record rather than silently losing a user's dismissal.

Example::

    decision = tick(rows, dismissed, now, last_digest=last_digest)
    if decision is not None:
        write_badge_document_bytes(decision.document)   # caller-owned I/O
        last_digest = decision.digest
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass

from canopy_features.notifications.badge_model import (
    STATUS_ABSENT,
    build_badge,
)

__all__ = [
    "MAX_WRITES_PER_TICK",
    "REASON_BUILD_FAILED",
    "REASON_CHANGED",
    "REASON_DISMISSAL",
    "REASON_INITIAL",
    "REASON_REFUSED",
    "STATUS_LINE_BUILD_FAILED",
    "BadgeTickError",
    "TickDecision",
    "document_bytes",
    "document_digest",
    "tick",
]

# One call never proposes more than one document. The constant exists so a
# caller (and a test) can assert the bound instead of believing a comment.
MAX_WRITES_PER_TICK = 1

# Decision reasons. They name *why this call proposes a write*, not what kind
# of row changed: with only a digest as memory the tick cannot honestly diff
# two row sets apart from "the bytes differ".
REASON_INITIAL = "initial"
REASON_CHANGED = "changed"
REASON_DISMISSAL = "dismissal"
REASON_REFUSED = "refused"

# Mirror badge_document (#1006) exactly. The document this module returns is
# handed to that writer (or written by the host), and the watcher refuses a
# document whose degraded status is not zero-with-a-reason.
REASON_BUILD_FAILED = "build-failed"
STATUS_LINE_BUILD_FAILED = (
    "Badge unavailable - the badge document could not be built")

# Dismissal record fields consulted, in order. A record can carry a sequence or
# a timestamp; a value that is not comparable to ``now`` is applied rather than
# dropped.
_TIMESTAMP_FIELDS = ("at", "dismissed_at", "timestamp", "dismissedAt")

# The only keys a document may carry; pinned so a future edit cannot smuggle a
# timestamp (and a per-tick rewrite) into the projection.
_DOCUMENT_KEYS = frozenset((
    "status", "reason", "status_line", "total", "counts", "breakdown",
    "unrendered", "notices",
))


class BadgeTickError(ValueError):
    """A caller input that cannot be interpreted is named, never guessed."""

    def __init__(self, code, detail=""):
        self.code = code
        self.detail = detail
        super().__init__("%s: %s" % (code, detail) if detail else code)

    def __str__(self):
        if self.detail:
            return "%s: %s" % (self.code, self.detail)
        return self.code


@dataclass(frozen=True)
class TickDecision:
    """One proposed write: the whole document plus why it is proposed.

    ``document`` is the exact eight-key mapping the watcher accepts;
    ``digest`` is the SHA-256 of the bytes :func:`document_bytes` produces from
    it, which the caller carries into the next call as ``last_digest``.
    ``refusal`` is the model's named code when the build was refused, else
    ``None``. ``dismissal_applied`` counts the rows this call removed because
    their identity was dismissed.

    The decision unpacks as ``document, reason`` for callers that only need the
    two values the contract describes.
    """

    document: dict
    reason: str
    digest: str
    refusal: "str | None" = None
    dismissal_applied: int = 0

    def __iter__(self):
        return iter((self.document, self.reason))

    def as_tuple(self):
        """``(document, reason)``, the shape the task specifies."""
        return self.document, self.reason


def document_bytes(document):
    """Return the exact ASCII bytes a writer publishes for ``document``.

    Identical to ``badge_document.serialize_badge_document`` (#1006):
    compact separators, insertion order, ``ensure_ascii=True`` and one
    trailing newline. Keeping the serialisation here means the digest the tick
    returns describes the bytes the writer will actually put on disk.
    """
    text = json.dumps(
        document, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    return (text + "\n").encode("ascii")


def document_digest(document):
    """The SHA-256 hex digest of :func:`document_bytes` for ``document``."""
    return hashlib.sha256(document_bytes(document)).hexdigest()


def _field(row, name):
    """Read one field without letting a hostile container raise."""
    try:
        if isinstance(row, Mapping):
            return row.get(name)
        return getattr(row, name, None)
    except Exception:
        return None


def _record_identity(entry):
    """The identity a dismissal entry names, or ``None``."""
    if type(entry) is str:
        return entry or None
    value = _field(entry, "identity")
    if type(value) is str and value:
        return value
    return None


def _record_is_due(entry, now):
    """True when a dismissal record has reached the caller's clock.

    A plain identity string is always due. A record without a timestamp is due
    immediately. An absent or incomparable clock applies the record: hiding a
    row the user dismissed is worse than showing it one tick longer, and this
    function cannot know which clock types the host uses.
    """
    if type(entry) is str or now is None:
        return True
    timestamp = None
    for name in _TIMESTAMP_FIELDS:
        timestamp = _field(entry, name)
        if timestamp is not None:
            break
    if timestamp is None:
        return True
    try:
        return timestamp <= now
    except Exception:
        return True


def _dismissed_identities(dismissed, now, identities):
    """Normalise every accepted ``dismissed`` shape into a frozenset.

    The shapes are a single identity, an iterable of identities or records, a
    mapping of identity to state/record, and a store-like object with
    ``is_dismissed(identity)``. Malformed entries are ignored rather than
    hiding rows; a probe that raises leaves its row visible.
    """
    if dismissed is None:
        return frozenset()
    if type(dismissed) is str:
        return frozenset((dismissed,)) if dismissed else frozenset()

    probe = getattr(dismissed, "is_dismissed", None)
    if not isinstance(dismissed, Mapping) and callable(probe):
        found = set()
        for identity in identities:
            try:
                if probe(identity) is True:
                    found.add(identity)
            except Exception:
                continue
        return frozenset(found)

    if isinstance(dismissed, Mapping):
        direct = _record_identity(dismissed)
        if direct is not None and "identity" in dismissed:
            # A single dismissal record passed on its own.
            return frozenset((direct,)) if _record_is_due(dismissed, now) \
                else frozenset()
        found = set()
        try:
            items = list(dismissed.items())
        except Exception:
            return frozenset()
        for identity, state in items:
            if type(identity) is not str or not identity:
                continue
            if state is False or state is None:
                continue
            if isinstance(state, Mapping) or hasattr(state, "identity"):
                if not _record_is_due(state, now):
                    continue
            elif not state:
                continue
            found.add(identity)
        return frozenset(found)

    try:
        entries = iter(dismissed)
    except Exception:
        return frozenset()
    found = set()
    try:
        for entry in entries:
            identity = _record_identity(entry)
            if identity is None:
                continue
            if _record_is_due(entry, now):
                found.add(identity)
    except Exception:
        # A container that fails halfway yields what was readable; the caller's
        # rows are still projected and a changed document still writes.
        pass
    return frozenset(found)


def _live_rows(rows, dismissed):
    """Return ``(rows_to_count, rows_removed, rendered_rows)``.

    A non-list/tuple ``rows`` is passed through unchanged so
    ``badge_model.build_badge`` names the defect (``bad-rows``) instead of this
    module inventing one. Rendered rows are built from exactly the rows left
    after dismissals, which is the panel's own authority rule.
    """
    if not isinstance(rows, (list, tuple)):
        return rows, 0, ()
    live = []
    removed = 0
    for row in rows:
        identity = _field(row, "identity")
        if type(identity) is str and identity in dismissed:
            removed += 1
            continue
        live.append(row)
    rendered = []
    for row in live:
        app = _field(row, "app_id")
        if app is None:
            app = _field(row, "app")
        rendered.append({"identity": _field(row, "identity"), "app": app})
    return live, removed, rendered


def _absent_document():
    """The refused-build document, byte-compatible with #1006."""
    return {
        "status": STATUS_ABSENT,
        "reason": REASON_BUILD_FAILED,
        "status_line": STATUS_LINE_BUILD_FAILED,
        "total": 0,
        "counts": {},
        "breakdown": [],
        "unrendered": 0,
        "notices": [REASON_BUILD_FAILED],
    }


def _failure_code(exc):
    """The model's named code, or the exception class, as short ASCII."""
    code = getattr(exc, "code", None)
    if type(code) is str and code:
        return code
    name = type(exc).__name__
    return name.encode("ascii", "backslashreplace").decode("ascii")


def _project(rows, dismissed, now, read_state):
    """Build ``(document, removed)``; raises exactly what the model raises."""
    identities = []
    if isinstance(rows, (list, tuple)):
        for row in rows:
            identity = _field(row, "identity")
            if type(identity) is str and identity:
                identities.append(identity)
    suppressed = _dismissed_identities(dismissed, now, identities)
    live, removed, rendered = _live_rows(rows, suppressed)
    view = build_badge(live, rendered, read_state=read_state)
    document = view.as_dict()
    # Fail closed if the projection ever drifts from the document contract.
    if frozenset(document) != _DOCUMENT_KEYS:
        raise BadgeTickError(
            "bad-document", "the projection does not carry the eight keys")
    return document, removed


def tick(rows, dismissed, now, last_digest=None, *, read_state=None):
    """Return ``None`` or the one document the caller should write, and why.

    ``rows`` are notification rows (``app_id``, ``identity``, optional
    ``urgency``); ``dismissed`` is any shape :func:`_dismissed_identities`
    accepts; ``now`` is the caller's clock, consulted only for timestamped
    dismissal records. ``last_digest`` is the digest returned by the previous
    non-``None`` decision (``None`` on the first tick). ``read_state`` is
    forwarded unchanged to ``badge_model.build_badge``.

    ``None`` means the projected bytes equal the last document's bytes, so
    writing would wake the watcher for no change. Otherwise a
    :class:`TickDecision` is returned with the complete document, a decision
    reason, the digest to carry forward and (on a refusal) the model's code.

    A build the model refuses produces the ``absent`` document, never ``None``
    and never the previous ``ok`` document: skipping the write would leave the
    last good count on screen.
    """
    if last_digest is not None and type(last_digest) is not str:
        raise BadgeTickError(
            "bad-last-digest", "last digest must be text or None")
    if last_digest == "":
        last_digest = None

    refusal = None
    removed = 0
    try:
        document, removed = _project(rows, dismissed, now, read_state)
    except Exception as exc:  # fail closed: never keep the last good count
        document = _absent_document()
        refusal = _failure_code(exc)

    digest = document_digest(document)
    if last_digest is not None and digest == last_digest:
        return None

    if refusal is not None:
        reason = REASON_REFUSED
    elif removed:
        reason = REASON_DISMISSAL
    elif last_digest is None:
        reason = REASON_INITIAL
    else:
        reason = REASON_CHANGED
    return TickDecision(document=document, reason=reason, digest=digest,
                        refusal=refusal, dismissal_applied=removed)
