"""Stub-capture contract tests for tools/qa/capture_classic_acceptance.sh."""
import hashlib
import json
import shutil
import struct
import tempfile
import unittest
from pathlib import Path

from tests.load_safety import run_guarded

from tests.acceptance_script_contract_support import (
    BASH,
    CaptureFixture,
    EXPECTED_STATES,
    ExitContractAssertions,
    HARNESS_VERSION,
    SCRIPT,
    _png,
    _run_verify,
    _states,
    _write_manifest,
    describe_exit,
)


class StubCaptureTests(ExitContractAssertions, unittest.TestCase):
    """One full capture against stub binaries, then manifest mutations."""

    @classmethod
    def setUpClass(cls):
        if BASH is None:
            raise unittest.SkipTest("bash is not available")
        # This class owns the fixture: one root, one stub VBoxManage, one
        # call log. Its teardown removes that root and nothing else.
        cls.fixture = CaptureFixture(
            tempfile.mkdtemp(prefix="canopy-acceptance-contract-"))
        cls.addClassCleanup(cls.fixture.close)
        result = cls.fixture.run()
        if result.returncode != 0:
            raise AssertionError(
                f"stub capture failed: it "
                f"{describe_exit(result.returncode)}\n"
                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}")
        cls.out = cls.fixture.out
        cls.env = cls.fixture.env
        cls.manifest = json.loads(
            (cls.out / "manifest.json").read_text(encoding="utf-8"))

    def _copy_out(self):
        holder = tempfile.mkdtemp(prefix="canopy-acceptance-mut-")
        self.addCleanup(shutil.rmtree, holder, True)
        out = Path(holder) / "out"
        shutil.copytree(self.out, out)
        return out

    def _mutated(self, mutate):
        out = self._copy_out()
        data = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        mutate(data, out)
        _write_manifest(out / "manifest.json", data)
        return out

    def test_stub_capture_is_complete_and_has_eight_states(self):
        self.assertTrue(self.manifest["complete"])
        self.assertEqual(self.manifest["state_count"], EXPECTED_STATES)
        self.assertEqual([entry["name"] for entry in self.manifest["states"]],
                         [name for name, _ in _states()])
        for entry in self.manifest["states"]:
            with self.subTest(state=entry["name"]):
                self.assertEqual(entry["screenshot"], entry["name"] + ".png")

    def test_stub_capture_records_valid_image_metadata(self):
        for entry in self.manifest["states"]:
            path = self.out / entry["screenshot"]
            raw = path.read_bytes()
            with self.subTest(state=entry["name"]):
                self.assertRegex(entry["screenshot_sha256"], r"^[0-9a-f]{64}$")
                self.assertEqual(entry["screenshot_sha256"],
                                 hashlib.sha256(raw).hexdigest())
                self.assertEqual(entry["screenshot_bytes"], len(raw))
                self.assertGreater(entry["screenshot_bytes"], 0)
                self.assertGreater(entry["screenshot_width"], 0)
                self.assertGreater(entry["screenshot_height"], 0)
                self.assertEqual((entry["screenshot_width"],
                                  entry["screenshot_height"]),
                                 tuple(struct.unpack(">II", raw[16:24])))

    def test_stub_capture_names_the_script_and_harness_version(self):
        self.assertEqual(self.manifest["harness_version"], HARNESS_VERSION)
        self.assertEqual(self.manifest["capture_script_sha256"],
                         hashlib.sha256(SCRIPT.read_bytes()).hexdigest())

    def test_stub_capture_records_measured_menu_click(self):
        entry = self.manifest["states"][1]
        self.assertEqual(entry["name"], "02-menu-first")
        self.assertEqual(entry["click_button"], "File")
        self.assertEqual(entry["click_source"], "atspi")
        # Centre of the stub rect x=46 y=30 w=31 h=21.
        self.assertEqual((entry["click_x"], entry["click_y"]), (61, 40))

    def test_verify_passes_on_the_script_own_capture(self):
        self.fixture.reset_call_log()
        result = _run_verify(self.out, self.env)
        self.assert_succeeded(result)
        self.assertIn("verify: OK", result.stdout)
        self.assertIn("states=8", result.stdout)
        self.assertFalse(self.fixture.call_log.exists(),
                         "--verify reached ssh or VBoxManage")

    def test_verify_accepts_an_explicit_manifest_path(self):
        result = _run_verify(self.out, self.env)
        explicit = _run_verify(self.out, self.env,
                               ["--manifest",
                                (self.out / "manifest.json").as_posix()])
        self.assert_succeeded(result)
        self.assert_succeeded(explicit)

    def test_verify_rejects_a_wrong_hash(self):
        def mutate(data, _out):
            data["states"][2]["screenshot_sha256"] = "0" * 64
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=screenshot_sha256_mismatch", result.stderr)
        self.assertIn("state=03-menu-second", result.stderr)

    def test_verify_rejects_a_wrong_size(self):
        def mutate(data, _out):
            data["states"][0]["screenshot_bytes"] += 1
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=screenshot_size_mismatch", result.stderr)
        self.assertIn("state=01-default-desktop", result.stderr)

    def test_verify_rejects_a_missing_screenshot(self):
        def mutate(_data, out):
            (out / "04-launcher.png").unlink()
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=screenshot_missing", result.stderr)
        self.assertIn("state=04-launcher", result.stderr)

    def test_verify_rejects_a_zero_byte_screenshot(self):
        def mutate(_data, out):
            (out / "05-settings.png").write_bytes(b"")
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=screenshot_size_mismatch", result.stderr)
        self.assertIn("state=05-settings", result.stderr)

    def test_verify_rejects_a_dimension_mismatch(self):
        def mutate(data, out):
            entry = data["states"][5]
            replacement = _png(entry["screenshot_width"] + 7,
                               entry["screenshot_height"] + 3,
                               (200, 10, 30))
            (out / entry["screenshot"]).write_bytes(replacement)
            entry["screenshot_sha256"] = hashlib.sha256(
                replacement).hexdigest()
            entry["screenshot_bytes"] = len(replacement)
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=screenshot_dimension_mismatch", result.stderr)
        self.assertIn("state=06-quick-controls", result.stderr)

    def test_verify_rejects_a_missing_metadata_field(self):
        def mutate(data, _out):
            del data["states"][1]["screenshot_sha256"]
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=manifest_state_incomplete", result.stderr)
        self.assertIn("state=02-menu-first", result.stderr)

    def test_verify_rejects_an_unsafe_screenshot_path(self):
        def mutate(data, _out):
            data["states"][0]["screenshot"] = "../evil.png"
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=screenshot_path_unsafe", result.stderr)

    def test_verify_rejects_a_state_count_mismatch(self):
        def mutate(data, _out):
            data["state_count"] = EXPECTED_STATES + 1
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=state_count_mismatch", result.stderr)

    def test_verify_reports_missing_manifest_without_vm(self):
        empty = Path(tempfile.mkdtemp(prefix="canopy-acceptance-empty-"))
        self.addCleanup(shutil.rmtree, empty, True)
        self.fixture.reset_call_log()
        result = _run_verify(empty, self.env)
        self.assert_refused(result)
        self.assertIn("reason=manifest_missing", result.stderr)
        self.assertNotIn("--ssh-host", result.stderr)
        self.assertFalse(self.fixture.call_log.exists(),
                         "--verify reached ssh or VBoxManage")


class CaptureFixtureOwnershipTests(unittest.TestCase):
    """The stub VBoxManage environment belongs to one class, and only it.

    A class fixture whose root is module-global can delete a sibling's files at
    teardown, which changes that sibling's verdict for reasons unrelated to the
    behaviour under test. These checks pin exclusive ownership.
    """

    def make(self, prefix):
        fixture = CaptureFixture(tempfile.mkdtemp(prefix=prefix))
        self.addCleanup(fixture.close)
        return fixture

    def test_two_fixtures_never_share_a_path(self):
        first = self.make("canopy-fixture-a-")
        second = self.make("canopy-fixture-b-")
        for left, right in ((first.root, second.root),
                            (first.out, second.out),
                            (first.call_log, second.call_log),
                            (first.vboxmanage, second.vboxmanage),
                            (first.key, second.key)):
            self.assertNotEqual(left, right)

    def test_each_fixture_has_its_own_stub_vboxmanage(self):
        first = self.make("canopy-fixture-a-")
        second = self.make("canopy-fixture-b-")
        for fixture in (first, second):
            with self.subTest(root=str(fixture.root)):
                self.assertTrue(fixture.vboxmanage.is_file())
                stub = run_guarded([BASH, fixture.vboxmanage, "--version"])
                self.assertEqual(stub.returncode, 0, stub.stderr)
                self.assertEqual(stub.stdout.strip(), "7.0.0")

    def test_closing_one_fixture_leaves_the_other_usable(self):
        first = self.make("canopy-fixture-a-")
        second = self.make("canopy-fixture-b-")
        first.close()
        self.assertFalse(first.root.exists())
        self.assertTrue(second.vboxmanage.is_file())
        self.assertTrue(second.key.is_file())
        stub = run_guarded([BASH, second.vboxmanage, "--version"])
        self.assertEqual(stub.returncode, 0, stub.stderr)

    def test_close_is_idempotent(self):
        fixture = self.make("canopy-fixture-c-")
        fixture.close()
        fixture.close()
        self.assertFalse(fixture.root.exists())


if __name__ == "__main__":
    unittest.main()
