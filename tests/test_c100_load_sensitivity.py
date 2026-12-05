"""Contract: a test may not wait for a duration where a signal exists.

The defect this module guards against is a suite whose verdict depends on what
else the host is doing. A child process already tells its parent what happened:
it exits, and while it works it prints. A fixed wall-clock bound turns that
signal into a schedule ("the compile takes 2 minutes, so allow 3"), and on a
loaded host the schedule is wrong.

Rules enforced here:

1. The modules that were made load-sensitive in this change carry no
   wall-clock bound at all: they wait for exit or for output.
2. No test module may bound an interpreter or compiler child by wall clock.
   Those children run work whose duration is set by the data and the host, so
   any number is a schedule. The exceptions below are pre-existing bounds
   outside this change; each entry must stay justified and stay present.
3. The shared runner in ``tests.load_safety`` is proved, behaviourally, to be
   a silence hang guard and not a total-duration bound: a slow child that
   keeps printing is allowed to finish, a silent child is killed.
"""
from __future__ import annotations

import ast
import re
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from tests.load_safety import (
    HANG_GUARD_SECONDS,
    ChildWentSilent,
    run_guarded,
)
import tests.load_safety as load_safety

from tests.acceptance_script_contract_support import BASH, CaptureFixture

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"

FAMILY = (
    "tests/load_safety.py",
    "tests/acceptance_script_contract_support.py",
    "tests/test_c100_acceptance_script_contract.py",
    "tests/test_c100_acceptance_script_contract_capture.py",
    "tests/test_c100_acceptance_script_contract_guest.py",
    "tests/test_c100_acceptance_run_script.py",
    "tests/test_c100_launcher_runtime_catalog.py",
)

#: Modules that still bound an interpreter/compiler child by wall clock.
#: Each is pre-existing, outside this change's owned paths, and carries the
#: follow-up that will convert it. A stale entry fails the contract.
EXCEPTIONS = {
    "tests/test_c100_build_lock.py": (
        "bounds the bash build lock and a pytest holder child; pre-existing, "
        "outside this change; follow-up: convert to tests.load_safety"),
    "tests/test_c100_classic_keyboard_accessibility.py": (
        "bounds the keyboard gate driver child; pre-existing, outside this "
        "change; follow-up: convert to tests.load_safety"),
    "tests/test_c100_launcher_apps_portability.py": (
        "bounds two unittest probe children; pre-existing, outside this "
        "change; follow-up: convert to tests.load_safety"),
    "tests/test_c100_notification_state_probe.py": (
        "bounds the notification state probe child; pre-existing, outside "
        "this change; follow-up: convert to tests.load_safety"),
    "tests/test_c100_rust_status_install.py": (
        "bounds cargo, bash and install-script children; pre-existing, "
        "outside this change; follow-up: convert to tests.load_safety"),
    "tests/test_c100_rust_status_resolution.py": (
        "bounds bash resolution children; pre-existing, outside this change; "
        "follow-up: convert to tests.load_safety"),
    "tests/test_c100_test_shards.py": (
        "bounds a python child-payload runner; pre-existing, outside this "
        "change; follow-up: convert to tests.load_safety"),
    "tests/test_classic_launcher_grid.py": (
        "bounds a g++ compile of the launcher probe; pre-existing, outside "
        "this change; follow-up: convert to tests.load_safety"),
    "tests/test_classic_launcher_search.py": (
        "bounds a g++ compile of the launcher probe; pre-existing, outside "
        "this change; follow-up: convert to tests.load_safety"),
}

#: A child is an interpreter or a compiler when its argv names one of these.
INTERPRETERS = {
    "bash", "sh", "dash", "g++", "gcc", "cc", "clang", "clang++", "cargo",
    "rustc", "pytest", "unittest", "python", "python3",
}
#: Names whose value is a pre-built interpreter/compiler argv.
BUILD_NAMES = {"BASH", "SCRIPT", "compile_cmd", "COMPILE_CMD", "command",
               "COMMAND", "cmd", "CMD", "argv", "ARGV", "PROBE_MODULE"}
CALL_NAMES = {"run", "Popen", "check_output", "call", "check_call",
              "communicate", "wait"}

TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_+.]*")
BOUND = re.compile(r"\btimeout\s*=\s*[0-9]")
WAIT_BOUND = re.compile(r"\.wait\(\s*[^)]*timeout\s*=\s*[0-9]")


def family_text(name):
    return (ROOT / name).read_text(encoding="utf-8")


def literal_bounds(source):
    """Line numbers of ``timeout=<positive literal>`` in call syntax."""
    found = []
    for number, line in enumerate(source.splitlines(), 1):
        stripped = line.split("#", 1)[0]
        if BOUND.search(stripped) or WAIT_BOUND.search(stripped):
            found.append(number)
    return found


def sleeps(source):
    found = []
    for number, line in enumerate(source.splitlines(), 1):
        stripped = line.split("#", 1)[0]
        if re.search(r"\btime\.sleep\(", stripped):
            found.append(number)
    return found


def interpreter_bounds(path):
    """Calls that give an interpreter/compiler child a wall-clock bound."""
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = (func.attr if isinstance(func, ast.Attribute)
                else getattr(func, "id", ""))
        if name not in CALL_NAMES:
            continue
        keyword = {item.arg: item.value for item in node.keywords if item.arg}
        bound = keyword.get("timeout")
        if not isinstance(bound, ast.Constant) or isinstance(bound.value, bool):
            continue
        if not isinstance(bound.value, (int, float)) or bound.value <= 0:
            continue
        if not node.args:
            continue
        segment = ast.get_source_segment(source, node.args[0]) or ""
        tokens = set(TOKEN.findall(segment))
        lowered = {token.lower() for token in tokens}
        names_a_child = bool(lowered & INTERPRETERS) or bool(tokens & BUILD_NAMES)
        names_a_child = names_a_child or any(
            token.endswith(".sh") for token in lowered)
        if names_a_child:
            hits.append((path.relative_to(ROOT).as_posix(), node.lineno,
                         bound.value))
    return hits


def module_paths():
    return sorted(TESTS.glob("test_*.py"))


CHILD_OK = textwrap.dedent(
    """
    import sys, time
    for index in range(12):
        print("tick %d" % index, flush=True)
        time.sleep(0.3)
    sys.exit(0)
    """
)

CHILD_SILENT = textwrap.dedent(
    """
    import sys, time
    print("started", flush=True)
    time.sleep(60)
    """
)

CHILD_SPLIT = textwrap.dedent(
    """
    import sys
    print("to stdout", flush=True)
    print("to stderr", file=sys.stderr, flush=True)
    """
)


class FamilyCarriesNoScheduleTests(unittest.TestCase):
    """The modules converted in this change wait for signals, not durations."""

    def test_family_modules_exist(self):
        for name in FAMILY:
            with self.subTest(module=name):
                self.assertTrue((ROOT / name).is_file(), name)

    def test_family_modules_have_no_wall_clock_bound(self):
        for name in FAMILY:
            if name == "tests/load_safety.py":
                continue
            with self.subTest(module=name):
                self.assertEqual(literal_bounds(family_text(name)), [],
                                 "wall-clock bound where a signal exists")

    def test_family_modules_do_not_sleep_to_wait(self):
        for name in FAMILY:
            if name == "tests/load_safety.py":
                continue
            with self.subTest(module=name):
                self.assertEqual(sleeps(family_text(name)), [])

    def test_the_runner_itself_never_calls_run_with_a_timeout(self):
        text = family_text("tests/load_safety.py")
        self.assertNotIn("subprocess.run(", text)
        self.assertIn("silence_seconds", text)
        self.assertIn("time.sleep(POLL_SECONDS)", text,
                      "the only sleep is the poll interval on the child")

    def test_family_modules_that_spawn_children_use_the_signal_runner(self):
        for name in FAMILY:
            text = family_text(name)
            if "Popen(" not in text or name == "tests/load_safety.py":
                continue
            with self.subTest(module=name):
                self.assertIn("load_safety", text,
                              "spawns a child without the signal runner")


class RepoWideNoInterpreterScheduleTests(unittest.TestCase):
    """No test module may bound an interpreter or compiler child by clock."""

    def test_every_offender_is_a_justified_exception(self):
        offenders = {}
        for path in module_paths():
            for _module, line, bound in interpreter_bounds(path):
                offenders.setdefault(
                    path.relative_to(ROOT).as_posix(), []).append((line, bound))
        unowned = sorted(set(offenders) - set(EXCEPTIONS))
        self.assertEqual(unowned, [],
                         "bound an interpreter child by wall clock: %r" % unowned)
        self.assertGreaterEqual(len(offenders), 1,
                                "the scanner matched nothing; it is broken")

    def test_exception_entries_are_justified(self):
        for module, reason in EXCEPTIONS.items():
            with self.subTest(module=module):
                self.assertGreaterEqual(len(reason), 40,
                                        "an exception needs a real reason")
                self.assertIn("follow-up", reason,
                              "an exception needs an owner action")
                self.assertIn("pre-existing", reason)

    def test_exception_entries_are_not_stale(self):
        for module in EXCEPTIONS:
            with self.subTest(module=module):
                path = ROOT / module
                self.assertTrue(path.is_file(), module)
                self.assertTrue(interpreter_bounds(path),
                                "exception no longer matches anything: " + module)

    def test_exception_list_stays_small(self):
        self.assertLessEqual(len(EXCEPTIONS), 12,
                             "the exception list is growing into a registry")

    def test_the_family_is_not_in_the_exception_list(self):
        self.assertEqual(sorted(set(EXCEPTIONS) & set(FAMILY)), [])


class GuardIsASilenceHangGuardTests(unittest.TestCase):
    """Behavioural proof: slow-but-printing passes, silent is killed."""

    def test_hang_guard_window_is_not_a_schedule(self):
        # Ten silent minutes is a wedge detector, not "the work takes N".
        self.assertGreaterEqual(HANG_GUARD_SECONDS, 300)
        self.assertIn("silence", (load_safety.__doc__ or "").lower())

    def test_a_slow_child_that_keeps_reporting_is_allowed_to_finish(self):
        started = time.monotonic()
        result = run_guarded([sys.executable, "-c", CHILD_OK],
                             silence_seconds=2.0)
        elapsed = time.monotonic() - started
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("tick"), 12)
        # The child ran longer than the silence window; only silence kills.
        self.assertGreater(elapsed, 2.0)

    def test_a_child_that_goes_silent_is_killed(self):
        started = time.monotonic()
        with self.assertRaises(ChildWentSilent):
            run_guarded([sys.executable, "-c", CHILD_SILENT],
                        silence_seconds=2.0)
        self.assertLess(time.monotonic() - started, 30)

    def test_the_kill_keeps_the_output_the_child_did_print(self):
        try:
            run_guarded([sys.executable, "-c", CHILD_SILENT],
                        silence_seconds=2.0)
        except ChildWentSilent as error:
            self.assertIn("started", error.output)
            self.assertIn("no output for", str(error))
        else:  # pragma: no cover - the silent child must be killed
            self.fail("a silent child was not killed")

    def test_stdout_and_stderr_stay_separate(self):
        result = run_guarded([sys.executable, "-c", CHILD_SPLIT],
                             silence_seconds=30.0)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "to stdout")
        self.assertEqual(result.stderr.strip(), "to stderr")

    def test_the_exit_status_is_passed_through(self):
        result = run_guarded(
            [sys.executable, "-c", "import sys; sys.exit(7)"],
            silence_seconds=30.0)
        self.assertEqual(result.returncode, 7)

    def test_a_fast_child_is_not_delayed(self):
        started = time.monotonic()
        for _ in range(3):
            run_guarded([sys.executable, "-c", "print('ok', flush=True)"],
                        silence_seconds=30.0)
        self.assertLess(time.monotonic() - started, 60)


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
