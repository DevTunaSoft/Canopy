"""Negative controls for bounded test subprocesses, plus the shared bound.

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

    Accepts ``cwd``, ``env`` and ``input`` like ``subprocess.run``.  stdout and
    stderr are always captured as text.  The return value is a
    ``CompletedProcess``; a child that had to be killed has returncode ``-9``
    and a ``<run_bounded: killed after Ns>`` marker appended to stderr, so a
    test that expected output fails on its own assertion instead of hanging.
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


# Test modules this task owns.  The scan below is the standing contract: a new
# unbounded call in one of them fails this test by file and line.
OWNED_MODULES = (
    "test_shell_pack.py",
    "test_shell_pack_registry.py",
    "test_classic_launcher_apps.py",
    "test_c100_tools_smoke.py",
    "test_safe_uri_open_gate_matrix.py",
)
_UNBOUNDED_METHODS = ("run", "call", "check_call", "check_output")


def unbounded_subprocess_sites(path: pathlib.Path):
    """(line, method) for each subprocess call in *path* with no timeout."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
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
        if name.rsplit(".", 1)[1] not in _UNBOUNDED_METHODS:
            continue
        if any(keyword.arg == "timeout" for keyword in node.keywords):
            continue
        found.append((node.lineno, name))
    return found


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

    def test_owned_test_modules_have_no_unbounded_subprocess_call(self):
        tests_dir = pathlib.Path(__file__).resolve().parent
        offenders = {}
        for name in OWNED_MODULES:
            path = tests_dir / name
            if not path.is_file():
                continue
            sites = unbounded_subprocess_sites(path)
            if sites:
                offenders[name] = sites
        self.assertEqual(
            offenders, {},
            "unbounded subprocess call(s) remain: " + "; ".join(
                "%s:%d %s" % (name, line, method)
                for name, sites in offenders.items()
                for line, method in sites))

    def test_scanner_flags_a_synthetic_unbounded_call(self):
        sample = self.work / "synthetic_unbounded.py"
        sample.write_text(
            "import subprocess\n"
            "def probe():\n"
            "    return subprocess.run(['true'])\n",
            encoding="utf-8")
        self.assertEqual(unbounded_subprocess_sites(sample),
                         [(3, "subprocess.run")])

    def test_scanner_accepts_a_bounded_call(self):
        sample = self.work / "synthetic_bounded.py"
        sample.write_text(
            "import subprocess\n"
            "def probe():\n"
            "    return subprocess.run(['true'], timeout=5)\n",
            encoding="utf-8")
        self.assertEqual(unbounded_subprocess_sites(sample), [])


if __name__ == "__main__":
    unittest.main()
