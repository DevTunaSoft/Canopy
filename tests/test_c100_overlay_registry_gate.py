"""Registry gate for the one Classic overlay ordering.

This gate exists because a QML tree walk and a C++ bridge disagreed about the
same object.  Tonight the quick controls panel was opened by a tree walk that
walked the scene and never found ``canopyQuickControlsOverlay``; the C++ bridge
found exactly that object by name in one call.  Two mechanisms answered the
same question -- "where is the overlay?" -- and returned different answers.
That is what a second authority looks like: not a loud conflict, but two
quietly different maps of the same scene.

The shell now has four overlays (launcher, quick controls, settings,
notifications) whose stacking value and focus rank come from one list,
``classicOverlayOrder()`` in ``prototype/classic/main.cpp``.  The rule is that
nothing else may declare stacking.  Nothing enforced that rule on a new
overlay, so a fifth one added next month could declare ``z: 120`` and nothing
would fail until two panels fought on screen.

This gate's job is to prevent a second authority appearing quietly.  It reads
source text only -- it never starts Qt, renders a frame or inspects a
compositor -- and it fails when:

1. an object name in ``kClassicOverlayItems`` has no QML file that declares it,
   or a QML overlay file has no entry in that table (both are named);
2. any QML file under ``prototype/classic/`` declares stacking for a
   registered overlay: a literal ``z:`` on an overlay root, ``overlayPriority``
   outside the fail-closed property the host fills, or rank arithmetic;
3. the ordering is not total and unique, or the derived z values do not follow
   the ranks strictly;
4. an overlay opening does not reach the one shared focus stack -- a QML
   function that opens an overlay without claiming the stack is a failure;
5. the reason above stops being recorded in this docstring.

Known limits, stated so the gate cannot overclaim:

* The former ``Main.qml`` declarations ``z: 20`` on the ``LauncherOverlay``
  instance and ``z: 101`` on the ``NotificationCenter`` instance are retired.
  Neither instance declares stacking any more; the host applies
  ``classicOverlayZ()`` to both by ``objectName`` at startup, exactly as it
  does for the two host-registered overlays.  ``LEGACY_OVERLAY_Z`` is the
  closed ledger of what is still tolerated and is now empty: any ``z:`` on a
  registered overlay fails.
* ``LauncherOverlay.qml`` and ``NotificationCenter.qml`` no longer special-case
  quick controls at the numeric rank 3 in ``topmostOverlay()``: they read the
  priority the host injected, which quick controls exposes as
  ``escapePrecedence`` (derived from ``overlayPriority``). ``LEGACY_RANK_LITERALS``
  is the closed ledger of hardcoded rank comparisons and is now empty.
  All four overlays declare the fail-closed ``overlayPriority`` sentinel and
  derive ``escapePrecedence`` from it; the sentinel test fails when any one of
  them keeps a literal, drifts from the sentinel or stops deriving, and when a
  file outside the registry declares the property.
* A stacking declaration hidden inside a JS object literal or a
  ``PropertyChanges`` block on the root is outside this scan's shape; frames
  and the compiled behaviour are evidence of a different kind.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = CLASSIC / "main.cpp"
MAIN_QML = CLASSIC / "Main.qml"
QML_FILES = sorted(CLASSIC.rglob("*.qml"))

DOCUMENTED_ORDER = [
    "menu",
    "launcher",
    "quick_controls",
    "settings",
    "notifications",
]

# The one entry that opens each overlay.  The host and the QML toggle both go
# through it; it must claim the shared stack before anything becomes visible.
OPEN_ENTRY = {
    "launcher": "openLauncher",
    "quick_controls": "openControls",
    "settings": "openPanel",
    "notifications": "openCenter",
}
CLOSE_ENTRY = {
    "launcher": "closeLauncher",
    "quick_controls": "closeControls",
    "settings": "closePanel",
    "notifications": "closeCenter",
}
TOGGLE_ENTRY = {
    "launcher": "toggleLauncher",
    "quick_controls": "toggleControls",
    "settings": "togglePanel",
    "notifications": "toggleCenter",
}

# main.cpp holds these overlay objects in local variables; each variable may
# only be driven through the one entry named above.
HOST_OVERLAY_VARIABLES = {
    "applicationLauncher": "launcher",
    "quickControlsOverlay": "quick_controls",
    "settingsOverlay": "settings",
    "center": "notifications",
}

# Exact, closed debt ledger.  (file, enclosing overlay type, literal value).
# Both former declarations are retired: Main.qml now declares no z on either
# overlay instance and the host applies classicOverlayZ() by objectName.  The
# ledger stays as the gate's allowance list, so it must remain empty: a new
# literal is a second authority and fails here.
LEGACY_OVERLAY_Z = set()

# Exact, closed debt ledger for hardcoded rank fallbacks in QML.
# All four overlays now read stack.owner in topmostOverlay(); the rank chooses
# paint order only. The ledger is empty and the only tolerated sentinel is the
# host-injected 1000: a numeric rank, and the retired 99, fail here.
LEGACY_RANK_LITERALS = set()

SENTINEL_RANK = 1000
SENTINEL_PRIORITIES = {SENTINEL_RANK}
Z_BASE = 100


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def scrub(source: str, blank_strings: bool) -> str:
    """Remove comments (and optionally string bodies), preserving offsets."""
    text = normalized(source)
    out = []
    index = 0
    length = len(text)
    in_line_comment = False
    in_block_comment = False
    in_string = False
    while index < length:
        character = text[index]
        if in_line_comment:
            if character == "\n":
                in_line_comment = False
                out.append(character)
            else:
                out.append(" ")
            index += 1
            continue
        if in_block_comment:
            if character == "*" and index + 1 < length and text[index + 1] == "/":
                out.append("  ")
                index += 2
                in_block_comment = False
                continue
            out.append("\n" if character == "\n" else " ")
            index += 1
            continue
        if in_string:
            if character == "\\" and index + 1 < length:
                out.append("  " if blank_strings else text[index:index + 2])
                index += 2
                continue
            if character == '"':
                in_string = False
                out.append(character)
                index += 1
                continue
            out.append((" " if blank_strings else character)
                       if character != "\n" else "\n")
            index += 1
            continue
        if character == "/" and index + 1 < length and text[index + 1] == "/":
            in_line_comment = True
            out.append("  ")
            index += 2
            continue
        if character == "/" and index + 1 < length and text[index + 1] == "*":
            in_block_comment = True
            out.append("  ")
            index += 2
            continue
        if character == '"':
            in_string = True
            out.append(character)
            index += 1
            continue
        out.append(character)
        index += 1
    return "".join(out)


def code_of(source: str) -> str:
    """Source with comments removed and string contents intact."""
    return scrub(source, blank_strings=False)


def shape_of(source: str) -> str:
    """Source with comments and string bodies removed, for brace structure."""
    return scrub(source, blank_strings=True)


def line_at(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1


def brace_bounds(source: str, opening: int, label: str) -> tuple[int, int]:
    """Return (start, end) offsets of the brace-balanced body."""
    if opening < 0 or source[opening] != "{":
        raise AssertionError(label + ": expected an opening brace")
    depth = 0
    for index in range(opening, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return opening + 1, index
    raise AssertionError(label + ": has an unbalanced body")


def block_body(source: str, opening: int, label: str) -> tuple[str, int]:
    start, end = brace_bounds(source, opening, label)
    return source[start:end], start


def block_chains(source: str) -> dict[int, tuple[str, ...]]:
    """Map each line to the object-type chain enclosing it."""
    shape = shape_of(source)
    chains: dict[int, tuple[str, ...]] = {1: ()}
    stack: list[str] = []
    header: list[str] = []
    number = 1
    for character in shape:
        if character == "\n":
            number += 1
            header = []
            chains[number] = tuple(stack)
        elif character == "{":
            text = "".join(header)
            match = re.search(r"([A-Za-z_][\w.]*)\s*$", text)
            stack.append(match.group(1) if match else "")
            header = []
        elif character == "}":
            if stack:
                stack.pop()
            header = []
        else:
            header.append(character)
    return chains


def root_info(source: str, label: str) -> tuple[str, str | None, int]:
    """Return (root type, root objectName or None, root line)."""
    shape = shape_of(source)
    code = code_of(source)
    match = re.search(r"^\s*([A-Za-z_][\w.]*)\s*\{", shape, re.MULTILINE)
    if not match:
        raise AssertionError(label + ": declares no root object")
    opening = shape.find("{", match.start())
    start, end = brace_bounds(shape, opening, label)
    shape_body = shape[start:end]
    prefix_length = len(shape_body.split("{", 1)[0])
    prefix = code[start:start + prefix_length]
    name = re.search(r'objectName\s*:\s*"([^"]+)"', prefix)
    return match.group(1), (name.group(1) if name else None), line_at(
        shape, match.start())


def functions_of(source: str, label: str) -> dict[str, tuple[str, int]]:
    """Map QML function name -> (body, declaration line)."""
    shape = shape_of(source)
    code = code_of(source)
    found: dict[str, tuple[str, int]] = {}
    for match in re.finditer(
            r"\bfunction\s+([A-Za-z_]\w*)\s*\([^)]*\)\s*\{", shape):
        opening = shape.find("{", match.end() - 1)
        start, end = brace_bounds(shape, opening, label + ": " + match.group(1))
        found.setdefault(match.group(1),
                         (code[start:end], line_at(shape, match.start())))
    return found


def overlay_order(source: str) -> tuple[list[str], int]:
    code = code_of(source)
    match = re.search(
        r"static\s+const\s+QStringList\s*&\s*classicOverlayOrder\(\)\s*\{", code)
    if not match:
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayOrder() is missing")
    body, _ = block_body(code, code.find("{", match.start()),
                         "prototype/classic/main.cpp: classicOverlayOrder()")
    ids = re.findall(r'QStringLiteral\("([a-z_]+)"\)', body)
    return ids, line_at(code, match.start())


def scene_entries(source: str) -> list[tuple[str, str, int]]:
    code = code_of(source)
    match = re.search(r"kClassicOverlayItems\[\]\s*=\s*\{", code)
    if not match:
        raise AssertionError(
            "prototype/classic/main.cpp: kClassicOverlayItems is missing")
    body, offset = block_body(code, code.find("{", match.start()),
                              "prototype/classic/main.cpp: kClassicOverlayItems")
    entries = []
    for entry in re.finditer(r'\{\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\}', body):
        entries.append((entry.group(1), entry.group(2),
                        line_at(code, offset + entry.start())))
    return entries


def rank_formula(source: str) -> str:
    code = code_of(source)
    match = re.search(r"static\s+int\s+classicOverlayRank\s*\([^)]*\)\s*\{", code)
    if not match:
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayRank() is missing")
    body, _ = block_body(code, code.find("{", match.start()),
                         "prototype/classic/main.cpp: classicOverlayRank()")
    returns = re.findall(r"return\s+([^;]+);", body)
    if not returns:
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayRank() returns nothing")
    return returns[-1].strip()


def z_values(source: str, order: list[str]) -> list[int]:
    code = code_of(source)
    match = re.search(r"static\s+int\s+classicOverlayZ\s*\([^)]*\)\s*\{", code)
    if not match:
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayZ() is missing")
    body, _ = block_body(code, code.find("{", match.start()),
                         "prototype/classic/main.cpp: classicOverlayZ()")
    returns = re.findall(r"return\s+([^;]+);", body)
    derived = [item.strip() for item in returns
               if "classicOverlayOrder().size()" in item]
    if not derived:
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayZ() does not derive "
            "from classicOverlayOrder().size()")
    expression = derived[-1]
    candidate = expression.replace("classicOverlayOrder().size()", str(len(order)))
    candidate = re.sub(r"\brank\b", "r", candidate).replace("/", "//")
    if not re.fullmatch(r"[0-9+\-*/() r]+", candidate):
        raise AssertionError(
            "prototype/classic/main.cpp: classicOverlayZ() expression cannot "
            "be evaluated: " + expression)
    program = compile(candidate, "<classicOverlayZ>", "eval")
    return [eval(program, {"__builtins__": {}}, {"r": rank})
            for rank in range(1, len(order) + 1)]


class OverlayRegistryGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main_text = normalized(MAIN.read_text(encoding="utf-8"))
        cls.main_code = code_of(cls.main_text)
        cls.order, cls.order_line = overlay_order(cls.main_text)
        cls.entries = scene_entries(cls.main_text)
        cls.order_rank = rank_formula(cls.main_text)

        cls.files: dict[str, str] = {}
        cls.roots: dict[str, tuple[str, str | None, int]] = {}
        cls.chains: dict[str, dict[int, tuple[str, ...]]] = {}
        for path in QML_FILES:
            relative = path.relative_to(CLASSIC).as_posix()
            text = normalized(path.read_text(encoding="utf-8"))
            cls.files[relative] = text
            cls.roots[relative] = root_info(
                text, "prototype/classic/" + relative)
            cls.chains[relative] = block_chains(text)

        # Every QML file that behaves as an overlay: it exposes ``opened`` and
        # names itself with overlayId.  This is the registry's QML half.
        cls.overlays: dict[str, dict[str, object]] = {}
        for relative, text in cls.files.items():
            match = re.search(
                r'readonly\s+property\s+string\s+overlayId\s*:\s*"([a-z_]+)"',
                code_of(text))
            if not match:
                continue
            cls.overlays[relative] = {
                "id": match.group(1),
                "line": line_at(code_of(text), match.start()),
                "object_name": cls.roots[relative][1],
                "root_type": cls.roots[relative][0],
                "functions": functions_of(text, "prototype/classic/" + relative),
            }
        cls.overlay_ids = {info["id"] for info in cls.overlays.values()}
        cls.overlay_types = {
            Path(relative).stem for relative in cls.overlays
        }

    # -- 1. registry: every name has a file, every file has a name ----------

    def test_the_one_order_is_declared_in_main_cpp(self):
        self.assertTrue(
            MAIN.is_file(),
            "prototype/classic/main.cpp: file is missing; the ordering table "
            "must live there")
        self.assertGreaterEqual(
            len(self.order), 2,
            "prototype/classic/main.cpp:%d: classicOverlayOrder() names %r; "
            "the gate cannot enumerate overlays without the table"
            % (self.order_line, self.order))

    def test_the_order_is_the_documented_topmost_first_list(self):
        self.assertEqual(
            self.order, DOCUMENTED_ORDER,
            "prototype/classic/main.cpp:%d: classicOverlayOrder() is %r, not "
            "the documented topmost-first list %r"
            % (self.order_line, self.order, DOCUMENTED_ORDER))

    def test_every_object_name_in_the_table_has_exactly_one_overlay_file(self):
        problems = []
        for object_name, overlay_id, line in self.entries:
            declaring = [relative for relative, root in self.roots.items()
                         if root[1] == object_name]
            if len(declaring) != 1:
                problems.append(
                    "prototype/classic/main.cpp:%d names %r for %r but %d QML "
                    "files declare that objectName: %r"
                    % (line, object_name, overlay_id, len(declaring),
                       sorted(declaring)))
                continue
            relative = declaring[0]
            if relative not in self.overlays:
                problems.append(
                    "prototype/classic/%s declares objectName %r, which "
                    "prototype/classic/main.cpp:%d registers as %r, but the "
                    "file declares no overlayId and is not in the registry"
                    % (relative, object_name, line, overlay_id))
                continue
            found_id = self.overlays[relative]["id"]
            if found_id != overlay_id:
                problems.append(
                    "prototype/classic/%s declares overlayId %r, but "
                    "prototype/classic/main.cpp:%d registers objectName %r "
                    "as %r"
                    % (relative, found_id, line, object_name, overlay_id))
        if problems:
            self.fail("prototype/classic/main.cpp and overlay QML disagree: "
                      + "; ".join(problems))

    def test_every_overlay_file_has_an_entry_in_the_table(self):
        problems = []
        for relative, info in sorted(self.overlays.items()):
            if info["id"] not in [entry[1] for entry in self.entries]:
                problems.append(
                    "prototype/classic/%s:%d declares overlayId %r, but "
                    "kClassicOverlayItems in prototype/classic/main.cpp has no "
                    "entry for it" % (relative, info["line"], info["id"]))
        if problems:
            self.fail("an overlay file is outside the one registry: "
                      + "; ".join(problems))

    def test_a_qml_overlay_cannot_exist_without_registering(self):
        declared = {relative for relative, text in self.files.items()
                    if re.search(r"property\s+bool\s+opened\b", code_of(text))}
        self.assertEqual(
            declared, set(self.overlays),
            "QML files declaring 'property bool opened' are %r, but files "
            "declaring overlayId are %r; an overlay that does not register in "
            "prototype/classic/main.cpp is a second registry"
            % (sorted(declared), sorted(self.overlays)))

    def test_every_registered_overlay_is_loaded_by_the_shell(self):
        problems = []
        main_qml = code_of(self.files["Main.qml"])
        for object_name, overlay_id, line in self.entries:
            relative = next(relative for relative, root in self.roots.items()
                            if root[1] == object_name)
            file_name = Path(relative).name
            loaded_by_component = file_name in self.main_code
            loaded_by_main_qml = re.search(
                r"\b%s\s*\{" % re.escape(Path(relative).stem), main_qml)
            if not loaded_by_component and not loaded_by_main_qml:
                problems.append(
                    "prototype/classic/main.cpp:%d registers %r (%r), but "
                    "neither a qrc component URL in main.cpp nor an instance "
                    "in Main.qml loads prototype/classic/%s"
                    % (line, object_name, overlay_id, relative))
        if problems:
            self.fail("a registered overlay is not in the shipped scene: "
                      + "; ".join(problems))

    # -- 2. no second stacking declaration in QML --------------------------

    def test_no_overlay_qml_sets_a_literal_z(self):
        found = set()
        problems = []
        for relative, text in self.files.items():
            chain_by_line = self.chains[relative]
            defines_overlay = relative in self.overlays
            for number, line in enumerate(shape_of(text).split("\n"), start=1):
                for match in re.finditer(r"(?<![\w.$])z\s*:\s*([^,;}\n]+)",
                                         line):
                    value = match.group(1).strip()
                    chain = chain_by_line.get(number, ())
                    enclosing = [item for item in chain
                                 if item in self.overlay_types]
                    on_root = defines_overlay and len(chain) == 1
                    if not enclosing and not on_root:
                        continue
                    owner = enclosing[-1] if enclosing else chain[0]
                    key = (relative, owner, value)
                    found.add(key)
                    if key not in LEGACY_OVERLAY_Z:
                        problems.append(
                            "prototype/classic/%s:%d sets z on %s: %s"
                            % (relative, number, owner, line.strip()))
        if problems:
            self.fail("a QML file declares a second stacking value: %s; only "
                      "classicOverlayZ() in prototype/classic/main.cpp may "
                      "decide z" % "; ".join(problems))
        self.assertEqual(
            found, LEGACY_OVERLAY_Z,
            "the QML z ledger drifted: found %r, pinned %r; a new literal is "
            "a second authority, a missing one means the ledger must shrink"
            % (sorted(found), sorted(LEGACY_OVERLAY_Z)))

    def test_the_main_qml_z_debt_is_exactly_the_pinned_two(self):
        hits = []
        chains = self.chains["Main.qml"]
        for number, line in enumerate(shape_of(self.files["Main.qml"]).split("\n"),
                                      start=1):
            for match in re.finditer(r"(?<![\w.$])z\s*:\s*([^,;}\n]+)", line):
                enclosing = [item for item in chains.get(number, ())
                             if item in self.overlay_types]
                if enclosing:
                    hits.append((number, enclosing[-1], match.group(1).strip()))
        self.assertEqual(
            len(hits), len(LEGACY_OVERLAY_Z),
            "prototype/classic/Main.qml declares %d overlay z values %r, but "
            "the closed debt ledger pins %d; the host overwrites these, it "
            "does not license more"
            % (len(hits), hits, len(LEGACY_OVERLAY_Z)))

    def test_overlay_priority_is_only_the_host_injected_property(self):
        allowed_declaration = re.compile(
            r"property\s+int\s+overlayPriority\s*:\s*%d\b" % SENTINEL_RANK)
        allowed_read = re.compile(r"escapePrecedence\s*:\s*overlayPriority\b")
        problems = []
        for relative, text in self.files.items():
            for number, line in enumerate(code_of(text).split("\n"), start=1):
                if "overlayPriority" not in line:
                    continue
                residual = allowed_read.sub("", allowed_declaration.sub("", line))
                if "overlayPriority" in residual:
                    problems.append(
                        "prototype/classic/%s:%d uses overlayPriority outside "
                        "the host-injected property: %s"
                        % (relative, number, line.strip()))
        if problems:
            self.fail("a QML file claims the rank instead of receiving it: "
                      + "; ".join(problems))

    def test_every_overlay_keeps_the_fail_closed_sentinel(self):
        # Widened from the settings/quick-controls pair: after #1033 all four
        # host-injected overlays declare the sentinel and derive their rank
        # from it, so leaving any one of them out of this check would license
        # a second rank silently.
        problems = []
        for relative in sorted(self.overlays):
            text = code_of(self.files[relative])
            declarations = re.findall(
                r"property\s+int\s+overlayPriority\s*:\s*(-?\d+)", text)
            if declarations != [str(SENTINEL_RANK)]:
                problems.append(
                    "prototype/classic/%s declares overlayPriority %r, not "
                    "the single fail-closed sentinel %d"
                    % (relative, declarations, SENTINEL_RANK))
            if not re.search(r"readonly\s+property\s+int\s+"
                             r"escapePrecedence\s*:\s*overlayPriority", text):
                problems.append(
                    "prototype/classic/%s does not derive escapePrecedence "
                    "from the host-injected overlayPriority" % relative)
        declaring = {
            relative for relative, text in self.files.items()
            if re.search(r"property\s+int\s+overlayPriority\s*:", code_of(text))
        }
        if declaring - set(self.overlays):
            problems.append(
                "files outside the overlay registry declare overlayPriority: %r"
                % sorted(declaring - set(self.overlays)))
        if problems:
            self.fail("overlay rank property drifted: " + "; ".join(problems))

    def test_qml_never_performs_rank_arithmetic(self):
        rank_property = re.compile(
            r"(?:escapePrecedence|overlayPriority)\s*:\s*([^,;}\n]+)")
        problems = []
        for relative, text in self.files.items():
            code = code_of(text)
            for number, line in enumerate(code.split("\n"), start=1):
                if re.search(r"\b(classicOverlayOrder|classicOverlayRank|"
                             r"classicOverlayZ)\b", line):
                    problems.append(
                        "prototype/classic/%s:%d reads a C++ ordering helper: %s"
                        % (relative, number, line.strip()))
                if re.search(r"(?<![\w.$])rank\b", line):
                    problems.append(
                        "prototype/classic/%s:%d computes a rank in QML: %s"
                        % (relative, number, line.strip()))
                for match in rank_property.finditer(line):
                    if re.search(r"[+\-*/]", match.group(1)):
                        problems.append(
                            "prototype/classic/%s:%d derives a stacking "
                            "number arithmetically: %s"
                            % (relative, number, line.strip()))
                for z_match in re.finditer(r"(?<![\w.$])z\s*:\s*([^,;}\n]+)",
                                           line):
                    if re.search(r"[+\-*/]", z_match.group(1)):
                        problems.append(
                            "prototype/classic/%s:%d computes z in QML: %s"
                            % (relative, number, line.strip()))
        if problems:
            self.fail("QML holds a second copy of the ordering arithmetic: "
                      + "; ".join(problems))

    def test_hardcoded_rank_fallbacks_are_pinned_and_closed(self):
        found = set()
        problems = []
        patterns = (
            re.compile(r"\bbestPriority\s*=\s*(-?\d+)"),
            re.compile(r"(-?\d+)\s*[<>]=?\s*bestPriority"),
            re.compile(r"(?<![\w.])priority\s*:\s*(-?\d+)"),
            re.compile(r"\.priority\s*=\s*(-?\d+)"),
        )
        for relative, text in self.files.items():
            for number, line in enumerate(code_of(text).split("\n"), start=1):
                for pattern in patterns:
                    for match in pattern.finditer(line):
                        value = match.group(1)
                        if int(value) in SENTINEL_PRIORITIES:
                            continue
                        key = (relative, value)
                        found.add(key)
                        if key not in LEGACY_RANK_LITERALS:
                            problems.append(
                                "prototype/classic/%s:%d hardcodes rank %s: %s"
                                % (relative, number, value, line.strip()))
        if problems:
            self.fail("QML declares a second rank table: " + "; ".join(problems))
        self.assertEqual(
            found, LEGACY_RANK_LITERALS,
            "the hardcoded-rank ledger drifted: found %r, pinned %r; the "
            "ordering lives in classicOverlayOrder() and nowhere else"
            % (sorted(found), sorted(LEGACY_RANK_LITERALS)))

    # -- 3. the ordering is total, unique and consistent with z ------------

    def test_ranks_are_total_and_unique(self):
        ids = [entry[1] for entry in self.entries]
        self.assertEqual(
            sorted(self.order), sorted(set(self.order)),
            "prototype/classic/main.cpp:%d: classicOverlayOrder() repeats an "
            "id: %r" % (self.order_line, self.order))
        self.assertEqual(
            ids, self.order[1:],
            "prototype/classic/main.cpp:%d: kClassicOverlayItems is %r, but "
            "classicOverlayOrder() after the menu popup is %r"
            % (self.entries[0][2], ids, self.order[1:]))
        match = re.fullmatch(
            r"index\s*<\s*0\s*\?\s*0\s*:\s*index\s*\+\s*(\d+)", self.order_rank)
        self.assertIsNotNone(
            match,
            "prototype/classic/main.cpp: classicOverlayRank() cannot be read "
            "as a total rank, found %r" % self.order_rank)
        assert match is not None
        step = int(match.group(1))
        ranks = [index + step for index in range(len(self.order))]
        self.assertEqual(
            ranks, list(range(1, len(self.order) + 1)),
            "prototype/classic/main.cpp: classicOverlayRank() yields %r for %r, "
            "which is not the total order 1..%d"
            % (ranks, self.order, len(self.order)))
        self.assertEqual(
            len(set(ranks)), len(ranks),
            "prototype/classic/main.cpp: two overlays share a rank in %r"
            % (ranks,))

    def test_the_rank_formula_is_index_plus_one_and_zero_when_unknown(self):
        self.assertRegex(
            self.order_rank,
            r"index\s*<\s*0\s*\?\s*0\s*:\s*index\s*\+\s*1",
            "prototype/classic/main.cpp: classicOverlayRank() returns %r; an "
            "unknown overlay must rank 0 (never topmost) and a known one must "
            "rank its index plus one" % self.order_rank)

    def test_z_values_descend_strictly_with_the_ranks(self):
        values = z_values(self.main_text, self.order)
        self.assertEqual(
            len(values), len(self.order),
            "prototype/classic/main.cpp: classicOverlayZ() produced %r for %r"
            % (values, self.order))
        self.assertEqual(
            len(set(values)), len(values),
            "prototype/classic/main.cpp: z values %r are not distinct; a tie "
            "is the 101/101 overlay defect" % (values,))
        self.assertTrue(
            all(left > right for left, right in zip(values, values[1:])),
            "prototype/classic/main.cpp: z values %r do not descend strictly "
            "with rank for %r" % (values, self.order))
        self.assertTrue(
            all(left - right == 1 for left, right in zip(values, values[1:])),
            "prototype/classic/main.cpp: z values %r are not consecutive; the "
            "ordering must be total with no gap another overlay can occupy"
            % (values,))
        self.assertTrue(
            all(value >= Z_BASE for value in values),
            "prototype/classic/main.cpp: z values %r fall below %d; overlays "
            "must stack above the dock and chrome" % (values, Z_BASE))

    def test_every_content_overlay_receives_the_shared_rank_and_z(self):
        body = None
        for match in re.finditer(r"applyClassicOverlayOrder\s*\(", self.main_code):
            opening = self.main_code.find("{", match.end() - 1)
            candidate, _ = block_body(self.main_code, opening,
                                      "prototype/classic/main.cpp: "
                                      "applyClassicOverlayOrder()")
            if "kClassicOverlayItems" in candidate:
                body = candidate
                break
        self.assertIsNotNone(
            body,
            "prototype/classic/main.cpp: applyClassicOverlayOrder() does not "
            "walk kClassicOverlayItems, so a registered overlay can miss the "
            "shared rank and z")
        self.assertIn(
            "item->setZ(z);", body,
            "prototype/classic/main.cpp: applyClassicOverlayOrder() does not "
            "apply the derived z")
        self.assertIn(
            'item->setProperty("overlayPriority", rank);', body,
            "prototype/classic/main.cpp: applyClassicOverlayOrder() does not "
            "inject the shared rank")
        self.assertIn(
            "rank != previousRank + 1 || z >= previousZ", body,
            "prototype/classic/main.cpp: applyClassicOverlayOrder() does not "
            "refuse a scene whose rank and z disagree")
        self.assertGreaterEqual(
            self.main_code.count("applyClassicOverlayOrder("), 2,
            "prototype/classic/main.cpp: applyClassicOverlayOrder() is defined "
            "but never called at startup")
        for overlay_id in ("menu", "quick_controls", "settings"):
            self.assertIn(
                'classicOverlayRank(QStringLiteral("%s"))' % overlay_id,
                self.main_code,
                "prototype/classic/main.cpp: %r never takes a rank from "
                "classicOverlayRank()" % overlay_id)

    def test_no_overlay_receives_a_literal_z_or_rank_from_cpp(self):
        self.assertNotRegex(
            self.main_code,
            r"(?:quickControlsOverlay|settingsOverlay|applicationLauncher|"
            r"center)\s*->\s*setZ\s*\(\s*\d+\s*\)",
            "prototype/classic/main.cpp: an overlay is given a literal z; the "
            "value must come from classicOverlayZ()")
        self.assertNotRegex(
            self.main_code,
            r'setProperty\("overlayPriority",\s*\d+\)',
            "prototype/classic/main.cpp: an overlay is given a literal "
            "overlayPriority; the value must come from classicOverlayRank()")

    def test_the_menu_is_a_rank_without_a_scene_item(self):
        self.assertEqual(
            self.order[0], "menu",
            "prototype/classic/main.cpp:%d: the popup layer must be the first "
            "rank, found %r" % (self.order_line, self.order[0]))
        self.assertNotIn(
            "menu", [entry[1] for entry in self.entries],
            "prototype/classic/main.cpp: 'menu' is listed as a scene item, "
            "but the popup layer has no content item to stack")

    # -- 4. one entry: every opening reaches the shared stack ---------------

    def test_every_overlay_declares_the_shared_stack_claim(self):
        problems = []
        for relative, info in sorted(self.overlays.items()):
            functions = info["functions"]
            if "claimOverlayFocus" not in functions:
                problems.append(
                    "prototype/classic/%s: declares no claimOverlayFocus()"
                    % relative)
                continue
            body = functions["claimOverlayFocus"][0]
            for required in ("overlayStack()", "stack.owner = overlayId",
                             "stack.meta[overlayId]", "opened = true"):
                if required not in body:
                    problems.append(
                        "prototype/classic/%s: claimOverlayFocus() does not "
                        "contain %r" % (relative, required))
        if problems:
            self.fail("an overlay can open without the one stack: "
                      + "; ".join(problems))

    def test_every_open_entry_reaches_the_shared_stack(self):
        problems = []
        for relative, info in sorted(self.overlays.items()):
            overlay_id = info["id"]
            functions = info["functions"]
            entry = OPEN_ENTRY.get(overlay_id)
            if entry is None:
                problems.append(
                    "prototype/classic/%s: no canonical open entry is defined "
                    "for overlayId %r in this gate" % (relative, overlay_id))
                continue
            if entry not in functions:
                problems.append(
                    "prototype/classic/%s: %s() is missing; %r must open "
                    "through it" % (relative, entry, overlay_id))
                continue
            body, line = functions[entry]
            if "claimOverlayFocus(" not in body:
                problems.append(
                    "prototype/classic/%s:%d: %s() does not claim the shared "
                    "stack" % (relative, line, entry))
            toggle = TOGGLE_ENTRY[overlay_id]
            if toggle not in functions:
                problems.append(
                    "prototype/classic/%s: %s() is missing" % (relative, toggle))
            elif entry not in functions[toggle][0]:
                problems.append(
                    "prototype/classic/%s:%d: %s() opens without %s()"
                    % (relative, functions[toggle][1], toggle, entry))
        if problems:
            self.fail("an overlay opening bypasses the one stack entry: "
                      + "; ".join(problems))

    def test_no_qml_function_opens_an_overlay_without_the_stack(self):
        problems = []
        for relative, info in sorted(self.overlays.items()):
            for name, (body, line) in sorted(info["functions"].items()):
                if not re.search(r"(?<![\w.])opened\s*=\s*true\b", body):
                    continue
                if name == "claimOverlayFocus":
                    continue
                if "claimOverlayFocus(" not in body:
                    problems.append(
                        "prototype/classic/%s:%d: %s() sets opened = true "
                        "without claimOverlayFocus()" % (relative, line, name))
        if problems:
            self.fail("a QML function opens an overlay outside the shared "
                      "stack: " + "; ".join(problems))

    def test_the_stack_is_discovered_by_object_name_not_by_z(self):
        problems = []
        expected_names = {entry[0] for entry in self.entries}
        for relative, info in sorted(self.overlays.items()):
            functions = info["functions"]
            if "overlayStack" not in functions:
                problems.append(
                    "prototype/classic/%s: declares no overlayStack()"
                    % relative)
                continue
            body = functions["overlayStack"][0]
            if "findOverlayItem" not in body:
                problems.append(
                    "prototype/classic/%s: overlayStack() does not find the "
                    "carrier by name" % relative)
            if "focusStackCarrier" not in body:
                problems.append(
                    "prototype/classic/%s: overlayStack() does not read "
                    "focusStackCarrier" % relative)
            if "return localOverlayFocusStack" not in body:
                problems.append(
                    "prototype/classic/%s: overlayStack() has no fail-closed "
                    "local carrier" % relative)
            declared_names = set(re.findall(
                r'"(canopy[A-Za-z]+)"', functions["overlayStack"][0]))
            if declared_names != expected_names:
                problems.append(
                    "prototype/classic/%s: overlayStack() searches for %r, "
                    "but the registry objectNames are %r; the walk must know "
                    "every registered overlay"
                    % (relative, sorted(declared_names),
                       sorted(expected_names)))
        if problems:
            self.fail("the QML tree walk and the registry disagree: "
                      + "; ".join(problems))

    def test_the_qml_overlay_lookup_matches_the_registry(self):
        table = {overlay_id: object_name
                 for object_name, overlay_id, _ in self.entries}
        problems = []
        checked = 0
        for relative, info in sorted(self.overlays.items()):
            functions = info["functions"]
            if "overlayItem" not in functions:
                # The launcher and the notification centre keep their older
                # focus path; only files that expose the id->item map are
                # compared, and the stack walk above already names every
                # registered objectName in all four files.
                continue
            checked += 1
            body = functions["overlayItem"][0]
            pairs = dict(re.findall(
                r'id\s*===\s*"([a-z_]+)"[^\n]*\n\s*return\s+findOverlayItem'
                r'\([^\n]*?"(canopy[A-Za-z]+)"', body))
            if pairs != table:
                problems.append(
                    "prototype/classic/%s: overlayItem() maps %r, but "
                    "kClassicOverlayItems maps %r"
                    % (relative, pairs, table))
        if problems:
            self.fail("a QML id-to-objectName map drifted from the registry: "
                      + "; ".join(problems))
        self.assertGreaterEqual(
            checked, 1,
            "no QML overlay exposes overlayItem(); the id-to-objectName map "
            "cannot be checked against prototype/classic/main.cpp")

    def test_the_host_drives_overlays_only_through_the_canonical_entries(self):
        allowed = {overlay_id: {OPEN_ENTRY[overlay_id], CLOSE_ENTRY[overlay_id],
                                TOGGLE_ENTRY[overlay_id]}
                   for overlay_id in OPEN_ENTRY}
        problems = []
        for match in re.finditer(
                r'invokeMethod\(\s*(applicationLauncher|quickControlsOverlay|'
                r'settingsOverlay|center)\s*,\s*"([A-Za-z_]+)"', self.main_code):
            variable, method = match.group(1), match.group(2)
            overlay_id = HOST_OVERLAY_VARIABLES[variable]
            relative = next(relative for relative, info
                            in self.overlays.items()
                            if info["id"] == overlay_id)
            if method not in allowed[overlay_id]:
                problems.append(
                    "prototype/classic/main.cpp:%d invokes %s on %s; the only "
                    "entries are %r"
                    % (line_at(self.main_code, match.start()), method, variable,
                       sorted(allowed[overlay_id])))
            if method not in self.overlays[relative]["functions"]:
                problems.append(
                    "prototype/classic/main.cpp:%d invokes %s, which "
                    "prototype/classic/%s does not define"
                    % (line_at(self.main_code, match.start()), method, relative))
        if problems:
            self.fail("the host opens an overlay by a second entry: "
                      + "; ".join(problems))

    def test_main_qml_callbacks_use_the_canonical_entries(self):
        code = code_of(self.files["Main.qml"])
        allowed = set(OPEN_ENTRY.values()) | set(TOGGLE_ENTRY.values())
        found = set(re.findall(
            r"\.((?:open|toggle)(?:Launcher|Center|Controls|Panel))\s*\(", code))
        self.assertEqual(
            found - allowed, set(),
            "prototype/classic/Main.qml calls %r, which is not a canonical "
            "overlay entry %r" % (sorted(found - allowed), sorted(allowed)))
        self.assertTrue(
            found & {OPEN_ENTRY["launcher"], TOGGLE_ENTRY["launcher"]},
            "prototype/classic/Main.qml: no launcher entry is wired")
        self.assertIn(
            TOGGLE_ENTRY["notifications"], found,
            "prototype/classic/Main.qml: the notification shortcut does not "
            "use %s()" % TOGGLE_ENTRY["notifications"])

    # -- 5. the reason stays recorded -------------------------------------

    def test_the_docstring_states_why_this_gate_exists(self):
        text = " ".join((__doc__ or "").split()).lower()
        self.assertIn(
            "tree walk", text,
            "tests/test_c100_overlay_registry_gate.py: the module docstring "
            "must record the tree walk that could not find the overlay")
        self.assertIn(
            "bridge", text,
            "tests/test_c100_overlay_registry_gate.py: the module docstring "
            "must record the bridge that found the same object by name")
        self.assertIn(
            "second authority", text,
            "tests/test_c100_overlay_registry_gate.py: the module docstring "
            "must state that the gate prevents a second authority appearing "
            "quietly")


if __name__ == "__main__":
    unittest.main()
