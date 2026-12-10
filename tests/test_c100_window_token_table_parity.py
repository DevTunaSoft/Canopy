"""The compiled window tables must carry every token the launch table implies.

``SystemAppLauncher.cpp`` is what the dock may start; ``main.cpp`` decides
which live window belongs to a tile from the ``WM_CLASS`` class half and the
``/proc/<pid>/exe`` basename. Both are compiled, so the shell cannot read the
Python derivation at run time: its two ``AppToken`` tables are the derivation,
restated by hand. A missing token is a window the user can see and the shell
calls ``not_found`` -- the measured Elisa defect (``WM_CLASS`` class half
``elisa``) whose absence from ``kClassTokens`` left Music unattributable.

Tokens are derived here from the compiled launch table with this module's own
parser, not from any Python mirror, so a bug in a mirror cannot vouch for
itself. Both directions: every id's class and executable token is present and
points at its own tile, and no table entry names a token that no id -- or the
declared packaging-alias table -- explains. Category words are excluded exactly
as the observer module excludes them.
"""
import re
import unittest
from pathlib import Path

from canopy_features.windows import x11_client_list as declared

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
SUFFIX = ".desktop"
# A window classed `terminal` is not necessarily the Terminal tile.
GENERIC = frozenset(("calendar", "settings", "terminal"))

_LABEL_BLOCK = re.compile(
    r'\{\s*QStringLiteral\("([A-Za-z]+)"\),\s*\{(.*?)\}', re.S)
_ID_LITERAL = re.compile(r'QStringLiteral\("([^"]+\.desktop)"\)')
_TOKEN_ENTRY = re.compile(r'\{"([^"]+)",\s*"([A-Za-z]+)"\}')
_LINE_COMMENT = re.compile(r"//[^\n]*")


def _source(name: str) -> str:
    text = (CLASSIC / name).read_text(encoding="utf-8")
    return _LINE_COMMENT.sub("", text)


def _ids() -> dict:
    """``{label: (desktop id, ...)}`` from the compiled launch table."""
    return {label: tuple(_ID_LITERAL.findall(block))
            for label, block in _LABEL_BLOCK.findall(_source("SystemAppLauncher.cpp"))}


def _compiled(name: str) -> dict:
    """``{token: frozenset(labels)}`` from one ``main.cpp`` AppToken table."""
    match = re.search(r"static const AppToken %s\[\] = \{(.*?)\n\};"
                      % re.escape(name), _source("main.cpp"), re.S)
    if match is None:
        raise AssertionError("main.cpp no longer declares " + name)
    table = {}
    for token, label in _TOKEN_ENTRY.findall(match.group(1)):
        table.setdefault(token, set()).add(label)
    return {token: frozenset(labels) for token, labels in table.items()}


def _class_tokens(desktop_id: str) -> list:
    base = desktop_id[: -len(SUFFIX)].lower()
    tokens = [base]
    if base.rsplit(".", 1)[-1] != base:
        tokens.append(base.rsplit(".", 1)[-1])
    if "_" in base:
        tokens.extend(part for part in base.split("_") if part)
    return tokens


def _executable_tokens(desktop_id: str) -> list:
    tail = desktop_id[: -len(SUFFIX)].lower().rsplit(".", 1)[-1]
    tokens = [tail]
    if "_" in tail:
        tokens.extend(part for part in tail.split("_") if part)
    return tokens


DERIVATIONS = {"kClassTokens": _class_tokens, "kExecutableTokens": _executable_tokens}

#: Where a tile can start a program with no desktop id at all.
BACKENDS = {"Files": "FileManagerBackend.cpp", "Terminal": "TerminalBackend.cpp"}
_CANDIDATES = re.compile(r"candidates\(\)\s*\{(.*?)\n\}", re.S)
_CANDIDATE_ENTRY = re.compile(r"\{([^{}]*)\}")
_PROGRAM = re.compile(r'QStringLiteral\("([^"]+)"\)')
#: Launcher shims, not window owners: `xdg-open` execs the session's handler and
#: `x-terminal-emulator` is an alternatives symlink, so neither can be a live
#: window's executable name.
SHIMS = frozenset(("xdg-open", "x-terminal-emulator"))


def _capability() -> dict:
    """``{program: frozenset(labels)}`` a capability backend may start.

    Parsed from the backend sources here, not through the observer module, so a
    bug in that module's own derivation cannot vouch for the compiled tables.
    """
    table = {}
    for label, name in BACKENDS.items():
        match = _CANDIDATES.search(_source(name))
        if match is None:
            raise AssertionError(name + " no longer declares candidates()")
        for entry in _CANDIDATE_ENTRY.findall(match.group(1)):
            literal = _PROGRAM.search(entry)
            if literal and literal.group(1) not in SHIMS:
                table.setdefault(literal.group(1), set()).add(label)
    return {token: frozenset(labels) for token, labels in table.items()}


def _derived(derive) -> dict:
    """``{token: frozenset(labels)}`` an id table implies, aliases excluded."""
    table = {}
    for label, ids in _ids().items():
        for desktop_id in ids:
            for token in derive(desktop_id):
                if token not in GENERIC:
                    table.setdefault(token, set()).add(label)
    return {token: frozenset(labels) for token, labels in table.items()}


def _aliases() -> dict:
    """``{alias token: frozenset(labels)}`` through the id each alias is for."""
    table = {}
    for label, ids in _ids().items():
        for desktop_id in ids:
            for token in declared.PACKAGING_ALIASES.get(desktop_id, ()):
                table.setdefault(token, set()).add(label)
    return {token: frozenset(labels) for token, labels in table.items()}


class CompiledTokenParityTests(unittest.TestCase):
    def test_every_id_token_is_in_the_compiled_table(self):
        for name, derive in DERIVATIONS.items():
            compiled = _compiled(name)
            for token, labels in sorted(_derived(derive).items()):
                with self.subTest(table=name, token=token):
                    self.assertEqual(compiled.get(token), labels,
                                     "%s lacks %r for %s" % (name, token, sorted(labels)))

    def test_no_compiled_token_is_undeclared(self):
        aliases = _aliases()
        capability = _capability()
        for name, derive in DERIVATIONS.items():
            derived = _derived(derive)
            for token, labels in sorted(_compiled(name).items()):
                with self.subTest(table=name, token=token):
                    expected = (derived.get(token) or aliases.get(token)
                                or capability.get(token))
                    self.assertIsNotNone(
                        expected, "%s carries %r, which no id explains" % (name, token))
                    self.assertEqual(labels, expected)


class CapabilityTokenTests(unittest.TestCase):
    """A program a tile may start must be a window the dock can recognise.

    A capability launch carries no desktop id, so nothing in the launch table
    derives its window's tokens. The measured Files defect: the tile starts
    ``dolphin`` (the first candidate, Plasma 6's default) and the shell has no
    token for it, so the window it just opened is invisible to attribution --
    no running dot, no raise, and a second click starts a second Dolphin.
    """

    def test_the_backends_still_declare_candidates(self):
        capability = _capability()
        self.assertIn("dolphin", capability)
        self.assertEqual(capability["dolphin"], frozenset(("Files",)))
        self.assertIn("xterm", capability)
        self.assertEqual(capability["xterm"], frozenset(("Terminal",)))

    def test_every_capability_program_is_attributable(self):
        capability = _capability()
        self.assertTrue(capability)
        for name in DERIVATIONS:
            compiled = _compiled(name)
            for program, labels in sorted(capability.items()):
                with self.subTest(table=name, program=program):
                    self.assertEqual(
                        compiled.get(program), labels,
                        "%s cannot recognise %r, which a tile may start"
                        % (name, program))

    def test_the_python_mirror_carries_them_too(self):
        for program, labels in sorted(_capability().items()):
            for table in (declared.APP_EXECUTABLES, declared.APP_CLASSES):
                for label in labels:
                    with self.subTest(program=program, label=label):
                        self.assertIn(program, table[label])


class MeasuredPropertyBytesTests(unittest.TestCase):
    """The bytes measured on the guest, as the tables must read them."""

    def test_elisa_and_the_thunderbird_snap_stem(self):
        classes = _compiled("kClassTokens")
        executables = _compiled("kExecutableTokens")
        music = frozenset(("Music",))
        for token in ("elisa", "org.kde.elisa"):
            self.assertEqual(classes.get(token), music)
        self.assertEqual(executables.get("elisa"), music)
        self.assertEqual(classes.get("thunderbird_thunderbird"),
                         frozenset(("Mail",)))


if __name__ == "__main__":
    unittest.main()
