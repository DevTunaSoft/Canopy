"""Fail-closed composition of the already-reviewed native notification contracts.

This module joins exactly two host-owned proofs into the four accessors the
Classic notification centre reads from its trusted controller:

* ``DaemonOwnerProof`` -- one upstream owner of ``org.freedesktop.Notifications``
  (``plasmashell``, unique name ``:1.N``), with zero foreign/Canopy daemons and
  zero activatable duplicate service files;
* ``FreedesktopNotifications`` -- a *complete* ``Notify.call`` ->
  ``Notify.return`` -> ``CloseNotification.call`` -> ``NotificationClosed.signal``
  round trip for one id under that stable owner.

``connected()`` is true only while both proofs are live and name the same
owner. ``snapshot()`` returns only rows the existing whole-input gate already
admitted, and returns ``[]`` the instant either proof lapses. One panel row is
admitted per delivered ``Notify`` call whose id matches the observed round trip;
the row itself is produced by ``dbus_source.translate_notify`` and stored in
``notification_buffer.NotificationBuffer``. Nothing here re-implements those
contracts, invents a row, adds a host-event topic/payload field/protocol version,
or reuses a second, weaker gate.

This is a pure in-process join over *host-supplied finite observations*. It
opens no session bus, requests no bus name, starts no daemon or process, creates
no socket, Qt object, timer, poll or thread, reads no file or environment and
announces nothing. The transport that obtains real observations is owner-supplied
and out of scope; a green source contract is never a native, visual, security or
release claim.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from canopy_features.notifications.daemon_owner import (
    ACCEPT,
    REFUSED,
    SINGLE_UPSTREAM_OWNER,
    DaemonOwnerProof,
)
from canopy_features.notifications.dbus_source import NotifyRefusal, translate_notify
from canopy_features.notifications.freedesktop_notifications import (
    AVAILABLE,
    FreedesktopNotifications,
)
from canopy_features.notifications.host_event_source import (
    ALLOWED_TOPICS,
    MAX_ITEMS,
    SOURCE,
)
from canopy_features.notifications.notification_buffer import NotificationBuffer
from canopy_features.notifications.panel_model import panel_identity

__all__ = [
    "AVAILABLE",
    "BUFFER_REFUSED",
    "CLOSED",
    "DELIVERY_KEYS",
    "DELIVERED",
    "INVALID_DELIVERY",
    "NOTIFY_REFUSED",
    "OWNER_MISMATCH",
    "OWNER_NOT_VERIFIED",
    "REFUSED",
    "ROUNDTRIP_INCOMPLETE",
    "UNAVAILABLE",
    "UNMATCHED_NOTIFICATION",
    "BridgeState",
    "DeliveryOutcome",
    "NativeDeliveryBridge",
]

UNAVAILABLE = "unavailable"
DELIVERED = "delivered"
CLOSED = "closed"

# Fixed refusal tokens. No rejected caller value or exception text is echoed.
OWNER_NOT_VERIFIED = "OWNER_NOT_VERIFIED"
ROUNDTRIP_INCOMPLETE = "ROUNDTRIP_INCOMPLETE"
OWNER_MISMATCH = "NOTIFICATION_OWNER_MISMATCH"
UNMATCHED_NOTIFICATION = "UNMATCHED_NOTIFICATION"
INVALID_DELIVERY = "INVALID_DELIVERY"
NOTIFY_REFUSED = "NOTIFY_REFUSED"
BUFFER_REFUSED = "BUFFER_REFUSED"

# The transport's eight Notify arguments plus the round-trip id and arrival.
# No extra field is accepted, so a hostile record cannot smuggle content into
# the row or into a refusal.
DELIVERY_KEYS = frozenset({
    "notification_id", "app_name", "icon", "summary", "body", "actions",
    "hints", "expire_timeout", "arrival",
})


@dataclass(frozen=True)
class DeliveryOutcome:
    """Fixed-token result of one delivery attempt; never carries caller text."""

    status: str
    id: str = ""
    reason: str = ""

    def as_dict(self):
        return {"status": self.status, "id": self.id, "reason": self.reason}


@dataclass(frozen=True)
class BridgeState:
    """Fixed-token join state, with bounded counters only."""

    status: str
    reason: str
    owner_verified: bool
    roundtrip_available: bool
    row_count: int
    refusal: object = None

    def as_dict(self):
        return {
            "status": self.status,
            "reason": self.reason,
            "owner_verified": self.owner_verified,
            "roundtrip_available": self.roundtrip_available,
            "row_count": self.row_count,
            "refusal": self.refusal,
        }


class NativeDeliveryBridge:
    """Host-owned, fail-closed join of the two native delivery proofs.

    The two proofs are injected (or created empty here) and are fed through
    :meth:`observe_owner` and :meth:`observe_notification`; the bridge never
    fabricates an observation. Both proofs remain host-owned: ``close()``
    only shuts down instances this bridge created.
    """

    def __init__(self, *, owner_proof=None, notifications=None, buffer=None,
                 clock=None):
        if owner_proof is None:
            owner_proof = DaemonOwnerProof()
        elif type(owner_proof) is not DaemonOwnerProof:
            raise TypeError("a DaemonOwnerProof is required")
        if notifications is None:
            notifications = FreedesktopNotifications()
        elif type(notifications) is not FreedesktopNotifications:
            raise TypeError("a FreedesktopNotifications is required")
        if buffer is not None and clock is not None:
            raise TypeError("a supplied buffer owns its clock")
        if buffer is None:
            buffer = NotificationBuffer(clock=clock)
        elif type(buffer) is not NotificationBuffer:
            raise TypeError("a NotificationBuffer is required")
        self._owner = owner_proof
        self._notifications = notifications
        self._buffer = buffer
        self._owner_binding = None
        self._mismatch = False
        self._closed = False

    # -- pure join --------------------------------------------------------
    def _bind(self, observation):
        """Join the owner identity of an accepted observation, never echo it."""
        try:
            owner = observation.get("owner")
        except Exception:
            owner = None
        if type(owner) is not str or not owner:
            self._mismatch = True
        elif self._owner_binding is None:
            self._owner_binding = owner
        elif owner != self._owner_binding:
            self._mismatch = True

    def _failure_reason(self):
        """First fixed token that prevents a connected view, or ``''``."""
        if self._closed:
            return CLOSED
        if self._mismatch or self._owner_binding is None:
            return OWNER_MISMATCH if self._mismatch else OWNER_NOT_VERIFIED
        if self._owner.state().status != SINGLE_UPSTREAM_OWNER:
            return OWNER_NOT_VERIFIED
        if self._notifications.evidence().status != AVAILABLE:
            return ROUNDTRIP_INCOMPLETE
        return ""

    # -- host-only observation inputs -------------------------------------
    def observe_owner(self, observation):
        """Feed one finite owner observation to the existing proof."""
        if self._closed:
            return REFUSED
        try:
            token = self._owner.observe(observation)
        except Exception:
            return REFUSED
        if token == ACCEPT:
            self._bind(observation)
        return token

    def observe_notification(self, observation):
        """Feed one finite service observation to the existing proof."""
        if self._closed:
            return REFUSED
        try:
            token = self._notifications.observe(observation)
        except Exception:
            return REFUSED
        if token == ACCEPT:
            self._bind(observation)
        return token

    # -- controller contract ---------------------------------------------
    def connected(self):
        """True only while the owner proof and the round trip are joined."""
        return self._failure_reason() == ""

    def source(self):
        """Fixed producer identity; never an application name."""
        return SOURCE

    def allowedTopics(self):
        """The existing four host-event topics; no topic is added."""
        return list(ALLOWED_TOPICS)

    def deliver(self, delivery):
        """Admit one host-supplied Notify call only after a joined proof."""
        reason = self._failure_reason()
        if reason:
            return DeliveryOutcome(REFUSED, "", reason)
        if not isinstance(delivery, Mapping):
            return DeliveryOutcome(REFUSED, "", INVALID_DELIVERY)
        try:
            items = tuple(delivery.items())
        except Exception:
            return DeliveryOutcome(REFUSED, "", INVALID_DELIVERY)
        if len(items) != len(DELIVERY_KEYS):
            return DeliveryOutcome(REFUSED, "", INVALID_DELIVERY)
        seen = {}
        for key, value in items:
            if type(key) is not str or key not in DELIVERY_KEYS or key in seen:
                return DeliveryOutcome(REFUSED, "", INVALID_DELIVERY)
            seen[key] = value
        identifier = seen["notification_id"]
        if type(identifier) is not int:
            return DeliveryOutcome(REFUSED, "", INVALID_DELIVERY)
        if identifier != self._notifications.evidence().matched_id:
            return DeliveryOutcome(REFUSED, "", UNMATCHED_NOTIFICATION)
        try:
            row = translate_notify(
                seen["app_name"], 0, seen["icon"], seen["summary"],
                seen["body"], seen["actions"], seen["hints"],
                seen["expire_timeout"], assigned_id=identifier,
                arrival=seen["arrival"])
        except Exception:
            return DeliveryOutcome(REFUSED, "", NOTIFY_REFUSED)
        if isinstance(row, NotifyRefusal):
            return DeliveryOutcome(REFUSED, "", NOTIFY_REFUSED)
        try:
            captured = self._buffer.capture((row.as_dict(),))
            if captured.admitted != 1 or captured.rejected:
                return DeliveryOutcome(REFUSED, "", BUFFER_REFUSED)
        except Exception:
            return DeliveryOutcome(REFUSED, "", BUFFER_REFUSED)
        return DeliveryOutcome(DELIVERED, row.id, "")

    def snapshot(self):
        """Fresh, bounded panel rows; empty unless the join is still live."""
        if not self.connected():
            return []
        try:
            snapshot = self._buffer.snapshot()
            return [dict(record.as_dict()) for record in snapshot.records]
        except Exception:
            return []

    def dismiss(self, identity):
        """Drop one in-memory buffered row; durable dismissal is separate.

        Callers hold the panel row's ``id``; the buffer keys by the panel
        model's own identity, so normalize through that helper instead of
        inventing a second identity rule.
        """
        if self._closed or type(identity) is not str:
            return False
        if self._buffer.is_buffered(identity):
            return self._buffer.dismiss(identity)
        mapped = panel_identity(identity)
        return self._buffer.dismiss(mapped) if mapped is not None else False

    def status(self):
        """Explicit fixed-token state; no rejected value is exposed."""
        reason = self._failure_reason()
        return BridgeState(
            status=UNAVAILABLE if reason else AVAILABLE,
            reason=reason or "none",
            owner_verified=self._owner.state().owner_verified,
            roundtrip_available=self._notifications.evidence().status == AVAILABLE,
            row_count=len(self.snapshot()),
            refusal=reason or None,
        )

    def close(self):
        """Idempotent, fail-closed cleanup; injected proofs stay host-owned."""
        if self._closed:
            return
        self._closed = True
        self._buffer.clear()
        self._owner.close()
        self._notifications.close()
