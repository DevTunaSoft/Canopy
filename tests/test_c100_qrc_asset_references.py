"""C100: every ``qrc:`` asset a panel references must actually be bundled.

The gate reads two things and compares them:

* what the resource bundle *declares*: the ``qt_add_resources``/``.qrc``
  entries under ``prototype/classic`` (this tree ships no ``.qrc`` file, so the
  declaration lives in ``CMakeLists.txt``; a ``.qrc`` is read when one exists),
* what the QML *references*: every ``qrc:/...`` URL literal in
  ``prototype/classic/*.qml``, including the two indirect shapes that caused
  the blank launcher tiles in the guest run,
  ``"qrc:/Canopy/Classic/assets/icons/" + <runtime name> + ".svg"``.

An indirect reference is only accepted when its name set is *closed*: either
the substituted expression resolves to a finite list of literals declared in
the tree, or the file declares a name whitelist that the URL builder consults
and returns without a URL for anything outside it.  A reference fed by the
host application catalogue (``canopyLauncherCatalog.applications()``) is
unbounded by construction: every installed title becomes a URL, and only the
bundled names can resolve.  That is exactly the defect this gate exists to
catch, so an unguarded catalogue reference fails with ``unbounded``.

A guarded builder is a *bounded* reference only when the file also records
what happens to the names it refuses.  Returning ``""`` alone renders those
tiles with no artwork at all, which is what left every installed application
blank.  The gate therefore requires a declared ``themeFallback`` and records
it: the refused name is handed to the desktop icon theme instead of being
silently dropped.  A guarded builder with no recorded fallback fails with
``unbounded fallback``.

Static and offline: it reads checked-in text, compiles no Qt and renders
nothing.  It does not claim a pixel, a load or an owner approval; it claims
that every URL the source can build names a file the bundle ships.

Run standalone (exit 1 and one line per problem) or through unittest:

    python tests/test_c100_qrc_asset_references.py
"""
from __future__ import annotations

import dataclasses
import re
import sys
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
QML_GLOB = "*.qml"

# ``"qrc:/some/path.svg"`` on one line.  The path may contain spaces: the
# guest run that started this gate reported ``system settings.svg``.
QRC_LITERAL = re.compile(r'"(qrc:/[^"\r\n]*)"')
# ``+ <expression> + ".svg"`` directly after a qrc literal.
QRC_SUFFIX = re.compile(r'\s*\+\s*([^"+\r\n]+?)\s*\+\s*"([^"\r\n]*)"')
# Method calls that only change case or type, never the name set.
CASE_CALL = re.compile(r"\.(?:toLowerCase|toUpperCase|toString)\(\)\s*$")
IDENTIFIER = re.compile(r"^[A-Za-z_]\w*$")


@dataclasses.dataclass(frozen=True)
class Problem:
    """One reference that cannot be resolved to a bundled entry."""

    file: str
    line: int
    url: str
    reason: str

    def message(self) -> str:
        return (f"unresolved qrc asset reference: {self.file}:{self.line}: "
                f"{self.url} ({self.reason})")


@dataclasses.dataclass(frozen=True)
class Fallback:
    """A refused catalogue name that the builder records a real fallback for."""

    file: str
    line: int
    kind: str
    target: str

    def message(self) -> str:
        return (f"recorded fallback: {self.file}:{self.line}: "
                f"{self.kind} -> {self.target}")


@dataclasses.dataclass(frozen=True)
class Reference:
    """A ``qrc:`` URL a QML file can construct."""

    file: str
    line: int
    prefix: str          # the literal qrc: fragment, e.g. "qrc:/X/icons/"
    expression: str      # substituted expression, "" for a plain literal
    suffix: str          # trailing literal, e.g. ".svg"
    offset: int          # character offset of the literal in the file text

    @property
    def indirect(self) -> bool:
        return bool(self.expression)


@dataclasses.dataclass(frozen=True)
class Bundle:
    """What the resource declaration actually ships, as canonical qrc paths."""

    paths: frozenset[str]
    prefixes: tuple[str, ...]
    sources: tuple[str, ...]

    def contains(self, url: str) -> bool:
        return canonical(url) in self.paths

    def covered_by(self, url: str) -> bool:
        path = canonical(url)
        return any(path.startswith(prefix) for prefix in self.prefixes)

    def names_under(self, prefix: str) -> frozenset[str]:
        """Bundled file names directly under ``prefix`` (no subdirectories)."""
        root = canonical(prefix)
        names = set()
        for path in self.paths:
            if not path.startswith(root):
                continue
            tail = path[len(root):]
            if tail and "/" not in tail:
                names.add(tail)
        return frozenset(names)


def canonical(url: str) -> str:
    """``qrc:/a/b.svg`` and ``:/a/b.svg`` are the same resource path."""
    path = url[len("qrc:"):] if url.startswith("qrc:") else url
    return path if path.startswith("/") else "/" + path


# --------------------------------------------------------------------------
# The bundle: CMake qt_add_resources/qt_add_qml_module, plus any .qrc file
# --------------------------------------------------------------------------

CMAKE_KEYWORDS = frozenset({
    "PREFIX", "BASE", "FILES", "BIG_RESOURCES", "OUTPUT_TARGETS", "OPTIONS",
    "DEPENDS", "QML_FILES", "SOURCES", "RESOURCE_PREFIX", "NO_PLUGIN",
    "STATIC", "SHARED",
})


def _strip_cmake_comments(text: str) -> str:
    return re.sub(r"#[^\n]*", "", text)


def _calls(text: str, name: str):
    """Yield the raw argument text of every ``name(...)`` call."""
    for match in re.finditer(r"\b" + re.escape(name) + r"\s*\(", text):
        depth = 0
        start = match.end() - 1
        for index in range(start, len(text)):
            char = text[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    yield text[start + 1:index]
                    break


def _tokens(argument_text: str) -> list[str]:
    return [token.strip('"') for token in argument_text.split()]


def parse_cmake(text: str) -> list[tuple[str, str, list[str]]]:
    """Return ``(declaration, prefix, paths)`` for each resource call."""
    declarations: list[tuple[str, str, list[str]]] = []
    text = _strip_cmake_comments(text)
    for name in ("qt_add_resources", "qt_add_qml_module"):
        for arguments in _calls(text, name):
            tokens = _tokens(arguments)
            if not tokens:
                continue
            prefix = ""
            files: list[str] = []
            uri = ""
            position = 0
            while position < len(tokens):
                token = tokens[position]
                if token in CMAKE_KEYWORDS:
                    collected = []
                    position += 1
                    while position < len(tokens) and tokens[position] not in CMAKE_KEYWORDS:
                        collected.append(tokens[position])
                        position += 1
                    if token == "PREFIX" and collected:
                        prefix = collected[0]
                    elif token == "RESOURCE_PREFIX" and collected:
                        prefix = collected[0]
                    elif token == "FILES" or token == "QML_FILES":
                        files.extend(collected)
                    continue
                if token == "URI" and position + 1 < len(tokens):
                    uri = tokens[position + 1]
                position += 1
            if name == "qt_add_qml_module" and not prefix:
                prefix = "/qt/qml/" + uri.replace(".", "/") if uri else "/"
            if prefix and files:
                declarations.append((name, prefix.rstrip("/"), files))
    return declarations


def parse_qrc(path: Path) -> list[tuple[str, list[str]]]:
    """Return ``(prefix, paths)`` for one .qrc XML document."""
    declarations: list[tuple[str, list[str]]] = []
    root = ElementTree.parse(path).getroot()
    for resource in root.findall(".//qresource"):
        prefix = (resource.get("prefix") or "").rstrip("/")
        paths = []
        for entry in resource.findall("file"):
            alias = entry.get("alias")
            text = (entry.text or "").strip()
            if text:
                paths.append(prefix + "/" + (alias or text))
        declarations.append((prefix, paths))
    return declarations


def load_bundle(classic: Path = CLASSIC) -> Bundle:
    """The bundle every qrc: reference under ``classic`` must resolve against."""
    paths: set[str] = set()
    prefixes: list[str] = []
    sources: list[str] = []
    cmake = classic / "CMakeLists.txt"
    if cmake.is_file():
        for _name, prefix, files in parse_cmake(cmake.read_text(encoding="utf-8")):
            prefixes.append(prefix)
            paths.update(prefix + "/" + name for name in files)
            if str(cmake) not in sources:
                sources.append(str(cmake))
    for qrc in sorted(classic.rglob("*.qrc")):
        for prefix, files in parse_qrc(qrc):
            prefixes.append(prefix)
            paths.update(files)
        sources.append(str(qrc))
    return Bundle(frozenset(paths), tuple(dict.fromkeys(prefixes)), tuple(sources))


# --------------------------------------------------------------------------
# The references: qrc: literals in QML, direct and indirect
# --------------------------------------------------------------------------

def _plain_arm_spans(text: str) -> list[int]:
    """Offsets of the ``:`` that opens the non-approved arm of each ternary."""
    spans = []
    for match in re.finditer(r"(?:canopy)?[Aa]pprovedMode\s*\n?\s*\?", text):
        depth = 0
        for index in range(match.end(), len(text)):
            char = text[index]
            if char in "([{":
                depth += 1
            elif char in ")]}":
                depth -= 1
            elif char == ":" and depth == 0:
                spans.append(index)
                break
    return spans


def references_in(text: str, file: str) -> list[Reference]:
    """Every qrc: URL the file can build, direct or with a substituted name."""
    references = []
    for match in QRC_LITERAL.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        suffix = QRC_SUFFIX.match(text, match.end())
        expression = suffix.group(1) if suffix else ""
        tail = suffix.group(2) if suffix else ""
        references.append(Reference(
            file=file,
            line=line,
            prefix=match.group(1),
            expression=expression,
            suffix=tail,
            offset=match.start(),
        ))
    return references


def _declared_lists(text: str) -> dict[str, tuple[str, ...]]:
    """``property var NAME: [ "a", ... ]`` string lists declared in the file."""
    lists = {}
    pattern = re.compile(
        r"property\s+(?:var|list<string>)\s+(\w+)\s*:\s*\[(.*?)\]", re.S)
    for match in pattern.finditer(text):
        members = re.findall(r'"([^"\r\n]*)"', match.group(2))
        lists[match.group(1)] = tuple(members)
    return lists


def _declared_maps(text: str) -> dict[str, dict[str, str]]:
    """``property var NAME: ({ "alias": "name" })`` maps declared in the file."""
    maps = {}
    pattern = re.compile(
        r"property\s+(?:var)\s+(\w+)\s*:\s*\(\{(.*?)\}\)", re.S)
    for match in pattern.finditer(text):
        body = match.group(2)
        maps[match.group(1)] = dict(
            re.findall(r'"([^"\r\n]*)"\s*:\s*"([^"\r\n]*)"', body))
    return maps


def _catalogue_titles(text: str, drop_approved: bool) -> list[str]:
    """Every ``{ title: "..." }`` literal, optionally without approved arms."""
    approved_only: list[tuple[int, int]] = []
    if drop_approved:
        for match in re.finditer(r"(?:canopy)?[Aa]pprovedMode\s*\n?\s*\?\s*\[",
                                 text):
            depth = 0
            for index in range(text.index("[", match.start()), len(text)):
                if text[index] == "[":
                    depth += 1
                elif text[index] == "]":
                    depth -= 1
                    if depth == 0:
                        approved_only.append((match.start(), index))
                        break
    titles = []
    for match in re.finditer(r'\{\s*title:\s*"([^"\r\n]+)"\s*\}', text):
        if any(start <= match.start() <= end for start, end in approved_only):
            continue
        titles.append(match.group(1))
    return titles


def _binding_titles(name: str, texts: dict[str, str],
                    drop_approved: bool = False) -> tuple[list[str], bool]:
    """Literal values bound to ``name:`` across the QML sources.

    Returns ``(titles, closed)``.  A binding to ``modelData.title`` stays
    closed when the instantiating file spells its model out as object
    literals; any other runtime binding leaves the set open, because nothing
    in the tree enumerates it.
    """
    values: list[str] = []
    closed = True
    binding = re.compile(r"\b" + re.escape(name) + r":\s*([^\n]*)")
    for text in texts.values():
        for match in binding.finditer(text):
            value = match.group(1).strip()
            literal = re.match(r'^"([^"\r\n]*)"', value)
            if literal:
                values.append(literal.group(1))
                continue
            if "modelData.title" in value:
                titles = _catalogue_titles(text, drop_approved=drop_approved)
                if titles:
                    values.extend(titles)
                    continue
            closed = False
    return values, closed


def _host_catalogue(text: str) -> bool:
    """The file binds its model to the host's installed-application catalogue."""
    return bool(re.search(r"\bcanopyLauncherCatalog\b|\blauncherDiscovery\b", text))


def _enclosing_function(text: str, offset: int) -> str:
    head = text[:offset]
    start = head.rfind("function ")
    if start < 0:
        return ""
    return head[start:]


THEME_FALLBACK = re.compile(
    r'readonly\s+property\s+string\s+themeFallback\s*:\s*"([^"\r\n]+)"')


def _recorded_fallbacks(reference: Reference, text: str,
                        guarded: bool) -> list[Fallback]:
    """Fallbacks the builder declares for names its whitelist refuses."""
    if not guarded:
        return []
    match = THEME_FALLBACK.search(text)
    if not match:
        return []
    return [Fallback(reference.file, reference.line, "theme", match.group(1))]


def resolve(reference: Reference, bundle: Bundle,
            texts: dict[str, str]) -> list[Problem]:
    """Every reason this reference cannot be resolved, or an empty list."""
    return resolve_details(reference, bundle, texts)[0]


def resolve_details(reference: Reference, bundle: Bundle,
                    texts: dict[str, str]
                    ) -> tuple[list[Problem], list[Fallback]]:
    """Problems plus the fallbacks this reference records."""
    text = texts[reference.file]
    if not reference.indirect:
        if not bundle.covered_by(reference.prefix):
            return [Problem(reference.file, reference.line, reference.prefix,
                            "no resource declaration bundles this prefix")], []
        if not bundle.contains(reference.prefix):
            return [Problem(reference.file, reference.line, reference.prefix,
                            "no bundled entry")], []
        return [], []

    if not reference.prefix.endswith("/"):
        return [Problem(reference.file, reference.line,
                        reference.prefix + reference.expression + reference.suffix,
                        "composed reference: the literal is not a directory")], []
    if not bundle.covered_by(reference.prefix):
        return [Problem(reference.file, reference.line, reference.prefix + "*",
                        "no resource declaration bundles this prefix")], []
    if not bundle.names_under(reference.prefix):
        return [Problem(reference.file, reference.line, reference.prefix + "*",
                        "directory has no bundled entry")], []

    expression = CASE_CALL.sub("", reference.expression.strip())
    names, closed, reason, guarded = _expand(expression, reference, text, texts)
    problems = []
    fallbacks = _recorded_fallbacks(reference, text, guarded)
    if not closed:
        problems.append(Problem(
            reference.file, reference.line,
            reference.prefix + reference.expression + reference.suffix, reason))
    elif guarded and not fallbacks:
        # A guarded builder that only returns "" leaves every name outside the
        # whitelist with no artwork: that is the blank-tile defect, not a fix.
        problems.append(Problem(
            reference.file, reference.line,
            reference.prefix + reference.expression + reference.suffix,
            "unbounded fallback: the name is bounded to the bundled set, but "
            "no theme fallback is recorded, so every other catalogue name "
            "renders nothing"))
    for name in dict.fromkeys(names):
        url = reference.prefix + name.lower() + reference.suffix
        if not bundle.contains(url):
            problems.append(Problem(reference.file, reference.line, url,
                                    "no bundled entry"))
    return problems, fallbacks


def _expand(expression: str, reference: Reference, text: str,
            texts: dict[str, str]) -> tuple[list[str], bool, str, bool]:
    """The finite name set a substitution can produce, or why it is open.

    The fourth element is True only for the declared-whitelist branch, whose
    refused names must have a recorded fallback.
    """
    # A qrc branch reached when approved mode is off can only see the
    # non-approved catalogue, so the approved-only titles are not candidates.
    drop_approved = reference.offset > min(_plain_arm_spans(text), default=-1)
    if expression.endswith(".title") or expression == "modelData.title":
        titles = _catalogue_titles(text, drop_approved=drop_approved)
        if _host_catalogue(text):
            return titles, False, (
                "unbounded: the catalogue is the host's installed-application "
                "list, so no fixed asset set can cover it"), False
        return titles, True, "", False

    # Case-folding calls never change the name, so drop them first.
    name = CASE_CALL.sub("", expression.strip())
    if not IDENTIFIER.match(name):
        name = name.split(".")[-1]          # ``tile.iconName`` -> ``iconName``
    if not IDENTIFIER.match(name):
        return [], False, (
            "unresolved expression: the gate cannot enumerate the names "
            "substituted here"), False

    if re.search(r"property\s+[^\n]*\b" + re.escape(name) + r"\b", text):
        # A property carried from an instantiation site (``iconName``).
        values, closed = _binding_titles(name, texts, drop_approved)
        if not closed:
            return values, False, (
                "unbounded: the property is bound to a runtime value, so the "
                "reference cannot be resolved to a fixed asset"), False
        if not values:
            return [], False, (
                "unresolved expression: the gate cannot enumerate the names "
                "substituted here"), False
        return values, True, "", False

    # A local name inside a builder: only a declared whitelist makes it finite.
    body = _enclosing_function(text, reference.offset)
    lists = _declared_lists(text)
    maps = _declared_maps(text)
    for list_name, members in lists.items():
        guard = re.search(
            rf"\b{re.escape(list_name)}\.indexOf\(\s*{re.escape(name)}\s*\)",
            body)
        empty_return = re.search(r'return\s*""', body)
        if guard and empty_return:
            names = list(members)
            for mapping in maps.values():
                names.extend(mapping.values())
            return names, True, "", True
    return [], False, (
        "unbounded: the URL is built from a runtime name with no declared "
        "name whitelist guarding it"), False


# --------------------------------------------------------------------------
# The gate
# --------------------------------------------------------------------------

def scan_details(root: Path = ROOT) -> tuple[list[Problem], list[Fallback]]:
    """Unresolvable references plus every fallback the tree records."""
    classic = root / "prototype" / "classic"
    bundle = load_bundle(classic)
    texts = {"prototype/classic/" + path.name:
             path.read_text(encoding="utf-8")
             for path in sorted(classic.glob(QML_GLOB))}
    problems: list[Problem] = []
    fallbacks: list[Fallback] = []
    if not bundle.paths:
        problems.append(Problem("prototype/classic/CMakeLists.txt", 0, "*",
                                "no resource declaration found"))
    for relative, text in texts.items():
        for reference in references_in(text, relative):
            reference_problems, reference_fallbacks = resolve_details(
                reference, bundle, texts)
            problems.extend(reference_problems)
            fallbacks.extend(reference_fallbacks)
    return problems, fallbacks


def scan(root: Path = ROOT) -> list[Problem]:
    """Every unresolvable qrc: reference under ``root/prototype/classic``."""
    return scan_details(root)[0]


def reference_count(root: Path = ROOT) -> int:
    classic = root / "prototype" / "classic"
    return sum(len(references_in(path.read_text(encoding="utf-8"), path.name))
               for path in sorted(classic.glob(QML_GLOB)))


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    root = Path(argv[0]) if argv else ROOT
    problems, fallbacks = scan_details(root)
    for problem in problems:
        print(problem.message())
    for fallback in fallbacks:
        print(fallback.message())
    print(f"{reference_count(root)} qrc reference(s); {len(problems)} unresolved; "
          f"{len(fallbacks)} fallback(s) recorded")
    return 1 if problems else 0


class BundleDeclarationTests(unittest.TestCase):
    def test_qt_add_resources_prefix_and_files_are_parsed(self):
        text = (
            "qt_add_resources(app \"name\"\n"
            "    PREFIX \"/Canopy/Classic\"\n"
            "    FILES assets/a.svg\n"
            "          assets/b.svg  # trailing comment\n"
            ")\n")
        self.assertEqual(parse_cmake(text),
                         [("qt_add_resources", "/Canopy/Classic",
                           ["assets/a.svg", "assets/b.svg"])])

    def test_qrc_xml_prefix_alias_and_nested_paths_are_parsed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "res.qrc"
            path.write_text(
                '<RCC><qresource prefix="/Canopy/Classic">'
                '<file alias="icons/alias.svg">assets/real.svg</file>'
                "</qresource></RCC>", encoding="utf-8")
            self.assertEqual(parse_qrc(path), [("/Canopy/Classic",
                                                ["/Canopy/Classic/icons/alias.svg"])])


class ReferenceParsingTests(unittest.TestCase):
    def test_plain_literal_is_direct(self):
        reference = references_in('source: "qrc:/X/a.svg"\n', "a.qml")[0]
        self.assertFalse(reference.indirect)
        self.assertEqual(reference.offset, 8)

    def test_substituted_name_is_indirect_with_its_suffix(self):
        text = ('source: "qrc:/X/icons/"\n'
                '        + name.toLowerCase() + ".svg"\n')
        reference = references_in(text, "a.qml")[0]
        self.assertTrue(reference.indirect)
        self.assertEqual(reference.expression, "name.toLowerCase()")
        self.assertEqual(reference.suffix, ".svg")

    def test_line_number_is_the_literal_line(self):
        text = "\n\n  x: \"qrc:/X/a.svg\"\n"
        self.assertEqual(references_in(text, "a.qml")[0].line, 3)

    def test_declared_list_and_alias_map_are_read(self):
        text = ('property var icons: [ "files", "settings" ]\n'
                'property var alias: ({ "system settings": "settings" })\n')
        self.assertEqual(_declared_lists(text)["icons"], ("files", "settings"))
        self.assertEqual(_declared_maps(text)["alias"],
                         {"system settings": "settings"})


class GateTests(unittest.TestCase):
    def tree(self, qml: str, files: str = "assets/icons/files.svg") -> Path:
        import tempfile
        root = Path(tempfile.mkdtemp(prefix="qrc-gate-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(root, True))
        classic = root / "prototype" / "classic"
        (classic / "assets" / "icons").mkdir(parents=True)
        (classic / "assets" / "icons" / "files.svg").write_text("<svg/>",
                                                                encoding="utf-8")
        (classic / "Panel.qml").write_text(qml, encoding="utf-8")
        (classic / "CMakeLists.txt").write_text(
            "qt_add_resources(app \"art\"\n"
            '    PREFIX "/Canopy/Classic"\n'
            f"    FILES {files}\n)\n", encoding="utf-8")
        return root

    def test_missing_reference_is_reported_with_file_line_and_url(self):
        problems = scan(self.tree('Image { source: "qrc:/Canopy/Classic/assets/'
                                 'icons/absent.svg" }\n'))
        self.assertEqual(len(problems), 1)
        self.assertEqual(problems[0].file, "prototype/classic/Panel.qml")
        self.assertEqual(problems[0].line, 1)
        self.assertEqual(problems[0].url,
                         "qrc:/Canopy/Classic/assets/icons/absent.svg")
        self.assertEqual(problems[0].reason, "no bundled entry")

    def test_message_shape_is_file_line_url_reason(self):
        problem = scan(self.tree('Image { source: "qrc:/Canopy/Classic/assets/'
                                 'icons/absent.svg" }\n'))[0]
        self.assertEqual(
            problem.message(),
            "unresolved qrc asset reference: prototype/classic/Panel.qml:1: "
            "qrc:/Canopy/Classic/assets/icons/absent.svg (no bundled entry)")

    def test_resolved_literal_is_clean(self):
        self.assertEqual(scan(self.tree(
            'Image { source: "qrc:/Canopy/Classic/assets/icons/files.svg" }\n')),
            [])

    def test_reference_outside_a_declared_prefix_is_reported(self):
        problems = scan(self.tree(
            'Image { source: "qrc:/Elsewhere/assets/icons/files.svg" }\n'))
        self.assertEqual(problems[0].reason,
                         "no resource declaration bundles this prefix")

    def test_directory_with_no_bundled_entry_is_reported(self):
        problems = scan(self.tree(
            'source: "qrc:/Canopy/Classic/assets/ui/" + name + ".svg"\n'))
        self.assertEqual(problems[0].url, "qrc:/Canopy/Classic/assets/ui/*")
        self.assertEqual(problems[0].reason, "directory has no bundled entry")

    def test_indirect_reference_with_unbundled_name_is_reported(self):
        problems = scan(self.tree(
            'model: [ { title: "Files" }, { title: "System Settings" } ]\n'
            'source: "qrc:/Canopy/Classic/assets/icons/"\n'
            '        + modelData.title.toLowerCase() + ".svg"\n'))
        self.assertEqual([p.url for p in problems],
                         ["qrc:/Canopy/Classic/assets/icons/system settings.svg"])

    def test_indirect_reference_with_every_name_bundled_is_clean(self):
        self.assertEqual(scan(self.tree(
            'model: [ { title: "Files" } ]\n'
            'source: "qrc:/Canopy/Classic/assets/icons/"\n'
            '        + modelData.title.toLowerCase() + ".svg"\n')), [])

    def test_host_catalogue_reference_is_unbounded_and_fails(self):
        problems = scan(self.tree(
            "readonly property var apps: canopyLauncherCatalog.applications()\n"
            'source: "qrc:/Canopy/Classic/assets/icons/"\n'
            '        + modelData.title.toLowerCase() + ".svg"\n'))
        self.assertEqual(len(problems), 1)
        self.assertIn("unbounded", problems[0].reason)

    def test_runtime_name_without_whitelist_is_unbounded(self):
        problems = scan(self.tree(
            "function urlFor(title) {\n"
            '    var key = String(title).toLowerCase()\n'
            '    return "qrc:/Canopy/Classic/assets/icons/" + key + ".svg"\n'
            "}\n"))
        self.assertEqual(len(problems), 1)
        self.assertIn("no declared name whitelist", problems[0].reason)

    def test_whitelist_guard_without_a_recorded_fallback_still_fails(self):
        # #1085's fix bounded the URL to the bundled set but returned "" for
        # every catalogue name outside it: those tiles drew no artwork. A
        # bounded builder with no recorded fallback is still one unresolved
        # reference, with the unbounded-fallback reason.
        problems = scan(self.tree(
            'property var bundled: [ "files" ]\n'
            "function urlFor(title) {\n"
            "    var key = String(title).toLowerCase()\n"
            "    if (bundled.indexOf(key) < 0) return \"\"\n"
            '    return "qrc:/Canopy/Classic/assets/icons/" + key + ".svg"\n'
            "}\n"))
        self.assertEqual(len(problems), 1)
        self.assertIn("unbounded fallback", problems[0].reason)

    def test_whitelist_guard_with_a_recorded_fallback_is_clean(self):
        root = self.tree(
            'property var bundled: [ "files" ]\n'
            'readonly property string themeFallback: "desktop icon theme"\n'
            "function urlFor(title) {\n"
            "    var key = String(title).toLowerCase()\n"
            "    if (bundled.indexOf(key) < 0) return \"\"\n"
            '    return "qrc:/Canopy/Classic/assets/icons/" + key + ".svg"\n'
            "}\n")
        self.assertEqual(scan(root), [])
        problems, fallbacks = scan_details(root)
        self.assertEqual(problems, [])
        self.assertEqual([(f.kind, f.target) for f in fallbacks],
                         [("theme", "desktop icon theme")])

    def test_whitelist_member_that_is_not_bundled_is_reported(self):
        problems = scan(self.tree(
            'property var bundled: [ "files", "system settings" ]\n'
            'readonly property string themeFallback: "desktop icon theme"\n'
            "function urlFor(title) {\n"
            "    var key = String(title).toLowerCase()\n"
            "    if (bundled.indexOf(key) < 0) return \"\"\n"
            '    return "qrc:/Canopy/Classic/assets/icons/" + key + ".svg"\n'
            "}\n"))
        self.assertEqual([p.url for p in problems],
                         ["qrc:/Canopy/Classic/assets/icons/system settings.svg"])

    def test_cli_exits_one_and_prints_each_problem(self):
        root = self.tree('Image { source: "qrc:/Canopy/Classic/assets/icons/'
                         'absent.svg" }\n')
        import contextlib
        import io
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = main([str(root)])
        self.assertEqual(code, 1)
        self.assertIn("Panel.qml:1:", stream.getvalue())
        self.assertIn("1 qrc reference(s); 1 unresolved", stream.getvalue())


class RealTreeTests(unittest.TestCase):
    """The checked-in tree: every reference resolves, and the count is known."""

    def setUp(self) -> None:
        self.texts = {"prototype/classic/" + path.name:
                      path.read_text(encoding="utf-8")
                      for path in sorted(CLASSIC.glob(QML_GLOB))}
        self.bundle = load_bundle(CLASSIC)

    def test_real_tree_has_no_unresolved_reference(self):
        self.assertEqual([problem.message() for problem in scan(ROOT)], [])

    def test_reference_count_is_five(self):
        self.assertEqual(reference_count(ROOT), 5)

    def test_launcher_pins_the_two_titles_reported_at_runtime(self):
        text = self.texts["prototype/classic/CatalogueIconResolver.qml"]
        names = _declared_lists(text)["bundledIconNames"]
        aliases = next(iter(_declared_maps(text).values()))
        self.assertIn("system settings", aliases)
        self.assertEqual(aliases["system settings"], "settings")
        self.assertIn(aliases["system settings"], names)
        self.assertNotIn("startup disk creator", names)
        for name in names:
            self.assertTrue(
                self.bundle.contains(
                    "qrc:/Canopy/Classic/assets/icons/" + name + ".svg"),
                name)

    def test_real_tree_records_the_theme_fallback(self):
        problems, fallbacks = scan_details(ROOT)
        self.assertEqual([problem.message() for problem in problems], [])
        self.assertEqual(len(fallbacks), 1)
        fallback = fallbacks[0]
        self.assertEqual(fallback.file,
                         "prototype/classic/CatalogueIconResolver.qml")
        self.assertEqual(fallback.kind, "theme")
        self.assertEqual(fallback.target, "desktop icon theme")

    def test_dock_tile_reference_covers_every_bound_icon_name(self):
        text = self.texts["prototype/classic/DockTile.qml"]
        reference = next(r for r in references_in(text, "DockTile.qml")
                         if r.indirect)
        self.assertEqual(reference.prefix, "qrc:/Canopy/Classic/assets/icons/")
        for title in ("Files", "Browser", "Settings", "Photos", "Terminal",
                      "Trash"):
            self.assertTrue(self.bundle.contains(
                reference.prefix + title.lower() + reference.suffix))

    def test_bundle_covers_the_three_literal_asset_references(self):
        for url in ("qrc:/Canopy/Classic/assets/ui/folder-blue.svg",
                    "qrc:/Canopy/Classic/assets/brand/penguin-launcher.svg",
                    "qrc:/Canopy/Classic/assets/wallpapers/blue-current.svg"):
            self.assertTrue(self.bundle.contains(url), url)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(main())
    unittest.main()
