"""One refresh entry: the installed binary serves the panel, or it degrades.

``refresh()`` is the caller the adapter was missing. These tests hold it to the
four promises it makes:

* the Rust document serves all four domains when the binary resolves through
  the version contract, and the file-by-file path reader serves them when it
  does not, with the refusal named in the result rather than swallowed;
* a refresh launches exactly one document read, whatever the row count -- the
  measured budget over twenty refreshes is one ``--json`` per refresh plus the
  one ``--version`` a cold resolution needs;
* a binary that hangs costs the configured timeout and no more, measured on the
  wall clock, and the next refreshes are not stalled by it;
* a wrong-schema binary is refused by name and then skipped for a bounded
  number of refreshes before one retry.

The stub "binary" below is a real executable (a batch file on Windows, a shell
script elsewhere) that appends every launch to a ledger, so fork counts are
measured process launches rather than counted mocks. The path reader is only
ever pointed at a temporary fixture tree; no test reads ``/proc``, ``/sys``, the
real environment or the VM, and none claims a live host reading.

Run: python -m unittest tests.test_c100_rust_status_refresh -v
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from canopy_features.quick_controls import host_status_provider as provider
from canopy_features.quick_controls import rust_status_adapter as adapter

BIN_NAME = "canopy-status.bat" if os.name == "nt" else "canopy-status"
ROUTE_HEADER = ("Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask"
                "\tMTU\tWindow\tIRTT\n")
ROUTE_CONNECTED = ROUTE_HEADER + (
    "wlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n")
ROUTE_NO_DEFAULT = ROUTE_HEADER + (
    "eth0\t0000A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n")
CARDS_PRESENT = (
    " 0 [PCH              ]: HDA-Intel - HDA Intel PCH\n"
    "                      HDA Intel PCH at 0xf7f10000 irq 32\n")

# The stub answers from files so one executable can be reconfigured without
# rewriting it; only a replaced *file* is a new identity to the adapter. It is
# deliberately interpreter-free: a real install is one executable, and a Python
# shim here would add several hundred milliseconds of startup to every launch
# and distort the very fork measurements these tests take.
STUB_NT = """@echo off
if defined CANOPY_STUB_LEDGER echo %* >> "%CANOPY_STUB_LEDGER%"
if "%1"=="--version" (
  type "%CANOPY_STUB_CONTRACT%"
  exit /b 0
)
if "%CANOPY_STUB_MODE%"=="fail" exit /b 3
type "%CANOPY_STUB_DOCUMENT%"
"""

STUB_POSIX = """#!/bin/sh
if [ -n "$CANOPY_STUB_LEDGER" ]; then
  printf "%s\\n" "$*" >> "$CANOPY_STUB_LEDGER"
fi
if [ "$1" = "--version" ]; then cat "$CANOPY_STUB_CONTRACT"; exit 0; fi
if [ "$CANOPY_STUB_MODE" = "fail" ]; then exit 3; fi
cat "$CANOPY_STUB_DOCUMENT"
"""


def _contract(schema=adapter.SCHEMA, version="0.1.0"):
    return "canopy-status %s\nwire-schema %s\n" % (version, schema)


def _document(connected=True, interface="wlan0", percent=87,
              status="discharging", detail="Discharging", card="PCH",
              session_type="x11", desktop="X-Cinnamon", seat="seat0",
              locked=False, schema=adapter.SCHEMA):
    """A valid v2 document; defaults are the fixture tree's own facts."""
    return {
        "schema": schema,
        "domains": {
            "network": {
                "domain": "network", "state": "present", "reason": "ok",
                "connected": connected, "interface": interface,
                "signal": "route", "notes": [],
            },
            "audio": {
                "domain": "audio", "state": "present", "reason": "ok",
                "card_index": 0, "card_name": card,
                "default_sink": None, "notes": ["no-default-sink"],
            },
            "power": {
                "domain": "power", "state": "present", "reason": "ok",
                "status": status, "detail": detail, "percent": percent,
                "device": "BAT0", "notes": [],
            },
            "session": {
                "domain": "session", "state": "present", "reason": "ok",
                "session_type": session_type, "seat": seat,
                "desktop": desktop, "locked": locked, "notes":
                    ["no-lock-signal"],
            },
        },
    }


def _native_path(path):
    """A path ``cmd.exe`` builtins can open, not the ``C:/...`` Python prints.

    This interpreter reports ``os.name == "nt"`` but ``os.sep == "/"`` (MSYS2
    build), so ``str(Path)`` yields ``C:/Users/...``.  A batch file launches from
    that spelling, but its builtins -- ``type``, ``>>`` -- reject it with "The
    system cannot find the file specified.", which makes ``--version`` exit 0
    with empty stdout.  Every path the stub reads through ``%VAR%`` therefore
    goes through here.  On a stock CPython Windows build the separator is already
    a backslash, so this is the identity.
    """
    text = str(path)
    return text.replace("/", "\\") if os.name == "nt" else text


class _Stub:
    """A real executable that records every launch to a ledger file."""

    def __init__(self, root, comment=""):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.ledger = self.root / "ledger.txt"
        self.contract = self.root / "contract.txt"
        self.document = self.root / "document.json"
        self.path = self.root / BIN_NAME
        if os.name == "nt":
            body = STUB_NT.replace("\n", "\r\n")
            if comment:
                body = body.replace(
                    "@echo off\r\n", "@echo off\r\nrem %s\r\n" % comment, 1)
            self.path.write_text(body, encoding="utf-8", newline="")
        else:
            body = STUB_POSIX
            if comment:
                body = body.replace(
                    "#!/bin/sh\n", "#!/bin/sh\n# %s\n" % comment, 1)
            self.path.write_text(body, encoding="utf-8")
            self.path.chmod(0o755)

    def configure(self, document=None, schema=adapter.SCHEMA,
                  version="0.1.0", mode="ok"):
        self.contract.write_text(_contract(schema, version), encoding="utf-8")
        if document is not None:
            self.document.write_text(json.dumps(document), encoding="utf-8")
        else:
            self.document.write_text("", encoding="utf-8")
        values = {
            "CANOPY_STUB_LEDGER": _native_path(self.ledger),
            "CANOPY_STUB_CONTRACT": _native_path(self.contract),
            "CANOPY_STUB_DOCUMENT": _native_path(self.document),
            "CANOPY_STUB_MODE": mode,
        }
        return mock.patch.dict(os.environ, values, clear=False)

    def launches(self):
        if not self.ledger.exists():
            return []
        return [line.strip() for line in self.ledger.read_text(
            encoding="utf-8").splitlines() if line.strip()]

    def documents(self):
        return [line for line in self.launches() if line == "--json"]

    def versions(self):
        return [line for line in self.launches() if line == "--version"]


class _HangStub:
    """A real executable that never answers -- one process, no children.

    A wrapper that spawned a child would make ``subprocess.run(timeout=...)``
    wait for the grandchild to release the inherited pipe; that is a property
    of a shell wrapper, not of the single installed binary the adapter launches.
    This stub hangs inside the launched process itself, so the measured delay is
    the adapter's timeout and nothing else.
    """

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.ledger = self.root / "ledger.txt"
        self.path = self.root / BIN_NAME
        if os.name == "nt":
            body = ('@echo off\r\necho %%* >> "%s"\r\n:wait\r\ngoto wait\r\n'
                    % _native_path(self.ledger))
            self.path.write_text(body, encoding="utf-8", newline="")
        else:
            body = ('#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\nexec sleep 30\n'
                    % self.ledger)
            self.path.write_text(body, encoding="utf-8")
            self.path.chmod(0o755)

    def configure(self):
        return mock.patch.dict(
            os.environ, {"CANOPY_STUB_LEDGER": _native_path(self.ledger)},
            clear=False)

    def launches(self):
        if not self.ledger.exists():
            return []
        return [line.strip() for line in self.ledger.read_text(
            encoding="utf-8").splitlines() if line.strip()]


class _Tree:
    """A declared fixture tree for the path reader; never a live host."""

    def __init__(self, root):
        self.root = Path(root)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="ascii")
        return str(path)

    def paths(self, route=ROUTE_CONNECTED, capacity="87\n",
              status="Discharging\n", cards=CARDS_PRESENT):
        self.write("sys/power_supply/BAT0/type", "Battery\n")
        self.write("sys/power_supply/BAT0/capacity", capacity)
        self.write("sys/power_supply/BAT0/status", status)
        return provider.HostPaths(
            proc_route=self.write("proc/net/route", route),
            sys_class_net=str(self.root / "sys" / "class" / "net"),
            proc_asound_cards=self.write("proc/asound/cards", cards),
            sys_power_supply=str(self.root / "sys" / "power_supply"),
            default_sink=None,
            lock_signal=None)


SESSION = {"XDG_SESSION_TYPE": "x11", "XDG_CURRENT_DESKTOP": "X-Cinnamon",
           "XDG_SEAT": "seat0"}


class _RefreshCase(unittest.TestCase):
    def setUp(self):
        adapter.clear_resolution_cache()
        adapter.clear_refresh_state()
        self.addCleanup(adapter.clear_resolution_cache)
        self.addCleanup(adapter.clear_refresh_state)
        # A developer machine may export these; resolution must be decided by
        # the test's own argument or lookup, never by the ambient shell.
        environment = mock.patch.dict(
            os.environ, {"CANOPY_STATUS_BIN": ""}, clear=False)
        environment.start()
        self.addCleanup(environment.stop)
        handle = tempfile.TemporaryDirectory(prefix="canopy-refresh-")
        self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)
        self.tree = _Tree(self.root / "tree")
        self.paths = self.tree.paths()
        self.stub = _Stub(self.root / "bin")

    def missing(self):
        return str(self.root / "nowhere" / BIN_NAME)


class SuccessTests(_RefreshCase):
    def test_a_resolved_binary_serves_the_refresh(self):
        with self.stub.configure(_document()):
            result = adapter.refresh(str(self.stub.path), environ=SESSION,
                                     paths=self.paths)
        self.assertEqual(result.source, adapter.RUST_SOURCE)
        self.assertEqual(result.reason, "ok")
        self.assertFalse(result.fell_back)
        self.assertIsInstance(result.document, adapter.RustStatusDocument)
        self.assertEqual(result.binary, str(self.stub.path))
        self.assertEqual(result.version, "0.1.0")
        self.assertIsNone(result.fallback)

    def test_the_document_fills_all_four_rows(self):
        with self.stub.configure(_document()):
            result = adapter.refresh(str(self.stub.path), environ=SESSION,
                                     paths=self.paths)
        self.assertEqual(tuple(result.views), adapter.DOMAINS)
        self.assertEqual(result.view("network")["status"], "connected")
        self.assertEqual(result.view("network")["detail_value"], "wlan0")
        self.assertEqual(result.view("power")["status"], "discharging")
        self.assertEqual(result.view("power")["detail_value"], 87)
        self.assertEqual(result.view("audio")["detail_value"], "PCH")
        self.assertEqual(result.view("session")["detail_value"], "X-Cinnamon")

    def test_a_rust_row_keeps_the_labels_and_denied_controls(self):
        with self.stub.configure(_document()):
            result = adapter.refresh(str(self.stub.path), environ=SESSION,
                                     paths=self.paths)
        view = result.view("network")
        self.assertEqual(view["status_label"], "Connected")
        self.assertTrue(view["observed"])
        self.assertIs(view["control"]["allowed"], False)
        self.assertIs(view["settings"]["allowed"], False)
        self.assertEqual(view["availability"], "UNAVAILABLE")
        self.assertEqual(result.view("power")["status_label"], "On battery")

    def test_the_rust_path_does_not_consult_the_path_tree(self):
        # The fixture tree says "no default route"; the document says connected.
        # A Rust-served refresh must never read those files, so the row shows
        # the document's fact even though the tree disagrees.
        with self.stub.configure(_document()):
            result = adapter.refresh(
                str(self.stub.path), environ=SESSION,
                paths=self.tree.paths(route=ROUTE_NO_DEFAULT))
        self.assertEqual(result.view("network")["status"], "connected")
        self.assertEqual(result.source, adapter.RUST_SOURCE)

    def test_a_failed_document_read_falls_back_with_its_code(self):
        with self.stub.configure(_document(), mode="fail"):
            result = adapter.refresh(str(self.stub.path), environ=SESSION,
                                     paths=self.paths)
        self.assertEqual(result.source, adapter.PATH_SOURCE)
        self.assertEqual(result.reason, adapter.BINARY_FAILED)
        self.assertEqual(result.detail, "exit status 3")
        self.assertIsNone(result.document)
        self.assertIsNotNone(result.fallback)

    def test_an_oversized_document_falls_back_as_output_too_large(self):
        payload = b"{" + b" " * (adapter.MAX_OUTPUT_BYTES + 1)
        with self.stub.configure(_document()):
            result = adapter.refresh(
                str(self.stub.path), environ=SESSION, paths=self.paths,
                runner=lambda argv, timeout: payload)
        self.assertEqual(result.reason, adapter.OUTPUT_TOO_LARGE)
        self.assertEqual(result.source, adapter.PATH_SOURCE)

    def test_a_malformed_document_falls_back_as_bad_json(self):
        with self.stub.configure(_document()):
            result = adapter.refresh(
                str(self.stub.path), environ=SESSION, paths=self.paths,
                runner=lambda argv, timeout: b"{not json")
        self.assertEqual(result.reason, adapter.BAD_JSON)
        self.assertEqual(result.source, adapter.PATH_SOURCE)


class AbsentTests(_RefreshCase):
    def test_an_absent_binary_falls_back_to_the_path_reader(self):
        result = adapter.refresh(self.missing(), environ=SESSION,
                                 paths=self.paths)
        self.assertEqual(result.source, adapter.PATH_SOURCE)
        self.assertEqual(result.reason, adapter.BINARY_ABSENT)
        self.assertTrue(result.fell_back)
        self.assertIsNone(result.document)
        self.assertEqual(type(result.fallback).__name__, "HostStatus")

    def test_the_fallback_reason_and_detail_are_recorded(self):
        result = adapter.refresh(self.missing(), environ=SESSION,
                                 paths=self.paths)
        self.assertEqual(result.reason, adapter.BINARY_ABSENT)
        self.assertIn(str(self.root / "nowhere"), result.detail)
        # Recorded, not swallowed: the rows are still served.
        self.assertEqual(len(result.views), 4)

    def test_the_fallback_rows_come_from_the_declared_paths(self):
        result = adapter.refresh(self.missing(), environ=SESSION,
                                 paths=self.paths)
        self.assertEqual(result.view("network")["status"], "connected")
        self.assertEqual(result.view("network")["detail_value"], "wlan0")
        self.assertEqual(result.view("power")["detail_value"], 87)
        self.assertEqual(result.view("audio")["detail_value"], "PCH")
        self.assertEqual(result.view("session")["status"], "active")

    def test_a_path_only_lookup_reports_absent_without_a_fork(self):
        result = adapter.refresh(which=lambda name: None, environ=SESSION,
                                 paths=self.paths)
        self.assertEqual(result.reason, adapter.BINARY_ABSENT)
        self.assertEqual(result.source, adapter.PATH_SOURCE)


class BackoffTests(_RefreshCase):
    def test_a_wrong_schema_binary_is_refused_by_name(self):
        with self.stub.configure(_document(),
                                 schema="canopy.quick-controls.host-status.v1"):
            result = adapter.refresh(str(self.stub.path), environ=SESSION,
                                     paths=self.paths)
        self.assertEqual(result.source, adapter.PATH_SOURCE)
        self.assertEqual(result.reason, adapter.BINARY_SCHEMA_MISMATCH)
        self.assertEqual(result.backoff_remaining, adapter.BACKOFF_REFRESHES)

    def test_a_wrong_schema_binary_is_not_probed_on_every_refresh(self):
        with self.stub.configure(
                _document(), schema="canopy.quick-controls.host-status.v1"):
            for _ in range(4):
                adapter.refresh(str(self.stub.path), environ=SESSION,
                                paths=self.paths)
            launches = self.stub.launches()
        self.assertEqual(launches, ["--version"])

    def test_the_backoff_is_bounded_and_retries_once(self):
        with self.stub.configure(
                _document(), schema="canopy.quick-controls.host-status.v1"):
            for _ in range(adapter.BACKOFF_REFRESHES + 2):
                adapter.refresh(str(self.stub.path), environ=SESSION,
                                paths=self.paths)
            launches = self.stub.launches()
        # One refusal, a silent window, then exactly one retry -- not one probe
        # per refresh and not a permanent give-up.
        self.assertEqual(launches, ["--version", "--version"])

    def test_the_backoff_reports_the_refreshes_it_will_skip(self):
        with self.stub.configure(
                _document(), schema="canopy.quick-controls.host-status.v1"):
            first = adapter.refresh(str(self.stub.path), environ=SESSION,
                                    paths=self.paths)
            second = adapter.refresh(str(self.stub.path), environ=SESSION,
                                     paths=self.paths)
        self.assertEqual(first.backoff_remaining, adapter.BACKOFF_REFRESHES)
        self.assertEqual(second.backoff_remaining,
                         adapter.BACKOFF_REFRESHES - 1)
        self.assertEqual(second.reason, adapter.BINARY_SCHEMA_MISMATCH)
        self.assertIn("left before retry", second.detail)

    def test_replacing_the_binary_ends_the_backoff_at_once(self):
        with self.stub.configure(
                _document(), schema="canopy.quick-controls.host-status.v1"):
            refused = adapter.refresh(str(self.stub.path), environ=SESSION,
                                      paths=self.paths)
            self.assertEqual(refused.reason, adapter.BINARY_SCHEMA_MISMATCH)
            # An upgrade replaces the file in place: same path, new bytes.
            good = _Stub(self.root / "good", comment="corrected build")
            time.sleep(0.01)
            shutil.copyfile(good.path, self.stub.path)
            with good.configure(_document()):
                result = adapter.refresh(str(self.stub.path), environ=SESSION,
                                         paths=self.paths)
        self.assertEqual(result.source, adapter.RUST_SOURCE)
        self.assertEqual(result.reason, "ok")

    def test_a_refused_document_schema_is_backed_off_too(self):
        payload = json.dumps(_document(
            schema="canopy.quick-controls.host-status.v1")).encode("utf-8")
        calls = []

        def runner(argv, timeout):
            calls.append(argv[1])
            return payload

        with self.stub.configure(_document()):
            first = adapter.refresh(str(self.stub.path), environ=SESSION,
                                    paths=self.paths, runner=runner)
            second = adapter.refresh(str(self.stub.path), environ=SESSION,
                                     paths=self.paths, runner=runner)
        self.assertEqual(first.reason, adapter.WRONG_SCHEMA)
        self.assertEqual(first.backoff_remaining, adapter.BACKOFF_REFRESHES)
        self.assertEqual(second.reason, adapter.WRONG_SCHEMA)
        # The document read happened once: the window is silent.
        self.assertEqual(calls, ["--json"])


class TimeoutTests(_RefreshCase):
    def setUp(self):
        super().setUp()
        self.hang = _HangStub(self.root / "hang")

    def test_a_hanging_binary_times_out_into_the_fallback(self):
        with self.hang.configure():
            started = time.monotonic()
            result = adapter.refresh(str(self.hang.path), timeout=0.3,
                                     environ=SESSION, paths=self.paths)
            elapsed = time.monotonic() - started
        self.assertEqual(result.reason, adapter.BINARY_TIMEOUT)
        self.assertEqual(result.source, adapter.PATH_SOURCE)
        self.assertEqual(len(result.views), 4)
        # Measured, not guessed: the stub never answers and the refresh must
        # have returned on the configured bound rather than on the process'
        # own (30 s) schedule. The upper bound leaves room for killing the
        # process, which is not part of the wait.
        self.assertGreaterEqual(elapsed, 0.25)
        self.assertLess(elapsed, 1.2)

    def test_the_timeout_budget_is_the_one_that_was_measured(self):
        short = _HangStub(self.root / "short")
        long = _HangStub(self.root / "long")
        with short.configure():
            started = time.monotonic()
            adapter.refresh(str(short.path), timeout=0.2, environ=SESSION,
                            paths=self.paths)
            short_elapsed = time.monotonic() - started
        with long.configure():
            started = time.monotonic()
            adapter.refresh(str(long.path), timeout=1.0, environ=SESSION,
                            paths=self.paths)
            long_elapsed = time.monotonic() - started
        # The module's default budget is 3 s. A guessed constant would fail the
        # short bound; the long run proves the configured value is waited out.
        self.assertGreaterEqual(short_elapsed, 0.15)
        self.assertLess(short_elapsed, 1.0)
        self.assertGreaterEqual(long_elapsed, 0.95)
        self.assertLess(long_elapsed, 2.5)
        self.assertLess(short_elapsed, long_elapsed)

    def test_a_timeout_does_not_stall_the_next_refreshes(self):
        with self.hang.configure():
            adapter.refresh(str(self.hang.path), timeout=0.25,
                            environ=SESSION, paths=self.paths)
            launches = len(self.hang.launches())
            started = time.monotonic()
            result = adapter.refresh(str(self.hang.path), timeout=0.25,
                                     environ=SESSION, paths=self.paths)
            elapsed = time.monotonic() - started
        self.assertEqual(result.reason, adapter.BINARY_TIMEOUT)
        self.assertLess(elapsed, 0.2)
        self.assertEqual(len(self.hang.launches()), launches)

    def test_a_hung_document_read_is_named_too(self):
        def runner(argv, timeout):
            raise subprocess.TimeoutExpired(argv, timeout)

        with self.stub.configure(_document()):
            result = adapter.refresh(str(self.stub.path), environ=SESSION,
                                     paths=self.paths, runner=runner)
        self.assertEqual(result.reason, adapter.BINARY_TIMEOUT)
        self.assertEqual(result.source, adapter.PATH_SOURCE)


class ForkBudgetTests(_RefreshCase):
    def test_twenty_refreshes_fork_twenty_documents_plus_one_probe(self):
        with self.stub.configure(_document()):
            for _ in range(20):
                result = adapter.refresh(str(self.stub.path), environ=SESSION,
                                         paths=self.paths)
                self.assertEqual(result.source, adapter.RUST_SOURCE)
            documents = self.stub.documents()
            versions = self.stub.versions()
        self.assertEqual(len(documents), 20)
        self.assertEqual(len(versions), 1)
        self.assertEqual(len(self.stub.launches()), 21)

    def test_a_steady_state_refresh_forks_exactly_once(self):
        with self.stub.configure(_document()):
            adapter.refresh(str(self.stub.path), environ=SESSION,
                            paths=self.paths)
            after_first = len(self.stub.launches())
            adapter.refresh(str(self.stub.path), environ=SESSION,
                            paths=self.paths)
            after_second = len(self.stub.launches())
        self.assertEqual(after_first, 2)
        self.assertEqual(after_second - after_first, 1)

    def test_one_refresh_serves_four_domains_with_one_document(self):
        with self.stub.configure(_document()):
            result = adapter.refresh(str(self.stub.path), environ=SESSION,
                                     paths=self.paths)
            documents = self.stub.documents()
        self.assertEqual(len(result.views), 4)
        self.assertEqual(len(documents), 1)


class DisagreementTests(_RefreshCase):
    def test_the_sources_disagree_and_each_result_names_its_source(self):
        with self.stub.configure(_document(connected=True, interface="wlan0")):
            rust = adapter.refresh(str(self.stub.path), environ=SESSION,
                                   paths=self.paths)
        fallback = adapter.refresh(
            self.missing(), environ=SESSION,
            paths=self.tree.paths(route=ROUTE_NO_DEFAULT))
        self.assertEqual(rust.view("network")["status"], "connected")
        self.assertEqual(rust.view("network")["detail_value"], "wlan0")
        self.assertEqual(fallback.view("network")["status"], "disconnected")
        self.assertIsNone(fallback.view("network")["detail_value"])
        # The disagreement is attributable: the two results carry the source
        # that served them and, for the fallback, the reason it did.
        self.assertEqual(rust.source, adapter.RUST_SOURCE)
        self.assertEqual(fallback.source, adapter.PATH_SOURCE)
        self.assertEqual(rust.reason, "ok")
        self.assertEqual(fallback.reason, adapter.BINARY_ABSENT)
        # A row never blends: each result keeps one source across all four.
        for result in (rust, fallback):
            sources = {result.view(d)["source"] for d in adapter.DOMAINS}
            self.assertEqual(len(sources), 1)

    def test_the_sources_agree_when_they_see_the_same_facts(self):
        with self.stub.configure(_document()):
            rust = adapter.refresh(str(self.stub.path), environ=SESSION,
                                   paths=self.paths)
        fallback = adapter.refresh(self.missing(), environ=SESSION,
                                   paths=self.paths)
        for domain in adapter.DOMAINS:
            first = rust.view(domain)
            second = fallback.view(domain)
            self.assertEqual(first["status"], second["status"])
            self.assertEqual(first["status_label"], second["status_label"])
            self.assertEqual(first["detail_kind"], second["detail_kind"])
            self.assertEqual(first["detail_value"], second["detail_value"])
            self.assertEqual(first["observed"], second["observed"])

    def test_one_refresh_never_mixes_sources(self):
        with self.stub.configure(_document()):
            result = adapter.refresh(str(self.stub.path), environ=SESSION,
                                     paths=self.paths)
        self.assertEqual(result.source, adapter.RUST_SOURCE)
        self.assertEqual({result.view(d)["source"] for d in adapter.DOMAINS},
                         {"host-status"})
        self.assertTrue(all(result.view(d)["observed"]
                            for d in adapter.DOMAINS))


if __name__ == "__main__":
    unittest.main()
