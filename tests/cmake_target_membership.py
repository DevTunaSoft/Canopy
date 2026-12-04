"""Test-only parser for CMake target source membership.

It reads CMake files as text and reports which sources each source-adding
command gives a named target. It never runs CMake and never evaluates if()
blocks, so a source inside a conditional still counts as a member. Comments
(``#`` line and ``#[[ ]]`` bracket forms) are removed before parsing, so a
commented-out source is never a member. Forms it does not understand raise
ValueError, which fails the calling test instead of returning a partial list.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC_DIR = ROOT / "prototype" / "classic"
CLASSIC_TARGET = "canopy-classic-spike"

# Sources canopy-classic-spike must compile. Checked against parsed target
# forms, never against raw CMake text (a commented or other-target mention
# of a file must not satisfy the check).
REQUIRED_CLASSIC_SOURCES = (
    "main.cpp",
    "LauncherModel.cpp", "LauncherModel.h",
    "WindowActivationState.cpp", "WindowActivationState.h",
    "RoundedDockIconProvider.cpp", "RoundedDockIconProvider.h",
    "SystemAppLauncher.cpp", "SystemAppLauncher.h",
    "SafeUriOpen.cpp", "SafeUriOpen.h",
    "SingleInstanceGuard.cpp", "SingleInstanceGuard.h",
    "NativeHostEventSource.cpp", "NativeHostEventSource.h",
    "NativeHostEventContract.h",
)

SOURCE_COMMANDS = frozenset({
    "add_executable", "qt_add_executable", "target_sources", "qt_add_qml_module",
})
_SPACE = " \t\r\n"
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_BRACKET_OPEN = re.compile(r"\[(=*)\[")
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r"}
_EXECUTABLE_FLAGS = frozenset({"WIN32", "MACOSX_BUNDLE", "EXCLUDE_FROM_ALL"})
_NON_COMPILED_EXECUTABLE_FORMS = frozenset({"ALIAS", "IMPORTED"})
_SCOPE_KEYWORDS = frozenset({"PRIVATE", "PUBLIC", "INTERFACE"})
_UPPER_KEYWORD = re.compile(r"[A-Z][A-Z0-9_]*\Z")


def _skip_comment(text: str, pos: int) -> int:
    """Return the index just past the comment that starts at text[pos] == '#'."""
    opener = _BRACKET_OPEN.match(text, pos + 1)
    if opener:
        closer = "]" + opener.group(1) + "]"
        end = text.find(closer, opener.end())
        if end < 0:
            raise ValueError("unterminated CMake bracket comment")
        return end + len(closer)
    end = text.find("\n", pos)
    return len(text) if end < 0 else end + 1


def _skip_space(text: str, pos: int) -> int:
    """Skip whitespace and comments; return the next significant index."""
    while pos < len(text):
        if text[pos] in _SPACE:
            pos += 1
        elif text[pos] == "#":
            pos = _skip_comment(text, pos)
        else:
            break
    return pos


def _read_quoted(text: str, pos: int) -> tuple[str, int]:
    out: list[str] = []
    pos += 1  # opening quote
    while pos < len(text):
        ch = text[pos]
        if ch == '"':
            return "".join(out), pos + 1
        if ch == "\\" and pos + 1 < len(text):
            escaped = text[pos + 1]
            out.append(_ESCAPES.get(escaped, escaped))
            pos += 2
            continue
        out.append(ch)
        pos += 1
    raise ValueError("unterminated quoted CMake argument")


def _read_bracket(text: str, opener: re.Match) -> tuple[str, int]:
    closer = "]" + opener.group(1) + "]"
    end = text.find(closer, opener.end())
    if end < 0:
        raise ValueError("unterminated CMake bracket argument")
    return text[opener.end():end], end + len(closer)


def _read_unquoted(text: str, pos: int) -> tuple[str, int]:
    start = pos
    out: list[str] = []
    depth = 0
    while pos < len(text):
        ch = text[pos]
        if ch == "\\" and pos + 1 < len(text):
            escaped = text[pos + 1]
            out.append(_ESCAPES.get(escaped, escaped))
            pos += 2
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and (ch in _SPACE or ch == "#"):
            break
        elif depth == 0 and ch == '"':
            raise ValueError("quoted text inside an unquoted CMake argument")
        out.append(ch)
        pos += 1
    if depth or pos == start:
        raise ValueError(f"malformed CMake argument at offset {start}")
    return "".join(out), pos


def _read_arguments(text: str, pos: int) -> tuple[list[str], int]:
    args: list[str] = []
    while True:
        pos = _skip_space(text, pos)
        if pos >= len(text):
            raise ValueError("unterminated CMake command")
        ch = text[pos]
        if ch == ")":
            return args, pos + 1
        opener = _BRACKET_OPEN.match(text, pos)
        if ch == '"':
            value, pos = _read_quoted(text, pos)
        elif opener is not None:
            value, pos = _read_bracket(text, opener)
        else:
            value, pos = _read_unquoted(text, pos)
        args.append(value)


def parse_cmake_commands(text: str) -> list[tuple[str, list[str]]]:
    """Return (lowercased command name, argument values) for each invocation."""
    commands: list[tuple[str, list[str]]] = []
    pos = _skip_space(text, 0)
    while pos < len(text):
        ident = _IDENT.match(text, pos)
        if ident is None:
            raise ValueError(f"unexpected CMake syntax at offset {pos}")
        pos = _skip_space(text, ident.end())
        if pos >= len(text) or text[pos] != "(":
            raise ValueError(f"expected '(' after {ident.group(0)!r}")
        args, pos = _read_arguments(text, pos + 1)
        commands.append((ident.group(0).lower(), args))
        pos = _skip_space(text, pos)
    return commands


def _qml_module_sources(values: list[str]) -> list[str]:
    """qt_add_qml_module compiles sources only through its SOURCES group."""
    sources: list[str] = []
    in_sources = False
    for value in values:
        if value == "SOURCES":
            in_sources = True
        elif _UPPER_KEYWORD.match(value):
            in_sources = False
        elif in_sources:
            sources.append(value)
    return sources


def cmake_target_forms(text: str, target: str) -> list[tuple[str, list[str]]]:
    """Return (command, sources) for every source-adding form that names target.

    An empty list means the target was not defined in ``text``.
    """
    forms: list[tuple[str, list[str]]] = []
    for command, args in parse_cmake_commands(text):
        if command not in SOURCE_COMMANDS or not args or args[0] != target:
            continue
        values = args[1:]
        if command in ("add_executable", "qt_add_executable"):
            if _NON_COMPILED_EXECUTABLE_FORMS.intersection(values):
                continue
            sources = [v for v in values if v not in _EXECUTABLE_FLAGS]
        elif command == "target_sources":
            if "FILE_SET" in values:
                raise ValueError("target_sources FILE_SET form is not supported")
            sources = [v for v in values if v not in _SCOPE_KEYWORDS]
        elif command == "qt_add_qml_module":
            sources = _qml_module_sources(values)
        else:
            raise ValueError(f"no source rule for command {command!r}")
        forms.append((command, sources))
    return forms


def cmake_files(cmake_dir: Path = CLASSIC_DIR) -> list[Path]:
    """Every CMakeLists.txt and *.cmake file under cmake_dir, in stable order."""
    found = set(cmake_dir.rglob("CMakeLists.txt")) | set(cmake_dir.rglob("*.cmake"))
    return sorted(found)


def classic_target_membership(cmake_dir: Path = CLASSIC_DIR,
                              target: str = CLASSIC_TARGET
                              ) -> tuple[set[str], list[str]]:
    """Return (members of target, names of the commands that contributed)."""
    members: set[str] = set()
    commands: list[str] = []
    for path in cmake_files(cmake_dir):
        text = path.read_text(encoding="utf-8")
        for command, sources in cmake_target_forms(text, target):
            commands.append(command)
            members.update(sources)
    return members, commands
