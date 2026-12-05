"""Negative controls for bounded test subprocesses, plus the tree-wide contract.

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

It also carries the standing contract for the whole test tree, in two rules.
First, every ``tests/test_*.py`` module is scanned by AST, and a
``subprocess.run`` / ``call`` / ``check_call`` / ``check_output`` without a
``timeout=`` fails this module by ``file:line``.  The contract used to name five
modules, so the class could come back one module at a time; it now reads the
tree.

Second -- because a bound that does not reap the child's tree is the same
defect one layer down -- a *timed* call is admissible only against a child that
cannot spawn.  The scan resolves the program from the argv it can see (a
literal, a name assigned in an enclosing scope, ``shutil.which("bash")``,
``sys.executable``) and fails on a shell, an interpreter, a compiler driver or
a runtime, naming the helper to use instead.  A child the scanner cannot prove
is a leaf must carry a ``# bounds: leaf <program> - <reason>`` declaration on
the line above the call, and that reason has to say the child cannot spawn: a
declaration on a program that spawns fails, and one left behind by a deleted
call is reported as stray.  There is no list of sites to maintain -- the rule is
the command shape, plus the declarations that travel with the calls they
excuse.

``tests/test_c100_subprocess_tree_bound.py`` is the control for the second
rule: it measures the hang and the leak on a real grandchild, and the same
child under ``run_bounded``.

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


# ---------------------------------------------------------------------------
# The tree-wide contract
# ---------------------------------------------------------------------------

TESTS_DIR = pathlib.Path(__file__).resolve().parent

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

#: Every module matching this glob is scanned.  It is a glob over the tree, not
#: a list of modules: a new test module is covered the moment it lands.
TEST_MODULES_GLOB = "test_*.py"

_UNBOUNDED_METHODS = ("run", "call", "check_call", "check_output")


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
        if name.rsplit(".", 1)[1] not in _UNBOUNDED_METHODS:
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

#: Direct, timed ``subprocess`` calls left against a program that can spawn.
#: This is a ratchet, not a measurement: it was 51 when the class was closed
#: (every bash, python, cargo, node, compiler and product-binary child that
#: captures output in the tree), and the only
#: admissible value is zero.  A new tree-spawning child must go through
#: ``run_bounded``/``run_required`` or this fails with its file and line.
DIRECT_TREE_SITES = 0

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


def timed_direct_sites(path: pathlib.Path):
    """Every direct, timed ``subprocess`` call in *path*, with its verdict.

    A call that already goes through ``run_bounded``/``run_required`` is not a
    ``subprocess.run`` and is never seen here: the only admissible direct call
    is one whose child is a single image, either a known leaf program or a
    child declared with ``# bounds: leaf`` and a reason.
    """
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
        if method not in _UNBOUNDED_METHODS:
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
    return sites


def scan_timed_sites(root=None):
    """Map every ``test_*.py`` module to its direct, timed subprocess calls."""
    root = pathlib.Path(root or TESTS_DIR)
    return {path.name: timed_direct_sites(path)
            for path in sorted(root.glob(TEST_MODULES_GLOB))}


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


def stray_directives(path: pathlib.Path):
    """Line numbers of ``# bounds: leaf`` markers that excuse no timed call.

    A marker is attached when its comment block ends on the line of a timed
    call, so a declaration left behind by a deleted call is reported instead of
    silently excusing the next site.
    """
    source = path.read_text(encoding="utf-8-sig")
    call_lines = {site.line for site in timed_direct_sites(path)}
    stray = []
    for block in _comment_blocks(source):
        marker = [line for line, text in block if LEAF_DIRECTIVE in text]
        if not marker:
            continue
        last = block[-1][0]
        if last in call_lines or last + 1 in call_lines:
            continue
        stray.append(marker[0])
    return stray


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
    Measurement("test_c100_acceptance_run_script.py", "CHILD_TIMEOUT_SECONDS", 1, 0.18, 0.27, 30),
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
    Measurement("test_mint_guest_preflight.py", "CHILD_TIMEOUT_SECONDS", 1, 1.32, 1.77, 30),
    Measurement("test_register_classic_preview.py", "CHILD_TIMEOUT_SECONDS", 1, 0.77, 1.28, 30),
    Measurement("test_shell_scaffold.py", "CHILD_TIMEOUT_SECONDS", 2, 0.75, 0.89, 30),
)

#: The 42 sites this change bounded, at the tip it was written: 56 unbounded
#: sites in 31 modules, 14 fixed in #1124's five modules, 42 left here.
CONVERTED_SITES = 42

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
    """The contract over every ``tests/test_*.py``, not five named modules."""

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

    def test_scanner_flags_a_synthetic_unbounded_call(self):
        sample = self.write("synthetic_unbounded.py",
                            "import subprocess\n"
                            "def probe():\n"
                            "    return subprocess.run(['true'])\n")
        self.assertEqual(unbounded_subprocess_sites(sample), [(3, "subprocess.run")])

    def test_scanner_accepts_a_bounded_call(self):
        sample = self.write("synthetic_bounded.py",
                            "import subprocess\n"
                            "def probe():\n"
                            "    return subprocess.run(['true'], timeout=5)\n")
        self.assertEqual(unbounded_subprocess_sites(sample), [])

    def test_scanner_reads_a_module_that_starts_with_a_byte_order_mark(self):
        sample = self.write("synthetic_bom.py",
                            '"""Byte-order-marked module."""\n'
                            "import subprocess\n"
                            "subprocess.check_output(['git', 'status'])\n",
                            bom=True)
        self.assertEqual(unbounded_subprocess_sites(sample),
                         [(3, "subprocess.check_output")])

    def test_scanner_sees_an_imported_alias(self):
        sample = self.write("synthetic_alias.py",
                            "from subprocess import check_call as run_it\n"
                            "run_it(['true'])\n")
        self.assertEqual(unbounded_subprocess_sites(sample),
                         [(2, "subprocess.check_call")])

    def test_scanner_ignores_popen_and_lifecycle_calls(self):
        sample = self.write("synthetic_popen.py",
                            "import subprocess\n"
                            "proc = subprocess.Popen(['true'])\n"
                            "proc.wait(timeout=5)\n")
        self.assertEqual(unbounded_subprocess_sites(sample), [])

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
        for path in sorted(TESTS_DIR.glob(TEST_MODULES_GLOB)):
            lines = stray_directives(path)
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
        sample = self.write("synthetic_bash.py",
                            "import subprocess\n"
                            "subprocess.run(['bash', '-c', 'true'], timeout=30)\n")
        sites = timed_direct_sites(sample)
        self.assertEqual([(site.line, site.verdict) for site in sites],
                         [(2, "tree")])
        self.assertIn("run_bounded()", tree_bound_offenders({"synthetic_bash.py": sites})[0])

    def test_scanner_flags_the_interpreter_with_a_timeout(self):
        sample = self.write("synthetic_python.py",
                            "import subprocess, sys\n"
                            "subprocess.run([sys.executable, '-c', 'pass'], timeout=30)\n")
        self.assertEqual([site.verdict for site in timed_direct_sites(sample)], ["tree"])

    def test_scanner_flags_a_compiler_driver_with_a_timeout(self):
        sample = self.write("synthetic_compiler.py",
                            "import subprocess\n"
                            "subprocess.run(['g++', '-c', 'a.cpp'], timeout=30)\n")
        self.assertEqual([site.verdict for site in timed_direct_sites(sample)], ["tree"])

    def test_scanner_follows_a_local_argv_variable(self):
        sample = self.write("synthetic_local_argv.py",
                            "import subprocess\n"
                            "def probe():\n"
                            "    command = ['bash', '-c', 'true']\n"
                            "    return subprocess.run(command, timeout=30)\n")
        self.assertEqual([site.verdict for site in timed_direct_sites(sample)], ["tree"])

    def test_scanner_follows_a_concatenated_argv(self):
        sample = self.write("synthetic_binop_argv.py",
                            "import subprocess\n"
                            "subprocess.run(['bash'] + ['-c', 'true'], timeout=30)\n")
        self.assertEqual([site.verdict for site in timed_direct_sites(sample)], ["tree"])

    def test_scanner_resolves_a_shell_constant_found_by_which(self):
        sample = self.write("synthetic_which.py",
                            "import shutil, subprocess\n"
                            "BASH = shutil.which('bash')\n"
                            "subprocess.run([BASH, '-c', 'true'], timeout=30)\n")
        self.assertEqual([site.verdict for site in timed_direct_sites(sample)], ["tree"])

    def test_scanner_accepts_a_known_leaf_program(self):
        sample = self.write("synthetic_git.py",
                            "import subprocess\n"
                            "subprocess.run(['git', 'ls-tree', 'HEAD'], timeout=30)\n")
        self.assertEqual([site.verdict for site in timed_direct_sites(sample)],
                         ["known-leaf"])

    def test_scanner_requires_a_declaration_for_an_unprovable_child(self):
        sample = self.write("synthetic_unproven.py",
                            "import subprocess\n"
                            "def probe(binary):\n"
                            "    return subprocess.run([str(binary)], timeout=30)\n")
        sites = timed_direct_sites(sample)
        self.assertEqual([site.verdict for site in sites], ["undeclared"])
        offenders = tree_bound_offenders({"synthetic_unproven.py": sites})
        self.assertIn("cannot prove this child is a leaf", offenders[0])

    def test_scanner_accepts_a_declared_leaf_child(self):
        sample = self.write(
            "synthetic_declared.py",
            "import subprocess\n"
            "def probe(binary):\n"
            "    # bounds: leaf qtest - the compiled QTest probe cannot spawn: its\n"
            "    # source is fixed in this module and has no process-creation call.\n"
            "    return subprocess.run([str(binary), '-o', 'r.txt'], timeout=30)\n")
        self.assertEqual([site.verdict for site in timed_direct_sites(sample)],
                         ["declared-leaf"])
        self.assertEqual(tree_bound_offenders({"synthetic_declared.py":
                                               timed_direct_sites(sample)}), [])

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
        sample = self.write(
            "synthetic_lying.py",
            "import subprocess\n"
            "# bounds: leaf bash - bash cannot spawn here because the command is\n"
            "# short and the test is in a hurry, which is not a property of bash.\n"
            "subprocess.run(['bash', '-c', 'true'], timeout=30)\n")
        sites = timed_direct_sites(sample)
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
