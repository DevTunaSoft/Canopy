"""Prove the join between the installed ``canopy-status`` and the adapter.

The adapter's resolution order (``binary=`` argument, ``CANOPY_STATUS_BIN``,
``PATH``) was written before an install path existed, and the installer
(``tools/qa/rust_status_install.sh``) was tested without a caller that resolves
it again. These tests hold both halves together:

* each source is consulted in the documented order and a candidate is accepted
  only when ``--version`` returns the two-line contract for
  ``canopy.quick-controls.host-status.v2``; a wrong binary is refused by a
  named code and never silently replaced by a later source;
* after a real install into a temporary prefix the binary is found through
  ``PATH`` alone, with ``CANOPY_STATUS_BIN`` unset (the install is skipped with
  a named reason on a host without bash or a Rust toolchain);
* removing that install returns the same refusal it gave before installing, so
  the fallback was not degraded;
* resolution is cached, so a refresh forks ``--version`` once rather than once
  per row, and the cache is invalidated when the path or the file changes.

No test writes under ``/usr/local``, touches the VM, reads ``/sys``/``/proc``
directly or claims a live host reading.

Run: python -m unittest tests.test_c100_rust_status_resolution -v
"""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from canopy_features.quick_controls import rust_status_adapter as adapter

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "qa" / "rust_status_install.sh"
CRATE = ROOT / "rust" / "canopy-status"
BASH = shutil.which("bash")
BIN_NAME = "canopy-status.exe" if os.name == "nt" else "canopy-status"
MANIFEST_REL = Path("lib") / "canopy-status" / "install-manifest"


def _cargo():
    exe = "cargo.exe" if os.name == "nt" else "cargo"
    found = shutil.which("cargo")
    if found:
        return found
    fallback = Path.home() / ".cargo" / "bin" / exe
    if fallback.is_file():
        return str(fallback)
    return None


CARGO = _cargo()


def _bash_path(path):
    """Return a path the MSYS/Cygwin bash under test can use."""
    if os.name != "nt" or BASH is None:
        return str(path)
    converted = run_required(
        [BASH, "-c", 'cygpath -u "$1"', "_", str(path)], 30,
        label="bash -c cygpath -u")
    if converted.returncode == 0 and converted.stdout.strip():
        return converted.stdout.strip()
    return str(path)


def _contract(schema=adapter.SCHEMA, version="0.1.0",
              package="canopy-status"):
    return ("%s %s\nwire-schema %s\n" % (package, version, schema)).encode()


class _Probe:
    """A ``--version`` stand-in that records every launch it was asked for.

    With no payload it answers with the candidate's own bytes, which is
    exactly what the stub files would print if they were executed, so the
    contract is decided by the file rather than by the test's expectation.
    """

    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error
        self.calls = []

    def __call__(self, binary):
        self.calls.append(str(binary))
        if self.error is not None:
            raise self.error
        if self.payload is not None:
            return self.payload
        return Path(binary).read_bytes()


def _same(first, second):
    return Path(first).resolve() == Path(second).resolve()


def _write_stub(directory, version="0.1.0", schema=adapter.SCHEMA,
                name=BIN_NAME, body=None):
    path = Path(directory) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if body is None:
        path.write_bytes(_contract(schema, version))
    else:
        path.write_bytes(body)
    path.chmod(0o755)
    return path


class ResolutionCase(unittest.TestCase):
    def setUp(self):
        adapter.clear_resolution_cache()
        self.addCleanup(adapter.clear_resolution_cache)
        self._tmp = tempfile.TemporaryDirectory(prefix="canopy-resolve-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.arguments = self.base / "arguments"
        self.environment = self.base / "environment"
        self.on_path = self.base / "bin"
        self.on_path.mkdir()

    def environment_for(self, **extra):
        values = {"PATH": str(self.on_path)}
        values.update(extra)
        return mock.patch.dict(os.environ, values, clear=True)


class ResolutionOrderTests(ResolutionCase):
    """The three sources, in the order the README documents."""

    def test_argument_wins_over_environment_and_path(self):
        argument = _write_stub(self.arguments)
        environment = _write_stub(self.environment)
        _write_stub(self.on_path)
        probe = _Probe()
        with self.environment_for(CANOPY_STATUS_BIN=str(environment)):
            resolved = adapter.resolve_binary(str(argument), probe=probe)
        self.assertEqual(resolved.binary, str(argument))
        self.assertEqual(resolved.source, "argument")
        self.assertIsNone(resolved.reason)
        self.assertEqual(len(probe.calls), 1)
        self.assertTrue(_same(probe.calls[0], argument))

    def test_environment_wins_over_path(self):
        environment = _write_stub(self.environment)
        _write_stub(self.on_path)
        probe = _Probe()
        with self.environment_for(CANOPY_STATUS_BIN=str(environment)):
            resolved = adapter.resolve_binary(probe=probe)
        self.assertEqual(resolved.binary, str(environment))
        self.assertEqual(resolved.source, "environment")
        self.assertEqual(len(probe.calls), 1)
        self.assertTrue(_same(probe.calls[0], environment))

    def test_path_is_used_when_no_argument_or_environment_is_given(self):
        installed = _write_stub(self.on_path)
        probe = _Probe()
        with self.environment_for():
            resolved = adapter.resolve_binary(probe=probe)
        self.assertEqual(Path(resolved.binary).resolve(),
                         installed.resolve())
        self.assertEqual(resolved.source, "path")
        self.assertEqual(len(probe.calls), 1)
        self.assertTrue(_same(probe.calls[0], installed))

    def test_the_order_is_the_documented_one(self):
        self.assertEqual(adapter.RESOLUTION_ORDER,
                         ("argument", "environment", "path"))

    def test_a_refused_argument_is_not_replaced_by_the_environment(self):
        argument = _write_stub(self.arguments, schema="canopy.other.v9")
        good = _write_stub(self.environment)
        probe = _Probe()
        with self.environment_for(CANOPY_STATUS_BIN=str(good)):
            resolved = adapter.resolve_binary(str(argument), probe=probe)
        self.assertIsNone(resolved.binary)
        self.assertEqual(resolved.source, "argument")
        self.assertEqual(resolved.reason, adapter.BINARY_SCHEMA_MISMATCH)
        self.assertEqual(len(probe.calls), 1)
        self.assertTrue(_same(probe.calls[0], argument))


class VersionContractTests(ResolutionCase):
    """Only the exact two-line contract for this module's schema is accepted."""

    def test_an_accepted_binary_reports_the_version_it_printed(self):
        stub = _write_stub(self.arguments, version="1.4.2")
        resolved = adapter.resolve_binary(str(stub), probe=_Probe())
        self.assertEqual(resolved.binary, str(stub))
        self.assertEqual(resolved.version, "1.4.2")
        self.assertIsNone(resolved.reason)

    def test_a_wrong_schema_is_refused_by_name(self):
        stub = _write_stub(self.arguments,
                           schema="canopy.quick-controls.host-status.v1")
        resolved = adapter.resolve_binary(str(stub), probe=_Probe())
        self.assertIsNone(resolved.binary)
        self.assertEqual(resolved.reason, adapter.BINARY_SCHEMA_MISMATCH)

    def test_a_wrong_schema_on_path_is_refused_not_skipped(self):
        bad = _write_stub(self.on_path,
                          schema="canopy.quick-controls.host-status.v1")
        probe = _Probe()
        with self.environment_for():
            resolved = adapter.resolve_binary(probe=probe)
        self.assertIsNone(resolved.binary)
        self.assertEqual(resolved.source, "path")
        self.assertEqual(resolved.reason, adapter.BINARY_SCHEMA_MISMATCH)
        # Exactly one candidate was considered: the wrong binary was refused,
        # not walked past in search of a better one.
        self.assertEqual(len(probe.calls), 1)
        self.assertTrue(_same(probe.calls[0], bad))

    def test_a_one_line_version_answer_is_unparseable(self):
        stub = _write_stub(self.arguments)
        probe = _Probe(b"canopy-status 0.1.0\n")
        resolved = adapter.resolve_binary(str(stub), probe=probe)
        self.assertIsNone(resolved.binary)
        self.assertEqual(resolved.reason, adapter.BINARY_VERSION_UNPARSEABLE)

    def test_extra_lines_after_the_contract_are_refused(self):
        stub = _write_stub(self.arguments)
        probe = _Probe(_contract() + b"built locally\n")
        resolved = adapter.resolve_binary(str(stub), probe=probe)
        self.assertIsNone(resolved.binary)
        self.assertEqual(resolved.reason, adapter.BINARY_VERSION_UNPARSEABLE)

    def test_another_package_name_is_unparseable(self):
        stub = _write_stub(self.arguments)
        probe = _Probe(_contract(package="canopy-status-daemon"))
        resolved = adapter.resolve_binary(str(stub), probe=probe)
        self.assertIsNone(resolved.binary)
        self.assertEqual(resolved.reason, adapter.BINARY_VERSION_UNPARSEABLE)

    def test_a_non_zero_version_exit_is_named_failed(self):
        stub = _write_stub(self.arguments)
        failed = adapter._BinaryProblem(adapter.BINARY_VERSION_FAILED,
                                        "exit status 3")
        resolved = adapter.resolve_binary(str(stub), probe=_Probe(error=failed))
        self.assertIsNone(resolved.binary)
        self.assertEqual(resolved.reason, adapter.BINARY_VERSION_FAILED)

    def test_a_binary_that_cannot_be_launched_is_named_unlaunchable(self):
        stub = _write_stub(self.arguments)
        probe = _Probe(error=OSError("exec format error"))
        resolved = adapter.resolve_binary(str(stub), probe=probe)
        self.assertIsNone(resolved.binary)
        self.assertEqual(resolved.reason, adapter.BINARY_UNLAUNCHABLE)

    def test_a_missing_argument_binary_is_refused_as_absent(self):
        resolved = adapter.resolve_binary(
            str(self.base / "missing" / BIN_NAME), probe=_Probe())
        self.assertIsNone(resolved.binary)
        self.assertEqual(resolved.source, "argument")
        self.assertEqual(resolved.reason, adapter.BINARY_ABSENT)

    def test_nothing_anywhere_is_refused_as_absent(self):
        empty = self.base / "empty-path"
        empty.mkdir()
        probe = _Probe()
        with mock.patch.dict(os.environ, {"PATH": str(empty)}, clear=True):
            resolved = adapter.resolve_binary(probe=probe)
        self.assertIsNone(resolved.binary)
        self.assertEqual(resolved.source, "path")
        self.assertEqual(resolved.reason, adapter.BINARY_ABSENT)
        self.assertEqual(probe.calls, [])

    def test_a_binary_without_the_executable_bit_is_refused(self):
        if os.name == "nt":
            self.skipTest("windows-os-access-x-ok-is-true-for-any-file")
        stub = _write_stub(self.arguments)
        stub.chmod(0o644)
        resolved = adapter.resolve_binary(str(stub), probe=_Probe())
        self.assertIsNone(resolved.binary)
        self.assertEqual(resolved.reason, adapter.BINARY_NOT_EXECUTABLE)

    def test_the_real_probe_rejects_a_non_canopy_executable(self):
        # No injection: the default ``--version`` launch runs a real binary
        # that is executable but does not speak this contract.
        resolved = adapter.resolve_binary(sys.executable)
        self.assertIsNone(resolved.binary)
        self.assertEqual(resolved.reason, adapter.BINARY_VERSION_UNPARSEABLE)


class CacheTests(ResolutionCase):
    """Resolution is cached per decision and invalidated when it goes stale."""

    def test_a_cache_hit_does_not_run_version_again(self):
        _write_stub(self.on_path)
        probe = _Probe()
        with self.environment_for():
            first = adapter.resolve_binary(probe=probe)
            second = adapter.resolve_binary(probe=probe)
        self.assertEqual(len(probe.calls), 1)
        self.assertEqual(first, second)
        self.assertEqual(adapter.resolution_cache_stats()["hits"], 1)
        self.assertEqual(adapter.resolution_cache_stats()["misses"], 1)

    def test_a_path_change_invalidates_the_cache(self):
        first_bin = self.base / "first"
        second_bin = self.base / "second"
        first = _write_stub(first_bin)
        second = _write_stub(second_bin, version="0.2.0")
        probe = _Probe()
        with mock.patch.dict(os.environ, {"PATH": str(first_bin)},
                             clear=True):
            resolved_first = adapter.resolve_binary(probe=probe)
        with mock.patch.dict(os.environ, {"PATH": str(second_bin)},
                             clear=True):
            resolved_second = adapter.resolve_binary(probe=probe)
        self.assertEqual(Path(resolved_first.binary).resolve(),
                         first.resolve())
        self.assertEqual(Path(resolved_second.binary).resolve(),
                         second.resolve())
        self.assertEqual(resolved_second.version, "0.2.0")
        self.assertEqual(len(probe.calls), 2)

    def test_replacing_the_binary_invalidates_the_cache(self):
        _write_stub(self.on_path, version="0.1.0")
        probe = _Probe()
        with self.environment_for():
            first = adapter.resolve_binary(probe=probe)
        _write_stub(self.on_path, version="0.9.9")
        with self.environment_for():
            second = adapter.resolve_binary(probe=probe)
        self.assertEqual(first.version, "0.1.0")
        self.assertEqual(second.version, "0.9.9")
        self.assertEqual(len(probe.calls), 2)

    def test_clearing_the_cache_forgets_the_counters(self):
        _write_stub(self.on_path)
        probe = _Probe()
        with self.environment_for():
            adapter.resolve_binary(probe=probe)
            adapter.resolve_binary(probe=probe)
        self.assertEqual(adapter.resolution_cache_stats()["hits"], 1)
        adapter.clear_resolution_cache()
        stats = adapter.resolution_cache_stats()
        self.assertEqual(stats, {"hits": 0, "misses": 0, "entries": 0})


@unittest.skipUnless(BASH, "bash-is-not-available")
@unittest.skipUnless(CARGO, "cargo-is-not-available-no-rust-toolchain")
class InstalledBinaryTests(unittest.TestCase):
    """The real installer, a temporary prefix, and resolution afterwards."""

    def setUp(self):
        adapter.clear_resolution_cache()
        self.addCleanup(adapter.clear_resolution_cache)
        self._tmp = tempfile.TemporaryDirectory(prefix="canopy-join-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "prefix"
        self.target = self.prefix / "bin" / BIN_NAME
        self.manifest = self.prefix / MANIFEST_REL
        self.empty_path = self.base / "empty-path"
        self.empty_path.mkdir()

    def install(self):
        environment = dict(os.environ)
        environment.pop("CANOPY_STATUS_BIN", None)
        # The script builds with cargo when --from is omitted; pass the
        # toolchain directory explicitly instead of assuming it is on PATH.
        environment["PATH"] = (str(Path(CARGO).parent) + os.pathsep
                               + environment.get("PATH", ""))
        result = run_required(
            [BASH, str(SCRIPT), "--prefix", _bash_path(self.prefix)],
            900, cwd=str(ROOT), env=environment,
            label="bash install.sh --prefix (cargo build)")
        self.assertEqual(result.returncode, 0,
                         result.stdout + result.stderr)
        return result

    def path_only(self):
        return mock.patch.dict(
            os.environ, {"PATH": str(self.prefix / "bin")}, clear=True)

    def read_manifest(self):
        text = self.manifest.read_text(encoding="utf-8")
        return dict(
            line.split("=", 1) for line in text.splitlines() if "=" in line)

    def uninstall(self):
        # There is no uninstall verb in #1026; removal is the documented
        # inverse: delete the binary the manifest owns and the manifest.
        self.target.unlink()
        self.manifest.unlink()
        shutil.rmtree(self.prefix)

    def test_install_then_the_binary_is_found_through_path_alone(self):
        self.install()
        with self.path_only():
            self.assertNotIn("CANOPY_STATUS_BIN", os.environ)
            resolved = adapter.resolve_binary()
        self.assertIsNotNone(resolved.binary)
        self.assertEqual(resolved.source, "path")
        self.assertIsNone(resolved.reason)
        self.assertEqual(Path(resolved.binary).resolve(),
                         self.target.resolve())
        self.assertEqual(resolved.version,
                         self.read_manifest()["version"])

    def test_the_installed_binary_satisfies_the_adapter_document_read(self):
        self.install()
        with self.path_only():
            result = adapter.load_status()
        self.assertIsInstance(result, adapter.RustStatusDocument)
        self.assertEqual(result.schema, adapter.SCHEMA)

    def test_uninstall_returns_the_reason_it_gave_before_installing(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.empty_path)},
                             clear=True):
            before = adapter.resolve_binary()
        self.assertEqual(before.reason, adapter.BINARY_ABSENT)
        self.install()
        with self.path_only():
            found = adapter.resolve_binary()
        self.assertIsNotNone(found.binary)
        self.uninstall()
        with mock.patch.dict(os.environ, {"PATH": str(self.empty_path)},
                             clear=True):
            after = adapter.resolve_binary()
        self.assertIsNone(after.binary)
        self.assertEqual(after.reason, before.reason)
        self.assertEqual(after.reason, adapter.BINARY_ABSENT)

    def test_the_manifest_names_the_binary_resolution_accepts(self):
        self.install()
        recorded = self.read_manifest()
        with self.path_only():
            resolved = adapter.resolve_binary()
        # Windows' PATH lookup may echo the extension in its upper-case
        # PATHEXT spelling; the file is the same one the manifest names.
        self.assertEqual(Path(recorded["target"]).name.lower(),
                         Path(resolved.binary).name.lower())
        self.assertEqual(recorded["wire-schema"], adapter.SCHEMA)
        self.assertEqual(recorded["version"], resolved.version)


if __name__ == "__main__":
    unittest.main()
