"""Lexical integrity checks for the Canopy Classic QML tree (no Qt, no display).

This is a *lexical* check over the QML source text. It reads files, masks
comments and string literals, and compares identifiers against the ones the
same file declares. It cannot prove that a binding evaluates, that a property
exists on a C++ type, that a type annotation is correct, or that a signal
carries the arguments a handler expects. A green result does NOT mean the
window renders: it only means the tree does not contain the specific,
mechanically visible defects listed below.

What is checked, with file and line, as a hard failure:

* ``id:`` referenced as ``someId.property`` but never declared in that file;
* an ``id:`` declared twice in one file;
* a quoted local import whose path does not exist;
* a QML file that is not valid UTF-8;
* a QML file larger than ``MAX_FILE_BYTES``;
* two files declaring the same singleton component name.

The duplicate-id rule is file-wide, which is stricter than the QML engine: two
inline components may legally reuse an id name in separate scopes, and this
check still reports it. That is deliberate — a shadowed id is cheap to look at
and expensive to debug inside a running window.

What is reported but not failed (classification is heuristic):

* a component used as a type that resolves neither to a file in the same
  directory nor to a type of a module the file imports. The report says which
  name could not be classified. The real tree asserts this report is empty, so
  the limit is visible instead of silently ignored.

The analyzer lives in this test file on purpose: it is test-only scaffolding,
not a shipped parser.
"""
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import tempfile
import unittest

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent
CLASSIC_DIR = REPO_ROOT / "prototype" / "classic"
CLASSIC_CMAKE = CLASSIC_DIR / "CMakeLists.txt"
CLASSIC_MAIN = CLASSIC_DIR / "main.cpp"

# A single QML source file this large is almost certainly a generated blob or
# an accidental paste, and lexical parsing it would hide the real problem.
MAX_FILE_BYTES = 256 * 1024

# JavaScript / QML names that are always in scope inside a binding. Only names
# that can sensibly appear as the left side of a dotted reference are listed.
JS_GLOBALS = frozenset(
    {
        "arguments", "Array", "Boolean", "console", "Date", "decodeURI",
        "decodeURIComponent", "encodeURI", "encodeURIComponent", "Error",
        "globalThis", "Infinity", "isNaN", "JSON", "Math", "NaN", "Number",
        "Object", "parseFloat", "parseInt", "RegExp", "String", "this",
        "TypeError", "undefined",
    }
)

# Built-in QML object properties that are legally dotted as ``group.member``
# without any declaration in the file. This is a curated list of the grouped
# properties the shipped shell uses; an unknown name here surfaces as an
# unresolved-id finding rather than being silently ignored.
QML_BUILTIN_PROPERTIES = frozenset(
    {
        "anchors", "border", "children", "childrenRect", "contentItem", "font",
        "margins", "padding", "palette", "parent", "state", "states",
        "transitions",
    }
)

# Host-injected context properties. QML sees these as bare identifiers; the
# host registers them with setContextProperty in main.cpp. The allowlist is a
# snapshot and ``HostContextPropertyTests`` fails if main.cpp stops registering
# one of them, so stale entries cannot accumulate silently.
HOST_CONTEXT_PROPERTIES = frozenset(
    {
        "canopyApprovedIconBase", "canopyApprovedMasterWallpaperUrl",
        "canopyApprovedMode", "canopyApprovedWallpaperUrl",
        "canopyFileManagerBackend", "canopyHostState", "canopyHostStatus",
        "canopyIconFramingReview", "canopyLandscapeWallpaperUrl",
        "canopyLauncherCatalog", "canopyNativeDisplay", "canopyNativeHostEvents",
        "canopyNotificationSource", "canopyOwnerIconsPreview",
        "canopyQuickControls",
        "canopyReducedMotion", "canopySettingsPreferences",
        "canopySettingsTargetLauncher", "canopyStartupClock",
        "canopyStatusAnnouncer", "canopySystemLaunchEnabled",
        "canopySystemLauncher", "canopyWindowActivation",
        "canopyWindowActivationState",
    }
)

# Types the Qt modules used by this tree provide. QtQuick re-exports the QtQml
# types, so each entry names the modules that may provide it; a type resolves
# only when the file imports one of them.
#
# Every non-local module the tree imports today has an entry, including
# modules that provide no type this tree names (``QtCore``): the table models
# the source, not the host. A resolver that only knows some of Qt would report
# the rest as "resolves neither to a .qml file ... nor to a module the file
# imports", which blames the tree for the table's gap. An import with no entry
# here (or a type missing from one) is the table's defect, never the tree's.
# Two entries deserve a note:
#
# * ``SystemPalette`` is registered by ``QtQuick`` (``QtQuick/SystemPalette``),
#   not by ``QtQuick.Controls``; that has been true since Qt 5 and is what the
#   tree's single ``import QtQuick`` line resolves it through.
# * ``Settings`` is only in ``Qt.labs.settings``. It is not a ``QtQml`` type,
#   and the QML module ships separately from ``qt6-declarative-dev`` on Debian
#   and Ubuntu, so a host can have the C++ library and no QML plugin at all.
#   That is a packaging fact about the host; it must not change this verdict.
QT_MODULE_TYPES = {
    "QtQuick": frozenset(
        {
            "Behavior", "Binding", "BorderImage", "Canvas", "ColorAnimation",
            "Column", "Component", "Connections", "DragHandler",
            "DropArea", "Flickable", "Flow", "FocusScope", "Grid", "GridView",
            "Image", "Instantiator", "IntValidator", "Item", "KeyNavigation",
            "Keys", "LayoutMirroring", "ListElement", "ListModel", "ListView",
            "Loader", "MouseArea", "NumberAnimation", "ParallelAnimation",
            "ParentAnimation", "PathView", "PropertyAnimation", "QtObject",
            "Rectangle", "Repeater", "Row", "Scale", "SequentialAnimation",
            "ShaderEffect", "ShaderEffectSource", "Shortcut", "SpringAnimation",
            "State", "SystemPalette", "TapHandler", "Text", "TextEdit",
            "TextInput", "Timer", "Transition", "Window", "Screen",
        }
    ),
    "QtQuick.Controls": frozenset(
        {
            "ApplicationWindow", "BusyIndicator", "Button", "CheckBox",
            "ComboBox", "Dialog", "DialogButtonBox", "Frame", "GroupBox",
            "ItemDelegate", "Label", "Menu", "MenuBar", "MenuItem",
            "MenuSeparator", "PageIndicator", "Pane", "Popup", "ProgressBar",
            "RadioButton", "ScrollBar", "ScrollView", "Slider", "SpinBox",
            "SplitView", "StackView", "Switch", "TabBar", "TabButton",
            "TextArea", "TextField", "ToolBar", "ToolButton", "ToolSeparator",
            "ToolTip",
        }
    ),
    "QtQuick.Layouts": frozenset(
        {"ColumnLayout", "GridLayout", "RowLayout", "StackLayout"}
    ),
    "QtQuick.Window": frozenset({"Screen", "Window"}),
    "QtQml": frozenset(
        {
            "Binding", "Component", "Connections", "DelegateModel",
            "Instantiator", "ListElement", "ListModel", "QtObject", "Repeater",
            "Timer",
        }
    ),
    # Qt 6.5 added a QML module that fronts QtCore's permission types
    # (QBluetoothPermission, QCalendarPermission, ...). The tree imports it and
    # names none of them, so the entry carries no type: the module is modelled
    # so the import is not silently unknown, and a later use of a permission
    # type still reports as unresolved until this table learns it.
    "QtCore": frozenset(),
    # ``Settings`` lives here and nowhere else; QtQml does not provide it.
    "Qt.labs.settings": frozenset({"Settings"}),
}

# C++ types registered by the tree's own QML module (qt_add_qml_module in
# prototype/classic/CMakeLists.txt). Kept separate from Qt's modules so the
# real-tree test can assert the module URI and QML_ELEMENT still exist.
LOCAL_MODULE_TYPES = {"Canopy.Classic": frozenset({"FileModel"})}

IMPORT_LINE = re.compile(
    r"""^import\s+
        (?:"(?P<path>[^"]+)"|(?P<module>[A-Za-z_][\w.]*))
        (?:\s+(?P<version>\d+(?:\.\d+)?))?
        (?:\s+as\s+(?P<alias>[A-Za-z_]\w*))?
        \s*$""",
    re.VERBOSE,
)
ID_DECL = re.compile(r"(?<![\w.$])id\s*:\s*([A-Za-z_]\w*)\s*(?=[\r\n;}]|$)")
PROPERTY_DECL = re.compile(
    r"(?:^|\n)[ \t]*(?:(?:readonly|required|default)[ \t]+)*property[ \t]+"
    r"(?:alias[ \t]+)?(?:[A-Za-z_][\w.]*(?:<[^>\n]*>)?[ \t]+)?([A-Za-z_]\w*)"
)
SIGNAL_DECL = re.compile(r"(?<![\w.])signal\s+([A-Za-z_]\w*)")
FUNCTION_DECL = re.compile(r"(?<![\w.])function\s*([A-Za-z_]\w*)?\s*\(([^)]*)\)")
LOCAL_DECL = re.compile(r"(?<![\w.])(?:let|const|var)\s+([A-Za-z_]\w*)")
CATCH_DECL = re.compile(r"\bcatch\s*\(\s*([A-Za-z_]\w*)")
INLINE_COMPONENT = re.compile(r"\bcomponent\s+([A-Z]\w*)\s*:")
DOTTED_REF = re.compile(r"(?<![\w.$])([a-z_][A-Za-z0-9_]*)\s*\.\s*[A-Za-z_][A-Za-z0-9_]*")
TYPE_USAGE = re.compile(r"(?:^|[\s{(,:;=])([A-Z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)?)\s*\{")
QT_ENUM = re.compile(r"\bQt\s*\.\s*([A-Za-z_]\w*)")
COMPONENT_COMPLETED = re.compile(r"\bComponent\s*\.\s*onCompleted\b")


@dataclass(frozen=True)
class Finding:
    """One mechanical defect, located by file and 1-based line."""

    path: str
    line: int
    code: str
    detail: str

    def __str__(self):
        return f"{self.path}:{self.line}: [{self.code}] {self.detail}"


@dataclass(frozen=True)
class Import:
    module: str
    version: str | None
    alias: str | None
    line: int
    is_local: bool


@dataclass
class ParsedFile:
    path: Path
    relpath: str
    imports: tuple[Import, ...] = ()
    ids: dict[str, int] = field(default_factory=dict)
    local_names: frozenset[str] = frozenset()
    # Property and signal names an instance of this component exposes, used to
    # resolve unqualified references inside another file's instance body.
    public_names: frozenset[str] = frozenset()
    dotted_refs: tuple[tuple[str, int], ...] = ()
    type_usages: tuple[tuple[str, int], ...] = ()
    inline_components: frozenset[str] = frozenset()
    qt_enums: tuple[str, ...] = ()
    component_on_completed: int = 0
    singleton: bool = False
    line_count: int = 0


@dataclass
class Report:
    files_parsed: int = 0
    ids_declared: int = 0
    id_references: int = 0
    component_types: int = 0
    qt_enum_usages: int = 0
    component_on_completed: int = 0
    imports: tuple[Import, ...] = ()
    findings: tuple[Finding, ...] = ()
    unresolved_types: tuple[Finding, ...] = ()

    @property
    def ok(self):
        return not self.findings


def _tempdir():
    """A scratch directory; honours TMPDIR so nothing lands in the system temp."""
    return tempfile.TemporaryDirectory(
        prefix="canopy-qml-integrity-", dir=os.environ.get("TMPDIR") or None
    )


def _blank_comments_and_strings(text):
    """Replace comments and string bodies with spaces, keeping every offset.

    Offsets are preserved so a match index still maps to the original line.
    Newlines inside block comments are kept so line numbers stay correct.
    """
    out = list(text)
    index, length = 0, len(text)
    while index < length:
        char = text[index]
        if char == "/" and index + 1 < length and text[index + 1] == "/":
            end = text.find("\n", index)
            end = length if end == -1 else end
            for position in range(index, end):
                out[position] = " "
            index = end
        elif char == "/" and index + 1 < length and text[index + 1] == "*":
            end = text.find("*/", index + 2)
            end = length if end == -1 else end + 2
            for position in range(index, end):
                if out[position] != "\n":
                    out[position] = " "
            index = end
        elif char in "\"'`":
            quote, end = char, index + 1
            while end < length:
                if text[end] == "\\":
                    end += 2
                    continue
                if text[end] == quote:
                    end += 1
                    break
                if text[end] == "\n":
                    break
                end += 1
            for position in range(index, min(end, length)):
                if out[position] != "\n":
                    out[position] = " "
            index = end
        else:
            index += 1
    return "".join(out)


def _line_of(text, offset):
    return text.count("\n", 0, offset) + 1


def _declared_names(masked):
    names = set(ID_DECL.findall(masked))
    names.update(PROPERTY_DECL.findall(masked))
    names.update(SIGNAL_DECL.findall(masked))
    for match in FUNCTION_DECL.finditer(masked):
        if match.group(1):
            names.add(match.group(1))
        for parameter in match.group(2).split(","):
            parameter = parameter.split("=")[0].strip()
            if re.fullmatch(r"[A-Za-z_]\w*", parameter):
                names.add(parameter)
    names.update(LOCAL_DECL.findall(masked))
    names.update(CATCH_DECL.findall(masked))
    return names


def _parse_imports(raw, masked):
    """Read import statements from raw text; masked text hides the paths."""
    imports = []
    for number, (raw_line, masked_line) in enumerate(
        zip(raw.splitlines(), masked.splitlines()), start=1
    ):
        if not masked_line.lstrip().startswith("import "):
            continue
        candidate = raw_line.split("//", 1)[0].strip()
        match = IMPORT_LINE.match(candidate)
        if match is None:
            continue
        if match.group("path") is not None:
            imports.append(
                Import(match.group("path"), match.group("version"),
                       match.group("alias"), number, True)
            )
        else:
            imports.append(
                Import(match.group("module"), match.group("version"),
                       match.group("alias"), number, False)
            )
    return tuple(imports)


def _parse_file(path, root, findings):
    try:
        data = path.read_bytes()
    except OSError as error:
        findings.append(Finding(_rel(path, root), 1, "unreadable", str(error)))
        return None
    if len(data) > MAX_FILE_BYTES:
        findings.append(
            Finding(
                _rel(path, root), 1, "too_large",
                f"{len(data)} bytes exceeds the {MAX_FILE_BYTES}-byte bound",
            )
        )
        return None
    try:
        raw = data.decode("utf-8")
    except UnicodeDecodeError as error:
        line = data[: error.start].count(b"\n") + 1
        findings.append(
            Finding(
                _rel(path, root), line, "not_utf8",
                f"invalid UTF-8 byte 0x{data[error.start]:02x} at offset "
                f"{error.start}",
            )
        )
        return None

    masked = _blank_comments_and_strings(raw)
    parsed = ParsedFile(path=path, relpath=_rel(path, root))
    parsed.line_count = raw.count("\n") + 1
    parsed.imports = _parse_imports(raw, masked)

    for match in ID_DECL.finditer(masked):
        name, line = match.group(1), _line_of(masked, match.start())
        if name in parsed.ids:
            findings.append(
                Finding(
                    parsed.relpath, line, "duplicate_id",
                    f"id '{name}' already declared on line {parsed.ids[name]}",
                )
            )
        else:
            parsed.ids[name] = line

    parsed.local_names = frozenset(_declared_names(masked))
    parsed.public_names = frozenset(
        PROPERTY_DECL.findall(masked) + SIGNAL_DECL.findall(masked)
    )
    parsed.inline_components = frozenset(INLINE_COMPONENT.findall(masked))
    parsed.singleton = bool(re.search(r"\bpragma\s+Singleton\b", masked))
    parsed.qt_enums = tuple(match.group(1) for match in QT_ENUM.finditer(masked))
    parsed.component_on_completed = len(COMPONENT_COMPLETED.findall(masked))
    parsed.dotted_refs = tuple(
        (match.group(1), _line_of(masked, match.start()))
        for match in DOTTED_REF.finditer(masked)
    )
    parsed.type_usages = tuple(
        (match.group(1), _line_of(masked, match.start()))
        for match in TYPE_USAGE.finditer(masked)
    )

    for imported in parsed.imports:
        if imported.is_local:
            target = (path.parent / imported.module).resolve()
            if not target.exists():
                findings.append(
                    Finding(
                        parsed.relpath, imported.line, "import_missing",
                        f'local import "{imported.module}" does not exist',
                    )
                )
    return parsed


def _rel(path, root):
    try:
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _module_types(module):
    return QT_MODULE_TYPES.get(module, frozenset()) | LOCAL_MODULE_TYPES.get(
        module, frozenset()
    )


def analyze_tree(*roots):
    """Parse every .qml file under each root and return a Report.

    Files that fail the size or UTF-8 check are counted as considered but not
    parsed: the finding already says why, and guessing at their contents would
    be worse than skipping them.
    """
    findings = []
    parsed_files = []
    for root in roots:
        root = Path(root)
        for path in sorted(root.rglob("*.qml")):
            parsed = _parse_file(path, root, findings)
            if parsed is not None:
                parsed_files.append(parsed)

    # Component names are resolved per directory, matching QML's implicit
    # component lookup: Type { } finds Type.qml next to the referencing file.
    components = {}
    for parsed in parsed_files:
        components.setdefault(parsed.path.parent, {})[parsed.path.stem] = parsed

    singletons = {}
    for parsed in parsed_files:
        if not parsed.singleton:
            continue
        for other in singletons.get(parsed.path.stem, ()):
            findings.append(
                Finding(
                    parsed.relpath, 1, "duplicate_singleton",
                    f"singleton '{parsed.path.stem}' already declared by "
                    f"{other.relpath}",
                )
            )
        singletons.setdefault(parsed.path.stem, []).append(parsed)

    unresolved_types = []
    references = 0
    types_seen = 0
    for parsed in parsed_files:
        siblings = components.get(parsed.path.parent, {})
        aliases = {
            imported.alias or imported.module
            for imported in parsed.imports
            if not imported.is_local
        }
        imported_modules = {
            imported.module for imported in parsed.imports if not imported.is_local
        }
        imported_types = set()
        for module in imported_modules:
            imported_types |= _module_types(module)

        # A property assigned on an imported component's instance is visible
        # unqualified inside that instance's body, so its declared names count
        # as known for this file. Ids are deliberately not imported: they are
        # file-scoped in QML.
        borrowed = set()
        for name, line in parsed.type_usages:
            types_seen += 1
            if name in parsed.inline_components:
                continue
            if name in siblings:
                borrowed |= siblings[name].public_names
                continue
            if "." in name:
                prefix, _, member = name.partition(".")
                if prefix in aliases and member in imported_types:
                    continue
                unresolved_types.append(
                    Finding(parsed.relpath, line, "unresolved_type",
                            f"namespaced type '{name}' cannot be classified")
                )
                continue
            if name in imported_types:
                continue
            unresolved_types.append(
                Finding(
                    parsed.relpath, line, "unresolved_type",
                    f"type '{name}' resolves neither to a .qml file beside this "
                    f"one nor to a module the file imports",
                )
            )

        known = parsed.local_names | set(parsed.ids) | borrowed
        for name, line in parsed.dotted_refs:
            references += 1
            if name in known or name in JS_GLOBALS:
                continue
            if name in QML_BUILTIN_PROPERTIES or name in HOST_CONTEXT_PROPERTIES:
                continue
            findings.append(
                Finding(
                    parsed.relpath, line, "unknown_id",
                    f"'{name}.', used as an id reference, is declared nowhere "
                    f"in this file (not an id, property, signal, function, "
                    f"local or host context property)",
                )
            )

    report = Report(
        files_parsed=len(parsed_files),
        ids_declared=sum(len(parsed.ids) for parsed in parsed_files),
        id_references=references,
        component_types=types_seen,
        qt_enum_usages=sum(len(parsed.qt_enums) for parsed in parsed_files),
        component_on_completed=sum(
            parsed.component_on_completed for parsed in parsed_files
        ),
        imports=tuple(
            imported for parsed in parsed_files for imported in parsed.imports
        ),
        findings=tuple(sorted(findings, key=lambda f: (f.path, f.line, f.code))),
        unresolved_types=tuple(
            sorted(unresolved_types, key=lambda f: (f.path, f.line, f.code))
        ),
    )
    return report


class _Fixture(unittest.TestCase):
    """Base class: a throwaway QML tree plus small report helpers."""

    def setUp(self):
        self._temp = _tempdir()
        self.root = Path(self._temp.name)

    def tearDown(self):
        self._temp.cleanup()

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def write_bytes(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def codes(self, report):
        return [finding.code for finding in report.findings]

    def assert_only(self, report, code, line):
        self.assertEqual(self.codes(report), [code], [str(f) for f in report.findings])
        self.assertEqual(report.findings[0].line, line, report.findings[0])

    def clean(self, *files):
        """Write fixture files, analyse the tree, assert no finding."""
        for relative, text in files:
            self.write(relative, text)
        report = analyze_tree(self.root)
        self.assertTrue(report.ok, [str(f) for f in report.findings])
        return report


CLEAN_THEME = """\
import QtQuick

QtObject {
    id: theme
    property int barHeight: 32
    property bool ready: false
}
"""

CLEAN_MAIN = """\
import QtQuick

Item {
    id: root
    Theme { id: theme }
    Rectangle {
        width: theme.barHeight
        height: root.height
    }
    Component.onCompleted: theme.ready = true
}
"""


class CleanTreeTests(_Fixture):
    def test_clean_fixture_tree_passes_with_counts(self):
        self.write("Theme.qml", CLEAN_THEME)
        self.write("Main.qml", CLEAN_MAIN)
        report = analyze_tree(self.root)
        self.assertEqual(
            [str(finding) for finding in report.findings], [], "clean tree flagged"
        )
        self.assertEqual(report.unresolved_types, ())
        self.assertEqual(report.files_parsed, 2)
        self.assertEqual(report.ids_declared, 3)       # theme (Theme.qml), root, theme
        self.assertEqual(report.id_references, 3)      # theme.barHeight, root.height, theme.ready
        self.assertEqual(report.component_types, 4)    # Item, QtObject, Theme, Rectangle
        self.assertEqual(report.component_on_completed, 1)
        self.assertTrue(report.ok)

    def test_declared_id_reference_passes(self):
        report = self.clean(
            ("Main.qml", "import QtQuick\n\nItem {\n    id: root\n    width: root.height\n}\n")
        )
        self.assertEqual(report.id_references, 1)

    PROPERTY_SIGNAL_FUNCTION_AND_LOCAL_NAMES_RESOLVE_ROWS = (
        (
            'test_property_signal_function_and_local_names_resolve',
            'Main.qml',
            'import QtQuick\n\nItem {\n    id: root\n    property var payload: ({ "alpha": 1 })\n    signal changed(string reason)\n\n    function apply(reason) {\n        let summary = payload.name\n        for (const entry of payload) {\n            if (entry.alpha === reason)\n                changed(reason)\n        }\n        return summary.length\n    }\n\n    onWidthChanged: apply("resize")\n}\n',
        ),
        (
            'test_builtin_grouped_properties_and_parent_resolve',
            'Main.qml',
            'import QtQuick\n\nItem {\n    id: root\n    Rectangle {\n        anchors.fill: parent\n        font.pixelSize: 12\n        border.width: 1\n    }\n}\n',
        ),
    )

    def test_property_signal_function_and_local_names_resolve_rows(self):
        for label, *row in self.PROPERTY_SIGNAL_FUNCTION_AND_LOCAL_NAMES_RESOLVE_ROWS:
            with self.subTest(label):
                self.setUp()
                self.clean((row[0], row[1]))


class UnknownIdTests(_Fixture):
    def test_unknown_id_reference_fails_with_file_and_line(self):
        self.write(
            "Main.qml",
            """\
import QtQuick

Item {
    id: root
    Rectangle {
        width: ghost.width
    }
}
""",
        )
        report = analyze_tree(self.root)
        self.assert_only(report, "unknown_id", 6)
        self.assertEqual(report.findings[0].path, "Main.qml")
        self.assertIn("ghost", report.findings[0].detail)

    UNKNOWN_ID_IN_BINDING_EXPRESSION_FAILS_ROWS = (
        (
            'test_unknown_id_in_binding_expression_fails',
            'Main.qml',
            'import QtQuick\n\nItem {\n    width: limit.availableWidth\n    height: 10\n}\n',
            'unknown_id',
            4,
        ),
        # A blanket "canopy* is host-injected" skip would hide this typo.
        (
            'test_unregistered_canopy_name_still_fails',
            'Main.qml',
            'import QtQuick\n\nItem {\n    width: canopyNotRegistered.value\n}\n',
            'unknown_id',
            4,
        ),
    )

    def test_unknown_id_in_binding_expression_fails_rows(self):
        for label, *row in self.UNKNOWN_ID_IN_BINDING_EXPRESSION_FAILS_ROWS:
            with self.subTest(label):
                self.setUp()
                self.write(row[0], row[1])
                report = analyze_tree(self.root)
                self.assert_only(report, row[2], row[3])

    HOST_CONTEXT_PROPERTY_IS_ALLOWED_ROWS = (
        (
            'test_host_context_property_is_allowed',
            'Main.qml',
            'import QtQuick\n\nItem {\n    width: canopyApprovedMode ? 1 : 0\n    height: canopyLandscapeWallpaperUrl.length\n}\n',
        ),
        (
            'test_id_reference_inside_line_comment_is_ignored',
            'Main.qml',
            'import QtQuick\n\nItem {\n    // ghost.width is only a comment\n    height: 3\n}\n',
        ),
    )

    def test_host_context_property_is_allowed_rows(self):
        for label, *row in self.HOST_CONTEXT_PROPERTY_IS_ALLOWED_ROWS:
            with self.subTest(label):
                self.setUp()
                self.clean((row[0], row[1]))

    def test_dotted_text_inside_string_literal_is_ignored(self):
        report = self.clean(
            ("Main.qml", 'import QtQuick\n\nItem {\n    objectName: "ghost.property"\n}\n')
        )
        self.assertEqual(report.id_references, 0)


class IdDeclarationTests(_Fixture):
    def test_duplicate_id_in_one_file_fails(self):
        self.write(
            "Main.qml",
            """\
import QtQuick

Item {
    id: shared
    Rectangle {
        id: shared
    }
}
""",
        )
        report = analyze_tree(self.root)
        self.assert_only(report, "duplicate_id", 6)
        self.assertIn("line 4", report.findings[0].detail)

    ID_AND_PROPERTY_WITH_SAME_NAME_IS_NOT_DUPLICATE_ROWS = (
        (
            'test_id_and_property_with_same_name_is_not_duplicate',
            'Main.qml',
            'import QtQuick\n\nItem {\n    id: panel\n    property int panelCount: 1\n    width: panelCount\n}\n',
            1,
        ),
        # `id: item.id` is a record field, not a QML id.
        (
            'test_js_object_key_named_id_is_not_a_declaration',
            'Main.qml',
            'import QtQuick\n\nItem {\n    id: root\n    function copy(item) {\n        return { id: item.id, label: item.label }\n    }\n    width: root.height\n}\n',
            1,
        ),
    )

    def test_id_and_property_with_same_name_is_not_duplicate_rows(self):
        for label, *row in self.ID_AND_PROPERTY_WITH_SAME_NAME_IS_NOT_DUPLICATE_ROWS:
            with self.subTest(label):
                self.setUp()
                report = self.clean((row[0], row[1]))
                self.assertEqual(report.ids_declared, row[2])


class ImportTests(_Fixture):
    def test_missing_local_file_import_fails(self):
        self.write(
            "Main.qml",
            'import QtQuick\nimport "Widget.qml"\n\nItem {\n}\n',
        )
        report = analyze_tree(self.root)
        self.assert_only(report, "import_missing", 2)
        self.assertIn("Widget.qml", report.findings[0].detail)

    def test_missing_local_directory_import_fails(self):
        self.write(
            "Main.qml",
            'import QtQuick\nimport "parts"\n\nItem {\n}\n',
        )
        report = analyze_tree(self.root)
        self.assert_only(report, "import_missing", 2)

    def test_existing_local_import_passes(self):
        self.clean(
            ("Widget.qml", "import QtQuick\n\nItem {\n    id: widget\n}\n"),
            ("Main.qml", 'import QtQuick\nimport "Widget.qml"\n\nItem {\n    Widget { }\n}\n'),
        )

    def test_import_versions_and_aliases_are_recorded(self):
        report = self.clean(
            ("Theme.qml", CLEAN_THEME),
            ("Main.qml", 'import QtQuick 2.15\n'
                         'import QtQuick.Controls 2.15 as Controls\n'
                         'import "Theme.qml"\n\n'
                         'Item {\n    Controls.Label { text: "hi" }\n    Theme { }\n}\n'),
        )
        self.assertEqual(report.unresolved_types, ())
        recorded = {(i.module, i.version, i.alias) for i in report.imports}
        self.assertIn(("QtQuick", "2.15", None), recorded)
        self.assertIn(("QtQuick.Controls", "2.15", "Controls"), recorded)
        self.assertIn(("Theme.qml", None, None), recorded)

    def test_commented_out_import_is_ignored(self):
        self.clean(
            ("Main.qml", 'import QtQuick\n// import "Gone.qml"\n/* import "AlsoGone.qml" */\n'
                         "\nItem {\n}\n"),
        )


class EncodingAndSizeTests(_Fixture):
    def test_invalid_utf8_fails_with_line(self):
        self.write_bytes(
            "Main.qml",
            b"import QtQuick\n// caf\xe9 latte\nItem {\n}\n",
        )
        report = analyze_tree(self.root)
        self.assert_only(report, "not_utf8", 2)
        self.assertEqual(report.files_parsed, 0)

    def test_oversized_file_fails(self):
        self.write_bytes("Main.qml", b"import QtQuick\n" + b" " * MAX_FILE_BYTES)
        report = analyze_tree(self.root)
        self.assert_only(report, "too_large", 1)
        self.assertEqual(report.files_parsed, 0)

    def test_file_at_size_bound_is_parsed(self):
        head = b"import QtQuick\nItem {\n}\n"
        data = head + b"\n" * (MAX_FILE_BYTES - len(head))
        self.assertEqual(len(data), MAX_FILE_BYTES)
        self.write_bytes("Main.qml", data)
        report = analyze_tree(self.root)
        self.assertTrue(report.ok, [str(f) for f in report.findings])
        self.assertEqual(report.files_parsed, 1)


class SingletonTests(_Fixture):
    def test_two_files_declaring_same_singleton_fail(self):
        singleton = (
            "pragma Singleton\nimport QtQuick\n\nQtObject {\n    id: theme\n}\n"
        )
        self.write("a/Theme.qml", singleton)
        self.write("b/Theme.qml", singleton)
        report = analyze_tree(self.root)
        self.assertEqual(self.codes(report), ["duplicate_singleton"])
        self.assertEqual(report.findings[0].path, "b/Theme.qml")
        self.assertIn("a/Theme.qml", report.findings[0].detail)

    def test_one_singleton_passes(self):
        self.clean(
            ("Theme.qml", "pragma Singleton\nimport QtQuick\n\nQtObject {\n    id: theme\n}\n")
        )

    def test_same_stem_without_singleton_pragma_is_allowed(self):
        self.clean(
            ("a/Theme.qml", "import QtQuick\n\nQtObject {\n    id: a\n}\n"),
            ("b/Theme.qml", "import QtQuick\n\nQtObject {\n    id: b\n}\n"),
        )


class ComponentResolutionTests(_Fixture):
    def test_component_file_in_same_directory_resolves(self):
        report = self.clean(
            ("Widget.qml", "import QtQuick\n\nItem {\n    id: widget\n}\n"),
            ("Main.qml", "import QtQuick\n\nItem {\n    Widget { }\n}\n"),
        )
        self.assertEqual(report.unresolved_types, ())
        self.assertEqual(report.component_types, 3)    # Item, Item, Widget

    def test_unclassified_component_is_reported_not_failed(self):
        report = self.clean(
            ("Main.qml", "import QtQuick\n\nItem {\n    Gizmo { }\n}\n")
        )
        self.assertEqual(len(report.unresolved_types), 1)
        finding = report.unresolved_types[0]
        self.assertEqual((finding.path, finding.line), ("Main.qml", 4))
        self.assertIn("Gizmo", finding.detail)
        self.assertIn("resolves neither", finding.detail)

    def test_module_type_needs_its_import(self):
        self.write("Main.qml", "import QtQuick\n\nItem {\n    Label { }\n}\n")
        report = analyze_tree(self.root)
        self.assertTrue(report.ok, [str(f) for f in report.findings])
        self.assertEqual(
            [(f.path, f.line) for f in report.unresolved_types], [("Main.qml", 4)]
        )

        self.write(
            "Main.qml",
            "import QtQuick\nimport QtQuick.Controls\n\nItem {\n    Label { }\n}\n",
        )
        report = analyze_tree(self.root)
        self.assertEqual(
            [str(f) for f in report.unresolved_types], [],
            "Label did not resolve with QtQuick.Controls imported",
        )

    SETTINGS_AND_SYSTEM_PALETTE_RESOLUTION_ROWS = (
        (
            "test_settings_and_system_palette_resolve_from_their_modules",
            'import QtQuick\nimport QtCore\nimport Qt.labs.settings\n\n'
            'Item {\n    Settings { id: stored }\n'
            '    SystemPalette { id: systemPalette }\n}\n',
            [],
        ),
        # The table entry is load-bearing, not a blanket exemption: without the
        # Qt.labs.settings import the same file still reports Settings. A fix
        # that made Settings resolve unconditionally would pass row one and
        # fail here.
        (
            "test_settings_without_its_module_import_is_still_reported",
            'import QtQuick\nimport QtCore\n\n'
            'Item {\n    Settings { id: stored }\n'
            '    SystemPalette { id: systemPalette }\n}\n',
            [5],
        ),
    )

    def test_settings_and_system_palette_resolution_rows(self):
        rows = self.SETTINGS_AND_SYSTEM_PALETTE_RESOLUTION_ROWS
        for label, text, expected_lines in rows:
            with self.subTest(label):
                self.setUp()
                self.write("Main.qml", text)
                report = analyze_tree(self.root)
                self.assertEqual(
                    [finding.line for finding in report.unresolved_types],
                    expected_lines,
                    [str(finding) for finding in report.unresolved_types],
                )
                self.assertEqual(report.findings, ())

    def test_namespaced_type_resolves_through_alias(self):
        self.write(
            "Main.qml",
            "import QtQuick\nimport QtQuick.Controls 2.15 as Controls\n\n"
            "Item {\n    Controls.Label { }\n}\n",
        )
        report = analyze_tree(self.root)
        self.assertEqual(
            [str(f) for f in report.unresolved_types], [],
            "alias did not resolve",
        )

    def test_inline_component_resolves(self):
        report = self.clean(
            ("Main.qml", """\
import QtQuick

Item {
    id: root
    component Card: Item {
        id: card
        width: 10
    }
    Card {
        width: root.width
    }
}
"""),
        )
        self.assertEqual(report.unresolved_types, ())

    def test_instance_property_is_visible_in_its_own_body(self):
        # FolderTile-style: required property set outside, read unqualified
        # inside the same instance body.
        self.clean(
            ("Card.qml", "import QtQuick\n\nItem {\n    required property string label\n"
                         "    width: label.length\n}\n"),
            ("Main.qml", "import QtQuick\n\nItem {\n    Card {\n        label: \"a\"\n"
                         "        height: label.length\n    }\n}\n"),
        )


class CountingTests(_Fixture):
    def test_qt_enum_usages_and_completed_handlers_are_counted(self):
        report = self.clean(
            ("Main.qml", """\
import QtQuick

Item {
    width: Qt.size(1, 2).width
    height: Qt.application.font.pixelSize
    Component.onCompleted: console.log(Qt.binding(function () { return 1 }))
}
"""),
        )
        self.assertEqual(report.qt_enum_usages, 3)
        self.assertEqual(report.component_on_completed, 1)


def _cmake_qml_files(text=None):
    text = CLASSIC_CMAKE.read_text(encoding="utf-8") if text is None else text
    module = re.search(r"qt_add_qml_module\((?P<body>.*?)\n\)", text, re.S)
    if module is None:
        return set()
    listing = re.search(
        r"QML_FILES(?P<files>.*?)(?=\n\s*[A-Z_]{3,}|\Z)", module.group("body"), re.S
    )
    if listing is None:
        return set()
    return {token for token in listing.group("files").split() if token.endswith(".qml")}


def _host_context_properties():
    text = CLASSIC_MAIN.read_text(encoding="utf-8")
    return set(
        re.findall(
            r'setContextProperty\(\s*(?:QStringLiteral\(\s*)?"([A-Za-z_]\w*)"', text
        )
    )


class RealTreeTests(unittest.TestCase):
    """The shipped Classic shell must be green under every lexical check."""

    @classmethod
    def setUpClass(cls):
        cls.report = analyze_tree(CLASSIC_DIR)

    def test_real_tree_has_no_findings(self):
        self.assertEqual(
            [str(finding) for finding in self.report.findings], [],
            "the real QML tree has lexical defects",
        )

    def test_real_tree_parses_every_qml_file(self):
        on_disk = {path.name for path in CLASSIC_DIR.glob("*.qml")}
        self.assertEqual(self.report.files_parsed, len(on_disk))
        self.assertGreaterEqual(self.report.files_parsed, 14)
        self.assertGreaterEqual(self.report.ids_declared, 100)
        self.assertGreaterEqual(self.report.id_references, 500)

    def test_real_tree_components_all_resolve(self):
        self.assertEqual(
            [str(finding) for finding in self.report.unresolved_types], [],
            "a component type in the real tree could not be classified",
        )

    def test_real_tree_uses_the_expected_components(self):
        # Guards against a vacuous pass: if type extraction broke, this fails.
        text = "\n".join(
            path.read_text(encoding="utf-8") for path in CLASSIC_DIR.glob("*.qml")
        )
        for name in (
            "Theme", "DockTile", "FolderTile", "ClockLabel", "Wallpaper",
            "PreviewWindow", "LauncherOverlay", "NotificationCenter",
            "ShellMenuBar",
        ):
            self.assertIn(f"{name} {{", text, f"{name} missing from the tree")
        names = {name for name, _ in _all_type_usages(CLASSIC_DIR)}
        for name in ("Theme", "DockTile", "FolderTile", "ClockLabel"):
            self.assertIn(name, names)
        self.assertEqual(self.report.unresolved_types, ())

    def test_real_tree_every_component_file_is_shipped(self):
        listed = _cmake_qml_files()
        on_disk = {path.name for path in CLASSIC_DIR.glob("*.qml")}
        self.assertEqual(listed, on_disk, "CMake QML_FILES drifted from the tree")
        self.assertIn("Canopy.Classic", CLASSIC_CMAKE.read_text(encoding="utf-8"))
        self.assertTrue((CLASSIC_DIR / "FileModel.h").is_file())
        self.assertIn(
            "QML_ELEMENT",
            (CLASSIC_DIR / "FileModel.h").read_text(encoding="utf-8"),
        )

    def test_host_context_allowlist_matches_main_cpp(self):
        registered = _host_context_properties()
        stale = sorted(HOST_CONTEXT_PROPERTIES - registered)
        self.assertEqual(
            stale, [],
            f"allowlisted context properties no longer registered: {stale}",
        )


def _all_type_usages(root):
    usages = []
    for path in sorted(root.glob("*.qml")):
        masked = _blank_comments_and_strings(path.read_text(encoding="utf-8"))
        usages.extend(
            (match.group(1), _line_of(masked, match.start()))
            for match in TYPE_USAGE.finditer(masked)
        )
    return usages


if __name__ == "__main__":
    unittest.main()
