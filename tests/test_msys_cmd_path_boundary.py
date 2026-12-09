"""A ``Path`` rendering must not cross into a ``cmd.exe`` builtin.

This host is MSYS2: ``os.name == "nt"`` with ``os.sep == "/"``, so ``str(Path)``
yields ``C:/Users/...``.  A batch file *launches* from that spelling -- the
launcher hands the whole argv to cmd -- but cmd's own builtins reject it::

    type "C:/Users/.../contract.txt"   -> The system cannot find the file specified.
    type "C:\\Users\\...\\contract.txt" -> canopy-status 0.1.0

That is a silent wrong answer whenever the wrapper exits 0 anyway: the caller
sees ``rc=0`` with empty stdout and blames the binary.  ``>>``, ``copy`` and
``del`` behave the same way.  Nothing in the tree stopped the next test, script
or tool from repeating it, so this module guards the class, not one instance.

Two guards, because one is not enough:

* a behavioural one generates a real wrapper, hands it a ``Path``-derived
  environment value and asserts the builtin actually resolved the file -- the
  positive half fails if the conversion disappears;
* a source sweep walks every live Python module that writes a ``.bat``/``.cmd``
  body or builds a ``cmd /c`` invocation and requires the values that reach it
  to be rendered through a native-path conversion.  It fails when the bug is
  reintroduced at any site, including one that does not exist yet.

The sweep's scanner is itself specified by synthetic cases below, so it cannot
quietly decay into "matches nothing, reports nothing".

One site of the class is reported rather than fixed: the Windows-only terminal
probe fixture in `prototype/classic/main.cpp` writes its marker through
`type nul > "<QDir path>"`. That file is byte-pinned by `MERGED_SHA256` in
tests/test_native_display_response.py, so the fix and the pin move belong to
the native-display owner; the entry is in `OWNER_GATED` below and a ratchet
fails if it is fixed without deleting the exemption.

The rule for the docs: pass native ``C:/...`` paths to native programs and
POSIX ``/c/...`` only to bash builtins.  MSYS does not translate path arguments
for native programs -- ``git -C C:/Users/x`` works, ``git -C /c/Users/x`` does
not (reproduced in this session) -- so there is no ambient fix; the conversion
has to happen at the boundary.  ``cmd.exe`` builtins are the one native
consumer that also rejects *forward* slashes, which is what ``native_path()``
is for.

Run: python -m unittest tests.test_msys_cmd_path_boundary -v
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import List, NamedTuple

ROOT = Path(__file__).resolve().parents[1]

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded  # type: ignore[no-redef]

# Live source roots.  Archived evidence under docs/ holds frozen copies of old
# modules; rewriting those would falsify evidence, so they are out of scope.
SOURCE_ROOTS = ("tests", "tools", "canopy_core", "canopy_features",
                "canopy_supervisor", "prototype")

BATCH_MARKERS = ("@echo off", "exit /b", "goto ", "%%*", "%~dp0")

# A function name is a native-path conversion when it carries this token:
# ``_native_path`` in tests/test_c100_rust_status_refresh.py, or any shared
# successor named ``native_path``/``to_native_path``.
CONVERSION_TOKENS = ("native_path", "nativepath")

# Only values that *render a path* need the conversion.  ``str(...)``/``Path()``
# say so directly; otherwise the final identifier has to look like one.
PATH_SUFFIXES = (
    "path", "file", "dir", "root", "ledger", "contract", "document",
    "binary", "bin", "temp", "worktree", "source", "tree", "home", "cache",
    "config", "output", "artifact", "artefact",
)

IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ENV_REFERENCE = re.compile(r"%([A-Za-z_][A-Za-z0-9_]*)%")
CMD_PREFIX = re.compile(r"^\s*cmd(\.exe)?\s+/(c|k)\b", re.IGNORECASE)


def native_path(path) -> str:
    """A path ``cmd.exe`` builtins can open, not the ``C:/...`` Python prints.

    This interpreter reports ``os.name == "nt"`` but ``os.sep == "/"`` (MSYS2
    build), so ``str(Path)`` yields ``C:/Users/...``.  A batch file launches
    from that spelling, but its builtins -- ``type``, ``>>`` -- reject it with
    "The system cannot find the file specified.".  On a stock CPython Windows
    build the separator is already a backslash, so this is the identity, and on
    POSIX it is the identity too.
    """
    text = str(path)
    return text.replace("/", "\\") if os.name == "nt" else text


class Violation(NamedTuple):
    """One place a rendered path crosses into a native interpreter."""

    path: str
    line: int
    kind: str
    detail: str

    def __str__(self) -> str:
        return "%s:%d: %s: %s" % (self.path, self.line, self.kind, self.detail)


def _is_batch(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in BATCH_MARKERS)


def _called_name(node) -> str:
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute):
            return func.attr
        if isinstance(func, ast.Name):
            return func.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def _is_conversion(node) -> bool:
    name = _called_name(node).lower()
    return any(token in name for token in CONVERSION_TOKENS)


def _looks_like_path(segment: str) -> bool:
    """Whether this source segment renders a filesystem path."""
    if not segment:
        return False
    if "str(" in segment or "Path(" in segment or "fspath" in segment:
        return True
    names = IDENTIFIER.findall(segment)
    if not names:
        return False
    tail = names[-1].lower()
    return any(tail.endswith(suffix) for suffix in PATH_SUFFIXES)


def _cmd_operands(node):
    """The argv elements after ``cmd /c``, or ``None`` when not a cmd call."""
    if not node.args:
        return None
    first = node.args[0]
    if isinstance(first, (ast.List, ast.Tuple)) and len(first.elts) >= 2:
        head, flag = first.elts[0], first.elts[1]
        if (isinstance(head, ast.Constant) and isinstance(head.value, str)
                and Path(head.value).name.lower() in {"cmd", "cmd.exe"}
                and isinstance(flag, ast.Constant)
                and str(flag.value).lower() in {"/c", "/k"}):
            return first.elts[2:]
    return None


def scan_python(rel: str, text: str) -> List[Violation]:
    """Every path rendered by ``Path`` and handed to a batch body or cmd argv."""
    lowered = text.lower()
    if "cmd" not in lowered and not any(m in lowered for m in BATCH_MARKERS):
        return []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    batch = [node for node in ast.walk(tree)
             if isinstance(node, ast.Constant) and isinstance(node.value, str)
             and _is_batch(node.value)]
    # The names the wrapper body actually reads, e.g. ``%CANOPY_STUB_CONTRACT%``.
    env_names = set()
    for node in batch:
        env_names.update(ENV_REFERENCE.findall(node.value))

    found: List[Violation] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if not (isinstance(key, ast.Constant)
                        and isinstance(key.value, str)
                        and key.value in env_names):
                    continue
                if isinstance(value, ast.Constant) or _is_conversion(value):
                    continue
                segment = ast.get_source_segment(text, value) or ""
                if _looks_like_path(segment):
                    found.append(Violation(
                        rel, value.lineno, "batch-env",
                        "%s=%s reaches a %%VAR%% the body reads"
                        % (key.value, segment)))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            left = node.left
            if not (isinstance(left, ast.Constant)
                    and isinstance(left.value, str)
                    and _is_batch(left.value)):
                continue
            operands = (node.right.elts if isinstance(node.right, ast.Tuple)
                        else [node.right])
            for operand in operands:
                if isinstance(operand, ast.Constant) or _is_conversion(operand):
                    continue
                segment = ast.get_source_segment(text, operand) or ""
                if _looks_like_path(segment):
                    found.append(Violation(
                        rel, operand.lineno, "batch-body",
                        "%s is interpolated into a batch body" % segment))
        elif isinstance(node, ast.Call):
            operands = _cmd_operands(node)
            if not operands:
                continue
            for operand in operands:
                if isinstance(operand, ast.Constant) or _is_conversion(operand):
                    continue
                segment = ast.get_source_segment(text, operand) or ""
                if _looks_like_path(segment):
                    found.append(Violation(
                        rel, operand.lineno, "cmd-argv",
                        "%s is handed to cmd /c" % segment))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            sides = (node.left, node.right)
            if not any(isinstance(side, ast.Constant)
                       and isinstance(side.value, str)
                       and CMD_PREFIX.match(side.value) for side in sides):
                continue
            for side in sides:
                if isinstance(side, ast.Constant) or _is_conversion(side):
                    continue
                segment = ast.get_source_segment(text, side) or ""
                if _looks_like_path(segment):
                    found.append(Violation(
                        rel, side.lineno, "cmd-string",
                        "%s is concatenated onto a cmd /c string" % segment))
    return found


def scan_cpp(rel: str, text: str) -> List[Violation]:
    """Batch bodies written from C++: a QDir value into a cmd redirection."""
    if "@echo off" not in text.lower():
        return []
    found: List[Violation] = []
    for match in re.finditer(
            r"QFile script\([^;]*\);(.*?)script\.close\(\);", text,
            re.DOTALL):
        block = match.group(1)
        if not re.search(r"\btype\b", block):
            continue
        if "toLocal8Bit" not in block:
            continue
        if "toNativeSeparators" in block:
            continue
        line = text[:match.start()].count("\n") + 1
        found.append(Violation(
            rel, line, "cpp-batch",
            "a QDir-derived path is written into a cmd builtin without "
            "QDir::toNativeSeparators"))
    return found


def live_sources(suffix: str):
    """Tracked live sources under ``SOURCE_ROOTS``, as (relative, text)."""
    files: List[Path] = []
    git = shutil.which("git")
    if git:
        completed = subprocess.run(
            [git, "ls-files", "-z", "--", *SOURCE_ROOTS],
            cwd=str(ROOT), capture_output=True, timeout=120)
        if completed.returncode == 0:
            files = [ROOT / name.decode("utf-8")
                     for name in completed.stdout.split(b"\0")
                     if name.decode("utf-8").endswith(suffix)]
    if not files:
        for root in SOURCE_ROOTS:
            files.extend((ROOT / root).rglob("*" + suffix))
    for path in sorted(set(files)):
        if "__pycache__" in path.parts or not path.is_file():
            continue
        yield path.relative_to(ROOT).as_posix(), path.read_text(
            encoding="utf-8", errors="replace")


class ScannerContractTests(unittest.TestCase):
    """The sweep is only a guard if its scanner detects the shape it names."""

    def scan(self, source: str) -> List[Violation]:
        return scan_python("synthetic.py", source)

    def test_a_raw_path_in_a_batch_env_is_a_violation(self):
        source = (
            "import os\n"
            "from pathlib import Path\n"
            "BODY = '@echo off\\ntype \"%CANOPY_DOC%\"\\n'\n"
            "def configure(file):\n"
            "    return {'CANOPY_DOC': str(file)}\n"
        )
        found = self.scan(source)
        self.assertEqual(1, len(found), found)
        self.assertEqual("batch-env", found[0].kind)
        self.assertIn("str(file)", found[0].detail)

    A_CONVERTED_PATH_IN_A_BATCH_ENV_IS_ACCEPTED_ROWS = (
        (
            'test_a_converted_path_in_a_batch_env_is_accepted',
            'BODY = \'@echo off\\ntype "%CANOPY_DOC%"\\n\'\ndef configure(file):\n    return {\'CANOPY_DOC\': _native_path(file)}\n',
        ),
        (
            'test_a_non_path_value_in_a_batch_env_is_accepted',
            'BODY = \'@echo off\\nif "%CANOPY_MODE%"=="fail" exit /b 3\\n\'\ndef configure(mode):\n    return {\'CANOPY_MODE\': mode}\n',
        ),
        (
            'test_an_interpolated_non_path_value_is_accepted',
            "def body(comment):\n    return '@echo off\\r\\nrem %s\\r\\n' % comment\n",
        ),
        (
            'test_a_module_without_a_batch_body_is_never_flagged',
            "def run(binary):\n    return [str(binary), '--version']\n",
        ),
    )

    def test_a_converted_path_in_a_batch_env_is_accepted_rows(self):
        for label, *row in self.A_CONVERTED_PATH_IN_A_BATCH_ENV_IS_ACCEPTED_ROWS:
            with self.subTest(label):
                source = row[0]
                self.assertEqual([], self.scan(source))

    A_RAW_PATH_ROWS = (
        (
            'test_a_raw_path_interpolated_into_a_batch_body_is_a_violation',
            'def body(ledger):\n    return \'@echo off\\r\\necho %%* >> "%s"\\r\\n\' % ledger\n',
            1,
            'batch-body',
            0,
        ),
        (
            'test_a_raw_path_in_cmd_argv_is_a_violation',
            "import subprocess\ndef run(script):\n    return subprocess.run(['cmd', '/c', str(script)])\n",
            1,
            'cmd-argv',
            0,
        ),
        (
            'test_a_raw_path_concatenated_onto_a_cmd_string_is_a_violation',
            "import subprocess\ndef run(script):\n    return subprocess.run('cmd /c ' + str(script), shell=True)\n",
            1,
            'cmd-string',
            0,
        ),
    )

    def test_a_raw_path_rows(self):
        for label, *row in self.A_RAW_PATH_ROWS:
            with self.subTest(label):
                source = row[0]
                found = self.scan(source)
                self.assertEqual(row[1], len(found), found)
                self.assertEqual(row[2], found[row[3]].kind)

    def test_cpp_without_a_native_conversion_is_a_violation(self):
        source = (
            'QFile script(scriptPath);\n'
            'script.write("@echo off\\r\\n");\n'
            'script.write("type nul > \\"");\n'
            'script.write(marker.toLocal8Bit());\n'
            'script.write("\\"\\r\\n");\n'
            'script.close();\n'
        )
        found = scan_cpp("synthetic.cpp", source)
        self.assertEqual(1, len(found), found)
        self.assertEqual("cpp-batch", found[0].kind)

    def test_cpp_with_the_native_conversion_is_accepted(self):
        source = (
            'QFile script(scriptPath);\n'
            'script.write("@echo off\\r\\n");\n'
            'script.write("type nul > \\"");\n'
            'script.write(QDir::toNativeSeparators(marker).toLocal8Bit());\n'
            'script.write("\\"\\r\\n");\n'
            'script.close();\n'
        )
        self.assertEqual([], scan_cpp("synthetic.cpp", source))


# A site this class names but this change must not touch.  The C++ terminal
# probe fixture writes its marker through a cmd redirection from a QDir path,
# and ``prototype/classic/main.cpp`` is byte-pinned by ``MERGED_SHA256`` in
# tests/test_native_display_response.py: moving that pin is the native-display
# owner's decision, and the fixture cannot be compiled here.  The ratchet below
# keeps it visible -- fixing the site without deleting this entry FAILS, and a
# new site of the same class is never exempt.
OWNER_GATED = {
    ("prototype/classic/main.cpp", "cpp-batch"): (
        "main.cpp is byte-pinned by MERGED_SHA256 in "
        "tests/test_native_display_response.py; the fix and the pin move need "
        "the native-display owner, and the Windows fixture is not compiled here"),
}


class RepositorySweepTests(unittest.TestCase):
    """The live tree has no site of this class; a new one fails here."""

    def test_no_python_module_hands_a_posix_path_to_a_batch_builtin(self):
        violations = []
        for rel, text in live_sources(".py"):
            violations.extend(scan_python(rel, text))
        self.assertEqual([], violations, _report(violations))

    def test_no_unreviewed_cpp_site_hands_a_posix_path_to_a_builtin(self):
        violations = []
        for rel, text in live_sources(".cpp"):
            violations.extend(scan_cpp(rel, text))
        pending = [item for item in violations
                   if (item.path, item.kind) not in OWNER_GATED]
        self.assertEqual([], pending, _report(pending))

    def test_every_exemption_still_names_a_live_site(self):
        live = set()
        for rel, text in live_sources(".cpp"):
            for item in scan_cpp(rel, text):
                live.add((item.path, item.kind))
        stale = set(OWNER_GATED) - live
        self.assertEqual(set(), stale,
                         "OWNER_GATED names a site that no longer exists: the "
                         "site was fixed or moved, so delete its exemption")


def _report(violations: List[Violation]) -> str:
    lines = ["MSYS_PATH_BOUNDARY: a rendered path reaches a cmd.exe builtin.",
             "Fix: wrap the value in the module's _native_path() at the "
             "boundary; cmd builtins need backslashes."]
    lines.extend("  " + str(item) for item in violations)
    return "\n".join(lines)


@unittest.skipUnless(os.name == "nt", "cmd.exe builtins only exist on Windows")
class CmdBuiltinResolutionTests(unittest.TestCase):
    """A generated wrapper proves the builtin resolved a Path-derived value."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="canopy-cmd-boundary-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.payload = self.root / "contract.txt"
        self.payload.write_text("canopy-status 0.1.0\n", encoding="utf-8")
        self.wrapper = self.root / "probe.bat"
        # A batch file launches from a forward-slash spelling; only its builtin
        # argument is the defect.  The wrapper is the shape every harness uses.
        self.wrapper.write_text('@echo off\r\ntype "%CANOPY_PROBE%"\r\n',
                                encoding="utf-8", newline="")

    def run_wrapper(self, rendered: str) -> subprocess.CompletedProcess:
        # The wrapper is a batch file, so the child cmd.exe can spawn (and on
        # Windows subprocess.run(timeout=) would reap only cmd, leaving the
        # inherited pipe to `type` behind -- the hang the tree-bound contract in
        # tests/test_c100_subprocess_tree_bound.py refuses).  run_bounded kills
        # the tree and hands back the same CompletedProcess, text-mode.
        environment = dict(os.environ)
        environment["CANOPY_PROBE"] = rendered
        return run_bounded([str(self.wrapper)], timeout=30, env=environment)

    def test_a_path_derived_value_resolves_through_a_batch_builtin(self):
        result = self.run_wrapper(native_path(self.payload))
        self.assertEqual("canopy-status 0.1.0", result.stdout.strip(),
                         "type did not resolve a Path-derived value: %r"
                         % (result.stderr,))
        self.assertEqual(0, result.returncode)

    @unittest.skipUnless(os.sep == "/",
                         "this interpreter already renders native separators")
    def test_the_posix_rendering_is_the_hazard_this_guard_exists_for(self):
        result = self.run_wrapper(str(self.payload))
        self.assertNotIn("canopy-status 0.1.0", result.stdout,
                         "str(Path) resolved through the builtin, so this "
                         "interpreter's rendering changed; retire this control")
        self.assertIn("cannot find", result.stderr.lower() + result.stdout.lower())


if __name__ == "__main__":
    unittest.main()
