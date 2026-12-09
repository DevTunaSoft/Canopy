"""SYNTHETIC tests for host-status source precedence in the Python provider.

The provider serves the four quick-controls domains from two producers:

* ``host-status-provider`` — the in-process v1 read (:func:`provider.probe`),
  which is what the compiled shell's mirror already renders; and
* ``canopy-status`` — the Rust binary's
  ``canopy.quick-controls.host-status.v2``
  document, reached only through ``rust_status_adapter.load_status``.

These tests pin the wiring added to ``host_status_provider.read_document``:

1. one adapter attempt per read, bounded to the low seconds;
2. the v2 document wins whole, and the document names ``canopy-status``;
3. any unavailability code falls back to the untouched v1 read, and the
   document names ``host-status-provider`` plus the code that caused it;
4. a domain missing from a winning v2 document stays unavailable — it is never
   filled from the v1 read;
5. the v1 fallback still carries its known gaps, so nobody mistakes it for the
   fixed producer. The session sentinel defect reproduces on the fallback; the
   stat-size bound is pinned where it actually ships (the compiled in-process
   reader in ``prototype/classic/main.cpp``), which this change does not touch.

No test runs the Rust binary, reads ``/proc``, ``/sys`` or the real env,
or needs a clock inside the provider. The adapter is injected, and the v1 read
is either a hand-built snapshot or the real provider against a temporary tree.
"""
from __future__ import annotations

import ast
import os
from pathlib import Path
import stat
import tempfile
import time
from types import MappingProxyType, SimpleNamespace
import unittest
from unittest import mock

from canopy_features.quick_controls import host_status_provider as provider
from tests.subtest_tables_support import assert_rows

ROOT = Path(__file__).resolve().parents[1]
PROVIDER_PATH = (ROOT / "canopy_features" / "quick_controls"
                 / "host_status_provider.py")
MAIN_CPP = ROOT / "prototype" / "classic" / "main.cpp"

UNAVAILABILITY_CODES = (
    "binary-absent",
    "binary-not-executable",
    "binary-unlaunchable",
    "binary-failed",
    "binary-timeout",
    "output-too-large",
    "bad-json",
    "missing-domain",
)


# ---------------------------------------------------------------------------
# A stand-in adapter with the real adapter's public shape.
# ---------------------------------------------------------------------------
class Adapter:
    """Minimal stand-in for ``rust_status_adapter``; counts every attempt."""

    SCHEMA = provider.SCHEMA_V2

    def __init__(self, result, schema=None):
        if schema is not None:
            self.SCHEMA = schema
        self.result = result
        self.calls = 0
        self.timeouts = []

    def load_status(self, timeout=None):
        self.calls += 1
        self.timeouts.append(timeout)
        return self.result


def unavailable(code):
    return SimpleNamespace(available=False, code=code)


def reading(domain, **fields):
    base = {"state": "present", "reason": "ok", "notes": ()}
    base.update(fields)
    return SimpleNamespace(**base)


def rust_document(**overrides):
    """The pinned v2 fixture: values deliberately unlike the v1 snapshot."""
    domains = {
        "network": reading("network", connected=True, interface="wlan0",
                           signal="route"),
        "audio": reading("audio", notes=("no-default-sink",), card_index=0,
                         card_name="PCH", default_sink=None),
        "power": reading("power", percent=100, status="full", device="BAT0",
                         detail="Full"),
        "session": reading("session", notes=("session-unset",),
                           session_type=None, seat="seat0",
                           desktop="X-Cinnamon", locked=None),
    }
    domains.update(overrides)
    return SimpleNamespace(available=True, **domains)


def python_status():
    """A v1 snapshot whose facts differ from :func:`rust_document`."""
    return provider.HostStatus(
        network=provider.DomainReading(
            "network", provider.NetworkValue(True, "eth0", "route")),
        audio=provider.DomainReading(
            "audio", provider.AudioValue(0, "PCH", None),
            notes=("no-default-sink",)),
        power=provider.DomainReading(
            "power", provider.PowerValue(55, "discharging", "BAT1",
                                         "Discharging")),
        session=provider.DomainReading(
            "session",
            provider.SessionValue("unspecified", "X-Cinnamon", locked=None),
            notes=("no-lock-signal",)),
    )


def empty_paths(root):
    for relative in ("proc/net", "sys/class/net", "proc/asound",
                     "sys/power_supply"):
        os.makedirs(os.path.join(root, relative))
    return provider.HostPaths(
        proc_route=os.path.join(root, "proc", "net", "route"),
        sys_class_net=os.path.join(root, "sys", "class", "net"),
        proc_asound_cards=os.path.join(root, "proc", "asound", "cards"),
        sys_power_supply=os.path.join(root, "sys", "power_supply"),
    )


class ProviderCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        self.paths = empty_paths(self.root)

    def read(self, adapter=None, environ=None,
             timeout=provider.RUST_TIMEOUT_SECONDS):
        return provider.read_document(
            adapter=adapter, environ={} if environ is None else environ,
            paths=self.paths, timeout=timeout)

    def fallback(self, code="binary-absent", status=None):
        status = python_status() if status is None else status
        with mock.patch.object(provider, "probe",
                               return_value=status) as probe:
            document = self.read(Adapter(unavailable(code)))
        return document, probe


# ---------------------------------------------------------------------------
# 1. The v2 document is served whole, under one source token.
# ---------------------------------------------------------------------------
class RustDocumentWins(ProviderCase):
    def test_rust_document_is_served_whole(self):
        document = self.read(Adapter(rust_document()))
        assert_rows(self, (
            ('document.source', self.assertEqual, lambda: document.source, lambda: provider.SOURCE_RUST),
            ('document.schema', self.assertEqual, lambda: document.schema, lambda: provider.SCHEMA_V2),
            ("document.fact('network', 'interface')", self.assertEqual, lambda: document.fact('network', 'interface'), lambda: 'wlan0'),
            ("document.fact('power', 'status')", self.assertEqual, lambda: document.fact('power', 'status'), lambda: 'full'),
            ("document.fact('power', 'percent')", self.assertEqual, lambda: document.fact('power', 'percent'), lambda: 100),
            ("document.fact('audio', 'card_name')", self.assertEqual, lambda: document.fact('audio', 'card_name'), lambda: 'PCH'),
            ("document.fact('session', 'seat')", self.assertEqual, lambda: document.fact('session', 'seat'), lambda: 'seat0'),
            ('tuple(document.domains)', self.assertEqual, lambda: tuple(document.domains), lambda: provider.DOMAINS),
        ))

    def test_rust_document_reports_one_successful_attempt(self):
        adapter = Adapter(rust_document())
        document = self.read(adapter)
        self.assertEqual(document.query.code, "ok")
        self.assertEqual(document.query.attempts, 1)
        self.assertFalse(document.query.fell_back)
        self.assertEqual(adapter.calls, 1)

    def test_python_read_is_not_consulted_when_rust_answered(self):
        with mock.patch.object(
                provider, "probe",
                side_effect=AssertionError("v1 read ran for a v2 document")):
            document = self.read(Adapter(rust_document()))
        self.assertEqual(document.source, provider.SOURCE_RUST)

    def test_rust_null_facts_stay_null_and_never_become_empty_strings(self):
        document = self.read(Adapter(rust_document()))
        self.assertIsNone(document.fact("session", "session_type"))
        self.assertIsNone(document.fact("audio", "default_sink"))
        self.assertIsNone(document.fact("session", "locked"))

    def test_rust_keeps_type_seat_and_lock_as_separate_facts(self):
        session = self.read(Adapter(rust_document())).entry("session")
        assert_rows(self, (
            ("'session_type'", self.assertIn, lambda: 'session_type', lambda: session),
            ("'seat'", self.assertIn, lambda: 'seat', lambda: session),
            ("'locked'", self.assertIn, lambda: 'locked', lambda: session),
            ("session['seat']", self.assertEqual, lambda: session['seat'], lambda: 'seat0'),
        ))

    def test_rust_unavailable_domain_is_not_filled_from_python(self):
        document = rust_document(
            power=reading("power", state="absent", reason="no-battery"))
        with mock.patch.object(
                provider, "probe",
                side_effect=AssertionError("v1 read filled a v2 domain")):
            result = self.read(Adapter(document))
        self.assertEqual(result.entry("power")["state"], "absent")
        self.assertEqual(result.entry("power")["reason"], "no-battery")
        self.assertIsNone(result.fact("power", "percent"))
        self.assertEqual(result.source, provider.SOURCE_RUST)

    def test_rust_missing_domain_is_unavailable_and_not_filled(self):
        document = rust_document()
        del document.power
        with mock.patch.object(
                provider, "probe",
                side_effect=AssertionError("v1 read filled a missing domain")):
            result = self.read(Adapter(document))
        self.assertEqual(result.source, provider.SOURCE_RUST)
        self.assertEqual(result.entry("power")["state"], "absent")
        self.assertEqual(result.entry("power")["reason"],
                         provider.DOMAIN_MISSING)
        self.assertIsNone(result.fact("power", "percent"))
        # The other three domains still come from the same v2 document.
        self.assertEqual(result.fact("network", "interface"), "wlan0")

    def test_rust_truncated_state_is_not_collapsed_into_absent(self):
        document = rust_document(
            power=reading("power", state="truncated", reason="file-too-large"))
        result = self.read(Adapter(document))
        self.assertEqual(result.entry("power")["state"], "truncated")
        self.assertEqual(result.entry("power")["reason"], "file-too-large")


# ---------------------------------------------------------------------------
# 2. Any unavailability code falls back, and the document says so.
# ---------------------------------------------------------------------------
class Fallback(ProviderCase):
    def test_each_unavailability_code_falls_back(self):
        for code in UNAVAILABILITY_CODES:
            with self.subTest(code=code):
                document, probe = self.fallback(code)
                self.assertEqual(document.source, provider.SOURCE_PROVIDER)
                self.assertEqual(document.schema, provider.SCHEMA_V1)
                self.assertEqual(document.query.code, code)
                self.assertTrue(document.query.fell_back)
                self.assertEqual(probe.call_count, 1)

    def test_adapter_absent_from_the_tree_falls_back(self):
        with mock.patch.object(provider, "_rust_adapter_module",
                               return_value=None):
            with mock.patch.object(provider, "probe",
                                   return_value=python_status()) as probe:
                document = self.read()
        self.assertEqual(document.source, provider.SOURCE_PROVIDER)
        self.assertEqual(document.query.code, provider.ADAPTER_ABSENT)
        self.assertEqual(probe.call_count, 1)

    def test_adapter_that_raises_a_timeout_falls_back_with_that_code(self):
        class Expired(Exception):
            pass

        class Slow:
            SCHEMA = provider.SCHEMA_V2

            def load_status(self, timeout=None):
                raise Expired("timed out")

        # The adapter's own TimeoutExpired class is recognised by name.
        Expired.__name__ = "TimeoutExpired"
        document = self.read(Slow())
        self.assertEqual(document.source, provider.SOURCE_PROVIDER)
        self.assertEqual(document.query.code, provider.BINARY_TIMEOUT)

    def test_adapter_that_raises_anything_else_is_adapter_error(self):
        class Broken:
            SCHEMA = provider.SCHEMA_V2

            def load_status(self, timeout=None):
                raise RuntimeError("adapter bug")

        document = self.read(Broken())
        self.assertEqual(document.source, provider.SOURCE_PROVIDER)
        self.assertEqual(document.query.code, provider.ADAPTER_ERROR)

    def test_adapter_with_the_wrong_schema_is_refused(self):
        adapter = Adapter(rust_document(), schema=provider.SCHEMA_V1)
        document = self.read(adapter)
        self.assertEqual(document.source, provider.SOURCE_PROVIDER)
        self.assertEqual(document.query.code, provider.ADAPTER_ERROR)
        self.assertEqual(adapter.calls, 0)

    def test_adapter_result_without_a_named_code_is_adapter_error(self):
        document = self.read(Adapter(SimpleNamespace(available=False)))
        self.assertEqual(document.source, provider.SOURCE_PROVIDER)
        self.assertEqual(document.query.code, provider.ADAPTER_ERROR)

    def test_adapter_returning_nothing_is_adapter_error(self):
        document = self.read(Adapter(None))
        self.assertEqual(document.source, provider.SOURCE_PROVIDER)
        self.assertEqual(document.query.code, provider.ADAPTER_ERROR)


# ---------------------------------------------------------------------------
# 3. The attempt is bounded: one call, low seconds, no per-field launch.
# ---------------------------------------------------------------------------
class BoundedAttempt(ProviderCase):
    def test_one_adapter_call_per_read_even_when_unavailable(self):
        for code in UNAVAILABILITY_CODES:
            with self.subTest(code=code):
                adapter = Adapter(unavailable(code))
                with mock.patch.object(provider, "probe",
                                       return_value=python_status()):
                    self.read(adapter)
                self.assertEqual(adapter.calls, 1)
                self.assertEqual(adapter.timeouts, [3.0])

    def test_timeout_is_in_the_low_seconds_and_passed_once(self):
        adapter = Adapter(rust_document())
        self.read(adapter)
        assert_rows(self, (
            ('len(adapter.timeouts)', self.assertEqual, lambda: len(adapter.timeouts), lambda: 1),
            ('provider.RUST_TIMEOUT_SECONDS', self.assertLessEqual, lambda: provider.RUST_TIMEOUT_SECONDS, lambda: 5.0),
            ('provider.RUST_TIMEOUT_SECONDS', self.assertGreater, lambda: provider.RUST_TIMEOUT_SECONDS, lambda: 0),
            ('adapter.timeouts[0]', self.assertEqual, lambda: adapter.timeouts[0], lambda: provider.RUST_TIMEOUT_SECONDS),
        ))

    def test_timeout_outside_the_bound_is_refused(self):
        for value in (0, -1, 5.5, 60, "3", None):
            with self.subTest(value=value):
                with self.assertRaises(provider.HostStatusError):
                    self.read(Adapter(rust_document()), timeout=value)

    def test_absent_check_cost_is_measured_and_bounded(self):
        adapter = Adapter(unavailable("binary-absent"))
        provider.read_document(adapter=adapter, environ={}, paths=self.paths)
        samples = []
        for _ in range(200):
            started = time.perf_counter()
            document = provider.read_document(
                adapter=adapter, environ={}, paths=self.paths)
            samples.append((time.perf_counter() - started) * 1000.0)
            self.assertEqual(document.query.code, "binary-absent")
        samples.sort()
        median = samples[len(samples) // 2]
        print("\nabsent-check cost: median %.3f ms, p95 %.3f ms, max %.3f ms"
              % (median, samples[189], samples[-1]))
        self.assertLess(median, 5.0)
        self.assertLess(samples[-1], 50.0)


# ---------------------------------------------------------------------------
# 4. One document, one source: no field is ever borrowed from the loser.
# ---------------------------------------------------------------------------
class NoMixing(ProviderCase):
    def test_document_carries_exactly_one_source_token(self):
        rust = self.read(Adapter(rust_document()))
        fallback, _ = self.fallback()
        self.assertEqual(
            {rust.source, fallback.source},
            {provider.SOURCE_RUST, provider.SOURCE_PROVIDER})
        self.assertEqual(rust.to_dict()["source"], provider.SOURCE_RUST)
        self.assertEqual(fallback.to_dict()["source"],
                         provider.SOURCE_PROVIDER)

    def test_rust_document_never_contains_a_v1_fact(self):
        rust = self.read(Adapter(rust_document()))
        self.assertEqual(rust.fact("network", "interface"), "wlan0")
        self.assertEqual(rust.fact("power", "device"), "BAT0")
        self.assertEqual(rust.fact("session", "session_type"), None)
        # v1 emits these same facts with different values (see the fallback
        # tests): eth0, BAT1 and the empty-string session sentinel.
        self.assertNotIn(rust.fact("network", "interface"), ("eth0",))
        self.assertNotIn(rust.fact("power", "device"), ("BAT1",))
        self.assertNotEqual(rust.fact("session", "session_type"), "")

    def test_fallback_document_never_contains_a_v2_fact(self):
        fallback, _ = self.fallback()
        self.assertEqual(fallback.fact("network", "interface"), "eth0")
        self.assertEqual(fallback.fact("power", "status"), "discharging")
        self.assertEqual(fallback.fact("session", "session_type"),
                         "unspecified")
        self.assertEqual(fallback.fact("session", "seat"), "",
                         "v1 emits the empty sentinel, never the v2 seat")
        self.assertEqual(fallback.source, provider.SOURCE_PROVIDER)

    def test_entries_are_immutable_on_both_sources(self):
        for document in (self.read(Adapter(rust_document())),
                         self.fallback()[0]):
            with self.subTest(source=document.source):
                with self.assertRaises(TypeError):
                    document.entry("network")["state"] = "absent"

    def test_every_entry_has_the_same_key_set_on_both_sources(self):
        rust = self.read(Adapter(rust_document()))
        fallback, _ = self.fallback()
        expected = {domain: set(provider.FACT_KEYS[domain])
                    | {"state", "reason", "notes"}
                    for domain in provider.DOMAINS}
        for document in (rust, fallback):
            for domain in provider.DOMAINS:
                with self.subTest(source=document.source, domain=domain):
                    self.assertEqual(set(document.entry(domain)),
                                     expected[domain])


# ---------------------------------------------------------------------------
# 5. The fallback is still the unfixed v1 read.
# ---------------------------------------------------------------------------
def legacy_session_label(session_type):
    """The reported defect's consumer rule: an absent type becomes ``tty``."""
    return session_type or "tty"


def main_cpp_read_bounded(path, limit):
    """The byte-bound rule transcribed from ``main.cpp::readDeviceBounded``.

    Kept in the test only so the shipped rule can be exercised without a Qt
    build. It used to transcribe the pre-read ``st_size`` refusal, and the test
    below asserted that refusal still shipped -- a deliberate defect pin whose
    own docstring said it must be inverted, not deleted, once the reader was
    fixed. The reader is fixed (#1035): the path is opened, ``limit + 1`` bytes
    are read, and the decision is taken on the bytes that came back -- an
    over-limit read is truncation with a usable prefix, so this transcription
    is inverted with it.
    """
    info = os.stat(path)
    if not stat.S_ISREG(info.st_mode):
        return "", "not-regular-file"
    with open(path, "rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        return data[:limit].decode("ascii"), "truncated"
    return data.decode("ascii"), ""


class _DeclaredSize:
    def __init__(self, real, size):
        self._real = real
        self.st_mode = real.st_mode
        self.st_size = size

    def __getattr__(self, name):
        return getattr(self._real, name)


class FallbackDefectsStillReproduce(ProviderCase):
    def test_fallback_no_longer_emits_the_empty_type_sentinel(self):
        # An X11 desktop whose XDG_SESSION_TYPE is not set. The v1 read used to
        # emit the empty-string sentinel that the reported consumer fallback
        # turned into `tty`; trunk's provider now says `unspecified`, which the
        # same consumer rule cannot relabel. The legacy rule is kept here as the
        # thing that would have mislabelled it, and is asserted not to fire.
        document = provider.read_document(
            adapter=Adapter(unavailable("binary-absent")),
            environ={"XDG_CURRENT_DESKTOP": "X-Cinnamon"},
            paths=self.paths)
        self.assertEqual(document.source, provider.SOURCE_PROVIDER)
        session = document.entry("session")
        assert_rows(self, (
            ("session['state']", self.assertEqual, lambda: session['state'], lambda: 'present'),
            ("session['desktop']", self.assertEqual, lambda: session['desktop'], lambda: 'X-Cinnamon'),
            ("session['session_type']", self.assertEqual, lambda: session['session_type'], lambda: 'unspecified'),
            ("legacy_session_label(session['session_type'])", self.assertEqual, lambda: legacy_session_label(session['session_type']), lambda: 'unspecified'),
        ))
        # The v2 document on the same inputs keeps null, which is the fix the
        # fallback deliberately does not have.
        rust = self.read(Adapter(rust_document()))
        self.assertIsNone(rust.fact("session", "session_type"))

    def test_fallback_reports_an_empty_seat_as_the_sentinel_it_is(self):
        # The v1 reading now carries a seat like the v2 one; when the
        # environment supplies none, v1 passes the empty string through and
        # does not repair it, while v2 is bounded-refused instead.
        fallback, _ = self.fallback()
        self.assertIn("seat", fallback.entry("session"))
        self.assertEqual(fallback.fact("session", "seat"), "")

    def test_fallback_still_collapses_a_full_battery_to_unknown(self):
        status = provider.HostStatus(
            network=python_status().network,
            audio=python_status().audio,
            power=provider.DomainReading(
                "power", provider.PowerValue(100, "unknown", "BAT0",
                                             "Full")),
            session=python_status().session,
        )
        fallback, _ = self.fallback("binary-absent", status)
        self.assertEqual(fallback.fact("power", "status"), "unknown")
        self.assertEqual(fallback.fact("power", "detail"), "Full")
        rust = self.read(Adapter(rust_document()))
        self.assertEqual(rust.fact("power", "status"), "full")

    def test_stat_size_bound_no_longer_ships_in_the_compiled_reader(self):
        # The inverted defect pin. It used to assert that ``main.cpp`` refused a
        # file on QFileInfo::size() before opening it, and that a five-byte
        # sysfs value reporting st_size = 4096 was unreadable. Both halves are
        # now asserted the other way: the pre-read refusal is gone from the
        # source, and the same five-byte value reads.
        source = MAIN_CPP.read_text(encoding="utf-8")
        self.assertIn("const QFileInfo info(path);", source)
        self.assertNotIn("if (info.size() > limit)", source)
        self.assertIn("data.size() > limit", source)
        self.assertIn("truncated", source)
        value = os.path.join(self.root, "capacity")
        with open(value, "wb") as handle:
            handle.write(b"100\n")
        real_stat = os.stat
        with mock.patch(
                "os.stat",
                side_effect=lambda path, *a, **k: _DeclaredSize(
                    real_stat(path, *a, **k), 4096)
                if os.fspath(path) == value else real_stat(path, *a, **k)):
            text, reason = main_cpp_read_bounded(value, 16)
        self.assertEqual(reason, "")
        self.assertEqual(text, "100\n")

    def test_the_byte_bound_reports_an_over_limit_value_as_truncation(self):
        # The other half of the inversion: dropping the st_size refusal must not
        # drop the bound itself. A value longer than the cap comes back as the
        # prefix that was read, with truncation on its own reason axis.
        value = os.path.join(self.root, "long-capacity")
        with open(value, "wb") as handle:
            handle.write(b"100\n" + b"0" * 32)
        text, reason = main_cpp_read_bounded(value, 16)
        # The bound returns the 16-byte prefix that was read, not the whole
        # 36-byte file and not an empty refusal.
        self.assertEqual(len(text), 16)
        self.assertTrue(text.startswith("100\n"))
        self.assertEqual(reason, "truncated")

    def test_the_stat_size_guard_is_absent_from_the_python_mirror(self):
        # Documents the boundary honestly: the Python v1 read counts bytes
        # actually read and has no stat-size guard, so defect 1 reproduces in
        # the compiled in-process reader the fallback mirrors, not in this
        # module. Defect 2 above does reproduce here.
        source = PROVIDER_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source)
        attributes = {node.attr for node in ast.walk(tree)
                      if isinstance(node, ast.Attribute)}
        self.assertNotIn("st_size", attributes)
        self.assertIn("while total <= limit:", source)


if __name__ == "__main__":
    unittest.main()
