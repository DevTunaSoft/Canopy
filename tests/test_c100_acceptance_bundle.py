"""Contract tests for tools/qa/acceptance_bundle.py.

Every artefact here is synthetic and lives under a temporary directory. No
guest, VM, Qt binary, network or real capture is touched. The tests pin the
one property that matters: the bundle never turns an absent or unverifiable
part into a pass, and it never invents a verdict for something it did not see.

Run: python -m unittest tests.test_c100_acceptance_bundle -v
"""
import base64
import hashlib
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.qa import acceptance_bundle as bundle

MARKER, BUILD, OTHER_BUILD, BINARY, OTHER_BINARY = (
    bundle.MARKER,
    "a1b2c3d4" * 5,
    "b2c3d4e5" * 5,
    "c" * 64,
    "d" * 64,
)

# Two real 1x1 PNGs. The bundle hashes bytes rather than decoding them, but a
# real PNG keeps these fixtures honest if the visual gate lands at a later head.
PNG_A = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGA"
    "hKmMIQAAAABJRU5ErkJggg=="
)
PNG_B = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGA"
    "WjR9awAAAABJRU5ErkJggg=="
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


SCRIPT_PATH = (Path(bundle.__file__).resolve().parents[2]
               / "tools" / "qa" / "capture_classic_acceptance.sh")


def script_sha():
    """The digest of the capture script at this head, read fresh each call."""
    return sha(SCRIPT_PATH.read_bytes())


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = bundle.main(argv)
    return code, out.getvalue(), err.getvalue()


class BundleFixture(unittest.TestCase):
    """Temporary artefacts and small builders shared by the cases below."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="canopy-bundle-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self._counter = 0

    def _next(self):
        self._counter += 1
        return self._counter

    def path(self, name):
        return Path(self.tmp) / name

    def make_manifest(self, *, complete=True, exit_code=0, verdict=None,
                      git_sha=BUILD, binary_sha256=BINARY, states=2,
                      corrupt_digest=False, omit_digest=False,
                      states_absent=False, write_file=True, script_digest=True):
        directory = self.path(f"run-{self._next()}")
        directory.mkdir(exist_ok=True)
        entries = []
        for index in range(states):
            name, data = f"{index:02d}-state-{index}", PNG_A if index % 2 == 0 else PNG_B
            (directory / f"{name}.png").write_bytes(data)
            digest = sha(PNG_B if corrupt_digest else data)
            entry = {"name": name, "screenshot": f"{name}.png"}
            if not omit_digest:
                entry["screenshot_sha256"] = digest
            entries.append(entry)
        payload = {
            "schema": "canopy.classic.acceptance/1",
            "complete": complete,
            "exit_code": exit_code,
            "build": {"git_sha": git_sha, "binary_sha256": binary_sha256},
            "state_count": len(entries),
        }
        if script_digest is True:
            payload["capture_script_sha256"] = script_sha()
        elif script_digest:
            payload["capture_script_sha256"] = script_digest
        if verdict is not None:
            payload["verdict"] = verdict
        if not states_absent:
            payload["states"] = entries
        if write_file:
            (directory / "manifest.json").write_text(
                json.dumps(payload), encoding="utf-8")
        return directory

    def make_startup(self, body=None, commit=BUILD, binary=BINARY):
        lines = list(body) if body is not None else [MARKER]
        if commit is not None:
            lines.append("CANOPY_BUILD_COMMIT=" + commit)
        if binary is not None:
            lines.append("CANOPY_BINARY_SHA256=" + binary)
        path = self.path(f"run-{self._next()}.log")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def make_pngs(self, same=False):
        number = self._next()
        before, after = self.path(f"before-{number}.png"), self.path(f"after-{number}.png")
        before.write_bytes(PNG_A)
        after.write_bytes(PNG_A if same else PNG_B)
        return before, after

    def make_verdict(self, verdict="PASS", before_sha=None, after_sha=None,
                     **extra):
        payload = {
            "schema": "canopy.visual-gate.verdict/1",
            "verdict": verdict,
            "before": {"sha256": before_sha or sha(PNG_A)},
            "after": {"sha256": after_sha or sha(PNG_B)},
        }
        payload.update(extra)
        path = self.path(f"visual-verdict-{self._next()}.json")
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def standard(self):
        directory = self.make_manifest()
        before, after = self.make_pngs(same=True)
        return {
            "manifest_dir": str(directory),
            "startup_log": str(self.make_startup()),
            "before": str(before),
            "after": str(after),
            "build_sha": BUILD,
        }

    def assemble(self, **overrides):
        arguments = self.standard()
        arguments.update(overrides)
        arguments = {key: value for key, value in arguments.items()
                     if value is not None or key in overrides}
        return bundle.assemble(**arguments)


class CleanBundleTests(BundleFixture):
    def test_all_clean_bundle_verdict_is_clean(self):
        record = self.assemble()
        self.assertEqual(record["verdict"], "clean")
        self.assertEqual(record["missing"], [])
        self.assertEqual(record["failed"], [])
        self.assertEqual(record["coverage"]["parts_clean"], 4)

    def test_all_clean_every_part_is_present_and_clean(self):
        record = self.assemble()
        for name in bundle.PART_NAMES:
            part = record["parts"][name]
            self.assertEqual(part["status"], "present", name)
            self.assertEqual(part["verdict"], "clean", name)
            artifact = part["artifact"]
            if name == "visual_pair":
                self.assertEqual(artifact["before"]["sha256"], sha(PNG_A))
                self.assertEqual(artifact["after"]["sha256"], sha(PNG_A))
            elif name == "build_sha":
                self.assertEqual(artifact["value"], BUILD)
            else:
                self.assertRegex(artifact["sha256"], r"^[0-9a-f]{64}$")

    def test_all_clean_summary_names_every_part(self):
        summary = self.assemble()["summary"]
        for name in bundle.PART_NAMES:
            self.assertIn(name + ": CLEAN", summary)
        self.assertIn("ACCEPTANCE BUNDLE: CLEAN", summary)
        self.assertIn("4 of 4 parts present", summary)

    def test_cannot_prove_is_fixed_text_with_four_items(self):
        record = self.assemble()
        self.assertEqual(len(record["cannot_prove"]), 4)
        self.assertEqual(tuple(record["cannot_prove"]), bundle.CANNOT_PROVE)
        joined = " ".join(record["cannot_prove"])
        for phrase in ("altered after hashing", "claimed state", "guest",
                       "human looked"):
            self.assertIn(phrase, joined)
        second = self.assemble()
        self.assertEqual(record["cannot_prove"], second["cannot_prove"])

    def test_clean_run_exits_zero(self):
        arguments = self.standard()
        argv = ["--manifest-dir", arguments["manifest_dir"],
                "--startup-log", arguments["startup_log"],
                "--before", arguments["before"], "--after", arguments["after"],
                "--build-sha", BUILD]
        code, stdout, stderr = run_cli(argv)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout)["verdict"], "clean")
        self.assertIn("ACCEPTANCE BUNDLE: CLEAN", stderr)


class MissingTests(BundleFixture):
    def test_one_missing_startup_is_incomplete_with_its_name(self):
        record = self.assemble(startup_log=None)
        self.assertEqual(record["verdict"], "incomplete")
        self.assertIn("startup_log", record["missing"])
        self.assertEqual(record["parts"]["startup_log"]["status"], "missing")

    def test_missing_part_has_no_synthesised_verdict(self):
        part = self.assemble(startup_log=None)["parts"]["startup_log"]
        self.assertIsNone(part["verdict"])
        self.assertTrue(part["missing"])
        self.assertNotIn("reasons", part)

    def test_all_missing_is_incomplete_and_lists_every_part(self):
        record = bundle.assemble()
        self.assertEqual(record["verdict"], "incomplete")
        self.assertEqual(sorted(record["missing"]), sorted(bundle.PART_NAMES))
        self.assertEqual(record["coverage"]["parts_present"], 0)
        for name in bundle.PART_NAMES:
            self.assertEqual(record["parts"][name]["status"], "missing")
            self.assertIsNone(record["parts"][name]["verdict"])

    def test_missing_file_path_is_an_explicit_missing_entry(self):
        record = self.assemble(startup_log=str(self.path("absent.log")))
        part = record["parts"]["startup_log"]
        self.assertEqual(part["status"], "missing")
        self.assertEqual(part["reason"], "file_not_found")
        self.assertIn("startup_log", record["missing"])

    def test_manifest_directory_without_manifest_json_is_missing(self):
        directory = self.path("empty-run")
        directory.mkdir()
        part = self.assemble(manifest_dir=str(directory))["parts"]["capture_manifest"]
        self.assertEqual(part["status"], "missing")
        self.assertEqual(part["reason"], "manifest_json_not_found")

    def test_absent_after_png_is_named_individually(self):
        before, _ = self.make_pngs()
        record = self.assemble(
            before=str(before), after=str(self.path("never-written.png")))
        self.assertIn("visual_pair", record["missing"])
        self.assertIn("after_png", record["missing"])
        self.assertEqual(record["verdict"], "incomplete")

    def test_half_a_visual_pair_is_a_usage_error(self):
        before, _ = self.make_pngs()
        code, stdout, stderr = run_cli(["--before", str(before)])
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("must be supplied together", stderr)

    def test_incomplete_summary_says_incomplete_and_names_the_gap(self):
        summary = self.assemble(startup_log=None)["summary"]
        self.assertIn("ACCEPTANCE BUNDLE: INCOMPLETE", summary)
        self.assertIn("startup_log: MISSING (not_supplied)", summary)
        self.assertIn("missing: startup_log", summary)


class ManifestTests(BundleFixture):
    def test_manifest_own_verdict_failed_makes_overall_failed(self):
        directory = self.make_manifest(verdict="failed", complete=False,
                                       exit_code=2)
        record = self.assemble(manifest_dir=str(directory))
        self.assertEqual(record["parts"]["capture_manifest"]["verdict"], "failed")
        self.assertEqual(record["verdict"], "failed")
        self.assertIn("capture_manifest", record["failed"])

    def test_manifest_complete_false_is_failed(self):
        directory = self.make_manifest(complete=False, exit_code=2)
        part = self.assemble(manifest_dir=str(directory))["parts"]["capture_manifest"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("capture_incomplete", part["reasons"])

    def test_manifest_unparseable_is_failed_not_missing(self):
        directory = self.make_manifest()
        (directory / "manifest.json").write_text("{not json", encoding="utf-8")
        part = self.assemble(manifest_dir=str(directory))["parts"]["capture_manifest"]
        self.assertEqual(part["status"], "present")
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("manifest_unparseable", part["reasons"])

    def test_manifest_screenshot_digest_mismatch_is_failed(self):
        directory = self.make_manifest(corrupt_digest=True)
        part = self.assemble(manifest_dir=str(directory))["parts"]["capture_manifest"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("screenshot_digest_mismatch", part["reasons"])

    def test_manifest_state_without_digest_is_failed(self):
        directory = self.make_manifest(omit_digest=True)
        part = self.assemble(manifest_dir=str(directory))["parts"]["capture_manifest"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("manifest_state_digest_absent", part["reasons"])

    def test_manifest_states_list_absent_is_failed(self):
        directory = self.make_manifest(states_absent=True)
        part = self.assemble(manifest_dir=str(directory))["parts"]["capture_manifest"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("manifest_states_absent", part["reasons"])

    def test_manifest_says_clean_but_nonzero_exit_is_failed(self):
        directory = self.make_manifest(verdict="clean", exit_code=2)
        part = self.assemble(manifest_dir=str(directory))["parts"]["capture_manifest"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("capture_exit_code_nonzero", part["reasons"])

    def test_manifest_records_per_state_digests_and_its_own_digest(self):
        part = self.assemble()["parts"]["capture_manifest"]
        self.assertRegex(part["artifact"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(len(part["states"]), 2)
        for state in part["states"]:
            self.assertRegex(state["sha256"], r"^[0-9a-f]{64}$")

    def test_manifest_capture_script_digest_is_compared(self):
        part = self.assemble()["parts"]["capture_manifest"]
        self.assertEqual(part["capture_script"]["status"], "match")
        self.assertEqual(part["capture_script"]["recorded_sha256"], script_sha())
        self.assertEqual(part["capture_script"]["actual_sha256"], script_sha())

    def test_forged_capture_script_digest_fails_the_manifest_part(self):
        directory = self.make_manifest(script_digest="deadbeef")
        part = self.assemble(manifest_dir=str(directory))["parts"]["capture_manifest"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("capture_script_digest_mismatch", part["reasons"])
        self.assertEqual(part["capture_script"]["recorded_sha256"], "deadbeef")
        self.assertEqual(part["capture_script"]["actual_sha256"], script_sha())
        self.assertEqual(part["capture_script"]["status"], "mismatch")

    def test_capture_script_digest_from_another_harness_is_stale(self):
        directory = self.make_manifest(script_digest="0" * 64)
        record = self.assemble(manifest_dir=str(directory))
        part = record["parts"]["capture_manifest"]
        self.assertEqual(part["verdict"], "failed")
        self.assertEqual(record["verdict"], "failed")
        self.assertIn("capture_script_digest_stale", part["reasons"])
        self.assertEqual(part["capture_script"]["status"], "stale")

    def test_manifest_without_capture_script_digest_fails_closed(self):
        directory = self.make_manifest(script_digest=None)
        part = self.assemble(manifest_dir=str(directory))["parts"]["capture_manifest"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("capture_script_digest_absent", part["reasons"])
        self.assertEqual(part["capture_script"]["status"], "absent_from_manifest")


class StartupTests(BundleFixture):
    def test_startup_log_missing_marker_is_failed(self):
        log = self.make_startup(body=["just some output"])
        part = self.assemble(startup_log=str(log))["parts"]["startup_log"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("window_ready_marker_missing", part["reasons"])

    def test_startup_log_duplicated_marker_is_failed(self):
        log = self.make_startup(body=[MARKER, MARKER])
        part = self.assemble(startup_log=str(log))["parts"]["startup_log"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("window_ready_marker_duplicated", part["reasons"])

    def test_marker_inside_a_longer_token_does_not_count(self):
        log = self.make_startup(body=[MARKER + "_FAIL"])
        part = self.assemble(startup_log=str(log))["parts"]["startup_log"]
        self.assertIn("window_ready_marker_missing", part["reasons"])

    def test_startup_log_qml_error_is_failed(self):
        log = self.make_startup(body=[
            MARKER,
            "qrc:/Canopy/Classic/Main.qml:42:9: TypeError: Cannot read property",
        ])
        part = self.assemble(startup_log=str(log))["parts"]["startup_log"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("qml_error", part["reasons"])

    def test_startup_log_asset_open_failure_is_failed(self):
        log = self.make_startup(body=[
            MARKER,
            "QML Image: Cannot open: file:/assets/wallpaper.png",
        ])
        part = self.assemble(startup_log=str(log))["parts"]["startup_log"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("asset_open_failure", part["reasons"])

    def test_startup_log_warnings_are_not_clean(self):
        log = self.make_startup(body=[
            MARKER,
            'qt.qml.context: Parameter "text" is not declared.',
        ])
        part = self.assemble(startup_log=str(log))["parts"]["startup_log"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("startup_warnings", part["reasons"])
        self.assertEqual(part["said"]["verdict"], "warnings")

    def test_clean_startup_log_is_clean(self):
        part = self.assemble()["parts"]["startup_log"]
        self.assertEqual(part["verdict"], "clean")
        self.assertEqual(part["reasons"], [])
        self.assertEqual(part["artifact"]["sha256"],
                         sha(Path(part["artifact"]["path"]).read_bytes()))

    def test_recorded_startup_report_json_is_read_without_importing_it(self):
        report = self.path("report.json")
        report.write_text(json.dumps({
            "schema": "canopy.startup-report",
            "verdict": "clean",
            "completeness": "complete",
            "reasons": [],
            "build_commit": BUILD,
            "binary": {"sha256": BINARY},
        }), encoding="utf-8")
        part = self.assemble(startup_log=str(report))["parts"]["startup_log"]
        self.assertEqual(part["verdict"], "clean")
        self.assertEqual(part["said"]["format"], "canopy.startup-report")
        self.assertEqual(part["fallback"]["method"],
                         "read_recorded_startup_report_json")

    def test_recorded_startup_report_failed_is_failed(self):
        report = self.path("report.json")
        report.write_text(json.dumps({
            "schema": "canopy.startup-report",
            "verdict": "failed",
            "completeness": "incomplete",
            "reasons": ["window_ready_marker_missing"],
            "build_commit": BUILD,
        }), encoding="utf-8")
        part = self.assemble(startup_log=str(report))["parts"]["startup_log"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("startup_report_incomplete", part["reasons"])

    def test_absent_startup_tool_is_named_as_a_fallback(self):
        record = self.assemble()
        part = record["parts"]["startup_log"]
        self.assertTrue(part["fallback"]["absent_at_head"])
        self.assertEqual(part["fallback"]["tool"], "tools/qa/startup_report.py")
        self.assertIn("fallback: parse_captured_log", record["summary"])


class VisualTests(BundleFixture):
    def test_identical_pngs_are_clean_by_byte_identity(self):
        before, after = self.make_pngs(same=True)
        root = self.path("no-gate")
        root.mkdir()
        part = bundle.assemble(
            before=str(before), after=str(after), root=str(root)
        )["parts"]["visual_pair"]
        self.assertEqual(part["verdict"], "clean")
        self.assertIn("byte_identical", part["reasons"])

    def test_recorded_regressed_verdict_is_failed(self):
        before, after = self.make_pngs()
        verdict = self.make_verdict(
            "REGRESSED", failed_thresholds=["mean_delta", "min_changed_pixels"],
            primary_failure="mean_delta")
        record = self.assemble(before=str(before), after=str(after),
                               visual_verdict=str(verdict))
        part = record["parts"]["visual_pair"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("visual_regressed", part["reasons"])
        self.assertEqual(record["verdict"], "failed")

    def test_recorded_pass_verdict_is_clean(self):
        before, after = self.make_pngs()
        verdict = self.make_verdict("PASS")
        part = self.assemble(before=str(before), after=str(after),
                             visual_verdict=str(verdict))["parts"]["visual_pair"]
        self.assertEqual(part["verdict"], "clean")
        self.assertEqual(part["said"]["verdict"], "PASS")

    def test_recorded_verdict_with_wrong_digest_is_failed(self):
        before, after = self.make_pngs()
        verdict = self.make_verdict("PASS", after_sha="0" * 64)
        part = self.assemble(before=str(before), after=str(after),
                             visual_verdict=str(verdict))["parts"]["visual_pair"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("visual_verdict_after_digest_mismatch", part["reasons"])

    def test_differing_pngs_without_a_gate_are_unverified(self):
        before, after = self.make_pngs()
        root = self.path("no-gate")
        root.mkdir()
        record = bundle.assemble(
            before=str(before), after=str(after), root=str(root))
        part = record["parts"]["visual_pair"]
        self.assertEqual(part["verdict"], "unverified")
        self.assertIn("visual_gate_absent_and_bytes_differ", part["reasons"])
        self.assertEqual(record["verdict"], "incomplete")
        self.assertEqual(record["unverified"], ["visual_pair"])

    def test_unverified_visual_summary_says_it_is_not_a_pass(self):
        before, after = self.make_pngs()
        arguments = self.standard()
        arguments.pop("before")
        arguments.pop("after")
        root = self.path("no-gate")
        root.mkdir()
        record = bundle.assemble(
            before=str(before), after=str(after), root=str(root), **arguments)
        self.assertIn("NOT a pass", record["summary"])
        self.assertIn("visual_pair: UNVERIFIED", record["summary"])

    def test_refused_visual_verdict_is_not_clean(self):
        before, after = self.make_pngs()
        verdict = self.make_verdict(
            "REFUSED", reason="different_dimensions",
            before={"sha256": sha(PNG_A)}, after={"sha256": sha(PNG_B)})
        part = self.assemble(before=str(before), after=str(after),
                             visual_verdict=str(verdict))["parts"]["visual_pair"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("visual_gate_refused", part["reasons"])


class BuildShaTests(BundleFixture):
    def test_build_sha_matching_both_artefacts_is_clean(self):
        part = self.assemble()["parts"]["build_sha"]
        self.assertEqual(part["verdict"], "clean")
        self.assertEqual(len(part["said"]["claims"]), 2)
        self.assertEqual(part["said"]["disagreements"], [])

    def test_build_sha_disagreeing_with_manifest_is_failed(self):
        record = self.assemble(build_sha=OTHER_BUILD)
        part = record["parts"]["build_sha"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("build_sha_disagrees", part["reasons"])
        self.assertEqual(record["verdict"], "failed")

    def test_build_sha_disagrees_between_two_artefacts(self):
        log = self.make_startup(commit=OTHER_BUILD)
        record = self.assemble(startup_log=str(log))
        part = record["parts"]["build_sha"]
        self.assertEqual(part["verdict"], "failed")
        sources = {claim["source"] for claim in part["said"]["disagreements"]}
        self.assertEqual(sources, {"startup_log"})

    def test_build_sha_supplied_but_unrecorded_is_unverified(self):
        directory, log = (
            self.make_manifest(git_sha=None, binary_sha256=None),
            self.make_startup(commit=None, binary=None),
        )
        record = self.assemble(manifest_dir=str(directory), startup_log=str(log))
        part = record["parts"]["build_sha"]
        self.assertEqual(part["verdict"], "unverified")
        self.assertEqual(record["verdict"], "incomplete")

    def test_build_sha_missing_is_an_explicit_missing_entry(self):
        record = self.assemble(build_sha=None)
        part = record["parts"]["build_sha"]
        self.assertEqual(part["status"], "missing")
        self.assertIsNone(part["verdict"])
        self.assertIn("build_sha", record["missing"])

    def test_abbreviated_build_sha_is_accepted_as_a_prefix(self):
        record = self.assemble(build_sha=BUILD[:8])
        self.assertEqual(record["parts"]["build_sha"]["verdict"], "clean")

    def test_binary_digest_disagreement_is_failed(self):
        log = self.make_startup(binary=OTHER_BINARY)
        record = self.assemble(startup_log=str(log))
        part = record["parts"]["build_sha"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("binary_sha256_disagrees", part["reasons"])

    def test_non_hex_build_sha_is_failed(self):
        part = self.assemble(build_sha="not-a-sha")["parts"]["build_sha"]
        self.assertEqual(part["verdict"], "failed")
        self.assertIn("build_sha_not_hex", part["reasons"])


class OverallRuleTests(BundleFixture):
    def test_failed_outranks_missing_and_missing_is_still_listed(self):
        directory = self.make_manifest(complete=False, exit_code=2)
        record = bundle.assemble(manifest_dir=str(directory))
        self.assertEqual(record["verdict"], "failed")
        self.assertIn("capture_manifest", record["failed"])
        self.assertIn("startup_log", record["missing"])
        self.assertIn("missing: startup_log", record["summary"])

    def test_failed_summary_names_the_failure_and_the_limit(self):
        directory = self.make_manifest(complete=False, exit_code=2)
        summary = bundle.assemble(manifest_dir=str(directory))["summary"]
        self.assertIn("ACCEPTANCE BUNDLE: FAILED", summary)
        self.assertIn("capture_manifest: FAILED", summary)
        self.assertIn("cannot prove:", summary)

    def test_clean_requires_every_part_present(self):
        record = self.assemble(startup_log=None)
        self.assertNotEqual(record["verdict"], "clean")
        self.assertIn("startup_log", record["missing"])

    def test_serialized_record_is_deterministic(self):
        arguments = self.standard()
        first, second = (
            bundle.serialize(bundle.assemble(**arguments)),
            bundle.serialize(bundle.assemble(**arguments)),
        )
        self.assertEqual(first, second)
        self.assertTrue(first.endswith(b"\n"))

    def test_json_flag_writes_the_same_bytes_as_stdout(self):
        arguments, target = self.standard(), self.path("bundle.json")
        argv = ["--manifest-dir", arguments["manifest_dir"],
                "--startup-log", arguments["startup_log"],
                "--before", arguments["before"], "--after", arguments["after"],
                "--build-sha", BUILD, "--json", str(target)]
        code, stdout, _ = run_cli(argv)
        self.assertEqual(code, 0)
        self.assertEqual(target.read_bytes(), stdout.encode("ascii"))

    def test_incomplete_run_exits_three(self):
        arguments = self.standard()
        arguments.pop("startup_log")
        argv = []
        for key, value in arguments.items():
            argv.extend(["--" + key.replace("_", "-"), value])
        code, _, _ = run_cli(argv)
        self.assertEqual(code, 3)


if __name__ == "__main__":
    unittest.main()
