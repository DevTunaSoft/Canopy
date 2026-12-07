"""Stub-capture contract tests for tools/qa/capture_classic_acceptance.sh."""
import hashlib
import json
import shutil
import struct
import tempfile
import unittest
from pathlib import Path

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

    def test_verify_rejects_a_forged_capture_script_digest(self):
        """The recorded harness digest is compared, not echoed.

        A manifest that claimed ``deadbeef`` used to verify OK because nothing
        read the field, so runbook step 45's "repeat after any change" had no
        gate behind it. Removing the comparison turns this test red.
        """
        def mutate(data, _out):
            data["capture_script_sha256"] = "deadbeef"
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertNotIn("verify: OK", result.stdout)
        self.assertIn("reason=capture_script_digest_mismatch", result.stderr)
        self.assertIn("expected_sha256=deadbeef", result.stderr)
        self.assertIn("actual_sha256=" + hashlib.sha256(SCRIPT.read_bytes())
                      .hexdigest(), result.stderr)
        self.assertIn("script=", result.stderr)
        self.assertIn(SCRIPT.name, result.stderr)

    def test_verify_rejects_a_capture_script_digest_from_another_harness(self):
        def mutate(data, _out):
            data["capture_script_sha256"] = "0" * 64
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=capture_script_digest_stale", result.stderr)
        self.assertIn("expected_sha256=" + "0" * 64, result.stderr)
        self.assertIn("actual_sha256=" + hashlib.sha256(SCRIPT.read_bytes())
                      .hexdigest(), result.stderr)
        self.assertIn("action=repeat_the_capture", result.stderr)

    def test_verify_rejects_a_manifest_with_no_capture_script_digest(self):
        def mutate(data, _out):
            del data["capture_script_sha256"]
        out = self._mutated(mutate)
        result = _run_verify(out, self.env)
        self.assert_refused(result)
        self.assertIn("reason=capture_script_digest_missing", result.stderr)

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


if __name__ == "__main__":
    unittest.main()
