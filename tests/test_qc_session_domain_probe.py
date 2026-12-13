"""SYNTHETIC fail-closed tests for the quick-controls session domain probe.

Every input here is injected: a fixed environment mapping and a temporary
fixture tree that stands in for ``/run/user/<uid>`` or ``/proc/self``. Nothing
reads the real process environment, the real ``/proc``/``/run``, another user's
files or a live desktop session. These are contract checks for the pure
provider, not Mint, Plasma, screen-reader or visual acceptance.

The exact user-visible sentence for each environment is asserted through
``describe_session`` because that string is what a session row would display.
"""
from collections.abc import Mapping
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from canopy_features.quick_controls import host_status_provider as provider
from tests.subtest_tables_support import assert_rows, assert_one_rows

UNKNOWN_TYPE = "Unknown session type"


class _RecordingEnviron(dict):
    """A dict that records every key the probe looks up."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.looked_up = []

    def get(self, key, default=None):
        self.looked_up.append(key)
        return super().get(key, default)


class _BrokenEnviron(Mapping):
    """A Mapping whose ``get`` fails: it must degrade, never raise."""

    def __getitem__(self, key):
        raise KeyError(key)

    def __iter__(self):
        return iter(())

    def __len__(self):
        return 0

    def get(self, key, default=None):
        raise TypeError("hostile mapping")


class SessionDomainProbeTests(unittest.TestCase):
    def setUp(self):
        handle = tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)

    # -- fixtures ---------------------------------------------------------
    def paths(self, lock_signal=None, **overrides):
        defaults = dict(
            proc_route=str(self.root / "missing" / "route"),
            sys_class_net=str(self.root / "missing" / "net"),
            proc_asound_cards=str(self.root / "missing" / "cards"),
            sys_power_supply=str(self.root / "missing" / "power"),
            default_sink=None,
            lock_signal=lock_signal,
        )
        defaults.update(overrides)
        return provider.HostPaths(**defaults)

    def lock(self, content, name="lock"):
        path = self.root / name
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="ascii")
        return str(path)

    def reading(self, environ, lock_signal=None):
        status = provider.probe(
            environ=environ, paths=self.paths(lock_signal=lock_signal))
        return status.session

    def sentence(self, environ, lock_signal=None):
        return provider.describe_session(self.reading(environ, lock_signal))

    # -- display server ---------------------------------------------------
    DISPLAY_CASES = (
        ('test_x11_local_seat0_sentence', {"XDG_SESSION_TYPE": "x11", "XDG_SEAT": "seat0", "DISPLAY": ":0"}, "unlocked\n"),
        ('test_wayland_local_seat0_sentence', {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0", "WAYLAND_DISPLAY": "wayland-0"}, "locked\n"),
        ('test_tty_without_display_is_scope_unknown', {"XDG_SESSION_TYPE": "tty", "XDG_SEAT": "seat1"}, None),
        ('test_unspecified_type_sentence', {"XDG_SESSION_TYPE": "unspecified", "XDG_SEAT": "seat0", "DISPLAY": ":0"}, None),
        ('test_unknown_type_and_seat_sentence', {"DISPLAY": ":0"}, None),
    )

    def test_display_server_sentences_fold(self):
        for case_name, case_env, lock_content in self.DISPLAY_CASES:
            with self.subTest(case=case_name):
                self.setUp()
                reading = self.reading(case_env, lock_signal=self.lock(lock_content) if lock_content is not None else None)
                if case_name == 'test_x11_local_seat0_sentence':
                    assert_one_rows(self, (
                        ('assertTrue#1', self.assertTrue, lambda: reading.available),
                    ))
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.value.session_type, lambda: 'x11'),
                        ('assertEqual#2', self.assertEqual, lambda: reading.value.seat, lambda: 'seat0'),
                        ('assertIs#3', self.assertIs, lambda: reading.value.remote, lambda: False),
                        ('assertIs#4', self.assertIs, lambda: reading.value.locked, lambda: False),
                        ('assertEqual#5', self.assertEqual, lambda: reading.notes, lambda: ()),
                        ('assertEqual#6', self.assertEqual, lambda: provider.describe_session(reading), lambda: 'X11 on seat0, local, unlocked'),
                    ))
                elif case_name == 'test_wayland_local_seat0_sentence':
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.value.session_type, lambda: 'wayland'),
                        ('assertIs#2', self.assertIs, lambda: reading.value.remote, lambda: False),
                        ('assertEqual#3', self.assertEqual, lambda: provider.describe_session(reading), lambda: 'Wayland on seat0, local, locked'),
                    ))
                elif case_name == 'test_tty_without_display_is_scope_unknown':
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.value.session_type, lambda: 'tty'),
                    ))
                    assert_one_rows(self, (
                        ('assertIsNone#1', self.assertIsNone, lambda: reading.value.remote),
                    ))
                    assert_rows(self, (
                        ('assertIn#1', self.assertIn, lambda: 'scope-unset', lambda: reading.notes),
                        ('assertEqual#2', self.assertEqual, lambda: provider.describe_session(reading), lambda: 'Text console on seat1, remote state unknown, lock state unknown'),
                    ))
                elif case_name == 'test_unspecified_type_sentence':
                    self.assertEqual(
                        provider.describe_session(reading),
                        "%s on seat0, local, lock state unknown" % UNKNOWN_TYPE)
                elif case_name == 'test_unknown_type_and_seat_sentence':
                    self.assertEqual(
                        provider.describe_session(reading),
                        "%s on an unknown seat, local, lock state unknown" % UNKNOWN_TYPE)
                else:
                    self.fail('unknown case %r' % (case_name,))

    # -- remote versus local ----------------------------------------------
    REMOTE_CASES = (
        ('test_remote_over_ssh_sentence', {"XDG_SESSION_TYPE": "x11", "XDG_SEAT": "seat0", "DISPLAY": "localhost:10.0", "SSH_CONNECTION": "203.0.113.9 51022 192.0.2.5 22"}, "locked\n"),
        ('test_remote_over_ssh_with_wayland_display', {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0", "WAYLAND_DISPLAY": "wayland-1", "SSH_CLIENT": "203.0.113.9 5 22"}, None),
        ('test_ssh_without_any_display_is_remote_not_unknown', {"XDG_SESSION_TYPE": "tty", "XDG_SEAT": "seat0", "SSH_TTY": "/dev/pts/3"}, None),
        ('test_display_without_ssh_is_local', {"XDG_SESSION_TYPE": "x11", "XDG_SEAT": "seat0", "DISPLAY": ":1"}, None),
        ('test_wayland_display_without_ssh_is_local', {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0", "WAYLAND_DISPLAY": "wayland-0"}, None),
        ('test_no_display_variables_has_a_named_scope_gap', {"XDG_SESSION_TYPE": "tty"}, None),
        ('test_ssh_wins_over_a_forwarded_display', {"XDG_SESSION_TYPE": "x11", "DISPLAY": "localhost:10.0", "SSH_CONNECTION": "192.0.2.1 40000 192.0.2.2 22"}, None),
    )

    def test_remote_scope_matrix_fold(self):
        for case_name, case_env, lock_content in self.REMOTE_CASES:
            with self.subTest(case=case_name):
                self.setUp()
                reading = self.reading(case_env, lock_signal=self.lock(lock_content) if lock_content is not None else None)
                if case_name == 'test_remote_over_ssh_sentence':
                    assert_rows(self, (
                        ('assertIs#1', self.assertIs, lambda: reading.value.remote, lambda: True),
                        ('assertEqual#2', self.assertEqual, lambda: provider.describe_session(reading), lambda: 'X11 on seat0, remote over SSH, locked'),
                    ))
                elif case_name == 'test_remote_over_ssh_with_wayland_display':
                    self.assertIs(reading.value.remote, True)
                elif case_name == 'test_ssh_without_any_display_is_remote_not_unknown':
                    assert_rows(self, (
                        ('assertIs#1', self.assertIs, lambda: reading.value.remote, lambda: True),
                        ('assertNotIn#2', self.assertNotIn, lambda: 'scope-unset', lambda: reading.notes),
                    ))
                elif case_name == 'test_display_without_ssh_is_local':
                    self.assertIs(reading.value.remote, False)
                elif case_name == 'test_wayland_display_without_ssh_is_local':
                    self.assertIs(reading.value.remote, False)
                elif case_name == 'test_no_display_variables_has_a_named_scope_gap':
                    assert_one_rows(self, (
                        ('assertIsNone#1', self.assertIsNone, lambda: reading.value.remote),
                    ))
                    assert_rows(self, (
                        ('assertIn#1', self.assertIn, lambda: 'scope-unset', lambda: reading.notes),
                    ))
                elif case_name == 'test_ssh_wins_over_a_forwarded_display':
                    self.assertIs(reading.value.remote, True)
                else:
                    self.fail('unknown case %r' % (case_name,))

    # -- unavailable, never blank ----------------------------------------
    UNAVAILABLE_CASES = (
        ('test_no_session_variable_is_a_named_reason_and_sentence', {}, None),
        ('test_oversized_session_type_is_value_too_long', {"XDG_SESSION_TYPE": "x" * 65}, None),
        ('test_control_characters_in_type_are_named_on_an_available_row', {"XDG_SESSION_TYPE": "wayland\n", "XDG_CURRENT_DESKTOP": "KDE"}, None),
        ('test_control_characters_alone_are_a_named_unavailable_reason', {"XDG_SESSION_TYPE": "wayland\x00"}, None),
        ('test_non_ascii_type_is_named_and_never_echoed', {"XDG_SESSION_TYPE": "w\u00e4yland", "XDG_CURRENT_DESKTOP": "KDE"}, None),
        ('test_non_ascii_alone_is_a_named_unavailable_reason', {"XDG_SEAT": "seat\u00e9"}, None),
        ('test_malformed_type_token_is_named_not_coerced', {"XDG_SESSION_TYPE": "plasma", "XDG_CURRENT_DESKTOP": "KDE"}, None),
        ('test_empty_variable_counts_as_absent', {"XDG_SESSION_TYPE": "", "XDG_SEAT": "", "DISPLAY": ":0"}, None),
    )

    def test_unavailable_reasons_fold(self):
        for case_name, case_env, lock_content in self.UNAVAILABLE_CASES:
            with self.subTest(case=case_name):
                self.setUp()
                reading = self.reading(case_env, lock_signal=self.lock(lock_content) if lock_content is not None else None)
                if case_name == 'test_no_session_variable_is_a_named_reason_and_sentence':
                    assert_one_rows(self, (
                        ('assertFalse#1', self.assertFalse, lambda: reading.available),
                    ))
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.reason, lambda: 'session-unset'),
                    ))
                    assert_one_rows(self, (
                        ('assertIsNone#1', self.assertIsNone, lambda: reading.value),
                    ))
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: provider.describe_session(reading), lambda: 'Session unavailable — no session variable'),
                    ))
                elif case_name == 'test_oversized_session_type_is_value_too_long':
                    assert_one_rows(self, (
                        ('assertFalse#1', self.assertFalse, lambda: reading.available),
                    ))
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.reason, lambda: 'value-too-long'),
                        ('assertEqual#2', self.assertEqual, lambda: provider.describe_session(reading), lambda: 'Session unavailable — a session value is longer than 64 bytes'),
                    ))
                elif case_name == 'test_control_characters_in_type_are_named_on_an_available_row':
                    assert_one_rows(self, (
                        ('assertTrue#1', self.assertTrue, lambda: reading.available),
                    ))
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.value.session_type, lambda: 'unspecified'),
                        ('assertIn#2', self.assertIn, lambda: 'control-characters', lambda: reading.notes),
                        ('assertEqual#3', self.assertEqual, lambda: provider.describe_session(reading), lambda: '%s on an unknown seat, remote state unknown, lock state unknown' % UNKNOWN_TYPE),
                    ))
                elif case_name == 'test_control_characters_alone_are_a_named_unavailable_reason':
                    assert_one_rows(self, (
                        ('assertFalse#1', self.assertFalse, lambda: reading.available),
                    ))
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.reason, lambda: 'control-characters'),
                        ('assertEqual#2', self.assertEqual, lambda: provider.describe_session(reading), lambda: 'Session unavailable — a session value contains control characters'),
                    ))
                elif case_name == 'test_non_ascii_type_is_named_and_never_echoed':
                    assert_one_rows(self, (
                        ('assertTrue#1', self.assertTrue, lambda: reading.available),
                    ))
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.value.session_type, lambda: 'unspecified'),
                        ('assertIn#2', self.assertIn, lambda: 'non-ascii', lambda: reading.notes),
                        ('assertNotIn#3', self.assertNotIn, lambda: 'wäyland', lambda: provider.describe_session(reading)),
                    ))
                elif case_name == 'test_non_ascii_alone_is_a_named_unavailable_reason':
                    assert_one_rows(self, (
                        ('assertFalse#1', self.assertFalse, lambda: reading.available),
                    ))
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.reason, lambda: 'non-ascii'),
                        ('assertEqual#2', self.assertEqual, lambda: provider.describe_session(reading), lambda: 'Session unavailable — a session value is not ASCII'),
                    ))
                elif case_name == 'test_malformed_type_token_is_named_not_coerced':
                    assert_one_rows(self, (
                        ('assertTrue#1', self.assertTrue, lambda: reading.available),
                    ))
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.value.session_type, lambda: 'unspecified'),
                        ('assertIn#2', self.assertIn, lambda: 'malformed-content', lambda: reading.notes),
                    ))
                elif case_name == 'test_empty_variable_counts_as_absent':
                    assert_one_rows(self, (
                        ('assertTrue#1', self.assertTrue, lambda: reading.available),
                    ))
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.value.session_type, lambda: 'unspecified'),
                        ('assertEqual#2', self.assertEqual, lambda: reading.value.seat, lambda: ''),
                        ('assertIn#3', self.assertIn, lambda: 'session-unset', lambda: reading.notes),
                        ('assertIn#4', self.assertIn, lambda: 'seat-unset', lambda: reading.notes),
                    ))
                else:
                    self.fail('unknown case %r' % (case_name,))

    # -- seat -------------------------------------------------------------
    SEAT_CASES = (
        ('test_missing_seat_has_a_named_seat_gap', {"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"}, None),
        ('test_oversized_seat_is_dropped_with_a_named_reason', {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "s" * 65, "DISPLAY": ":0"}, None),
        ('test_control_characters_in_seat_are_named', {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0\x00", "DISPLAY": ":0"}, None),
        ('test_seat_at_the_exact_bound_is_accepted', {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "a" * 64, "DISPLAY": ":0"}, None),
        ('test_seat_only_still_answers_with_a_local_scope', {"XDG_SEAT": "seat0", "DISPLAY": ":0"}, None),
    )

    def test_seat_rules_fold(self):
        for case_name, case_env, lock_content in self.SEAT_CASES:
            with self.subTest(case=case_name):
                self.setUp()
                reading = self.reading(case_env, lock_signal=self.lock(lock_content) if lock_content is not None else None)
                if case_name == 'test_missing_seat_has_a_named_seat_gap':
                    assert_rows(self, (
                        ('assertIn#1', self.assertIn, lambda: 'seat-unset', lambda: reading.notes),
                        ('assertEqual#2', self.assertEqual, lambda: reading.value.detail, lambda: 'unknown, local, unknown'),
                    ))
                elif case_name == 'test_oversized_seat_is_dropped_with_a_named_reason':
                    assert_one_rows(self, (
                        ('assertTrue#1', self.assertTrue, lambda: reading.available),
                    ))
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.value.seat, lambda: ''),
                        ('assertIn#2', self.assertIn, lambda: 'value-too-long', lambda: reading.notes),
                        ('assertEqual#3', self.assertEqual, lambda: provider.describe_session(reading), lambda: 'Wayland on an unknown seat, local, lock state unknown'),
                    ))
                elif case_name == 'test_control_characters_in_seat_are_named':
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.value.seat, lambda: ''),
                        ('assertIn#2', self.assertIn, lambda: 'control-characters', lambda: reading.notes),
                    ))
                elif case_name == 'test_seat_at_the_exact_bound_is_accepted':
                    seat = "a" * 64
                    assert_rows(self, (
                        ('assertEqual#1', self.assertEqual, lambda: reading.value.seat, lambda: seat),
                        ('assertLessEqual#2', self.assertLessEqual, lambda: len(reading.value.detail.encode('ascii')), lambda: provider.MAX_SESSION_VALUE_BYTES),
                    ))
                elif case_name == 'test_seat_only_still_answers_with_a_local_scope':
                    assert_one_rows(self, (
                        ('assertTrue#1', self.assertTrue, lambda: reading.available),
                    ))
                    assert_rows(self, (
                        ('assertIn#1', self.assertIn, lambda: 'session-unset', lambda: reading.notes),
                    ))
                else:
                    self.fail('unknown case %r' % (case_name,))


    LOCK_CASES = (
        ('test_declared_locked_signal', {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0", "WAYLAND_DISPLAY": "wayland-0"}, 'content', "locked\n", None),
        ('test_declared_unlocked_signal', {"XDG_SESSION_TYPE": "x11", "XDG_SEAT": "seat0", "DISPLAY": ":0"}, 'content', "unlocked\n", None),
        ('test_absent_lock_file_is_named_not_guessed', {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0", "DISPLAY": ":0"}, 'missing', None, 'no-lock-signal'),
        ('test_no_declared_lock_signal_is_unknown', {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0", "DISPLAY": ":0"}, 'none', None, 'no-lock-signal'),
        ('test_oversized_lock_file_is_value_too_long', {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0", "DISPLAY": ":0"}, 'content', b"locked\n" * 20, 'value-too-long'),
        ('test_lock_file_control_characters_are_named', {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0", "DISPLAY": ":0"}, 'content', b"loc\nked", 'control-characters'),
        ('test_unreadable_lock_file_is_a_named_reason', {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0", "DISPLAY": ":0"}, 'denied', None, 'file-unreadable'),
    )

    def test_lock_signal_matrix_fold(self):
        for case_name, case_env, lock_kind, lock_content, expected_reason in self.LOCK_CASES:
            with self.subTest(case=case_name):
                self.setUp()
                if lock_kind == 'content':
                    lock_signal = self.lock(lock_content)
                elif lock_kind == 'missing':
                    lock_signal = str(self.root / 'no-such-lock')
                elif lock_kind == 'none':
                    lock_signal = None
                elif lock_kind == 'denied':
                    lock_signal = self.lock('locked\n', 'denied-lock')
                else:
                    self.fail('unknown lock kind %r' % (lock_kind,))
                if lock_kind == 'denied':
                    with patch.object(provider.os, 'open', side_effect=PermissionError('denied')):
                        reading = self.reading(case_env, lock_signal=lock_signal)
                else:
                    reading = self.reading(case_env, lock_signal=lock_signal)
                if case_name == 'test_declared_locked_signal':
                    assert_rows(self, (
                        ('assertIs#1', self.assertIs, lambda: reading.value.locked, lambda: True),
                        ('assertEqual#2', self.assertEqual, lambda: reading.notes, lambda: ()),
                    ))
                elif case_name == 'test_declared_unlocked_signal':
                    self.assertIs(reading.value.locked, False)
                else:
                    self.assertIsNone(reading.value.locked)
                    if case_name == 'test_no_declared_lock_signal_is_unknown':
                        self.assertEqual(reading.notes, (expected_reason,))
                        self.assertIsNone(provider.DEFAULT_PATHS.lock_signal)
                    elif case_name == 'test_absent_lock_file_is_named_not_guessed':
                        self.assertIn(expected_reason, reading.notes)
                        self.assertEqual(provider.describe_session(reading), 'Wayland on seat0, local, lock state unknown')
                    elif case_name == 'test_unreadable_lock_file_is_a_named_reason':
                        self.assertIn(expected_reason, reading.notes)
                        self.assertEqual(provider.describe_session(reading), 'Wayland on seat0, local, lock state unknown')
                    else:
                        self.assertIn(expected_reason, reading.notes)


    def test_lock_directory_is_not_a_regular_file(self):
        directory = self.root / "lock-dir"
        directory.mkdir()
        reading = self.reading(
            {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0",
             "DISPLAY": ":0"},
            lock_signal=str(directory))
        assert_rows(self, (
            ('assertIn#1', self.assertIn, lambda: 'not-regular-file', lambda: reading.notes),
        ))
        assert_one_rows(self, (
            ('assertIsNone#1', self.assertIsNone, lambda: reading.value.locked),
        ))

    # -- bounds and isolation --------------------------------------------
    def test_only_the_eight_declared_environment_keys_are_read(self):
        environ = _RecordingEnviron({
            "XDG_SESSION_TYPE": "wayland",
            "XDG_SEAT": "seat0",
            "DISPLAY": ":0",
            "HOME": "/home/someone",
            "XDG_RUNTIME_DIR": "/run/user/1000",
            "SSH_AUTH_SOCK": "/run/user/1000/keyring/ssh",
        })
        self.reading(environ)
        assert_rows(self, (
            ('assertLessEqual#1', self.assertLessEqual, lambda: len(environ.looked_up), lambda: len(provider.SESSION_ENV_KEYS)),
            ('assertEqual#2', self.assertEqual, lambda: set(environ.looked_up), lambda: set(provider.SESSION_ENV_KEYS)),
        ))
        for key in ("HOME", "XDG_RUNTIME_DIR", "SSH_AUTH_SOCK"):
            self.assertNotIn(key, environ.looked_up)

    def test_a_hostile_mapping_degrades_to_a_named_reason(self):
        reading = self.reading(_BrokenEnviron())
        assert_one_rows(self, (
            ('assertFalse#1', self.assertFalse, lambda: reading.available),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: reading.reason, lambda: 'malformed-content'),
        ))

    def test_no_file_outside_the_injected_fixture_root_is_touched(self):
        touched = []
        real_stat = provider.os.stat
        real_open = provider.os.open
        real_scandir = provider.os.scandir

        def guarded(call, path, *args, **kwargs):
            touched.append(str(path))
            return call(path, *args, **kwargs)

        with patch.object(provider.os, "stat",
                          side_effect=lambda p, *a, **k: guarded(
                              real_stat, p, *a, **k)), \
                patch.object(provider.os, "open",
                             side_effect=lambda p, *a, **k: guarded(
                                 real_open, p, *a, **k)), \
                patch.object(provider.os, "scandir",
                             side_effect=lambda p, *a, **k: guarded(
                                 real_scandir, p, *a, **k)):
            self.reading(
                {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0",
                 "DISPLAY": ":0"},
                lock_signal=self.lock("locked\n", "guarded-lock"))
        self.assertTrue(touched)
        root = str(self.root)
        for path in touched:
            self.assertTrue(path.startswith(root),
                            "read outside the fixture root: %r" % (path,))
            self.assertNotIn("/run/user/", path)
            self.assertNotIn("/proc/", path)

    def test_detail_is_bounded_printable_ascii(self):
        reading = self.reading(
            {"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "s" * 64,
             "DISPLAY": ":0"},
            lock_signal=self.lock("unlocked\n"))
        detail = reading.value.detail
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: detail.isascii()),
        ))
        assert_rows(self, (
            ('assertLessEqual#1', self.assertLessEqual, lambda: len(detail.encode('ascii')), lambda: provider.MAX_SESSION_VALUE_BYTES),
        ))
        for char in detail:
            self.assertTrue(char.isprintable())

    def test_snapshot_json_carries_the_session_fields(self):
        status = provider.probe(
            environ={"XDG_SESSION_TYPE": "wayland", "XDG_SEAT": "seat0",
                     "WAYLAND_DISPLAY": "wayland-0"},
            paths=self.paths())
        payload = json.loads(status.to_json_bytes().decode("ascii"))
        session = payload["domains"]["session"]["value"]
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: session['session_type'], lambda: 'wayland'),
            ('assertEqual#2', self.assertEqual, lambda: session['seat'], lambda: 'seat0'),
            ('assertIs#3', self.assertIs, lambda: session['remote'], lambda: False),
        ))
        assert_one_rows(self, (
            ('assertIsNone#1', self.assertIsNone, lambda: session['locked']),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: session['detail'], lambda: 'seat0, local, unknown'),
        ))
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: status.to_json_bytes().isascii()),
        ))

    # -- construction and API guards -------------------------------------
    def test_describe_session_rejects_a_non_session_reading(self):
        network = provider.DomainReading(
            "network", provider.NetworkValue(True, "wlan0", "route"))
        with self.assertRaises(provider.HostStatusError):
            provider.describe_session(network)

    def test_session_value_rejects_hostile_direct_construction(self):
        cases = (
            lambda: provider.SessionValue("plasma"),
            lambda: provider.SessionValue("x11", seat="seat 0"),
            lambda: provider.SessionValue("x11", seat="s" * 65),
            lambda: provider.SessionValue("x11", remote=1),
            lambda: provider.SessionValue("x11", locked="yes"),
        )
        for index, build in enumerate(cases):
            with self.subTest(case=index):
                with self.assertRaises(provider.HostStatusError):
                    build()

    def test_every_named_session_reason_is_bounded_and_published(self):
        names = (
            "session-unset", "seat-unset", "scope-unset", "value-too-long",
            "control-characters", "non-ascii", "malformed-content",
            "no-lock-signal", "file-unreadable", "not-regular-file",
        )
        for name in names:
            with self.subTest(reason=name):
                self.assertIn(name, provider.REASONS)
                self.assertLessEqual(len(name.encode("ascii")), 24)


if __name__ == "__main__":
    unittest.main()
