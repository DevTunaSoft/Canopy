"""Contract tests for the pure D-Bus ``Notify`` translation layer.

Every test calls :func:`translate_notify` with ordinary Python values: no bus
is opened, no daemon is started and no D-Bus library is imported. Run:

    python -m unittest tests.test_c100_notification_dbus_source -v
"""
import re
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

from canopy_features.notifications import dbus_source
from canopy_features.notifications.dbus_source import (
    APP_NAME_OVERSIZED,
    BODY_OVERSIZED,
    DEFAULT_URGENCY,
    EXPIRES_AFTER_SECONDS,
    EXPIRES_NEVER,
    EXPIRES_SERVER_DEFAULT,
    INVALID_ARGUMENT_TYPE,
    INVALID_NOTIFICATION_ID,
    MAX_TIMEOUT,
    MISSING_TEXT,
    MODEL_FIELDS,
    NEGATIVE_TIMEOUT,
    NotifyRefusal,
    NotifyRow,
    REFUSAL_CODES,
    REPLACES_ID_MISMATCH,
    SUMMARY_OVERSIZED,
    TIMEOUT_OUT_OF_RANGE,
    TOPIC_OVERSIZED,
    UNKNOWN_REPLACES_ID,
    UNKNOWN_URGENCY,
    UNSAFE_TEXT,
    URGENCY_CRITICAL,
    translate_notify,
)
from canopy_features.notifications.freedesktop_notifications import MAX_ID
from canopy_features.notifications.panel_model import (
    MAX_APP_CHARS,
    MAX_BODY_CHARS,
    MAX_SUMMARY_CHARS,
    MAX_TOPIC_CHARS,
    STATUS_OK,
    NotificationPanelModel,
    panel_identity,
)

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = (ROOT / "canopy_features" / "notifications"
               / "dbus_source.py")
MODULE_SOURCE = MODULE_PATH.read_text(encoding="utf-8")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")

APP = "Firefox"
SUMMARY = "Download complete"
BODY = "ubuntu-24.04.iso saved to Downloads"


_UNSET = object()


def notify(app_name=APP, replaces_id=0, icon="", summary=SUMMARY, body=BODY,
           actions=(), hints=None, expire_timeout=-1, assigned_id=_UNSET,
           **kwargs):
    """Call the translator with the raw ``Notify`` argument order.

    A new notification gets the service id ``1`` unless the test says
    otherwise; a replacement gets no assigned id unless one is passed.
    """
    if assigned_id is _UNSET:
        assigned_id = 1 if replaces_id == 0 else None
    wire_actions = list(actions) if isinstance(actions, tuple) else actions
    return translate_notify(app_name, replaces_id, icon, summary, body,
                            wire_actions, {} if hints is None else hints,
                            expire_timeout, assigned_id=assigned_id, **kwargs)


class FakeStore:
    """The panel model's five-member handle, backed by a set."""

    def __init__(self, dismissed=(), *, status=STATUS_OK, writable=True):
        self._dismissed = set(dismissed)
        self.status = status
        self.writable = writable

    def prune(self, older_than):
        return 0

    def is_dismissed(self, identity):
        return identity in self._dismissed

    def dismiss(self, identity, *, sequence=None, timestamp=None):
        self._dismissed.add(identity)
        return True


class AcceptanceTests(unittest.TestCase):
    def test_accepts_a_complete_notification(self):
        row = notify()
        self.assertIsInstance(row, NotifyRow)
        self.assertFalse(row.refused)
        # The producer identity is fixed; the sender is display content.
        self.assertEqual(row.source, "host-events")
        self.assertEqual(row.app, APP)
        self.assertEqual(row.title, SUMMARY)
        self.assertEqual(row.body, BODY)

    def test_row_dict_is_exactly_the_model_field_contract(self):
        row = notify(hints={"category": "transfer.complete"})
        self.assertEqual(tuple(sorted(row.as_dict())),
                         tuple(sorted(MODEL_FIELDS)))
        self.assertEqual(row.as_dict()["id"], row.id)

    def test_accepted_row_renders_in_the_panel_model(self):
        row = notify()
        view = NotificationPanelModel(FakeStore()).render((row,))
        self.assertEqual(len(view.rows), 1)
        rendered = view.rows[0]
        self.assertEqual(rendered.app, APP)
        self.assertEqual(rendered.summary, SUMMARY)
        self.assertEqual(rendered.body, BODY)
        self.assertTrue(rendered.dismiss_available)
        self.assertEqual(rendered.identity, row.identity)

    def test_snapshot_dict_row_renders_in_the_panel_model(self):
        row = notify()
        snapshot = {"records": [row.as_dict()]}
        view = NotificationPanelModel(FakeStore()).render(snapshot)
        self.assertEqual(len(view.rows), 1)
        self.assertEqual(view.rows[0].identity, row.identity)

    def test_identity_is_the_model_identity_of_the_decimal_id(self):
        row = notify(assigned_id=41)
        self.assertIsNotNone(HEX64.fullmatch(row.identity))
        self.assertEqual(row.identity, panel_identity("41"))
        self.assertEqual(row.id, "41")

    def test_dismissed_identity_is_not_rendered(self):
        row = notify(assigned_id=41)
        store = FakeStore(dismissed=[row.identity])
        view = NotificationPanelModel(store).render((row,))
        self.assertEqual(view.rows, ())

    def test_absent_category_leaves_the_topic_empty(self):
        self.assertEqual(notify().topic, "")

    def test_category_hint_becomes_the_topic(self):
        self.assertEqual(notify(hints={"category": "im.received"}).topic,
                         "im.received")


class ReplacesIdentityTests(unittest.TestCase):
    def test_new_notification_requires_the_assigned_id(self):
        refusal = notify(replaces_id=0, assigned_id=None)
        self.assertIsInstance(refusal, NotifyRefusal)
        self.assertEqual(refusal.code, INVALID_NOTIFICATION_ID)

    def test_new_notification_refuses_the_zero_sentinel_as_assigned_id(self):
        self.assertEqual(notify(assigned_id=0).code, INVALID_NOTIFICATION_ID)

    def test_new_notification_refuses_a_bool_assigned_id(self):
        self.assertEqual(notify(assigned_id=True).code,
                         INVALID_NOTIFICATION_ID)

    def test_new_notification_refuses_an_out_of_range_assigned_id(self):
        self.assertEqual(notify(assigned_id=MAX_ID + 1).code,
                         INVALID_NOTIFICATION_ID)

    def test_replacement_keeps_the_replaced_identity(self):
        first = notify(assigned_id=7)
        second = notify(replaces_id=7, summary="Download 80%",
                        known_id=lambda value: value == 7)
        self.assertIsInstance(second, NotifyRow)
        self.assertEqual(second.identity, first.identity)
        self.assertEqual(second.id, first.id)

    def test_dismissal_survives_a_replacement(self):
        first = notify(assigned_id=7)
        store = FakeStore(dismissed=[first.identity])
        panel = NotificationPanelModel(store)
        self.assertEqual(panel.render((first,)).rows, ())
        replacement = notify(replaces_id=7, summary="Download 80%",
                             known_id=lambda value: value == 7)
        self.assertEqual(panel.render((replacement,)).rows, ())

    def test_new_id_creates_a_new_identity(self):
        first = notify(assigned_id=7)
        later = notify(assigned_id=8)
        self.assertNotEqual(first.identity, later.identity)

    def test_redelivery_of_the_same_call_keeps_one_identity(self):
        first = notify(assigned_id=99, expire_timeout=0)
        again = notify(assigned_id=99, expire_timeout=0)
        self.assertEqual(first.identity, again.identity)

    def test_replacement_may_pass_the_matching_assigned_id(self):
        row = notify(replaces_id=7, assigned_id=7,
                     known_id=lambda value: value == 7)
        self.assertIsInstance(row, NotifyRow)
        self.assertEqual(row.id, "7")

    def test_replacement_refuses_a_bool_assigned_id(self):
        self.assertEqual(notify(replaces_id=1, assigned_id=True).code,
                         INVALID_NOTIFICATION_ID)

    def test_replacement_with_a_different_assigned_id_is_refused(self):
        refusal = notify(replaces_id=7, assigned_id=9,
                         known_id=lambda value: True)
        self.assertEqual(refusal.code, REPLACES_ID_MISMATCH)

    def test_replacement_naming_nothing_is_refused(self):
        refusal = notify(replaces_id=7, known_id=lambda value: False)
        self.assertEqual(refusal.code, UNKNOWN_REPLACES_ID)

    def test_replacement_without_a_resolver_is_refused(self):
        self.assertEqual(notify(replaces_id=7).code, UNKNOWN_REPLACES_ID)

    def test_replacement_resolver_that_raises_is_refused(self):
        def exploding(value):
            raise OSError("lookup failed")

        self.assertEqual(notify(replaces_id=7, known_id=exploding).code,
                         UNKNOWN_REPLACES_ID)

    def test_replacement_resolver_must_return_true_exactly(self):
        self.assertEqual(notify(replaces_id=7, known_id=lambda value: 1).code,
                         UNKNOWN_REPLACES_ID)

    def test_replaces_id_out_of_range_is_refused(self):
        self.assertEqual(notify(replaces_id=MAX_ID + 1).code,
                         UNKNOWN_REPLACES_ID)


class BoundTests(unittest.TestCase):
    def test_app_name_at_the_model_limit_is_accepted(self):
        row = notify(app_name="a" * MAX_APP_CHARS)
        self.assertEqual(len(row.app), MAX_APP_CHARS)
        self.assertEqual(row.source, "host-events")

    def test_app_name_over_the_model_limit_is_refused(self):
        refusal = notify(app_name="a" * (MAX_APP_CHARS + 1))
        self.assertEqual(refusal.code, APP_NAME_OVERSIZED)

    def test_summary_at_the_model_limit_is_accepted(self):
        row = notify(summary="s" * MAX_SUMMARY_CHARS)
        self.assertEqual(len(row.title), MAX_SUMMARY_CHARS)

    def test_summary_over_the_model_limit_is_refused(self):
        refusal = notify(summary="s" * (MAX_SUMMARY_CHARS + 1))
        self.assertEqual(refusal.code, SUMMARY_OVERSIZED)

    def test_body_at_the_model_limit_is_accepted(self):
        row = notify(body="b" * MAX_BODY_CHARS)
        self.assertEqual(len(row.body), MAX_BODY_CHARS)

    def test_body_over_the_model_limit_is_refused(self):
        refusal = notify(body="b" * (MAX_BODY_CHARS + 1))
        self.assertEqual(refusal.code, BODY_OVERSIZED)

    def test_topic_at_the_model_limit_is_accepted(self):
        row = notify(hints={"category": "t" * MAX_TOPIC_CHARS})
        self.assertEqual(len(row.topic), MAX_TOPIC_CHARS)

    def test_topic_over_the_model_limit_is_refused(self):
        refusal = notify(hints={"category": "t" * (MAX_TOPIC_CHARS + 1)})
        self.assertEqual(refusal.code, TOPIC_OVERSIZED)

    def test_oversized_text_is_never_truncated_into_the_row(self):
        refusal = notify(summary="s" * (MAX_SUMMARY_CHARS + 1))
        self.assertNotIsInstance(refusal, NotifyRow)
        self.assertEqual(refusal.as_dict(), {"refused": True,
                                             "code": SUMMARY_OVERSIZED})


class HostileTextTests(unittest.TestCase):
    def test_nul_in_summary_is_refused(self):
        self.assertEqual(notify(summary="bad\x00title").code, UNSAFE_TEXT)

    def test_control_character_in_body_is_refused(self):
        self.assertEqual(notify(body="ring\x07bell").code, UNSAFE_TEXT)

    def test_newline_in_body_is_refused_not_rewritten(self):
        self.assertEqual(notify(body="line one\nline two").code, UNSAFE_TEXT)

    def test_lone_surrogate_is_refused(self):
        self.assertEqual(notify(summary="broken \ud800 pair").code,
                         UNSAFE_TEXT)

    def test_zero_width_formatter_is_refused(self):
        self.assertEqual(notify(summary="invisible\u200bjoin").code,
                         UNSAFE_TEXT)

    def test_nul_in_app_name_is_refused(self):
        self.assertEqual(notify(app_name="app\x00name").code, UNSAFE_TEXT)

    def test_nul_in_icon_is_refused(self):
        self.assertEqual(notify(icon="icon\x00name").code, UNSAFE_TEXT)

    def test_control_character_in_action_is_refused(self):
        self.assertEqual(notify(actions=["default\x00", "Open"]).code,
                         UNSAFE_TEXT)

    def test_nul_in_category_is_refused(self):
        self.assertEqual(notify(hints={"category": "a\x00b"}).code,
                         UNSAFE_TEXT)


class MissingTextTests(unittest.TestCase):
    def test_empty_summary_and_body_are_refused(self):
        self.assertEqual(notify(summary="", body="").code, MISSING_TEXT)

    def test_whitespace_only_summary_and_body_are_refused(self):
        self.assertEqual(notify(summary="   ", body="\t").code, UNSAFE_TEXT)
        self.assertEqual(notify(summary="   ", body="  ").code, MISSING_TEXT)

    def test_empty_body_with_a_summary_is_accepted(self):
        row = notify(body="")
        self.assertIsInstance(row, NotifyRow)
        self.assertEqual(row.body, "")

    def test_empty_summary_with_a_body_is_accepted(self):
        row = notify(summary="")
        self.assertIsInstance(row, NotifyRow)
        self.assertEqual(row.title, "")


class UrgencyTests(unittest.TestCase):
    def test_absent_urgency_defaults_to_normal(self):
        self.assertEqual(notify().urgency, DEFAULT_URGENCY)

    def test_known_urgencies_are_carried(self):
        for value in (0, 1, 2):
            with self.subTest(urgency=value):
                self.assertEqual(notify(hints={"urgency": value}).urgency,
                                 value)

    def test_unknown_urgency_is_refused(self):
        for value in (3, -1, 255, "high", None, 1.5, True):
            with self.subTest(urgency=value):
                self.assertEqual(notify(hints={"urgency": value}).code,
                                 UNKNOWN_URGENCY)


class ExpiryTests(unittest.TestCase):
    def test_zero_means_never_expires(self):
        row = notify(expire_timeout=0)
        self.assertEqual(row.expiry, EXPIRES_NEVER)
        self.assertEqual(row.expire_timeout, 0)

    def test_minus_one_means_server_default(self):
        row = notify(expire_timeout=-1)
        self.assertEqual(row.expiry, EXPIRES_SERVER_DEFAULT)
        self.assertEqual(row.expire_timeout, -1)

    def test_zero_and_minus_one_are_distinguished(self):
        never = notify(expire_timeout=0)
        default = notify(expire_timeout=-1)
        self.assertNotEqual(never.expiry, default.expiry)
        self.assertEqual(never.expire_timeout, 0)
        self.assertEqual(default.expire_timeout, -1)

    def test_positive_timeout_is_after_seconds(self):
        row = notify(expire_timeout=5000)
        self.assertEqual(row.expiry, EXPIRES_AFTER_SECONDS)
        self.assertEqual(row.expire_timeout, 5000)

    def test_timeout_below_minus_one_is_refused(self):
        self.assertEqual(notify(expire_timeout=-2).code, NEGATIVE_TIMEOUT)
        self.assertEqual(notify(expire_timeout=-10_000).code,
                         NEGATIVE_TIMEOUT)

    def test_timeout_above_int32_is_refused(self):
        self.assertEqual(notify(expire_timeout=MAX_TIMEOUT + 1).code,
                         TIMEOUT_OUT_OF_RANGE)

    def test_int32_maximum_timeout_is_accepted(self):
        self.assertEqual(notify(expire_timeout=MAX_TIMEOUT).expiry,
                         EXPIRES_AFTER_SECONDS)


class ArgumentTypeTests(unittest.TestCase):
    def test_non_text_summary_is_refused(self):
        self.assertEqual(notify(summary=None).code, INVALID_ARGUMENT_TYPE)
        self.assertEqual(notify(summary=5).code, INVALID_ARGUMENT_TYPE)

    def test_non_text_app_name_is_refused(self):
        self.assertEqual(notify(app_name=b"bytes").code,
                         INVALID_ARGUMENT_TYPE)

    def test_non_text_icon_is_refused(self):
        self.assertEqual(notify(icon=None).code, INVALID_ARGUMENT_TYPE)

    def test_non_mapping_hints_are_refused(self):
        self.assertEqual(notify(hints=[]).code, INVALID_ARGUMENT_TYPE)

    def test_non_sequence_actions_are_refused(self):
        self.assertEqual(notify(actions="default").code,
                         INVALID_ARGUMENT_TYPE)

    def test_non_text_action_is_refused(self):
        self.assertEqual(notify(actions=["default", 7]).code,
                         INVALID_ARGUMENT_TYPE)

    def test_non_integer_replaces_id_is_refused(self):
        for value in (None, "7", 7.0, True):
            with self.subTest(replaces_id=value):
                self.assertEqual(notify(replaces_id=value).code,
                                 INVALID_ARGUMENT_TYPE)

    def test_non_integer_timeout_is_refused(self):
        for value in (None, "-1", 1.0, True):
            with self.subTest(expire_timeout=value):
                self.assertEqual(notify(expire_timeout=value).code,
                                 INVALID_ARGUMENT_TYPE)

    def test_hint_mapping_that_raises_is_refused(self):
        class Exploding(dict):
            def get(self, key, default=None):
                raise RuntimeError("hostile mapping")

        self.assertEqual(notify(hints=Exploding()).code,
                         INVALID_ARGUMENT_TYPE)

    def test_empty_actions_and_hints_are_accepted(self):
        self.assertIsInstance(notify(actions=[], hints={}), NotifyRow)


class ContractTests(unittest.TestCase):
    def test_refusal_codes_are_fixed_upper_case_tokens(self):
        self.assertTrue(REFUSAL_CODES)
        for code in REFUSAL_CODES:
            with self.subTest(code=code):
                self.assertEqual(code, code.upper())
                self.assertEqual(NotifyRefusal(code).code, code)

    def test_every_documented_code_is_produced_by_a_call(self):
        produced = {
            notify(summary=None).code,
            notify(app_name="a" * (MAX_APP_CHARS + 1)).code,
            notify(summary="s" * (MAX_SUMMARY_CHARS + 1)).code,
            notify(body="b" * (MAX_BODY_CHARS + 1)).code,
            notify(hints={"category": "t" * (MAX_TOPIC_CHARS + 1)}).code,
            notify(summary="\x00").code,
            notify(summary="", body="").code,
            notify(hints={"urgency": 9}).code,
            notify(expire_timeout=-2).code,
            notify(expire_timeout=MAX_TIMEOUT + 1).code,
            notify(replaces_id=7, known_id=lambda value: False).code,
            notify(replaces_id=0, assigned_id=None).code,
            notify(replaces_id=7, assigned_id=8,
                   known_id=lambda value: True).code,
            notify(arrival=-1).code,
        }
        self.assertEqual(produced, set(REFUSAL_CODES))

    def test_refusal_reports_itself_without_payload(self):
        refusal = notify(summary="\x00")
        self.assertTrue(refusal.refused)
        self.assertEqual(str(refusal), UNSAFE_TEXT)
        self.assertEqual(refusal.code, UNSAFE_TEXT)
        self.assertEqual(set(refusal.as_dict()), {"refused", "code"})

    def test_row_and_refusal_are_frozen(self):
        row = notify()
        with self.assertRaises(FrozenInstanceError):
            row.title = "rewritten"
        with self.assertRaises(FrozenInstanceError):
            notify(summary=None).code = "OTHER"

    def test_urgencies_are_the_specification_values(self):
        self.assertEqual(dbus_source.URGENCY_LOW, 0)
        self.assertEqual(dbus_source.URGENCY_NORMAL, 1)
        self.assertEqual(dbus_source.URGENCY_CRITICAL, URGENCY_CRITICAL)

    def test_module_imports_no_bus_client_and_opens_no_connection(self):
        for token in ("import dbus", "pydbus", "dbus_next", "gi.repository",
                      "import socket", "subprocess", "asyncio", "connect("):
            with self.subTest(token=token):
                self.assertNotIn(token, MODULE_SOURCE)

    def test_module_declares_an_explicit_public_surface(self):
        for name in ("translate_notify", "NotifyRow", "NotifyRefusal",
                     "REFUSAL_CODES", "MODEL_FIELDS"):
            with self.subTest(name=name):
                self.assertIn(name, dbus_source.__all__)


if __name__ == "__main__":
    unittest.main()
