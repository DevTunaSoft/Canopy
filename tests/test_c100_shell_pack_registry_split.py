"""The Shell Pack discovery / module registry seam.

``canopy_core.registry`` used to carry two unrelated concerns: bounded Shell
Pack discovery and the host's module catalog. They share no state, so the file
had two reasons to change. This suite pins the seam that now separates them:

* both public Shell Pack entry points still answer at the old import path,
* the moved module imports nothing from the registry,
* the registry no longer defines Shell Pack code or imports its machinery,
* the import graph between the two modules is a single, acyclic edge.

Nothing here exercises or approves pack execution: discovery stays metadata only.
"""

import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path

import canopy_core.registry as registry
import canopy_core.shell_pack_registry as shell_pack_registry
from canopy_core.registry import (
    MAX_PACK_DIRECTORIES,
    ModuleRegistry,
    PackScan,
    ScanProblem,
    ShellPackInfo,
    scan_shell_packs,
)
from tools.check_shell_pack import PackValidationError


try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest child took 0.74 s, the median child
# 0.63 s.  The bound is six times the median, never less than twice the
# slowest observation, rounded up to a 30 s multiple; the per-site table is
# pinned in tests/test_c100_subprocess_bounds.py (MEASUREMENTS).
CHILD_TIMEOUT_SECONDS = 30

REPO_ROOT = Path(__file__).resolve().parents[1]

#: The full public surface of the moved module. Old callers must find every
#: one of these names on ``canopy_core.registry``.
SHELL_PACK_NAMES = (
    "MAX_PACK_DIRECTORIES",
    "PackScan",
    "ScanProblem",
    "ShellPackInfo",
    "scan_shell_packs",
)

#: Imports that only Shell Pack discovery needs. Their presence in the
#: registry would mean discovery code came back.
DISCOVERY_ONLY_IMPORTS = ("pathlib", "itertools", "tools.check_shell_pack")


def _source(module) -> str:
    return Path(module.__file__).read_text(encoding="utf-8")


def _tree(module) -> ast.Module:
    return ast.parse(_source(module))


def _definitions(module) -> dict:
    """Every module-level name a file defines, mapped to its kind."""
    found = {}
    for node in _tree(module).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found[node.name] = type(node).__name__
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found[target.id] = "assign"
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            found[node.target.id] = "assign"
    return found


def _resolved_import_targets(module):
    """Absolute module names imported by a file, relative imports resolved."""
    package = module.__name__.rpartition(".")[0]
    names = []
    for node in ast.walk(_tree(module)):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package
                for _ in range(node.level - 1):
                    base = base.rpartition(".")[0]
                target = f"{base}.{node.module}" if node.module else base
            else:
                target = node.module
            names.append(target)
            names.extend(f"{target}.{alias.name}" for alias in node.names)
    return names


def _import_from(module, wanted: str):
    """The ``from ... import ...`` node whose resolved target is ``wanted``."""
    package = module.__name__.rpartition(".")[0]
    for node in ast.walk(_tree(module)):
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.level:
            base = package
            for _ in range(node.level - 1):
                base = base.rpartition(".")[0]
            target = f"{base}.{node.module}" if node.module else base
        else:
            target = node.module
        if target == wanted:
            return node
    return None


class ShellPackNamesAtTheOldPath(unittest.TestCase):
    """Requirement 1: nothing that imports from ``canopy_core.registry`` breaks."""

    def test_scan_shell_packs_is_callable_from_the_old_path(self):
        self.assertTrue(callable(scan_shell_packs))
        self.assertIs(scan_shell_packs, shell_pack_registry.scan_shell_packs)

    def test_pack_scan_is_the_same_object_at_both_paths(self):
        self.assertIs(PackScan, shell_pack_registry.PackScan)
        self.assertIs(registry.PackScan, shell_pack_registry.PackScan)

    def test_shell_pack_info_and_scan_problem_are_the_same_objects(self):
        self.assertIs(ShellPackInfo, shell_pack_registry.ShellPackInfo)
        self.assertIs(ScanProblem, shell_pack_registry.ScanProblem)

    def test_max_pack_directories_survives_the_move(self):
        self.assertEqual(MAX_PACK_DIRECTORIES, 64)
        self.assertEqual(MAX_PACK_DIRECTORIES, shell_pack_registry.MAX_PACK_DIRECTORIES)

    def test_old_path_scan_finds_the_same_packs_as_the_moved_module(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "packs"
            root.mkdir()
            for folder, pack_id in (("classic", "com.example.classic"),
                                    ("modern", "com.example.modern")):
                directory = root / folder
                (directory / "ui").mkdir(parents=True)
                (directory / "ui" / "Main.qml").write_text(
                    "import QtQuick\nItem {}\n", encoding="utf-8")
                (directory / "manifest.json").write_text(json.dumps({
                    "manifest_version": 1,
                    "id": pack_id,
                    "name": "Pack " + folder,
                    "description": "Independent sample presentation",
                    "shell_api": 1,
                    "kind": "presentation",
                    "ui_engine": "qt-qml",
                    "entrypoint": "ui/Main.qml",
                    "capabilities": ["dock"],
                    "switch_strategy": "same-session",
                    "permissions": [],
                }), encoding="utf-8")
            old = scan_shell_packs(root)
            new = shell_pack_registry.scan_shell_packs(root)
        self.assertEqual(old.packs, new.packs)
        self.assertEqual(old.problems, new.problems)
        self.assertEqual(old.checked_directories, 2)
        self.assertEqual([pack.pack_id for pack in old.packs],
                         ["com.example.classic", "com.example.modern"])

    def test_pack_scan_lookup_and_compatibility_still_work_from_the_old_path(self):
        pack = PackScan((), (), 1)
        self.assertIsNone(pack.get("com.example.missing"))
        self.assertEqual(pack.compatible(frozenset({"dock"})), ())
        with self.assertRaises(TypeError):
            pack.compatible({"dock"})


class ShellPackDiscoveryAtItsOwnPath(unittest.TestCase):
    """The behaviour lives in the moved module, not in a copy."""

    def test_discovery_definitions_live_in_the_moved_module(self):
        self.assertEqual(scan_shell_packs.__module__,
                         "canopy_core.shell_pack_registry")
        self.assertEqual(PackScan.__module__, "canopy_core.shell_pack_registry")
        self.assertEqual(ShellPackInfo.__module__, "canopy_core.shell_pack_registry")
        self.assertEqual(ScanProblem.__module__, "canopy_core.shell_pack_registry")

    def test_moved_module_refuses_a_missing_catalog_root(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(PackValidationError):
                shell_pack_registry.scan_shell_packs(Path(temp) / "absent")

    def test_moved_module_imports_nothing_from_the_registry(self):
        targets = _resolved_import_targets(shell_pack_registry)
        self.assertNotIn("canopy_core.registry", targets)
        self.assertEqual([name for name in targets if name.endswith(".registry")], [])
        self.assertEqual(
            [name for name in targets if "canopy_core" in name], [])

    def test_moved_module_keeps_its_own_narrow_import_set(self):
        targets = set(_resolved_import_targets(shell_pack_registry))
        self.assertEqual(
            targets,
            {
                "dataclasses", "dataclasses.dataclass",
                "itertools", "itertools.islice",
                "pathlib", "pathlib.Path",
                "typing", "typing.FrozenSet", "typing.Optional", "typing.Tuple",
                "tools.check_shell_pack", "tools.check_shell_pack.PackValidationError",
                "tools.check_shell_pack.require_real_path_components",
                "tools.check_shell_pack.validate_pack",
            },
        )


class RegistryHoldsNoDiscoveryCode(unittest.TestCase):
    """Requirement 3: the registry source and its imports carry no pack code."""

    def test_registry_defines_no_shell_pack_symbol(self):
        defined = _definitions(registry)
        for name in SHELL_PACK_NAMES:
            self.assertNotIn(name, defined,
                             f"{name} is still defined in canopy_core.registry")

    def test_registry_imports_no_shell_pack_machinery(self):
        targets = set(_resolved_import_targets(registry))
        for forbidden in DISCOVERY_ONLY_IMPORTS:
            self.assertNotIn(forbidden, targets,
                             f"canopy_core.registry still imports {forbidden}")

    def test_registry_mentions_no_discovery_implementation(self):
        source = _source(registry)
        for marker in ("shell pack catalog root", "validate_pack(",
                       "require_real_path_components(", "islice("):
            self.assertNotIn(marker, source,
                             f"discovery code survived in canopy_core.registry: {marker}")

    def test_registry_shell_pack_references_are_only_the_compat_import(self):
        node = _import_from(registry, "canopy_core.shell_pack_registry")
        self.assertIsNotNone(node, "registry no longer re-exports the old names")
        self.assertEqual(tuple(alias.name for alias in node.names), SHELL_PACK_NAMES)
        # No other shell-pack reference exists anywhere in the file.
        referenced = {
            child.id for child in ast.walk(_tree(registry))
            if isinstance(child, ast.Name)
        }
        self.assertEqual(referenced & set(SHELL_PACK_NAMES), set())

    def test_registry_still_hosts_the_module_catalog(self):
        self.assertTrue(callable(ModuleRegistry))
        catalog = ModuleRegistry()
        self.assertEqual(catalog.names(), ())
        self.assertEqual(len(catalog), 0)
        self.assertFalse(catalog.sealed)


class TheTwoModulesFormOneAcyclicEdge(unittest.TestCase):
    """Requirement 4: no cycle, in either import order."""

    def run_child(self, statement: str) -> str:
        proc = run_required(
            [sys.executable, "-c", statement],
            CHILD_TIMEOUT_SECONDS, label="import-order child", cwd=REPO_ROOT,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def test_importing_the_moved_module_does_not_load_the_registry(self):
        out = self.run_child(
            "import sys, canopy_core.shell_pack_registry as m;"
            " print('canopy_core.registry' in sys.modules, m.scan_shell_packs.__name__)"
        )
        self.assertEqual(out, "False scan_shell_packs")

    def test_importing_the_registry_loads_the_moved_module_once(self):
        out = self.run_child(
            "import sys, canopy_core.registry as r, canopy_core.shell_pack_registry as m;"
            " print(r.PackScan is m.PackScan, r.scan_shell_packs is m.scan_shell_packs,"
            " sys.modules['canopy_core.shell_pack_registry'] is m)"
        )
        self.assertEqual(out, "True True True")

    def test_only_the_registry_carries_an_edge_to_the_other_module(self):
        self.assertIn("canopy_core.shell_pack_registry",
                      set(_resolved_import_targets(registry)))
        self.assertNotIn("canopy_core.registry",
                         set(_resolved_import_targets(shell_pack_registry)))


if __name__ == "__main__":
    unittest.main()
