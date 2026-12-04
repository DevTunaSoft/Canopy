"""Pure wire adapter for OS-sourced host events at the compiled Classic boundary.

The compiled Classic source owns the real observers (Qt platform/compositor
signals, GIO application catalogue monitoring and the GDBus session bus). It
turns each observation into one protocol-v2 wire record: an exact allowlisted
topic, a bounded scalar field set, a monotonic wire sequence and a fixed source
token. This module is the in-process half of that contract: it rechecks the
envelope, rejects replay/duplicate/unavailable-source records atomically and
feeds the *existing* ``HostEvents`` bus and ``RefreshEpochController``.

It performs no I/O: no socket, process, Qt object, timer, thread, polling loop
or unbounded queue. The observer is supplied by trusted host code; this module
never fabricates an event when the source is absent.
"""
from collections import deque
from dataclasses import dataclass
from types import MappingProxyType

from canopy_core.host_events import (
    PROTOCOL_VERSION,
    TOPICS as HOST_EVENT_TOPICS,
    HostEvent,
    HostEvents,
    HostEventError,
    _encode_fields,
)
from canopy_features.quick_controls.host_state import HostStateController
from canopy_features.reliability.native_host_event_ceilings import (
    FIXED_OUTCOMES as EPOCH_OUTCOMES,
    REFRESH_TOPIC,
    RefreshEpochController,
)

__all__ = [
    "CAPABILITIES_TOPIC",
    "FIXED_OUTCOMES",
    "MAX_RECORDS",
    "MAX_SIGNATURES",
    "MAX_WIRE_SEQUENCE",
    "OUTCOME_ACCEPTED",
    "OUTCOME_CATALOG",
    "OUTCOME_DUPLICATE",
    "OUTCOME_REJECTED",
    "OUTCOME_REPLAYED",
    "OUTCOME_SOURCE_UNAVAILABLE",
    "SOURCE_TOKENS",
    "NativeHostEventRecord",
    "NativeHostEventBridge",
]

CAPABILITIES_TOPIC = "capabilities.report"
if len(HOST_EVENT_TOPICS) != 4 or REFRESH_TOPIC not in HOST_EVENT_TOPICS \
        or CAPABILITIES_TOPIC not in HOST_EVENT_TOPICS or PROTOCOL_VERSION != 2:
    raise RuntimeError("host event contract changed; native wire must be reviewed")

# Fixed tokens only. The compiled source emits one of these; none is caller
# configurable and no raw D-Bus name, window title or desktop-entry text is
# carried across the boundary.
SOURCE_TOKENS = frozenset({
    "qt.xcb", "qt.wayland", "gio.appinfo", "gdbus.session", "qt.direct",
})
MAX_RECORDS = 12
MAX_SIGNATURES = 16
MAX_WIRE_SEQUENCE = 1_000_000_000_000

OUTCOME_SOURCE_UNAVAILABLE = "source-unavailable"
OUTCOME_REJECTED = "rejected"
OUTCOME_REPLAYED = "replayed-sequence"
OUTCOME_DUPLICATE = "duplicate"
OUTCOME_ACCEPTED = "accepted"
OUTCOME_CATALOG = "catalog-refreshed"
FIXED_OUTCOMES = (
    OUTCOME_SOURCE_UNAVAILABLE, OUTCOME_REJECTED, OUTCOME_REPLAYED,
    OUTCOME_DUPLICATE, OUTCOME_ACCEPTED, OUTCOME_CATALOG,
)


@dataclass(frozen=True)
class NativeHostEventRecord:
    """One delivered record; immutable and count-only at the boundary."""

    version: int
    topic: str
    sequence: int
    wire_sequence: int
    source: str
    fields: tuple

    @property
    def payload(self):
        return MappingProxyType(dict(self.fields))

    def to_dict(self):
        return {
            "version": self.version,
            "topic": self.topic,
            "sequence": self.sequence,
            "wire_sequence": self.wire_sequence,
            "source": self.source,
            "fields": dict(self.fields),
        }


class NativeHostEventBridge:
    """Bounded, fail-closed native source into the existing event contract."""

    def __init__(self, *, producer=None, source_ready=True,
                 max_records=MAX_RECORDS, clock=None):
        if type(source_ready) is not bool:
            raise ValueError("source_ready must be a bool")
        if (type(max_records) is not int
                or not 1 <= max_records <= MAX_RECORDS):
            raise ValueError("invalid native record bound")
        if clock is not None and not callable(clock):
            raise ValueError("host event clock must be callable")
        if producer is not None and not callable(producer):
            raise ValueError("trusted catalog producer must be callable")
        self._source_ready = source_ready
        self._producer = producer if producer is not None else (lambda: ())
        self._records = deque(maxlen=max_records)
        self._signatures = deque(maxlen=MAX_SIGNATURES)
        self._last_wire_sequence = 0
        self._accepted = 0
        self._rejections = 0
        self._closed = False
        self._last_report = None

        # Stable identities: HostEvents compares callback objects, not names.
        def make_callback(topic):
            def callback(event):
                if not isinstance(event, HostEvent) or event.topic != topic:
                    return
                wire = getattr(self, "_pending_wire", None)
                if not isinstance(wire, tuple) or len(wire) != 2:
                    return
                wire_sequence, source = wire
                self._records.append(NativeHostEventRecord(
                    event.version, event.topic, event.sequence,
                    wire_sequence, source, event.fields))
            return callback

        self._callbacks = {topic: [make_callback(topic)]
                           for topic in HOST_EVENT_TOPICS}
        self._bus = HostEvents(self._callbacks, clock=clock)
        self._tokens = tuple(
            self._bus.subscribe(topic, self._callbacks[topic][0])
            for topic in HOST_EVENT_TOPICS)
        self._epoch = RefreshEpochController(self._producer)

    def _ready(self):
        if self._closed or self._bus.closed:
            raise RuntimeError("native host event bridge is closed")

    def _refuse(self, outcome):
        self._rejections += 1
        return outcome

    def deliver(self, topic, payload, *, source, sequence):
        """Apply one OS-sourced wire record; return a fixed outcome token."""
        self._ready()
        if not self._source_ready or source not in SOURCE_TOKENS:
            return self._refuse(OUTCOME_SOURCE_UNAVAILABLE)
        if (type(sequence) is not int or isinstance(sequence, bool)
                or not 1 <= sequence <= MAX_WIRE_SEQUENCE):
            return self._refuse(OUTCOME_REJECTED)
        if sequence <= self._last_wire_sequence:
            return self._refuse(OUTCOME_REPLAYED)
        if type(topic) is not str or topic not in HOST_EVENT_TOPICS:
            return self._refuse(OUTCOME_REJECTED)
        try:
            fields = _encode_fields(payload)
        except (HostEventError, TypeError, ValueError):
            return self._refuse(OUTCOME_REJECTED)
        if topic == CAPABILITIES_TOPIC:
            try:
                HostStateController.from_payload(payload)
            except (ValueError, TypeError, UnicodeError):
                return self._refuse(OUTCOME_REJECTED)
        signature = (topic, fields)
        if signature in self._signatures:
            return self._refuse(OUTCOME_DUPLICATE)

        self._pending_wire = (sequence, source)
        try:
            result = self._bus.emit(topic, payload)
        except HostEventError:
            return self._refuse(OUTCOME_REJECTED)
        finally:
            self._pending_wire = None
        self._signatures.append(signature)
        self._last_wire_sequence = sequence
        self._accepted += 1
        if topic == REFRESH_TOPIC:
            self._last_report = self._epoch.observe(result.event)
            if self._last_report.outcome not in EPOCH_OUTCOMES:
                self._last_report = None
            return OUTCOME_CATALOG
        return OUTCOME_ACCEPTED

    @property
    def connected(self):
        return (not self._closed and self._source_ready
                and not self._bus.closed
                and self._bus.subscription_count == len(HOST_EVENT_TOPICS))

    @property
    def last_report(self):
        return self._last_report

    @property
    def authoritative_state(self):
        return self._epoch.authoritative_state

    def capability_view(self):
        """Read the last delivered capability control, or None."""
        for record in self._records:
            if record.topic == CAPABILITIES_TOPIC:
                return HostStateController.from_payload(record.payload).to_dict()
        return None

    def snapshot(self):
        if not self.connected:
            return []
        return [record.to_dict() for record in reversed(self._records)]

    @property
    def stats(self):
        return {
            "accepted": self._accepted,
            "rejections": self._rejections,
            "bus_dispatches": self._bus.limiter_stats["dispatch_count"],
            "record_count": len(self._records),
            "signature_count": len(self._signatures),
            "catalog_producer_calls": self._epoch.producer_calls,
            "catalog_events": self._epoch.event_count,
            "catalog_rejections": self._epoch.rejection_count,
        }

    def close(self):
        if self._closed:
            return
        for token in self._tokens:
            if not self._bus.closed:
                self._bus.unsubscribe(token)
        self._bus.close()
        self._epoch.close()
        self._records.clear()
        self._signatures.clear()
        self._last_report = None
        self._closed = True
