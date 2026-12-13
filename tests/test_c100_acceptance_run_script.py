"""Contract tests for tools/qa/acceptance_run.sh.

Text-only: no VM, no guest, no SSH, no network. The script under test is real;
the five tools it calls are stub executables in a temporary directory, selected
through the documented CANOPY_ACCEPTANCE_*_TOOL environment overrides. Each
stub appends its own name to a trace file and exits with a code the test sets,
so the tests can prove the order, the stop-on-failure rule, the skip rule and
the run record without touching an acceptance environment.

Run: python -m unittest tests.test_c100_acceptance_run_script -v
"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests import load_safety
except ImportError:  # pragma: no cover - only the direct-script path
    import load_safety

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "qa" / "acceptance_run.sh"
BASH = shutil.which("bash")
PYTHON = sys.executable
STEPS = ("doctor", "preflight", "launch", "capture", "bundle")

PY_STUB = """import json, os, sys
step = "__STEP__"
trace = os.environ.get("STUB_TRACE")
if trace:
    with open(trace, "a", encoding="utf-8") as fh:
        fh.write(step + "\\n")
print("STUB " + step)
if os.environ.get("STUB_" + step.upper() + "_WARN"):
    print("WARN " + step + " warning row")
for index in range(1, int(os.environ.get("STUB_" + step.upper() + "_LINES", "0") or 0) + 1):
    print("line %02d" % index)
if step == "bundle":
    for index, arg in enumerate(sys.argv):
        if arg == "--json" and index + 1 < len(sys.argv):
            with open(sys.argv[index + 1], "w", encoding="utf-8") as fh:
                json.dump({"stub": "bundle"}, fh)
sys.exit(int(os.environ.get("STUB_" + step.upper() + "_RC", "0") or 0))
"""

SH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "__STEP__"
if [ -n "${STUB_TRACE:-}" ]; then printf '%s\\n' "__STEP__" >> "$STUB_TRACE"; fi
exit "${STUB___UPPER___RC:-0}"
"""

CAPTURE_STUB = """#!/usr/bin/env bash
out=
while [ "$#" -gt 0 ]; do
    case $1 in
        --out-dir) out=${2:-}; shift 2 ;;
        *) shift ;;
    esac
done
printf '%s\\n' "capture"
if [ -n "${STUB_TRACE:-}" ]; then printf '%s\\n' "capture" >> "$STUB_TRACE"; fi
if [ -n "$out" ]; then
    mkdir -p -- "$out" && printf '{"states": []}\\n' > "$out/manifest.json"
fi
exit "${STUB_CAPTURE_RC:-0}"
"""


def posix(path):
    return Path(path).as_posix()


class Harness:
    """A temporary repo-shaped sandbox plus five stub tools."""

    def __init__(self, root):
        self.root = Path(root)
        self.sandbox = self.root / "sandbox"
        self.qa = self.sandbox / "tools" / "qa"
        self.qa.mkdir(parents=True)
        self.script = self.qa / "acceptance_run.sh"
        self.script.write_text(SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
        self.stubs = self.root / "stubs"
        self.stubs.mkdir()
        self.trace = self.root / "trace.txt"
        self.out = self.root / "out"
        self.overrides = {
            "CANOPY_ACCEPTANCE_PYTHON": PYTHON,
            "CANOPY_ACCEPTANCE_DOCTOR_TOOL": posix(self.stubs / "doctor.py"),
            "CANOPY_ACCEPTANCE_PREFLIGHT_TOOL": posix(self.stubs / "preflight.py"),
            "CANOPY_ACCEPTANCE_LAUNCH_TOOL": posix(self.stubs / "launch.sh"),
            "CANOPY_ACCEPTANCE_CAPTURE_TOOL": posix(self.stubs / "capture.sh"),
            "CANOPY_ACCEPTANCE_BUNDLE_TOOL": posix(self.stubs / "bundle.py"),
        }
        for step in ("doctor", "preflight", "bundle"):
            (self.stubs / (step + ".py")).write_text(
                PY_STUB.replace("__STEP__", step), encoding="utf-8", newline="\n")
        (self.stubs / "launch.sh").write_text(
            SH_STUB.replace("__STEP__", "launch").replace("__UPPER__", "LAUNCH"),
            encoding="utf-8", newline="\n")
        (self.stubs / "capture.sh").write_text(
            CAPTURE_STUB, encoding="utf-8", newline="\n")

    def env(self, extra=None):
        env = os.environ.copy()
        for key in [key for key in env if key.startswith("CANOPY_ACCEPTANCE_")]:
            del env[key]
        env["CANOPY_ACCEPTANCE_NATIVE_PATHS"] = "0"
        env.update(self.overrides)
        env["STUB_TRACE"] = posix(self.trace)
        if extra:
            env.update({key: str(value) for key, value in extra.items()})
        return env

    def run(self, *args, extra_env=None, out_dir="default", overrides=True):
        argv = [BASH, str(self.script), *[str(arg) for arg in args]]
        if out_dir == "default" and "--out-dir" not in argv and "--dry-run" not in argv:
            argv += ["--out-dir", posix(self.out)]
        elif out_dir not in (None, "default"):
            argv += ["--out-dir", posix(out_dir)]
        env = self.env(extra_env)
        if not overrides:
            for key in list(env):
                if key in self.overrides:
                    del env[key]
        # The acceptance harness prints as it goes; a step that goes quiet for
        # the guard window is wedged, and one that is merely slow keeps
        # printing. Bounding a harness by wall clock turns a loaded host into
        # a red suite, which is the false failure this module exists to catch.
        return load_safety.run_guarded(argv, cwd=str(self.sandbox), env=env)

    def trace_lines(self):
        if not self.trace.exists():
            return []
        return [line for line in self.trace.read_text(encoding="utf-8").splitlines() if line]

    def record(self, directory=None):
        path = Path(directory or self.out) / "acceptance-run.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def record_path(self, directory=None):
        return Path(directory or self.out) / "acceptance-run.json"


class SandboxCase(unittest.TestCase):
    """One temporary sandbox per test class; subclasses share one run."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="canopy-acceptance-run-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.harness = Harness(cls.tmp)


@unittest.skipUnless(BASH, "bash is required for acceptance_run.sh tests")
class ScriptShapeTests(SandboxCase):
    def test_script_is_valid_bash(self):
        # ``bash -n`` parses and exits; it cannot spawn a child and cannot
        # produce output while it thinks, so exit status -- not a schedule --
        # is the thing to wait on.  A wall clock here would fail the suite for
        # being slow on a loaded host, which is the class of false failure this
        # module exists to catch.  The runs that spawn a tree wait the same
        # way: their exit status is the signal and only silence is bounded.
        result = load_safety.run_guarded([BASH, "-n", str(SCRIPT)])
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_usage_names_every_step_in_order(self):
        result = self.harness.run("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        table = []
        for line in result.stdout.splitlines():
            stripped = line.strip()
            for step in STEPS:
                if stripped.startswith(step + "  ") or stripped.startswith(step + "\t"):
                    table.append(step)
                    break
        self.assertEqual(table, list(STEPS), result.stdout)

    def test_usage_documents_the_three_verdicts(self):
        text = self.harness.run("--help").stdout
        for word in ("clean", "failed", "incomplete"):
            self.assertIn(word, text)

    def test_usage_documents_dry_run_only_and_skip(self):
        text = self.harness.run("--help").stdout
        for flag in ("--dry-run", "--only", "--skip", "--reason"):
            self.assertIn(flag, text)


@unittest.skipUnless(BASH, "bash is required for acceptance_run.sh tests")
class ArgumentRefusalTests(SandboxCase):
    def assert_refused(self, *args):
        result = self.harness.run(*args)
        self.assertEqual(result.returncode, 2, result.stderr)
        return result

    # One row per former sibling method; the label is that method's name.
    SKIP_WITHOUT_REASON_ROWS_CASES = (
        # label, actual, expected, actual2
        ('test_skip_without_reason_is_refused', '--skip', 'capture', 'requires a reason'),
        ('test_only_unknown_step_is_refused', '--only', 'deploy', 'unknown step'),
        ('test_reason_without_skip_is_refused', '--reason', 'because', '--skip'),
    )

    def test_skip_without_reason_rows(self):
        for label, actual, expected, actual2 in self.SKIP_WITHOUT_REASON_ROWS_CASES:
            with self.subTest(label):
                result = self.assert_refused(actual, expected)
                self.assertIn(actual2, result.stderr)

    def test_refused_skip_executes_nothing_and_writes_no_record(self):
        self.harness.run("--skip", "capture")
        self.assertEqual(self.harness.trace_lines(), [])
        self.assertFalse(self.harness.out.exists())

    # One row per former sibling method; the label is that method's name.
    ONLY_ONE_STEP_ROWS_CASES = (
        # label, actual, expected, v2, v3, actual2
        ('test_skip_unknown_step_is_refused', '--skip', 'deploy', '--reason', 'x', 'unknown step'),
        ('test_only_accepts_one_step', '--only', 'doctor', '--only', 'doctor', 'one step'),
    )

    def test_only_one_step_rows(self):
        for label, actual, expected, v2, v3, actual2 in self.ONLY_ONE_STEP_ROWS_CASES:
            with self.subTest(label):
                result = self.assert_refused(actual, expected, v2, v3)
                self.assertIn(actual2, result.stderr)

    # One row per former sibling method; the label is that method's name.
    SKIP_AND_ONLY_SAME_STEP_ROWS_CASES = (
        # label, actual, expected, v2, v3, v4, v5, actual2
        ('test_skip_and_only_the_same_step_is_refused', '--only', 'doctor', '--skip', 'doctor', '--reason', 'debug', 'cannot --skip doctor'),
        ('test_a_second_skip_without_its_own_reason_is_refused', '--skip', 'capture', '--skip', 'bundle', '--reason', 'one reason', 'requires a reason'),
    )

    def test_skip_and_only_same_step_rows(self):
        for label, actual, expected, v2, v3, v4, v5, actual2 in self.SKIP_AND_ONLY_SAME_STEP_ROWS_CASES:
            with self.subTest(label):
                result = self.assert_refused(actual, expected, v2, v3, v4, v5)
                self.assertIn(actual2, result.stderr)

    def test_missing_skip_value_is_refused(self):
        self.assert_refused("--skip")

    def test_unknown_argument_is_refused(self):
        result = self.assert_refused("--turbo")
        self.assertIn("unknown argument", result.stderr)


@unittest.skipUnless(BASH, "bash is required for acceptance_run.sh tests")
class DryRunTests(SandboxCase):
    def test_dry_run_exits_zero(self):
        self.assertEqual(self.harness.run("--dry-run").returncode, 0)

    @staticmethod
    def command_lines(stdout):
        return [line for line in stdout.splitlines()
                if any(line.startswith(step + ": ") for step in STEPS)
                and "(skipped:" not in line and "(not selected" not in line]

    def test_dry_run_prints_five_command_lines_in_order(self):
        lines = self.command_lines(self.harness.run("--dry-run").stdout)
        self.assertEqual(len(lines), 5, lines)
        self.assertEqual([line.split(":", 1)[0] for line in lines], list(STEPS))

    def test_dry_run_executes_nothing(self):
        self.harness.run("--dry-run")
        self.assertEqual(self.harness.trace_lines(), [])

    def test_dry_run_creates_no_output_directory(self):
        self.harness.run("--dry-run")
        self.assertFalse(self.harness.out.exists())

    def test_dry_run_works_with_every_tool_missing(self):
        missing = self.harness.root / "does-not-exist"
        result = self.harness.run("--dry-run", extra_env={
            "CANOPY_ACCEPTANCE_DOCTOR_TOOL": posix(missing / "doctor.py"),
            "CANOPY_ACCEPTANCE_PREFLIGHT_TOOL": posix(missing / "preflight.py"),
            "CANOPY_ACCEPTANCE_LAUNCH_TOOL": posix(missing / "launch.sh"),
            "CANOPY_ACCEPTANCE_CAPTURE_TOOL": posix(missing / "capture.sh"),
            "CANOPY_ACCEPTANCE_BUNDLE_TOOL": posix(missing / "bundle.py"),
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.command_lines(result.stdout)), 5)

    def test_dry_run_shows_repo_relative_default_tools(self):
        result = self.harness.run("--dry-run", overrides=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        for relative in ("tools/doctor.py", "tools/qa/vm_preflight.py",
                         "tools/qa/guest_launch.sh",
                         "tools/qa/capture_classic_acceptance.sh",
                         "tools/qa/acceptance_bundle.py"):
            self.assertIn(relative, result.stdout)

    def test_dry_run_with_a_skip_prints_four_commands_and_the_skip(self):
        result = self.harness.run("--dry-run", "--skip", "capture", "--reason", "debug")
        self.assertEqual(len(self.command_lines(result.stdout)), 4)
        self.assertIn("capture: (skipped: debug)", result.stdout)

    def test_dry_run_with_only_prints_one_command(self):
        result = self.harness.run("--dry-run", "--only", "preflight")
        commands = self.command_lines(result.stdout)
        self.assertEqual(len(commands), 1)
        self.assertTrue(commands[0].startswith("preflight: "))


@unittest.skipUnless(BASH, "bash is required for acceptance_run.sh tests")
class CleanRunTests(SandboxCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.result = cls.harness.run(extra_env={"STUB_DOCTOR_LINES": "15"})
        cls.record = cls.harness.record()

    def test_clean_run_exits_zero(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr)

    def test_clean_run_verdict_is_clean(self):
        self.assertEqual(self.record["verdict"], "clean")
        self.assertEqual(self.record["exit_code"], 0)

    def test_clean_run_executes_the_five_steps_in_fixed_order(self):
        self.assertEqual(self.harness.trace_lines(), list(STEPS))

    def test_clean_run_record_names_five_steps_in_order(self):
        self.assertEqual([step["name"] for step in self.record["steps"]], list(STEPS))

    def test_clean_run_record_has_the_required_top_level_fields(self):
        for field in ("schema", "tool", "generated_at", "dry_run", "only", "verdict",
                      "exit_code", "out_dir", "record", "repo_root", "branch", "head",
                      "tool_versions", "skips", "steps", "cannot_prove"):
            self.assertIn(field, self.record)

    def test_clean_run_record_schema_and_tool_are_named(self):
        self.assertEqual(self.record["schema"], "canopy.acceptance-run/1")
        self.assertEqual(self.record["tool"], "tools/qa/acceptance_run.sh")
        self.assertFalse(self.record["dry_run"])
        self.assertIsNone(self.record["only"])

    def test_each_step_has_its_own_output_file(self):
        for step in self.record["steps"]:
            output = Path(step["output"])
            self.assertTrue(output.is_file(), step["name"])
            self.assertEqual(output.name, step["name"] + ".log")

    def test_each_step_records_its_exit_code_and_command(self):
        for step in self.record["steps"]:
            self.assertEqual(step["status"], "passed")
            self.assertEqual(step["exit_code"], 0)
            self.assertTrue(step["command"])
            self.assertGreaterEqual(len(step["argv"]), 2)

    def test_tool_versions_name_all_five_tools(self):
        self.assertEqual(set(self.record["tool_versions"]), set(STEPS))
        for digest in self.record["tool_versions"].values():
            self.assertRegex(digest, r"^sha256:[0-9a-f]{64}$")

    def test_capture_artifacts_name_the_manifest(self):
        capture = self.record["steps"][3]
        names = [Path(item).name for item in capture["artifacts"]]
        self.assertIn("manifest.json", names)

    def test_bundle_artifacts_name_the_bundle_json(self):
        bundle = self.record["steps"][4]
        names = [Path(item).name for item in bundle["artifacts"]]
        self.assertIn("acceptance-bundle.json", names)

    def test_a_clean_record_keeps_the_last_ten_lines(self):
        doctor = self.record["steps"][0]
        self.assertEqual(len(doctor["tail"]), 10)
        self.assertEqual(doctor["tail"], ["line %02d" % n for n in range(6, 16)])

    def test_no_skip_is_recorded_on_a_clean_run(self):
        self.assertEqual(self.record["skips"], {step: None for step in STEPS})
        self.assertEqual(len(self.record["cannot_prove"]), 4)
        self.assertTrue(all(isinstance(line, str) and line
                            for line in self.record["cannot_prove"]))

    def test_clean_run_prints_a_verdict_line(self):
        self.assertIn("verdict clean", self.result.stdout)


@unittest.skipUnless(BASH, "bash is required for acceptance_run.sh tests")
class WarningRunTests(SandboxCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.result = cls.harness.run(extra_env={
            "STUB_DOCTOR_WARN": "1", "STUB_PREFLIGHT_WARN": "1"})
        cls.record = cls.harness.record()

    def test_warn_rows_do_not_stop_the_run(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr)
        self.assertEqual(self.harness.trace_lines(), list(STEPS))

    def test_warn_rows_do_not_change_the_verdict(self):
        self.assertEqual(self.record["verdict"], "clean")

    def test_warnings_are_counted_per_step(self):
        self.assertEqual(self.record["steps"][0]["warnings"], 1)
        self.assertEqual(self.record["steps"][1]["warnings"], 1)
        self.assertEqual(self.record["steps"][2]["warnings"], 0)

    def test_a_warning_is_not_recorded_as_a_failure(self):
        self.assertEqual([step["status"] for step in self.record["steps"]],
                         ["passed"] * 5)


@unittest.skipUnless(BASH, "bash is required for acceptance_run.sh tests")
class FailingStepTests(SandboxCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.result = cls.harness.run(extra_env={
            "STUB_PREFLIGHT_RC": "1", "STUB_PREFLIGHT_LINES": "15"})
        cls.record = cls.harness.record()

    def test_a_failing_step_ends_the_run_nonzero(self):
        self.assertEqual(self.result.returncode, 1)

    def test_the_failure_names_the_step(self):
        self.assertIn("FAILED at step preflight", self.result.stderr)

    def test_the_failure_pastes_exactly_the_last_ten_lines(self):
        self.assertIn("last 10 lines", self.result.stderr)
        for number in range(6, 16):
            self.assertIn("line %02d" % number, self.result.stderr)
        self.assertNotIn("line 05", self.result.stderr)

    def test_a_failing_step_stops_every_later_step(self):
        self.assertEqual(self.harness.trace_lines(), ["doctor", "preflight"])

    def test_the_failure_record_is_failed_and_names_the_stop(self):
        self.assertEqual(self.record["verdict"], "failed")
        self.assertEqual(self.record["exit_code"], 1)
        statuses = {step["name"]: step["status"] for step in self.record["steps"]}
        self.assertEqual(statuses["preflight"], "failed")
        self.assertEqual(statuses["launch"], "not_run")
        self.assertEqual(statuses["capture"], "not_run")
        self.assertEqual(statuses["bundle"], "not_run")

    def test_the_failure_record_keeps_the_exit_code_and_tail(self):
        preflight = self.record["steps"][1]
        self.assertEqual(preflight["exit_code"], 1)
        self.assertEqual(len(preflight["tail"]), 10)
        self.assertEqual(preflight["tail"][-1], "line 15")


@unittest.skipUnless(BASH, "bash is required for acceptance_run.sh tests")
class SkipTests(SandboxCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.result = cls.harness.run("--skip", "capture",
                                     "--reason", "frames verified yesterday")
        cls.record = cls.harness.record()

    def test_a_skip_with_a_reason_runs_the_other_steps(self):
        self.assertEqual(self.harness.trace_lines(),
                         ["doctor", "preflight", "launch", "bundle"])

    def test_a_skip_makes_the_verdict_incomplete(self):
        self.assertEqual(self.record["verdict"], "incomplete")
        self.assertNotEqual(self.record["verdict"], "clean")
        self.assertEqual(self.record["exit_code"], 3)

    def test_the_skip_reason_is_in_the_run_record(self):
        self.assertEqual(self.record["skips"]["capture"], "frames verified yesterday")
        capture = self.record["steps"][3]
        self.assertEqual(capture["status"], "skipped")
        self.assertEqual(capture["skip_reason"], "frames verified yesterday")
        self.assertEqual(capture["skip_kind"], "--skip")

    def test_a_skipped_step_has_no_exit_code_and_no_output(self):
        capture = self.record["steps"][3]
        self.assertIsNone(capture["exit_code"])
        self.assertIsNone(capture["output"])
        self.assertTrue(capture["command"])

    def test_the_incomplete_verdict_is_announced(self):
        self.assertEqual(self.result.returncode, 3)
        self.assertIn("incomplete", self.result.stderr)


@unittest.skipUnless(BASH, "bash is required for acceptance_run.sh tests")
class OnlyTests(SandboxCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.result = cls.harness.run("--only", "preflight")
        cls.record = cls.harness.record()

    def test_only_runs_exactly_one_step(self):
        self.assertEqual(self.harness.trace_lines(), ["preflight"])

    def test_only_records_the_other_four_as_skipped(self):
        statuses = {step["name"]: step["status"] for step in self.record["steps"]}
        self.assertEqual(statuses["preflight"], "passed")
        for step in ("doctor", "launch", "capture", "bundle"):
            self.assertEqual(statuses[step], "skipped")

    def test_only_can_never_report_clean(self):
        self.assertEqual(self.record["verdict"], "incomplete")
        self.assertEqual(self.result.returncode, 3)
        self.assertEqual(self.record["only"], "preflight")

    def test_only_skip_kind_names_the_debugging_selection(self):
        doctor = self.record["steps"][0]
        self.assertEqual(doctor["skip_kind"], "--only")
        self.assertIn("not selected by --only preflight", doctor["skip_reason"])


@unittest.skipUnless(BASH, "bash is required for acceptance_run.sh tests")
class BundleIncompleteTests(SandboxCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.result = cls.harness.run(extra_env={"STUB_BUNDLE_RC": "3"})
        cls.record = cls.harness.record()

    def test_bundle_incomplete_is_not_a_hard_failure(self):
        self.assertEqual(self.result.returncode, 3)
        self.assertEqual(self.record["verdict"], "incomplete")

    def test_bundle_step_is_recorded_incomplete(self):
        self.assertEqual(self.record["steps"][4]["status"], "incomplete")
        self.assertEqual(self.record["steps"][4]["exit_code"], 3)


@unittest.skipUnless(BASH, "bash is required for acceptance_run.sh tests")
class BundleFailedTests(SandboxCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.result = cls.harness.run(extra_env={"STUB_BUNDLE_RC": "1"})
        cls.record = cls.harness.record()

    def test_bundle_failure_makes_the_run_failed(self):
        self.assertEqual(self.result.returncode, 1)
        self.assertEqual(self.record["verdict"], "failed")
        self.assertEqual(self.record["steps"][4]["status"], "failed")


@unittest.skipUnless(BASH, "bash is required for acceptance_run.sh tests")
class MissingToolTests(SandboxCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.result = cls.harness.run(extra_env={
            "CANOPY_ACCEPTANCE_DOCTOR_TOOL": posix(cls.tmp / "absent" / "doctor.py")})
        cls.record = cls.harness.record()

    def test_a_missing_tool_fails_by_step_name(self):
        self.assertEqual(self.result.returncode, 1)
        self.assertIn("FAILED at step doctor", self.result.stderr)
        self.assertIn("tool not found", self.result.stderr)

    def test_a_missing_tool_stops_before_the_next_step(self):
        self.assertEqual(self.harness.trace_lines(), [])

    def test_a_missing_tool_still_writes_the_record(self):
        self.assertTrue(self.harness.record_path().is_file())
        self.assertEqual(self.record["verdict"], "failed")
        self.assertEqual(self.record["steps"][0]["exit_code"], 127)
        self.assertIsNone(self.record["tool_versions"]["doctor"])


@unittest.skipUnless(BASH, "bash is required for acceptance_run.sh tests")
class RecordPathTests(SandboxCase):
    def test_record_can_be_written_outside_the_out_dir(self):
        record = self.harness.root / "elsewhere" / "run.json"
        result = self.harness.run("--record", posix(record),
                                  extra_env={"STUB_BUNDLE_RC": "1"})
        self.assertEqual(result.returncode, 1)
        data = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual(data["verdict"], "failed")
        self.assertEqual(Path(data["record"]).name, "run.json")


if __name__ == "__main__":
    unittest.main()
