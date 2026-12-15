"""Bounded product buffer for notifications that arrive while the centre is closed.

``#1108`` measured the defect this module fixes: the Classic notification
centre had no product buffer, so "open is the only read". A notification that
arrived while the centre was closed was only visible if it still happened to be
in the host source's own ring when the panel was opened -- and the compiled host
source reported an empty snapshot, so in practice it was lost. On a desktop the
closed case is the normal case: notifications arrive while you are working and
you open the centre afterwards.

Design rules
------------

* **Arrival is not a display event.** :meth:`NotificationBuffer.capture` takes
  one bounded batch of host records and keeps them; it draws nothing, opens
  nothing, and needs no view. The panel may be closed, absent or never created.
  Display is a later, separate read of :meth:`snapshot`. This is the whole
  decoupling: one writer path that does not know about the panel, one reader
  path that does not depend on the writer having been on screen.

* **The buffer holds records the gate already admitted, and nothing else.**
  Every batch is validated through the *same* whole-input gate the snapshot
  producer uses (:func:`~canopy_features.notifications.host_snapshot_producer.compose`):
  either of the gate's two exact record shapes (the five-key host-event
  projection, or the seven-key notification projection that adds ``app`` and
  ``arrival``), the fixed ``source == "host-events"`` producer identity, bounded
  id/title/body/app/topic bytes, no duplicate ids, no control characters, and an
  in-range epoch-second ``arrival`` when the record is a notification. A batch
  that fails is refused in full and nothing from it is buffered, so a rejected
  record cannot be shown later by any path through this module. The buffer never
  re-implements the gate and never accepts a second, weaker contract; what it
  stores is the gate's own frozen ``_Record``, not the caller's object.

* **Two clocks, and they are not interchangeable.** ``arrival`` is the epoch
  second the transport received the notification, and it is display data: the
  buffer carries it through untouched, so a row that arrived at 09:00 still says
  09:00 when the centre is opened at 17:00. The age horizon is enforced against
  this module's own injected ``clock()`` stamp taken at ``capture()``, which is
  monotonic. That split is deliberate: ``arrival`` is bounded display data the
  host supplies and could be hours old or slightly ahead, and comparing it to a
  monotonic ``now`` would be a category error (epoch seconds against a
  monotonic counter), while comparing it to wall time would let an old
  timestamp evict a fresh row and a future one keep it forever. The horizon
  answers "how long has this process been holding this claim on attention", so
  it is measured from capture.

* **Bounded twice, oldest first.** :data:`MAX_BUFFERED` (200) caps the count and
  :data:`MAX_AGE_SECONDS` (24 h) caps the age, and both are enforced on capture
  *and* on every read, so a buffer that sat idle for a day cannot report rows
  that should have aged out. Eviction is always oldest-first, by arrival
  sequence, which is also age order. A notification centre that grows without
  bound is a memory leak with a UI; the measured worst case at the maximum is
  in the docstring of :data:`MAX_BUFFERED`.

* **Decrement is immediate and does not need a re-read.** :meth:`dismiss` drops
  one buffered record by its 64-hex panel identity, so the badge falls by one
  even when the host no longer returns that row. The identity is the panel
  model's own (:func:`~canopy_features.notifications.panel_model.panel_identity`),
  so a dismissal here and a dismissal in the store name the same record.

* **No polling, no I/O, no clock beyond the injected one.** One ``clock()`` call
  per capture and one per read; nothing here starts a timer, opens a file,
  touches Qt, a socket, a process or the environment, and nothing re-reads the
  host to answer a count. A badge derived from this buffer therefore adds zero
  reads per second to the shell's existing badge watch (``#1065``: 10 reads/s
  coalesced, ``kReadAttempts`` ceiling 90).

* **Browser of records, not a second model.** The rows this module exposes are
  a bounded, newest-first ``HostSnapshot``, which is exactly the shape
  :class:`~canopy_features.notifications.panel_model.NotificationPanelModel`
  already renders. Ordering, dismissal joining, degraded-store reporting and the
  row bound stay the panel model's decisions; this module adds only "keep it"
  and "how many".
"""
from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass

from canopy_features.notifications.host_event_source import MAX_ITEMS
from canopy_features.notifications.host_snapshot_producer import (
    SOURCE,
    HostSnapshot,
    SnapshotProducerError,
    compose,
)
from canopy_features.notifications.panel_model import (
    MAX_ROWS,
    NotificationPanelModel,
    _snapshot_rows,
    panel_identity,
)

__all__ = [
    "MAX_AGE_SECONDS",
    "MAX_BUFFERED",
    "BufferedNotificationPanelModel",
    "BufferedNotice",
    "CaptureResult",
    "NotificationBuffer",
    "NotificationBufferError",
    "REASON_GATE_REJECTED",
    "REASON_INVALID_ARRIVAL",
    "REASON_NONE",
    "REASON_OVERSIZED_ARRIVAL",
]

# At most this many notifications are remembered. 200 is the panel model's own
# row bound (``panel_model.MAX_ROWS``), so the badge can never count more than
# the centre is able to draw, and the worst-case cost is bounded by a number a
# reviewer can hold in their head: 200 rows of the largest record the gate
# admits (id 64, title 120, body 280, topic/source fixed) measure ~1 KB each on
# CPython 3.12, i.e. ~200 KiB for a full buffer. Measured: see
# ``tests/test_c100_notification_closed_buffer.py`` (``MemoryTests``).
MAX_BUFFERED = 200

# The badge is the panel model's rendered rows, so the buffer must never be able
# to hold a row the panel cannot draw: that would be a count with no row behind
# it. This is an import-time invariant rather than a test-only claim, so the two
# bounds cannot drift apart in a later change to either module.
if MAX_BUFFERED != MAX_ROWS:  # pragma: no cover - a broken-build guard
    raise RuntimeError(
        "buffer bound must equal the panel model's draw bound")

# Nothing older than this is kept. A day is the horizon on which a notification
# still has a claim on attention; yesterday's "build finished" is noise, and
# without an age bound a quiet machine would keep rows for weeks.
MAX_AGE_SECONDS = 24 * 60 * 60

REASON_NONE = ""
REASON_GATE_REJECTED = "gate-rejected"
REASON_OVERSIZED_ARRIVAL = "oversized-arrival"
REASON_INVALID_ARRIVAL = "invalid-arrival"


class NotificationBufferError(ValueError):
    """A constructor argument is not a valid buffer argument."""


@dataclass(frozen=True)
class BufferedNotice:
    """One admitted record plus the arrival facts the buffer needs.

    ``record`` is the gate's own frozen record; ``sequence`` is the arrival
    order (strictly increasing, so equal timestamps still evict oldest-first).
    ``arrived_at`` is this buffer's monotonic capture stamp, never the record's
    ``arrival`` epoch: the horizon is measured from capture (see the module
    docstring), while ``arrival`` rides inside ``record`` untouched for display.
    """

    identity: str
    record: object
    arrived_at: float
    sequence: int


@dataclass(frozen=True)
class CaptureResult:
    """What one :meth:`NotificationBuffer.capture` call did.

    ``rejected`` counts records the gate refused; because the gate is
    whole-input, one bad record refuses its whole batch and all of them are
    counted here. ``evicted_count`` and ``evicted_age`` are the oldest-first
    evictions performed by that call.
    """

    admitted: int
    rejected: int
    evicted_count: int
    evicted_age: int
    reason: str

    def as_dict(self):
        return {"admitted": self.admitted, "rejected": self.rejected,
                "evicted_count": self.evicted_count,
                "evicted_age": self.evicted_age, "reason": self.reason}


class NotificationBuffer:
    """Bounded, gate-validated store of notification arrivals.

    One instance per running shell is enough. The buffer is deliberately not a
    singleton, not a file and not process-wide state: a caller that constructs
    two buffers gets two independent buffers, and a test never reads or writes
    the real notification state.
    """

    def __init__(self, *, max_count=MAX_BUFFERED, max_age=MAX_AGE_SECONDS,
                 clock=None):
        if type(max_count) is not int or not 1 <= max_count <= MAX_BUFFERED:
            raise NotificationBufferError("invalid buffer capacity")
        if (type(max_age) is not int and type(max_age) is not float) \
                or not 0 < max_age <= MAX_AGE_SECONDS:
            raise NotificationBufferError("invalid buffer age bound")
        if clock is None:
            clock = time.monotonic
        if not callable(clock):
            raise NotificationBufferError("buffer clock must be callable")
        self._max_count = max_count
        self._max_age = max_age
        self._clock = clock
        self._by_identity = {}
        self._order = []
        self._sequence = 0

    # -- arrival ---------------------------------------------------------
    def capture(self, records, *, now=None):
        """Admit one bounded batch; never raise on caller data.

        The batch is validated whole, exactly as the snapshot producer does.
        Refusal is total: nothing from a refused batch is stored, so a record
        the gate rejected at arrival cannot be shown later.
        """
        stamp = self._stamp(now)
        expired = self._expire(stamp)
        admitted_records, rejected, reason = self._admit(records)
        admitted = 0
        for record in admitted_records:
            identity = panel_identity(getattr(record, "id", None))
            if identity is None or identity in self._by_identity:
                # The gate already guarantees a usable, unique id per batch;
                # an identity already held is a re-report, not a new row.
                continue
            self._sequence += 1
            self._by_identity[identity] = BufferedNotice(
                identity=identity, record=record, arrived_at=stamp,
                sequence=self._sequence)
            self._order.append(identity)
            admitted += 1
        evicted = self._evict_to_count()
        return CaptureResult(admitted=admitted, rejected=rejected,
                             evicted_count=evicted, evicted_age=expired,
                             reason=reason)

    def _admit(self, records):
        """Return ``(records, rejected, reason)`` for one batch, gate-checked."""
        if isinstance(records, Mapping) or isinstance(records, HostSnapshot):
            records_here = _snapshot_rows(records)
        elif type(records) in (list, tuple):
            records_here = records
        else:
            return (), 0, REASON_INVALID_ARRIVAL
        if not records_here:
            return (), 0, REASON_NONE
        if len(records_here) > MAX_ITEMS:
            # The host contract carries at most MAX_ITEMS per read; a larger
            # batch is not a batch this buffer will guess at.
            return (), len(records_here), REASON_OVERSIZED_ARRIVAL
        try:
            snapshot = compose(list(records_here), max_records=MAX_ITEMS)
        except SnapshotProducerError:
            return (), len(records_here), REASON_GATE_REJECTED
        except Exception:
            # A hostile mapping can raise anything from key iteration; the
            # refusal is still a refusal, and its text is never echoed.
            return (), len(records_here), REASON_GATE_REJECTED
        return snapshot.records, 0, REASON_NONE

    # -- reading ---------------------------------------------------------
    def snapshot(self, *, now=None):
        """Return the buffered rows newest-first, as the panel model's input."""
        self._expire(self._stamp(now))
        records = tuple(self._by_identity[identity].record
                        for identity in reversed(self._order))
        return HostSnapshot(SOURCE, records)

    def count(self, *, now=None):
        """Number of buffered rows now, after an age sweep."""
        self._expire(self._stamp(now))
        return len(self._order)

    def unread_count(self, *, now=None):
        """Buffered rows that no dismissal has read: today, that is all of them."""
        return self.count(now=now)

    def is_buffered(self, identity):
        return type(identity) is str and identity in self._by_identity

    def identities(self):
        """Buffered identities, oldest first; a copy, never the live list."""
        return tuple(self._order)

    def __len__(self):
        return len(self._order)

    # -- dismissal -------------------------------------------------------
    def dismiss(self, identity):
        """Drop one buffered record; True only when a row was actually removed."""
        if type(identity) is not str:
            return False
        notice = self._by_identity.pop(identity, None)
        if notice is None:
            return False
        try:
            self._order.remove(identity)
        except ValueError:  # pragma: no cover - dict and list are kept in step
            pass
        return True

    def clear(self):
        """Forget everything; returns how many rows were dropped."""
        dropped = len(self._order)
        self._by_identity.clear()
        del self._order[:]
        return dropped

    # -- bounds ----------------------------------------------------------
    def _stamp(self, now):
        if now is None:
            return float(self._clock())
        if type(now) not in (int, float):
            raise NotificationBufferError("now must be a number")
        return float(now)

    def _expire(self, now):
        """Drop every notice older than the age bound, oldest first.

        The comparison is capture stamp against capture stamp, both from this
        buffer's clock. The record's own ``arrival`` epoch is never consulted:
        it is display data, on a different time base, and a host that reports
        an old (or future) arrival must not be able to evict or immortalise a
        row this process has just admitted.
        """
        dropped = 0
        while self._order:
            notice = self._by_identity[self._order[0]]
            if now - notice.arrived_at <= self._max_age:
                break
            self._by_identity.pop(self._order.pop(0), None)
            dropped += 1
        return dropped

    def _evict_to_count(self):
        """Drop the oldest rows until the count bound holds."""
        dropped = 0
        while len(self._order) > self._max_count:
            self._by_identity.pop(self._order.pop(0), None)
            dropped += 1
        return dropped


class BufferedNotificationPanelModel:
    """The panel model the centre is given: same surface, plus a buffer.

    This is the minimum change that decouples arrival from display. It exposes
    the panel model's own contract -- ``render(rows)`` and ``dismiss(identity)``,
    which is all ``NotificationCenter.qml`` requires -- so the QML needs no new
    call to draw a buffered row, and it adds ``capture(rows)`` for the arrival
    path, which is safe while the centre is closed and never draws.

    ``render`` admits what the source still holds and then renders the buffer,
    so a reload cannot lose a buffered row, and a row the source has already
    dropped is still drawn.
    """

    def __init__(self, store, *, buffer=None, prune_horizon=0):
        if buffer is not None and not isinstance(buffer, NotificationBuffer):
            raise NotificationBufferError("buffer must be a NotificationBuffer")
        self._store = store
        self._panel = NotificationPanelModel(store,
                                             prune_horizon=prune_horizon)
        self._buffer = buffer if buffer is not None else NotificationBuffer()

    @property
    def buffer(self):
        return self._buffer

    def capture(self, records):
        """Admit one batch of arrivals; no display, no re-read, no raise."""
        result = self._buffer.capture(records)
        self._drop_dismissed()
        return result

    def render(self, snapshot=None):
        """Admit what the source holds, then render the whole buffer."""
        self.capture(_snapshot_rows(snapshot))
        return self._panel.render(self._buffer.snapshot())

    def dismiss(self, identity):
        """Persist the dismissal, then drop the buffered row (badge -1)."""
        if self._panel.dismiss(identity) is not True:
            return False
        self._buffer.dismiss(identity)
        return True

    def _drop_dismissed(self):
        """Forget rows a previous session already dismissed.

        Fail open: a store that raises or is degraded drops nothing, and the
        panel model's own degraded path still shows the row rather than hiding
        it behind a membership answer nobody trusts.
        """
        store = self._store
        if store is None:
            return
        try:
            if getattr(store, "status", None) not in ("ok", "missing"):
                return
            is_dismissed = getattr(store, "is_dismissed", None)
            if not callable(is_dismissed):
                return
            for identity in self._buffer.identities():
                if is_dismissed(identity) is True:
                    self._buffer.dismiss(identity)
        except Exception:
            return
