"""Call the pure badge tick and publish its decision through an injected writer.

The seam is complete except for a caller:

* :mod:`canopy_features.notifications.badge_model` projects notification rows
  onto per-application unread counts;
* :mod:`canopy_features.notifications.badge_document` writes that projection
  atomically to ``$XDG_RUNTIME_DIR/canopy-classic-notification-badges.json``;
* :mod:`canopy_features.notifications.badge_tick` decides *whether* and *what*
  to write, but opens no file and calls no clock.

Nothing called the tick, so the writer had no caller and the dock stayed at
zero. :class:`BadgeService` is that caller and nothing else. A host wires it
once and calls :meth:`BadgeService.refresh` whenever its rows may have moved.

Design rules
------------

* **One decision, at most one write.** ``refresh`` forwards the caller's rows,
  dismissals and clock value to ``badge_tick.tick``. A ``None`` decision
  means the projected bytes equal the last document this service published: the
  writer is not called, no digest changes, and the result records one skipped
  write. A decision means the writer is called exactly once with
  ``(document, path)``.

* **The digest is the whole memory.** The service carries the ``digest`` of the
  last document it successfully published into the next call as
  ``last_digest``. That single value is the only state it holds. It does not
  cache rows, documents, clocks or counters, and it never reads the file it
  writes; equality is decided by :func:`tick`, not here.

* **A failed write does not advance the digest.** If the writer raises, the
  document is not on disk, so remembering its digest would make every later
  identical refresh skip forever and leave the dock at the previous count. The
  digest is left untouched and the next refresh offers the same document again.

* **A badge problem never reaches the panel.** The writer is the only component
  doing I/O, and its exception is caught, named and returned as
  :attr:`BadgeRefreshResult.failure`. ``refresh`` always returns a result; a
  hostile row set is already turned into an ``absent`` document by ``tick``, and
  a clock that raises degrades to ``now=None`` (``tick`` then applies dismissal
  records that carry no usable comparison rather than losing them).

* **Everything is injected.** ``clock`` is a callable returning the caller's
  current time, ``writer`` is a callable ``(document, path)``, and ``path`` is
  the document's path. A test needs no filesystem, no Qt object and no time to
  pass.

* **The counters describe one refresh.** :class:`BadgeRefreshResult` reports
  ``attempted``, ``written``, ``failed``, ``skipped`` and ``refused`` for the
  call that produced it, so a caller can emit exactly one log line per tick
  with :meth:`BadgeRefreshResult.log_line`. The service keeps no counter state.

* **Two services on one path are independent.** Each service remembers what it
  itself last published. Constructing or refreshing a second service over the
  same path does not reset, steal or otherwise corrupt the first service's
  digest; the atomic writer (#1006) remains the only shared truth on disk.

Example::

    service = BadgeService(clock=time.monotonic, writer=publish, path=target)
    result = service.refresh(rows, dismissed)
    log.info("%s", result.log_line())
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from canopy_features.notifications.badge_tick import tick

__all__ = [
    "REASON_ERROR",
    "REASON_UNCHANGED",
    "BadgeRefreshResult",
    "BadgeService",
]

# A tick that returns None has no reason of its own; the service names the skip.
REASON_UNCHANGED = "unchanged"

# The tick itself is defensive, but a badge must never take the panel down.
REASON_ERROR = "error"


def _failure_code(exc):
    """The short ASCII name to report for a failed writer call."""
    code = getattr(exc, "code", None)
    if type(code) is str and code:
        return code
    return type(exc).__name__


def _path_label(path):
    """The path as text, without raising for an unusual path-like value."""
    try:
        return os.fsdecode(os.fspath(path))
    except TypeError:
        return str(path)


def _log_value(value):
    """One ASCII, single-line rendering of a field for the per-tick log line."""
    return str(value).encode("unicode_escape").decode("ascii")


@dataclass(frozen=True, repr=False)
class BadgeRefreshResult:
    """What one :meth:`BadgeService.refresh` call did.

    ``attempted`` is the number of writer calls (0 or 1). ``written`` counts
    calls that returned, ``failed`` counts calls that raised, and
    ``skipped`` is 1 when the tick proposed nothing. ``refused`` is 1 when the
    tick's decision carried a build refusal (the absent document was the thing
    written). ``reason`` is the tick's decision reason, or ``"unchanged"`` for a
    skip. ``digest`` is the digest now remembered for the path (the previous one
    on a skip or a failed write).
    """

    path: str
    reason: "str | None" = None
    attempted: int = 0
    written: int = 0
    failed: int = 0
    skipped: int = 0
    refused: int = 0
    refusal: "str | None" = None
    failure: "str | None" = None
    digest: "str | None" = None

    @property
    def ok(self):
        """True when no writer call raised."""
        return self.failure is None

    @property
    def outcome(self):
        """``"written"``, ``"failed"``, ``"skipped"`` or ``"error"``."""
        if self.failure is not None and self.attempted == 0:
            return "error"
        if self.failed:
            return "failed"
        if self.skipped:
            return "skipped"
        return "written"

    def log_line(self):
        """One ASCII line naming the path, the reason and every counter."""
        parts = [
            "badge-refresh",
            "outcome=%s" % self.outcome,
            "path=%s" % _log_value(self.path),
            "reason=%s" % _log_value(self.reason or "none"),
            "attempted=%d" % self.attempted,
            "written=%d" % self.written,
            "failed=%d" % self.failed,
            "skipped=%d" % self.skipped,
            "refused=%d" % self.refused,
            "digest=%s" % (_log_value(self.digest[:12]) if self.digest
                           else "none"),
        ]
        if self.refusal is not None:
            parts.append("refusal=%s" % _log_value(self.refusal))
        if self.failure is not None:
            parts.append("failure=%s" % _log_value(self.failure))
        return " ".join(parts)

    def __repr__(self):
        return ("BadgeRefreshResult(%s)" % self.log_line())


class BadgeService:
    """Call :func:`tick` and publish its decision through a writer.

    ``clock`` is called once per refresh for the tick's ``now``; ``writer`` is
    called as ``writer(document, path)`` only when the tick proposes a document;
    ``path`` is passed through to the writer and named in the result. The only
    state carried between calls is the digest of the last successful write.
    """

    def __init__(self, clock, writer, path):
        if not callable(clock):
            raise TypeError("clock must be a callable returning now")
        if not callable(writer):
            raise TypeError("writer must be a callable (document, path)")
        self._clock = clock
        self._writer = writer
        self._path = path
        self._label = _path_label(path)
        self._last_digest = None

    @property
    def path(self):
        """The document path this service writes and remembers."""
        return self._label

    @property
    def last_digest(self):
        """The digest of the last document this service published, or None."""
        return self._last_digest

    def _now(self):
        """The injected clock value; a broken clock degrades to ``None``."""
        try:
            return self._clock()
        except Exception:
            return None

    def refresh(self, rows, dismissed):
        """Tick once and publish the decision, if any.

        Returns a :class:`BadgeRefreshResult`. Never raises for a badge
        problem: a writer exception is recorded in ``failure`` and a tick
        exception is recorded the same way, so the panel that asked for the
        badge keeps running.
        """
        now = self._now()
        last_digest = self._last_digest

        try:
            decision = tick(rows, dismissed, now, last_digest=last_digest)
        except Exception as exc:  # a badge must never take the panel down
            return BadgeRefreshResult(
                path=self._label, reason=REASON_ERROR, skipped=1,
                failure=_failure_code(exc), digest=last_digest)

        if decision is None:
            return BadgeRefreshResult(
                path=self._label, reason=REASON_UNCHANGED, skipped=1,
                digest=last_digest)

        refused = 1 if decision.refusal is not None else 0
        try:
            self._writer(decision.document, self._path)
        except Exception as exc:
            # The document is not on disk: do not remember its digest, or the
            # next identical refresh would skip and the dock would stay stale.
            return BadgeRefreshResult(
                path=self._label, reason=decision.reason, attempted=1,
                failed=1, refused=refused, refusal=decision.refusal,
                failure=_failure_code(exc), digest=last_digest)

        self._last_digest = decision.digest
        return BadgeRefreshResult(
            path=self._label, reason=decision.reason, attempted=1, written=1,
            refused=refused, refusal=decision.refusal,
            digest=decision.digest)
