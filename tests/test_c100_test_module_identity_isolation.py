"""Contract: one source file under ``canopy_features/`` may have one module object.

A module loaded twice is a hard defect, not a style nit: the two copies define
two class objects, so ``isinstance`` fails across modules that each imported
"the same" module. PE-063 saw exactly that in CI -- six dock preview tests
raised ``PreviewInputError: expected a PinnedItems source record`` because
``tests/test_core_capabilities.py`` evicted
``canopy_features.dock.dock_pinned_items`` from ``sys.modules`` and never put
the original object back, so the next importer built a second copy while
``dock_action_preview`` kept the first.

Two mechanisms can produce a second copy, and neither is visible when a module
is run alone (which is why the defect passed in isolation):

* ``sys.path`` manipulation that makes ``canopy_features`` resolve from a
  directory other than the repository root, so the same file is importable
  under a second name (``dock.dock_pinned_items`` beside
  ``canopy_features.dock.dock_pinned_items``);
* evicting an imported module from ``sys.modules`` (``sys.modules.pop`` or
  ``del sys.modules[...]``) without restoring the same object.

The scan is static -- AST plus one directory listing -- so it costs
milliseconds and rides along inside the same suite it protects.
"""
from __future__ import annotations

import ast
import functools
import pathlib
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"

#: Packages no test may be able to import a second time.  ``canopy_features``
#: is a PEP 420 namespace package (no ``__init__.py``), so *any* directory on
#: ``sys.path`` that contains a ``canopy_features/`` tree contributes portions
#: to it: the shadowing risk is real even though the package looks absent.
PROTECTED_PACKAGES = ("canopy_features", "canopy_core", "canopy_supervisor")

#: ``sys.path`` entries a test resolves dynamically and cannot be checked
#: statically, pinned so a new one has to be reviewed instead of silently
#: escaping this contract.  ``test_c100_core_registry`` builds a throwaway
#: package under a ``TemporaryDirectory`` to prove the registry's rejection
#: paths; it cannot shadow a repository package.
EXPECTED_DYNAMIC_ENTRIES = {
    ("test_c100_core_registry.py", "str(self.root)"),
}


@dataclass(frozen=True)
class Scan:
    """What one module's source can do to module identity."""

    path: str
    violations: tuple[str, ...]
    dynamic_entries: tuple[str, ...]


def _is_sys_modules(node: ast.AST) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr == "modules"
            and isinstance(node.value, ast.Name) and node.value.id == "sys")


def _is_sys_path(node: ast.AST) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr == "path"
            and isinstance(node.value, ast.Name) and node.value.id == "sys")


def _module_globals(tree: ast.Module, path: Path, root: Path) -> dict:
    """Resolve the module-level names a ``sys.path`` expression may use.

    Only module-level ``NAME = <expression>`` bindings are evaluated, in
    dependency order, with a namespace that has no builtins beyond ``str``.
    That covers the repository's forms (``ROOT``, ``TOOLS``, ``QA_DIR``,
    ``Path(__file__).resolve()...``) without importing the module.  ``ROOT`` is
    bound to the scan root and never rebound from the file's own view of it:
    the question this scan answers is always "relative to *this* repository".
    """
    env = {
        "__file__": str(path),
        "Path": pathlib.Path,
        "ROOT": root,
        "str": str,
    }
    for _ in range(5):
        for node in tree.body:
            if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)):
                continue
            name = node.targets[0].id
            if name in env:
                continue
            try:
                value = eval(  # noqa: S307 - repository source, restricted namespace
                    compile(ast.Expression(node.value), "<sys.path>", "eval"),
                    {"__builtins__": {}}, dict(env))
            except Exception:
                continue
            env[name] = value
    return env


def _path_arguments(tree: ast.Module) -> list[tuple[int, ast.AST]]:
    """Every expression handed to ``sys.path.insert``/``append``/``extend``/``+=``."""
    found: list[tuple[int, ast.AST]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if not _is_sys_path(node.func.value):
                continue
            if node.func.attr == "insert":
                found.extend((node.lineno, arg) for arg in node.args[1:])
            elif node.func.attr == "append":
                found.extend((node.lineno, arg) for arg in node.args)
            elif node.func.attr == "extend" and node.args:
                argument = node.args[0]
                if isinstance(argument, (ast.List, ast.Tuple)):
                    found.extend((node.lineno, item) for item in argument.elts)
                else:
                    found.append((node.lineno, argument))
        elif (isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Attribute)
              and node.target.attr == "path" and isinstance(node.target.value, ast.Name)
              and node.target.value.id == "sys"):
            found.append((node.lineno, node.value))
    return found


def _resolve(node: ast.AST, env: dict) -> tuple[Path | None, str]:
    expression = ast.unparse(node)
    if not isinstance(node, ast.expr):
        return None, expression
    try:
        value = eval(  # noqa: S307 - repository source, restricted namespace
            compile(ast.Expression(node), "<sys.path>", "eval"),
            {"__builtins__": {}}, dict(env))
    except Exception:
        return None, expression
    return Path(str(value)), expression


def _sys_modules_evictions(tree: ast.Module) -> tuple[list[int], list[int]]:
    """Return (eviction lines, restore lines) for ``sys.modules`` writes."""
    evictions: list[int] = []
    restores: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if _is_sys_modules(node.func.value):
                if node.func.attr == "pop":
                    evictions.append(node.lineno)
                elif node.func.attr in ("update", "setdefault"):
                    restores.append(node.lineno)
        elif isinstance(node, ast.Delete):
            evictions.extend(node.lineno for target in node.targets
                             if isinstance(target, ast.Subscript)
                             and _is_sys_modules(target.value))
        elif isinstance(node, (ast.Assign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            restores.extend(node.lineno for target in targets
                            if isinstance(target, ast.Subscript)
                            and _is_sys_modules(target.value))
    return evictions, restores


def scan_source(path: Path, source: str, *, root: Path = ROOT) -> Scan:
    """Return the identity hazards ``source`` can introduce, without importing it."""
    tree = ast.parse(source, filename=str(path))
    env = _module_globals(tree, path, root)
    violations: list[str] = []
    dynamic: list[str] = []

    protected = [(root / name).resolve() for name in PROTECTED_PACKAGES]

    for lineno, argument in _path_arguments(tree):
        resolved, expression = _resolve(argument, env)
        if resolved is None:
            dynamic.append(expression)
            continue
        entry = resolved.resolve()
        if entry == root.resolve() or root.resolve() not in entry.parents:
            # The canonical entry, or a throwaway sandbox outside the tree:
            # neither can supply a second ``canopy_features``.
            continue
        for package, canonical in zip(PROTECTED_PACKAGES, protected):
            if entry == canonical or canonical in entry.parents:
                violations.append(
                    f"{path.name}:{lineno} puts {entry} on sys.path, inside "
                    f"{package}/: every module there is importable under a "
                    f"second name (e.g. 'dock.dock_pinned_items')")
            elif (entry / package).exists():
                violations.append(
                    f"{path.name}:{lineno} puts {entry} on sys.path, which "
                    f"contains another {package}/ tree and would shadow it")

    evictions, restores = _sys_modules_evictions(tree)
    if evictions and not restores:
        violations.append(
            f"{path.name} evicts sys.modules entries at line(s) "
            f"{', '.join(str(line) for line in evictions)} and never restores "
            f"the original object: the next importer builds a second module "
            f"copy and isinstance fails across modules")

    return Scan(path=str(path), violations=tuple(violations),
                dynamic_entries=tuple(dynamic))


@functools.lru_cache(maxsize=2)
def _scan_tree(root: Path = ROOT) -> tuple[Scan, ...]:
    scans = []
    for path in sorted((root / "tests").glob("*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if "sys.path" not in text and "sys.modules" not in text:
            continue
        scans.append(scan_source(path, text, root=root))
    return tuple(scans)


def _scan_synthetic(source: str, root: Path = ROOT) -> Scan:
    with tempfile.TemporaryDirectory(prefix="canopy-identity-") as tmp:
        path = Path(tmp) / "test_synthetic_probe.py"
        return scan_source(path, source, root=root)


class TestModuleIdentityIsolationTests(unittest.TestCase):
    """No test module may give a repository module a second identity."""

    def test_no_sys_path_entry_can_shadow_a_repository_package(self):
        violations = [v for scan in _scan_tree() for v in scan.violations]
        self.assertEqual(
            violations, [],
            "a test module can import a canopy_features module twice:\n  "
            + "\n  ".join(violations))

    def test_discovery_root_never_shadows_a_repository_package(self):
        # ``unittest discover -s tests`` puts tests/ on sys.path itself, with
        # no test module doing anything, so the collision check must not rely
        # on the scan finding an insertion.
        shadowing = [name for name in PROTECTED_PACKAGES if (TESTS / name).exists()]
        self.assertEqual(
            shadowing, [],
            f"tests/ contains {shadowing}: discovery alone would shadow the "
            f"repository package it is named after")

    def test_every_dynamic_sys_path_entry_is_reviewed(self):
        found = {(Path(scan.path).name, entry)
                 for scan in _scan_tree() for entry in scan.dynamic_entries}
        self.assertEqual(
            found, EXPECTED_DYNAMIC_ENTRIES,
            "a sys.path entry this contract cannot resolve was added or removed; "
            "resolve it to a literal path, or pin it in EXPECTED_DYNAMIC_ENTRIES "
            "with a reason if it is a throwaway sandbox")

    def test_capability_tests_restore_the_module_object(self):
        # The concrete defect PE-063 hit: the catalogue tests evict a real
        # capability module to prove describe() does not import it. They must
        # put the same object back, or every later importer sees a new class.
        source = (TESTS / "test_core_capabilities.py").read_text(encoding="utf-8")
        scan = scan_source(TESTS / "test_core_capabilities.py", source)
        self.assertEqual(scan.violations, ())


class DetectorSelfTests(unittest.TestCase):
    """The scan must be able to fail; a green check that cannot go red is not one."""

    def test_flags_a_directory_inside_canopy_features(self):
        scan = _scan_synthetic(
            "import sys\nfrom pathlib import Path\n"
            "ROOT = Path(__file__).resolve().parents[1]\n"
            "sys.path.insert(0, str(ROOT / 'canopy_features' / 'dock'))\n")
        self.assertEqual(len(scan.violations), 1, scan.violations)
        self.assertIn("dock.dock_pinned_items", scan.violations[0])

    def test_flags_a_shadowing_package_tree(self):
        with tempfile.TemporaryDirectory(prefix="canopy-shadow-") as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "canopy_features").mkdir()
            (root / "canopy_features" / "__init__.py").write_text("", encoding="utf-8")
            (root / "tests" / "canopy_features").mkdir()
            scan = _scan_synthetic(
                "import sys\nfrom pathlib import Path\n"
                "ROOT = Path(__file__).resolve().parents[1]\n"
                "sys.path.insert(0, str(ROOT / 'tests'))\n", root=root)
            self.assertEqual(len(scan.violations), 1, scan.violations)
            self.assertIn("shadow", scan.violations[0])

    def test_flags_an_unevicted_sys_modules_pop(self):
        scan = _scan_synthetic(
            "import sys\n"
            "sys.modules.pop('canopy_features.dock.dock_pinned_items', None)\n")
        self.assertEqual(len(scan.violations), 1, scan.violations)
        self.assertIn("second module copy", scan.violations[0])

    def test_accepts_a_pop_that_restores_the_object(self):
        scan = _scan_synthetic(
            "import sys\n"
            "original = sys.modules.pop('canopy_features.dock.dock_pinned_items', None)\n"
            "try:\n    pass\nfinally:\n"
            "    sys.modules['canopy_features.dock.dock_pinned_items'] = original\n")
        self.assertEqual(scan.violations, ())

    def test_accepts_the_repository_root_entry(self):
        scan = _scan_synthetic(
            "import sys\nfrom pathlib import Path\n"
            "ROOT = Path(__file__).resolve().parents[1]\n"
            "sys.path.insert(0, str(ROOT))\n")
        self.assertEqual(scan.violations, ())


if __name__ == "__main__":
    unittest.main()
