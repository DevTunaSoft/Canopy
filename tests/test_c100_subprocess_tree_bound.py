"""A bound that does not kill the tree is not a bound for a tree-spawning child.

``subprocess.run(timeout=)`` kills one process -- the direct child.  On Windows
it kills that process with ``TerminateProcess`` and then reaps the pipes with an
unbounded ``communicate()``; a child that spawned its own children keeps the
inherited pipe handles open, so two failures follow and neither is visible to a
test that only asserts "the call has a timeout":

* **the hang.**  Output is captured, a descendant holds the pipe, and the
  stdlib's post-kill ``communicate()`` waits for a handle that will not close.
  The *test process* blocks inside the handler: no green gate, no red gate.
* **the leak.**  Output is discarded, so there is no pipe to wait for.  The call
  returns at its bound and its descendants keep running -- holding the port,
  the temp path and the file lock that the test believed it had reclaimed.

Both are demonstrated here against one child: ``bash -c "python grandchild.py &
wait"``, where the grandchild inherits bash's stdout and writes a heartbeat.
The hang is the Windows handler's behaviour; the stdlib's POSIX handler waits
after killing the direct child, so there the call returns at its bound and only
the leak reproduces.  The same child under ``run_bounded`` returns inside its
bound and the tree is gone on both platforms: the heartbeat stops, and the
grandchild's pid no longer exists.

The hang is observed without hanging this suite: the old-bound call runs in a
driver subprocess with its own outer bound, and the driver's transcript says
whether it ever reached its own end.

This module owns one subject line for the whole test tree: **a bound that does
not kill the tree is not a bound for a tree-spawning program.**  It is the
*stronger* of the two contracts in the suite and it answers a different
question from ``tests/test_c100_subprocess_bounds.py``:

* that module asks *is every call bounded?* -- an AST scan for a
  ``subprocess`` call with no ``timeout=`` at all, plus the ``run_bounded`` /
  ``run_required`` helpers that are the remedy named here;
* this module asks *is the bound real for this child?* -- every direct, timed
  call is resolved to its program, and a child that can fork or exec must go
  through a helper that kills the tree.  A child the scanner cannot prove is a
  leaf carries a ``# bounds: leaf <program> - <reason>`` declaration that has
  to state it cannot spawn; a declaration on a program that spawns fails, and
  one left behind by a deleted call is reported as stray.

The scanner is here, not in the helper module, so each contract lives with its
own subject and neither can be satisfied by weakening the other.  A call the
scanner sees is counted once: ``run_bounded``/``run_required`` calls are not
``subprocess.run`` calls, so a nested bounded launch is one site at the outer
call and nothing at all inside the helper.
"""
from __future__ import annotations

import ast
import io
import os
import pathlib
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tokenize
import unittest
from typing import NamedTuple

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.subprocess_tree_fixture import (
        run_with_captured_output,
        run_with_discarded_output,
    )
    from tests.test_c100_subprocess_bounds import (
        KILL_SLACK,
        SUBPROCESS_METHODS,
        TEST_MODULES_GLOB,
        BoundedCommandTimeout,
        run_bounded,
        run_required,
        unbounded_subprocess_sites,
    )
except ImportError:  # pragma: no cover - only the direct-script path
    from subprocess_tree_fixture import (
        run_with_captured_output,
        run_with_discarded_output,
    )
    from test_c100_subprocess_bounds import (
        KILL_SLACK,
        SUBPROCESS_METHODS,
        TEST_MODULES_GLOB,
        BoundedCommandTimeout,
        run_bounded,
        run_required,
        unbounded_subprocess_sites,
    )

BASH = shutil.which("bash") or ""

#: Where the driver subprocess imports the old-bound fixture from.
TESTS_DIR = pathlib.Path(__file__).resolve().parent

#: The bound under test everywhere in this module: long enough for bash and
#: python to start, short enough that a hang is obvious.
TREE_BOUND_SECONDS = 2

#: How long the driver may take before the outer bound kills it.  The driver's
#: own bound is 2 s, so anything near this is the hang, not slow startup.
DRIVER_BOUND_SECONDS = 25


# ---------------------------------------------------------------------------
# The contract: every direct, timed call is a tree-spawning call or a leaf
# ---------------------------------------------------------------------------

#: A direct ``subprocess.run`` against one of these programs is admissible
#: without a declaration: for the subcommands the tests use, the program is a
#: single image that execs nothing, so killing it ends the whole child.
KNOWN_LEAF_PROGRAMS = frozenset({"git", "qmake", "taskkill", "tasklist"})

#: Programs that fork or exec.  ``subprocess.run(timeout=)`` kills the direct
#: child and nothing else, so a direct call against one of these can never be
#: excused by a declaration: it must go through ``run_bounded``/``run_required``.
TREE_PROGRAMS = frozenset({
    "bash", "sh", "dash", "zsh", "cmd", "cmd.exe", "powershell", "pwsh",
    "python", "python.exe", "pythonw.exe", "python3", "python3.exe",
    "py", "py.exe",
    "cargo", "cargo.exe", "rustc", "rustc.exe", "make", "cmake", "ninja",
    "msbuild",
    "gcc", "gcc.exe", "g++", "g++.exe", "cc", "c++", "clang", "clang++",
    "cc1plus", "cc1plus.exe", "moc", "rcc", "uic", "lrelease",
    "node", "node.exe", "npm", "dotnet", "java", "perl", "ruby",
})

#: A leaf declaration, on the line above the call or on the call's own line.
LEAF_DIRECTIVE = "# bounds: leaf"

#: A reason short enough to be a shrug is not a claim about the child.
MIN_LEAF_REASON_CHARS = 60

#: Direct, timed ``subprocess`` calls left against a program that can spawn.
#: This is a ratchet, not a measurement, and the only admissible value is zero.
#: It was 51 when the class was closed (every bash, python, cargo, node,
#: compiler and product-binary child that captures output in the tree at
#: abbe141b); 17 more timed calls then landed on trunk in modules written after
#: that tip and were converted the same way, so the honest converted count is
#: 68 and this stays at zero.  A new tree-spawning child must go through
#: ``run_bounded``/``run_required`` or this fails with its file and line.
DIRECT_TREE_SITES = 0


class TimedSite(NamedTuple):
    """One direct, timed subprocess call and what its child may do.

    ``verdict`` is ``tree`` when the child can fork or exec, ``known-leaf`` when
    the program is one of ``KNOWN_LEAF_PROGRAMS``, ``declared-leaf`` when a
    co-located ``# bounds: leaf`` line claims the child cannot spawn, and
    ``undeclared`` when the scanner cannot prove either.
    """

    module: str
    line: int
    method: str
    token: str
    verdict: str
    directive: str


TREE_REMEDY = (
    "the child can spawn, so use run_bounded()/run_required() from "
    "tests/test_c100_subprocess_bounds.py; subprocess.run(timeout=) kills the "
    "direct child only, and on Windows the tree it leaves behind keeps the "
    "inherited pipe -- so the call hangs or leaks"
)

UNDECLARED_REMEDY = (
    "the scanner cannot prove this child is a leaf: route it through "
    "run_bounded()/run_required(), or put `# bounds: leaf - <why this child "
    "cannot spawn>` on the line above the call"
)


def _dotted(node):
    """Source-ish text for a name/attribute chain."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return _dotted(node.value) + "." + node.attr
    if isinstance(node, ast.Call):
        return _dotted(node.func) + "(...)"
    return ""


def _module_assignments(tree):
    values = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            values[node.targets[0].id] = node.value
        elif (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
              and node.value is not None):
            values[node.target.id] = node.value
    return values


def _local_assignments(scope):
    values = {}
    for node in ast.walk(scope):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    values.setdefault(target.id, []).append(node.value)
        elif (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
              and node.value is not None):
            values.setdefault(node.target.id, []).append(node.value)
    return values


def _enclosing_scopes(tree, lineno):
    """Function scopes containing *lineno*, innermost first, then the module.

    A call inside a nested ``compile_once()`` may name a variable the outer test
    assigned; a resolver that stopped at the innermost function would call that
    undeclared and let a real compiler child hide behind a declaration.
    """
    scopes = [node for node in ast.walk(tree)
              if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
              and node.lineno <= lineno <= (node.end_lineno or node.lineno)]
    scopes.sort(key=lambda node: node.lineno, reverse=True)
    scopes.append(tree)
    return scopes


def _argv_element(expression, scopes, module_values, depth=0):
    """The first element of an argv expression, following local names."""
    if expression is None or depth > 3:
        return None
    if isinstance(expression, (ast.List, ast.Tuple)):
        if not expression.elts:
            return None
        return _argv_element(expression.elts[0], scopes, module_values, depth + 1)
    if isinstance(expression, ast.BinOp):
        left = _argv_element(expression.left, scopes, module_values, depth + 1)
        if left is not None:
            return left
        return _argv_element(expression.right, scopes, module_values, depth + 1)
    if isinstance(expression, ast.Name):
        for scope in scopes:
            for candidate in _local_assignments(scope).get(expression.id, [])[:1]:
                resolved = _argv_element(candidate, scopes, module_values, depth + 1)
                if resolved is not None:
                    return resolved
        if expression.id in module_values:
            return _argv_element(module_values[expression.id], scopes, module_values,
                                 depth + 1)
        return expression
    return expression


def _program_text(node):
    """The program name a first-argv expression denotes, or ``""``."""
    if node is None:
        return ""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, (ast.Name, ast.Attribute)):
        return _dotted(node)
    if isinstance(node, ast.Call):
        name = _dotted(node.func)
        if name.endswith("which") and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                return first.value
        return ""
    return ""


def program_verdict(token):
    """``tree`` / ``known-leaf`` / ``undeclared`` for a resolved program token."""
    text = (token or "").strip().lower()
    if not text:
        return "undeclared"
    if text == "sys.executable":
        return "tree"
    base = text.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if base in TREE_PROGRAMS:
        return "tree"
    if base in KNOWN_LEAF_PROGRAMS:
        return "known-leaf"
    return "undeclared"


def _comment_blocks(source):
    """``[(line, text)]`` runs of comment lines, one entry per line.

    Read through ``tokenize`` so a ``# bounds: leaf`` that appears inside a
    docstring, a string constant or a synthetic module's source text is not a
    comment and therefore not a declaration.  A trailing comment (code before
    the ``#``) is its own block: the comment lines under it belong to whatever
    follows, not to the call it explains.
    """
    blocks = []
    current = []
    lines = source.splitlines()

    def flush():
        nonlocal current
        if current:
            blocks.append(current)
        current = []

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return blocks
    for token in tokens:
        if token.type != tokenize.COMMENT:
            continue
        line = token.start[0]
        prefix = lines[line - 1][:token.start[1]] if line - 1 < len(lines) else ""
        standalone = not prefix.strip()
        if not standalone:
            flush()
            blocks.append([(line, token.string)])
        elif current and line == current[-1][0] + 1:
            current.append((line, token.string))
        else:
            flush()
            current = [(line, token.string)]
    flush()
    return blocks


def _directive_for(blocks, lineno):
    """The text of a ``# bounds: leaf`` declaration attached to this call.

    The declaration is a comment block that ends on the line above the call, or
    a trailing comment on the call's own line.  A block has to touch the call: a
    marker one blank line away is not attached to anything, and a reason worth
    reading needs more than one line.
    """
    for block in blocks:
        last = block[-1][0]
        if last not in (lineno - 1, lineno):
            continue
        for position, (_, text) in enumerate(block):
            if LEAF_DIRECTIVE not in text:
                continue
            head = text.split(LEAF_DIRECTIVE, 1)[1]
            tail = " ".join(part.strip().lstrip("#").strip()
                            for _, part in block[position + 1:])
            return (head + " " + tail).lstrip(" :-\u2014").strip()
    return None


#: Memoised scan results, keyed by file stamp.  The scan is read-only and
#: deterministic for a given repo state: one timed-site pass per file per
#: process is enough for every test in this module, and any rewrite changes
#: ``st_mtime_ns``/``st_size`` and so invalidates the entry.  The scan-level
#: key adds the root and the stamps of every globbed module.
_TIMED_SITES_CACHE = {}
_SCAN_CACHE = {}
_STRAY_CACHE = {}


def _file_stamp(path):
    """``(st_mtime_ns, st_size)`` for *path* -- the cache stamp for one file."""
    stat = path.stat()
    return (stat.st_mtime_ns, stat.st_size)


def _file_cache_key(path):
    return (str(path),) + _file_stamp(path)


def timed_direct_sites(path: pathlib.Path):
    """Every direct, timed ``subprocess`` call in *path*, with its verdict.

    A call that already goes through ``run_bounded``/``run_required`` is not a
    ``subprocess.run`` and is never seen here: the only admissible direct call
    is one whose child is a single image, either a known leaf program or a
    child declared with ``# bounds: leaf`` and a reason.
    """
    key = _file_cache_key(path)
    cached = _TIMED_SITES_CACHE.get(key)
    if cached is not None:
        return list(cached)
    source = path.read_text(encoding="utf-8-sig")
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as error:
        raise AssertionError("%s does not parse: %s" % (path, error)) from error
    blocks = _comment_blocks(source)
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "subprocess":
                    aliases[alias.asname or "subprocess"] = "subprocess"
        elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            for alias in node.names:
                aliases[alias.asname or alias.name] = "subprocess." + alias.name
    module_values = _module_assignments(tree)
    sites = []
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
        method = name.rsplit(".", 1)[1]
        if method not in SUBPROCESS_METHODS:
            continue
        keywords = {keyword.arg: keyword.value for keyword in node.keywords
                    if keyword.arg}
        if "timeout" not in keywords:
            continue
        argv = node.args[0] if node.args else keywords.get("args")
        scopes = _enclosing_scopes(tree, node.lineno)
        element = _argv_element(argv, scopes, module_values)
        token = _program_text(element)
        directive = _directive_for(blocks, node.lineno)
        verdict = program_verdict(token)
        if directive is not None and verdict == "undeclared":
            verdict = "declared-leaf"
        sites.append(TimedSite(path.name, node.lineno, name, token, verdict, directive))
    _TIMED_SITES_CACHE[key] = tuple(sites)
    return sites


def scan_timed_sites(root=None):
    """Map every ``test_*.py`` module to its direct, timed subprocess calls."""
    root = pathlib.Path(root or TESTS_DIR)
    paths = sorted(root.glob(TEST_MODULES_GLOB))
    key = (str(root), tuple((path.name,) + _file_stamp(path) for path in paths))
    cached = _SCAN_CACHE.get(key)
    if cached is not None:
        return {name: list(sites) for name, sites in cached.items()}
    scanned = {path.name: timed_direct_sites(path) for path in paths}
    _SCAN_CACHE[key] = {name: list(sites) for name, sites in scanned.items()}
    return scanned


def tree_bound_offenders(sites_by_module):
    """``module:line`` and a named remedy for every direct call that may hang."""
    offenders = []
    for module, sites in sorted(sites_by_module.items()):
        for site in sites:
            if site.verdict == "tree":
                offenders.append("%s:%d %s -> %s: %s"
                                 % (module, site.line, site.method,
                                    site.token or "<unresolved>", TREE_REMEDY))
            elif site.verdict == "undeclared":
                offenders.append("%s:%d %s -> %s: %s"
                                 % (module, site.line, site.method,
                                    site.token or "<unresolved>", UNDECLARED_REMEDY))
    return offenders


def leaf_directive_problems(sites_by_module):
    """Every reason a ``# bounds: leaf`` claim is not admissible.

    A declaration reads ``# bounds: leaf <program> - <why it cannot spawn>``.
    The program word is checked against ``TREE_PROGRAMS`` so a shell, an
    interpreter or a compiler driver cannot be declared a leaf even when the
    scanner only sees a variable name, and the reason must say what the claim
    actually is: that the child cannot spawn.
    """
    problems = []
    for module, sites in sorted(sites_by_module.items()):
        for site in sites:
            if site.directive is None:
                continue
            reason = site.directive.strip()
            words = reason.split(None, 1)
            program = words[0].strip("\"'`,").lower() if words else ""
            program = program.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
            if program in TREE_PROGRAMS:
                problems.append(
                    "%s:%d declares %r a leaf child, but it spawns: a "
                    "tree-spawning child cannot be excused"
                    % (module, site.line, program))
            if site.verdict == "tree":
                problems.append(
                    "%s:%d claims a leaf child for %r, which is a program that "
                    "spawns" % (module, site.line, site.token))
            if len(reason) < MIN_LEAF_REASON_CHARS:
                problems.append("%s:%d: leaf reason is %d characters, under the "
                                "%d a claim about a child needs"
                                % (module, site.line, len(reason),
                                   MIN_LEAF_REASON_CHARS))
            elif "cannot spawn" not in reason.lower():
                problems.append("%s:%d: leaf reason does not state that the child "
                                "cannot spawn" % (module, site.line))
    return problems


def stray_directives(path: pathlib.Path, sites=None):
    """Line numbers of ``# bounds: leaf`` markers that excuse no timed call.

    A marker is attached when its comment block ends on the line of a timed
    call, so a declaration left behind by a deleted call is reported instead of
    silently excusing the next site.
    """
    key = _file_cache_key(path)
    cached = _STRAY_CACHE.get(key)
    if cached is not None:
        return list(cached)
    source = path.read_text(encoding="utf-8-sig")
    if sites is None:
        sites = timed_direct_sites(path)
    call_lines = {site.line for site in sites}
    stray = []
    for block in _comment_blocks(source):
        marker = [line for line, text in block if LEAF_DIRECTIVE in text]
        if not marker:
            continue
        last = block[-1][0]
        if last in call_lines or last + 1 in call_lines:
            continue
        stray.append(marker[0])
    _STRAY_CACHE[key] = tuple(stray)
    return stray


#: A grandchild that inherits the parent's stdout, writes a heartbeat, and
#: never exits on its own.
GRANDCHILD = """\
import os, pathlib, sys, time
beat = pathlib.Path(sys.argv[1])
pathlib.Path(sys.argv[2]).write_text(str(os.getpid()), encoding="utf-8")
beats = 0
while True:
    beats += 1
    beat.write_text("%d %.3f" % (beats, time.time()), encoding="utf-8")
    sys.stdout.write("beat\\n")
    sys.stdout.flush()
    time.sleep(0.1)
"""

#: The old bound, run in its own process so a hang here is an observation
#: instead of a wedged suite.  It prints READY before the call, then EXPIRED if
#: the stdlib's handler ever returns, then DONE.
OLD_BOUND_DRIVER = """\
import subprocess, sys, time
tests_dir, bash, command = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, tests_dir)
from subprocess_tree_fixture import run_with_captured_output
print("READY", flush=True)
started = time.time()
try:
    run_with_captured_output([bash, "-c", command], %d)
except subprocess.TimeoutExpired:
    print("EXPIRED %%.2f" %% (time.time() - started), flush=True)
print("DONE %%.2f" %% (time.time() - started), flush=True)
""" % TREE_BOUND_SECONDS


def process_exists(pid):
    """True when *pid* is a live process on this platform."""
    if os.name == "nt":
        done = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"],
                              capture_output=True, text=True, timeout=60)
        return str(pid) in done.stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # A killed child whose parent is gone can linger as a zombie until init
    # reaps it.  A zombie has released the port, the temp path and the file
    # lock the test is asserting about, so it is not a live process here.
    try:
        stat = pathlib.Path("/proc/%d/stat" % pid).read_text()
    except OSError:
        return True
    state = stat.rpartition(")")[2].split()[:1]
    return state not in (["Z"], ["X"])


def reap_tree(pid):
    """Kill *pid* and its descendants; used only to clean up a deliberate leak."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       capture_output=True, timeout=60)
        return
    try:
        group = os.getpgid(pid)
    except OSError:
        return
    if group == os.getpgrp():
        # The child inherited the runner's own group; killpg here would signal
        # the test process that is cleaning up.  Kill the leaked process alone.
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        return
    try:
        os.killpg(group, signal.SIGKILL)
    except OSError:
        pass


def read_beat(path):
    """The heartbeat text, or ``""`` while the grandchild is still starting."""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def wait_for_beat(path, deadline_seconds=15.0):
    """Wait until the grandchild has written at least one heartbeat."""
    deadline = time.time() + deadline_seconds
    while time.time() < deadline:
        text = read_beat(path)
        if text:
            return text
        time.sleep(0.05)
    return ""


def wait_for_exit(pid, deadline_seconds=10.0):
    """Wait until *pid* is gone; a tree kill on a loaded host is not instant."""
    deadline = time.time() + deadline_seconds
    while time.time() < deadline:
        if not process_exists(pid):
            return True
        time.sleep(0.05)
    return not process_exists(pid)


class TreeSpawningContractTests(unittest.TestCase):
    """The whole test tree's direct, timed calls: can the child spawn?

    The scanner resolves the program from the argv it can see (a literal, a name
    assigned in an enclosing scope, ``shutil.which("bash")``,
    ``sys.executable``) and fails on a shell, an interpreter, a compiler driver
    or a runtime.  A child it cannot prove is a leaf has to carry a
    ``# bounds: leaf <program> - <reason>`` declaration, and the reason has to
    say the child cannot spawn.  There is no list of sites to maintain -- the
    rule is the command shape, plus the declarations that travel with the calls
    they excuse.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = pathlib.Path(self.tmp.name)

    def write(self, name, text, bom=False):
        path = self.work / name
        path.write_text(text, encoding="utf-8-sig" if bom else "utf-8")
        return path

    def sites(self, name: str, source: str):
        """Write one synthetic module and return its direct, timed call sites."""
        return timed_direct_sites(self.write(name, source))

    def verdicts(self, name: str, source: str):
        """The scanner's verdict for every direct, timed call in ``source``."""
        return [site.verdict for site in self.sites(name, source)]

    # -- one question, one answer: this contract is not the other one ------

    def test_the_two_contracts_answer_different_questions(self):
        """A timed tree call passes the "is it bounded" rule and fails here."""
        sample = self.write("synthetic_timed_tree.py",
                            "import subprocess\n"
                            "subprocess.run(['bash', '-c', 'true'], timeout=30)\n")
        self.assertEqual(unbounded_subprocess_sites(sample), [],
                         "a timed call is bounded; that is the other contract")
        self.assertEqual([site.verdict for site in timed_direct_sites(sample)],
                         ["tree"],
                         "a timed call against a tree spawner is not a bound")

    # -- nested calls are counted once ------------------------------------

    def test_a_tree_spawner_nested_in_another_is_one_site(self):
        """``bash -c 'python child.py'`` is one call, not two."""
        sites = self.sites("synthetic_nested.py",
                           "import subprocess\n"
                           "subprocess.run(['bash', '-c', 'python child.py'],"
                           " timeout=30)\n")
        self.assertEqual([(site.line, site.verdict) for site in sites],
                         [(2, "tree")])
        self.assertEqual(len(tree_bound_offenders({"synthetic_nested.py": sites})), 1)

    def test_a_bounded_launch_is_not_a_site_at_all(self):
        """A launch through the helper leaves the ratchet, it does not add to it.

        ``run_bounded`` is not a ``subprocess`` call, so a helper nested inside
        another helper contributes no site: the converted call is counted once,
        at the place the conversion replaced, and the proof of that is that it
        is no longer counted here.
        """
        sample = self.write("synthetic_bounded_nested.py",
                            "from test_c100_subprocess_bounds import run_bounded\n"
                            "def outer():\n"
                            "    return run_bounded(['bash', '-c',"
                            " 'python child.py'], timeout=30)\n"
                            "def inner():\n"
                            "    return run_bounded(['bash', '-c', 'true'],"
                            " timeout=30)\n")
        self.assertEqual(timed_direct_sites(sample), [])

    # -- the bound must reap the tree, not just the direct child -----------

    def test_no_direct_timed_call_against_a_tree_spawning_program(self):
        offenders = tree_bound_offenders(scan_timed_sites())
        self.assertEqual(
            offenders, [],
            "timed subprocess call(s) whose child can spawn: "
            + "\n".join(offenders))

    def test_direct_tree_sites_are_at_the_pinned_zero(self):
        sites = [site for module_sites in scan_timed_sites().values()
                 for site in module_sites if site.verdict == "tree"]
        self.assertEqual(len(sites), DIRECT_TREE_SITES,
                         "direct tree-spawning calls left: "
                         + "; ".join("%s:%d %s" % (site.module, site.line, site.token)
                                     for site in sites))

    def test_every_timed_call_in_the_tree_has_a_verdict(self):
        scanned = scan_timed_sites()
        modules = sorted(path.name for path in TESTS_DIR.glob(TEST_MODULES_GLOB))
        self.assertEqual(sorted(scanned), modules,
                         "the verdict scan did not read every tests/test_*.py module")
        undecided = [(site.module, site.line, site.token)
                     for sites in scanned.values() for site in sites
                     if site.verdict not in ("tree", "known-leaf", "declared-leaf")]
        self.assertEqual(undecided, [],
                         "timed calls with no proven leaf child: %r" % (undecided,))

    def test_every_leaf_declaration_is_admissible(self):
        self.assertEqual(leaf_directive_problems(scan_timed_sites()), [],
                         "the tree carries a leaf declaration that does not hold")

    def test_no_leaf_declaration_is_stray(self):
        stray = {}
        scanned = scan_timed_sites()
        for path in sorted(TESTS_DIR.glob(TEST_MODULES_GLOB)):
            lines = stray_directives(path, scanned.get(path.name))
            if lines:
                stray[path.name] = lines
        self.assertEqual(stray, {},
                         "a `# bounds: leaf` line excuses no timed call: %r" % (stray,))

    def test_leaf_and_tree_program_sets_do_not_overlap(self):
        self.assertEqual(KNOWN_LEAF_PROGRAMS & TREE_PROGRAMS, set(),
                         "a program cannot be both a leaf and a tree spawner")

    def test_remedy_names_the_bounded_helper_and_the_platform_failure(self):
        message = TREE_REMEDY
        self.assertIn("run_bounded()", message)
        self.assertIn("run_required()", message)
        self.assertIn("Windows", message)

    def test_scanner_flags_bash_with_a_timeout(self):
        sites = self.sites("synthetic_bash.py",
                           "import subprocess\n"
                           "subprocess.run(['bash', '-c', 'true'], timeout=30)\n")
        self.assertEqual([(site.line, site.verdict) for site in sites],
                         [(2, "tree")])
        self.assertIn("run_bounded()", tree_bound_offenders({"synthetic_bash.py": sites})[0])

    SCANNER_ROWS = (
        (
            'test_scanner_flags_the_interpreter_with_a_timeout',
            'synthetic_python.py',
            "import subprocess, sys\nsubprocess.run([sys.executable, '-c', 'pass'], timeout=30)\n",
            'tree',
        ),
        (
            'test_scanner_flags_a_compiler_driver_with_a_timeout',
            'synthetic_compiler.py',
            "import subprocess\nsubprocess.run(['g++', '-c', 'a.cpp'], timeout=30)\n",
            'tree',
        ),
        (
            'test_scanner_follows_a_local_argv_variable',
            'synthetic_local_argv.py',
            "import subprocess\ndef probe():\n    command = ['bash', '-c', 'true']\n    return subprocess.run(command, timeout=30)\n",
            'tree',
        ),
        (
            'test_scanner_follows_a_concatenated_argv',
            'synthetic_binop_argv.py',
            "import subprocess\nsubprocess.run(['bash'] + ['-c', 'true'], timeout=30)\n",
            'tree',
        ),
        (
            'test_scanner_resolves_a_shell_constant_found_by_which',
            'synthetic_which.py',
            "import shutil, subprocess\nBASH = shutil.which('bash')\nsubprocess.run([BASH, '-c', 'true'], timeout=30)\n",
            'tree',
        ),
        (
            'test_scanner_accepts_a_known_leaf_program',
            'synthetic_git.py',
            "import subprocess\nsubprocess.run(['git', 'ls-tree', 'HEAD'], timeout=30)\n",
            'known-leaf',
        ),
    )

    def test_scanner_rows(self):
        for label, *row in self.SCANNER_ROWS:
            with self.subTest(label):
                self.setUp()
                self.assertEqual(self.verdicts(row[0], row[1]), [row[2]])

    def test_scanner_requires_a_declaration_for_an_unprovable_child(self):
        sites = self.sites("synthetic_unproven.py",
                           "import subprocess\n"
                           "def probe(binary):\n"
                           "    return subprocess.run([str(binary)], timeout=30)\n")
        self.assertEqual([site.verdict for site in sites], ["undeclared"])
        offenders = tree_bound_offenders({"synthetic_unproven.py": sites})
        self.assertIn("cannot prove this child is a leaf", offenders[0])

    def test_scanner_accepts_a_declared_leaf_child(self):
        sites = self.sites(
            "synthetic_declared.py",
            "import subprocess\n"
            "def probe(binary):\n"
            "    # bounds: leaf qtest - the compiled QTest probe cannot spawn: its\n"
            "    # source is fixed in this module and has no process-creation call.\n"
            "    return subprocess.run([str(binary), '-o', 'r.txt'], timeout=30)\n")
        self.assertEqual([site.verdict for site in sites], ["declared-leaf"])
        self.assertEqual(tree_bound_offenders({"synthetic_declared.py": sites}), [])

    def test_a_declaration_on_the_call_line_is_honoured(self):
        sample = self.write(
            "synthetic_inline.py",
            "import subprocess\n"
            "def probe(binary):\n"
            "    return subprocess.run([str(binary)], timeout=30)  "
            "# bounds: leaf qtest - the compiled QTest probe cannot spawn: it\n"
            "    # only reads the fixture it is given and exits.\n")
        self.assertEqual([site.verdict for site in timed_direct_sites(sample)],
                         ["declared-leaf"])

    def test_a_declaration_cannot_excuse_a_tree_program(self):
        sites = self.sites(
            "synthetic_lying.py",
            "import subprocess\n"
            "# bounds: leaf bash - bash cannot spawn here because the command is\n"
            "# short and the test is in a hurry, which is not a property of bash.\n"
            "subprocess.run(['bash', '-c', 'true'], timeout=30)\n")
        self.assertEqual([site.verdict for site in sites], ["tree"])
        problems = leaf_directive_problems({"synthetic_lying.py": sites})
        self.assertTrue(any("cannot be excused" in problem for problem in problems),
                        problems)
        self.assertTrue(tree_bound_offenders({"synthetic_lying.py": sites}))

    def test_a_declaration_must_state_that_the_child_cannot_spawn(self):
        sample = self.write(
            "synthetic_vague.py",
            "import subprocess\n"
            "def probe(binary):\n"
            "    # bounds: leaf qtest - this child is fine, it has always been\n"
            "    # fine, and the bound is generous enough for this host.\n"
            "    return subprocess.run([str(binary)], timeout=30)\n")
        problems = leaf_directive_problems({"synthetic_vague.py":
                                            timed_direct_sites(sample)})
        self.assertTrue(any("cannot spawn" in problem for problem in problems),
                        problems)

    def test_a_stray_declaration_is_reported(self):
        sample = self.write(
            "synthetic_stray.py",
            "import subprocess\n"
            "# bounds: leaf qtest - the compiled QTest probe cannot spawn: its\n"
            "# source is fixed in this module and has no process-creation call.\n"
            "def probe():\n"
            "    return None\n")
        self.assertEqual(stray_directives(sample), [2])

    def test_an_untimed_call_is_not_a_leaf_declaration_target(self):
        sample = self.write(
            "synthetic_untimed.py",
            "import subprocess\n"
            "# bounds: leaf qtest - the compiled QTest probe cannot spawn: its\n"
            "# source is fixed in this module and has no process-creation call.\n"
            "def probe(binary):\n"
            "    return subprocess.run([str(binary)])\n")
        self.assertEqual(timed_direct_sites(sample), [])
        self.assertEqual(stray_directives(sample), [2])


@unittest.skipUnless(BASH, "bash is required for the process-tree controls")
class ProcessTreeControlTests(unittest.TestCase):
    """One child, one grandchild, two bounds: the old one and the new one."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = pathlib.Path(self.tmp.name)
        self.script = self.work / "grandchild.py"
        self.script.write_text(GRANDCHILD, encoding="utf-8")
        self.beat = self.work / "heartbeat.txt"
        self.pid_file = self.work / "grandchild.pid"
        self._attempt_pid_files = []
        self.command = self._leak_command(self.beat, self.pid_file)
        self.addCleanup(self._reap_leftovers)

    def _leak_command(self, beat, pid_file):
        """The fixture child: fork a grandchild that records itself, then wait."""
        return "%s %s %s %s & wait" % (
            shlex.quote(sys.executable), shlex.quote(str(self.script)),
            shlex.quote(str(beat)), shlex.quote(str(pid_file)))

    def _reap_leftovers(self):
        """Never let a deliberate leak outlive the test that proved it."""
        for pid_file in [self.pid_file, *self._attempt_pid_files]:
            pid = self._pid_from(pid_file)
            if pid is not None and process_exists(pid):
                reap_tree(pid)

    @staticmethod
    def _pid_from(pid_file):
        try:
            text = pid_file.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return int(text) if text.isdigit() else None

    def wait_for_grandchild_pid(self, pid_file=None, deadline_seconds=10.0):
        """The pid the grandchild recorded, waited for as an event, or ``None``.

        The pid file is written by the grandchild's interpreter, not by the
        bound that killed the child: on a saturated host that interpreter
        starts after the bound expired, so reading the file the instant a call
        returns asserts that the host scheduled the fork inside the bound.
        Wait for the event, with a hang ceiling for a writer already running;
        a kill that landed before the writer started leaves no pid to claim.
        """
        pid_file = self.pid_file if pid_file is None else pid_file
        deadline = time.time() + deadline_seconds
        while time.time() < deadline:
            pid = self._pid_from(pid_file)
            if pid is not None:
                return pid
            time.sleep(0.05)
        return None

    def run_until_the_grandchild_records_itself(self, run, attempts=3):
        """Return ``(pid, beat)`` the call *run* bounded over, or fail.

        *run* is called with ``(beat, pid_file)`` and must hit its own bound.
        The pid file is an event produced by the grandchild's interpreter, so
        on a saturated host the bound can expire before that fork is
        scheduled: there is no pid to claim, but the experiment also never
        ran, so the assertion would fail on a run where nothing was wrong.
        Re-run the same experiment with the same bound and the same
        assertions -- never a longer bound, which would change the claim.

        Each attempt writes to its own files, so a grandchild from an
        abandoned attempt (a late pid write) cannot be read as this
        attempt's; every attempt's pid file is reaped at cleanup.
        """
        for number in range(attempts):
            if number == 0:
                beat, pid_file = self.beat, self.pid_file
            else:
                beat = self.work / ("heartbeat.attempt-%d.txt" % number)
                pid_file = self.work / ("grandchild.attempt-%d.pid" % number)
                self._attempt_pid_files.append(pid_file)
            run(beat, pid_file)
            pid = self.wait_for_grandchild_pid(pid_file)
            if pid is not None:
                return pid, beat
        self.fail("the bound left no grandchild in %d attempts: it expired "
                  "before the host forked one in every one" % attempts)

    def run_old_bound_until_a_leak_exists(self, attempts=3):
        """Return the ``(pid, beat)`` the old bound leaked, or fail.

        ``run_with_discarded_output`` is bounded from the moment it launches
        bash, and bash must fork the grandchild inside that bound.  On a
        saturated host a process creation can be held past it, so the bound
        expires before the fork exists: there is no leak to observe, but the
        experiment also never ran.  Re-run the same experiment with the same
        bound and the same assertions -- never a longer bound, which would
        change the claim.  A real change to the leak still fails: the pid
        write precedes any kill, and every caller checks liveness on the pid
        that survived.

        Each attempt writes to its own files, so a grandchild from an
        abandoned attempt (a late pid write) cannot be read as this attempt's;
        every attempt's pid file is reaped at cleanup.
        """
        for attempt in range(attempts):
            if attempt == 0:
                beat, pid_file = self.beat, self.pid_file
            else:
                beat = self.work / ("heartbeat.attempt-%d.txt" % attempt)
                pid_file = self.work / ("grandchild.attempt-%d.pid" % attempt)
                self._attempt_pid_files.append(pid_file)
            started = time.time()
            with self.assertRaises(subprocess.TimeoutExpired):
                run_with_discarded_output(
                    [BASH, "-c", self._leak_command(beat, pid_file)],
                    TREE_BOUND_SECONDS)
            self.assertLess(time.time() - started,
                            TREE_BOUND_SECONDS + KILL_SLACK,
                            "the discarded-output call did not return at its bound")
            # The pid file is an event, not a postcondition of the call: the
            # grandchild writes it after its interpreter has started, which on
            # a loaded host is after the bound has already expired.  10s is a
            # hang ceiling for a writer that is already running.
            deadline = time.time() + 10.0
            while time.time() < deadline:
                pid = self._pid_from(pid_file)
                if pid is not None:
                    return pid, beat
                time.sleep(0.05)
        self.fail("the old bound left no grandchild in %d attempts: the %gs "
                  "bound expired before bash forked in every one"
                  % (attempts, TREE_BOUND_SECONDS))

    def wait_for_beat_change(self, beat, before, deadline_seconds=60.0):
        """Wait for the heartbeat to advance past *before*, or return ``None``.

        The heartbeat is an event produced by the leaked grandchild; a fixed
        window asserts that the host scheduled it inside that window, which is
        false on a loaded runner.  Wait for the event, with a hang ceiling.
        """
        deadline = time.time() + deadline_seconds
        while time.time() < deadline:
            text = read_beat(beat)
            if text != before:
                return text
            time.sleep(0.02)
        return None

    def start_child(self):
        """Start the child under the old bound's process handling, no pipes."""
        proc = subprocess.Popen([BASH, "-c", self.command],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        self.addCleanup(self._kill, proc)
        self.assertTrue(wait_for_beat(self.beat),
                        "the grandchild never started, so no control is proven")
        return proc

    @staticmethod
    def _kill(proc):
        if proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass

    # -- the fixture -------------------------------------------------------

    def test_the_child_really_spawns_a_grandchild(self):
        proc = self.start_child()
        pid = self.wait_for_grandchild_pid()
        self.assertIsNotNone(pid, "the grandchild never recorded its pid")
        self.assertNotEqual(pid, proc.pid, "the pid is the child, not a grandchild")
        first = read_beat(self.beat)
        time.sleep(0.4)
        self.assertNotEqual(first, read_beat(self.beat),
                            "the grandchild is not running, so nothing is proven")
        self.assertTrue(process_exists(pid))

    # -- the old bound: a hang --------------------------------------------

    def test_old_bound_hangs_when_the_grandchild_holds_the_pipe(self):
        driver = self.work / "old_bound_driver.py"
        driver.write_text(OLD_BOUND_DRIVER, encoding="utf-8")
        started = time.time()
        result = run_bounded([sys.executable, str(driver), str(TESTS_DIR), BASH,
                              self.command],
                             timeout=DRIVER_BOUND_SECONDS,
                             label="the old-bound driver")
        elapsed = time.time() - started
        self.assertIn("READY", result.stdout,
                      "the driver never started its child:\n" + result.stderr)
        if os.name == "nt":
            self.assertNotIn("DONE", result.stdout,
                             "the old bound returned on this platform in %.1fs; "
                             "the hang this module exists for did not reproduce"
                             % elapsed)
            self.assertEqual(result.returncode, -9,
                             "the driver was expected to outlive its outer bound")
            self.assertGreaterEqual(elapsed, DRIVER_BOUND_SECONDS - 1,
                                    "the driver returned early; it did not hang")
        else:
            # The stdlib's POSIX handler calls ``wait()`` after killing the
            # direct child, so the call returns at its bound instead of
            # blocking in ``communicate()``.  The hang is the Windows handler's
            # behaviour; on POSIX the leak below is the observable defect, and
            # this asserts that the bound really did expire and return.
            self.assertIn("EXPIRED", result.stdout)
            self.assertIn("DONE", result.stdout)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertLess(elapsed, DRIVER_BOUND_SECONDS,
                            "the old bound did not return at its own bound")

    # -- the old bound: a leak --------------------------------------------

    def test_old_bound_leaks_the_grandchild_when_output_is_discarded(self):
        pid, beat = self.run_old_bound_until_a_leak_exists()
        self.assertTrue(process_exists(pid),
                        "the grandchild is gone; the leak this module names did "
                        "not reproduce")
        before = read_beat(beat)
        self.assertIsNotNone(self.wait_for_beat_change(beat, before),
                             "the leaked grandchild is not running")

    def test_old_bound_leak_is_a_live_process_and_not_a_stale_pid(self):
        pid, _beat = self.run_old_bound_until_a_leak_exists()
        self.assertTrue(process_exists(pid),
                        "a pid that no longer exists proves nothing about a leak")
        reap_tree(pid)
        self.assertTrue(
            wait_for_exit(pid),
            "the control could not reclaim the tree it leaked")

    # -- the new bound: the tree goes -------------------------------------

    def test_new_bound_returns_within_its_bound(self):
        started = time.time()
        result = run_bounded([BASH, "-c", self.command],
                             timeout=TREE_BOUND_SECONDS,
                             label="bash spawning a grandchild that holds stdout")
        elapsed = time.time() - started
        self.assertLess(elapsed, TREE_BOUND_SECONDS + KILL_SLACK,
                        "run_bounded did not return inside its bound")
        self.assertEqual(result.returncode, -9)

    def test_new_bound_kills_the_tree_the_old_bound_leaked(self):
        def killed(beat, pid_file):
            result = run_bounded([BASH, "-c", self._leak_command(beat, pid_file)],
                                 timeout=TREE_BOUND_SECONDS,
                                 label="bash spawning a grandchild that holds stdout")
            self.assertEqual(result.returncode, -9)

        pid, beat = self.run_until_the_grandchild_records_itself(killed)
        self.assertTrue(wait_for_exit(pid),
                        "the grandchild outlived the bound that killed its tree")
        before = read_beat(beat)
        time.sleep(0.6)
        self.assertEqual(before, read_beat(beat),
                         "the heartbeat still advances: the tree is alive")

    def test_new_bound_reports_the_kill_with_a_marker(self):
        result = run_bounded([BASH, "-c", self.command],
                             timeout=TREE_BOUND_SECONDS, label="the tree control")
        self.assertIn("<run_bounded:", result.stderr)
        self.assertIn("the tree control", result.stderr)
        self.assertIn("killed after %gs" % TREE_BOUND_SECONDS, result.stderr)

    def test_run_required_names_the_timeout_instead_of_hanging(self):
        def hanging(beat, pid_file):
            with self.assertRaises(BoundedCommandTimeout) as caught:
                run_required([BASH, "-c", self._leak_command(beat, pid_file)],
                             timeout=TREE_BOUND_SECONDS, label="the tree control")
            message = str(caught.exception)
            self.assertIn("the tree control", message)
            self.assertIn("did not finish", message)

        pid, _beat = self.run_until_the_grandchild_records_itself(hanging)
        self.assertTrue(wait_for_exit(pid), "run_required left the tree behind")


if __name__ == "__main__":
    unittest.main()
