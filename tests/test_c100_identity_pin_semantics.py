"""Classic identity pins as working-tree properties, never as commit SHAs.

The predecessor of this module compared the tree against a hardcoded base
commit with ``git diff --name-only <BASE> HEAD``. That assertion was red on
every unrelated merge: it measured *trunk movement*, not identity. It also
vanished silently on shallow CI checkouts, so in the one environment that ran
it, it graded nothing.

An identity pin has to name the identity inputs. Those are:

* the approved Classic icon and wallpaper bytes, checked against the digests
  recorded in ``prototype/classic/assets/approved/manifest.json`` and
  re-derived from the working tree on every run;
* the declared approved-asset set (paths), so art cannot appear or disappear
  without the identity record changing;
* the reserved Classic built-in identity fields (id, name, source, tier,
  empty capabilities, no catalog descriptor);
* the product tagline strings that carry the visual identity in README/AGENTS;
* the persisted-preferences schema identity (version, file name, key set).

None of those move when somebody merges an unrelated branch, and each fails
closed when the identity itself changes. A commit SHA is not one of them: a SHA
is a fact about history, not about identity, so pinning one makes the suite
report on other people's work.

The digest values deliberately live in the approved manifest and nowhere else,
because that file is already the audited identity record:
``tools/qa/pin_audit.py`` recomputes all nine entries from working-tree bytes
and ``tests/test_c100_pin_audit_live.py`` fails when any of them is stale. A
second copy of those digests inside this test would be an unaudited pin table
that the same census would report as closing neither the audit nor its roster.

Deliberately *not* pinned: anything under ``prototype/classic/*.qml|*.cpp|*.h``
or ``docs/CLASSIC*.md``. Those files legitimately change with every Classic
feature and every evidence record; treating them as identity is what produced
the false red. Their protection is the reviewed visual baseline
(``tools/check_visual_lock.py --baseline``), an owner-gated artifact, not a
commit pointer.

What would slip past this version, stated plainly: replacing approved art *and*
rewriting its digest in the same commit is indistinguishable from an approved
re-pin, because the manifest is the approval record; such an edit must be
caught by reviewing the manifest diff, which is the owner gate for visual
identity. Classic behaviour changes in QML/C++ are not identity inputs here, by
design.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests import load_safety
from pathlib import Path

from canopy_features.settings import persisted_preferences as prefs
from canopy_features.settings import shell_pack_manifest as m

ROOT, APPROVED_REL = Path(__file__).resolve().parents[1], Path("prototype/classic/assets/approved")

# Identity input #1: the approved artwork that must be present, exactly this
# set. Its bytes are verified against the audited manifest digests, so a changed
# byte fails; the paths are pinned here so a swap cannot be silent.
EXPECTED_APPROVED_PATHS = (
    "icons/Browser_Option_3.png",
    "icons/Calendar_Option_3.png",
    "icons/Files_Option_2.png",
    "icons/Mail_Option_5.png",
    "icons/Music_Option_3.png",
    "icons/Photos_Option_2.png",
    "icons/Settings_Option_8.png",
    "icons/Terminal_Option_4.png",
    "wallpaper/canopy-wave-preview.png",
)
EXPECTED_ICON_NAMES = frozenset(
    Path(path).name for path in EXPECTED_APPROVED_PATHS
    if path.startswith("icons/")
)

# Identity input #2: the strings that carry the identity to a reader.
TAGLINE, TAGLINE_FILES = "The Familiar Feel. The Freedom of Linux.", ("README.md", "AGENTS.md")

# Identity input #3: the reserved Classic built-in definition.
EXPECTED_CLASSIC = {
    "builtin_id": "org.canopy.classic",
    "manifest_id": "org.canopy.classic",
    "name": "Classic",
    "source": "built-in:approved-classic",
    "entrypoint": "host-owned",
    "capabilities": frozenset(),
    "tier": "included",
    "owned_services": frozenset(),
}

# Identity input #4: persisted-preferences identity (schema, not contents).
EXPECTED_PREFS_SCHEMA, EXPECTED_PREFS_BASENAME = 1, "preferences.json"
EXPECTED_PREFS_KEYS = (
    "audio", "network", "notifications", "power", "reduced_motion",
    "session", "shell_pack", "theme",
)

HEX64_RUN = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])")
COMMIT_SHA40 = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{40}(?![0-9a-fA-F])")
SHORT_REV_LITERAL, GIT_COMMAND = (
    re.compile(r"""(["'])([0-9a-f]{7,39})\1"""),
    re.compile(r"""(["'])git\1"""),
)


def sha256_bytes(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def declared_assets(approved_dir):
    """Return {relative path: declared sha256} from the approved manifest."""
    data = json.loads((Path(approved_dir) / "manifest.json").read_text(encoding="utf-8"))
    entries = list(data.get("icons", []))
    if isinstance(data.get("wallpaper"), dict):
        entries.append(data["wallpaper"])
    declared = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            declared["<invalid entry>"] = ""
            continue
        digest = entry.get("sha256")
        declared[entry["path"]] = digest.lower() if isinstance(digest, str) else ""
    return declared


def _actual_classic_definition():
    return m.inventory_snapshot().get(m.CLASSIC_BUILTIN_ID)


def classic_identity_problems(root=ROOT, definition=None, declared=None):
    """Return identity problems for the tree at *root*; empty list means intact.

    ``definition`` and ``declared`` exist so a test can simulate the identity
    fields drifting, exactly as a source edit would, without rewriting a module
    that is already imported. Production callers pass neither.
    """
    root = Path(root)
    approved, problems = root / APPROVED_REL, []

    if not (approved / "manifest.json").is_file():
        problems.append("approved manifest missing")
        declared = {} if declared is None else declared
    if declared is None:
        try:
            declared = declared_assets(approved)
        except (OSError, ValueError) as exc:
            problems.append("approved manifest unreadable: " + str(exc)[:80])
            declared = {}

    for path in sorted(set(EXPECTED_APPROVED_PATHS) - set(declared)):
        problems.append("approved asset no longer declared: " + path)
    for path in sorted(set(declared) - set(EXPECTED_APPROVED_PATHS)):
        problems.append("undeclared approved asset: " + path)
    for path in EXPECTED_APPROVED_PATHS:
        expected = declared.get(path, "")
        if not HEX64_RUN.fullmatch(expected or ""):
            problems.append("approved asset digest missing or malformed: " + path)
            continue
        asset = approved / path
        if not asset.is_file():
            problems.append("approved asset missing: " + path)
        elif sha256_bytes(asset) != expected:
            problems.append("approved asset bytes changed: " + path)

    icons_dir = approved / "icons"
    if icons_dir.is_dir():
        present = frozenset(p.name for p in icons_dir.glob("*.png"))
        for name in sorted(EXPECTED_ICON_NAMES - present):
            problems.append("approved icon removed: " + name)
        for name in sorted(present - EXPECTED_ICON_NAMES):
            problems.append("approved icon added without approval: " + name)

    for relative in TAGLINE_FILES:
        text_file = root / relative
        if not text_file.is_file():
            problems.append("identity text missing: " + relative)
        elif TAGLINE not in text_file.read_text(encoding="utf-8"):
            problems.append("tagline changed or removed: " + relative)

    actual = definition if definition is not None else _actual_classic_definition()
    if actual is None:
        problems.append("Classic built-in definition missing")
    else:
        for field, expected in sorted(EXPECTED_CLASSIC.items()):
            if getattr(actual, field, None) != expected:
                problems.append("Classic identity field changed: " + field)
        if getattr(actual, "manifest_id", None) != getattr(actual, "builtin_id", None):
            problems.append("Classic manifest id no longer equals its built-in id")
        if getattr(actual, "builtin_id", None) in m.CATALOG_IDS:
            problems.append("Classic gained a catalog descriptor")
        if (root / "tools" / "shell_packs" / "classic").exists():
            problems.append("Classic catalog directory appeared")

    if prefs.SCHEMA_VERSION != EXPECTED_PREFS_SCHEMA:
        problems.append("persisted-preferences schema version changed")
    if prefs.STATE_BASENAME != EXPECTED_PREFS_BASENAME:
        problems.append("persisted-preferences state file renamed")
    if tuple(sorted(prefs.KEYS)) != EXPECTED_PREFS_KEYS:
        problems.append("persisted-preferences key set changed")

    return problems


def copy_identity_inputs(target):
    """Copy only the identity inputs into *target* so other files can vary."""
    target = Path(target)
    shutil.copytree(ROOT / APPROVED_REL, target / APPROVED_REL)
    for relative in TAGLINE_FILES:
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, destination)
    return target


def copy_gate_source(target):
    """Copy the minimum importable tree needed to run this gate elsewhere.

    Used by the end-to-end mutation control: the copy is not a git repository,
    so any assertion that needs commit history would be unable to run there.
    """
    target, ignore = Path(target), shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "canopy_features", target / "canopy_features", ignore=ignore)
    shutil.copytree(ROOT / "canopy_core", target / "canopy_core", ignore=ignore)
    shutil.copytree(ROOT / "tools" / "shell_packs", target / "tools" / "shell_packs",
                    ignore=ignore)
    shutil.copyfile(ROOT / "tools" / "check_shell_pack.py",
                    target / "tools" / "check_shell_pack.py")
    shutil.copytree(ROOT / APPROVED_REL, target / APPROVED_REL, ignore=ignore)
    (target / "tests").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__), target / "tests" / "test_c100_identity_pin_semantics.py")
    # The module under test imports the shared load-safety runner, so the copy
    # has to carry it: a subset copy that cannot import is not a gate, it is an
    # ImportError wearing a product failure's clothes.
    shutil.copyfile(ROOT / "tests" / "load_safety.py", target / "tests" / "load_safety.py")
    init = ROOT / "tests" / "__init__.py"
    if init.exists():
        shutil.copyfile(init, target / "tests" / "__init__.py")
    for relative in TAGLINE_FILES:
        shutil.copyfile(ROOT / relative, target / relative)
    return target


class ClassicIdentityPinTests(unittest.TestCase):
    def test_current_tree_has_no_identity_problems(self):
        self.assertEqual(classic_identity_problems(), [])

    def test_manifest_declares_exactly_the_approved_asset_set(self):
        self.assertEqual(sorted(declared_assets(ROOT / APPROVED_REL)),
                         sorted(EXPECTED_APPROVED_PATHS))
        self.assertEqual(sorted(p.name for p in
                                (ROOT / APPROVED_REL / "icons").glob("*.png")),
                         sorted(EXPECTED_ICON_NAMES))

    def test_unrelated_trunk_movement_does_not_fail(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = copy_identity_inputs(Path(temp) / "tree")
            # Exactly the movement that turned the old SHA diff red: Classic
            # sources, Classic evidence docs and the preferences module all
            # change on trunk while identity inputs do not.
            (tree / "prototype/classic").mkdir(parents=True, exist_ok=True)
            (tree / "prototype/classic/Main.qml").write_text(
                "// rewritten Classic shell on trunk\n", encoding="utf-8")
            (tree / "prototype/classic/TerminalBackend.cpp").write_text(
                "// new feature, unrelated to identity\n", encoding="utf-8")
            (tree / "docs").mkdir(exist_ok=True)
            (tree / "docs/CLASSIC_BUILD_EVIDENCE.md").write_text(
                "new evidence record\n", encoding="utf-8")
            (tree / "docs/CLASSIC_BRAND_NEW_WORKSTREAM.md").write_text(
                "another merge\n", encoding="utf-8")
            (tree / "canopy_features/settings").mkdir(parents=True, exist_ok=True)
            (tree / "canopy_features/settings/persisted_preferences.py").write_text(
                "# unrelated refactor\n", encoding="utf-8")
            self.assertEqual(classic_identity_problems(tree), [])

    def test_icon_byte_change_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = copy_identity_inputs(Path(temp) / "tree")
            icon = tree / APPROVED_REL / "icons/Terminal_Option_4.png"
            data = bytearray(icon.read_bytes())
            data[-1] ^= 0xFF
            icon.write_bytes(bytes(data))
            problems = classic_identity_problems(tree)
            self.assertIn("approved asset bytes changed: icons/Terminal_Option_4.png",
                          problems)

    def test_wallpaper_byte_change_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = copy_identity_inputs(Path(temp) / "tree")
            wallpaper = tree / APPROVED_REL / "wallpaper/canopy-wave-preview.png"
            data = bytearray(wallpaper.read_bytes())
            data[0] ^= 0x01
            wallpaper.write_bytes(bytes(data))
            problems = classic_identity_problems(tree)
            self.assertIn(
                "approved asset bytes changed: wallpaper/canopy-wave-preview.png",
                problems)

    def test_manifest_digest_edit_alone_fails(self):
        """Editing the identity record without the art is still a change."""
        with tempfile.TemporaryDirectory() as temp:
            tree = copy_identity_inputs(Path(temp) / "tree")
            manifest_path = tree / APPROVED_REL / "manifest.json"
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["icons"][0]["sha256"] = "0" * 64
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            problems = classic_identity_problems(tree)
            self.assertIn("approved asset bytes changed: icons/Browser_Option_3.png",
                          problems)

    def test_approved_id_change_fails_end_to_end(self):
        """Rename the reserved id in a copy of the source and run the gate.

        The dataclass refuses to construct an unknown built-in id, so this
        mutates the module constant itself and re-runs the identity test in a
        subprocess against the copied tree. The copied tree is not a git
        repository: a commit-based test could not even have run there.
        """
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp) / "source"
            copy_gate_source(tree)
            module = tree / "canopy_features/settings/shell_pack_manifest.py"
            source = module.read_text(encoding="utf-8")
            mutated = source.replace('CLASSIC_BUILTIN_ID = "org.canopy.classic"',
                                     'CLASSIC_BUILTIN_ID = "org.canopy.classic.v2"', 1)
            self.assertNotEqual(mutated, source)
            module.write_text(mutated, encoding="utf-8")
            # A nested interpreter is bounded by its exit status, not by a
            # wall-clock schedule: on a loaded host the same run takes longer
            # and a 180 s bound would turn slowness into a product failure.
            result = load_safety.run_guarded(
                [sys.executable, "-m", "unittest",
                 "tests.test_c100_identity_pin_semantics."
                 "ClassicIdentityPinTests.test_current_tree_has_no_identity_problems"],
                cwd=str(tree),
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn("Classic identity field changed: builtin_id",
                          result.stderr)

    def test_classic_gaining_capabilities_fails(self):
        definition = m.PackDefinition(
            builtin_id=m.CLASSIC_BUILTIN_ID,
            manifest_id=m.CLASSIC_BUILTIN_ID,
            name="Classic",
            capabilities=frozenset({"app-launcher"}),
            entrypoint="host-owned",
            source="built-in:approved-classic",
        )
        problems = classic_identity_problems(definition=definition)
        self.assertIn("Classic identity field changed: capabilities", problems)

    def test_asset_set_change_fails(self):
        declared = dict(declared_assets(ROOT / APPROVED_REL))
        declared["icons/Extra_Option_1.png"] = "0" * 64
        problems = classic_identity_problems(declared=declared)
        self.assertIn("undeclared approved asset: icons/Extra_Option_1.png",
                      problems)
        del declared["icons/Extra_Option_1.png"]
        del declared["icons/Music_Option_3.png"]
        problems = classic_identity_problems(declared=declared)
        self.assertIn("approved asset no longer declared: icons/Music_Option_3.png",
                      problems)

    def test_tagline_change_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = copy_identity_inputs(Path(temp) / "tree")
            readme = tree / "README.md"
            readme.write_text(
                readme.read_text(encoding="utf-8").replace(TAGLINE, "The Familiar Feel."),
                encoding="utf-8")
            problems = classic_identity_problems(tree)
            self.assertIn("tagline changed or removed: README.md", problems)

    def test_no_literal_commit_sha_pin_in_identity_tests(self):
        """A pin to a commit that is not a PR head or a released tag is banned.

        A merge can invalidate it at any time, which is precisely the defect
        this module exists to remove. SHA-256 asset digests are 64 hex digits
        and are the identity inputs, so they are allowed and excluded here.
        """
        for name in ("test_native_shell_packs_catalog.py",
                     "test_c100_identity_pin_semantics.py"):
            source = (Path(__file__).resolve().parent / name).read_text(encoding="utf-8")
            self.assertEqual(COMMIT_SHA40.findall(source), [], name)
            self.assertEqual(
                [match.group(2) for match in SHORT_REV_LITERAL.finditer(source)
                 if not HEX64_RUN.fullmatch(match.group(2))],
                [], name)
        catalog = (Path(__file__).resolve().parent /
                   "test_native_shell_packs_catalog.py").read_text(encoding="utf-8")
        self.assertEqual(GIT_COMMAND.findall(catalog), [],
                         "identity test still delegates its verdict to git history")


if __name__ == "__main__":
    unittest.main()
