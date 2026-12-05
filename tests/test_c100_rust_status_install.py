"""Contract tests for installing ``canopy-status`` and locating it again.

Three things are pinned here, and they are deliberately tested against the
real artefacts rather than restated copies:

* the two-line ``--version`` contract (built from ``rust/canopy-status`` when
  cargo is available; the install script refuses any other shape);
* ``tools/qa/rust_status_install.sh``: documented prefix, ownership manifest,
  refusal to overwrite a foreign binary, idempotence, and the PATH statement;
* the README's install path, resolution order and absent-binary cost, checked
  against the installer, ``Cargo.toml`` and ``rust_status_adapter`` itself.

The installer tests use a shell stub, never a live host read, and always a
temporary prefix: nothing under ``/usr/local`` is touched. No VM, network or
``/sys``/``/proc`` access.

Run: python -m unittest tests.test_c100_rust_status_install -v
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

from canopy_features.quick_controls import rust_status_adapter as adapter

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
CRATE = ROOT / "rust" / "canopy-status"
CARGO_TOML = CRATE / "Cargo.toml"
README = CRATE / "README.md"
SCRIPT = ROOT / "tools" / "qa" / "rust_status_install.sh"
ADAPTER = ROOT / "canopy_features" / "quick_controls" / "rust_status_adapter.py"

BASH = shutil.which("bash")
MANIFEST_REL = Path("lib") / "canopy-status" / "install-manifest"
BIN_NAME = "canopy-status.exe" if os.name == "nt" else "canopy-status"

STUB = """#!/bin/sh
if [ "$1" = "--version" ]; then
    printf 'canopy-status 0.1.0\\nwire-schema canopy.quick-controls.host-status.v2\\n'
    exit 0
fi
printf '{"schema":"canopy.quick-controls.host-status.v2","domains":{}}\\n'
"""

WIRE = (
    b'{"schema":"canopy.quick-controls.host-status.v2","domains":{'
    b'"network":{"domain":"network","state":"absent","reason":"file-absent",'
    b'"connected":null,"interface":null,"signal":null,"notes":[]},'
    b'"audio":{"domain":"audio","state":"absent","reason":"no-audio-cards",'
    b'"card_index":null,"card_name":null,"default_sink":null,"notes":[]},'
    b'"power":{"domain":"power","state":"absent","reason":"no-battery",'
    b'"status":null,"detail":null,"percent":null,"device":null,"notes":[]},'
    b'"session":{"domain":"session","state":"absent","reason":"session-unset",'
    b'"session_type":null,"seat":null,"desktop":null,"locked":null,"notes":[]}}}'
)


def _bash_path(path):
    """Return a path the script under test can use from bash.

    On Windows the interpreter is Cygwin/MSYS, so a native path is converted;
    on POSIX the path is already what bash expects.
    """
    path = str(path)
    if os.name != "nt" or BASH is None:
        return path
    converted = run_required(
        [BASH, "-c", 'cygpath -u "$1"', "_", path], 30,
        label="bash -c cygpath -u")
    if converted.returncode == 0 and converted.stdout.strip():
        return converted.stdout.strip()
    return path


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _toml():
    return tomllib.loads(CARGO_TOML.read_text(encoding="utf-8"))


def _readme():
    return README.read_text(encoding="utf-8")


def _cargo():
    exe = "cargo.exe" if os.name == "nt" else "cargo"
    candidate = shutil.which("cargo")
    if candidate:
        return candidate
    fallback = Path.home() / ".cargo" / "bin" / exe
    if fallback.is_file():
        return str(fallback)
    return None


class VersionContractTests(unittest.TestCase):
    """The binary, not a restatement of the binary, defines ``--version``."""

    @classmethod
    def setUpClass(cls):
        cargo = _cargo()
        if cargo is None:
            raise unittest.SkipTest("cargo is not available")
        built = run_required(
            [cargo, "build", "--quiet", "--manifest-path", str(CARGO_TOML)],
            600, cwd=str(CRATE), label="cargo build canopy-status")
        if built.returncode != 0:
            raise AssertionError(
                "cargo build failed:\n" + built.stdout + built.stderr)
        binary = CRATE / "target" / "debug" / (
            "canopy-status.exe" if os.name == "nt" else "canopy-status")
        if not binary.is_file():
            raise AssertionError("cargo did not produce " + str(binary))
        cls.binary = binary

    def run_binary(self, *args):
        # bounds: leaf canopy-status - the Rust CLI in rust/canopy-status reads the state file and
        # prints; its own crate has no Command::new, so it cannot spawn.
        return subprocess.run(
            [str(self.binary), *args], capture_output=True, text=True,
            timeout=60)

    def test_version_prints_exactly_two_key_value_lines(self):
        result = self.run_binary("--version")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.split("\n")[2:], [""],
                         "stdout must end after the second line")
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 2, result.stdout)
        name, version = lines[0].split(" ", 1)
        self.assertEqual(name, "canopy-status")
        self.assertTrue(version, "crate version is empty")
        key, schema = lines[1].split(" ", 1)
        self.assertEqual(key, "wire-schema")
        self.assertTrue(schema, "wire schema is empty")

    def test_version_reports_the_cargo_package_version(self):
        version = _toml()["package"]["version"]
        result = self.run_binary("--version")
        self.assertEqual(result.stdout.splitlines()[0],
                         "canopy-status " + version)

    def test_version_reports_the_wire_contract_the_adapter_parses(self):
        result = self.run_binary("--version")
        self.assertEqual(result.stdout.splitlines()[1],
                         "wire-schema " + adapter.SCHEMA)

    def test_short_and_long_version_flags_are_identical(self):
        short = self.run_binary("-V")
        long = self.run_binary("--version")
        self.assertEqual(short.returncode, 0)
        self.assertEqual(short.stdout, long.stdout)

    def test_version_writes_nothing_to_stderr(self):
        result = self.run_binary("--version")
        self.assertEqual(result.stderr, "")

    def test_version_does_not_emit_a_status_document(self):
        result = self.run_binary("--version")
        self.assertNotIn("domains", result.stdout)
        self.assertNotIn("schema\"", result.stdout)

    def test_the_installed_copy_keeps_the_version_contract(self):
        if BASH is None:
            self.skipTest("bash is not available")
        with tempfile.TemporaryDirectory(prefix="canopy-installed-") as tmp:
            prefix = Path(tmp) / "prefix"
            installed = prefix / "bin" / BIN_NAME
            install = run_required(
                [BASH, str(SCRIPT), "--prefix", _bash_path(prefix),
                "--from", _bash_path(self.binary)],
                180, cwd=str(ROOT), label="bash install.sh --prefix")
            self.assertEqual(install.returncode, 0,
                             install.stdout + install.stderr)
            self.assertTrue(installed.is_file())

            # bounds: leaf canopy-status - the Rust CLI in rust/canopy-status reads the state file and
            # prints; its own crate has no Command::new, so it cannot spawn.
            result = subprocess.run(
                [str(installed), "--version"], capture_output=True,
                text=True, timeout=60)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout,
                             "canopy-status " + _toml()["package"]["version"]
                             + "\nwire-schema " + adapter.SCHEMA + "\n")


class InstallerCase(unittest.TestCase):
    """A temporary prefix and a stub binary; the install script is real."""

    @classmethod
    def setUpClass(cls):
        if BASH is None:
            raise unittest.SkipTest("bash is not available")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="canopy-install-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.prefix = self.base / "prefix"
        self.prefix_arg = _bash_path(self.prefix)
        self.source = self.base / "canopy-status-source"
        self.write_stub(self.source)
        self.target = self.prefix / "bin" / BIN_NAME
        self.manifest = self.prefix / MANIFEST_REL

    def write_stub(self, path, version="0.1.0", schema=adapter.SCHEMA,
                   extra=""):
        path.write_text(
            "#!/bin/sh\n%sprintf 'canopy-status %s\\nwire-schema %s\\n'\n"
            % (extra, version, schema), encoding="utf-8")
        path.chmod(0o755)

    def run_install(self, *extra, env=None):
        command = [BASH, str(SCRIPT), "--prefix", self.prefix_arg,
                   "--from", _bash_path(self.source), *extra]
        environment = dict(os.environ)
        environment.pop("CANOPY_STATUS_BIN", None)
        environment.update(env or {})
        return run_required(
            command, 180, cwd=str(ROOT), env=environment,
            label="bash install.sh " + " ".join(str(a) for a in extra))

    def output(self, result):
        return result.stdout + result.stderr

    def read_manifest(self):
        text = self.manifest.read_text(encoding="utf-8")
        return dict(
            line.split("=", 1) for line in text.splitlines() if "=" in line)


class InstalledPathTests(InstallerCase):
    def test_install_places_the_binary_at_the_documented_prefix_path(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, self.output(result))
        self.assertTrue(self.target.is_file())
        self.assertEqual(self.target.stat().st_mode & 0o111, 0o111)

    def test_install_writes_an_ownership_manifest_next_to_the_prefix(self):
        self.assertEqual(self.run_install().returncode, 0)
        manifest = self.read_manifest()
        self.assertEqual(manifest["format"], "1")
        self.assertEqual(manifest["package"], "canopy-status")
        self.assertEqual(manifest["version"], "0.1.0")
        self.assertEqual(manifest["wire-schema"], adapter.SCHEMA)
        self.assertEqual(manifest["target"], self.prefix_arg + "/bin/" + BIN_NAME)
        self.assertEqual(manifest["sha256"], _digest(self.target))

    def test_second_install_with_the_same_binary_is_unchanged(self):
        first = self.run_install()
        self.assertEqual(first.returncode, 0, self.output(first))
        target_before = (self.target.read_bytes(), self.target.stat().st_mtime_ns)
        manifest_before = self.manifest.read_bytes()

        second = self.run_install()
        self.assertEqual(second.returncode, 0, self.output(second))
        self.assertIn("unchanged:", second.stdout)
        self.assertEqual(
            (self.target.read_bytes(), self.target.stat().st_mtime_ns),
            target_before)
        self.assertEqual(self.manifest.read_bytes(), manifest_before)

    def test_install_reports_what_it_did_and_where(self):
        result = self.run_install()
        text = self.output(result)
        for expected in (
                "installed:", "version: 0.1.0", "wire-schema: " + adapter.SCHEMA,
                "prefix: " + self.prefix_arg,
                "target: " + self.prefix_arg + "/bin/" + BIN_NAME,
                "manifest: " + self.prefix_arg + "/" + MANIFEST_REL.as_posix(),
                "sha256: " + _digest(self.target)):
            self.assertIn(expected, text)

    def test_custom_prefix_is_honoured_not_the_default(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, self.output(result))
        self.assertTrue(str(self.target).startswith(str(self.prefix)))
        self.assertNotEqual(self.prefix, Path("/usr/local"))


class ForeignBinaryTests(InstallerCase):
    def test_refuses_to_overwrite_a_binary_without_a_manifest(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_text("#!/bin/sh\necho foreign\n", encoding="utf-8")
        original = self.target.read_bytes()

        result = self.run_install()

        self.assertEqual(result.returncode, 3, self.output(result))
        self.assertIn("refusing to overwrite", self.output(result))
        self.assertEqual(self.target.read_bytes(), original)
        self.assertFalse(self.manifest.exists())

    def test_refuses_when_the_manifest_does_not_own_the_target(self):
        self.assertEqual(self.run_install().returncode, 0)
        self.target.write_text("#!/bin/sh\necho impostor\n", encoding="utf-8")
        original = self.target.read_bytes()

        result = self.run_install()

        self.assertEqual(result.returncode, 3, self.output(result))
        self.assertIn("sha256 no longer matches", self.output(result))
        self.assertEqual(self.target.read_bytes(), original)

    def test_refuses_a_manifest_that_belongs_to_another_package(self):
        self.assertEqual(self.run_install().returncode, 0)
        self.manifest.write_text(
            self.manifest.read_text(encoding="utf-8").replace(
                "package=canopy-status", "package=other-tool"),
            encoding="utf-8")

        result = self.run_install()

        self.assertEqual(result.returncode, 3, self.output(result))
        self.assertIn("another package", self.output(result))

    def test_refuses_a_symlink_at_the_target(self):
        self.prefix.joinpath("bin").mkdir(parents=True)
        elsewhere = self.base / "elsewhere"
        self.write_stub(elsewhere)
        try:
            self.target.symlink_to(elsewhere)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available on this host")

        result = self.run_install()

        self.assertEqual(result.returncode, 3, self.output(result))
        self.assertIn("symlink", self.output(result))


class ManagedUpgradeTests(InstallerCase):
    def test_reinstall_replaces_a_binary_the_manifest_owns(self):
        first = self.run_install()
        self.assertEqual(first.returncode, 0, self.output(first))
        old_digest = self.read_manifest()["sha256"]

        self.write_stub(self.source, extra="# rebuilt\n")
        second = self.run_install()

        self.assertEqual(second.returncode, 0, self.output(second))
        self.assertIn("replaced the binary this manifest owns",
                      self.output(second))
        new_digest = self.read_manifest()["sha256"]
        self.assertNotEqual(new_digest, old_digest)
        self.assertEqual(new_digest, _digest(self.target))

    def test_reinstall_repairs_a_missing_managed_binary(self):
        self.assertEqual(self.run_install().returncode, 0)
        self.target.unlink()

        result = self.run_install()

        self.assertEqual(result.returncode, 0, self.output(result))
        self.assertIn("binary was missing", self.output(result))
        self.assertTrue(self.target.is_file())

    def test_refuses_a_source_that_does_not_speak_the_version_contract(self):
        self.source.write_text(
            "#!/bin/sh\nprintf 'canopy-status 0.1.0 (schema x)\\n'\n",
            encoding="utf-8")
        self.source.chmod(0o755)

        result = self.run_install()

        self.assertEqual(result.returncode, 4, self.output(result))
        self.assertIn("version contract", self.output(result))
        self.assertFalse(self.target.exists())


class PathStatementTests(InstallerCase):
    def test_reports_that_it_did_not_modify_path(self):
        result = self.run_install()
        text = self.output(result)
        self.assertIn("did not modify PATH", text)
        self.assertIn("export PATH=", text)
        self.assertIn(self.prefix_arg + "/bin", text)

    def test_says_when_the_prefix_bin_is_already_on_path(self):
        bin_dir = self.prefix_arg + "/bin"
        result = self.run_install(
            env={"PATH": bin_dir + ":" + os.environ.get("PATH", "")})
        self.assertEqual(result.returncode, 0, self.output(result))
        self.assertIn("already on PATH", self.output(result))
        self.assertIn("did not modify PATH", self.output(result))

    def test_the_script_never_names_a_shell_profile_to_edit(self):
        source = SCRIPT.read_text(encoding="utf-8")
        for forbidden in (".bashrc", ".bash_profile", ".zshrc", ".profile"):
            self.assertNotIn(forbidden, source)


class ResolutionOrderTests(InstallerCase):
    """The adapter's real order: argument, then env, then PATH."""

    def setUp(self):
        super().setUp()
        self.seen = []

    def runner(self, argv, timeout):
        self.seen.append(list(argv))
        return WIRE

    def test_explicit_argument_wins_over_the_environment(self):
        explicit = self.base / "explicit-canopy-status"
        self.write_stub(explicit)
        environment = self.base / "environment-canopy-status"
        self.write_stub(environment)

        with mock.patch.dict(
                os.environ, {"CANOPY_STATUS_BIN": str(environment)}):
            adapter.load_status(binary=str(explicit), runner=self.runner)

        self.assertEqual(self.seen[0][0], str(explicit))

    def test_environment_variable_wins_over_path(self):
        environment = self.base / "environment-canopy-status"
        self.write_stub(environment)
        self.assertEqual(self.run_install().returncode, 0)

        with mock.patch.dict(os.environ, {
                "CANOPY_STATUS_BIN": str(environment),
                "PATH": str(self.prefix / "bin")}):
            adapter.load_status(runner=self.runner)

        self.assertEqual(self.seen[0][0], str(environment))

    def test_the_installed_binary_is_found_through_path(self):
        self.assertEqual(self.run_install().returncode, 0)
        with mock.patch.dict(os.environ, {}, clear=True):
            os.environ["PATH"] = str(self.prefix / "bin")
            result = adapter.load_status(runner=self.runner)

        self.assertIsInstance(result, adapter.RustStatusDocument)
        self.assertEqual(Path(self.seen[0][0]).resolve(), self.target.resolve())

    def test_readme_documents_the_same_order_the_code_implements(self):
        readme = _readme()
        section = readme.split("## How a caller finds the binary", 1)[1]
        section = section.split("## When the binary is absent", 1)[0]
        positions = [
            section.index("the `binary=` argument"),
            section.index("CANOPY_STATUS_BIN"),
            section.index('shutil.which("canopy-status")'),
        ]
        self.assertEqual(positions, sorted(positions))

        body = ADAPTER.read_text(encoding="utf-8").split(
            "def load_status(", 1)[1]
        self.assertLess(body.index("os.environ.get(BINARY_ENV)"),
                        body.index("shutil.which(BINARY_NAME)"))
        self.assertLess(body.index("if binary is None:"),
                        body.index("os.environ.get(BINARY_ENV)"))


class AbsentBinaryTests(InstallerCase):
    def absent(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            os.environ["PATH"] = str(self.base / "empty-path")
            return adapter.load_status()

    def test_absence_is_a_named_code_not_a_reading(self):
        result = self.absent()
        self.assertIsInstance(result, adapter.StatusUnavailable)
        self.assertEqual(result.code, adapter.BINARY_ABSENT)
        self.assertFalse(result.available)
        self.assertEqual(result.detail, "canopy-status not found")

    def test_absence_never_fabricates_a_document(self):
        result = self.absent()
        for attribute in ("view", "as_consumer_mapping", "network"):
            self.assertFalse(hasattr(result, attribute))

    def test_readme_quotes_the_measured_absence_cost(self):
        readme = _readme()
        section = readme.split("## When the binary is absent", 1)[1]
        for expected in (
                "#980",
                "500 iterations",
                "median **55.0 ms**",
                "p95 **99.1 ms**",
                "max **637 ms**",
                "median **46.4 ms**",
                "p95 **57.5 ms**",
                "max **182 ms**"):
            self.assertIn(expected, section)

    def test_readme_absence_behaviour_matches_the_adapter(self):
        readme = _readme()
        self.assertIn('StatusUnavailable("binary-absent"', readme)
        self.assertIn("host-status-provider", readme)
        self.assertIn("v1 read", readme)
        self.assertEqual(adapter.BINARY_ABSENT, "binary-absent")


class DocumentationTests(unittest.TestCase):
    def test_readme_and_cargo_metadata_agree_on_the_prefix(self):
        metadata = _toml()["package"]["metadata"]["canopy-status"]
        self.assertEqual(metadata["install-prefix"], "/usr/local")
        self.assertEqual(metadata["install-manifest"],
                         MANIFEST_REL.as_posix())
        readme = _readme()
        self.assertIn("/usr/local", readme)
        self.assertIn("/usr/local/bin/canopy-status", readme)
        self.assertIn("/usr/local/lib/canopy-status/install-manifest", readme)

    def test_help_states_the_default_prefix_and_manifest(self):
        if BASH is None:
            self.skipTest("bash is not available")
        result = run_required(
            [BASH, str(SCRIPT), "--help"], 60,
            label="bash install.sh --help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Default: /usr/local", result.stdout)
        self.assertIn("DIR/" + MANIFEST_REL.as_posix(), result.stdout)
        self.assertIn("foreign binary", result.stdout)
        self.assertIn("Never modifies PATH", result.stdout)

    def test_readme_says_why_there_is_no_packaging_format(self):
        section = _readme().split("## Why no packaging format", 1)[1]
        for expected in ("no deb", "no snap", "no systemd unit",
                         "one dependency-free executable", "manifest"):
            self.assertIn(expected, section)

    def test_no_packaging_artifacts_were_added(self):
        for name in ("debian", "snap", "packaging", "systemd"):
            self.assertFalse((CRATE / name).exists(), name)
        self.assertEqual(list(CRATE.glob("*.service")), [])
        self.assertEqual(list(CRATE.glob("*.deb")), [])
        self.assertEqual(list(CRATE.glob("snapcraft.yaml")), [])

    def test_the_installer_is_the_only_install_entry_point(self):
        self.assertTrue(SCRIPT.is_file())
        self.assertTrue(os.access(SCRIPT, os.X_OK), "install script is not executable")


if __name__ == "__main__":
    unittest.main()
