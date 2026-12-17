"""Negative controls for bounded test subprocesses, plus the whole-tree contract.

`subprocess.run(timeout=...)` is not a bound on Windows.  After the timeout it
raises, then reaps with an unbounded ``communicate()`` that waits for every
inherited pipe handle to close.  A child that spawned its own children keeps
those handles open, so the *test process* blocks forever inside the handler.
That is the failure #1116 diagnosed in the build-lock module: a suite that
never returns cannot gate anything.

This module provides two helpers for every test that spawns a child:

``run_bounded(argv, timeout, ...)``
    Never blocks longer than ``timeout`` plus a hard reap allowance.  On expiry
    it kills the whole process tree (``taskkill /T /F`` on Windows,
    ``killpg`` on POSIX), reaps with a second bound, then abandons the pipes.
    A killed child comes back with returncode ``-9`` and a marker in stderr.

``run_required(argv, timeout, label=...)``
    The same, but a child that hits its bound raises ``BoundedCommandTimeout``
    naming the command and the bound.  Tests use this so a wedged child is a
    FAIL with a readable reason, never a bare ``TimeoutExpired`` from inside a
    helper and never a hang.

This module answers one question for the whole test tree: **is every call
bounded?**  Every ``tests/test_*.py`` module is scanned by AST, and a
``subprocess.run`` / ``call`` / ``check_call`` / ``check_output`` without a
``timeout=`` fails this module by ``file:line``.  The contract used to name five
modules, so the class could come back one module at a time; it now reads the
tree.

It deliberately does not answer the stronger question -- *does the bound kill
the child's tree?*  That is a different subject, and it lives one module over
in ``tests/test_c100_subprocess_tree_bound.py``: a *timed* call is admissible
only against a child that cannot spawn, and the helpers here are the remedy
that contract names.  The two modules keep one subject line each -- this file
says "every call is bounded", that file says "a bound that does not kill the
tree is not a bound for a tree-spawning program" -- so neither rule is stated
twice and neither can be satisfied by weakening the other.

An exception is admissible only when a bound is genuinely impossible (a test
that deliberately waits for a hang).  Each entry must state what cannot be
bounded, must name a site that really is still unbounded (a fixed site must
lose its entry), and the list is pinned at a size a reviewer has to change on
purpose.  Today it is empty: all 56 sites the AST scan found are bounded.

The tests below are the negative control for the rest of the suite: a
deliberately hanging child must be observed to die inside its bound, and a
child that spawns a grandchild must not outlive the test.
"""
from __future__ import annotations

import ast
import os
import pathlib
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from typing import NamedTuple

#: Time allowed for a killed tree to drop its inherited pipe handles and for
#: ``communicate()`` to return.  Bounded: a hung helper is a defect in the
#: suite, not a slow test.
REAP_TIMEOUT = 15.0

#: Extra wall clock a bounded call may take beyond its own bound: tree kill
#: (taskkill) + reap.  Tests assert against this, not against the bare bound.
KILL_SLACK = 25.0

BASH = shutil.which("bash") or ""


class BoundedCommandTimeout(AssertionError):
    """A child exceeded its declared bound; the message names both.

    Subclasses ``AssertionError`` so unittest reports a FAIL with the product
    message instead of an ERROR whose traceback points inside a helper.
    """

    def __init__(self, argv, timeout, output=""):
        self.argv = [str(part) for part in argv]
        self.timeout = timeout
        self.output = output
        message = ("bounded subprocess: %s did not finish within %gs "
                   "(its process tree was killed)" % (shlex.join(self.argv), timeout))
        tail = (output or "").strip()[-1200:]
        if tail:
            message += "\nchild output so far:\n" + tail
        super().__init__(message)


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill *proc* and its descendants, never blocking on a dead tree."""
    if os.name == "nt":
        killer = shutil.which("taskkill")
        if killer:
            try:
                subprocess.run([killer, "/F", "/T", "/PID", str(proc.pid)],
                               stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=30)
            except (OSError, subprocess.SubprocessError):
                pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.kill()
    except OSError:
        pass


def run_bounded(argv, timeout, *, label=None, **kwargs) -> subprocess.CompletedProcess:
    """Run *argv* under a bound that expires even when grandchildren wedge.

    Accepts ``cwd``, ``env``, ``input``, ``encoding`` and ``errors`` like
    ``subprocess.run``.  stdout and stderr are always captured separately as
    text, so a caller that used ``stderr=subprocess.STDOUT`` reads the two
    halves back in order instead.  The return value is a ``CompletedProcess``;
    a child that had to be killed has returncode ``-9`` and a
    ``<run_bounded: killed after Ns>`` marker appended to stderr, so a test
    that expected output fails on its own assertion instead of hanging.
    """
    for name in ("stdout", "stderr"):
        if name in kwargs:
            raise ValueError("run_bounded owns stdout/stderr capture")
    if kwargs.pop("check", False):
        raise ValueError("run_bounded never raises on a non-zero exit; use run_required")
    text_mode = kwargs.pop("text", True)
    env = kwargs.pop("env", None)
    cwd = kwargs.pop("cwd", None)
    stdin_data = kwargs.pop("input", None)
    encoding = kwargs.pop("encoding", None)
    errors = kwargs.pop("errors", None)
    if not text_mode and (encoding or errors):
        raise TypeError("binary run_bounded decodes nothing; drop encoding/errors")
    if text_mode and isinstance(stdin_data, (bytes, bytearray)):
        raise TypeError("text-mode run_bounded needs str input, not bytes")
    if not text_mode and isinstance(stdin_data, str):
        raise TypeError("binary run_bounded needs bytes input, not str")
    if kwargs:
        raise TypeError("unexpected run_bounded arguments: %s" % sorted(kwargs))
    popen_kwargs = {}
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(
        [str(part) for part in argv],
        stdin=subprocess.PIPE if stdin_data is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=text_mode,
        encoding=encoding if text_mode else None,
        errors=errors if text_mode else None,
        env=env, cwd=cwd, **popen_kwargs)
    empty = "" if text_mode else b""
    try:
        out, err = proc.communicate(stdin_data, timeout=timeout)
        return subprocess.CompletedProcess(argv, proc.returncode, out, err)
    except subprocess.TimeoutExpired:
        pass
    except BaseException:
        # A protocol/type error in communicate() must not leave the child
        # holding the pipes while the caller unwinds.
        _kill_tree(proc)
        raise
    _kill_tree(proc)
    try:
        out, err = proc.communicate(timeout=REAP_TIMEOUT)
    except subprocess.TimeoutExpired:
        out, err = empty, empty
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    marker = ("\n<run_bounded: %s killed after %gs; the child did not terminate>\n"
              % (label or shlex.join([str(part) for part in argv]), timeout))
    if text_mode:
        return subprocess.CompletedProcess(argv, -9, out or "", (err or "") + marker)
    return subprocess.CompletedProcess(argv, -9, out or b"",
                                       (err or b"") + marker.encode("utf-8"))


def run_required(argv, timeout, *, label=None, **kwargs) -> subprocess.CompletedProcess:
    """``run_bounded`` that fails by name when the bound is hit."""
    result = run_bounded(argv, timeout, label=label, **kwargs)
    stderr = result.stderr or ""
    killed = b"<run_bounded:" in stderr if isinstance(stderr, bytes) \
        else "<run_bounded:" in stderr
    if result.returncode == -9 and killed:
        output = result.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", "replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        raise BoundedCommandTimeout(argv, timeout, output + stderr)
    return result


# ---------------------------------------------------------------------------
# The whole-tree contract: every call is bounded
# ---------------------------------------------------------------------------

TESTS_DIR = pathlib.Path(__file__).resolve().parent

#: Every module matching this glob is scanned.  It is a glob over the tree, not
#: a list of modules: a new test module is covered the moment it lands.
#: ``tests/test_c100_subprocess_tree_bound.py`` scans the same glob for the
#: stronger question -- whether a *timed* call's child can spawn -- and imports
#: this constant so the two contracts cannot drift apart.
TEST_MODULES_GLOB = "test_*.py"

#: The ``subprocess`` entry points that take a ``timeout=``.  One definition,
#: because both contracts scan the same calls: this module for the presence of
#: a bound, ``tests/test_c100_subprocess_tree_bound.py`` for whether that bound
#: reaches the child's tree.
SUBPROCESS_METHODS = ("run", "call", "check_call", "check_output")


def unbounded_subprocess_sites(path: pathlib.Path):
    """(line, method) for each subprocess call in *path* with no timeout.

    Read with ``utf-8-sig``: one real test module starts with a byte order
    mark, and a contract that crashes on it would be green only by accident.
    A module that will not parse is a failure, not a skip -- a suite that
    cannot be parsed cannot be scanned.
    """
    source = path.read_text(encoding="utf-8-sig")
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as error:
        raise AssertionError("%s does not parse: %s" % (path, error)) from error
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "subprocess":
                    aliases[alias.asname or "subprocess"] = "subprocess"
        elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            for alias in node.names:
                aliases[alias.asname or alias.name] = "subprocess." + alias.name
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = None
        if (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
                and func.value.id in aliases):
            name = aliases[func.value.id] + "." + func.attr
        elif isinstance(func, ast.Name) and func.id in aliases:
            name = aliases[func.id]
        if not name or not name.startswith("subprocess."):
            continue
        if name.rsplit(".", 1)[1] not in SUBPROCESS_METHODS:
            continue
        if any(keyword.arg == "timeout" for keyword in node.keywords):
            continue
        found.append((node.lineno, name))
    return found


class UnboundedException(NamedTuple):
    """One site excused from the contract, with the reason no bound exists."""

    module: str
    method: str
    reason: str


#: Sites excused because no bound is possible.  Empty today: every site the
#: scan found -- 56 when this contract was widened, 14 fixed by #1124 and 42
#: here -- is bounded.  A test that deliberately waits for a hang would need an
#: entry here, with a reason stating what cannot be bounded.
UNBOUNDED_EXCEPTIONS: tuple = ()

#: The size a reviewer has to change on purpose.  Adding an entry without
#: editing this pin fails the contract, so an exception cannot be smuggled in
#: alongside an unrelated change.
UNBOUNDED_EXCEPTION_BUDGET = 0

#: Hard ceiling.  A list this long is not a set of impossibilities, it is a
#: policy of not bounding.
MAX_JUSTIFIED_EXCEPTIONS = 3

#: A reason short enough to be a shrug is not a justification.
MIN_EXCEPTION_REASON_CHARS = 80


def scan_test_modules(root=None):
    """Map every ``test_*.py`` module under *root* to its unbounded sites.

    The map has one entry per module, including modules with no such site, so
    a caller can prove the scan reached the whole tree instead of trusting a
    hardcoded list.
    """
    root = pathlib.Path(root or TESTS_DIR)
    scanned = {}
    for path in sorted(root.glob(TEST_MODULES_GLOB)):
        scanned[path.name] = unbounded_subprocess_sites(path)
    return scanned


def unbounded_offenders(sites_by_module, exceptions=()):
    """``module:line method`` for every unbounded site not in *exceptions*."""
    excused = {(entry.module, entry.method) for entry in exceptions}
    offenders = []
    for module, sites in sorted(sites_by_module.items()):
        for line, method in sites:
            if (module, method) in excused:
                continue
            offenders.append("%s:%d %s" % (module, line, method))
    return offenders


def exception_problems(exceptions, sites_by_module):
    """Every reason the documented exception list is not admissible."""
    problems = []
    if len(exceptions) > MAX_JUSTIFIED_EXCEPTIONS:
        problems.append("%d exceptions, more than the %d a bounded suite may carry"
                        % (len(exceptions), MAX_JUSTIFIED_EXCEPTIONS))
    seen = set()
    for entry in exceptions:
        key = (entry.module, entry.method)
        reason = entry.reason.strip()
        if len(reason) < MIN_EXCEPTION_REASON_CHARS:
            problems.append("%s: reason is %d characters, under the %d a "
                            "justification needs"
                            % (entry.module, len(reason), MIN_EXCEPTION_REASON_CHARS))
        if "cannot" not in reason.lower():
            problems.append("%s: reason does not state what cannot be bounded"
                            % entry.module)
        if key in seen:
            problems.append("%s: duplicated entry for %s" % (entry.module, entry.method))
        seen.add(key)
        sites = sites_by_module.get(entry.module)
        if not sites:
            problems.append("%s: no unbounded site remains, so the entry is stale"
                            % entry.module)
        elif entry.method not in {method for _, method in sites}:
            problems.append("%s: no %s site remains, so the entry is stale"
                            % (entry.module, entry.method))
    return problems


class Measurement(NamedTuple):
    """What one module's children actually cost, and the bound it declares."""

    module: str
    constant: str
    sites: int
    median_seconds: float
    slowest_seconds: float
    bound_seconds: int


#: The table this change is built on: each module ran three times, the median
#: and the slowest child were taken per site, and the bound is six times the
#: median child but never less than twice the slowest observation, rounded up
#: to a 30 s multiple (30 s is the floor, so a hang still fails in seconds).
#: ``test_declared_constant_matches_the_measured_table`` reads the constant
#: back out of each module, so this table cannot drift from what the test
#: really passes.
MEASUREMENTS = (
    Measurement("test_approved_art_zip.py", "CHILD_TIMEOUT_SECONDS", 1, 0.63, 0.81, 30),
    Measurement("test_approved_icon_optics.py", "CHILD_TIMEOUT_SECONDS", 2, 1.08, 1.87, 30),
    Measurement("test_authority_manifest.py", "CHILD_TIMEOUT_SECONDS", 1, 0.69, 0.72, 30),
    Measurement("test_c100_badge_context_property.py", "CHILD_TIMEOUT_SECONDS", 2, 0.22, 0.50, 30),
    Measurement("test_c100_build_lock.py", "CHILD_TIMEOUT_SECONDS", 2, 0.12, 0.13, 30),
    Measurement("test_c100_dock_badge_painting.py", "CHILD_TIMEOUT_SECONDS", 3, 0.71, 0.84, 30),
    Measurement("test_c100_dock_icon_size_gate.py", "TOOL_TIMEOUT_SECONDS", 5, 0.27, 7.10, 30),
    Measurement("test_c100_dock_icon_size_gate.py", "COMPILE_TIMEOUT_SECONDS", 1, 34.10, 108.97, 240),
    Measurement("test_c100_frame_measure.py", "CHILD_TIMEOUT_SECONDS", 1, 1.22, 1.66, 30),
    Measurement("test_c100_installer_session_entry_validation.py", "CHILD_TIMEOUT_SECONDS", 2, 1.14, 2.01, 30),
    Measurement("test_c100_no_conflict_markers.py", "CHILD_TIMEOUT_SECONDS", 2, 0.27, 0.87, 30),
    Measurement("test_c100_perf_evidence_gate_huge_int.py", "CHILD_TIMEOUT_SECONDS", 1, 1.09, 1.55, 30),
    Measurement("test_c100_perf_evidence_gate_nested_json.py", "CHILD_TIMEOUT_SECONDS", 1, 0.69, 1.76, 30),
    Measurement("test_c100_pin_audit.py", "CHILD_TIMEOUT_SECONDS", 1, 0.56, 1.63, 30),
    Measurement("test_c100_pin_audit_live.py", "CHILD_TIMEOUT_SECONDS", 1, 0.31, 1.32, 30),
    Measurement("test_c100_pin_kind_contract.py", "CHILD_TIMEOUT_SECONDS", 2, 0.46, 0.91, 30),
    Measurement("test_c100_registry_symlink_ancestor.py", "CHILD_TIMEOUT_SECONDS", 2, 0.76, 2.20, 30),
    Measurement("test_c100_shell_pack_registry_split.py", "CHILD_TIMEOUT_SECONDS", 1, 0.63, 0.74, 30),
    Measurement("test_classic_dock_frozen.py", "CHILD_TIMEOUT_SECONDS", 1, 0.35, 0.80, 30),
    Measurement("test_classic_five_icon_runtime_mode.py", "CHILD_TIMEOUT_SECONDS", 1, 0.34, 0.41, 30),
    Measurement("test_classic_preview_menu.py", "CHILD_TIMEOUT_SECONDS", 1, 0.72, 0.82, 30),
    Measurement("test_classic_qt_source.py", "CHILD_TIMEOUT_SECONDS", 1, 0.32, 0.91, 30),
    Measurement("test_lacos_filesystem_snapshot.py", "CHILD_TIMEOUT_SECONDS", 2, 0.90, 1.65, 30),
    Measurement("test_register_classic_preview.py", "CHILD_TIMEOUT_SECONDS", 1, 0.77, 1.28, 30),
    Measurement("test_shell_scaffold.py", "CHILD_TIMEOUT_SECONDS", 2, 0.75, 0.89, 30),
)

#: The 41 sites this change bounded, at the tip it was written: 56 unbounded
#: sites in 31 modules, 14 fixed in #1124's five modules, 42 left here.  The
#: 42nd was ``test_c100_acceptance_run_script.py``'s harness call; #1133
#: replaced its clock bound with a silence guard (the harness prints as it
#: goes), so that module declares no bound and has no row here.  CDX-IMPL-CORE10-D
#: retired ``test_mint_guest_preflight.py`` together with its bounded site, so
#: the live tree now records 40 sites; the historical 41 is preserved above.
CONVERTED_SITES = 40

#: Multiple of the median child every bound must leave.
BOUND_MULTIPLE_OF_MEDIAN = 6

#: Multiple of the slowest observation every bound must leave.
BOUND_MULTIPLE_OF_SLOWEST = 2


def declared_bound(module, constant):
    """The integer *module* really declares as *constant*, read from source."""
    path = TESTS_DIR / module
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    found = []
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == constant):
            found.append(ast.literal_eval(node.value))
    if len(found) != 1:
        raise AssertionError("%s declares %s %d times, expected once"
                             % (module, constant, len(found)))
    return found[0]


@unittest.skipUnless(BASH, "bash is required for the bounded-subprocess controls")
class BoundedRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = pathlib.Path(self.tmp.name)

    def test_run_bounded_returns_output_of_a_fast_child(self):
        result = run_bounded([BASH, "-c", "printf 'hello\\n'"], timeout=30)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "hello\n")
        self.assertNotIn("run_bounded", result.stderr or "")

    def test_run_bounded_preserves_a_nonzero_exit_code(self):
        result = run_bounded([BASH, "-c", "exit 7"], timeout=30)
        self.assertEqual(result.returncode, 7)
        self.assertNotIn("<run_bounded:", result.stderr or "")

    def test_run_bounded_carries_stdin_text(self):
        result = run_bounded([BASH, "-c", "cat"], timeout=30, input="payload\n")
        self.assertEqual(result.stdout, "payload\n")

    def test_wedged_child_dies_within_its_bound(self):
        started = time.time()
        result = run_bounded([BASH, "-c", "exec sleep 300"], timeout=2, label="sleep 300")
        elapsed = time.time() - started
        self.assertLess(elapsed, 2 + KILL_SLACK, "run_bounded did not return")
        self.assertEqual(result.returncode, -9)
        self.assertIn("killed after 2s", result.stderr)

    def test_marker_names_the_command_and_the_bound(self):
        result = run_bounded([BASH, "-c", "exec sleep 300"], timeout=2)
        self.assertIn("sleep 300", result.stderr)
        self.assertIn("2s", result.stderr)

    def test_run_required_raises_a_named_timeout(self):
        with self.assertRaises(BoundedCommandTimeout) as caught:
            run_required([BASH, "-c", "exec sleep 300"], timeout=2,
                         label="the wedged probe")
        message = str(caught.exception)
        self.assertIn("the wedged probe", message)
        self.assertIn("2s", message)
        self.assertIn("did not finish", message)

    def test_timeout_is_not_a_bare_timeout_expired(self):
        try:
            run_required([BASH, "-c", "exec sleep 300"], timeout=1)
        except subprocess.TimeoutExpired as error:  # pragma: no cover - the defect
            self.fail("bare TimeoutExpired escaped the helper: %r" % (error,))
        except BoundedCommandTimeout:
            pass
        else:  # pragma: no cover - the defect
            self.fail("a wedged child did not fail")

    def test_grandchild_does_not_outlive_the_test(self):
        heartbeat = self.work / "heartbeat.txt"
        child = self.work / "grandchild.py"
        child.write_text(
            "import pathlib, sys, time\n"
            "target = pathlib.Path(sys.argv[1])\n"
            "while True:\n"
            "    target.write_text(repr(time.time()), encoding='utf-8')\n"
            "    time.sleep(0.1)\n",
            encoding="utf-8")
        command = "%s %s %s & wait" % (
            shlex.quote(sys.executable), shlex.quote(str(child)),
            shlex.quote(str(heartbeat)))
        started = time.time()
        result = run_bounded([BASH, "-c", command], timeout=2,
                             label="bash spawning a grandchild")
        self.assertLess(time.time() - started, 2 + KILL_SLACK)
        self.assertEqual(result.returncode, -9)
        self.assertTrue(heartbeat.exists(),
                        "the grandchild never started, so the control proved nothing")
        before = heartbeat.read_text(encoding="utf-8")
        time.sleep(1.5)
        after = heartbeat.read_text(encoding="utf-8")
        self.assertEqual(before, after,
                         "the grandchild kept running after its tree was killed")

    def test_repeated_timeouts_do_not_accumulate(self):
        started = time.time()
        for _ in range(3):
            result = run_bounded([BASH, "-c", "exec sleep 300"], timeout=1)
            self.assertEqual(result.returncode, -9)
        self.assertLess(time.time() - started, 3 * 1 + KILL_SLACK,
                        "three bounded timeouts took longer than their bounds")

    def test_missing_executable_fails_fast_without_hanging(self):
        started = time.time()
        with self.assertRaises(OSError):
            run_bounded([str(self.work / "definitely-not-a-real-program")], timeout=5)
        self.assertLess(time.time() - started, 5 + KILL_SLACK)


class TreeWideContractTests(unittest.TestCase):
    """Every ``tests/test_*.py``, not five named modules: is each call bounded?"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = pathlib.Path(self.tmp.name)

    def write(self, name, text, bom=False):
        path = self.work / name
        path.write_text(text, encoding="utf-8-sig" if bom else "utf-8")
        return path

    def test_every_test_module_is_scanned(self):
        modules = sorted(path.name for path in TESTS_DIR.glob(TEST_MODULES_GLOB))
        scanned = scan_test_modules()
        self.assertEqual(sorted(scanned), modules,
                         "the scan did not read every tests/test_*.py module")
        self.assertGreaterEqual(len(modules), 500,
                                "the scan found %d modules; the tree has more"
                                % len(modules))

    def test_no_unbounded_subprocess_call_in_any_test_module(self):
        offenders = unbounded_offenders(scan_test_modules(), UNBOUNDED_EXCEPTIONS)
        self.assertEqual(
            offenders, [],
            "unbounded subprocess call(s) in the test tree: " + "; ".join(offenders)
            + " -- use run_bounded()/run_required() from this module; on Windows a"
              " stdlib timeout does not kill the child's tree")

    def test_exception_list_is_the_pinned_size(self):
        self.assertEqual(
            len(UNBOUNDED_EXCEPTIONS), UNBOUNDED_EXCEPTION_BUDGET,
            "the documented exception list changed size; a site with a genuine"
            " impossibility needs its reason and a deliberate update of"
            " UNBOUNDED_EXCEPTION_BUDGET")

    def test_exception_list_is_small_and_justified_per_entry(self):
        self.assertLessEqual(len(UNBOUNDED_EXCEPTIONS), MAX_JUSTIFIED_EXCEPTIONS,
                             "too many unbounded exceptions to be impossibilities")
        self.assertEqual(exception_problems(UNBOUNDED_EXCEPTIONS, scan_test_modules()),
                         [], "the documented exception list is not admissible")

    def test_validator_rejects_a_vague_reason(self):
        sites = {"test_x.py": [(10, "subprocess.run")]}
        vague = UnboundedException("test_x.py", "subprocess.run", "it is fine")
        problems = exception_problems((vague,), sites)
        self.assertTrue(any("characters" in problem for problem in problems), problems)
        self.assertTrue(any("cannot be bounded" in problem for problem in problems),
                        problems)

    def test_validator_rejects_an_entry_that_names_no_site(self):
        stale = UnboundedException(
            "test_x.py", "subprocess.run",
            "cannot be bounded because this test deliberately waits for a hang "
            "that no timeout can interrupt, and the entry outlived the fix")
        problems = exception_problems((stale,), {"test_x.py": []})
        self.assertTrue(any("stale" in problem for problem in problems), problems)
        problems = exception_problems((stale,), {})
        self.assertTrue(any("no unbounded site remains" in problem for problem in problems),
                        problems)

    def test_validator_rejects_an_over_budget_list(self):
        sites = {"test_x.py": [(10, "subprocess.run")]}
        reason = ("cannot be bounded because the test deliberately waits for a "
                  "hang that no timeout can interrupt")
        entries = tuple(UnboundedException("test_x.py", "subprocess.run", reason)
                        for _ in range(MAX_JUSTIFIED_EXCEPTIONS + 1))
        problems = exception_problems(entries, sites)
        self.assertTrue(any("more than" in problem for problem in problems), problems)

    def test_validator_accepts_a_justified_entry_and_suppresses_its_site(self):
        sites = {"test_x.py": [(10, "subprocess.run")]}
        reason = ("cannot be bounded: the test deliberately waits for a child "
                  "that hangs on purpose, so any bound would invert the assertion")
        self.assertEqual(exception_problems(
            (UnboundedException("test_x.py", "subprocess.run", reason),), sites), [])
        self.assertEqual(unbounded_offenders(
            sites, (UnboundedException("test_x.py", "subprocess.run", reason),)), [])

    SCANNER_ROWS = (
        (
            'test_scanner_flags_a_synthetic_unbounded_call',
            'synthetic_unbounded.py',
            "import subprocess\ndef probe():\n    return subprocess.run(['true'])\n",
            3,
            'subprocess.run',
        ),
        (
            'test_scanner_sees_an_imported_alias',
            'synthetic_alias.py',
            "from subprocess import check_call as run_it\nrun_it(['true'])\n",
            2,
            'subprocess.check_call',
        ),
    )

    def test_scanner_rows(self):
        for label, *row in self.SCANNER_ROWS:
            with self.subTest(label):
                self.setUp()
                sample = self.write(row[0], row[1])
                self.assertEqual(unbounded_subprocess_sites(sample), [(row[2], row[3])])

    SCANNER_2_ROWS = (
        (
            'test_scanner_accepts_a_bounded_call',
            'synthetic_bounded.py',
            "import subprocess\ndef probe():\n    return subprocess.run(['true'], timeout=5)\n",
        ),
        (
            'test_scanner_ignores_popen_and_lifecycle_calls',
            'synthetic_popen.py',
            "import subprocess\nproc = subprocess.Popen(['true'])\nproc.wait(timeout=5)\n",
        ),
    )

    def test_scanner_2_rows(self):
        for label, *row in self.SCANNER_2_ROWS:
            with self.subTest(label):
                self.setUp()
                sample = self.write(row[0], row[1])
                self.assertEqual(unbounded_subprocess_sites(sample), [])

    def test_scanner_reads_a_module_that_starts_with_a_byte_order_mark(self):
        sample = self.write("synthetic_bom.py",
                            '"""Byte-order-marked module."""\n'
                            "import subprocess\n"
                            "subprocess.check_output(['git', 'status'])\n",
                            bom=True)
        self.assertEqual(unbounded_subprocess_sites(sample),
                         [(3, "subprocess.check_output")])


class MeasuredBoundTests(unittest.TestCase):
    """Each declared bound is derived from a measurement, not from taste."""

    def test_measurement_table_covers_every_converted_site(self):
        self.assertEqual(sum(row.sites for row in MEASUREMENTS), CONVERTED_SITES,
                         "the table records %d sites, the recount found %d"
                         % (sum(row.sites for row in MEASUREMENTS), CONVERTED_SITES))

    def test_every_bound_is_six_times_the_median_child(self):
        for row in MEASUREMENTS:
            with self.subTest(module=row.module, constant=row.constant):
                self.assertGreaterEqual(
                    row.bound_seconds, BOUND_MULTIPLE_OF_MEDIAN * row.median_seconds,
                    "%s bound %ds leaves under %dx its %.2fs median child"
                    % (row.module, row.bound_seconds, BOUND_MULTIPLE_OF_MEDIAN,
                       row.median_seconds))

    def test_every_bound_is_twice_the_slowest_observation(self):
        for row in MEASUREMENTS:
            with self.subTest(module=row.module, constant=row.constant):
                self.assertGreaterEqual(
                    row.bound_seconds, BOUND_MULTIPLE_OF_SLOWEST * row.slowest_seconds,
                    "%s bound %ds is under %dx its %.2fs slowest child"
                    % (row.module, row.bound_seconds, BOUND_MULTIPLE_OF_SLOWEST,
                       row.slowest_seconds))

    def test_declared_constant_matches_the_measured_table(self):
        for row in MEASUREMENTS:
            with self.subTest(module=row.module, constant=row.constant):
                self.assertEqual(
                    declared_bound(row.module, row.constant), row.bound_seconds,
                    "%s declares a different %s than the measured table"
                    % (row.module, row.constant))

    def test_no_bound_is_far_above_its_measurement(self):
        for row in MEASUREMENTS:
            with self.subTest(module=row.module, constant=row.constant):
                self.assertLessEqual(
                    row.bound_seconds, max(60, 10 * row.slowest_seconds),
                    "%s bound %ds is far above its %.2fs slowest child"
                    % (row.module, row.bound_seconds, row.slowest_seconds))


if __name__ == "__main__":
    unittest.main()
