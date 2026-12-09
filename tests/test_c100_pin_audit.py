"""C100: read-only audit of every visual and asset pin.

Every test runs against a temporary copy of the pin tables and temporary copies
of the pinned bytes.  The real repository files are never edited; the two
integration tests read them read-only to prove full discovery and honest
reporting at the current commit.
"""
from __future__ import annotations

import ast
import contextlib
import hashlib
import io
import json
import os
import pprint
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.qa import pin_audit

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest child took 1.63 s, the median child
# 0.56 s.  The bound is six times the median, never less than twice the
# slowest observation, rounded up to a 30 s multiple; the per-site table is
# pinned in tests/test_c100_subprocess_bounds.py (MEASUREMENTS).
CHILD_TIMEOUT_SECONDS = 30

REPO = Path(__file__).resolve().parents[1]
GIT = shutil.which("git")

QML_FILES = (
    "PreviewWindow.qml",
    "LauncherOverlay.qml",
    "QuickControlsOverlay.qml",
    "SettingsPanel.qml",
    "NotificationCenter.qml",
)
RENDERED_FILES = ("SettingsPanel.qml", "QuickControlsOverlay.qml")
RAW_FILES = (
    "canopy_features/dock/display_change_response.py",
    "docs/NATIVE_DISPLAY_RESPONSE.md",
)
BLOB_FILES = (
    "prototype/classic/assets/approved/icons/Browser_Option_3.png",
    "prototype/classic/assets/approved/wallpaper/Wall.png",
    "prototype/classic/assets/approved/manifest.json",
)
PROTECTED_FILES = (
    "prototype/classic/assets/approved/wallpaper/Wall.png",
    "prototype/classic/assets/owner_icons_20261126/icons/Browser.png",
    "prototype/classic/Theme.qml",
)
WALLPAPER = "prototype/classic/assets/approved/wallpaper/Wall.png"
ICON = "prototype/classic/assets/approved/icons/Browser_Option_3.png"
PROTECTED_ICON = (
    "prototype/classic/assets/owner_icons_20261126/icons/Browser.png"
)


def qml_text(name: str) -> str:
    return (
        "import QtQuick\n"
        "Item {\n"
        "    // A11Y-ANNOUNCE-BEGIN\n"
        '    Accessible.announce("%s", Accessible.Assertive)\n'
        "    // A11Y-ANNOUNCE-END\n"
        '    Accessible.name: "%s status"\n'
        "    property int dockSize: 96\n"
        "    visible: opened\n"
        '    Text { text: "%s" }\n'
        "}\n" % (name, name, name)
    )


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _blob_sha1(raw: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0"
                        + raw).hexdigest()


def _write(root: Path, relative: str, raw: bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


def _scope_node(tree: ast.Module, scope: str) -> ast.AST:
    matches = [node for node in ast.walk(tree)
               if isinstance(node, ast.FunctionDef) and node.name == scope]
    if len(matches) != 1:
        raise AssertionError("scope %s not found once" % scope)
    return matches[0]


def _replace_assignment(source: str, name: str, value, scope: str = "") -> str:
    """Rewrite one literal assignment in a temporary copy of a pin module."""

    tree = ast.parse(source)
    search = _scope_node(tree, scope) if scope else tree
    target = None
    for node in ast.walk(search):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        if any(isinstance(item, ast.Name) and item.id == name
               for item in targets):
            target = node
            break
    if target is None:
        raise AssertionError("%s not found" % name)
    lines = source.splitlines(keepends=True)
    original = lines[target.lineno - 1]
    indent = original[:len(original) - len(original.lstrip())]
    literal = indent + name + " = " + pprint.pformat(value, width=88) + "\n"
    lines[target.lineno - 1:target.end_lineno] = [literal]
    return "".join(lines)


def _git(root: Path, *arguments: str) -> None:
    completed = run_required(
        ["git", "-C", str(root), "-c", "user.name=Pin Audit QA",
         "-c", "user.email=qa@example.invalid", *arguments],
        CHILD_TIMEOUT_SECONDS, label="git " + " ".join(arguments))
    if completed.returncode != 0:
        raise RuntimeError("%s failed rc=%d: %s"
                           % (" ".join(arguments), completed.returncode,
                              completed.stderr.strip()))


def _commit(root: Path, message: str = "pin audit fixture") -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)


def _replace_table(path: Path, name: str, value, scope: str = "") -> None:
    path.write_text(
        _replace_assignment(path.read_text(encoding="utf-8"), name, value,
                            scope),
        encoding="utf-8")


def build_repo(root: Path) -> Path:
    """Build a temporary tree carrying copies of every pin table."""

    texts = {name: qml_text(name) for name in QML_FILES}
    for name, text in texts.items():
        _write(root, "prototype/classic/" + name, text.encode("utf-8"))
    for relative in RAW_FILES:
        _write(root, relative, ("contents of " + relative + "\n").encode())
    _write(root, ICON, b"synthetic approved icon\n")
    _write(root, WALLPAPER, b"synthetic approved wallpaper\n")
    _write(root, PROTECTED_ICON, b"synthetic owner icon\n")
    _write(root, "prototype/classic/Theme.qml", b"import QtQuick\nItem {}\n")
    # The dock-intent module pins main.cpp's bytes; the fixture needs its own
    # copy of both so the whole-file and committed-blob kinds have something to
    # recompute instead of failing closed on a missing table.
    _write(root, "prototype/classic/main.cpp", b"// synthetic main.cpp\n")
    _write(root, "prototype/classic/assets/approved/manifest.json",
           json.dumps({
               "schema_version": 1,
               "icons": [{
                   "name": "Browser",
                   "path": "icons/Browser_Option_3.png",
                   "sha256": _sha256((root / ICON).read_bytes()),
               }],
               "wallpaper": {
                   "name": "Wall",
                   "path": "wallpaper/Wall.png",
                   "sha256": _sha256((root / WALLPAPER).read_bytes()),
               },
           }, indent=1).encode("utf-8"))

    a11y_module = pin_audit._import_module(
        REPO / "tests/test_classic_status_a11y.py")
    rendered_module = pin_audit._import_module(
        REPO / "tests/test_nd041_native_settings_controls_wiring.py")

    a11y_table = {
        name: _sha256(a11y_module.visual_projection(texts[name])
                      .encode("utf-8"))
        for name in QML_FILES}
    rendered_table = {
        name: _sha256(rendered_module.rendered_visual_half(texts[name])
                      .encode("utf-8"))
        for name in RENDERED_FILES}

    a11y_path = root / "tests/test_classic_status_a11y.py"
    a11y_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO / "tests/test_classic_status_a11y.py", a11y_path)
    _replace_table(a11y_path, "BASE_VISUAL_PROJECTION_SHA256", a11y_table)

    rendered_path = root / (
        "tests/test_nd041_native_settings_controls_wiring.py")
    shutil.copyfile(
        REPO / "tests/test_nd041_native_settings_controls_wiring.py",
        rendered_path)
    _replace_table(rendered_path, "RENDERED_VISUAL_SHA256", rendered_table)

    raw_path = root / "tests/test_native_display_response.py"
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO / "tests/test_native_display_response.py", raw_path)
    _replace_table(raw_path, "MERGED_SHA256", {
        relative: _sha256((root / relative).read_bytes())
        for relative in RAW_FILES})

    blob_path = root / "tests/test_classic_qt_source.py"
    shutil.copyfile(REPO / "tests/test_classic_qt_source.py", blob_path)
    _replace_table(
        blob_path, "pinned",
        {relative: _blob_sha1((root / relative).read_bytes())
         for relative in BLOB_FILES},
        pin_audit.KINDS[3].scope)

    wiring_path = root / "tests/test_c100_dock_intent_wiring.py"
    shutil.copyfile(REPO / "tests/test_c100_dock_intent_wiring.py", wiring_path)
    payload = (root / "prototype/classic/main.cpp").read_bytes()
    _replace_table(wiring_path, "MAIN_CPP_SHA256",
                   {"prototype/classic/main.cpp": _sha256(payload)})
    _replace_table(wiring_path, "MAIN_CPP_GIT_BLOB_SHA1",
                   {"prototype/classic/main.cpp": _blob_sha1(payload)})

    guard_path = root / "tools/protected_asset_guard.py"
    guard_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO / "tools/protected_asset_guard.py", guard_path)
    _replace_table(guard_path, "PROTECTED_FILES", {
        relative: (_sha256((root / relative).read_bytes()),
                   len((root / relative).read_bytes()))
        for relative in PROTECTED_FILES})

    if GIT:
        _git(root, "init", "-q")
        _commit(root)
    return root


def _run_cli(*argv: str) -> int:
    with contextlib.redirect_stdout(io.StringIO()):
        return pin_audit.main(list(argv))


_TEMPLATE_DIR: "tempfile.TemporaryDirectory | None" = None


def _template() -> Path:
    """Build the immutable fixture tree once per test module."""

    global _TEMPLATE_DIR
    if _TEMPLATE_DIR is None:
        _TEMPLATE_DIR = tempfile.TemporaryDirectory(prefix="pin-audit-template-")
        build_repo(Path(_TEMPLATE_DIR.name))
    return Path(_TEMPLATE_DIR.name)


def tearDownModule() -> None:
    global _TEMPLATE_DIR
    if _TEMPLATE_DIR is not None:
        _TEMPLATE_DIR.cleanup()
        _TEMPLATE_DIR = None


class TempRepoFixture(unittest.TestCase):
    """One immutable template tree, copied fresh for every test.

    The git directory is only copied by classes that exercise committed-blob
    semantics; every other audit injects a reader over the working-tree bytes,
    which keeps the suite fast and independent of a git installation.
    """

    with_git = False

    def setUp(self) -> None:
        self._temp_dir = tempfile.mkdtemp(prefix="pin-audit-")
        self.root = Path(self._temp_dir)
        shutil.copytree(
            _template(), self.root, dirs_exist_ok=True,
            ignore=None if self.with_git else shutil.ignore_patterns(".git"))

    def tearDown(self) -> None:
        shutil.rmtree(self._temp_dir, ignore_errors=True)

    def audit(self) -> pin_audit.AuditReport:
        if getattr(self, "_report", None) is None:
            self._report = pin_audit.audit(
                self.root, blob_reader=self._worktree_blob)
        return self._report

    def _worktree_blob(self, relative: str) -> bytes | None:
        path = self.root / relative
        return path.read_bytes() if path.is_file() else None

    def pin(self, kind: str, relative: str) -> pin_audit.Pin:
        for pin in self.audit().pins:
            if pin.kind == kind and pin.file == relative:
                return pin
        raise AssertionError("no %s pin for %s" % (kind, relative))

    def mutate(self, relative: str, suffix: bytes = b"-changed\n") -> Path:
        self._report = None
        path = self.root / relative
        path.write_bytes(path.read_bytes() + suffix)
        return path


_REAL_REPORT: "pin_audit.AuditReport | None" = None


def real_report() -> pin_audit.AuditReport:
    """Audit this repository once; every read-only test shares the snapshot."""

    global _REAL_REPORT
    if _REAL_REPORT is None:
        _REAL_REPORT = pin_audit.audit(REPO)
    return _REAL_REPORT


class DiscoveryTests(unittest.TestCase):
    def test_real_repo_discovers_every_kind(self):
        report = real_report()
        self.assertEqual(report.errors, [])
        self.assertEqual({pin.kind for pin in report.pins},
                         {kind.key for kind in pin_audit.KINDS})

    def test_real_repo_pin_inventory(self):
        counts = {}
        for pin in real_report().pins:
            counts[pin.kind] = counts.get(pin.kind, 0) + 1
        self.assertEqual(counts, {
            "visual_projection": 5,
            "rendered_visual": 2,
            "file_sha256": 9,
            "git_blob_sha1": 13,
            "protected_asset": 12,
            "manifest_asset": 9,
        })

    def test_real_repo_has_no_unreadable_source(self):
        report = real_report()
        self.assertEqual([pin.file for pin in report.missing], [])
        self.assertEqual(report.errors, [])

    def test_not_audited_disclosure_names_real_constants(self):
        for module, constant in pin_audit.NOT_AUDITED:
            source = (REPO / module).read_text(encoding="utf-8")
            names = {node.target.id for node in ast.walk(ast.parse(source))
                     if isinstance(node, ast.AnnAssign)
                     and isinstance(node.target, ast.Name)}
            names |= {target.id for node in ast.walk(ast.parse(source))
                      if isinstance(node, ast.Assign)
                      for target in node.targets
                      if isinstance(target, ast.Name)}
            self.assertIn(constant, names, "%s:%s" % (module, constant))


class FixtureTests(TempRepoFixture):
    def test_temporary_copy_matches_every_pin(self):
        report = self.audit()
        self.assertEqual(report.errors, [])
        self.assertEqual(report.stale, [])
        self.assertEqual(report.missing, [])
        self.assertEqual(len(report.pins), 19)


@unittest.skipUnless(GIT, "git is required for committed-blob semantics")
class GitPinTests(TempRepoFixture):
    """Committed-blob semantics and CLI exit codes on a real git tree."""

    with_git = True

    def audit(self) -> pin_audit.AuditReport:
        if getattr(self, "_report", None) is None:
            self._report = pin_audit.audit(self.root)
        return self._report

    def test_stale_git_blob_pin_reports_new_blob_digest(self):
        relative = BLOB_FILES[0]
        mutated = self.mutate(relative)
        _commit(self.root, "change pinned blob")
        pin = self.pin("git_blob_sha1", relative)
        self.assertEqual(pin.status, pin_audit.STALE)
        self.assertEqual(pin.candidate, _blob_sha1(mutated.read_bytes()))

    def test_dirty_worktree_keeps_committed_blob_pin_and_warns(self):
        relative = BLOB_FILES[1]
        self.mutate(relative)
        pin = self.pin("git_blob_sha1", relative)
        self.assertEqual(pin.status, pin_audit.MATCH)
        self.assertIn("working tree differs", pin.note)

    REPORT_MODE_EXITS_ZERO_FOR_MATCH_ROWS = (
        (
            'test_report_mode_exits_zero_for_match',
            'report',
            '--root',
            0,
        ),
        (
            'test_check_mode_exits_zero_for_match',
            'check',
            '--root',
            0,
        ),
    )

    def test_report_mode_exits_zero_for_match_rows(self):
        for label, *row in self.REPORT_MODE_EXITS_ZERO_FOR_MATCH_ROWS:
            with self.subTest(label):
                self.setUp()
                self.assertEqual(_run_cli(row[0], row[1], str(self.root)), row[2])

    REPORT_MODE_STILL_EXITS_ZERO_WHEN_STALE_ROWS = (
        (
            'test_report_mode_still_exits_zero_when_stale',
            'prototype/classic/PreviewWindow.qml',
            'report',
            '--root',
            0,
        ),
        (
            'test_check_mode_exits_one_when_stale',
            'prototype/classic/PreviewWindow.qml',
            'check',
            '--root',
            1,
        ),
    )

    def test_report_mode_still_exits_zero_when_stale_rows(self):
        for label, *row in self.REPORT_MODE_STILL_EXITS_ZERO_WHEN_STALE_ROWS:
            with self.subTest(label):
                self.setUp()
                self.mutate(row[0])
                self.assertEqual(_run_cli(row[1], row[2], str(self.root)), row[3])


class StalePinTests(TempRepoFixture):
    STALE_PROJECTION_ROWS = (
        ("test_stale_visual_projection_uses_projection_function",
         "prototype/classic/PreviewWindow.qml",
         "tests/test_classic_status_a11y.py",
         "visual_projection", "visual_projection"),
        ("test_stale_rendered_visual_uses_rendered_half",
         "prototype/classic/SettingsPanel.qml",
         "tests/test_nd041_native_settings_controls_wiring.py",
         "rendered_visual_half", "rendered_visual"),
    )

    def test_stale_projection_rows(self):
        for (label, relative, module_path, projector,
             kind) in self.STALE_PROJECTION_ROWS:
            with self.subTest(label):
                self.setUp()
                mutated = self.mutate(relative)
                text = mutated.read_text(encoding="utf-8")
                module = pin_audit._import_module(REPO / module_path)
                expected = _sha256(getattr(module, projector)(text)
                                   .encode("utf-8"))
                pin = self.pin(kind, relative)
                self.assertEqual(pin.status, pin_audit.STALE)
                self.assertEqual(pin.candidate, expected)
                # The projection is not a raw whole-file hash.
                self.assertNotEqual(pin.candidate,
                                    _sha256(text.encode("utf-8")))

    def test_stale_raw_sha256_is_whole_file_hash(self):
        relative = RAW_FILES[0]
        mutated = self.mutate(relative)
        pin = self.pin("file_sha256", relative)
        self.assertEqual(pin.status, pin_audit.STALE)
        self.assertEqual(pin.candidate,
                         _sha256(mutated.read_bytes()))

    def test_stale_protected_asset_digest(self):
        mutated = self.mutate(PROTECTED_FILES[2])
        pin = self.pin("protected_asset", PROTECTED_FILES[2])
        self.assertEqual(pin.status, pin_audit.STALE)
        self.assertEqual(pin.candidate, _sha256(mutated.read_bytes()))
        self.assertEqual(pin.extra["computed_bytes"], len(mutated.read_bytes()))

    def test_stale_protected_asset_byte_count(self):
        relative = PROTECTED_FILES[0]
        mutated = self.mutate(relative)
        pin = self.pin("protected_asset", relative)
        self.assertEqual(pin.status, pin_audit.STALE)
        self.assertEqual(pin.extra["computed_bytes"], len(mutated.read_bytes()))
        self.assertIn("byte count", pin.note)

    def test_stale_manifest_asset(self):
        mutated = self.mutate(ICON)
        pin = self.pin("manifest_asset", ICON)
        self.assertEqual(pin.status, pin_audit.STALE)
        self.assertEqual(pin.candidate, _sha256(mutated.read_bytes()))

    def test_render_prints_recorded_computed_and_replacement(self):
        self.mutate("prototype/classic/PreviewWindow.qml")
        report = self.audit()
        text = pin_audit.render(report)
        stale = report.stale[0]
        self.assertIn("STALE", text)
        self.assertIn(stale.recorded, text)
        self.assertIn(stale.computed, text)
        self.assertIn("replace  " + stale.computed, text)
        self.assertIn(stale.function, text)
        self.assertIn("Refresh", text)
        self.assertIn("BASE_VISUAL_PROJECTION_SHA256", text)

    def test_refresh_line_uses_the_table_key_not_the_repo_path(self):
        self.mutate("prototype/classic/PreviewWindow.qml")
        pin = self.pin("visual_projection", "prototype/classic/PreviewWindow.qml")
        line = pin_audit._refresh_line(pin)
        self.assertIn("BASE_VISUAL_PROJECTION_SHA256['PreviewWindow.qml']",
                      line)
        self.assertNotIn("prototype/classic/PreviewWindow.qml", line)

    def test_refresh_line_is_copy_pastable_for_byte_counted_pin(self):
        self.mutate(PROTECTED_FILES[0])
        pin = self.pin("protected_asset", PROTECTED_FILES[0])
        line = pin_audit._refresh_line(pin)
        self.assertIn("PROTECTED_FILES", line)
        self.assertIn(pin.candidate, line)
        self.assertIn(str(pin.extra["computed_bytes"]), line)


class FailClosedTests(TempRepoFixture):
    def test_missing_visual_source_fails_closed(self):
        (self.root / "prototype/classic/PreviewWindow.qml").unlink()
        report = self.audit()
        pin = next(pin for pin in report.pins
                   if pin.file == "prototype/classic/PreviewWindow.qml")
        self.assertEqual(pin.status, pin_audit.SOURCE_MISSING)
        self.assertIsNone(pin.computed)
        self.assertEqual(report.exit_code("report"), pin_audit.EXIT_ERROR)

    def test_missing_protected_asset_fails_closed(self):
        (self.root / PROTECTED_ICON).unlink()
        report = self.audit()
        pin = next(pin for pin in report.pins
                   if pin.file == PROTECTED_ICON)
        self.assertEqual(pin.status, pin_audit.SOURCE_MISSING)
        self.assertEqual(report.exit_code("check"), pin_audit.EXIT_ERROR)

    def test_missing_pin_module_fails_closed(self):
        (self.root / "tests/test_classic_status_a11y.py").unlink()
        report = self.audit()
        self.assertTrue(report.errors)
        self.assertIn("test_classic_status_a11y.py", " ".join(report.errors))
        self.assertEqual(report.exit_code("check"), pin_audit.EXIT_ERROR)

    def test_unrecognised_pin_table_fails_closed(self):
        path = self.root / "tests/test_classic_status_a11y.py"
        path.write_text(
            path.read_text(encoding="utf-8")
            + "\nEXTRA_VISUAL_SHA256 = {'x': '" + "0" * 64 + "'}\n",
            encoding="utf-8")
        report = self.audit()
        self.assertTrue(any("unrecognised pin table" in error
                            for error in report.errors))
        self.assertEqual(report.exit_code("report"), pin_audit.EXIT_ERROR)

    def test_malformed_pin_value_fails_closed(self):
        path = self.root / "tests/test_classic_status_a11y.py"
        source = path.read_text(encoding="utf-8")
        path.write_text(_replace_assignment(
            source, "BASE_VISUAL_PROJECTION_SHA256",
            {"PreviewWindow.qml": "not-a-digest"}), encoding="utf-8")
        report = self.audit()
        self.assertTrue(any("malformed pin value" in error
                            for error in report.errors))
        self.assertEqual(report.exit_code("check"), pin_audit.EXIT_ERROR)

    def test_malformed_manifest_fails_closed(self):
        path = self.root / "prototype/classic/assets/approved/manifest.json"
        path.write_text('{"icons": [{"name": "Browser"}], '
                        '"wallpaper": {"path": "wallpaper/Wall.png", '
                        '"sha256": "' + "0" * 64 + '"}}', encoding="utf-8")
        report = self.audit()
        self.assertTrue(any("icons[0] has no path" in error
                            for error in report.errors))
        self.assertEqual(report.exit_code("report"), pin_audit.EXIT_ERROR)

    def test_missing_pin_table_fails_closed(self):
        path = self.root / "tools/protected_asset_guard.py"
        source = path.read_text(encoding="utf-8")
        path.write_text(_replace_assignment(
            source, "PROTECTED_FILES", {"unused": ("0" * 64, 0)})
            .replace("PROTECTED_FILES =", "PROTECTED_ASSETS =", 1),
            encoding="utf-8")
        report = self.audit()
        self.assertTrue(any("PROTECTED_FILES" in error
                            for error in report.errors))
        self.assertEqual(report.exit_code("check"), pin_audit.EXIT_ERROR)


class ReadOnlyTests(TempRepoFixture):
    def test_audit_never_opens_a_file_for_writing(self):
        real_open = io.open
        real_builtin_open = open
        real_os_open = os.open

        def guarded_open(file, mode="r", *args, **kwargs):
            if isinstance(file, int):
                return real_open(file, mode, *args, **kwargs)
            if isinstance(mode, str) and any(
                    flag in mode for flag in "wax+"):
                raise AssertionError("write-mode open: %r %r" % (file, mode))
            return real_open(file, mode, *args, **kwargs)

        def guarded_builtin_open(file, mode="r", *args, **kwargs):
            if isinstance(file, int):
                return real_builtin_open(file, mode, *args, **kwargs)
            if isinstance(mode, str) and any(
                    flag in mode for flag in "wax+"):
                raise AssertionError("write-mode open: %r %r" % (file, mode))
            return real_builtin_open(file, mode, *args, **kwargs)

        def guarded_os_open(path, flags, *args, **kwargs):
            if flags & (os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT
                        | os.O_TRUNC):
                raise AssertionError("write-mode os.open: %r" % (path,))
            return real_os_open(path, flags, *args, **kwargs)

        self.mutate("prototype/classic/PreviewWindow.qml")
        with mock.patch("io.open", guarded_open), \
                mock.patch("builtins.open", guarded_builtin_open), \
                mock.patch("os.open", guarded_os_open):
            report = self.audit()
        self.assertEqual(report.errors, [])
        self.assertTrue(report.stale)

    def test_audit_writes_no_bytecode_cache(self):
        report = self.audit()
        self.assertEqual(report.errors, [])
        self.assertFalse((self.root / "tests/__pycache__").exists())
        self.assertFalse((self.root / "tools/__pycache__").exists())
        self.assertFalse((self.root / "tools/qa/__pycache__").exists())


class ExplainTests(unittest.TestCase):
    def test_explain_lists_one_line_per_kind(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = pin_audit.main(["explain"])
        lines = [line for line in stream.getvalue().splitlines() if line]
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), len(pin_audit.KINDS))
        for kind in pin_audit.KINDS:
            self.assertTrue(any(line.startswith(kind.key) for line in lines))
        self.assertTrue(all("(" in line for line in lines))

    def test_usage_names_default_mode_and_exit_codes(self):
        doc = pin_audit.__doc__ or ""
        self.assertIn("report", doc)
        self.assertIn("check", doc)
        self.assertIn("exit 1", doc.lower())


if __name__ == "__main__":
    unittest.main()
