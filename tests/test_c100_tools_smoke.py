"""Smoke contract over every hand-run tool under ``tools/``.

PR #946 counted 84 scripts under ``tools/``; 22 of them were run by hand and
never by a workflow.  A hand-run tool that has rotted (an import that moved,
a syntax error from a careless edit) is worse than no tool: someone reaches
for it at the worst moment and it fails.  Nothing in the suite checked that a
tool even parses.

This module is the check, and it is deliberately cheap:

* every git-tracked ``.py`` under ``tools/`` is compiled in memory with
  ``compile(source, path, "exec")`` -- never imported, never executed, so no
  side effect and no missing optional dependency can fail it;
* every git-tracked ``.sh`` under ``tools/`` is parsed with ``bash -n`` --
  never run.  A CRLF script is rejected outright: GNU bash (the Linux target)
  cannot parse one, while MSYS bash quietly accepts it, so relying on the
  host's bash would make the gate pass on Windows and fail in CI;
* a Python tool is *guarded* when it has a top-level
  ``if __name__ == "__main__":`` block, and *imported* when a test module
  imports it.  A tool with neither is dead weight: nobody calls it and
  nothing tests it.  Those are printed as a table, not treated as failures,
  because "hand-run only" is a judgement call.  ``__init__.py`` package
  markers are compiled but never judged, since a package marker is not a
  runnable tool.

Only two things fail this contract: a Python tool that will not compile, and
a shell tool that will not parse.  Files under a directory named
``fixtures`` and files git does not track are skipped -- fixtures are
deliberately broken, and untracked files are not part of the tree.

Run directly for the report table::

    python tests/test_c100_tools_smoke.py

Run as a test::

    python -m unittest tests.test_c100_tools_smoke -v
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
import codecs
import functools
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]

# Measured max for one bounded child at this tip: 1.9 s for a single
# `bash -n`, 2.2 s for the git-init fixture, 16.98 s for the whole
# every-tracked-tool sweep (3 runs each, loaded host, 2026-12-04).  The bound
# applies per child, so 60 s leaves ~30x headroom on the slowest one.
TOOL_TIMEOUT_SECONDS = 60

# Every tool tree the contract covers.  ``tools/qa`` is already inside
# ``tools``; it is named explicitly because the contract is stated over both.
TOOL_ROOTS = ("tools", "tools/qa")
SKIP_DIR_NAMES = frozenset({"fixtures", "__pycache__", ".git"})
PYTHON_SUFFIX = ".py"
SHELL_SUFFIX = ".sh"


# ---------------------------------------------------------------------------
# discovery
# ---------------------------------------------------------------------------

def git_tracked(root, tool_roots=TOOL_ROOTS):
    """Repo-relative POSIX paths git tracks under the tool roots.

    Untracked scratch files are not part of the tree and must not fail a
    gate that every developer runs.
    """
    try:
        completed = run_required(
            ["git", "-C", str(root), "ls-files", "-z", "--", *tool_roots],
            TOOL_TIMEOUT_SECONDS,
            label="git ls-files under the tool roots",
            text=False,
        )
    except FileNotFoundError as error:
        raise RuntimeError(
            "the tools smoke contract needs git on PATH to know what is tracked"
        ) from error
    if completed.returncode != 0:
        detail = (completed.stderr or b"").decode("utf-8", "replace").strip()
        raise RuntimeError(f"git ls-files failed in {root}: {detail}")
    return {
        name
        for name in completed.stdout.decode("utf-8").split("\0")
        if name
    }


def discover(root=ROOT, tracked=None, tool_roots=TOOL_ROOTS):
    """Return the sorted tracked ``.py``/``.sh`` tools under the tool roots.

    ``tracked`` may be supplied to keep fixture trees independent of git;
    when it is ``None`` the real index is consulted.
    """
    root = Path(root).resolve()
    if tracked is None:
        tracked = git_tracked(root, tool_roots)
    else:
        tracked = {str(name) for name in tracked}

    found = []
    for tool_root in tool_roots:
        base = root / tool_root
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(
                name for name in dirnames if name not in SKIP_DIR_NAMES
            )
            for name in sorted(filenames):
                if not name.endswith((PYTHON_SUFFIX, SHELL_SUFFIX)):
                    continue
                path = Path(dirpath) / name
                relative = path.relative_to(root).as_posix()
                if relative not in tracked:
                    continue
                found.append(relative)
    return sorted(set(found))


# ---------------------------------------------------------------------------
# per-file checks
# ---------------------------------------------------------------------------

def compile_python(path):
    """Compile a tool in memory.

    Returns ``(True, "")`` or ``(False, reason)``.  The source is read as
    bytes so a PEP 263 coding cookie, a UTF-8 BOM and a bad encoding behave
    exactly as they would at import time.  Nothing is imported and nothing is
    executed.
    """
    try:
        source = Path(path).read_bytes()
    except OSError as error:
        return False, f"unreadable: {error}"
    return compile_source(source, path)


def compile_source(source, path):
    """Compile ``source`` (bytes or str) without importing it."""
    try:
        compile(source, str(path), "exec")
    except SyntaxError as error:
        line = f" line {error.lineno}" if error.lineno else ""
        return False, f"SyntaxError at{line}: {error.msg}"
    except (ValueError, TypeError) as error:  # NUL bytes, bad coding cookie
        return False, f"{type(error).__name__}: {error}"
    return True, ""


def has_main_guard(source):
    """True when the module has a top-level ``if __name__ == "__main__":``.

    ``source`` may be bytes: a UTF-8 BOM is legal at import time and must not
    hide the guard from this check.
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return False
    for node in tree.body:
        if not isinstance(node, ast.If):
            continue
        test = node.test
        if not isinstance(test, ast.Compare):
            continue
        if not isinstance(test.left, ast.Name) or test.left.id != "__name__":
            continue
        if len(test.comparators) != 1:
            continue
        comparator = test.comparators[0]
        if isinstance(comparator, ast.Constant) and comparator.value == "__main__":
            return True
    return False


def shell_parses(path):
    """Return ``(True, "")`` when GNU bash can parse the script.

    ``bash -n`` runs on the bytes as committed and the script is never
    executed.  A CRLF script is rejected outright: MSYS bash tolerates CRLF
    and GNU bash does not, so without this check the gate would pass on a
    Windows host and fail in Linux CI -- and the script would die on the
    Linux guest it was written for with ``syntax error near unexpected token
    `$'{\\r'``.
    """
    try:
        raw = Path(path).read_bytes()
    except OSError as error:
        return False, f"unreadable: {error}"
    if b"\r\n" in raw:
        return False, (
            "CRLF line endings: GNU bash cannot parse this script "
            "(commit it with LF)"
        )
    completed = run_required(
        ["bash", "-n", Path(path).as_posix()],
        TOOL_TIMEOUT_SECONDS,
        label="bash -n " + Path(path).as_posix(),
    )
    if completed.returncode == 0:
        return True, ""
    detail = (completed.stderr or completed.stdout or "").strip()
    return False, detail.splitlines()[0] if detail else "bash -n failed"


# ---------------------------------------------------------------------------
# test-module imports
# ---------------------------------------------------------------------------

def _is_test_module(path):
    name = path.name
    return (
        name.startswith("test_")
        or name.endswith("_test.py")
        or name.endswith("_tests.py")
    )


def git_tracked_all(root):
    """Every repo-relative POSIX path git tracks, or ``None`` if not a checkout.

    ``test_imports`` scans the set this module documents -- the files git
    tracks -- and this is how it asks for that set.  Walking the filesystem
    instead reads whatever untracked files happen to be sitting in the
    directory: this working tree carried 39,410 untracked ``scratch/``
    scripts, 40,328 test-named modules in total where the index holds 643,
    and reading them costs ~46 ms each inside one ``setUpClass``.

    ``None`` means *``root`` is not the top of a git checkout* (no ``.git``
    directory or ``.git`` file), which is the normal case for the fixture
    trees these tests build in ``tempfile.TemporaryDirectory()``.  The caller
    then walks with the ``SKIP_DIR_NAMES`` pruning ``discover`` documents.
    A checkout whose ``git ls-files`` fails is *not* silently downgraded to a
    walk: that would scan a different set than the one the report claims.
    """
    root = Path(root)
    if not (root / ".git").exists():
        return None
    try:
        completed = run_required(
            ["git", "-C", str(root), "ls-files", "-z"],
            TOOL_TIMEOUT_SECONDS,
            label="git ls-files for the test-import scan",
            text=False,
        )
    except FileNotFoundError as error:
        raise RuntimeError(
            "the tools smoke contract needs git on PATH to know what is tracked"
        ) from error
    if completed.returncode != 0:
        detail = (completed.stderr or b"").decode("utf-8", "replace").strip()
        raise RuntimeError(f"git ls-files failed in {root}: {detail}")
    return frozenset(
        name for name in completed.stdout.decode("utf-8").split("\0") if name
    )


def _candidate_test_modules(root):
    """The ``.py`` files the import scan reads: tracked ones, else a walk.

    Yields ``(path, package_parts)``.  Tracked paths come from the index, so
    an untracked ``scratch/`` tree of any size costs one ``git ls-files``
    instead of a read per file.  A tree that is not a checkout keeps the
    filesystem walk, with the same ``SKIP_DIR_NAMES`` pruning ``discover``
    applies, because fixture trees are not repositories.
    """
    tracked = git_tracked_all(root)
    if tracked is not None:
        for relative in sorted(tracked):
            if not relative.endswith(PYTHON_SUFFIX):
                continue
            parts = Path(relative).parts
            if any(part in SKIP_DIR_NAMES for part in parts):
                continue
            path = root / relative
            if not _is_test_module(path):
                continue
            yield path, parts[:-1]
        return
    for path in root.rglob("*.py"):
        relative = path.relative_to(root)
        if any(part in SKIP_DIR_NAMES for part in relative.parts):
            continue
        if not _is_test_module(path):
            continue
        yield path, relative.parts[:-1]


@functools.lru_cache(maxsize=None)
def test_imports(root=ROOT, stems=None):
    """Dotted names every test module imports.

    ``from tools.qa import canopy_release_gate`` contributes both
    ``tools.qa`` and ``tools.qa.canopy_release_gate``; ``from
    tools.qa.gate import x`` contributes ``tools.qa.gate``.  Relative
    imports are resolved against the importing file's package so a test that
    does ``from . import helper`` is not silently ignored.

    Only git-tracked test modules are read, which is the set the module
    docstring promises: an untracked file is not part of the tree and cannot
    decide whether a tool is dead weight.  In a checkout the candidate list
    comes from ``git ls-files``; in a fixture tree that is not a repository
    it comes from a filesystem walk pruned by ``SKIP_DIR_NAMES``.

    ``stems`` is a cheap prefilter: when supplied, a test module is parsed
    only if its bytes mention ``tools`` or one of those module names.  Any
    import of a tool matches one of the two by construction, so the filter
    cannot hide an import; it just skips the rest of the test modules
    in the repository.

    Cached per tree: the tree does not change while one test run is in
    progress.
    """
    root = Path(root).resolve()
    matcher = None
    if stems:
        pattern = b"|".join(
            re.escape(str(stem).encode("utf-8")) for stem in sorted(set(stems)) if stem
        )
        if pattern:
            matcher = re.compile(pattern)
    names = set()
    for path, package in _candidate_test_modules(root):
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if matcher is not None and b"tools" not in raw and matcher.search(raw) is None:
            continue
        try:
            tree = ast.parse(raw)
        except (SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
                continue
            if not isinstance(node, ast.ImportFrom):
                continue
            if node.level:
                base = list(package)
                drop = node.level - 1
                if drop:
                    base = base[:-drop] if drop <= len(base) else []
                module_parts = base + (node.module.split(".") if node.module else [])
            else:
                module_parts = node.module.split(".") if node.module else []
            if not module_parts:
                continue
            names.add(".".join(module_parts))
            for alias in node.names:
                if alias.name != "*":
                    names.add(".".join(module_parts + [alias.name]))
    return frozenset(names)


def module_path(relative):
    """Dotted module path for a repo-relative tool path."""
    parts = Path(relative).with_suffix("").parts
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def is_imported(relative, imports, stems):
    """True when a test module imports this tool.

    The exact dotted path is the strong signal.  A bare top-level name
    (``import build_dev_artifact``) is accepted only when exactly one
    discovered tool carries that stem, so a generic name cannot mask a real
    orphan.
    """
    dotted = module_path(relative)
    if dotted in imports:
        return True
    stem = Path(relative).stem
    return stems.get(stem) == relative and stem in imports


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

def is_package_marker(relative):
    """True for ``__init__.py``: a package marker, not a hand-run tool."""
    return Path(relative).name == "__init__.py"


@dataclass(frozen=True)
class Report:
    discovered_python: int
    discovered_shell: int
    compiled: int
    shell_checked: int
    guarded_names: frozenset = frozenset()
    imported_names: frozenset = frozenset()
    neither_names: frozenset = frozenset()
    package_markers: frozenset = frozenset()
    failures: tuple = ()
    skipped_fixtures: tuple = ()

    @property
    def guarded(self):
        return len(self.guarded_names)

    @property
    def imported(self):
        return len(self.imported_names)

    @property
    def neither(self):
        return tuple(sorted(self.neither_names))

    @property
    def classified(self):
        """Every compiled python tool: guarded, imported, neither, or a marker."""
        return (
            self.guarded_names
            | self.imported_names
            | self.neither_names
            | self.package_markers
        )

    @property
    def python_failures(self):
        return tuple(item for item in self.failures if item[0].endswith(PYTHON_SUFFIX))

    @property
    def shell_failures(self):
        return tuple(item for item in self.failures if item[0].endswith(SHELL_SUFFIX))

    @property
    def ok(self):
        return not self.failures


def build_report(root=ROOT, tracked=None):
    """Compile, parse and classify every discovered tool."""
    root = Path(root).resolve()
    if tracked is None:
        tracked = git_tracked(root)
    else:
        tracked = {str(name) for name in tracked}

    tools = discover(root, tracked=tracked)

    stems = {}
    for relative in tools:
        if relative.endswith(PYTHON_SUFFIX):
            stems.setdefault(Path(relative).stem, relative)
    imports = test_imports(root, tuple(stems))

    compiled = shell_checked = 0
    guarded_names = set()
    imported_names = set()
    neither_names = set()
    package_markers = set()
    failures = []
    for relative in tools:
        path = root / relative
        if relative.endswith(PYTHON_SUFFIX):
            ok, reason = compile_python(path)
            if not ok:
                failures.append((relative, reason))
                continue
            compiled += 1
            try:
                source = path.read_bytes()
            except OSError as error:
                failures.append((relative, f"unreadable: {error}"))
                continue
            has_guard = has_main_guard(source)
            by_test = is_imported(relative, imports, stems)
            if has_guard:
                guarded_names.add(relative)
            if by_test:
                imported_names.add(relative)
            if not has_guard and not by_test:
                if is_package_marker(relative):
                    package_markers.add(relative)
                else:
                    neither_names.add(relative)
        else:
            ok, reason = shell_parses(path)
            if not ok:
                failures.append((relative, reason))
                continue
            shell_checked += 1

    skipped = _fixture_files(root, tracked)
    return Report(
        discovered_python=sum(1 for name in tools if name.endswith(PYTHON_SUFFIX)),
        discovered_shell=sum(1 for name in tools if name.endswith(SHELL_SUFFIX)),
        compiled=compiled,
        shell_checked=shell_checked,
        guarded_names=frozenset(guarded_names),
        imported_names=frozenset(imported_names),
        neither_names=frozenset(neither_names),
        package_markers=frozenset(package_markers),
        failures=tuple(sorted(failures)),
        skipped_fixtures=tuple(sorted(skipped)),
    )


def _fixture_files(root, tracked):
    """Tracked tool scripts that discovery deliberately skips."""
    skipped = []
    for relative in tracked:
        if not relative.endswith((PYTHON_SUFFIX, SHELL_SUFFIX)):
            continue
        if not relative.startswith("tools/"):
            continue
        if any(part in SKIP_DIR_NAMES for part in Path(relative).parts):
            skipped.append(relative)
    return skipped


def format_report(report):
    lines = [
        "tools smoke contract",
        f"  discovered     : {report.discovered_python + report.discovered_shell}"
        f" ({report.discovered_python} python, {report.discovered_shell} shell)",
        f"  compiled       : {report.compiled}",
        f"  guarded        : {report.guarded}",
        f"  imported by test: {report.imported}",
        f"  shell checked  : {report.shell_checked}",
        f"  neither        : {len(report.neither)}",
    ]
    if report.package_markers:
        lines.append(f"  package markers: {len(report.package_markers)}")
    if report.skipped_fixtures:
        lines.append(f"  fixtures skipped: {len(report.skipped_fixtures)}")
    if report.neither:
        lines.append("  neither a __main__ guard nor a test import:")
        lines.extend(f"    {name}" for name in report.neither)
    if report.failures:
        lines.append("  FAILURES:")
        lines.extend(f"    {name}: {reason}" for name, reason in report.failures)
    return "\n".join(lines)


def main():
    report = build_report(ROOT)
    print(format_report(report))
    if report.python_failures:
        print(f"FAIL: {len(report.python_failures)} python tool(s) do not compile", file=sys.stderr)
    if report.shell_failures:
        print(f"FAIL: {len(report.shell_failures)} shell tool(s) do not parse", file=sys.stderr)
    return 0 if report.ok else 1


# ---------------------------------------------------------------------------
# fixture helpers
# ---------------------------------------------------------------------------

GOOD_TOOL = '''"""A tool that compiles."""
def main():
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
'''

BAD_TOOL = '''"""A tool with a syntax error."""
def main(
    return 0
'''

GOOD_SHELL = '''#!/usr/bin/env bash
set -euo pipefail
echo ok
'''

BAD_SHELL = '''#!/usr/bin/env bash
if [ -z "$1" ]; then
  echo missing
'''


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _write_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class _FixtureTree(unittest.TestCase):
    """Temporary tree with the same ``tools/`` shape discovery expects."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()

    def tearDown(self):
        self._tmp.cleanup()

    def track(self, *relatives):
        return {Path(name).as_posix() for name in relatives}


# ---------------------------------------------------------------------------
# the contract
# ---------------------------------------------------------------------------

class PythonToolCompilationTests(_FixtureTree):

    def test_python_tool_that_compiles_is_accepted(self):
        _write(self.root / "tools/ok_tool.py", GOOD_TOOL)
        report = build_report(self.root, tracked=self.track("tools/ok_tool.py"))
        self.assertEqual(report.discovered_python, 1)
        self.assertEqual(report.compiled, 1)
        self.assertEqual(report.failures, ())

    def test_python_tool_that_does_not_compile_fails(self):
        _write(self.root / "tools/rotted_tool.py", BAD_TOOL)
        report = build_report(self.root, tracked=self.track("tools/rotted_tool.py"))
        self.assertEqual(report.discovered_python, 1)
        self.assertEqual(report.compiled, 0)
        self.assertFalse(report.ok)
        self.assertEqual(len(report.python_failures), 1)
        self.assertIn("rotted_tool.py", report.python_failures[0][0])
        self.assertIn("SyntaxError", report.python_failures[0][1])

    def test_compilation_does_not_execute_the_tool(self):
        marker = self.root / "executed"
        _write(
            self.root / "tools/side_effect.py",
            "from pathlib import Path\n"
            f"Path({str(marker)!r}).write_text('ran')\n"
            "def main():\n"
            "    return 0\n",
        )
        report = build_report(self.root, tracked=self.track("tools/side_effect.py"))
        self.assertEqual(report.compiled, 1)
        self.assertFalse(marker.exists(), "compile() must not execute the module")

    def test_missing_optional_dependency_cannot_fail_compilation(self):
        _write(
            self.root / "tools/needs_optional.py",
            "import canopy_optional_dependency_that_does_not_exist\n"
            "def main():\n"
            "    return 0\n",
        )
        report = build_report(self.root, tracked=self.track("tools/needs_optional.py"))
        self.assertEqual(report.compiled, 1)
        self.assertEqual(report.failures, ())


class ShellToolParsingTests(_FixtureTree):

    def test_shell_tool_that_parses_is_checked(self):
        _write(self.root / "tools/ok.sh", GOOD_SHELL)
        report = build_report(self.root, tracked=self.track("tools/ok.sh"))
        self.assertEqual(report.discovered_shell, 1)
        self.assertEqual(report.shell_checked, 1)
        self.assertEqual(report.failures, ())

    def test_shell_tool_that_does_not_parse_fails(self):
        _write(self.root / "tools/rotten.sh", BAD_SHELL)
        report = build_report(self.root, tracked=self.track("tools/rotten.sh"))
        self.assertEqual(report.discovered_shell, 1)
        self.assertEqual(report.shell_checked, 0)
        self.assertFalse(report.ok)
        self.assertEqual(len(report.shell_failures), 1)
        self.assertIn("rotten.sh", report.shell_failures[0][0])

    def test_shell_tool_is_parsed_but_not_run(self):
        marker = self.root / "ran"
        _write(
            self.root / "tools/never_run.sh",
            "#!/usr/bin/env bash\n" f"touch {marker.as_posix()}\n",
        )
        report = build_report(self.root, tracked=self.track("tools/never_run.sh"))
        self.assertEqual(report.shell_checked, 1)
        self.assertFalse(marker.exists(), "bash -n must not execute the script")

    def test_crlf_shell_tool_is_rejected(self):
        # MSYS bash tolerates CRLF and GNU bash does not; the gate must not
        # depend on which host runs it, and the script would fail on the
        # Linux target anyway.
        _write_bytes(
            self.root / "tools/crlf.sh", GOOD_SHELL.replace("\n", "\r\n").encode()
        )
        report = build_report(self.root, tracked=self.track("tools/crlf.sh"))
        self.assertEqual(report.shell_checked, 0)
        self.assertEqual(len(report.shell_failures), 1)
        self.assertIn("CRLF", report.shell_failures[0][1])

    def test_crlf_python_tool_still_compiles(self):
        # Python accepts CRLF, so only the shell check rejects it.
        _write_bytes(
            self.root / "tools/crlf_tool.py",
            GOOD_TOOL.replace("\n", "\r\n").encode(),
        )
        report = build_report(self.root, tracked=self.track("tools/crlf_tool.py"))
        self.assertEqual(report.compiled, 1)
        self.assertEqual(report.guarded, 1)
        self.assertEqual(report.failures, ())


class DiscoveryTests(_FixtureTree):

    def test_fixtures_directory_is_skipped(self):
        _write(self.root / "tools/fixtures/broken.py", BAD_TOOL)
        _write(self.root / "tools/fixtures/broken.sh", BAD_SHELL)
        _write(self.root / "tools/real.py", GOOD_TOOL)
        tracked = self.track(
            "tools/fixtures/broken.py",
            "tools/fixtures/broken.sh",
            "tools/real.py",
        )
        self.assertEqual(discover(self.root, tracked=tracked), ["tools/real.py"])
        report = build_report(self.root, tracked=tracked)
        self.assertEqual(report.discovered_python, 1)
        self.assertEqual(report.discovered_shell, 0)
        self.assertEqual(report.failures, ())
        self.assertIn("tools/fixtures/broken.py", report.skipped_fixtures)

    def test_untracked_file_is_skipped(self):
        _write(self.root / "tools/kept.py", GOOD_TOOL)
        _write(self.root / "tools/untracked.py", BAD_TOOL)
        run_required(["git", "init", "-q", str(self.root)],
                     TOOL_TIMEOUT_SECONDS, label="git init fixture")
        run_required(
            ["git", "-C", str(self.root), "add", "tools/kept.py"],
            TOOL_TIMEOUT_SECONDS, label="git add fixture",
        )
        tracked = git_tracked(self.root)
        self.assertEqual(tracked, {"tools/kept.py"})
        self.assertEqual(discover(self.root), ["tools/kept.py"])
        report = build_report(self.root)
        self.assertEqual(report.discovered_python, 1)
        self.assertEqual(report.failures, ())

    def test_only_python_and_shell_files_are_discovered(self):
        _write(self.root / "tools/notes.md", "not a tool\n")
        _write(self.root / "tools/helper.pyc", "not source\n")
        _write(self.root / "tools/ok.sh", GOOD_SHELL)
        tracked = self.track("tools/notes.md", "tools/helper.pyc", "tools/ok.sh")
        self.assertEqual(discover(self.root, tracked=tracked), ["tools/ok.sh"])


class GuardAndImportTests(_FixtureTree):

    def test_main_guard_is_detected(self):
        self.assertTrue(has_main_guard(GOOD_TOOL))
        self.assertTrue(
            has_main_guard("if __name__ == '__main__':\n    pass\n")
        )
        self.assertFalse(has_main_guard("def main():\n    return 0\n"))
        self.assertFalse(
            has_main_guard("def f():\n    if __name__ == '__main__':\n        pass\n"),
            "a guard nested in a function is not a module guard",
        )

    def test_imported_by_test_is_detected(self):
        _write(self.root / "tools/used.py", "VALUE = 1\n")
        _write(
            self.root / "tests/test_used.py",
            "from tools import used\n\ndef test_it():\n    assert used.VALUE == 1\n",
        )
        imports = test_imports(self.root)
        self.assertIn("tools.used", imports)
        self.assertTrue(is_imported("tools/used.py", imports, {"used": "tools/used.py"}))

    def test_from_package_import_is_detected(self):
        _write(self.root / "tools/qa/gate.py", "VALUE = 1\n")
        _write(
            self.root / "tests/test_gate.py",
            "from tools.qa import gate as g\n\ndef test_it():\n    assert g.VALUE == 1\n",
        )
        imports = test_imports(self.root)
        self.assertIn("tools.qa.gate", imports)
        self.assertTrue(is_imported("tools/qa/gate.py", imports, {}))

    def test_bom_prefixed_guard_is_detected(self):
        # Several real tools start with a UTF-8 BOM; importing them works, and
        # the guard check must not report them as unguarded because of it.
        source = codecs.BOM_UTF8 + GOOD_TOOL.encode("utf-8")
        self.assertTrue(has_main_guard(source))
        ok, reason = compile_source(source, "bom_tool.py")
        self.assertTrue(ok, reason)

    def test_package_marker_is_not_named_as_dead_weight(self):
        _write(self.root / "tools/pkg/__init__.py", "")
        _write(self.root / "tools/pkg/runner.py", "VALUE = 1\n")
        tracked = self.track("tools/pkg/__init__.py", "tools/pkg/runner.py")
        report = build_report(self.root, tracked=tracked)
        self.assertEqual(report.neither, ("tools/pkg/runner.py",))
        self.assertEqual(
            report.package_markers, frozenset({"tools/pkg/__init__.py"})
        )

    def test_untracked_test_module_cannot_vouch_for_a_tool(self):
        # The scan covers tracked files, so a test module that only exists in
        # someone's working tree cannot decide that a tool is alive: whoever
        # runs the gate does not have that file.
        _write(self.root / "tools/ledger_tool.py", "VALUE = 1\n")
        _write(
            self.root / "tests/test_ledger_tool.py",
            "from tools import ledger_tool\n",
        )
        run_required(["git", "init", "-q", str(self.root)],
                     TOOL_TIMEOUT_SECONDS, label="git init fixture")
        run_required(
            ["git", "-C", str(self.root), "add", "tools/ledger_tool.py"],
            TOOL_TIMEOUT_SECONDS, label="git add fixture",
        )
        self.assertEqual(git_tracked_all(self.root), {"tools/ledger_tool.py"})
        self.assertNotIn("tools.ledger_tool", test_imports(self.root))
        report = build_report(self.root)
        self.assertEqual(report.imported, 0)
        self.assertEqual(report.neither, ("tools/ledger_tool.py",))

    def test_tree_that_is_not_a_checkout_keeps_the_documented_walk(self):
        # Fixture trees are not repositories, so there is no index to consult;
        # the scan walks with the same pruning discover documents rather than
        # failing or scanning an unnamed set.
        _write(self.root / "tools/walked.py", "VALUE = 1\n")
        _write(self.root / "tests/test_walked.py", "from tools import walked\n")
        _write(
            self.root / "tests/fixtures/test_absent.py",
            "from tools import not_a_tool\n",
        )
        self.assertIsNone(git_tracked_all(self.root))
        imports = test_imports(self.root)
        self.assertIn("tools.walked", imports)
        self.assertNotIn("tools.not_a_tool", imports)

    def test_import_prefilter_matches_a_full_scan(self):
        _write(self.root / "tools/standalone_tool.py", "VALUE = 1\n")
        _write(self.root / "tests/test_standalone.py", "import standalone_tool\n")
        filtered = test_imports(self.root, ("standalone_tool",))
        full = test_imports(self.root)
        self.assertIn("standalone_tool", filtered)
        self.assertEqual(filtered, full)
        self.assertTrue(
            is_imported(
                "tools/standalone_tool.py",
                filtered,
                {"standalone_tool": "tools/standalone_tool.py"},
            )
        )

    def test_tool_with_neither_guard_nor_test_is_named(self):
        _write(self.root / "tools/orphan.py", "VALUE = 1\n")
        _write(self.root / "tools/guarded.py", GOOD_TOOL)
        _write(self.root / "tools/tested.py", "VALUE = 1\n")
        _write(self.root / "tests/test_tested.py", "from tools import tested\n")
        tracked = self.track(
            "tools/orphan.py", "tools/guarded.py", "tools/tested.py"
        )
        report = build_report(self.root, tracked=tracked)
        self.assertEqual(report.discovered_python, 3)
        self.assertEqual(report.compiled, 3)
        self.assertEqual(report.guarded, 1)
        self.assertEqual(report.imported, 1)
        self.assertEqual(report.neither, ("tools/orphan.py",))
        self.assertIn("tools/orphan.py", format_report(report))

    def test_partition_is_exact(self):
        _write(self.root / "tools/a.py", GOOD_TOOL)
        _write(self.root / "tools/b.py", "VALUE = 1\n")
        _write(self.root / "tests/test_b.py", "from tools import b\n")
        _write(self.root / "tools/c.py", BAD_TOOL)
        tracked = self.track("tools/a.py", "tools/b.py", "tools/c.py")
        report = build_report(self.root, tracked=tracked)
        self.assertEqual(report.guarded, 1)
        self.assertEqual(report.imported, 1)
        self.assertEqual(report.neither, ())
        self.assertEqual(report.compiled + len(report.python_failures), report.discovered_python)
        self.assertEqual(
            report.compiled,
            len(report.classified),
            "every compiled python tool is guarded, imported, neither, or a marker",
        )
        self.assertTrue(
            report.neither_names.isdisjoint(report.guarded_names | report.imported_names)
        )


class RealTreeTests(unittest.TestCase):
    """The real tree: every tracked tool, no fixtures in the way."""

    @classmethod
    def setUpClass(cls):
        cls.report = build_report(ROOT)

    def test_every_tracked_tool_compiles_or_parses(self):
        self.assertEqual(
            self.report.python_failures, (), "a python tool does not compile"
        )
        self.assertEqual(
            self.report.shell_failures, (), "a shell tool does not parse"
        )
        self.assertTrue(self.report.ok)

    def test_discovery_matches_the_git_index(self):
        tracked = git_tracked(ROOT)
        expected = {
            name
            for name in tracked
            if name.endswith((".py", ".sh"))
            and not any(part in SKIP_DIR_NAMES for part in Path(name).parts)
        }
        self.assertEqual(
            set(discover(ROOT)),
            expected,
            "discovery and the git index disagree",
        )

    def test_real_tree_has_the_expected_scale(self):
        self.assertGreaterEqual(
            self.report.discovered_python, 80, "python tool discovery regressed"
        )
        self.assertGreaterEqual(
            self.report.discovered_shell, 9, "shell tool discovery regressed"
        )
        self.assertEqual(
            self.report.compiled + len(self.report.python_failures),
            self.report.discovered_python,
        )
        self.assertEqual(
            self.report.shell_checked + len(self.report.shell_failures),
            self.report.discovered_shell,
        )

    def test_real_tree_counts_are_internally_consistent(self):
        report = self.report
        self.assertEqual(report.compiled + len(report.python_failures), report.discovered_python)
        self.assertEqual(report.compiled, len(report.classified))
        self.assertEqual(len(report.neither), len(set(report.neither)))
        for name in report.neither:
            self.assertTrue(name.endswith(".py"))
            self.assertNotEqual(Path(name).name, "__init__.py")

    def test_no_fixture_or_untracked_script_is_reported(self):
        discovered = set(discover(ROOT))
        self.assertTrue(
            set(self.report.skipped_fixtures).isdisjoint(discovered),
            "a tracked fixture was compiled or parsed",
        )
        for name in discovered:
            self.assertNotIn("/fixtures/", name)


if __name__ == "__main__":
    raise SystemExit(main())
