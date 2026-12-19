"""Bounded contract for the CORE-04 native delivery composition adapter.

The adapter under test fail-closed *joins* two already-reviewed contracts:
``DaemonOwnerProof`` (single upstream owner) and ``FreedesktopNotifications``
(a complete Notify/Close round trip).  It exposes the same four accessors the
Classic notification centre reads from its host controller and it never
invents a row: one panel row exists only when the joined proof is live AND the
host supplies a finite Notify call whose id matches the observed round trip.

This module is a source/SYNTHETIC contract.  No session bus is opened, no
daemon is started and no native delivery is claimed.  The one child process
below is a bounded *replay* of a frozen corpus through ``run_bounded``; it
proves process hygiene and fixed tokens, not desktop acceptance.

Every child launch goes through ``run_bounded`` with binary capture; no bare
``subprocess.run(..., timeout=...)`` appears here.
"""
from __future__ import annotations

import json
import sys
import unittest

from canopy_features.notifications.dbus_source import MODEL_FIELDS
from canopy_features.notifications.freedesktop_notifications import (
    CLOSE_CALL,
    CLOSED_SIGNAL,
    NOTIFY_CALL,
    NOTIFY_RETURN,
)
from canopy_features.notifications.host_event_source import (
    ALLOWED_TOPICS,
    MAX_ITEMS,
    SOURCE,
)
from tests.test_c100_subprocess_bounds import run_bounded

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from canopy_features.notifications.native_delivery_bridge import (
        DELIVERED,
        NOTIFY_REFUSED,
        OWNER_MISMATCH,
        OWNER_NOT_VERIFIED,
        REFUSED,
        ROUNDTRIP_INCOMPLETE,
        NativeDeliveryBridge,
    )
except ImportError:  # pragma: no cover - RED phase only, before the module exists
    NativeDeliveryBridge = None
    DELIVERED = NOTIFY_REFUSED = OWNER_MISMATCH = ""
    OWNER_NOT_VERIFIED = REFUSED = ROUNDTRIP_INCOMPLETE = ""

ROOT = str(__import__("pathlib").Path(__file__).resolve().parents[1])
CHILD_TIMEOUT_SECONDS = 30
WEDGE_TIMEOUT_SECONDS = 5

OWNER = ":1.5"
OTHER_OWNER = ":1.6"
NOTICE_ID = 42


def _owner_observation(owner=OWNER, **overrides):
    """One finite, valid single-upstream-owner observation (or an override)."""
    row = {
        "well_known_name": "org.freedesktop.Notifications",
        "owner": owner,
        "owner_pid": 4242,
        "owner_comm": "plasmashell",
        "foreign_daemon_count": 0,
        "canopy_daemon_count": 0,
        "activatable_service_files": 0,
    }
    row.update(overrides)
    return row


def _event(member, owner=OWNER, notification_id=None):
    """One finite bounded observation of the upstream notification service."""
    return {
        "bus_name": "org.freedesktop.Notifications",
        "object_path": "/org/freedesktop/Notifications",
        "interface": "org.freedesktop.Notifications",
        "member": member,
        "owner": owner,
        "notification_id": notification_id,
    }


def _round_trip(owner=OWNER, notification_id=NOTICE_ID):
    # The upstream contract requires Notify.call to carry no id: only the
    # return and the two close events identify the matched notification.
    return (
        _event(NOTIFY_CALL, owner),
        _event(NOTIFY_RETURN, owner, notification_id),
        _event(CLOSE_CALL, owner, notification_id),
        _event(CLOSED_SIGNAL, owner, notification_id),
    )


def _delivery(**overrides):
    """One finite Notify call in the transport's eight-argument shape."""
    row = {
        "notification_id": NOTICE_ID,
        "app_name": "Shell",
        "icon": "",
        "summary": "Build finished",
        "body": "The integration build completed",
        "actions": [],
        "hints": {"category": "app.catalog.changed", "urgency": 1},
        "expire_timeout": 0,
        "arrival": 1_700_000_000,
    }
    row.update(overrides)
    return row


def _joined_bridge():
    """A bridge with a verified owner and one complete round trip."""
    bridge = NativeDeliveryBridge()
    assert bridge.observe_owner(_owner_observation()) == "accept"
    for observation in _round_trip():
        assert bridge.observe_notification(observation) == "accept"
    return bridge


def _decode(raw) -> str:
    """Decode a bounded child's bytes: UTF-8, with a cp1252 Qt/host fallback."""
    if isinstance(raw, str):
        return raw
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


class FailClosedTests(unittest.TestCase):
    """The four accessors refuse every observation that is not fully joined."""

    def test_disconnected_source_fails_closed(self):
        bridge = NativeDeliveryBridge()
        self.assertFalse(bridge.connected())
        self.assertEqual(bridge.source(), SOURCE)
        self.assertEqual(bridge.allowedTopics(), list(ALLOWED_TOPICS))
        self.assertEqual(len(bridge.allowedTopics()), 4)
        self.assertEqual(bridge.snapshot(), [])
        outcome = bridge.deliver(_delivery())
        self.assertEqual(outcome.status, REFUSED)
        self.assertEqual(bridge.status().row_count, 0)
        self.assertNotEqual(bridge.status().reason, "")

    def test_wrong_owner_refusal_keeps_panel_disconnected(self):
        bridge = NativeDeliveryBridge()
        self.assertEqual(
            bridge.observe_owner(_owner_observation(owner_comm="plasmashell-helper")),
            REFUSED,
        )
        for observation in _round_trip():
            self.assertEqual(bridge.observe_notification(observation), "accept")
        self.assertFalse(bridge.connected())
        self.assertEqual(bridge.snapshot(), [])
        self.assertEqual(bridge.deliver(_delivery()).status, REFUSED)
        self.assertEqual(bridge.status().reason, OWNER_NOT_VERIFIED)

    def test_mismatched_owner_binding_fails_closed(self):
        bridge = NativeDeliveryBridge()
        self.assertEqual(bridge.observe_owner(_owner_observation()), "accept")
        for observation in _round_trip(owner=OTHER_OWNER, notification_id=77):
            self.assertEqual(bridge.observe_notification(observation), "accept")
        self.assertFalse(bridge.connected())
        self.assertEqual(bridge.snapshot(), [])
        outcome = bridge.deliver(_delivery(notification_id=77))
        self.assertEqual(outcome.status, REFUSED)
        self.assertEqual(outcome.reason, OWNER_MISMATCH)

    def test_partial_round_trip_never_connects(self):
        bridge = NativeDeliveryBridge()
        self.assertEqual(bridge.observe_owner(_owner_observation()), "accept")
        self.assertEqual(bridge.observe_notification(_event(NOTIFY_CALL)), "accept")
        self.assertEqual(bridge.observe_notification(_event(NOTIFY_RETURN, notification_id=NOTICE_ID)), "accept")
        self.assertFalse(bridge.connected())
        self.assertEqual(bridge.snapshot(), [])
        outcome = bridge.deliver(_delivery())
        self.assertEqual(outcome.status, REFUSED)
        self.assertEqual(outcome.reason, ROUNDTRIP_INCOMPLETE)

    def test_owner_change_stays_disconnected_after_complete_round_trip(self):
        bridge = _joined_bridge()
        self.assertTrue(bridge.connected())
        self.assertEqual(bridge.deliver(_delivery()).status, DELIVERED)
        self.assertEqual(len(bridge.snapshot()), 1)
        self.assertEqual(
            bridge.observe_notification(_event(NOTIFY_CALL, OTHER_OWNER)),
            REFUSED,
        )
        self.assertFalse(bridge.connected())
        self.assertEqual(bridge.snapshot(), [])
        self.assertEqual(bridge.deliver(_delivery(notification_id=NOTICE_ID)).status, REFUSED)

    def test_hostile_notify_payload_is_refused_without_echo(self):
        bridge = _joined_bridge()
        hostile = "unsafe\x00summary-MARKER"
        outcome = bridge.deliver(_delivery(summary=hostile))
        self.assertEqual(outcome.status, REFUSED)
        self.assertEqual(outcome.reason, NOTIFY_REFUSED)
        self.assertNotIn("MARKER", outcome.reason)
        self.assertNotIn("\x00", outcome.reason)
        self.assertEqual(bridge.snapshot(), [])

    def test_unmatched_notification_id_is_never_buffered(self):
        bridge = _joined_bridge()
        outcome = bridge.deliver(_delivery(notification_id=NOTICE_ID + 1))
        self.assertEqual(outcome.status, REFUSED)
        self.assertEqual(bridge.snapshot(), [])


class JoinedDeliveryTests(unittest.TestCase):
    """The joined proof admits exactly one already-validated panel row."""

    def test_complete_round_trip_delivers_one_bounded_row(self):
        bridge = _joined_bridge()
        self.assertTrue(bridge.connected())
        self.assertEqual(bridge.source(), SOURCE)
        self.assertEqual(bridge.allowedTopics(), list(ALLOWED_TOPICS))
        self.assertEqual(MAX_ITEMS, 12)
        outcome = bridge.deliver(_delivery())
        self.assertEqual(outcome.status, DELIVERED)
        rows = bridge.snapshot()
        self.assertEqual(len(rows), 1)
        self.assertEqual(set(rows[0]), set(MODEL_FIELDS))
        self.assertEqual(rows[0]["source"], SOURCE)
        self.assertEqual(rows[0]["title"], "Build finished")
        self.assertEqual(bridge.status().row_count, 1)
        self.assertTrue(bridge.dismiss(rows[0]["id"]))
        self.assertEqual(bridge.snapshot(), [])

    def test_close_refuses_every_future_observation_and_row(self):
        bridge = _joined_bridge()
        self.assertEqual(bridge.deliver(_delivery()).status, DELIVERED)
        bridge.close()
        self.assertFalse(bridge.connected())
        self.assertEqual(bridge.snapshot(), [])
        self.assertEqual(bridge.observe_owner(_owner_observation()), REFUSED)
        self.assertEqual(bridge.deliver(_delivery()).status, REFUSED)


CHILD_SOURCE = """
import json
import sys
sys.path.insert(0, sys.argv[1])
from canopy_features.notifications.native_delivery_bridge import NativeDeliveryBridge
case = json.loads(sys.stdin.buffer.read().decode('utf-8'))
bridge = NativeDeliveryBridge()
if case['owner'] is not None:
    bridge.observe_owner(case['owner'])
for observation in case['events']:
    bridge.observe_notification(observation)
outcome = bridge.deliver(case['delivery']) if case['deliver'] else None
rows = bridge.snapshot()
print('connected=' + ('1' if bridge.connected() else '0'))
print('outcome=' + (outcome.status if outcome else 'none'))
print('rows=' + str(len(rows)))
print('sources=' + ','.join(sorted(set(row['source'] for row in rows))))
"""

WEDGE_SOURCE = """
import time
print('started', flush=True)
time.sleep(60)
"""


class BoundedReplayTests(unittest.TestCase):
    """A replay child is bounded and speaks fixed tokens, never caller text."""

    def test_bounded_replay_child_returns_fixed_tokens(self):
        case = {
            "owner": _owner_observation(),
            "events": list(_round_trip()),
            "delivery": _delivery(),
            "deliver": True,
        }
        result = run_bounded(
            [sys.executable, "-c", CHILD_SOURCE, ROOT],
            CHILD_TIMEOUT_SECONDS,
            label="notification delivery replay",
            input=json.dumps(case).encode("utf-8"),
            text=False,
        )
        self.assertEqual(result.returncode, 0, _decode(result.stderr))
        self.assertEqual(
            _decode(result.stdout).splitlines(),
            ["connected=1", "outcome=delivered", "rows=1", "sources=host-events"],
        )
        self.assertNotIn("<run_bounded:", _decode(result.stderr))

    def test_wedged_replay_child_is_reaped_within_bound(self):
        result = run_bounded(
            [sys.executable, "-c", WEDGE_SOURCE],
            WEDGE_TIMEOUT_SECONDS,
            label="wedged notification replay",
            text=False,
        )
        self.assertEqual(result.returncode, -9)
        self.assertIn("<run_bounded:", _decode(result.stderr))


if __name__ == "__main__":
    unittest.main()
